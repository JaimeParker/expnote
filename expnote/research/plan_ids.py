"""Plan-owned ids: a page of a plan is named by its plan, not by a DOC number.

`DOC-nnnn` ids are for methodology documents. A page that belongs to a plan is named
after the plan: evidence `EV-<plan id>-<n>`, its appendix `EV-<plan id>-<n>-A`;
results (`RES-<plan id>`), execution plans (`<plan id>-S<n>`) and plans carry their
id in the frontmatter. `name_page` gives a new page its id, which is stored; a page
that an earlier version stored under a DOC number keeps that number until
`expnote project ids` runs, and is shown under the id `derive_ids` gives it.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from expnote.research.doc_ids import is_doc_number

EVIDENCE_KINDS = ("evidence", "evidence-appendix")
PLAN_FAMILY = ("plan", "exec-plan", "result", *EVIDENCE_KINDS)


class EvidencePage(NamedTuple):
    """One stored evidence page or appendix, as `derive_ids` reads it."""

    doc_id: str  # `DOC-nnnn`, in creation order, or the plan-owned id it is stored by
    kind: str  # "evidence" | "evidence-appendix"
    plan: str | None = None  # evidence: the id of its plan
    parent: str | None = None  # appendix: the doc id of its evidence page


def _order(page: EvidencePage) -> tuple[int, str]:
    digits = re.search(r"\d+", page.doc_id)
    return (int(digits.group()) if digits else 0, page.doc_id)


def derive_ids(pages: Iterable[EvidencePage]) -> dict[str, str]:
    """`{doc_id: plan-owned id}` of a project's stored evidence pages.

    Ordering rule: the evidence pages of one plan are numbered 1, 2, ... by the
    number of their stored doc id (numerically, so by creation), whatever their
    status, title or cycle, and whatever order `pages` comes in. A single page is
    `-1` too. A new page takes the next number, so adding pages never renames one.

    An appendix takes its evidence page's id plus `-A`; when several appendices
    name the same page, the later ones (same order) are `-A2`, `-A3`, ... A page
    without a plan, or an appendix without a numbered page, gets no id.

    A page already stored under another id than a DOC number has that id, and no
    other page is given it.
    """
    ordered = sorted(pages, key=_order)
    out = {p.doc_id: p.doc_id for p in ordered if not is_doc_number(p.doc_id)}
    used = {ident.casefold() for ident in out}

    def take(names) -> str:
        name = next(n for n in names if n.casefold() not in used)
        used.add(name.casefold())
        return name

    for page in ordered:
        if page.kind == "evidence" and page.plan and page.doc_id not in out:
            prefix = f"EV-{page.plan}-"
            out[page.doc_id] = take(f"{prefix}{n}" for n in range(1, len(used) + 2))
    for page in ordered:
        parent = out.get(page.parent or "") if page.kind == EVIDENCE_KINDS[1] else None
        if parent and page.doc_id not in out:
            out[page.doc_id] = take(
                appendix_id(parent, n) for n in range(1, len(used) + 2)
            )
    return out


def appendix_id(parent: str, number: int) -> str:
    return f"{parent}-A{number if number > 1 else ''}"


# ---- naming a new page --------------------------------------------------------------


class PageFacts(NamedTuple):
    """What the id of a page is made from."""

    type: str  # its note type, or the registered kind of its document
    ident: str | None = None  # the id in its frontmatter
    plan: str | None = None  # the id of its plan
    parent: str | None = None  # an appendix: the plan-owned id of its evidence page


_UNSAFE = re.compile(r"""[\s\x00-\x1f\x7f<>:"/\\|?*#%\[\]]+""")
# The spellings of ids that are counted, not taken from a page.
_COUNTED = re.compile(r"(DOC|ANN|AN|RDOC|EV)-\d+.*", re.IGNORECASE)


def is_safe(ident: str) -> bool:
    """Whether `ident` can stand in a file name, a link and one segment of a URL
    path as it is. Letters of any script can."""
    return (
        bool(ident)
        and ident == unicodedata.normalize("NFC", ident).strip(".-")
        and not _UNSAFE.search(ident)
        and len(ident.encode("utf-8")) <= 200
    )


def counter_of(ident: str) -> tuple[str, int]:
    """The counter of an evidence or appendix id, and its number there."""
    parent, dash, number = ident.rpartition("-")
    if number.startswith("A") and (number[1:].isdigit() or number == "A"):
        return f"ev:{parent}", int(number[1:] or 1)
    return f"ev:{parent.removeprefix('EV-')}", int(number)


def safe_id(value: str | None) -> str | None:
    """`value` made safe (`is_safe`): runs of characters that cannot stay (spaces,
    `/`, `#`, `[`, ...) become `-`. None when nothing usable is left, or when it is
    spelled like an id that is counted (`DOC-12`)."""
    if not isinstance(value, str):
        return None
    text = _UNSAFE.sub("-", unicodedata.normalize("NFC", value).strip())
    text = text.strip(".-")
    while len(text.encode("utf-8")) > 200:
        text = text[:-1]
    return text if text and not _COUNTED.fullmatch(text) else None


def _free(base: str, taken: set[str]) -> str:
    """`base`, or `base-2`, `base-3`, ... when it is taken."""
    name, number = base, 1
    while name.casefold() in taken:
        number += 1
        name = f"{base}-{number}"
    return name


def _counted(family: str, render, taken: set[str], take) -> str:
    while True:
        name = render(take(family, 1))
        if name.casefold() not in taken:
            return name


def name_page(facts: PageFacts, *, taken: set[str], take) -> str:
    """The id a new page is stored under.

    - plan, execution plan, result: the id in its frontmatter (`safe_id`); a result
      without one is `RES-<plan>`; a taken id gets `-2`, `-3`, ...
    - evidence of a plan `EV-<plan>-<n>`, its appendix `EV-<plan>-<n>-A`, `-A2`, ...
    - evidence without a plan `EV-nnnn`, a Runs document `RDOC-nnnn`, and every
      other page (or a plan-family page without a usable id) `AN-nnnn`.

    `taken` holds the case-folded ids in use. `take(name, seed)` gives the next number
    of a counter, so the number of a deleted page is not given again."""
    kind, ident, plan, parent = facts
    plan = safe_id(plan)
    if kind in ("plan", "exec-plan", "result"):
        base = safe_id(ident) or (f"RES-{plan}" if kind == "result" and plan else None)
        if base:
            return _free(base, taken)
    if kind == EVIDENCE_KINDS[1] and parent:
        return _counted(f"ev:{parent}", lambda n: appendix_id(parent, n), taken, take)
    if kind in EVIDENCE_KINDS:
        if kind == "evidence" and plan:
            return _counted(f"ev:{plan}", lambda n: f"EV-{plan}-{n}", taken, take)
        return _counted("ev", lambda n: f"EV-{n:04d}", taken, take)
    if kind == "runs_doc":
        return _counted("rdoc", lambda n: f"RDOC-{n:04d}", taken, take)
    return _counted("an", lambda n: f"AN-{n:04d}", taken, take)


def note_facts(store, note, *, plan: str | None = None) -> PageFacts:
    """`PageFacts` of a parsed note that the store does not hold yet. Its plan and
    parent are looked up among the stored documents by the name its links give;
    `plan` says the plan's id when the caller knows it."""
    ident = note.get("id")
    ident = ident if isinstance(ident, str) and ident else None
    if plan is None and note.type in ("result", "evidence"):
        plan = _plan_ident(store, note.link_field("plan"))
    parent = None
    if note.type == EVIDENCE_KINDS[1]:
        row = _row_named(store, note.link_field("parent"), "evidence")
        if row is not None:
            parent = _stored_evidence(store).get(row["doc_id"])
    return PageFacts(note.type or "", ident, plan, parent)


def _row_named(store, cstem: str | None, kind: str) -> dict | None:
    from expnote.research.textkit import fold

    rows = [
        r
        for r in (store.rows("discussion_docs") if cstem else [])
        if r["topic_id"] is None
        and r["doc_kind"] == kind
        and fold(r["slug"] or "") == cstem
    ]
    return rows[0] if len(rows) == 1 else None


def _stored_note(store, row: dict):
    """The parsed current text of a stored page, else None."""
    from expnote.research.model import parse_note

    found = store.conn.execute(
        "SELECT body FROM doc_texts WHERE sha256=?", (row["current_sha256"],)
    ).fetchone()
    if found is None:
        return None
    name = f"{row['slug']}.md"
    text = bytes(found[0]).decode("utf-8-sig", errors="replace")
    return parse_note(PurePosixPath(name), name, text)


def _plan_ident(store, cstem: str | None) -> str | None:
    row = _row_named(store, cstem, "plan")
    if row is None:
        return None
    note = _stored_note(store, row)
    if note is None:  # held in a file: its note id was recorded
        return row.get("note_uid")
    value = note.get("id") if note.type == "plan" else None
    return value if isinstance(value, str) and value else None


def _stored_evidence(store) -> dict[str, str]:
    """`derive_ids` of the evidence pages of `store`, read from their texts. Pages
    stored under their own id need no text."""
    rows = [
        r
        for r in store.rows("discussion_docs")
        if r["topic_id"] is None and r["doc_kind"] == "evidence"
    ]
    pages = []
    for row in rows:
        if not is_doc_number(row["doc_id"]):
            pages.append(EvidencePage(row["doc_id"], "evidence"))
            continue
        if row.get("carrier") != "sqlite":
            continue
        note = _stored_note(store, row)
        if note is None:
            continue
        parent = _row_named(store, note.link_field("parent"), "evidence")
        pages.append(
            EvidencePage(
                row["doc_id"],
                note.type if note.type in EVIDENCE_KINDS else "evidence",
                _plan_ident(store, note.link_field("plan")),
                parent["doc_id"] if parent else None,
            )
        )
    return derive_ids(pages)


def taken_ids(store, facts: PageFacts) -> set[str]:
    """The case-folded ids that a new page with `facts` cannot be given: live and
    replaced document ids, the ids shown for pages still stored under a DOC number,
    and the ids of records (a plan page IS the plan of its id)."""
    rows = store.rows("discussion_docs")
    taken = {r["doc_id"] for r in rows}
    taken.update(
        r["note_uid"]
        for r in rows
        if r["topic_id"] is None and is_doc_number(r["doc_id"]) and r.get("note_uid")
    )
    if facts.type in EVIDENCE_KINDS:
        taken.update(_stored_evidence(store).values())
    present = {
        r[0]
        for r in store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if "doc_id_aliases" in present:
        taken.update(r["old_id"] for r in store.rows("doc_id_aliases"))
    if "records" in present:
        taken.update(
            rec_id
            for rec_id, kind in store.conn.execute("SELECT rec_id, kind FROM records")
            if not (kind == "plan" and facts.type == "plan")
        )
    return {ident.casefold() for ident in taken}


# ---- on a project view --------------------------------------------------------------


def evidence_ids(view) -> dict[str, str]:
    """`derive_ids` of the view's stored pages (computed once per view)."""
    if "plan_page_ids" not in view.cache:
        from expnote.research.entities import notes_of, plan_id_of

        pages = []
        for kind in EVIDENCE_KINDS:
            for note in notes_of(view, kind):
                if note.carrier != "sqlite":
                    continue
                parent = view.snapshot.note(note.link_field("parent") or "")
                pages.append(
                    EvidencePage(
                        note.doc_id,
                        kind,
                        plan_id_of(view, note),
                        parent.doc_id if parent is not None else None,
                    )
                )
        view.cache["plan_page_ids"] = derive_ids(pages)
    return view.cache["plan_page_ids"]


def page_id(view, note) -> str | None:
    """The plan-owned id of a plan-family page, else None: the id it is stored under,
    or, while that is a DOC number, the one its plan gives it.

    A file has no creation order to number it by, so evidence and appendices held in
    files keep their stem."""
    kind = view.snapshot.entity_type(note)
    if kind not in PLAN_FAMILY:
        return None
    if note.carrier == "sqlite" and note.doc_id and not is_doc_number(note.doc_id):
        return note.doc_id
    if kind in EVIDENCE_KINDS:
        return evidence_ids(view).get(note.doc_id) if note.doc_id else None
    value = note.get("id")
    return value if isinstance(value, str) and value else None


def _aliases(view) -> tuple[list[tuple[str, str]], set[str]]:
    """`doc_ids.alias_pairs` of the project's store, and the replaced ids that a live
    document has again (read once per view)."""
    if "doc_id_aliases" not in view.cache:
        from expnote.research import doc_ids
        from expnote.research.carriers import readonly_conn

        with readonly_conn(view.project_id) as conn:
            pairs = doc_ids.alias_pairs(conn) if conn else []
            live = doc_ids.live_ids(conn) if pairs else set()
        view.cache["doc_id_aliases"] = pairs, {old for old, _ in pairs} & live
    return view.cache["doc_id_aliases"]


def note_of_id(view, ident: str):
    """The stored page that `ident` names, else None: by the id it is stored under,
    by the plan-owned id it is shown under, or by an id that was replaced. As in
    `doc_ids.current_id`, a replaced id that a live document has again names that
    document, and one that two documents had names the last of them."""
    if "notes_by_doc_id" not in view.cache:
        names: dict = {}
        held = [n for n in view.snapshot.notes if n.carrier == "sqlite" and n.doc_id]
        by_id = {n.doc_id: n for n in held}
        pairs, reused = _aliases(view)
        for old, new in dict(pairs).items():
            if new in by_id and old not in reused:
                names[old.casefold()] = by_id[new]
        for doc_id, name in evidence_ids(view).items():
            names[name.casefold()] = by_id[doc_id]
        names.update((doc_id.casefold(), note) for doc_id, note in by_id.items())
        view.cache["notes_by_doc_id"] = names
    return view.cache["notes_by_doc_id"].get(ident.casefold())


def replaced_paths(view) -> dict[Path, object]:
    """`{listing path under a replaced id: the note that has it now}`. A receipt or
    an audit line written before `project ids` names a page by such a path, also when
    a methodology document has the number since: that one is not listed at a path."""
    from expnote.research.carriers import virtual_path

    base = view.context.resolved.project_dir
    by_id = {n.doc_id: n for n in view.snapshot.notes if n.carrier == "sqlite"}
    return {
        virtual_path(base, old): by_id[new]
        for old, new in _aliases(view)[0]
        if new in by_id
    }


def evidence_name(view, rel: str, stem: str) -> str:
    """What the Web UI address of the evidence page at vault path `rel` carries: its
    plan-owned id, or its stem when it has none."""
    match = re.search(r"@docs/([^/]+)\.md$", rel)
    return evidence_ids(view).get(match.group(1), stem) if match else stem


def shown_name(view, note) -> str | None:
    """What a reader sees where a stored plan-family page's path would stand: its
    plan-owned id (its stem when it has none). None for any other page, whose
    path is shown as it is."""
    if note.carrier != "sqlite" or view.snapshot.entity_type(note) not in PLAN_FAMILY:
        return None
    return page_id(view, note) or note.stem


def path_labels(view) -> dict[str, str]:
    """`{listing path: shown name}` of the stored plan-family pages, each path in
    its absolute, vault-relative and project-relative spelling."""
    out: dict[str, str] = {}
    for note in view.snapshot.notes:
        if name := shown_name(view, note):
            for path in (str(view.abs_path(note)), view.vault_rel(note), note.rel):
                out[path] = name
    return out


def relabel(text: str, labels: dict[str, str]) -> str:
    """`text` for a reader: every labelled `@docs/<doc id>.md` path replaced."""
    if "@docs/" not in text:
        return text
    for path in sorted(labels, key=len, reverse=True):
        text = text.replace(path, labels[path])
    return text


# ---- registered figures -------------------------------------------------------------


def registered_images(view, note, sha256: str | None = None) -> dict[str, str] | None:
    """`{file key: sha256}` of the figures snapshotted when this evidence page (or
    the page of this appendix) was registered, or None to use the indexed files.

    `sha256` names the text shown (default: the current one). Only a registered
    text has snapshots: its hash is a registered revision, or the label edit made on
    top of one (`labelDraft`, the rule `lifecycle._fresh` applies). An appendix has
    those of the last evidence revision that was registered with that text.
    """
    from expnote.research.workflow import identity

    kind = view.snapshot.entity_type(note)
    if kind not in EVIDENCE_KINDS or not view.context.entry.workflow:
        return None
    page = note
    if kind == EVIDENCE_KINDS[1]:
        page = view.snapshot.note(note.link_field("parent") or "")
        if page is None:
            return None
    state = view.cache["workflow"].get(identity(view.project_id, page), {})
    sha = sha256 or view.file_sha256(note.rel)
    revision = state.get("revision") if page is not note else sha
    draft = state.get("labelDraft") or {}
    if page is note and sha == draft.get("sha"):
        revision = draft.get("revision")
    archived = state.get("archivedEvidence", {})
    files = archived.get(revision)
    if page is not note and sha not in (files or {}).values():
        earlier = (f for f in reversed(archived.values()) if sha in f.values())
        files = next(earlier, None)
    return own_figures(view, _without_texts(files), note.doc_id) or None


def _without_texts(files) -> dict[str, str]:
    return {
        key: digest
        for key, digest in (files or {}).items()
        if Path(key).suffix.casefold() != ".md"
    }


def own_figures(view, files, doc_id: str | None) -> dict[str, str]:
    """`files` without the attachments of other pages: a receipt also names those of
    the page's appendix, which can have the same file names."""
    from expnote.research.attachments import KEY_PREFIX, page_ids

    return {
        key: sha
        for key, sha in files.items()
        if not doc_id
        or not key.startswith(KEY_PREFIX)
        or doc_id in page_ids(view, key.removeprefix(KEY_PREFIX).partition("/")[0])
    }


def archived_figures(states: dict[str, dict], drafts: dict[str, str], sha256: str):
    """The figures kept for the text `sha256` in any workflow state: of the evidence
    or result revision it is (`drafts`: a label edit -> the revision it was made on),
    or of the last evidence revision it was registered with as the appendix."""
    revisions = [sha256, *([drafts[sha256]] if sha256 in drafts else [])]
    for state in states.values():
        for kind in ("archivedEvidence", "revisionImages"):
            for revision in revisions:
                if files := _without_texts(state.get(kind, {}).get(revision)):
                    return files
    for state in states.values():
        for files in reversed(state.get("archivedEvidence", {}).values()):
            if sha256 in files.values():
                return _without_texts(files)
    return {}
