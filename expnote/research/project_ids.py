"""`expnote project ids`: replace the DOC numbers of pages that are not methodology
documents by the ids `plan_ids` gives such pages.

Earlier versions stored every page under a `DOC-nnnn`. The command maps each of them
to its id (evidence exactly as `plan_ids.derive_ids` already shows it), rewrites every
column that holds a document id in one transaction, keeps the replaced ids in
`doc_id_aliases` and sets the `doc` counter to the number after the last methodology
document (and after each number that `kept_numbers` names). `--compact-from DOC-nnnn`
also moves the methodology documents numbered above that floor down, in order, into
the free numbers at or above it.

Never rewritten: event payloads, the audit log, old page versions, text a person or
an agent wrote (each mention of a replaced id is listed instead), and the workflow
states and receipts in `decisions.sqlite`. A receipt names a page by its listing path
(`@docs/DOC-nnnn.md`); `plan_ids.replaced_paths` leads it to the page.
"""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import json
import re
import sqlite3
from pathlib import Path

from expnote.db import now_iso
from expnote.research import doc_ids, plan_ids
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError
from expnote.research.landmarks import PINS_META

DRY_RUN_EXIT = 4

# Every column whose value is a document id, a scope id or a path made of one, or the
# id of a record that a document can be.
ID_COLUMNS = (
    ("discussion_docs", "doc_id"),
    ("discussion_docs", "file_key"),
    ("doc_versions", "doc_id"),
    ("doc_version_amends", "doc_id"),
    ("review_batches", "doc_id"),
    ("annotations", "doc_id"),
    ("annotations", "scope_id"),
    ("counters", "name"),
    ("doc_supplements", "parent_doc_id"),
    ("doc_supplements", "child_doc_id"),
    ("doc_attachments", "doc_id"),
    ("batch_instructions", "delivered_doc"),
    ("blueprint_steps", "doc_id"),
    ("source_refs", "target"),
    ("doc_id_aliases", "new_id"),
    ("annotation_events", "entity_id"),
    ("record_events", "rec_id"),
    ("records", "rec_id"),
    ("record_aliases", "rec_id"),
    ("archive_marks", "rec_id"),
    ("links", "src"),
    ("links", "dst"),
    ("source_refs", "rec_id"),
    ("review_marks", "rec_id"),
    ("review_marks", "source"),
    ("ruling_texts", "proposed_in"),
    ("blueprint_record_groups", "rec_id"),
    ("blueprint_record_titles", "rec_id"),
    ("blueprint_step_records", "rec_id"),
    ("blueprint_step_hints", "rec_id"),
)
# Columns that refer to `records`, apart from the tables of one other record kind.
RECORD_COLUMNS = tuple(
    c
    for c in ID_COLUMNS
    if c[0] not in ("records", "record_events", "annotation_events")
    and c[1] in ("rec_id", "src", "dst", "source", "proposed_in")
)
# JSON columns: a string in them that is, as a whole, an id or an address changes.
JSON_COLUMNS = (
    ("annotations", "anchor_json"),
    ("annotations", "edit_json"),
    ("annotation_replies", "refs_json"),
    ("annotation_outcomes", "target_json"),
    ("batch_instructions", "delivered_records_json"),
    ("batch_instructions", "request_json"),
    ("decision_thread", "refs_json"),
    ("decision_thread", "answer_json"),
    ("discussion_briefs", "documents_json"),
    ("discussion_briefs", "open_decisions_json"),
    ("discussion_briefs", "to_confirm_json"),
    ("map_nodes", "evidence_json"),
    ("map_nodes", "links_json"),
    ("roadmap_nodes", "links_json"),
    ("roadmap_nodes", "deps_json"),
    ("user_decisions", "options_json"),
    ("user_decisions", "link"),
)
# Keys that start with a document id: `<id>:<version>:...` (`AnnotationStore.ingest`).
KEY_COLUMNS = (("annotations", "ingest_key"),)
# Text inside the JSON columns: quoted or written, so never changed.
_TEXT_KEYS = {
    "exact", "prefix", "suffix", "quote", "body", "text", "excerpt", "title", "note",
    "heading", "summary", "question", "reason", "label",
}  # fmt: skip
# Tables that record what happened; nothing in them is listed as a mention either.
_HISTORY = {
    "annotation_events", "record_events", "map_changes", "meta", "doc_texts",
    "doc_id_aliases", "adoptions",
}  # fmt: skip
# What `mentions` does not search, for the reader of a dry run.
NOT_SCANNED = (
    "annotations.sqlite: earlier page versions and the event history",
    "decisions.sqlite: workflow states, receipts and submissions, and the history",
    "todos.sqlite: the history",
    "Markdown files that are not registered documents",
    "run records and Runs documents of the workspaces, and the audit log",
)
_MENTION = re.compile(r"(?<![\w-])DOC-\d+(?:-S\d+)*(?!\w)", re.IGNORECASE)
_ADDRESS_TAIL = re.compile(r"(?:S\d+)(?:/ANN-\d+)?|ANN-\d+", re.IGNORECASE)


# ---- rewriting values ---------------------------------------------------------------


@dataclasses.dataclass
class Rename:
    """Replaced ids and what they become: `pages` are project pages, listed at
    `@docs/<id>.md`; `reports` are methodology documents and their supplements."""

    pages: dict[str, str]
    reports: dict[str, str] = dataclasses.field(default_factory=dict)

    @property
    def ids(self) -> dict[str, str]:
        return {**self.pages, **self.reports}

    def values(self) -> dict[str, str]:
        """Every whole value that changes in an id column."""
        out = dict(self.ids)
        out.update({f"ann:doc:{a}": f"ann:doc:{b}" for a, b in self.ids.items()})
        out.update({f"@docs/{a}.md": f"@docs/{b}.md" for a, b in self.pages.items()})
        return out

    def token(self, text: str) -> str:
        """`text` when it is, as a whole, an id, `<id>/ANN-n`, `<id>/S<nn>` or a
        listing path of a replaced id; else unchanged."""
        ids = self.ids
        if text in ids:
            return ids[text]
        head, slash, tail = text.partition("/")
        if slash and head in ids and _ADDRESS_TAIL.fullmatch(tail):
            return f"{ids[head]}/{tail}"
        match = re.fullmatch(r"(.*@docs/)([^/]+)(\.md)", text)
        if match and match.group(2) in self.pages:
            return match.group(1) + self.pages[match.group(2)] + match.group(3)
        return text

    def tree(self, value, key=None):
        """A decoded JSON value with every whole-id string replaced."""
        if isinstance(value, dict):
            return {k: self.tree(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [self.tree(v, key) for v in value]
        if isinstance(value, str) and key not in _TEXT_KEYS:
            return self.token(value)
        return value

    def key(self, text: str) -> str:
        """A value of `KEY_COLUMNS` with its document id brought up to date."""
        head, colon, tail = text.partition(":")
        return self.ids.get(head, head) + colon + tail

    def json(self, text: str | None) -> str | None:
        """A JSON column's text; returned as it is when nothing in it changes."""
        try:
            old = json.loads(text or "")
        except ValueError:
            return self.token(text) if isinstance(text, str) else text
        new = self.tree(old)
        return text if new == old else json.dumps(new, ensure_ascii=False)


def rename_records(records: dict[str, list[dict]], rename: Rename) -> dict:
    """The rows of an annotations export with replaced ids brought up to date."""
    values = rename.values()
    out = {table: [dict(r) for r in rows] for table, rows in records.items()}
    for table, column in ID_COLUMNS:
        for row in out.get(table, []):
            if row.get(column) in values:
                row[column] = values[row[column]]
    for table, column in JSON_COLUMNS:
        for row in out.get(table, []):
            if isinstance(row.get(column), str):
                row[column] = rename.json(row[column])
    for table, column in KEY_COLUMNS:
        for row in out.get(table, []):
            if isinstance(row.get(column), str):
                row[column] = rename.key(row[column])
    return out


# ---- the plan -----------------------------------------------------------------------


@dataclasses.dataclass
class Page:
    old: str
    new: str
    group: str  # note type of a page; "report" for a methodology document
    slug: str
    title: str

    def as_dict(self) -> dict:
        return {
            "oldId": self.old,
            "newId": self.new,
            "slug": self.slug,
            "title": self.title,
        }


@dataclasses.dataclass
class Plan:
    pages: list[Page]
    counters: dict[str, int]
    notes: list[dict]  # collisions and pages without a usable id
    blockers: list[dict]
    heads: dict[str, str]
    floor: int | None = None  # `--compact-from`
    first_free: int | None = None  # the first free number at or above it
    hash: str = ""

    @property
    def rename(self) -> Rename:
        return Rename(
            {p.old: p.new for p in self.pages if p.group != "report"},
            {p.old: p.new for p in self.pages if p.group == "report"},
        )


def _number(doc_id: str) -> int:
    return int(re.search(r"\d+", doc_id).group())


def _facts(view, row, notes) -> tuple[plan_ids.PageFacts, object]:
    """`(PageFacts, note)` of a registered project page."""
    from expnote.research.entities import plan_id_of

    note = notes.get(row["doc_id"]) or notes.get(row["file_key"])
    if note is None:
        return plan_ids.PageFacts(row["doc_kind"], row.get("note_uid")), None
    ident = note.get("id")
    return (
        plan_ids.PageFacts(
            view.snapshot.entity_type(note) or row["doc_kind"],
            ident if isinstance(ident, str) else None,
            plan_id_of(view, note),
        ),
        note,
    )


def floor_number(value: str | int | None) -> int | None:
    """The number of a `--compact-from` value: `DOC-0108` or `108`."""
    if value is None:
        return None
    match = re.fullmatch(r"(?:DOC-)?(\d{1,9})", str(value).strip(), re.IGNORECASE)
    if not match or not int(match.group(1)):
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"--compact-from takes a DOC number, not {str(value)!r}",
            exit_code=2,
            remediation="give the floor as DOC-0108 or 108",
        )
    return int(match.group(1))


def _doc(number: int | None) -> str | None:
    return None if number is None else f"DOC-{number:04d}"


def make_plan(view, store, *, floor: int | None) -> Plan:
    """The complete old -> new mapping of the project as `store` holds it now."""
    from expnote.research.storage_paths import file_key

    rows = store.rows("discussion_docs")
    heads = {r["doc_id"]: r["current_sha256"] for r in rows}
    before = dict(store.conn.execute("SELECT name, next_no FROM counters").fetchall())
    counters = dict(before)
    plan = Plan([], counters, [], [], heads, floor)
    old_rows = sorted(
        (
            r
            for r in rows
            if r["topic_id"] is None and doc_ids.is_doc_number(r["doc_id"])
        ),
        key=lambda r: _number(r["doc_id"]),
    )
    notes: dict = {}
    for note in view.snapshot.notes:
        if note.carrier == "sqlite":
            notes[note.doc_id] = note
        else:
            notes[file_key(view.context.resolved, note.path)] = note
    facts = {r["doc_id"]: _facts(view, r, notes) for r in old_rows}

    records = store.conn.execute("SELECT rec_id, kind FROM records").fetchall()
    taken = {
        r["doc_id"].casefold()
        for r in rows
        if r["topic_id"] is not None or not doc_ids.is_doc_number(r["doc_id"])
    }
    taken |= {old.casefold() for old, _ in doc_ids.alias_pairs(store.conn)}
    taken |= {i.casefold() for i, kind in records if kind not in ("document", "plan")}
    plan_records = {i.casefold() for i, kind in records if kind == "plan"}

    def take(name: str, seed: int) -> int:
        number = max(counters.get(name, 1), seed)
        counters[name] = number + 1
        return number

    def add(row, new: str) -> None:
        kind = facts[row["doc_id"]][0].type
        taken.add(new.casefold())
        plan.pages.append(Page(row["doc_id"], new, kind, row["slug"], row["title"]))

    derived = plan_ids.evidence_ids(view)
    order = {"plan": 0, "exec-plan": 1, "result": 2, "evidence": 3}
    order["evidence-appendix"] = 4

    def rank(row):
        entity, note = facts[row["doc_id"]]
        # A live page keeps an id that an archived copy has too.
        archived = note is not None and view.snapshot.is_archived(note)
        return (order.get(entity.type, 5), archived, _number(row["doc_id"]))

    new_of: dict[str, str] = {}
    for row in sorted(old_rows, key=rank):
        entity, note = facts[row["doc_id"]]
        kind = entity.type
        in_use = taken if kind == "plan" else taken | plan_records
        name = derived.get(row["doc_id"])
        if name is not None and plan_ids.is_safe(name) and name.casefold() in in_use:
            plan.notes.append(_note("DERIVED_ID_TAKEN", row, name, None))
            name = None
        if name is None or not plan_ids.is_safe(name):
            if kind == "evidence-appendix" and note is not None:
                parent = view.snapshot.note(note.link_field("parent") or "")
                known = parent.doc_id if parent is not None else None
                entity = entity._replace(parent=new_of.get(known, known))
            name = plan_ids.name_page(entity, taken=in_use, take=take)
            wanted = entity.ident if kind in plan_ids.PLAN_FAMILY[:3] else None
            if kind in plan_ids.PLAN_FAMILY and re.fullmatch(r"(AN|EV)-\d{4,}", name):
                plan.notes.append(_note("NO_USABLE_ID", row, wanted, name))
            elif wanted and name != wanted:
                code = (
                    "ID_NOT_SAFE" if plan_ids.safe_id(wanted) != wanted else "ID_TAKEN"
                )
                plan.notes.append(_note(code, row, wanted, name))
        else:
            family, number = plan_ids.counter_of(name)
            counters[family] = max(counters.get(family, 1), number + 1)
        add(row, name)
        new_of[row["doc_id"]] = name
        plan.blockers += _identity_moves(view, note, name)

    reserved = kept_numbers(store.conn)
    if floor is not None:
        _compact(plan, rows, floor, reserved)
    if plan.pages:
        moved = {p.old: p.new for p in plan.pages}
        counters["doc"] = 1 + max(
            (
                _number(moved.get(r["doc_id"], r["doc_id"]))
                for r in rows
                if r["topic_id"] is not None and r["doc_id"].startswith("DOC-")
            ),
            default=0,
        )
        counters["doc"] = max(counters["doc"], 1 + max(reserved, default=0))
    known = plan.rename.ids
    renamed: dict[str, int] = {}
    for name, value in counters.items():
        scope = name.removeprefix("ann:doc:")
        if scope != name and scope in known:
            name = f"ann:doc:{known[scope]}"
        renamed[name] = value
    plan.counters = renamed
    plan.hash = hashlib.sha256(
        json.dumps(
            {
                "project": view.project_id,
                "compactFrom": floor,
                "mapping": sorted((p.old, p.new) for p in plan.pages),
                "counters": plan.counters,
                "heads": heads,
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    return plan


def _note(code: str, row, wanted, given) -> dict:
    return {
        "code": code,
        "docId": row["doc_id"],
        "slug": row["slug"],
        "wantedId": wanted,
        "newId": given,
    }


def _identity_moves(view, note, new: str) -> list[dict]:
    """A page without an id of its own is known to the workflow by its path. Refuse
    to move one that has a workflow state: the state would be lost."""
    from expnote.research.workflow import identity

    if note is None or note.carrier != "sqlite":
        return []
    old = identity(view.project_id, note)
    moved = dataclasses.replace(note, rel=f"@docs/{new}.md")
    if old == identity(view.project_id, moved):
        return []
    if old not in view.cache.get("workflow", {}):
        return []
    return [{"code": "WORKFLOW_IDENTITY_FROM_PATH", "docId": note.doc_id, "id": old}]


def kept_numbers(conn) -> set[int]:
    """The numbers `doc supplement-move` kept back (without `--release-number`): the
    texts that name one mean the moved document, so no other document gets it."""
    return {
        _number(json.loads(before)["docId"])
        for before, after in conn.execute(
            "SELECT before, after FROM annotation_events "
            "WHERE entity_type='doc' AND action='supplement-move'"
        )
        if not json.loads(after).get("releaseNumber")
    }


def _compact(plan: Plan, rows, floor: int, reserved: set[int]) -> None:
    """Methodology documents numbered above `floor`, moved down in order into the
    numbers from `floor` on that no other methodology document keeps and that are not
    `reserved`. One that has the floor number itself keeps it."""
    reports = [r for r in rows if r["topic_id"] is not None]
    movers = sorted(
        (
            r["doc_id"]
            for r in reports
            if doc_ids.is_doc_number(r["doc_id"]) and _number(r["doc_id"]) > floor
        ),
        key=_number,
    )
    moving = set(movers)
    heads = {
        r["doc_id"].partition("-S")[0]
        for r in reports
        if r["doc_id"].startswith("DOC-")
    }
    held = {_number(head) for head in heads} | reserved
    kept = {_number(head) for head in heads - moving} | reserved
    plan.first_free = next(n for n in itertools.count(floor) if n not in held)
    numbers = (n for n in itertools.count(floor) if n not in kept)
    moved = {old: _doc(n) for old, n in zip(movers, numbers, strict=False)}
    for row in reports:
        head, dash, tail = row["doc_id"].partition("-S")
        new = moved.get(head, head) + dash + tail
        if new != row["doc_id"]:
            plan.pages.append(
                Page(row["doc_id"], new, "report", row["slug"], row["title"])
            )


# ---- mentions -----------------------------------------------------------------------


def _strings(rename: Rename, value, key=None):
    """The strings of a decoded JSON value that `Rename.tree` leaves alone."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(rename, v, k)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(rename, v, key)
    elif isinstance(value, str) and (
        key in _TEXT_KEYS or rename.token(value) == value
    ):
        yield value


def _meanings(store, plan: Plan) -> dict[str, dict]:
    """`{replaced id: {"id": what its document is called after `plan`, "title"}}`,
    for the ids `plan` replaces and those an earlier run did, unless a live document
    has such an id."""
    ids = plan.rename.ids
    titles = {r["doc_id"]: r["title"] for r in store.rows("discussion_docs")}
    out = {
        old: {"id": ids.get(now, now), "title": titles[now]}
        for old, now in doc_ids.aliases(store.conn).items()
        if doc_ids.is_doc_number(old) and old not in titles and now in titles
    }
    out.update({old: {"id": new, "title": titles[old]} for old, new in ids.items()})
    return out


def _reused(store, plan: Plan) -> list[dict]:
    """The replaced ids that name another document after `plan` (`becomes` says which
    one), or will, once later documents take the numbers (`becomes` is None)."""
    if not plan.pages:
        return []
    taken = {p.new: p for p in plan.pages if p.group == "report"}
    next_doc = plan.counters.get("doc", 1)
    out = []
    for old, was in sorted(_meanings(store, plan).items(), key=lambda i: _order(i[0])):
        page = taken.get(old)
        if page is not None or (
            doc_ids.is_doc_number(old) and _number(old) >= next_doc
        ):
            becomes = {"oldId": page.old, "title": page.title} if page else None
            out.append({"id": old, "was": was, "becomes": becomes})
    return out


def _order(doc_id: str) -> tuple[int, str]:
    return _number(doc_id), doc_id


def mentions(store, plan: Plan, project_id: str) -> tuple[list[dict], list[str]]:
    """Where a replaced id still stands in text, and what was not searched.

    Searched: current page texts, annotation bodies, briefs, records, decisions and
    TODOs. `reusedBy` names the document that has the number after this change,
    `willBeReused` a number that a later report will take. An id that an earlier run
    replaced is listed when this change gives it, or lets it get, another meaning."""
    rename = plan.rename
    reused = {r["id"]: r for r in _reused(store, plan)}
    meanings = _meanings(store, plan)
    ids = {
        old: was["id"]
        for old, was in meanings.items()
        if old in rename.ids or old in reused
    }
    skipped = list(NOT_SCANNED)
    if not ids:
        return [], skipped
    found: dict[tuple, int] = {}

    def scan(text, *where) -> None:
        for match in _MENTION.finditer(text or ""):
            old = doc_ids.normalise(match.group())
            if old in ids:
                found[(*where, old)] = found.get((*where, old), 0) + 1

    conn = store.conn
    unread = 0
    for doc_id, seq, body in conn.execute(
        "SELECT d.doc_id, d.current_version_seq, t.body FROM discussion_docs d "
        "LEFT JOIN doc_texts t ON t.sha256 = d.current_sha256 ORDER BY d.doc_id"
    ):
        if body is None:
            unread += 1
            continue
        text = bytes(body).decode("utf-8", errors="replace")
        scan(text, "annotations", "doc_versions", "text", f"{doc_id} v{seq}")
    if unread:
        skipped.append(f"{unread} registered document(s) whose text is only in a file")
    for table, columns in _text_columns(conn).items():
        for column in columns:
            if table in _HISTORY or (table, column) in ID_COLUMNS + KEY_COLUMNS:
                continue
            for key, text in conn.execute(
                f'SELECT {_key_sql(conn, table)}, "{column}" FROM "{table}" '
                f"WHERE \"{column}\" LIKE '%DOC-%' ORDER BY rowid"
            ):
                if (table, column) in JSON_COLUMNS:
                    try:
                        parts = list(_strings(rename, json.loads(text)))
                    except ValueError:
                        parts = [text]
                    text = "\n".join(parts)
                scan(text, "annotations", table, column, str(key))
    for name in ("decisions", "todos"):
        rows, problem = _other_rows(name, project_id)
        if problem:
            skipped.append(problem)
        for row in rows:
            for column, value in row.items():
                if not isinstance(value, str):
                    value = json.dumps(value, ensure_ascii=False)
                scan(value, name, name, column, str(row["id"]))
    return [
        {
            "store": where,
            "table": table,
            "column": column,
            "key": key,
            "oldId": old,
            "newId": ids[old],
            "count": count,
            "reusedBy": (reused.get(old, {}).get("becomes") or {}).get("oldId"),
            "willBeReused": old in reused and reused[old]["becomes"] is None,
        }
        for (where, table, column, key, old), count in sorted(found.items())
    ], skipped


def _other_rows(name: str, project_id: str) -> tuple[list[dict], str | None]:
    """The current rows of the decisions or the TODO store, read only, or why they
    were not read."""
    from expnote.research import decision_store, todo_store

    module = {"decisions": decision_store, "todos": todo_store}[name]
    try:
        found = module.read_rows(project_id)
    except ResearchError as error:
        return [], f"{name}.sqlite: {error}"
    return (found[0] if found else []), None


def _text_columns(conn) -> dict[str, list[str]]:
    return {
        table: [
            r[1]
            for r in conn.execute(f'PRAGMA table_info("{table}")')
            if r[2].upper() == "TEXT"
        ]
        for (table,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    }


def _key_sql(conn, table: str) -> str:
    keys = [
        r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall() if r[5]
    ]
    if table == "annotations":
        return "scope_id || '/ANN-' || local_no"
    return " || '/' || ".join(f'"{k}"' for k in keys) or "rowid"


# ---- applying -----------------------------------------------------------------------

def rewrite(store, plan: Plan, at: str) -> list[str]:
    """Carry out `plan` inside the caller's transaction (foreign keys off). Returns
    what is wrong afterwards; the caller rolls back unless that is empty."""
    conn = store.conn
    rename = plan.rename
    triggers = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='trigger' ORDER BY rowid"
    ).fetchall()
    for name, _ in triggers:
        conn.execute(f'DROP TRIGGER "{name}"')
    counts = _counts(conn)
    dropped = _plan_records(conn, plan)
    conn.execute("CREATE TEMP TABLE id_map(old TEXT PRIMARY KEY, new TEXT NOT NULL)")
    conn.executemany("INSERT INTO id_map VALUES(?,?)", rename.values().items())
    # Two passes: a number that one document leaves can be another's new one.
    # All columns of a row change together (`annotations` checks scope_id = doc_id).
    tables: dict[str, list[str]] = {}
    for table, column in ID_COLUMNS:
        tables.setdefault(table, []).append(column)
    for value, changed in (
        ("(SELECT char(1) || new FROM id_map WHERE old={0})",
         "{0} IN (SELECT old FROM id_map)"),
        ("CASE WHEN {0} LIKE char(1) || '%' THEN substr({0}, 2) END",
         "{0} LIKE char(1) || '%'"),
    ):  # fmt: skip
        for table, columns in tables.items():
            sets = ", ".join(f"{c}=COALESCE({value.format(c)}, {c})" for c in columns)
            where = " OR ".join(changed.format(c) for c in columns)
            conn.execute(f"UPDATE {table} SET {sets} WHERE {where}")
    conn.execute("DROP TABLE id_map")
    for table, column in JSON_COLUMNS:
        for rowid, text in conn.execute(
            f"SELECT rowid, {column} FROM {table} WHERE {column} LIKE '%DOC-%'"
        ).fetchall():
            if (new := rename.json(text)) != text:
                conn.execute(
                    f"UPDATE {table} SET {column}=? WHERE rowid=?", (new, rowid)
                )
    for table, column in KEY_COLUMNS:  # unique, so in two passes as well
        changed = [
            (rename.key(text), rowid)
            for rowid, text in conn.execute(
                f"SELECT rowid, {column} FROM {table} WHERE {column} IS NOT NULL"
            )
            if rename.key(text) != text
        ]
        for mark in ("char(1) || ?", "?"):
            conn.executemany(
                f"UPDATE {table} SET {column}={mark} WHERE rowid=?", changed
            )
    pins = store.meta_get(PINS_META)
    if pins and rename.json(pins) != pins:
        store.meta_set(PINS_META, json.dumps(sorted(json.loads(rename.json(pins)))))
    conn.execute("DELETE FROM doc_id_aliases WHERE old_id=new_id")
    conn.executemany(
        "INSERT OR REPLACE INTO doc_id_aliases(old_id, new_id, retired_at) "
        "VALUES(?,?,?)",
        [(p.old, p.new, at) for p in plan.pages],
    )
    conn.executemany(
        "INSERT INTO counters(name, next_no) VALUES(?,?) "
        "ON CONFLICT(name) DO UPDATE SET next_no=excluded.next_no",
        plan.counters.items(),
    )
    for _, sql in triggers:
        conn.execute(sql)
    return _verify(store, plan, counts, dropped, triggers)


def _counts(conn) -> dict[str, int]:
    return {
        table: conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        for table in _text_columns(conn)
        if table not in ("counters", "doc_id_aliases")
    }


def _plan_records(conn, plan: Plan) -> int:
    """A plan page is the plan of its id, so it has no document record beside the
    plan's own: references go to the plan's record. Returns the records removed."""
    removed = 0
    for page in plan.pages:
        if page.group != "plan":
            continue
        used = any(
            conn.execute(
                f"SELECT 1 FROM {table} WHERE {column}=? LIMIT 1", (page.old,)
            ).fetchone()
            for table, column in RECORD_COLUMNS
        )
        own = conn.execute(
            "SELECT 1 FROM records WHERE rec_id=?", (page.new,)
        ).fetchone()
        if used and not own:
            conn.execute("UPDATE records SET kind='plan' WHERE rec_id=?", (page.old,))
            continue
        removed += conn.execute(
            "DELETE FROM records WHERE rec_id=?", (page.old,)
        ).rowcount
    return removed


def _verify(store, plan: Plan, counts, dropped: int, triggers) -> list[str]:
    conn = store.conn
    ids = plan.rename.ids
    out = [
        f"foreign key: {row[0]} row {row[1]} -> {row[2]}"
        for row in conn.execute("PRAGMA foreign_key_check").fetchall()
    ]
    expected = {**counts, "records": counts["records"] - dropped}
    for table, count in _counts(conn).items():
        if count != expected[table]:
            out.append(f"{table}: {count} rows, expected {expected[table]}")
    live = {r["doc_id"]: r["current_sha256"] for r in store.rows("discussion_docs")}
    if live != {ids.get(k, k): sha for k, sha in plan.heads.items()}:
        out.append("discussion_docs: the documents are not the mapped ones")
    values = plan.rename.values()
    kept = set(values.values())
    gone = [old for old in values if old not in kept]
    marks = ",".join("?" for _ in gone)
    for table, column in ID_COLUMNS:
        left = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {column} IN ({marks})", gone
        ).fetchone()[0]
        if left:
            out.append(f"{table}.{column}: {left} replaced id(s) left")
    for table, column in KEY_COLUMNS:
        left = conn.execute(
            f"SELECT COUNT(*) FROM {table} "
            f"WHERE substr({column}, 1, instr({column}, ':') - 1) IN ({marks})",
            gone,
        ).fetchone()[0]
        if left:
            out.append(f"{table}.{column}: {left} replaced id(s) left")
    if conn.execute(
        "SELECT 1 FROM annotations WHERE scope_kind='doc' AND scope_id IS NOT doc_id"
    ).fetchone():
        out.append("annotations: a scope is not its document")
    counters = dict(conn.execute("SELECT name, next_no FROM counters").fetchall())
    if counters != plan.counters:
        out.append("counters: not the planned ones")
    for old, new in ids.items():
        if old not in live and doc_ids.current_id(conn, old) != new:
            out.append(f"{old} does not lead to {new}")
    now = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='trigger' ORDER BY rowid"
    ).fetchall()
    if [tuple(t) for t in now] != [tuple(t) for t in triggers]:
        out.append("triggers: not restored")
    return out


# ---- the command --------------------------------------------------------------------


def _memory_copy(project_id: str):
    """The project's store in memory, on the current schema; the file is only read."""
    from expnote.research import annotation_store
    from expnote.research.refs import refuse_pending_recovery

    refuse_pending_recovery(project_id)
    path = annotation_store.store_path(project_id)
    if not path.is_file():
        return annotation_store.AnnotationStore.memory()
    mem = annotation_store.AnnotationStore(
        sqlite3.connect(":memory:", isolation_level=None), Path(":memory:")
    )
    source = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)
    try:
        source.backup(mem.conn)
    finally:
        source.close()
    return annotation_store.migrated_copy(mem)


def _in_transaction(
    store, plan: Plan, *, keep: bool, at=None, prepare=None, event=None
) -> list[str]:
    """`rewrite` in one transaction, rolled back unless it is clean and `keep`.
    `prepare(store)` runs first in it; `event` is recorded in place of the
    renumbering, `at` the time the ids were replaced."""
    conn = store.conn
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            try:
                if prepare is not None:
                    prepare(store)
                problems = rewrite(store, plan, at or now_iso())
            except sqlite3.Error as error:
                problems = [f"SQLite: {error}"]
            if keep and not problems:
                store.event(
                    *event
                    or (
                        "store",
                        "doc_ids",
                        "renumber",
                        None,
                        {"planHash": plan.hash, "renamed": len(plan.pages)},
                    )
                )
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT" if keep and not problems else "ROLLBACK")
    finally:
        conn.execute("PRAGMA foreign_keys=ON")
    return problems


def _summary(store, plan: Plan, found: list[dict]) -> dict:
    """What a person reads before applying: `problems` is filled in after the trial
    run (None when there was none)."""
    renamed: dict[str, int] = {}
    for page in plan.pages:
        if page.group != "report":
            renamed[page.group] = renamed.get(page.group, 0) + 1
    moves = [
        {"oldId": p.old, "newId": p.new, "title": p.title}
        for p in sorted(plan.pages, key=lambda p: _order(p.old))
        if p.group == "report"
    ]
    where = ("store", "table", "column", "key", "count")
    return {
        "pagesRenamed": renamed,
        "methodologyDocuments": {
            "floor": _doc(plan.floor),
            "firstFree": _doc(plan.first_free),
            "moved": len(moves),
            "documents": moves,
        },
        "reusedIds": [
            {
                **item,
                "mentions": [
                    {k: m[k] for k in where} for m in found if m["oldId"] == item["id"]
                ],
            }
            for item in _reused(store, plan)
        ],
        "blockers": len(plan.blockers),
        "problems": None,
    }


def _data(view, store, plan: Plan) -> dict:
    groups: dict[str, list] = {}
    for page in plan.pages:
        groups.setdefault(page.group, []).append(page.as_dict())
    before = dict(store.conn.execute("SELECT name, next_no FROM counters").fetchall())
    found, skipped = mentions(store, plan, view.project_id)
    names = [n for n in sorted(before | plan.counters) if not n.startswith("ann:")]
    return {
        "project": view.project_id,
        "compactFrom": _doc(plan.floor),
        "planHash": plan.hash,
        "summary": _summary(store, plan, found),
        "total": len(plan.pages),
        "mapping": groups,
        "idNotes": plan.notes,
        "blockers": plan.blockers,
        "counters": {
            "before": {n: before[n] for n in names if n in before},
            "after": {n: plan.counters[n] for n in names if n in plan.counters},
        },
        "mentions": found,
        "notScanned": skipped,
    }


def _refused(problems, blockers) -> ResearchError:
    return ResearchError(
        "IDS_NOT_CONSISTENT",
        f"{len(problems) + len(blockers)} problem(s) stop the change; nothing was "
        "written",
        exit_code=5,
        remediation="read data.problems and data.blockers of the dry run "
        "(`expnote project ids <project> --json`)",
        details={"problems": problems[:20], "blockers": blockers[:20]},
    )


def _backup(store, plan: Plan) -> Path:
    """The store as it is now, beside it."""
    path = Path(f"{store.path}.ids-{plan.hash[:12]}.bak")
    path.unlink(missing_ok=True)
    target = sqlite3.connect(path)
    try:
        store.conn.backup(target)
        target.execute("PRAGMA journal_mode=DELETE")
    finally:
        target.close()
    return path


def run_ids(
    project: str,
    *,
    compact_from: str | int | None = None,
    apply: bool = False,
    expected_plan_hash: str | None = None,
    actor: str | None = None,
) -> CommandResult:
    """Dry run (exit 4), or `apply` the plan whose hash is `expected_plan_hash`."""
    from expnote.research.registry import open_project
    from expnote.research.view import open_view
    from expnote.research.writeback import WriteContext, _append_audit, write_lock

    if apply and not expected_plan_hash:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "--apply needs --expected-plan-hash",
            exit_code=2,
            remediation="run the dry run, read it, and pass its data.planHash",
        )
    floor = floor_number(compact_from)
    context = open_project(project)
    project_id = context.entry.id
    meta = {"project": project_id}
    if not apply:
        with (
            open_view(context=context) as view,
            _memory_copy(project_id) as store,
        ):
            plan = make_plan(view, store, floor=floor)
            data = _data(view, store, plan)
            data["problems"] = _in_transaction(store, plan, keep=False)
            data["summary"]["problems"] = len(data["problems"])
        data.update(applied=False, dryRun=bool(plan.pages))
        if not plan.pages:
            return CommandResult({**data, "nothingToDo": True}, meta=meta)
        flag = f" --compact-from {_doc(floor)}" if floor is not None else ""
        data["confirmCommand"] = (
            f"expnote project ids {project_id}{flag} --apply "
            f"--expected-plan-hash {plan.hash}"
        )
        return CommandResult(data, meta=meta, exit_code=DRY_RUN_EXIT)

    from expnote.research import annotation_export, annotation_store, discussions

    ctx = WriteContext.for_project(context, actor)
    warnings: list[dict] = []
    path = annotation_store.store_path(project_id)
    if not path.is_file():
        raise ResearchError(
            "NOT_FOUND", f"{project_id} has no annotation store", exit_code=3
        )
    with write_lock(ctx), annotation_store.AnnotationStore.open(project_id) as store:
        store.actor = ctx.actor
        with open_view(context=context) as view:
            plan = make_plan(view, store, floor=floor)
            data = _data(view, store, plan)
        data.update(applied=False, dryRun=False)
        if not plan.pages:
            return CommandResult({**data, "nothingToDo": True}, meta=meta)
        if plan.hash != expected_plan_hash:
            raise ResearchError(
                "CONFLICT",
                "the project changed since this plan was made "
                f"(planHash {plan.hash[:12]}, expected {expected_plan_hash[:12]})",
                exit_code=5,
                remediation="run the dry run again and review the new plan",
                details={"planHash": plan.hash},
            )
        if plan.blockers:
            raise _refused([], plan.blockers)
        backup = _backup(store, plan)
        problems = _in_transaction(store, plan, keep=True)
        if problems:
            raise _refused(problems, [])
        _append_audit(
            ctx,
            {
                "command": "project ids",
                "op": "doc-ids",
                "path": path.name,
                "address": "discussion_docs.doc_id",
                "authorization": None,
                "planHash": plan.hash,
                "compactFrom": _doc(floor),
                "renamed": len(plan.pages),
                "backup": str(backup),
            },
        )
    with annotation_store.AnnotationStore.open(project_id) as store:
        try:
            annotation_export.sync_export(
                store,
                ctx,
                discussions.annotations_export_path(context),
                command="project ids",
            )
        except (ResearchError, OSError) as error:
            warnings.append(
                {
                    "code": "EXPORT_FAILED",
                    "message": f"the ids are changed; the export is not: {error}",
                }
            )
    data.update(applied=True, backup=str(backup))
    return CommandResult(data, warnings, meta)


def _where(item: dict) -> str:
    prefix = "" if item["store"] == item["table"] else f"{item['store']}."
    return f"{prefix}{item['table']}.{item['column']} {item['key']}"


def _summary_lines(data: dict) -> list[str]:
    summary = data["summary"]
    pages = summary["pagesRenamed"]
    kinds = ", ".join(f"{n} {kind}" for kind, n in pages.items())
    docs = summary["methodologyDocuments"]
    rule = (
        f"floor {docs['floor']}, first free number {docs['firstFree']}"
        if docs["floor"]
        else "no --compact-from"
    )
    lines = [
        "SUMMARY",
        f"  blockers: {summary['blockers']}",
        *(
            [f"  problems: {summary['problems']}"]
            if summary["problems"] is not None
            else []
        ),
        f"  pages renamed: {sum(pages.values())}" + (f" ({kinds})" if kinds else ""),
        f"  methodology documents moved: {docs['moved']} ({rule})",
        *(
            f'    {d["oldId"]} -> {d["newId"]} "{d["title"]}"'
            for d in docs["documents"]
        ),
    ]
    now = [r for r in summary["reusedIds"] if r["becomes"]]
    later = [r for r in summary["reusedIds"] if not r["becomes"]]
    for title, items in (
        ("ids another document takes now", now),
        ("ids later documents will take", later),
    ):
        lines.append(f"  {title}: {len(items)}")
        for item in items:
            line = f'    {item["id"]}: was {item["was"]["id"]} "{item["was"]["title"]}"'
            if new := item["becomes"]:
                line += f', becomes "{new["title"]}" ({new["oldId"]})'
            lines.append(line)
            lines += [
                f"      mentioned in {_where(m)} x{m['count']}"
                for m in item["mentions"]
            ]
    lines += [f"  not searched for mentions: {text}" for text in data["notScanned"]]
    return [*lines, ""]


def render(data: dict) -> str:
    lines = [] if data.get("nothingToDo") else _summary_lines(data)
    lines += [
        f"{len(pages)} {group}: " + ", ".join(f"{p['oldId']} -> {p['newId']}"
                                              for p in pages)
        for group, pages in data["mapping"].items()
    ]  # fmt: skip
    for note in data["idNotes"]:
        lines.append(
            f"{note['code']}: {note['docId']} ({note['slug']}) wanted "
            f"{note['wantedId']!r}, given {note['newId']!r}"
        )
    counters = data["counters"]
    for name, after in counters["after"].items():
        before = counters["before"].get(name, "-")
        if before != after:
            lines.append(f"counter {name}: {before} -> {after}")
    for item in data["mentions"]:
        reused = f", now {item['reusedBy']}" if item["reusedBy"] else ""
        lines.append(
            f"mention: {_where(item)}: "
            f"{item['oldId']} x{item['count']} (is {item['newId']}{reused})"
        )
    for item in [*data["blockers"], *data.get("problems", [])]:
        lines.append(f"PROBLEM: {item}")
    if data.get("nothingToDo"):
        lines.append("nothing to do: no DOC number to replace or move")
    else:
        lines.append(f"planHash {data['planHash']}")
    if data.get("backup"):
        lines.append(f"applied; the store before it: {data['backup']}")
    if data.get("confirmCommand"):
        lines.append(f"dry run; to apply: {data['confirmCommand']}")
    return "\n".join(lines)
