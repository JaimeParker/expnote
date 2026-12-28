"""`expnote methodology doc supplement-move`: a published report of its own becomes a
supplement of another document of its topic.

The document is bound to the next slot of the parent's current version as an owned
child, and its id changes from `DOC-nnnn` to `<parent>-S<nn>`, as if it had been
published with `--supplement`. A document that the parent already cites (a slot
with `owned=0`) keeps that slot, which then owns it. `project_ids.rewrite` carries
the new id into every column that holds one, keeps the replaced id in
`doc_id_aliases` and checks the result; this module decides what may move, binds the
slot in the same transaction and says what the change does.

The replaced number is kept back: no later document takes it, also after
`project ids` (`project_ids.kept_numbers`), so a text that names it
still means this document. `--release-number` gives the last number back instead.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json

from expnote.db import now_iso
from expnote.research import doc_ids, doc_supplements, project_ids
from expnote.research.doc_kinds import METHODOLOGY_DOC
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError
from expnote.research.landmarks import PINS_META

COMMAND = "methodology doc supplement-move"


def _refused(reason: str, message: str, remediation: str) -> ResearchError:
    return ResearchError(
        "DOC_SUPPLEMENT_INVALID",
        f"{message}; nothing was written",
        exit_code=2,
        remediation=remediation,
        details={"reason": reason},
    )


@dataclasses.dataclass
class Move:
    old: str
    new: str
    title: str
    version: int  # what the slot holds
    current: int
    parent: str
    parent_version: int
    slot: str
    bound: bool  # the parent's current version cites it in `slot` already
    citations: int  # slots of the parent, in all its versions, that cite it
    release: bool
    counter_before: int | None
    plan: project_ids.Plan

    @property
    def address(self) -> str:
        return f"{self.parent}/{self.slot}"

    def bind(self, store) -> None:
        """The slot on the parent, before the id changes (the caller's transaction)."""
        store.conn.execute(
            "UPDATE doc_supplements SET owned=1 "
            "WHERE parent_doc_id=? AND child_doc_id=?",
            (self.parent, self.old),
        )
        if self.bound:
            return
        doc_supplements.bind(
            store,
            self.parent,
            self.parent_version,
            [
                {
                    "slot": self.slot,
                    "docId": self.old,
                    "versionSeq": self.version,
                    "owned": True,
                }
            ],
        )


def _bound(conn, doc_id: str) -> list[tuple[str, int, bool]]:
    """`(parent, slot, owned)` of every slot that ever held `doc_id`."""
    return [
        (parent, slot, bool(owned))
        for parent, slot, owned in conn.execute(
            "SELECT DISTINCT parent_doc_id, slot_no, owned FROM doc_supplements "
            "WHERE child_doc_id=? ORDER BY parent_doc_id, slot_no",
            (doc_id,),
        )
    ]


def _check(store, doc: dict, parent: dict) -> None:
    """Refuse what cannot become a supplement of `parent`."""
    old, new_parent = doc["doc_id"], parent["doc_id"]
    if old == new_parent:
        raise _refused(
            "same-document",
            f"{old} cannot be a supplement of itself",
            "name another document with --parent",
        )
    if bound := [(p, n) for p, n, owned in _bound(store.conn, old) if owned]:
        where = ", ".join(f"{p}/S{n:02d}" for p, n in bound)
        raise _refused(
            "already-supplement",
            f"{doc_ids.display(old)} is already a supplement ({where})",
            "it stays with the document it belongs to; see "
            "`methodology doc show DOC --annotations`",
        )
    if doc["topic_id"] is None:
        raise _refused(
            "not-methodology",
            f"{old} is a {doc['doc_kind']}, not a methodology document",
            "only a document of a topic (`doc new`) becomes a supplement",
        )
    if not doc_ids.is_doc_number(old):
        raise _refused(
            "not-a-doc-number",
            f"{old} has no DOC number of its own",
            "name a document by its DOC-nnnn",
        )
    if store.conn.execute(
        "SELECT 1 FROM doc_supplements WHERE parent_doc_id=? LIMIT 1", (old,)
    ).fetchone():
        raise _refused(
            "has-supplements",
            f"{old} has supplements of its own",
            "a supplement has no supplements; keep it as it is",
        )
    if parent["topic_id"] is None:
        raise _refused(
            "parent-not-methodology",
            f"{new_parent} is a {parent['doc_kind']}, not a methodology document",
            "name a main document of the same topic with --parent",
        )
    if doc_ids.supplement_parts(new_parent) or any(
        owned for *_, owned in _bound(store.conn, new_parent)
    ):
        raise _refused(
            "parent-is-supplement",
            f"{doc_ids.display(new_parent)} is itself a supplement",
            "name the document it belongs to with --parent",
        )
    if parent["topic_id"] != doc["topic_id"]:
        raise _refused(
            "another-topic",
            f"{old} is in topic {doc['topic_id']}, {new_parent} in "
            f"{parent['topic_id']}",
            "a document of another topic is attached with a manifest entry "
            "{doc, version} of `doc supplement-add`, and keeps its number",
        )
    for row in (doc, parent):
        if not store.conn.execute(
            "SELECT 1 FROM doc_versions WHERE doc_id=? AND version_seq=?",
            (row["doc_id"], row["current_version_seq"]),
        ).fetchone():
            raise _refused(
                "no-version",
                f"{row['doc_id']} has no published version",
                "publish it first",
            )


def _number(doc_id: str) -> int:
    return int(doc_id[4:])


def _next_number(store, old: str, current: int | None, *, release: bool) -> int:
    """The `doc` counter after the change. Kept back, the number of `old` stays below
    it; released, it is the next one."""
    others = [
        int(r["doc_id"].partition("-S")[0][4:])
        for r in store.rows("discussion_docs")
        if r["doc_id"].startswith("DOC-") and r["doc_id"] != old
    ]
    number, highest = _number(old), max(others, default=0)
    after = max(current or 1, number + 1, highest + 1)
    if not release:
        return after
    if highest > number or after != number + 1:
        given = max(highest, after - 1)
        raise _refused(
            "number-not-last",
            f"{old} is not the last number given out (that is DOC-{given:04d}), so it "
            "cannot be released",
            "leave out --release-number: the number then stays with this document",
        )
    return number


def make_move(store, doc: str, parent: str, *, release: bool) -> Move:
    """What the command would do to the project as `store` holds it now."""
    row = store.get("discussion_docs", doc)
    target = store.get("discussion_docs", parent)
    _check(store, row, target)
    old, parent_id = row["doc_id"], target["doc_id"]
    parent_version = int(target["current_version_seq"])
    cited = store.conn.execute(
        "SELECT parent_version_seq, slot_no, child_version_seq FROM doc_supplements "
        "WHERE parent_doc_id=? AND child_doc_id=? "
        "ORDER BY child_version_seq DESC, slot_no",
        (parent_id, old),
    ).fetchall()
    held = next((c for c in cited if c[0] == parent_version), None)
    current = int(row["current_version_seq"])
    slot = f"S{held[1]:02d}" if held else doc_supplements.next_slot(store, parent_id)
    new = doc_ids.supplement_id(parent_id, slot)
    heads = {r["doc_id"]: r["current_sha256"] for r in store.rows("discussion_docs")}
    if new in heads:
        raise ResearchError(
            "CONFLICT",
            f"{new} is already a document, though no slot of {parent_id} holds it",
            exit_code=5,
            remediation="run `expnote check` on the project",
        )
    counters = dict(store.conn.execute("SELECT name, next_no FROM counters").fetchall())
    before = counters.get("doc")
    counters["doc"] = _next_number(store, old, before, release=release)
    scope = f"ann:doc:{old}"
    if scope in counters:
        counters[f"ann:doc:{new}"] = counters.pop(scope)
    page = project_ids.Page(old, new, METHODOLOGY_DOC, row["slug"], row["title"])
    return Move(
        old=old,
        new=new,
        title=row["title"],
        version=int(held[2]) if held else current,
        current=current,
        parent=parent_id,
        parent_version=parent_version,
        slot=slot,
        bound=held is not None,
        citations=len(cited),
        release=release,
        counter_before=before,
        plan=project_ids.Plan([page], counters, [], [], heads),
    )


def rewrites(store, rename: project_ids.Rename) -> list[dict]:
    """How many values of each column `project_ids.rewrite` changes, in its order."""
    conn = store.conn
    values = list(rename.values())
    marks = ",".join("?" for _ in values)
    found = [
        (
            table,
            column,
            conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {column} IN ({marks})", values
            ).fetchone()[0],
        )
        for table, column in project_ids.ID_COLUMNS
    ]
    for columns, change in (
        (project_ids.JSON_COLUMNS, rename.json),
        (project_ids.KEY_COLUMNS, rename.key),
    ):
        for table, column in columns:
            texts = conn.execute(
                f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL"
            )
            found.append(
                (table, column, sum(change(text) != text for (text,) in texts))
            )
    pins = store.meta_get(PINS_META)
    found.append(("meta", PINS_META, int(bool(pins) and rename.json(pins) != pins)))
    return [{"table": t, "column": c, "rows": n} for t, c, n in found if n]


def _aliases(store, move: Move) -> list[dict]:
    """The replaced ids of the document after the change. One leads elsewhere when
    another document has the id, or had it later."""
    out = [{"oldId": move.old, "newId": move.new, "leadsTo": move.new}]
    for was, now in doc_ids.alias_pairs(store.conn):
        if now == move.old and was != move.new:
            leads = doc_ids.current_id(store.conn, was)
            leads = move.new if leads == move.old else leads
            out.append({"oldId": was, "newId": move.new, "leadsTo": leads})
    return out


def _data(store, project_id: str, move: Move) -> dict:
    found, skipped = project_ids.mentions(store, move.plan, project_id)
    keep = ("store", "table", "column", "key", "count")
    owned = {"table": "doc_supplements", "column": "owned", "rows": move.citations}
    data = {
        "project": project_id,
        "docId": move.old,
        "title": move.title,
        "versionSeq": move.version,
        "newId": move.new,
        "address": move.address,
        "parent": move.parent,
        "parentVersion": move.parent_version,
        "slot": move.slot,
        "rewrites": [owned] * bool(move.citations)
        + rewrites(store, move.plan.rename),
        "rowsAdded": [
            *([] if move.bound else [{"table": "doc_supplements", "rows": 1}]),
            {"table": "doc_id_aliases", "rows": 1},
        ],
        "aliases": _aliases(store, move),
        # An older document that had the number too: the id leads to this one.
        "otherAliases": [
            {"oldId": was, "newId": now}
            for was, now in doc_ids.alias_pairs(store.conn)
            if was == move.old
        ],
        "releaseNumber": move.release,
        "counter": {
            "name": "doc",
            "before": move.counter_before,
            "after": move.plan.counters["doc"],
        },
        "mentions": [
            {k: m[k] for k in keep} for m in found if m["oldId"] == move.old
        ],
    }
    # The hash covers all that the dry run says, and the two texts.
    heads = [move.plan.heads[move.old], move.plan.heads[move.parent]]
    move.plan.hash = hashlib.sha256(
        json.dumps([data, heads], sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return {**data, "notScanned": skipped, "planHash": move.plan.hash}


def _warnings(move: Move) -> list[dict]:
    out = []
    if move.version < move.current:
        out.append(
            {
                "code": "SLOT_HOLDS_OLDER_VERSION",
                "message": f"{move.parent} cites version {move.version} of {move.old} "
                f"and stays on it; version {move.current} is newer. To show that one, "
                f"publish {move.parent} with a manifest entry {{slot: {move.slot}, "
                f"doc: {move.address}, version: {move.current}}}",
            }
        )
    if move.release:
        out.append(
            {
                "code": "NUMBER_RELEASED",
                "message": f"the next report takes {move.old}; from then on "
                f"{move.old} names that report and no longer leads to {move.address}. "
                "The texts listed under mentions are not changed and will name the "
                "new report",
            }
        )
    return out


def _carry_out(store, move: Move, *, keep: bool) -> list[str]:
    # Newer than every other alias, so that the id leads here also when another
    # document had it before.
    at = max([now_iso(), *(r["retired_at"] for r in store.rows("doc_id_aliases"))])
    return project_ids._in_transaction(
        store,
        move.plan,
        keep=keep,
        at=at,
        prepare=move.bind,
        event=(
            "doc",
            move.new,
            "supplement-move",
            {"docId": move.old},
            {
                "docId": move.new,
                "parent": move.parent,
                "parentVersion": move.parent_version,
                "slot": move.slot,
                # Read by `project_ids.kept_numbers`; an event without it kept
                # the number.
                "releaseNumber": move.release,
                "planHash": move.plan.hash,
            },
        ),
    )


def run_move(
    project: str | None,
    doc: str,
    parent: str,
    *,
    actor: str,
    release_number: bool = False,
    apply: bool = False,
    expected_plan_hash: str | None = None,
) -> CommandResult:
    """Dry run (exit 4), or `apply` the plan whose hash is `expected_plan_hash`."""
    from expnote.research.registry import open_project

    if apply and not expected_plan_hash:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "--apply needs --expected-plan-hash",
            exit_code=2,
            remediation="run the dry run, read it, and pass its data.planHash",
        )
    context = open_project(project)
    project_id = context.entry.id
    meta = {"project": project_id}
    if not apply:
        with project_ids._memory_copy(project_id) as store:
            move = make_move(store, doc, parent, release=release_number)
            data = _data(store, project_id, move)
            data["problems"] = _carry_out(store, move, keep=False)
        flag = " --release-number" if release_number else ""
        data["confirmCommand"] = (
            f"expnote {COMMAND} {move.old} --parent {move.parent}{flag} "
            f"--project {project_id} --agent {actor.removeprefix('agent:')} --apply "
            f"--expected-plan-hash {move.plan.hash}"
        )
        data["applied"] = False
        return CommandResult(
            data, _warnings(move), meta, exit_code=project_ids.DRY_RUN_EXIT
        )

    from expnote.research import annotation_store, discuss_cli
    from expnote.research.writeback import WriteContext, _append_audit, write_lock

    ctx = WriteContext.for_project(context, actor=actor)
    path = annotation_store.store_path(project_id)
    if not path.is_file():
        raise ResearchError(
            "NOT_FOUND", f"{project_id} has no annotation store", exit_code=3
        )
    with (
        write_lock(ctx),
        annotation_store.AnnotationStore.open(project_id, actor=actor) as store,
    ):
        move = make_move(store, doc, parent, release=release_number)
        data = _data(store, project_id, move)
        if move.plan.hash != expected_plan_hash:
            raise ResearchError(
                "CONFLICT",
                "the project changed since this plan was made (planHash "
                f"{move.plan.hash[:12]}, expected {expected_plan_hash[:12]})",
                exit_code=5,
                remediation="run the dry run again and review the new plan",
                details={"planHash": move.plan.hash},
            )
        warnings = _warnings(move)
        backup = project_ids._backup(store, move.plan)
        if problems := _carry_out(store, move, keep=True):
            raise ResearchError(
                "IDS_NOT_CONSISTENT",
                f"{len(problems)} problem(s) stop the change; nothing was written",
                exit_code=5,
                remediation="read data.problems of the dry run",
                details={"problems": problems[:20]},
            )
        try:
            _append_audit(
                ctx,
                {
                    "command": COMMAND,
                    "op": "doc-ids",
                    "path": path.name,
                    "address": "discussion_docs.doc_id",
                    "authorization": None,
                    "planHash": move.plan.hash,
                    "renamed": 1,
                    "docId": move.old,
                    "newId": move.new,
                    "backup": str(backup),
                },
            )
        except OSError as error:
            warnings.append(
                {
                    "code": "AUDIT_FAILED",
                    "message": f"SQLite committed; audit write failed: {error}",
                }
            )
    warnings += discuss_cli.sync_exports(context, ctx, COMMAND, actor=actor)
    data.update(applied=True, backup=str(backup), store=str(path))
    return CommandResult(data, warnings, meta)


def render(data: dict) -> str:
    counter = data["counter"]
    lines = [
        f'{data["docId"]} "{data["title"]}" (version {data["versionSeq"]})',
        f"  becomes {data['address']}, stored as {data['newId']}",
        f"  held by slot {data['slot']} of {data['parent']} version "
        f"{data['parentVersion']} (its current version)",
        "rows changed:",
        *(f"  {r['table']}.{r['column']}: {r['rows']}" for r in data["rewrites"]),
        "rows added:",
        *(f"  {r['table']}: {r['rows']}" for r in data["rowsAdded"]),
        "ids that lead to it afterwards:",
    ]
    for alias in data["aliases"]:
        elsewhere = alias["leadsTo"] != alias["newId"]
        lines.append(
            f"  {alias['oldId']} -> {data['address']}"
            + (f" (not used: it leads to {alias['leadsTo']})" if elsewhere else "")
        )
    lines += [
        f"  {a['oldId']} also was the id of {a['newId']}; it leads to "
        f"{data['address']}, the last document that had it"
        for a in data["otherAliases"]
    ]
    fate = (
        "is released: the next report takes it"
        if data["releaseNumber"]
        else "stays with this document: no later report takes it"
    )
    lines.append(
        f"counter doc: {counter['before']} -> {counter['after']} "
        f"({data['docId']} {fate})"
    )
    total = sum(m["count"] for m in data["mentions"])
    lines.append(f"mentions of {data['docId']} in text, not changed: {total}")
    lines += [
        f"  {project_ids._where(m)} x{m['count']}" for m in data["mentions"]
    ]
    lines += [f"  not searched: {text}" for text in data["notScanned"]]
    lines += [f"PROBLEM: {item}" for item in data.get("problems", [])]
    lines.append(f"planHash {data['planHash']}")
    if data.get("backup"):
        store = data["store"]
        lines += [
            f"applied; the store before it: {data['backup']}",
            "to undo it (later changes are lost too): stop the web server, delete "
            f"{store}-wal and {store}-shm,",
            f"and copy the backup over {store}",
        ]
    if data.get("confirmCommand"):
        lines.append(f"dry run; to apply: {data['confirmCommand']}")
    return "\n".join(lines)
