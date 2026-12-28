"""The annotatable-document model: one body selector per document kind.

Hierarchy: ``BaseDoc -> VersionedDoc -> AnnotatableDoc`` with leaves
``MethodologyDoc`` (the existing discussion documents; topic markup,
carried-open annotations, legacy anchors, section targeting and
decision/record cards stay methodology-only) and ``OverviewDoc`` (shared
plan/evidence/result/analysis behaviour: registry, publish-on-save
recording) specialised by ``PlanDoc``, ``EvidenceDoc``, ``ResultDoc`` and
``AnalysisDoc`` (vault notes typed ``research-analysis``/``research-guide``).

Frozen API (wave-2 contract)::

    load_document(view, kind, ident) -> BaseDoc
    doc.body() / doc.body_sha256()
    doc.annotation_payload(store, *, version=None)
    doc.record_version(store, *, expected_sha256)
    doc.create_annotation(store, *, body, anchor, expected_sha256, ...)
    doc.capabilities()

Classes are thin and request-bound: they never open their own connections
and never cache across requests. The caller holds the store transaction
for writes. A CLI obtains a view with `view_for_project` (or the existing
`open_view`) and a store with `AnnotationStore.open`, e.g.::

    with view_for_project(pid) as view:
        doc = load_document(view, "plan", "<plan-id>")
        with AnnotationStore.open(pid) as store, store.transaction():
            doc.record_version(store, expected_sha256=doc.body_sha256())

``load_document`` also accepts an optional ``store=`` keyword: with one, a
methodology document (whose row lives only in the annotation store) and an
Overview document addressed by its ``DOC-`` id resolve immediately.
"""

from __future__ import annotations

import difflib
import hashlib
import json
from urllib.parse import quote

from expnote.db import now_iso
from expnote.research import (
    agent_products,
    annotation_address,
    attachments,
    discussions,
    doc_capabilities,
    doc_ids,
    doc_kinds,
    entities,
    plan_ids,
)
from expnote.research.annotation_store import (
    ANNOTATION_INTENTS,
    amend_rev,
    annotation_awaiting,
    awaiting_agents,
    check_version_choice,
    conflict,
    dump,
    replies_by_annotation,
    review_pending,
    revision_shas,
    user_editable,
    version_choice_required,
)
from expnote.research.carriers import VIRTUAL_DIR, _amend_author
from expnote.research.carriers import _provenance as _provenance_of
from expnote.research.doc_kinds import (  # noqa: F401 - re-exported
    DISCUSSION_DOC_KINDS,
    OVERVIEW_DOC_KINDS,
)
from expnote.research.edits import decode_note, encode_note, frontmatter_end
from expnote.research.errors import ResearchError
from expnote.research.model import parse_note
from expnote.research.note_bodies import is_vault_owned, stored_body
from expnote.research.render import LinkResolver, page_url
from expnote.research.schemas import ANALYSIS_TYPES
from expnote.research.storage_paths import file_key as storage_file_key
from expnote.research.textkit import fold
from expnote.research.view import ProjectView, open_view

ANNOTATION_KINDS = ("comment", "edit_suggestion", "agent_question", "approval")


def _bad_value(message):
    return ResearchError("USAGE_BAD_VALUE", message, exit_code=2)


def _not_found(message):
    return ResearchError("NOT_FOUND", message, exit_code=3)


def annotation_routing(intent=None, category=None, *, author_type="user"):
    """The columns that say what an Overview or Runs annotation is for. It is
    published on save, so an `intent` (`ANNOTATION_INTENTS`) is the agent's at
    once; `category="note"` is the user's record-only note: it carries no
    intent, asks nothing of anyone and is settled from the start."""
    if intent is not None and intent not in ANNOTATION_INTENTS:
        raise _bad_value(f"intent must be one of {ANNOTATION_INTENTS}")
    if category not in (None, "read", "note"):
        raise _bad_value("category must be read or note")
    if category == "note":
        if author_type != "user":
            raise _bad_value("only the user keeps a record-only note")
        return {"category": "note", "status": "settled"}
    if intent is None:
        return {}
    # An ask is the user's question; an agent's own note never is one.
    return {
        "intent": intent,
        "ask": int(intent == "question" and author_type == "user"),
    }


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_anchor(value, *, null_section_ok=False):
    """The anchor a page sends, checked before anything is stored: an object
    whose `exact`, when present, is text and whose `sectionPath`, when present,
    is a list of heading strings. On an Overview or Runs document a `null`
    section path is refused (422) instead of failing inside the anchor
    matcher; the methodology asks (`null_section_ok`) read it as absent."""
    if not isinstance(value, dict):
        raise _bad_value("anchor must be an object")
    if "exact" in value and not isinstance(value["exact"], str):
        raise _bad_value("anchor.exact is text")
    if "sectionPath" in value:
        path = value["sectionPath"]
        if path is None and null_section_ok:
            return {k: v for k, v in value.items() if k != "sectionPath"}
        if not isinstance(path, list) or not all(isinstance(s, str) for s in path):
            raise _bad_value(
                "anchor.sectionPath is a list of headings (outermost first)"
            )
    return value


def current_version_seq(registered, history, current_sha):
    """The version number the live text stands at, by identity, never by sha
    alone: the head the sidecar points at when it holds this text, else the
    latest recorded version of it, else None (the text is not recorded).

    A -> B -> A is three versions and the live text is the third; version 1
    has the same sha but is a historical version."""
    if (
        registered
        and registered.get("current_sha256") == current_sha
        and registered.get("current_version_seq")
    ):
        return int(registered["current_version_seq"])
    seqs = [int(v["version_seq"]) for v in history if v["sha256"] == current_sha]
    return max(seqs) if seqs else None


def view_for_project(project_id, *, refresh=True):
    """A `ProjectView` for `project_id`; the caller owns (and closes) it.

    This is how the CLI obtains the `view` that `load_document` takes:
    ``with view_for_project(pid) as view: doc = load_document(...)``.
    """
    return open_view(project_id, refresh=refresh)



def _scope_string(scope):
    """The payload spelling of a scope: ``DOC-0042`` or ``topic:<id>``."""
    if scope is None:
        return None
    if scope.kind == "doc":
        return scope.id
    return f"topic:{scope.id}"


def serialize_annotation(store, row, replies=None, *, context_scope=None):
    """One annotation payload row: the stored row plus `awaiting`, the
    parsed `anchor`, its `replies`, and the address fields the frontend
    reads (`address`, `label`, `scope`, `localNo`, `legacyId`). `id` stays
    the internal global id. `label` is server-computed with the page's
    scope (`context_scope`; None: the row's own document): bare
    `ANN-<local>` inside its own scope, the full address elsewhere."""
    if replies is None:
        replies = replies_by_annotation(store, [row["id"]]).get(row["id"], [])
    if context_scope is None and row.get("doc_id"):
        context_scope = annotation_address.scope_for_doc(row["doc_id"])
    out = {
        **agent_products.with_author(row),
        "ask": bool(row.get("ask")),
        "awaiting": annotation_awaiting(row, replies),
        "awaitingAgents": awaiting_agents(row, replies),
        "anchor": json.loads(row["anchor_json"]) if row.get("anchor_json") else {},
        "replies": [agent_products.with_author(r) for r in replies],
        "notSent": review_pending(row),
        "userEditable": user_editable(store, row, replies),
        # The revision of its version the annotation was made on (0: the text
        # as published; an amendment fixes the version in place, rev 1, 2...).
        "anchorRev": int(row.get("anchor_rev") or 0),
    }
    try:
        out.update(
            discussions.annotation_address_fields(row, context_scope=context_scope)
        )
    except Exception:  # noqa: BLE001 - a row without scope identity keeps its id
        local_no = row.get("local_no")
        out["localNo"] = int(local_no) if local_no is not None else None
        out["legacyId"] = row["id"]
        out["scope"] = None
        out["address"] = row["id"]
        out["label"] = row["id"]
    return out


def serialize_annotations(store, rows, *, context_scope=None):
    """`serialize_annotation` for many rows, replies loaded in one query."""
    grouped = replies_by_annotation(store, [row["id"] for row in rows])
    return [
        serialize_annotation(
            store, row, grouped.get(row["id"], []), context_scope=context_scope
        )
        for row in rows
    ]


def earlier_open_annotations(store, doc_id, matched_seq, *, context_scope):
    """The unresolved published annotations of `doc_id` written on a version
    other than `matched_seq` (None: the current text is not recorded, so every
    one), newest version first. For the current page of Overview and Runs
    documents, which show them apart from the current ones."""
    if doc_id is None:
        return []
    from expnote.research import annotation_activity, discuss_web

    rows = [
        dict(row)
        for row in store.conn.execute(
            "SELECT * FROM annotations WHERE doc_id=? "
            "AND visibility='published' "
            "AND status NOT IN ('settled','dismissed') "
            "AND version_seq IS NOT NULL AND version_seq IS NOT ? "
            "ORDER BY version_seq DESC, local_no, number",
            (doc_id, matched_seq),
        )
    ]
    archived = discuss_web.ArchiveIndex(store).ids
    out = serialize_annotations(
        store,
        [row for row in rows if row["id"] not in archived],
        context_scope=context_scope,
    )
    for item in out:
        item["versionSeq"] = item["version_seq"]
    return annotation_activity.enrich_rows(store, out)


def _core_payload(
    *,
    kind,
    doc_id,
    registered,
    scope,
    sha256,
    version_seq,
    matched_version_seq,
    latest_recorded_sha,
    current_recorded,
    versions,
    annotations,
    carried_open,
    active_draft_batch,
    batches,
    batch_actions,
    topic_docs,
    capabilities,
    project_id,
):
    shown = next(
        (v for v in versions or () if v.get("version_seq") == version_seq), None
    )
    return {
        "kind": kind,
        "docId": doc_id,
        "registered": registered,
        "scope": {"kind": scope.kind, "id": scope.id} if scope else None,
        "addressPrefix": _scope_string(scope),
        "sha256": sha256,
        "versionSeq": version_seq,
        "matchedVersionSeq": matched_version_seq,
        "latestRecordedSha": latest_recorded_sha,
        "currentRecorded": current_recorded,
        "versions": versions,
        # The shown version's latest revision and its amendments (newest last).
        "amendRev": int((shown or {}).get("amendRev") or 0),
        "amends": list((shown or {}).get("amends") or ()),
        "annotations": annotations,
        "carriedOpen": carried_open,
        "activeDraftBatch": active_draft_batch,
        "batches": batches,
        "batchActions": batch_actions,
        "topic_docs": topic_docs,
        "capabilities": capabilities,
        "project_id": project_id,
    }


def needed_revisions(payload):
    """The earlier revisions of the shown version that an annotation of
    `payload` was made on (its `anchorRev` below the version's `amendRev`)."""
    head = int(payload.get("amendRev") or 0)
    revs = {int(a.get("anchorRev") or 0) for a in payload.get("annotations") or ()}
    return sorted(rev for rev in revs if rev < head)


def revision_html(store, payload, render, *, shown=None, project_id=None):
    """`{"<rev>": html}` for `needed_revisions(payload)`: the text each such
    annotation was made on, rendered by `render` (the function that rendered
    the page), so that the page can find where it was made and carry it to the
    text shown. `shown` turns a stored text into what the page shows (the body
    of a SQLite-carried note). Empty when no annotation needs it."""
    revs = needed_revisions(payload)
    doc_id, seq = payload.get("docId"), payload.get("versionSeq")
    if not revs or doc_id is None or seq is None:
        return {}
    shas = revision_shas(store.conn, doc_id, int(seq))
    out = {}
    for rev in revs:
        if rev not in shas:
            continue
        try:
            text = discussions.doc_text(store, shas[rev], project_id)
        except ResearchError:
            continue
        out[str(rev)] = render(shown(text) if shown else text)
    return out


class SqliteStored:
    """Read access to the content-addressed text of `doc_texts`."""

    def __init__(self, store):
        self.store = store

    def raw(self, sha256):
        row = self.store.conn.execute(
            "SELECT body FROM doc_texts WHERE sha256=?", (sha256,)
        ).fetchone()
        return bytes(row[0]) if row else None


def replace_body(stored: bytes, body: str) -> bytes:
    """`stored` (a whole note) with its body replaced: the frontmatter block
    is kept verbatim, as are the BOM and line-ending style of the note."""
    text, fmt = decode_note(stored)
    lines = text.split("\n")
    end = frontmatter_end(lines)
    head = "" if end is None else "\n".join(lines[: end + 1]) + "\n"
    new_body = body.replace("\r\n", "\n")
    if end is None and new_body.split("\n", 1)[0].lstrip("\ufeff").rstrip() == "---":
        # A note without metadata would read the submitted text back as
        # frontmatter on the next load: body-only editing never adds any.
        raise _bad_value(
            "the body cannot start with a frontmatter fence (---) in a note "
            "that has no frontmatter"
        )
    return encode_note(head + new_body, fmt)


class BaseDoc:
    """One document of a project, resolved against a `ProjectView`."""

    kind = "base"

    def __init__(self, view, ident, *, store=None):
        self.view: ProjectView = view
        self.ident = str(ident)
        self.store = store
        self.project_id = view.project_id if view is not None else None

    @classmethod
    def resolve(cls, view, ident, *, store=None):
        raise NotImplementedError

    # -- the one body selector -------------------------------------------
    def body(self) -> str:
        raise NotImplementedError

    def body_sha256(self) -> str:
        return _sha256(self.body())

    def registered_doc(self, store):
        """The `discussion_docs` row for this document, or None (read-only)."""
        return None

    def write_body(
        self, store, text, *, expected_sha256, actor, source, change_note="",
        amend=False,
    ) -> dict:
        """Write `text` (the whole note, frontmatter included) as the next
        version of a SQLite-carried document, or with `amend` as the next
        amendment of its current version: `{docId, versionSeq, amendRev,
        sha256, amended}`.

        Compare-and-swap on `expected_sha256` (CONFLICT, exit 5, when the
        document moved on); the new text lands in `doc_texts`, a `doc_versions`
        row records `source`/`change_note`, and `discussion_docs` points at it.
        The caller holds the store transaction.
        """
        from expnote.research.carriers import SqliteCarrier

        cached = self.registered_doc(store)
        if cached is None or cached.get("carrier") != "sqlite":
            raise ResearchError(
                "CARRIER_NOT_SQLITE",
                f"{self.ident} is not held in the SQLite store; its file is "
                "written through the write layer",
                exit_code=2,
            )
        # The cached row may predate another writer: the compare-and-swap and
        # every fact returned come from the live row, read inside the caller's
        # transaction.
        row = store.get("discussion_docs", cached["doc_id"])
        if hasattr(self, "_doc_row_cache"):
            self._doc_row_cache = row
        if row.get("carrier") != "sqlite":
            raise ResearchError(
                "CARRIER_NOT_SQLITE",
                f"{self.ident} is no longer held in the SQLite store",
                exit_code=5,
            )
        raw = text if isinstance(text, bytes) else text.encode("utf-8")
        if row.get("topic_id") is not None:
            # A Methodology document keeps its version invariants: the next
            # version inherits the supplement pins, and `disk_sha256` moves
            # only when the document is exported.
            if (
                expected_sha256 is not None
                and row["current_sha256"] != expected_sha256
            ):
                raise ResearchError(
                    "CONFLICT",
                    f"{row['doc_id']} changed since it was read (expected "
                    f"{expected_sha256[:12]}, now {row['current_sha256'][:12]})",
                    exit_code=5,
                    remediation="re-read the document and redo the edit on its "
                    "current text",
                    details={
                        "docId": row["doc_id"],
                        "expectedSha256": expected_sha256,
                        "currentSha256": row["current_sha256"],
                    },
                )
            carrier = SqliteCarrier(store, actor=actor)
            sha = carrier._store_text(raw)
            if sha == row["current_sha256"]:
                result = {
                    "docId": row["doc_id"],
                    "versionSeq": int(row["current_version_seq"]),
                    "amendRev": amend_rev(
                        store.conn, row["doc_id"], row["current_version_seq"]
                    ),
                    "sha256": sha,
                    "amended": False,
                }
            elif amend:
                done = store.amend_version(
                    row["doc_id"],
                    expected_sha256=expected_sha256,
                    sha256=sha,
                    note=change_note,
                    **_amend_author(actor),
                )
                result = {
                    "docId": row["doc_id"],
                    "versionSeq": done["versionSeq"],
                    "amendRev": done["amendRev"],
                    "sha256": sha,
                    "amended": True,
                }
            else:
                new = store.add_version(
                    row["doc_id"],
                    expected_version=expected_sha256,
                    sha256=sha,
                    inherit_supplements=True,
                    source=source,
                    change_note=change_note,
                    **_provenance_of(actor),
                )
                result = {
                    "docId": row["doc_id"],
                    "versionSeq": int(new["current_version_seq"]),
                    "amendRev": 0,
                    "sha256": sha,
                    "amended": False,
                }
        else:
            done = SqliteCarrier(store, actor=actor).write(
                row["doc_id"],
                raw,
                expected_sha256=expected_sha256,
                source=source,
                change_note=change_note,
                actor=actor,
                amend=amend,
            )
            result = {
                "docId": done["docId"],
                "versionSeq": done["versionSeq"],
                "amendRev": done.get("amendRev", 0),
                "sha256": done["sha256"],
                "amended": bool(done.get("amended")),
            }
        if hasattr(self, "_doc_row_cache"):  # what a later call compares against
            self._doc_row_cache = store.get("discussion_docs", row["doc_id"])
        return result

    def render(self, text, store=None):
        from expnote.research.render import render_markdown

        note = getattr(self, "note", None)
        attached = attachments.page_files(self.view, note.doc_id if note else None)
        return render_markdown(text, self.view, attached=attached)

    def outline(self, text=None):
        return []

    def header(self):
        return {"kind": self.kind, "ident": self.ident, "title": self.title()}

    def extra_panels(self):
        return {}

    def title(self):
        return self.ident

    def slug(self):
        return self.ident

    def note_uid(self):
        return None

    def source_locator(self):
        return self.ident

    def page_href(self, version=None, ann=None):
        return "#"

    def _href(self, *parts, version=None, ann=None):
        href = page_url(self.project_id, *[str(p) for p in parts])
        query = []
        if version is not None:
            query.append(f"v={quote(str(version), safe='')}")
        if ann is not None:
            query.append(f"ann={quote(str(ann), safe='')}")
        return href + ("?" + "&".join(query) if query else "")


class VersionedDoc(BaseDoc):
    """A document with recorded versions in the annotation store."""

    def registered_doc(self, store):
        """The `discussion_docs` row for this document, or None (read-only)."""
        raise NotImplementedError

    def doc_id_for(self, store):
        row = self.registered_doc(store)
        return row["doc_id"] if row else None

    def versions(self, store):
        doc_id = self.doc_id_for(store)
        if doc_id is None:
            return []
        return discussions.versions(store, doc_id)

    @staticmethod
    def pick_version(history, seq):
        """The recorded version `seq` of `history`; NOT_FOUND when absent."""
        row = next((v for v in history if v["version_seq"] == seq), None)
        if row is None:
            raise _not_found("document version not found")
        return row

    @staticmethod
    def version_annotations(store, doc_id, seq, *, ordered=False):
        """The annotation rows recorded on `doc_id` at version `seq`."""
        rows = [
            a
            for a in store.rows("annotations")
            if a.get("doc_id") == doc_id and a.get("version_seq") == seq
        ]
        if ordered:
            rows.sort(key=lambda a: (a.get("local_no") or 0, a.get("number") or 0))
        return rows

    def version_row(self, store, seq):
        row = next(
            (v for v in self.versions(store) if v["version_seq"] == seq), None
        )
        if row is None:
            raise _not_found(f"version {seq} not found")
        return row

    def version_text(self, store, seq):
        row = self.version_row(store, seq)
        return discussions.doc_text(store, row["sha256"], self.project_id)

    def selected(self, store, version=None):
        """The version row the payload shows (default: matched/current)."""
        history = self.versions(store)
        if version is not None:
            return self.version_row(store, version), history
        return (history[-1] if history else None), history

    def diff_payload(self, store, from_seq, to, sha=None):
        """`{unified, split, hunks, versions}` for v`from_seq` -> `to`.

        `to` is a version number or the string ``"current"`` (the live body
        of the leaf selector); with ``"current"`` the `sha` query value, when
        given, must still be the shown body's sha or the diff is refused as
        stale. Read-only: never records anything.
        """
        doc_id = self.doc_id_for(store)
        if doc_id is None:
            raise _not_found("document is not registered")
        history = discussions.versions(store, doc_id)
        by_seq = {v["version_seq"]: v for v in history}
        if from_seq not in by_seq:
            raise _not_found("version not found")
        if to == "current":
            after_text = self.body()
            if sha is not None and sha != _sha256(after_text):
                raise conflict("the shown body changed; reload before diffing")
            before_text = discussions.doc_text(
                store, by_seq[from_seq]["sha256"], self.project_id
            )
            result = _diff_texts(before_text, after_text, f"v{from_seq}", "current")
            to_value = "current"
        else:
            to_seq = int(to)
            result = discussions.diff(self.project_id, store, doc_id, from_seq, to_seq)
            to_value = to_seq
        return {
            **result,
            "split": result["hunks"],
            "versions": history,
            "from": from_seq,
            "to": to_value,
        }


def _diff_texts(before, after, from_label, to_label):
    """Same `{unified, hunks}` shape as `discussions.diff`."""
    before_lines = before.splitlines(keepends=True)
    after_lines = after.splitlines(keepends=True)
    hunks = []
    for group in difflib.SequenceMatcher(
        None, before_lines, after_lines
    ).get_grouped_opcodes(3):
        hunks.append(
            [
                {
                    "tag": tag,
                    "oldStart": i,
                    "oldEnd": j,
                    "newStart": k,
                    "newEnd": end,
                    "oldLines": before_lines[i:j],
                    "newLines": after_lines[k:end],
                }
                for tag, i, j, k, end in group
            ]
        )
    return {
        "unified": "".join(
            difflib.unified_diff(
                before_lines,
                after_lines,
                fromfile=from_label,
                tofile=to_label,
                lineterm="",
            )
        ),
        "hunks": hunks,
    }


class AnnotatableDoc(VersionedDoc):
    """A versioned document that carries annotations."""

    def annotation_payload(self, store, *, version=None) -> dict:
        raise NotImplementedError

    def record_version(self, store, *, expected_sha256):
        raise _bad_value(f"{self.kind} documents do not record versions")

    def create_annotation(
        self,
        store,
        *,
        body,
        anchor,
        expected_sha256,
        kind="comment",
        author_type="user",
        author_id="gui",
        author_model=None,
        origin="ui",
        intent=None,
        category=None,
    ):
        raise _bad_value(f"{self.kind} documents do not accept annotations here")


def load_document(view, kind, ident, *, store=None):
    """Resolve one document of `kind` (`methodology`, `plan`, `evidence`,
    `result`, `analysis`) by `ident`. Raises ResearchError NOT_FOUND /
    AMBIGUOUS. An optional `store` resolves methodology rows and Overview
    documents addressed by DOC id."""
    name = doc_kinds.class_name(kind)
    cls = globals().get(name) if name else None
    if cls is None:
        raise _bad_value(f"unknown document kind: {kind!r}")
    if (
        store is not None
        and kind != "methodology"
        and (row := _registered_row(store, kind, ident)) is not None
    ):
        # A SQLite-carried note has a virtual path, which need not spell the
        # row's file_key: only its doc_id names the row.
        if row.get("carrier") == "sqlite":
            hits = (n for n in view.snapshot.notes if n.doc_id == row["doc_id"])
        else:
            hits = (
                n
                for n in view.snapshot.notes
                if row.get("file_key") in _note_file_keys(view, n)
            )
        note = next(hits, None)
        if note is not None:
            return cls(view, ident, store=store, note=note, doc_row=row)
        if doc_ids.is_doc_number(str(ident).strip()):
            raise _not_found(f"no {kind} document: {ident}")
    return cls.resolve(view, ident, store=store)


def _registered_row(store, kind, ident):
    """The row of the registered `kind` document that a document id names, else
    None. A DOC number names nothing else, so an unknown one is refused."""
    named = doc_ids.current_id(store.conn, ident)
    row = store.get("discussion_docs", named) if named else None
    if row is not None and row["doc_kind"] == kind:
        return row
    if doc_ids.is_doc_number(str(ident).strip()):
        raise _not_found(f"no {kind} document: {ident}")
    return None


def _note_file_keys(view, note):
    """The file_key spellings that name `note`: the storage_paths key
    (current) and the bare vault-relative path (rows registered before
    the file_key standardisation)."""
    keys = []
    try:
        keys.append(storage_file_key(view.context.resolved, note.path))
    except Exception:  # noqa: BLE001 - a stub view keeps the legacy form
        pass
    keys.append(view.vault_rel(note))
    return keys


class MethodologyDoc(AnnotatableDoc):
    """An existing discussion document. Version selection, text, annotation
    queries and serialisation come from the shared base; carried-open
    computation, topic markup, legacy anchors, `sectionTarget` and the
    decision/record cards stay here (see `document_payload`)."""

    kind = "methodology"

    def __init__(self, view, ident, *, store=None, doc_row=None):
        super().__init__(view, ident, store=store)
        self._doc_row_cache = doc_row
        self.doc_id = (
            annotation_address.scope_for_doc(ident).id
            if str(ident).upper().startswith("DOC-")
            else str(ident)
        )

    @classmethod
    def resolve(cls, view, ident, *, store=None):
        doc = cls(view, ident, store=store)
        if store is not None:
            doc._doc_row_cache = store.get("discussion_docs", doc.doc_id)
            doc.doc_id = doc._doc_row_cache["doc_id"]
        return doc

    def _row(self, store):
        if self._doc_row_cache is None:
            self._doc_row_cache = store.get("discussion_docs", self.doc_id)
        return self._doc_row_cache

    def registered_doc(self, store):
        try:
            return self._row(store)
        except ResearchError:
            return None

    def doc_id_for(self, store):
        return self.doc_id

    def title(self):
        row = self._doc_row_cache
        return row["title"] if row else self.doc_id

    def source_locator(self):
        return self.doc_id

    def page_href(self, version=None, ann=None):
        return self._href("methodology", "doc", self.doc_id, version=version, ann=ann)

    def body(self):
        if self.store is None:
            raise _bad_value(
                "a methodology document's body needs its annotation store"
            )
        row = self._row(self.store)
        return discussions.doc_text(
            self.store, row["current_sha256"], self.project_id
        )

    def capabilities(self, store=None, **_facts):
        return doc_capabilities.page_capabilities(self.kind)

    def record_version(self, store, *, expected_sha256):
        row = self._row(store)
        if expected_sha256 != row["current_sha256"]:
            raise conflict("document SHA changed; reload before recording")
        return {
            "docId": self.doc_id,
            "versionSeq": int(row["current_version_seq"]),
            "sha256": row["current_sha256"],
            "created": False,
        }

    def _topic_docs(self, store, doc):
        # NULL-topic docs (Overview rows) never group together: with no real
        # topic there is no sibling set at all.
        if doc.get("topic_id") is None:
            return {}
        return {
            d["doc_id"]: d
            for d in store.rows("discussion_docs")
            if d.get("topic_id") == doc["topic_id"]
            and d.get("doc_kind") in DISCUSSION_DOC_KINDS
        }

    def _carried_rows(self, store, doc, seq, topic_docs):
        if not topic_docs:
            return []
        carried = []
        for a in store.rows("annotations"):
            if (
                a.get("visibility") != "published"
                or a.get("status") not in ("open", "needs_research")
                or a.get("confirmation") == "corrected"
                or a.get("doc_id") not in topic_docs
            ):
                continue
            own = a["doc_id"] == self.doc_id
            if own:
                include = a["version_seq"] < seq or (
                    a.get("origin") == "external_edit"
                    and a["version_seq"] != seq
                    and seq == doc["current_version_seq"]
                )
            else:
                include = topic_docs[a["doc_id"]]["created_at"] < doc["created_at"]
            if include:
                carried.append((a, own))
        return carried

    def annotation_payload(self, store, *, version=None):
        doc = self._row(store)
        history = discussions.versions(store, self.doc_id)
        seq = version or int(doc["current_version_seq"])
        selected = self.pick_version(history, seq)
        ann_rows = self.version_annotations(store, self.doc_id, seq)
        topic_docs = self._topic_docs(store, doc)
        carried_rows = self._carried_rows(store, doc, seq, topic_docs)
        context_scope = annotation_address.scope_for_doc(self.doc_id)
        anns = serialize_annotations(store, ann_rows, context_scope=context_scope)
        carried = []
        carried_serialised = serialize_annotations(
            store, [a for a, _ in carried_rows], context_scope=context_scope
        )
        for (a, own), serialised in zip(carried_rows, carried_serialised, strict=True):
            carried.append(
                {
                    **serialised,
                    "versionSeq": a["version_seq"],
                    "docId": a["doc_id"],
                    "fromThisDocument": own,
                }
            )
        from expnote.research import annotation_markup, discuss_web

        payload = _core_payload(
            kind=self.kind,
            doc_id=self.doc_id,
            registered=True,
            scope=context_scope,
            sha256=selected["sha256"],
            version_seq=int(seq),
            matched_version_seq=int(seq),
            latest_recorded_sha=history[-1]["sha256"] if history else None,
            current_recorded=True,
            versions=history,
            annotations=anns,
            carried_open=carried,
            active_draft_batch=None,
            batches=[],
            batch_actions=[],
            topic_docs=list(topic_docs.values()),
            capabilities=self.capabilities(),
            project_id=self.project_id,
        )
        markup = discuss_web.TopicMarkup(self.view)
        return annotation_markup.render_rows(payload, markup)

    def document_payload(self, store, *, version=None, section=None):
        """The full legacy discussion-document payload (superset of what
        `discuss_web.document()` returned): the shared core above plus the
        rendered HTML, topic markup, batches, legacy-anchor translation,
        `sectionTarget`, linked decisions, citing records and reader
        activity."""
        from expnote.research import annotation_activity, discuss_web
        from expnote.research.methodology_views import document_records
        from expnote.research.render import (
            locate_anchor_in_html,
            render_discussion,
            translate_legacy_anchors,
        )

        doc = self._row(store)
        core = self.annotation_payload(store, version=version)
        seq = core["versionSeq"]
        history = core["versions"]
        selected = next(v for v in history if v["version_seq"] == seq)
        text = discussions.doc_text(store, selected["sha256"], self.project_id)
        archive = discuss_web.ArchiveIndex(store)
        anns = [
            {**a, "archived": a["id"] in archive.ids} for a in core["annotations"]
        ]
        carried = [
            {**a, "archived": a["id"] in archive.ids} for a in core["carriedOpen"]
        ]
        previous = next((v for v in history if v["version_seq"] == seq - 1), None)
        banner = (
            None
            if previous is None
            else {
                "versionSeq": seq - 1,
                "sha256": previous["sha256"],
                "annotationCount": previous["annotation_count"],
                "openCount": sum(a["fromThisDocument"] for a in carried),
            }
        )
        batches = [
            b
            for b in store.rows("review_batches")
            if b.get("doc_id") == self.doc_id
            and b.get("version_seq") == seq
            and b.get("status") == "draft"
        ]
        published_batches = discuss_web.batch_views(store, [self.doc_id], seq)
        records = document_records(store, self.view.context, self.doc_id, seq, text)
        topic_docs = {d["doc_id"]: d for d in core["topic_docs"]}
        from expnote.research import doc_supplements

        supplements = doc_supplements.list_for(store, self.doc_id, seq)
        render_options = {
            "context_scope": annotation_address.scope_for_doc(self.doc_id),
            "supplements": supplements,
            "doc_id": self.doc_id,
            "version_seq": seq,
            "attached": attachments.page_files(self.view, self.doc_id, version=seq),
        }
        rendered = render_discussion(text, self.view, store, **render_options)
        revisions = revision_html(
            store,
            core,
            lambda older: render_discussion(older, self.view, store, **render_options),
            project_id=self.project_id,
        )
        linked = [
            archive.mark(d, d["id"])
            for d in discuss_web.linked_decisions(
                store, self.doc_id, text, html=rendered
            )
        ]
        where = None
        if section:
            anchor = (
                section
                if section.startswith(("\u00a7", '"'))
                else "\u00a7" + section
            )
            where = {
                "anchor": section,
                **locate_anchor_in_html(rendered, anchor),
            }

        def _is_legacy_text_anchor(ann):
            anchor = ann.get("anchor") or {}
            if not isinstance(anchor, dict):
                return False
            try:
                layout = int(anchor.get("anchorLayout", 1))
            except (TypeError, ValueError):
                layout = 1
            if layout >= 2:
                return False
            return bool(anchor.get("exact")) or isinstance(
                anchor.get("startOffset", anchor.get("start")), (int, float)
            )

        if any(_is_legacy_text_anchor(a) for a in anns):
            legacy_rendered = render_discussion(
                text, self.view, store, normalize_lists=False, **render_options,
            )
            if legacy_rendered != rendered:
                mapped = translate_legacy_anchors(
                    legacy_rendered,
                    rendered,
                    [(a.get("anchor") or {}) for a in anns],
                )
                for ann, resolved in zip(anns, mapped, strict=True):
                    if resolved is not None:
                        ann["resolvedAnchor"] = resolved
        markup = discuss_web.TopicMarkup(self.view)
        for item in linked:
            markup.decision(item)
        for item in [doc, *topic_docs.values()]:
            markup.fields(item, markup.label, "title")
        self._add_reader_activity(store, [*anns, *carried])
        return {
            **doc,
            **core,
            "round_id": doc.get("topic_id"),
            "html": rendered,
            "revisionHtml": revisions,
            "role": doc_supplements.shown_kind(
                doc, doc_supplements.owned_ids(store)
            ),
            "supplements": supplements,
            "attachments": attachments.listing(self.view, self.doc_id, version=seq),
            "supplementParents": doc_supplements.parents_for(store, self.doc_id, seq),
            "anchorLayout": 2,
            "topic_docs": core["topic_docs"],
            "versionSeq": seq,
            "sha256": selected["sha256"],
            "provenance": selected,
            "versions": history,
            "previousVersionBanner": banner,
            "annotationIndex": discussions.annotation_index(
                text, store, strict=False
            ),
            "annotations": anns,
            "activeDraftBatch": batches[0] if batches else None,
            "batchActions": discuss_web.dialog_actions(store),
            "batches": published_batches,
            "carriedOpen": carried,
            "decisions": linked,
            "records": records,
            "sectionTarget": where,
            "annotationActivity": annotation_activity.activity(
                store, doc_id=self.doc_id
            ),
        }

    def _add_reader_activity(self, store, rows):
        """Reader activity (workflow v2 D) on the page's rows: unread and
        outcomes, and `canRecall` on an open ask (only methodology declares
        drafts, so only its asks go back to one)."""
        from expnote.research import annotation_activity
        from expnote.research import methodology_store as ms

        annotation_activity.enrich_rows(store, rows)
        recallable = None
        for row in rows:
            if row.get("ask") and row["status"] == "open":
                if recallable is None:
                    recallable = ms.recallable_ask_ids(store, self.doc_id)
                row["canRecall"] = row["id"] in recallable


class OverviewDoc(AnnotatableDoc):
    """Shared Overview behaviour (plan/evidence/result/analysis): the doc
    registers lazily in the annotation store (`ensure_doc`), versions record
    only on write (`ensure_version`), annotations publish on save with a
    NULL topic, and `decide`/batches are refused by capability. Reads never
    write: `registered_doc` is a read-only lookup."""

    def __init__(self, view, ident, *, store=None, note=None, doc_row=None):
        super().__init__(view, ident, store=store)
        self.note = note
        self._doc_row_hint = doc_row

    # -- carrier ----------------------------------------------------------
    def carried_doc_id(self):
        """The doc id of a SQLite-carried note (`@docs/<doc_id>.md`), else None."""
        note = self.note
        if note is not None and note.carrier == "sqlite":
            return note.doc_id
        return None

    def is_carried(self) -> bool:
        return self.carried_doc_id() is not None

    def carried_text(self):
        """The stored text of a SQLite-carried note as the index holds it: no
        workflow overlay, so its hash is the stored version's."""
        note = self.note
        try:
            row = self.view.conn.execute(
                "SELECT n.fm_raw, n.body FROM notes n JOIN files f "
                "ON n.file_id=f.id WHERE f.rel=?",
                (self.view.vault_rel(note),),
            ).fetchone()
        except Exception:  # noqa: BLE001 - a stub view in unit tests
            row = None
        return row[0] + row[1] if row else note.text

    def body_sha256(self):
        """Carried documents are identified by the sha of their stored text."""
        if self.is_carried():
            try:
                return self.view.file_sha256(self.note.rel) or _sha256(self.body())
            except Exception:  # noqa: BLE001 - a stub view in unit tests
                return _sha256(self.body())
        return _sha256(self.body())

    # -- registry ---------------------------------------------------------
    def registered_doc(self, store):
        if self._doc_row_hint is not None:
            return self._doc_row_hint
        if store is None:
            return None
        carried = self.carried_doc_id()
        if carried is not None:
            try:
                return store.get("discussion_docs", carried)
            except ResearchError:
                return None
        for ref in (
            self.source_locator(),
            self._legacy_locator(),
            self.note_uid(),
            self.slug(),
        ):
            if not ref:
                continue
            row = store.doc_for_ref(ref, kind=self.kind)
            if row is not None and row.get("doc_kind") == self.kind:
                return row
        return None

    def ensure_registered(self, store):
        """Register (or relink) this document. Caller holds a write tx."""
        existing = self.registered_doc(store)
        if existing is not None and existing.get("carrier") == "sqlite":
            return existing
        if existing is not None and existing.get("file_key") == self.source_locator():
            # Still let ensure_doc relink by note_uid when it applies.
            if self.note_uid() is None:
                return existing
        return store.ensure_doc(
            self.kind,
            file_key=self.source_locator(),
            title=self.title(),
            slug=self.slug(),
            note_uid=self.note_uid(),
            disk_sha256=self._disk_sha256(),
            facts=self._id_facts(),
        )

    def _id_facts(self):
        """What the id of this document is made from, on its first registration."""
        note, view = self.note, self.view
        if note is None:
            return plan_ids.PageFacts(self.kind, self.note_uid())
        parent = view.snapshot.note(note.link_field("parent") or "")
        own = note.get("id")
        return plan_ids.PageFacts(
            view.snapshot.entity_type(note) or self.kind,
            own if isinstance(own, str) else None,
            entities.plan_id_of(view, note),
            plan_ids.page_id(view, parent) if parent is not None else None,
        )

    def _disk_sha256(self):
        note = self.note
        if note is None or self.is_carried():
            return ""
        try:
            return self.view.file_sha256(note.rel) or ""
        except Exception:  # noqa: BLE001 - a stub view in unit tests
            return ""

    # -- shared leaf facts --------------------------------------------------
    def title(self):
        note = self.note
        if note is None:
            return self.ident
        value = note.get("title")
        return str(value) if value else note.stem

    def slug(self):
        return self.note.stem if self.note is not None else self.ident

    def _legacy_locator(self):
        if self.note is None:
            return None
        try:
            return self.view.vault_rel(self.note)
        except Exception:  # noqa: BLE001 - a stub view
            return None

    def source_locator(self):
        # The discussion_docs.file_key spelling (storage_paths.file_key:
        # `@vault/…`, `@discuss/…` or material-relative), so doctor and
        # doc_for_ref resolve a registered Overview doc to its note. A
        # SQLite-carried note keeps the key its row was registered under.
        if self.note is not None and self.is_carried():
            if self._doc_row_hint is not None:
                return self._doc_row_hint["file_key"]
            return f"{VIRTUAL_DIR}/{self.note.path.name}"
        if self.note is not None:
            try:
                return storage_file_key(
                    self.view.context.resolved, self.note.path
                )
            except Exception:  # noqa: BLE001 - a stub view in unit tests
                return self._legacy_locator() or self.ident
        return self.ident

    def outline(self, text=None):
        if self.note is None:
            return []
        return entities.outline(self.note)

    # -- capabilities / payload ---------------------------------------------
    def doc_facts(self, *, historical=False):
        """The per-document states that lock an edit (see `doc_capabilities`)."""
        note = self.note
        status = ""
        if note is not None:
            raw = note.get("status")
            status = str(raw).strip().lower() if raw else ""
        return {
            "carrier": "sqlite" if self.is_carried() else "file",
            "status": status,
            "frozen": status in doc_capabilities.FROZEN_STATUSES,
            "historical": historical,
        }

    def capabilities(self, store=None, *, historical=False):
        return doc_capabilities.page_capabilities(
            self.kind, store=store, facts=self.doc_facts(), historical=historical
        )

    def annotation_payload(self, store, *, version=None):
        registered = self.registered_doc(store)
        doc_id = registered["doc_id"] if registered else None
        history = discussions.versions(store, doc_id) if doc_id else []
        current_sha = self.body_sha256()
        current_seq = current_version_seq(registered, history, current_sha)
        if version is not None:
            selected = self.pick_version(history, version)
            shown_sha = selected["sha256"]
            version_seq = int(version)
            matched_seq = int(version)
        else:
            shown_sha = current_sha
            matched_seq = current_seq
            version_seq = matched_seq
        current_recorded = current_seq is not None
        # A requested version is historical by its identity (its number), not
        # by its text: after A -> B -> A, version 1 shows the live text and is
        # still the old version.
        readonly = version is not None and (
            current_seq is None or int(version) != current_seq
        )
        ann_rows = []
        if doc_id is not None and matched_seq is not None:
            ann_rows = self.version_annotations(
                store, doc_id, matched_seq, ordered=True
            )
        context_scope = (
            annotation_address.scope_for_doc(doc_id) if doc_id else None
        )
        caps = self.capabilities(store, historical=readonly)
        from expnote.research import annotation_activity, annotation_markup, discuss_web

        serialized = serialize_annotations(
            store, ann_rows, context_scope=context_scope
        )
        if serialized:
            annotation_activity.enrich_rows(store, serialized)
        payload = _core_payload(
            kind=self.kind,
            doc_id=doc_id,
            registered=registered is not None,
            scope=context_scope,
            sha256=shown_sha,
            version_seq=version_seq,
            matched_version_seq=matched_seq,
            latest_recorded_sha=history[-1]["sha256"] if history else None,
            current_recorded=current_recorded,
            versions=history,
            annotations=serialized,
            carried_open=[],
            active_draft_batch=None,
            batches=[],
            batch_actions=[],
            topic_docs=[],
            capabilities=caps,
            project_id=self.project_id,
        )
        # What the page calls the document where a DOC number would stand.
        payload["pageLabel"] = (
            plan_ids.shown_name(self.view, self.note) if self.is_carried() else None
        )
        payload["earlierOpen"] = (
            []
            if readonly
            else earlier_open_annotations(
                store, doc_id, matched_seq, context_scope=context_scope
            )
        )
        payload["annotationActivity"] = annotation_activity.page_activity(
            store, doc_id
        )
        markup = discuss_web.TopicMarkup(self.view)
        return annotation_markup.render_rows(payload, markup)

    def shown_stored(self, text):
        """What the page shows of a stored text of this document: a carried
        document stores the whole note, and the page shows its body."""
        if self.is_carried():
            return parse_note(self.note.path, self.note.rel, text).body
        return text

    def shown_revision(self, store, doc_id, version_seq, text):
        """`(rev, stored text)` of the revision of version `version_seq` the
        live page shows (`text`: its latest). That is the latest, unless the
        page shows an earlier one: a workflow note shows its reviewed revision
        (`workflow.virtual_note`), which an amendment since leaves on the page.
        Found by comparing what the page shows of each revision."""
        shas = revision_shas(store.conn, doc_id, version_seq)
        head = max(shas, default=0)
        page = self.shown_text(store)
        if not head or self.shown_stored(text) == page:
            return head, text
        for rev in sorted(shas, reverse=True)[1:]:
            try:
                earlier = discussions.doc_text(store, shas[rev], self.project_id)
            except ResearchError:
                continue
            if self.shown_stored(earlier) == page:
                return rev, earlier
        return head, text

    def shown_text(self, store, version=None):
        """The text a page shows: the live body, or recorded v`version`.

        A carried document stores the whole note; the page shows its body."""
        if version is None:
            return self.note.body if self.is_carried() else self.body()
        text = self.version_text(store, version)
        if self.is_carried():
            return parse_note(self.note.path, self.note.rel, text).body
        return text

    # -- writes (caller holds the transaction) --------------------------------
    def edit_body(
        self, store, *, body, expected_sha256, actor="gui", change_note="",
        folder=None, mode=None, choice_required=None,
    ):
        """Replace the body of a SQLite-carried document, keeping its
        frontmatter byte for byte (the Web editor never sees or rewrites it).

        Refused (`EDIT_DISABLED` / `DOC_LOCKED`) when the effective switch or
        a per-document lock forbids it; `CONFLICT` when `expected_sha256` is
        not the stored text's. The pre-image stays in `doc_texts` and the new
        version records `source='edit'`, so an annotation made before the edit
        stays on the version it was written on. `folder`: the body was read from a
        file there (a publication of the page, `attachments.attach_text`).
        `mode`: `amend` fixes the current version in place (its number and
        annotations stay), `new-version` writes the next version. It is
        required once the document has a recorded version and the body
        changes: `choice_required()` (default: the Web UI's wording) is the
        refusal (VERSION_CHOICE_REQUIRED).
        """
        if not isinstance(body, str):
            raise _bad_value("body must be text")
        caps = self.capabilities(store)
        denied = doc_capabilities.deny_edit(caps, self.ident)
        if denied is not None:
            raise denied
        row = self.registered_doc(store)
        if row is None or row.get("carrier") != "sqlite":
            raise ResearchError(
                "DOC_LOCKED",
                f"{self.ident} is not held in the SQLite store",
                exit_code=7,
                details={"editLock": "carrier_not_sqlite"},
            )
        live = store.get("discussion_docs", row["doc_id"])
        stored = SqliteStored(store).raw(live["current_sha256"])
        if stored is None:
            raise ResearchError(
                "CONFLICT", f"{row['doc_id']} has no stored text", exit_code=5
            )
        raw = replace_body(stored, body)
        mode = check_version_choice(mode)
        if (
            mode is None
            and live.get("current_version_seq")
            and raw != stored
            and expected_sha256 == live["current_sha256"]
        ):
            raise (choice_required or _web_choice_required)(live["doc_id"])
        # Where the current version's annotations stand once it is amended.
        effects = (
            amend_preview(store, self.project_id, live["doc_id"], stored, raw)
            if mode == "amend" and live.get("current_version_seq") and raw != stored
            else None
        )
        done = self.write_body(
            store,
            raw,
            expected_sha256=expected_sha256,
            actor=actor,
            source="edit",
            change_note=change_note,
            amend=mode == "amend",
        )
        attached = attachments.attach_text(
            store,
            self.view.context,
            done["docId"],
            attachments.FileBytes.of(raw, folder),
            actor=actor,
            new_version=done["sha256"] != live["current_sha256"],
            before=None if folder else stored,
            view=self.view,
        )
        out = {**done, "beforeSha256": live["current_sha256"], **attached}
        if effects is not None:
            out["annotationsFollow"] = effects
        return out

    def record_version(
        self, store, *, expected_sha256, mode=None, choice_required=None,
        actor=None,
    ):
        """Record the live body as a version. Once the document has a recorded
        version, a body that is not its current text is recorded as `mode`
        says: `amend` (an amendment of the current version: its number and
        annotations stay) or `new-version`; with neither, `choice_required`
        (when given) refuses (VERSION_CHOICE_REQUIRED), else it is the next
        version. A body that is the current text returns its version; one
        that matches an earlier version's text is still recorded after the
        current version (the live text is what is recorded, relative to the
        current version, never an old version found by its sha)."""
        mode = check_version_choice(mode)
        text = self.body()
        sha = self.body_sha256()
        if expected_sha256 != sha:
            raise conflict("document body changed; reload before recording")
        doc = self.ensure_registered(store)
        live = store.get("discussion_docs", doc["doc_id"])
        changed = bool(live.get("current_version_seq")) and (
            live["current_sha256"] != sha
        )
        if changed and mode is None and choice_required is not None:
            raise choice_required(live["doc_id"])
        before = None
        if changed and mode == "amend":
            before = SqliteStored(store).raw(live["current_sha256"])
        author = _amend_author(actor) if actor else {"author_type": "system"}
        recorded = store.ensure_version(
            doc,
            sha256=sha,
            text=text,
            disk_sha256=self._disk_sha256() or None,
            append=changed and mode != "amend",
            amend=changed and mode == "amend",
            **{k: v for k, v in author.items() if v is not None},
        )
        out = {
            "docId": doc["doc_id"],
            "versionSeq": recorded["versionSeq"],
            "amendRev": recorded["amendRev"],
            "sha256": recorded["sha256"],
            "created": recorded["created"],
            "amended": bool(changed and mode == "amend" and recorded["created"]),
        }
        if before is not None:
            raw = text.encode("utf-8") if isinstance(text, str) else bytes(text)
            out["annotationsFollow"] = amend_preview(
                store, self.project_id, live["doc_id"], before, raw
            ) if out["amended"] else []
        return out

    def create_annotation(
        self,
        store,
        *,
        body,
        anchor,
        expected_sha256,
        kind="comment",
        author_type="user",
        author_id="gui",
        author_model=None,
        origin="ui",
        intent=None,
        category=None,
        author_product=None,
        version_seq=None,
    ):
        """Publish one annotation at once. `intent` is what the user wants of
        it: `question` (also an ask: the agent answers in the thread),
        `revision` (the agent revises the document, then replies), `research`
        (it looks into it and replies with what it found), `comment` (feedback)
        or None; `category="note"` keeps it as a record-only note.
        `version_seq` is the version the reader is looking at: the quote belongs
        to its text, so a recorded one is annotated (default: the live text)."""
        routing = annotation_routing(intent, category, author_type=author_type)
        if not isinstance(body, str) or not body.strip():
            raise _bad_value("nonempty body required")
        anchor = check_anchor(anchor)
        if kind not in ANNOTATION_KINDS:
            raise _bad_value(f"kind must be one of {ANNOTATION_KINDS}")
        if not self.capabilities(store)["annotate"]:
            raise ResearchError(
                "ANNOTATE_DISABLED",
                f"annotating {self.kind} documents is switched off",
                exit_code=7,
                remediation="the user turns it on in Settings > Project > "
                "Documents (this project) or Settings > Personal > Defaults "
                "(all projects), or with `expnote project doc-caps set`",
            )
        shown = next(
            (v for v in self.versions(store) if v["version_seq"] == version_seq), None
        )
        if shown is not None:
            text, sha = self.version_text(store, version_seq), shown["sha256"]
        else:
            text, sha = self.body(), self.body_sha256()
        if expected_sha256 != sha:
            raise conflict("document body changed; reload before annotating")
        doc = self.ensure_registered(store)
        recorded = (
            {
                "versionSeq": shown["version_seq"],
                "originalSha256": shown["original_sha256"],
                "amendRev": shown["amendRev"],
            }
            if shown is not None
            else store.ensure_version(
                doc, sha256=sha, text=text, disk_sha256=self._disk_sha256() or None
            )
        )
        if shown is None:
            # The quote was taken on the text the page shows, which may be an
            # earlier revision of the version than its latest.
            rev, text = self.shown_revision(
                store, doc["doc_id"], recorded["versionSeq"], text
            )
            recorded = {**recorded, "amendRev": rev}
        located = {
            **anchor,
            "path": self.source_locator(),
            "versionSeq": recorded["versionSeq"],
            "sha256": sha,
        }
        anchor_full = {
            **located,
            "source": discussions.source_locate(text, located),
        }
        reserved = store.reserve_annotation("doc", doc["doc_id"])
        at = now_iso()
        row = dict(
            reserved,
            topic_id=None,
            target="doc",
            doc_id=doc["doc_id"],
            version_seq=recorded["versionSeq"],
            # The version's own text; the revision of it the anchor is on.
            version_sha256=recorded["originalSha256"],
            anchor_rev=recorded["amendRev"],
            batch_id=None,
            round_no=None,
            kind=kind,
            origin=origin,
            visibility="published",
            status="open",
            user_rev=store.next_user_rev(),
            anchor_json=dump(anchor_full),
            body=body,
            author_type=author_type,
            author_id=author_id,
            author_model=author_model,
            author_product=(
                author_product or agent_products.current()
                if author_type == "agent"
                else None
            ),
            decision_scope=None,
            decision_number=None,
            created_at=at,
            updated_at=at,
            published_at=at,
            version=1,
        )
        row.update(routing)
        store.insert("annotations", row)
        store.event("annotation", row["id"], "create", None, row)
        return store.get("annotations", row["id"])


def _web_choice_required(doc_id):
    return version_choice_required(
        doc_id, amend_command="", new_command="", web=True
    )


def amend_preview(store, project_id, doc_id, before: bytes, after: bytes) -> list:
    """What an amendment from `before` to `after` does to the annotations of
    the current version of `doc_id` (`reanchor.amend_effects`), for a dry run."""
    from expnote.research import reanchor

    row = store.get("discussion_docs", doc_id)
    return reanchor.amend_effects(
        store,
        project_id,
        row["doc_id"],
        row["current_version_seq"],
        before.decode("utf-8-sig"),
        after.decode("utf-8-sig"),
    )


def _wrap_lookup(error, not_found_code):
    """Map a lookup error onto the frozen NOT_FOUND/AMBIGUOUS codes."""
    if error.code == "AMBIGUOUS_ID" or error.code.startswith("AMBIGUOUS"):
        return ResearchError(
            "AMBIGUOUS", error.message, exit_code=5, details=error.details
        )
    if error.code == not_found_code or error.code.endswith("NOT_FOUND"):
        return ResearchError(
            "NOT_FOUND", error.message, exit_code=3, details=error.details
        )
    return error


class PlanDoc(OverviewDoc):
    """Body selector (final plan §1.5): in a split layout the index note
    body for the plan's vault path when present, else the effective
    `find_plan` body; otherwise `find_plan().body` — the same selector the
    plan route uses today."""

    kind = "plan"

    @classmethod
    def resolve(cls, view, ident, *, store=None):
        try:
            note = entities.find_plan(view, ident)
        except ResearchError as error:
            if error.code != "PLAN_NOT_FOUND":
                raise _wrap_lookup(error, "PLAN_NOT_FOUND") from error
            # Exec-plans are registered under the `plan` kind too.
            try:
                note = entities.find_by_id(view, "exec-plan", ident)
            except ResearchError as exec_error:
                if exec_error.code == "NOT_FOUND":
                    raise _wrap_lookup(error, "PLAN_NOT_FOUND") from error
                raise _wrap_lookup(exec_error, "NOT_FOUND") from exec_error
        return cls(view, note.get("id") or ident, store=store, note=note)

    def note_uid(self):
        if self.note is None or not self.note.get("id"):
            return None
        return str(self.note.get("id"))

    def body(self):
        if self.is_carried():
            return self.carried_text()
        if self.view.context.entry.workflow:
            row = self.view.conn.execute(
                "SELECT n.body FROM notes n JOIN files f ON n.file_id=f.id "
                "WHERE f.rel=?",
                (self.view.vault_rel(self.note),),
            ).fetchone()
            if row:
                return row["body"]
        return self.note.body

    def capabilities(self, store=None, *, historical=False):
        """An approved plan is not edited but revised: `revise` says so (true when
        the edit switch lets the Web editor propose a revision). Exec-plans, which
        share this class, never have it."""
        caps = super().capabilities(store, historical=historical)
        from expnote.research.plan_revise import REVISABLE

        if (
            caps["editLock"] == "status_not_draft"
            and self.note.type == "plan"
            and self.note.get("status") in REVISABLE
        ):
            facts = {**self.doc_facts(historical=historical), "status": "draft"}
            switch = doc_capabilities.resolve(self.kind, store=store, facts=facts)
            caps["revise"] = switch["edit"]
        return caps

    def page_href(self, version=None, ann=None):
        ident = self.note_uid() or self.ident
        return self._href("plan", ident, version=version, ann=ann)


class EvidenceDoc(OverviewDoc):
    """Body selector §1.5: the source note body (`virtual_note` skips the
    overlay for evidence)."""

    kind = "evidence"

    @classmethod
    def resolve(cls, view, ident, *, store=None):
        try:
            note = entities.find_by_id(view, "evidence", ident)
        except ResearchError as error:
            raise _wrap_lookup(error, "NOT_FOUND") from error
        return cls(view, note.stem, store=store, note=note)

    def body(self):
        return self.carried_text() if self.is_carried() else self.note.body

    def page_href(self, version=None, ann=None):
        name = self.ident
        if self.note:
            name = plan_ids.page_id(self.view, self.note) or self.note.stem
        return self._href("ev", name, version=version, ann=ann)


class _IndexedNoteDoc(OverviewDoc):
    """Result/analysis leaves: resolve through the index note rows, exactly
    as `note_page` does (`LinkResolver.row` + the stored body)."""

    @classmethod
    def _candidates(cls, view, ident):
        resolver = LinkResolver(view, False)
        row = resolver.row(ident)
        return resolver, row

    def _stored_body(self):
        if self.is_carried():
            return self.carried_text()
        resolver, row = self._candidates(self.view, self.ident)
        fallback = self.note.body if self.note is not None else ""
        if row is None:
            return fallback
        return stored_body(self.view, row["file_id"], fallback)

    def _effective_note(self):
        return self.note


class ResultDoc(_IndexedNoteDoc):
    """Body selector §1.5: `stored.body`, the default source-body view only
    (`?review=1` is not annotatable and never reaches this selector)."""

    kind = "result"

    @classmethod
    def resolve(cls, view, ident, *, store=None):
        try:
            note = entities.find_by_id(view, "result", ident)
        except ResearchError as error:
            raise _wrap_lookup(error, "NOT_FOUND") from error
        return cls(view, note.stem, store=store, note=note)

    def note_uid(self):
        if self.note is None:
            return None
        value = self.note.get("id") or self.note.get("record_id")
        return str(value) if value else None

    def body(self):
        return self._stored_body()

    def page_href(self, version=None, ann=None):
        stem = self.note.stem if self.note else self.ident
        return self._href("note", stem, version=version, ann=ann)


class AnalysisDoc(_IndexedNoteDoc):
    """Vault analysis notes (`type: research-analysis` / `research-guide`).
    Body selector §1.5: the index `_current` body, vault-owned first — the
    `note_page` rule. Runs-workspace bundle analysis docs are a different
    thing entirely and are out of scope (D4)."""

    kind = "analysis"

    @classmethod
    def resolve(cls, view, ident, *, store=None):
        wanted = fold(str(ident))
        hits = []
        for note in view.snapshot.notes:
            if note.type not in ANALYSIS_TYPES:
                continue
            if (
                note.cstem == wanted
                or view.vault_rel(note) == str(ident)
                or note.rel == str(ident)
            ):
                hits.append(note)
        if not hits:
            # Fall back to the stem resolver (aliases), then check its type.
            resolver = LinkResolver(view, False)
            row = resolver.row(str(ident))
            if row is not None and row["type"] in ANALYSIS_TYPES:
                effective = next(
                    (
                        n
                        for n in view.snapshot.notes
                        if view.vault_rel(n) == row["rel"]
                    ),
                    None,
                )
                if effective is not None:
                    hits = [effective]
        if not hits:
            raise _not_found(f"no analysis note named {ident!r}")
        distinct = {view.vault_rel(n) for n in hits}
        if len(distinct) > 1:
            raise ResearchError(
                "AMBIGUOUS",
                f"{ident!r} matches {len(distinct)} analysis notes",
                exit_code=5,
                details={"candidates": sorted(distinct)},
            )
        return cls(view, hits[0].stem, store=store, note=hits[0])

    def body(self):
        if self.is_carried():
            return self.carried_text()
        resolver, row = self._candidates(self.view, self.ident)
        effective = self._effective_note()
        if row is None:
            return effective.body if effective is not None else ""
        if effective is None:
            return self._stored_body()
        if is_vault_owned(self.view, effective):
            return stored_body(self.view, row["file_id"], effective.body)
        return effective.body

    def page_href(self, version=None, ann=None):
        stem = self.note.stem if self.note else self.ident
        return self._href("note", stem, version=version, ann=ann)
