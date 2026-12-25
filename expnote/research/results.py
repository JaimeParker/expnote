"""Publish generated EV, appendices and results without replacing a user's edits."""

from __future__ import annotations

import json
from pathlib import Path

from expnote.research import attachments
from expnote.research.edits import (
    NEW_FILE_FORMAT,
    decode_note,
    edit_frontmatter,
    encode_note,
)
from expnote.research.errors import ResearchError
from expnote.research.model import parse_note
from expnote.research.newnote import check_name
from expnote.research.plan_ids import page_id
from expnote.research.storage import equivalent_digest
from expnote.research.storage_media import ImageCopies
from expnote.research.storage_paths import document_dir
from expnote.research.writeback import FileEdit, _create_no_clobber, cas_mismatch

DOCUMENT_KINDS = {"result": "res", "evidence": "ev", "evidence-appendix": "appendix"}


def image_plan(
    view, path, text, kind, *, adopt=False, beside=None, page=None, keep=()
):
    """The text with its image links resolved, and the copies it needs (`adopt`,
    `beside` and `keep`: a publication of a SQLite-carried project, see
    `ImageCopies`). `page`: the note whose text this is; its attachments come before
    any file."""
    resolved = view.context.resolved
    images = ImageCopies(
        resolved, view.snapshot.attachment_paths.values(), adopt=adopt, beside=beside,
        keep=keep,
    )  # fmt: skip
    if page is not None:
        images.attached[path] = attachments.page_files(view, page.doc_id)
    rewritten = images.rewrite(text, path, resolved.entry.storage(kind))
    return rewritten, images


def apply_image_copies(images, *, apply):
    from expnote.research.storage import record_image_copies
    from expnote.research.storage_paths import file_key
    from expnote.research.workflow import digest

    created = {}
    for path, (source, expected) in images.copies.items():
        raw = source.read_bytes()
        if digest(raw) != expected:
            raise cas_mismatch(source, expected, digest(raw))
        if path.is_symlink() or (path.exists() and path.read_bytes() != raw):
            raise ResearchError("IMAGE_CONFLICT", str(path), exit_code=5)
        if apply and not path.exists():
            _create_no_clobber(path, raw)
            if path.is_relative_to(images.resolved.vault_root):
                created[file_key(images.resolved, path)] = expected
    record_image_copies(images.resolved, created)
    return [path.name for path in images.copies]


def publish_result(view, ident, candidate, expected, apply, mode=None):
    return publish_document(
        view, ident, candidate, expected, apply, result=True, mode=mode
    )


def _version_choice(view, note, ident, candidate, sha, mode, *, result, before, after):
    """The version choice of a publication over a SQLite-carried page (which
    always has a recorded version): `mode`, else VERSION_CHOICE_REQUIRED; and,
    for an amendment, where its annotations stand afterwards."""
    from expnote.research.annotation_store import (
        AnnotationStore,
        check_version_choice,
        version_choice_required,
    )
    from expnote.research.document_model import amend_preview

    mode = check_version_choice(mode)
    if mode is None:
        base = (
            f"expnote {'res' if result else 'ev'} publish {ident} --from-file "
            f"{candidate} --expected-sha256 {sha}"
        )
        raise version_choice_required(
            note.doc_id,
            amend_command=f"{base} --amend --apply",
            new_command=f"{base} --new-version --apply",
        )
    if mode != "amend":
        return mode, None
    with AnnotationStore.read_snapshot(view.project_id) as store:
        try:
            follow = amend_preview(store, view.project_id, note.doc_id, before, after)
        except ResearchError:
            follow = []
    return mode, follow


def publish_document(
    view, ident, candidate: Path, expected, apply, *, result=False, mode=None
):
    from expnote.research import entities
    from expnote.research.carriers import virtual_path
    from expnote.research.layout import record_id
    from expnote.research.workflow import (
        FIELDS,
        digest,
        identity,
        note_raw,
        put,
        schema,
    )
    from expnote.research.writeback import project_state_dir
    from expnote.research.writes import StoreOp, WritePlan

    resolved = view.context.resolved
    if not view.context.entry.workflow:
        raise ResearchError(
            "SPLIT_REQUIRED",
            "Generated publication requires a split or standalone project.",
            exit_code=2,
        )
    in_store = view.context.entry.carrier == "sqlite"
    text = candidate.read_text(encoding="utf-8-sig")
    proposed = parse_note(candidate, candidate.name, text)
    allowed = {"result"} if result else {"evidence", "evidence-appendix"}
    if proposed.fm_error or proposed.type not in allowed:
        raise ResearchError(
            "PUBLICATION_TYPE",
            f"Expected Markdown of type {', '.join(sorted(allowed))}.",
            exit_code=2,
        )
    kind = DOCUMENT_KINDS[proposed.type]
    directory = document_dir(resolved, view.profile, kind)
    try:
        note = entities.find_by_id(view, proposed.type, ident)
    except ResearchError as error:
        if error.code != "NOT_FOUND" or result or ident.startswith("record-"):
            raise
        note = None

    if note is not None:
        source = note.path
    elif in_store:
        source = virtual_path(resolved.project_dir, check_name(ident))
    else:
        source = directory / f"{check_name(ident)}.md"
    carried_note = note is not None and note.carrier == "sqlite"
    if not carried_note and not (in_store and note is None):
        if not source.resolve().is_relative_to(directory.resolve()):
            raise ResearchError("PUBLICATION_PATH", str(source), exit_code=5)
    if not note and (source.exists() or view.snapshot.md_index.get(ident.casefold())):
        raise ResearchError("NAME_COLLISION", str(source), exit_code=5)
    raw = note_raw(view.project_id, note) if note else None
    sha = digest(raw) if raw is not None else None
    if expected is not None and expected != sha:
        raise cas_mismatch(source, expected, sha or "missing")
    original, fmt = decode_note(raw) if raw is not None else ("", NEW_FILE_FORMAT)
    current = parse_note(source, source.name, original) if note else None
    look_from = view.source_path(note) if note else source
    proposed_plan = proposed.link_field("plan")
    if (
        not current and (not proposed_plan or view.snapshot.note(proposed_plan) is None)
    ) or (
        current
        and (
            proposed.get("id") != current.get("id")
            or proposed_plan != current.link_field("plan")
            or (
                kind == "appendix"
                and proposed.link_field("parent") != current.link_field("parent")
            )
        )
    ):
        raise ResearchError(
            "PUBLICATION_IDENTITY",
            "The candidate must preserve its identity and plan.",
            exit_code=2,
        )
    ident = (
        identity(view.project_id, note)
        if note
        else str(
            proposed.get("id") or record_id(view.project_id, f"{kind}/{source.name}")
        )
    )
    keys = [("record_id", json.dumps(ident))]
    if current and "aliases" in current.fm:
        keys.append(("aliases", json.dumps(current.get("aliases"), ensure_ascii=False)))
    text = edit_frontmatter(text, keys, remove=FIELDS)
    if mode == "amend" and not carried_note:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "--amend fixes the current version of a page held in the store; "
            + ("this is a new page" if note is None else "this note is a file"),
            exit_code=2,
            remediation="publish without --amend; a file-carried note's change is "
            "recorded with `expnote methodology doc record <REF> --amend --apply`",
        )
    stored = in_store and (note is None or carried_note)
    folder = candidate.resolve().parent if stored else None
    held = attachments.page_files(view, note.doc_id) if stored and note else {}
    shown = attachments.image_names(original) if held else []
    text, images = image_plan(
        view, look_from, text, kind, adopt=True, beside=folder,
        keep=[name for name in shown if attachments.lookup(held, name)],
    )  # fmt: skip
    generated = digest(encode_note(text, fmt))
    old = view.cache["workflow"].get(ident, {})
    publication = old.get("publication", {})
    prior = publication.get("sha")
    pending = (
        raw is not None
        and expected is None
        and sha != generated
        and not (prior and equivalent_digest(resolved, source, sha, prior))
    )
    warnings: list[dict] = []
    data = {
        "id": ident,
        "path": str(source),
        "currentSha256": sha,
        "candidateSha256": generated,
        "pending": pending,
        **({"pageId": page_id(view, note)} if note else {}),
    }
    if pending:
        path = project_state_dir(view.project_id) / "proposals" / f"{generated}.md"
        data["proposal"] = str(path)
        data["nextAction"] = (
            f"Pending publication staged: run `expnote note show {source.stem} "
            "--json`, merge the proposal into the note, re-read its "
            "currentSha256, then re-publish with --expected-sha256 <currentSha256>."
        )
        edits = (
            []
            if path.is_file()
            else [FileEdit(path, "create", "publication-proposal", new_text=text)]
        )
        update = {**publication, "pending": generated, "base": sha}
    else:
        data["images"] = apply_image_copies(images, apply=False)
        attached = None
        version_mode = None
        if carried_note and sha != generated:
            version_mode, follow = _version_choice(
                view, note, ident, candidate, sha, mode, result=result,
                before=raw, after=encode_note(text, fmt),
            )
            data["mode"] = version_mode
            if follow is not None:
                data["annotationsFollow"] = follow
        if stored:
            files, unresolved = attachments.find_images(
                view, attachments.image_names(text), base=folder, source=look_from,
                known=images.embeds,
            )  # fmt: skip
            missing = [n for n in unresolved if not attachments.lookup(held, n)]
            if missing:
                data["unresolvedImages"] = missing
            doc_id = note.doc_id if note else None
            planned = attachments.pending(view, doc_id, files)
            warnings = attachments.file_warnings(doc_id, planned)
            # Without a new text there is a write only when a file changes.
            lost = [
                row
                for _, row in planned.restored
                if attachments.blob(view.project_id, row["sha256"]) is None
            ]
            written = planned.changes or lost or sha != generated
            attached = files if written else None
        edits = [
            view.edit(
                note,
                "replace",
                "published-body",
                transform=lambda _: text,
                expected_sha256=sha,
                attachments=attached,
                version_mode=version_mode,
            )
            if note
            else FileEdit(
                source,
                "create",
                "published-body",
                new_text=text,
                carrier="sqlite" if in_store else "file",
                attachments=attached,
            )
        ]
        update = {"sha": generated}

    def transact(store, actor, at):
        schema(store.conn)
        row = store.conn.execute(
            "SELECT state FROM workflow WHERE id=?", (ident,)
        ).fetchone()
        try:
            live_sha = digest(
                note_raw(view.project_id, note) if note else source.read_bytes()
            )
        except (FileNotFoundError, ResearchError):
            live_sha = None
        if (json.loads(row[0]) if row else {}) != old or live_sha != sha:
            raise ResearchError(
                "CONFLICT", "Document changed; reload before publishing.", exit_code=5
            )
        if not pending:
            apply_image_copies(images, apply=apply)
        state = {**old, "publication": update}
        if state != old:
            put(
                store.conn,
                ident,
                state,
                "document-proposed" if pending else "document-published",
                actor,
                at,
            )

    return WritePlan(
        edits,
        data,
        store_op=StoreOp(
            "workflow",
            ident,
            "Stage proposal" if pending else "Publish document",
            transact,
        ),
        warnings=warnings,
    )


def snapshot_images(view, images, source, *, apply):
    from expnote.research.layout import atomic_bytes
    from expnote.research.storage_media import sha_file
    from expnote.research.workflow import digest
    from expnote.research.writeback import project_state_dir

    directory = project_state_dir(view.project_id) / "revisions" / "assets"
    manifest = {}
    for key, (path, sha) in images.keyed(source).items():
        manifest[key] = sha
        if apply:
            if not path.is_file():
                raise attachments.bytes_missing(key)
            raw = path.read_bytes()
            if digest(raw) != sha:
                raise cas_mismatch(path, sha, digest(raw))
            target = directory / sha
            if not target.is_file():
                atomic_bytes(target, raw)
            if sha_file(target) != sha:
                raise ResearchError("REVISION_INVALID", str(target), exit_code=6)
    return manifest


def reviewed_source_changed(view, note, state, *, evidence=False):
    """Compare today's editable body and images with the reviewed source."""
    from expnote.research.model import reparse
    from expnote.research.workflow import digest, note_raw, revision_text

    resolved = view.context.resolved
    revision = state.get("reviewedEvidenceRevision" if evidence else "revision")
    if not view.context.entry.workflow or not revision:
        return False
    raw = note_raw(view.project_id, note)
    source = view.source_path(note)
    approved = state.get("reviewedSourceSha") if evidence else revision
    if approved and not equivalent_digest(resolved, note.path, digest(raw), approved):
        if evidence:
            return True
        current = reparse(note, raw.decode("utf-8-sig"))
        submitted = reparse(note, revision_text(view.project_id, revision))
        if current.body.strip() != submitted.body.strip():
            return True
    archived = state.get("revisionImages", {}).get(revision)
    if archived:
        _, selected = image_plan(
            view, source, raw.decode("utf-8-sig"), "ev" if evidence else "res",
            page=note,
        )  # fmt: skip
        return set(archived.values()) != set(selected.referenced(source).values())
    return False
