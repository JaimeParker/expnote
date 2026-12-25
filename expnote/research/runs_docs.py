"""Annotations on a Runs workspace document, kept in the workspace's own sidecar.

A Runs document (`docs` in `expnote.sqlite`) is annotated and versioned in
`<workspace state dir>/annotations.sqlite` (`AnnotationStore.open_at`), a store
of the same schema as a project's. `expnote.sqlite` itself is not touched by
any of this: its schema stays at v7. The sidecar registers the document lazily
(`doc_kind='runs_doc'`, `file_key='@runs/<doc id>'`) the first time something
is written to it, and records versions by the sha of the body text, exactly as
an Overview document does: a version is recorded when an annotation is made, a
version is recorded explicitly, or the body is edited. An annotation stays on
the version it was written on.

Reads never create the file (`open_at_readonly`); a linked, read-only
workspace refuses every write here (`READONLY_WORKSPACE`, 403).
"""

from __future__ import annotations

import contextlib
import hashlib
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Request

from expnote import doc_links, link_rewrite
from expnote.db import (
    DatabaseSchemaError,
    connect,
    connect_readonly_strict,
    next_updated_at,
    now_iso,
    paths_for,
)
from expnote.research import (
    agent_products,
    annotation_activity,
    annotation_address,
    discussions,
    doc_capabilities,
)
from expnote.research.annotation_store import (
    RUNS_DOC_KIND,
    AnnotationStore,
    atomic_two_store,
    check_version_choice,
    conflict,
    dump,
    version_choice_required,
    version_fact,
)
from expnote.research.carriers import _amend_author
from expnote.research.document_model import (
    OVERVIEW_INTENTS,
    _core_payload,
    _diff_texts,
    check_anchor,
    current_version_seq,
    earlier_open_annotations,
    revision_html,
    serialize_annotation,
    serialize_annotations,
)
from expnote.research.errors import ResearchError

SIDECAR = "annotations.sqlite"
ANNOTATION_KINDS = ("comment", "agent_question")


def sidecar_path(state_dir) -> Path:
    return Path(state_dir) / SIDECAR


def file_key(doc_id) -> str:
    return f"@runs/{doc_id}"


def text_sha(text) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _bad(message):
    return ResearchError("USAGE_BAD_VALUE", message, exit_code=2)


def _not_found(message):
    return ResearchError("NOT_FOUND", message, exit_code=3)


def readonly_workspace(doc_id=""):
    return ResearchError(
        "READONLY_WORKSPACE",
        f"{doc_id or 'this document'} lives in a linked workspace, which is "
        "read-only here",
        exit_code=7,
        remediation="open that workspace on its own to annotate or edit",
    )


def annotate_disabled():
    return ResearchError(
        "ANNOTATE_DISABLED",
        "annotating Runs documents is switched off",
        exit_code=7,
        remediation="the user turns it on in Settings > Personal > Defaults or "
        "with `expnote project doc-caps set --scope global`",
    )


def open_runs_readonly(root, state_dir):
    """The workspace database, read-only and never upgraded: a legacy
    (pre-collection) database is reported, not migrated on disk."""
    try:
        return connect_readonly_strict(root, state_dir)
    except DatabaseSchemaError as error:
        raise ResearchError(
            "WORKSPACE_SCHEMA",
            str(error),
            exit_code=5,
            remediation="run any expnote command in that workspace once to "
            "upgrade it",
        ) from None
    except sqlite3.Error as error:
        raise ResearchError(
            "WORKSPACE_UNREADABLE", f"the workspace database cannot be read: {error}",
            exit_code=6,
        ) from None


def live_doc(conn, doc_id):
    """The live `docs` row `doc_id` as a dict; NOT_FOUND once it is deleted."""
    row = conn.execute(
        "SELECT * FROM docs WHERE id=? AND deleted_at IS NULL", (doc_id,)
    ).fetchone()
    if row is None:
        raise _not_found("Doc not found")
    return dict(row)


@contextlib.contextmanager
def open_readonly(state_dir):
    """The sidecar for reading, or None when there is none yet."""
    store = AnnotationStore.open_at_readonly(sidecar_path(state_dir))
    try:
        yield store
    finally:
        if store is not None:
            store.conn.close()


@contextlib.contextmanager
def open_writable(state_dir):
    with AnnotationStore.open_at(sidecar_path(state_dir)) as store:
        yield store


def registered(store, runs_id):
    """The sidecar's `discussion_docs` row for Runs document `runs_id`."""
    if store is None:
        return None
    row = store.conn.execute(
        "SELECT doc_id FROM discussion_docs WHERE file_key=? AND doc_kind=?",
        (file_key(runs_id), RUNS_DOC_KIND),
    ).fetchone()
    return store.get("discussion_docs", row[0]) if row else None


def tracked(state_dir, runs_id) -> bool:
    with open_readonly(state_dir) as store:
        return registered(store, runs_id) is not None


def ensure_registered(store, row):
    """Register (or refresh the title of) a Runs document. The caller holds a
    write transaction."""
    return store.ensure_doc(
        RUNS_DOC_KIND,
        file_key=file_key(row["id"]),
        title=row.get("title") or row["id"],
        slug=row["id"],
        note_uid=row["id"],
        disk_sha256=text_sha(row.get("body")),
    )


# ---- capabilities --------------------------------------------------------------


def capabilities(*, project_layer=None, readonly=False, historical=False):
    resolved = doc_capabilities.resolve(
        RUNS_DOC_KIND,
        project=project_layer or {},
        facts={"readonly": readonly, "historical": historical},
    )
    annotate = resolved["annotate"] and not readonly
    reason = None
    if readonly:
        reason = "readonly workspace"
    elif resolved.get("configError"):
        reason = resolved["configError"]
    elif not resolved["annotate"]:
        reason = "annotations switched off"
    return {
        "annotate": annotate,
        "edit": resolved["edit"],
        "editLock": resolved["editLock"],
        "configError": resolved.get("configError"),
        "editSource": resolved["editSource"],
        "annotateSource": resolved["annotateSource"],
        "batches": False,
        "decide": False,
        "recordVersion": annotate,
        "readonlyReason": reason,
    }


# ---- reading -------------------------------------------------------------------


def _version_text(store, sha):
    raw = store.conn.execute(
        "SELECT body FROM doc_texts WHERE sha256=?", (sha,)
    ).fetchone()
    if raw is None:
        raise _not_found("the text of that version is not stored")
    return bytes(raw[0]).decode("utf-8-sig")


def shown_text(store, row, version=None):
    """The text a page shows: the live body, or recorded `version`."""
    if version is None:
        return str(row.get("body") or "")
    reg = registered(store, row["id"])
    if reg is None:
        raise _not_found(f"version {version} not found")
    history = discussions.versions(store, reg["doc_id"])
    picked = next((v for v in history if v["version_seq"] == version), None)
    if picked is None:
        raise _not_found(f"version {version} not found")
    return _version_text(store, picked["sha256"])


def annotation_payload(store, row, *, readonly=False, project_layer=None, version=None):
    """The `annotation` block of a Runs document page (the shape an Overview
    document carries), from a read-only or writable `store` (None: no sidecar
    yet)."""
    reg = registered(store, row["id"])
    doc_id = reg["doc_id"] if reg else None
    history = discussions.versions(store, doc_id) if doc_id else []
    current_sha = text_sha(row.get("body"))
    current_seq = current_version_seq(reg, history, current_sha)
    if version is not None:
        picked = next((v for v in history if v["version_seq"] == version), None)
        if picked is None:
            raise _not_found(f"version {version} not found")
        shown_sha, version_seq, matched = picked["sha256"], int(version), int(version)
    else:
        shown_sha = current_sha
        matched = current_seq
        version_seq = matched
    # Historical by version identity, never by text alone: after A -> B -> A,
    # version 1 shows the live text and is still an old version.
    historical = version is not None and (
        current_seq is None or int(version) != current_seq
    )
    caps = capabilities(
        project_layer=project_layer, readonly=readonly, historical=historical
    )
    if historical:
        caps = {
            **caps,
            "annotate": False,
            "recordVersion": False,
            "readonlyReason": "historical version",
        }
    ann_rows = []
    if doc_id is not None and matched is not None:
        ann_rows = sorted(
            (
                a
                for a in store.rows("annotations")
                if a.get("doc_id") == doc_id and a.get("version_seq") == matched
            ),
            key=lambda a: (a.get("local_no") or 0, a.get("number") or 0),
        )
    scope = annotation_address.scope_for_doc(doc_id) if doc_id else None
    annotations = (
        serialize_annotations(store, ann_rows, context_scope=scope) if ann_rows else []
    )
    payload = _core_payload(
        kind=RUNS_DOC_KIND,
        doc_id=doc_id,
        registered=reg is not None,
        scope=scope,
        sha256=shown_sha,
        version_seq=version_seq,
        matched_version_seq=matched,
        latest_recorded_sha=history[-1]["sha256"] if history else None,
        current_recorded=current_seq is not None,
        versions=history,
        annotations=annotations,
        carried_open=[],
        active_draft_batch=None,
        batches=[],
        batch_actions=[],
        topic_docs=[],
        capabilities=caps,
        project_id=None,
    )
    payload["anchorLayout"] = 2
    payload["runsDocId"] = row["id"]
    payload["earlierOpen"] = (
        []
        if historical
        else earlier_open_annotations(store, doc_id, matched, context_scope=scope)
    )
    if annotations:
        annotation_activity.enrich_rows(store, payload["annotations"])
    payload["annotationActivity"] = (
        annotation_activity.document_activity(store, doc_id=doc_id)
        if doc_id
        else annotation_activity.empty_activity()
    )
    from expnote.research import annotation_markup

    return annotation_markup.render_rows(payload, annotation_markup.RunsMarkup())


def diff_payload(store, row, from_seq, to):
    """`{unified, split, hunks, versions, from, to}` for v`from_seq` -> `to`
    (a version number or "current": the live body)."""
    reg = registered(store, row["id"])
    if reg is None:
        raise _not_found("document is not registered")
    history = discussions.versions(store, reg["doc_id"])
    by_seq = {v["version_seq"]: v for v in history}
    if from_seq not in by_seq:
        raise _not_found("version not found")
    if to == "current":
        after = str(row.get("body") or "")
        before = _version_text(store, by_seq[from_seq]["sha256"])
        result = _diff_texts(before, after, f"v{from_seq}", "current")
    else:
        if int(to) not in by_seq:
            raise _not_found("version not found")
        result = discussions.diff("", store, reg["doc_id"], from_seq, int(to))
    return {
        **result,
        "split": result["hunks"],
        "versions": history,
        "from": from_seq,
        "to": to if to == "current" else int(to),
    }


# ---- writing (the caller holds the store transaction) --------------------------


def record_version(
    store, row, *, expected_sha256, source="external_snapshot", mode=None
):
    """Record the live body as a version ("Record this version"). Once the
    sidecar records a version, a body that is not its current text names its
    `mode` (VERSION_CHOICE_REQUIRED otherwise): `amend` fixes the current
    version in place, `new-version` records the next one, even when the body
    matches an earlier version's text."""
    sha = text_sha(row.get("body"))
    if expected_sha256 != sha:
        raise conflict("document body changed; reload before recording")
    doc = ensure_registered(store, row)
    changed = bool(doc.get("current_version_seq")) and doc["current_sha256"] != sha
    if changed and mode is None:
        raise version_choice_required(
            doc["doc_id"], amend_command="", new_command="", web=True
        )
    done = store.ensure_version(
        doc,
        sha256=sha,
        text=str(row.get("body") or ""),
        disk_sha256=sha,
        source=source,
        author_type="user" if source == "edit" or changed else "system",
        append=changed and mode == "new-version",
        amend=changed and mode == "amend",
    )
    return {"docId": doc["doc_id"], **done, "amended": changed and mode == "amend"}


def create_annotation(
    store,
    row,
    *,
    body,
    anchor,
    expected_sha256,
    kind="comment",
    intent=None,
    caps,
    author_type="user",
    author_id="gui",
    author_model=None,
):
    """Publish one annotation on the live body: the user's from the page, or an
    agent's thread (`author_type="agent"`), which waits for the user."""
    if not isinstance(body, str) or not body.strip():
        raise _bad("nonempty body required")
    anchor = check_anchor(anchor)
    if intent is not None and intent not in OVERVIEW_INTENTS:
        raise _bad(f"intent must be one of {OVERVIEW_INTENTS}")
    if kind not in ANNOTATION_KINDS:
        raise _bad(f"kind must be one of {ANNOTATION_KINDS}")
    if not caps["annotate"]:
        raise annotate_disabled()
    text = str(row.get("body") or "")
    sha = text_sha(text)
    if expected_sha256 != sha:
        raise conflict("document body changed; reload before annotating")
    doc = ensure_registered(store, row)
    recorded = store.ensure_version(doc, sha256=sha, text=text, disk_sha256=sha)
    located = {
        **anchor,
        "path": file_key(row["id"]),
        "versionSeq": recorded["versionSeq"],
        "sha256": sha,
    }
    anchor_full = {**located, "source": discussions.source_locate(text, located)}
    reserved = store.reserve_annotation("doc", doc["doc_id"])
    at = now_iso()
    values = dict(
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
        origin="ui" if author_type == "user" else "agent",
        visibility="published",
        status="open",
        user_rev=store.next_user_rev(),
        anchor_json=dump(anchor_full),
        body=body,
        author_type=author_type,
        author_id=author_id,
        author_model=author_model,
        author_product=(
            agent_products.current() if author_type == "agent" else None
        ),
        decision_scope=None,
        decision_number=None,
        created_at=at,
        updated_at=at,
        published_at=at,
        version=1,
    )
    if intent is not None:
        values["intent"] = intent
        # An ask is the user's question; an agent's own note never is one.
        values["ask"] = int(intent == "question" and author_type == "user")
    store.insert("annotations", values)
    store.event("annotation", values["id"], "create", None, values)
    created = store.get("annotations", values["id"])
    return {
        "annotation": serialize_annotation(
            store,
            created,
            context_scope=annotation_address.scope_for_doc(created["doc_id"]),
        ),
        "docId": created["doc_id"],
    }


def _owned(store, row, ident):
    """The annotation `ident` when it belongs to Runs document `row`."""
    reg = registered(store, row["id"])
    ann = annotation_activity._resolve(store, ident)
    if reg is None or ann.get("doc_id") != reg["doc_id"]:
        raise _not_found(f"no annotation {ident} on {row['id']}")
    return store.get("annotations", ann["id"])


def _shown(store, ident):
    row = store.get("annotations", ident)
    return {"annotation": agent_products.with_author(row)}


def _expected_version(body):
    value = body.get("version", body.get("expectedVersion"))
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "version (the annotation version the page was read at) is required",
            exit_code=2,
            remediation="reload the page and try again",
        )
    return value


def reply(store, row, ident, body):
    ann = _owned(store, row, ident)
    text = body.get("body")
    if not isinstance(text, str) or not text.strip():
        raise _bad("nonempty reply body required")
    store.reply(
        ann["id"],
        expected_version=body.get("expectedSha256", ann["version_sha256"]),
        expected_ann_version=_expected_version(body),
        body=text,
        author_type="user",
        author_id="user",
        status=body.get("status"),
    )
    return _shown(store, ann["id"])


def edit_annotation(store, row, ident, body):
    """The user rewrites their own unanswered annotation (text only)."""
    ann = _owned(store, row, ident)
    text = body.get("body")
    if not isinstance(text, str) or not text.strip():
        raise _bad("nonempty body required")
    store.edit_own(ann["id"], expected_version=_expected_version(body), body=text)
    return _shown(store, ann["id"])


def delete_annotation(store, row, ident, body):
    ann = _owned(store, row, ident)
    store.delete_own(ann["id"], expected_version=_expected_version(body))
    return {"deleted": ann["id"]}


def set_status(store, row, ident, body):
    ann = _owned(store, row, ident)
    try:
        store.status(
            ann["id"],
            expected_version=_expected_version(body),
            status=body.get("status"),
            status_by="user",
        )
    except sqlite3.IntegrityError as error:
        raise _bad(f"illegal annotation status: {body.get('status')!r}") from error
    return _shown(store, ann["id"])


def mark_read(store, row, ident, body):
    ann = _owned(store, row, ident)
    return annotation_activity.mark_read(
        store, ann["id"], body.get("replySeq"), actor="gui"
    )


def has_recorded_version(store, runs_id) -> bool:
    """Whether the sidecar records a version of Runs document `runs_id`: a
    change of its text then says whether it amends that version or is a new
    one (`VERSION_CHOICE_REQUIRED` otherwise)."""
    reg = registered(store, runs_id)
    return bool(reg and reg.get("current_version_seq"))


def record_edit_in(store, before, after, *, amend=False, actor="gui"):
    """Keep the sidecar's versions in step with an edited body (the caller
    holds the store transaction).

    `before` / `after` are the Runs document rows around the edit. The text
    that was replaced is recorded first, so an annotation made on it stays on
    a version that can be shown and diffed; the new text follows as a
    `source='edit'` version. The edit always appends a version (an edit back
    to an earlier text is a new version of it), and the head's own text is the
    one idempotent case. With `amend` the new text fixes the version the old
    text is (its number and annotations stay) instead. The author is `actor`'s
    (`carriers._amend_author`: the Web UI's `gui` is the user, `cli` the
    system, `agent:...` an agent).

    An amend of a document whose body changed without being recorded (the old
    text is not the current version's latest text) amends the current version
    straight from its latest text: the unrecorded text is kept in `doc_texts`
    and named (its sha) in the amendment's note and event, but it is not
    snapshotted as a version first, since that would make the amend land on a
    new version and leave the annotations behind on the old one. The
    amendment's own diff (latest recorded text -> new text) then includes the
    unrecorded change, so annotations follow both."""
    if text_sha(before.get("body")) == text_sha(after.get("body")):
        return None
    doc = ensure_registered(store, before)
    before_sha = text_sha(before.get("body"))
    drift = None
    if amend and doc.get("current_version_seq"):
        if doc["current_sha256"] != before_sha:
            drift = before_sha
            raw = str(before.get("body") or "").encode("utf-8")
            discussions.store_text(store, raw)
    else:
        store.ensure_version(
            doc,
            sha256=before_sha,
            text=str(before.get("body") or ""),
            disk_sha256=before_sha,
        )
    after_sha = text_sha(after.get("body"))
    doc = ensure_registered(store, after)
    done = store.ensure_version(
        doc,
        sha256=after_sha,
        text=str(after.get("body") or ""),
        disk_sha256=after_sha,
        source="edit",
        change_note=(
            f"includes an unrecorded change of the text (sha256 {drift})"
            if drift
            else ""
        ),
        append=not amend,
        amend=amend,
        **_amend_author(actor),
    )
    amended = bool(amend and done["created"])
    if done["created"]:
        store.event(
            "doc",
            doc["doc_id"],
            "amend" if amend else "edit",
            {"sha256": before_sha, **({"unrecorded": True} if drift else {})},
            {
                "sha256": after_sha,
                "versionSeq": done["versionSeq"],
                "amendRev": done["amendRev"],
            },
            actor=actor,
        )
    return {"docId": doc["doc_id"], **done, "amended": amended}


def version_fields(recorded) -> dict:
    """What a body edit did to the versions (`record_edit_in`'s result), for
    its response and audit event: `version {seq, amendRev}` and `amended`;
    nothing when no version was recorded."""
    if not recorded:
        return {}
    return {
        "version": version_fact(recorded["versionSeq"], recorded["amendRev"]),
        "amended": recorded["amended"],
    }


class _PrimaryStore:
    """`expnote.sqlite` in the role of the second store of a two-store commit
    (`atomic_two_store` keeps its commit marker in the store's `meta`)."""

    def __init__(self, conn, path):
        self.conn, self.path = conn, Path(path)

    def meta_set(self, key, value):
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE "
            "SET value=excluded.value",
            (key, value),
        )


def _stale(message="Record changed since it was loaded. Refresh before saving."):
    return conflict(message)


def _apply_edit(
    conn,
    doc_id,
    *,
    title,
    body,
    expected_at,
    expected_sha,
    update_links=True,
    workspace_name=None,
):
    """The compare-and-swap UPDATE of one Runs document, inside the caller's
    write transaction (`BEGIN IMMEDIATE` is already held, so the row read here
    is the row written). Returns `(before, after, links)`: the two rows and the
    link rewrite that a new title brought (`links["plan"]`, `["written"]`,
    `["updates"]`), or None when the title did not change."""
    current = live_doc(conn, doc_id)
    if expected_at and current["updated_at"] != expected_at:
        raise _stale()
    if expected_sha and text_sha(current["body"]) != expected_sha:
        raise _stale()
    sets, values = [], []
    hits = None
    if title is not None:
        sets.append("title=?")
        values.append(title)
        # A new body is the author's own text: only other documents follow.
        hits = link_rewrite.scan(
            conn, "doc", doc_id, skip=doc_id if body is not None else None
        )
        outside = link_rewrite.outside_references(
            workspace_name, "wsdoc", doc_id, old_title=str(current["title"])
        )
    if body is not None:
        sets.append("body=?")
        values.append(body)
    at = next_updated_at(current["updated_at"])
    cursor = conn.execute(
        f"UPDATE docs SET {', '.join(sets)}, updated_at=? "
        "WHERE id=? AND deleted_at IS NULL AND updated_at IS ? AND body IS ?",
        (*values, at, doc_id, current["updated_at"], current["body"]),
    )
    if cursor.rowcount != 1:
        raise _stale()
    after = dict(conn.execute("SELECT * FROM docs WHERE id=?", (doc_id,)).fetchone())
    # The doc's links follow its new body, and links to its old/new title follow
    # its title, in this same transaction (schema 8 `doc_links`).
    doc_links.doc_changed(conn, doc_id, old_title=current["title"])
    links = None
    if hits is not None:
        rewrite = link_rewrite.plan(
            conn, hits, cause="doc.retitle", old=str(current["title"]),
            new=title, new_ident=doc_id, names=[title, doc_id],
        )  # fmt: skip
        written = (
            link_rewrite.apply(conn, rewrite, next_updated_at) if update_links else []
        )
        updates = link_rewrite.summary(rewrite, enabled=update_links)
        updates["outside"] = outside
        links = {"plan": rewrite, "written": written, "updates": updates}
    return current, after, links


def edit_doc(
    root,
    w_dir,
    doc_id,
    *,
    title=None,
    body=None,
    expected_updated_at=None,
    expected_sha256=None,
    record="always",
    update_links=True,
    workspace_name=None,
    mode=None,
):
    """Edit a Runs document and keep its annotation sidecar in step.

    `mode` (`amend` or `new-version`) is required when the body changes and
    the sidecar records a version of the document (VERSION_CHOICE_REQUIRED
    otherwise): `amend` fixes that version in place, so its number and
    annotations stay; `new-version` records the next one.

    The primary write lock is taken before the row is read, so what is
    validated (not deleted, `expected_updated_at` / `expectedSha256`) is what
    is written, and the UPDATE is conditional on it. A body change is recorded
    in `<workspace>/annotations.sqlite` (`record='always'`; `'if_tracked'`
    only when the sidecar already knows the document) through
    `atomic_two_store`: both transactions, a backup of the sidecar and a commit
    marker, so either both stores take the edit or neither does, and an
    interrupted commit is settled on the next open. A sidecar that cannot be
    written refuses the edit (`ANNOTATION_STORE_FAILED`).

    A new `title` rewrites the `[[...]]` links of the other documents that named
    the old one, in the same transaction (`update_links=False` only counts
    them); a rewritten document the sidecar tracks gets its new text as a
    version, like any edit. With the workspace's registered name, the links of
    the linked research project's notes are listed (`updates["outside"]`), not
    rewritten.

    Returns `{before, after, recorded, links}`; `links` is None unless a title
    was sent, else `{plan, written, updates}` (see `expnote.link_rewrite`)."""
    paths = paths_for(root, w_dir)
    state = paths.state_dir
    changed_body = body is not None
    has_sidecar = sidecar_path(state).is_file()
    use_sidecar = (changed_body and (record == "always" or has_sidecar)) or (
        title is not None and update_links and has_sidecar
    )
    conn = connect(root, w_dir)
    try:
        if not use_sidecar:
            conn.execute("BEGIN IMMEDIATE")
            try:
                before, after, links = _apply_edit(
                    conn,
                    doc_id,
                    title=title,
                    body=body,
                    expected_at=expected_updated_at,
                    expected_sha=expected_sha256,
                    update_links=update_links,
                    workspace_name=workspace_name,
                )
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            return {"before": before, "after": after, "recorded": None, "links": links}
        try:
            with open_writable(state) as store:
                primary = _PrimaryStore(conn, paths.db_path)
                outcome = {}
                with atomic_two_store(store, primary):
                    if (
                        changed_body
                        and mode is None
                        and has_recorded_version(store, doc_id)
                        and text_sha(live_doc(conn, doc_id)["body"]) != text_sha(body)
                    ):
                        raise version_choice_required(
                            doc_id, amend_command="", new_command="", web=True
                        )
                    before, after, links = _apply_edit(
                        conn,
                        doc_id,
                        title=title,
                        body=body,
                        expected_at=expected_updated_at,
                        expected_sha=expected_sha256,
                        update_links=update_links,
                        workspace_name=workspace_name,
                    )
                    outcome["recorded"] = (
                        record_edit_in(store, before, after, amend=mode == "amend")
                        if changed_body
                        and (record == "always" or registered(store, doc_id))
                        else None
                    )
                    for was, now in (links or {}).get("written", ()):
                        if registered(store, now["id"]):
                            record_edit_in(store, was, now)
                    outcome["before"], outcome["after"] = before, after
                    outcome["links"] = links
        except (sqlite3.Error, OSError) as error:
            raise ResearchError(
                "ANNOTATION_STORE_FAILED",
                f"the annotation store could not take the edit: {error}",
                exit_code=6,
                remediation="nothing was changed; try again",
            ) from error
        return outcome
    finally:
        conn.close()


@contextlib.contextmanager
def locked_doc(root, w_dir, doc_id, state):
    """The sidecar for writing, with the live document row pinned.

    Both write locks are held for the duration (the sidecar's first, the same
    order `edit_doc` takes them in): nothing can edit or delete the document
    between the check the caller makes on the yielded row and the sidecar
    commit. `expnote.sqlite` itself is not written."""
    with open_writable(state) as store:
        conn = connect(root, w_dir)
        try:
            with store.transaction():
                conn.execute("BEGIN IMMEDIATE")
                try:
                    yield store, live_doc(conn, doc_id)
                finally:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
        finally:
            conn.close()


AGENT_REPLY_STATUSES = ("answered", "open", "dismissed")


def runs_annotation(store, ident):
    """`(annotation row, Runs document id)` for a published annotation on a
    Runs document; NOT_FOUND for anything else."""
    ann = annotation_activity._resolve(store, ident)
    doc = store.conn.execute(
        "SELECT doc_kind, file_key FROM discussion_docs WHERE doc_id=?",
        (ann.get("doc_id"),),
    ).fetchone()
    if doc is None or doc[0] != RUNS_DOC_KIND:
        raise _not_found(f"{ident} is not an annotation on a Runs document")
    if ann.get("visibility") != "published":
        raise _not_found(f"{ident} is not published")
    return ann, str(doc[1]).removeprefix(file_key(""))


def check_agent_reply(body, status):
    if status is not None and status not in AGENT_REPLY_STATUSES:
        raise _bad(f"status is one of {', '.join(AGENT_REPLY_STATUSES)}")
    if not isinstance(body, str) or not body.strip():
        raise _bad("nonempty reply body required")


def agent_reply(store, ident, *, body, by, status=None):
    """The agent's reply to a Runs-document annotation (the caller holds the
    store transaction). The reply is recorded as `author_type='agent'` and
    never changes the user's words; `status` moves the thread by the agent
    (a dismissal rests on the user's own annotation, as the store requires)."""
    check_agent_reply(body, status)
    ann, _runs_id = runs_annotation(store, ident)
    store.reply(
        ann["id"],
        expected_version=ann["version_sha256"],
        expected_ann_version=ann["version"],
        body=body,
        author_type="agent",
        author_id=by,
        author_model=by.removeprefix("agent:"),
        status=status,
        basis=ann["id"] if status == "dismissed" else None,
    )
    return {
        **_shown(store, ann["id"]),
        "author_type": "agent",
        "status": status,
    }


# ---- the routes ------------------------------------------------------------------


def register_routes(
    app, *, authorize, workspace_for, project_layer_for, render_html, link_resolver=None
):
    """Mount the Runs-document annotation routes on `app`.

    `authorize(request)` is the write-token check; `workspace_for(ws)` is the
    one allowlist that turns a workspace key into `(root, state dir, key)` (a
    key outside it is a 404, and a key never carries a path);
    `project_layer_for(key)` is the linked project's switch overrides;
    `render_html(conn, doc_id, text)` renders a body for the page;
    `link_resolver(conn, key)` is a context manager giving the resolver that page
    uses, so the links beside it are answered the same way.
    """
    from expnote.db import append_event, row_to_dict
    from expnote.research.web_routes import _failure, _json_body, _ok

    router = APIRouter(
        prefix="/api/research/workspaces/{ws}/documents/runs_doc/{doc_id}"
    )

    def resolve(ws, doc_id, *, write):
        root, w_dir, key = workspace_for(ws)
        if write and key is not None:
            raise readonly_workspace(doc_id)
        return root, w_dir, paths_for(root, w_dir).state_dir, key

    def load(ws, doc_id, *, write):
        """`(root, workspace dir, state dir, key, live row)`; the row is read
        through a read-only connection that never upgrades the database."""
        root, w_dir, state, key = resolve(ws, doc_id, write=write)
        conn = open_runs_readonly(root, w_dir)
        try:
            found = conn.execute(
                "SELECT id, title, body, updated_at, collection_id FROM docs "
                "WHERE id=? AND deleted_at IS NULL",
                (doc_id,),
            ).fetchone()
        finally:
            conn.close()
        if found is None:
            raise _not_found("Doc not found")
        return root, w_dir, state, key, dict(found)

    def version_arg(request):
        raw = request.query_params.get("version")
        if raw is None:
            return None
        try:
            return int(raw)
        except ValueError:
            raise _bad("version must be a number") from None

    @router.get("/annotations")
    def annotations(ws: str, doc_id: str, request: Request):
        try:
            _root, _dir, state, key, row = load(ws, doc_id, write=False)
            layer = project_layer_for(key)
            with open_readonly(state) as store:
                return _ok(
                    "document annotations",
                    annotation_payload(
                        store,
                        row,
                        readonly=key is not None,
                        project_layer=layer,
                        version=version_arg(request),
                    ),
                )
        except ResearchError as error:
            return _failure("document annotations", error)

    @router.get("/versions")
    def versions(ws: str, doc_id: str):
        try:
            _root, _dir, state, key, row = load(ws, doc_id, write=False)
            with open_readonly(state) as store:
                payload = annotation_payload(
                    store,
                    row,
                    readonly=key is not None,
                    project_layer=project_layer_for(key),
                )
            return _ok(
                "document versions",
                {
                    "docId": payload["docId"],
                    "versions": payload["versions"],
                    "sha256": text_sha(row["body"]),
                    "currentRecorded": payload["currentRecorded"],
                    "latestRecordedSha": payload["latestRecordedSha"],
                },
            )
        except ResearchError as error:
            return _failure("document versions", error)

    @router.get("/diff")
    def diff(ws: str, doc_id: str, request: Request):
        try:
            _root, _dir, state, _key, row = load(ws, doc_id, write=False)
            params = request.query_params
            try:
                from_seq = int(params["from"])
            except (KeyError, ValueError):
                raise _bad("from (a version number) is required") from None
            to = params.get("to", "current")
            if to != "current":
                try:
                    to = int(to)
                except ValueError:
                    raise _bad("to must be a version number or current") from None
            sha = params.get("sha")
            if to == "current" and sha is not None and sha != text_sha(row["body"]):
                raise conflict("the shown body changed; reload before diffing")
            with open_readonly(state) as store:
                if store is None:
                    raise _not_found("document is not registered")
                return _ok("document diff", diff_payload(store, row, from_seq, to))
        except ResearchError as error:
            return _failure("document diff", error)

    async def write(request, ws, doc_id, command, work, *, annotate=True):
        """One sidecar write on the live document: the write token and origin
        (`authorize`), the workspace (a linked one is read-only), the switch
        (`annotate`, unless the write is only reading progress) and the live
        row, pinned under both write locks, are all checked before `work`."""
        try:
            authorize(request)
            body = await _json_body(request)
            root, w_dir, state, key = resolve(ws, doc_id, write=True)
            caps = capabilities(project_layer=project_layer_for(key))
            if annotate and not caps["annotate"]:
                raise annotate_disabled()
            try:
                with locked_doc(root, w_dir, doc_id, state) as (store, row):
                    data = work(store, row, body, caps)
            except sqlite3.Error as error:
                raise ResearchError(
                    "ANNOTATION_STORE_FAILED",
                    f"the annotation store could not be written: {error}",
                    exit_code=6,
                ) from error
            return _ok(command, data)
        except ResearchError as error:
            return _failure(command, error)

    @router.post("/annotations")
    async def annotate(ws: str, doc_id: str, request: Request):
        def work(store, row, body, caps):
            return create_annotation(
                store,
                row,
                body=body.get("body"),
                anchor=body.get("anchor"),
                expected_sha256=body.get("expectedSha256"),
                kind=body.get("kind") or "comment",
                intent=body.get("intent"),
                caps=caps,
            )

        return await write(request, ws, doc_id, "document annotate", work)

    @router.post("/versions")
    async def record(ws: str, doc_id: str, request: Request):
        def work(store, row, body, caps):
            return record_version(
                store, row, expected_sha256=body.get("expectedSha256"),
                mode=check_version_choice(body.get("mode")),
            )  # fmt: skip

        return await write(request, ws, doc_id, "document version", work)

    def thread_route(action, handler, *, annotate=True):
        @router.post(f"/annotations/{{ident}}/{action}")
        async def endpoint(ws: str, doc_id: str, ident: str, request: Request):
            return await write(
                request,
                ws,
                doc_id,
                f"document annotation {action}",
                lambda store, row, body, caps: handler(store, row, ident, body),
                annotate=annotate,
            )

        return endpoint

    def own_route(method, command, handler):
        async def endpoint(ws: str, doc_id: str, ident: str, request: Request):
            return await write(
                request,
                ws,
                doc_id,
                command,
                lambda store, row, body, caps: handler(store, row, ident, body),
                annotate=True,
            )

        router.add_api_route("/annotations/{ident}", endpoint, methods=[method])

    own_route("PATCH", "document annotation edit", edit_annotation)
    own_route("DELETE", "document annotation delete", delete_annotation)

    thread_route("reply", reply)
    thread_route("status", set_status)
    # Reading progress on an annotation that is already there stays open when
    # new annotations are switched off.
    thread_route("read", mark_read, annotate=False)

    @router.put("/body")
    async def edit(ws: str, doc_id: str, request: Request):
        try:
            authorize(request)
            body = await _json_body(request)
            root, w_dir, state, key = resolve(ws, doc_id, write=True)
            text = body.get("body")
            if not isinstance(text, str):
                raise _bad("body must be text")
            title = body.get("title")
            if title is not None and not isinstance(title, str):
                raise _bad("title must be text")
            update_links = body.get("updateLinks", True)
            if not isinstance(update_links, bool):
                raise _bad("updateLinks must be true or false")
            expected_sha = body.get("expectedSha256")
            expected_at = body.get("expected_updated_at")
            if not expected_sha and not expected_at:
                raise ResearchError(
                    "USAGE_MISSING_OPTION",
                    "expectedSha256 or expected_updated_at is required",
                    exit_code=2,
                    remediation="reload the page and try again",
                )
            mode = check_version_choice(body.get("mode"))
            caps = capabilities(project_layer=project_layer_for(key))
            denied = doc_capabilities.deny_edit(caps, doc_id)
            if denied is not None:
                raise denied
            done = edit_doc(
                root,
                w_dir,
                doc_id,
                title=title,
                body=text,
                expected_updated_at=expected_at,
                expected_sha256=expected_sha,
                record="always",
                update_links=update_links,
                mode=mode,
            )
            before, after, recorded = done["before"], done["after"], done["recorded"]
            warnings = []
            try:
                append_event(
                    root,
                    "doc.edit",
                    {**row_to_dict(after), **version_fields(recorded)},
                    state_dir=w_dir,
                )
            except OSError as error:
                warnings.append(
                    {"code": "AUDIT_WRITE_FAILED", "message": str(error)}
                )
            links = done.get("links")
            if links is not None:
                warnings.extend(
                    link_rewrite.append_events(
                        root, w_dir, links["written"], links["plan"],
                        event_type="doc.edit",
                    )
                )  # fmt: skip
            conn = open_runs_readonly(root, w_dir)
            try:

                def render(shown):
                    try:
                        return render_html(conn, doc_id, shown, key)
                    except TypeError:
                        return render_html(conn, doc_id, shown)

                html = render(text)
                with (
                    link_resolver(conn, key)
                    if link_resolver is not None
                    else contextlib.nullcontext()
                ) as resolver:
                    outgoing = doc_links.doc_outgoing_links(conn, doc_id, resolver)
                incoming = doc_links.doc_backlinks(conn, doc_id)
                with open_readonly(state) as store:
                    payload = annotation_payload(
                        store,
                        after,
                        project_layer=project_layer_for(key),
                    )
                    payload["revisionHtml"] = revision_html(store, payload, render)
            finally:
                conn.close()
            return _ok(
                "document edit",
                {
                    "docId": doc_id,
                    "annotationDocId": payload["docId"],
                    "versionSeq": (recorded or {}).get("versionSeq"),
                    **version_fields(recorded),
                    "sha256": text_sha(text),
                    "updatedAt": after["updated_at"],
                    "body": text,
                    "html": html,
                    "links": outgoing,
                    "backlinks": incoming,
                    "capabilities": payload["capabilities"],
                    "annotation": payload,
                    "beforeSha256": text_sha(before["body"]),
                    **(
                        {"linkUpdates": links["updates"]}
                        if links is not None
                        else {}
                    ),
                },
                warnings=warnings,
            )
        except ResearchError as error:
            return _failure("document edit", error)

    app.include_router(router)
