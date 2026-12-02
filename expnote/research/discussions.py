"""Discussion document versioning and read services (no web dependencies)."""

from __future__ import annotations

import contextlib
import difflib
import json
import re
import sqlite3

from expnote.research import annotation_export
from expnote.research.annotation_store import AnnotationStore, conflict
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError
from expnote.research.storage_paths import document_dir, file_key, file_path
from expnote.research.workflow import digest, persist_revision, revision_text
from expnote.research.writeback import (
    Change,
    WriteContext,
    _apply_one,
    vault_rel,
    write_lock,
)


def ingest_drift(context, topic_ids=None):
    """Capture external bytes and lossless feedback without rewriting the document."""
    from expnote.db import now_iso
    from expnote.research.annotation_store import store_path
    from expnote.research.writeback import _append_audit, project_state_dir

    project = context.entry.id
    if not store_path(project).is_file():
        return []
    ctx = WriteContext.for_project(context)
    items = []
    changed = False
    touched_topics = set()
    with write_lock(ctx), AnnotationStore.open(project) as store, store.transaction():
        if getattr(store, "migrated", False):
            changed = True
        for doc in store.rows("discussion_docs"):
            if topic_ids is not None and doc["topic_id"] not in topic_ids:
                continue
            path = file_path(context.resolved, doc["file_key"])
            if not path.is_file():
                continue
            raw = path.read_bytes()
            sha = digest(raw)
            if sha == doc["disk_sha256"]:
                continue
            base_sha = doc["disk_sha256"]
            base_path = project_state_dir(project) / "revisions" / f"{base_sha}.md"
            if not base_path.is_file():
                base_sha = doc["current_sha256"]
                base_path = project_state_dir(project) / "revisions" / f"{base_sha}.md"
            base_ver = store.conn.execute(
                "SELECT version_seq FROM doc_versions "
                "WHERE doc_id=? AND sha256=? ORDER BY version_seq DESC LIMIT 1",
                (doc["doc_id"], base_sha),
            ).fetchone()
            base_seq = (
                base_ver["version_seq"]
                if base_ver
                else doc["current_version_seq"]
            )
            old_lines = base_path.read_bytes().decode("utf-8-sig").splitlines()
            new_lines = raw.decode("utf-8-sig").splitlines()
            persist_revision(project, raw)
            seq = (
                max(
                    v["version_seq"]
                    for v in store.rows("doc_versions")
                    if v["doc_id"] == doc["doc_id"]
                )
                + 1
            )
            version = dict(
                doc_id=doc["doc_id"],
                version_seq=seq,
                sha256=sha,
                parent_sha256=doc["disk_sha256"],
                source="external_edit",
                canonical=0,
                author_type="user",
                round_no=store.open_round_no(doc["topic_id"]),
                created_at=now_iso(),
            )
            store.insert("doc_versions", version)
            store.event("version", doc["doc_id"], "ingest", None, version)
            store.conn.execute(
                "UPDATE discussion_docs SET disk_sha256=? WHERE doc_id=?",
                (sha, doc["doc_id"]),
            )
            changed = True
            touched_topics.add(doc["topic_id"])
            hunks = [
                op
                for op in difflib.SequenceMatcher(
                    None, old_lines, new_lines, autojunk=False
                ).get_opcodes()
                if op[0] != "equal"
            ]
            for hunk_no, (tag, i1, i2, j1, j2) in enumerate(hunks, 1):
                start, end = i1 + 1, max(i1 + 1, i2)
                body = "\n".join(new_lines[j1:j2])
                kind, edit = "comment", None
                anchor = {}
                spans = []
                insertion_only = tag == "replace" and i2 - i1 == j2 - j1
                if insertion_only:
                    for offset, (old, new) in enumerate(
                        zip(old_lines[i1:i2], new_lines[j1:j2], strict=True)
                    ):
                        for op, a, _b, c, d in difflib.SequenceMatcher(
                            None, old, new, autojunk=False
                        ).get_opcodes():
                            if op == "equal":
                                continue
                            if op != "insert":
                                insertion_only = False
                            else:
                                spans.append(new[c:d])
                                anchor.setdefault(
                                    "insertAt",
                                    {"line": i1 + offset + 1, "column": a + 1},
                                )
                if tag == "insert":
                    start = end = max(1, i1)
                    # Include the complete source block preceding the insertion.
                    while start > 1 and old_lines[start - 2].strip():
                        start -= 1
                elif insertion_only:
                    body = "\n".join(spans)
                else:
                    kind = "edit_suggestion"
                    before_text = "\n".join(old_lines[i1:i2])
                    edit = dict(
                        before=before_text,
                        after=body,
                        oldLines=[i1 + 1, i2],
                        newLines=[j1 + 1, j2],
                    )
                    if not body.strip() and not before_text.strip():
                        continue
                if kind == "comment" and not body.strip():
                    continue
                anchor.update(
                    _source_result(
                        old_lines,
                        dict(
                            path=doc["file_key"],
                            versionSeq=base_seq,
                            sha256=base_sha,
                        ),
                        start,
                        end,
                        "exact",
                    )
                )
                item = store.ingest(
                    doc["doc_id"],
                    base_sha=base_sha,
                    edited_sha=sha,
                    hunk_no=hunk_no,
                    body=body,
                    anchor=anchor,
                    kind=kind,
                    edit=edit,
                    edited_seq=seq,
                    base_seq=base_seq,
                )
                if item:
                    items.append(item)
    if changed:
        try:
            _append_audit(ctx, {"command": "discuss ingest", "op": "store-mutation"})
        except OSError:
            pass
        with AnnotationStore.open(project) as store:
            try:
                annotation_export.sync_export(
                    store,
                    ctx,
                    context.resolved.material_dir / "ops/annotations.jsonl",
                    command="discuss ingest",
                )
            except (ResearchError, OSError):
                pass
            for topic_id in sorted(touched_topics):
                try:
                    sync_feedback_export(context, store, topic_id)
                except (ResearchError, OSError):
                    pass
    return items


def safe_slug(value):
    if not re.fullmatch(r"[\w-]+", value, re.UNICODE) or value in (".", ".."):
        raise ResearchError(
            "USAGE_BAD_OPTION", "expected a safe folder or file slug", exit_code=2
        )
    return value


def annotation_index(text, store, *, strict=True):
    section = []
    mapping = []
    for line in text.splitlines():
        heading = re.match(r"^(#{1,6})\s+(.+)", line)
        if heading:
            level = len(heading[1])
            section = section[: level - 1] + [heading[2]]
        for ident in re.findall(r"\[\[(ANN-\d+)\]\]", line):
            try:
                ann = store.get("annotations", ident)
            except ResearchError:
                if strict:
                    raise
                mapping.append(
                    {"annotation_id": ident, "section": list(section), "missing": True}
                )
                continue
            if ann["visibility"] != "published":
                if strict:
                    raise ResearchError(
                        "DISCUSS_BROKEN_ANN_REF",
                        f"unpublished reference {ident}",
                        exit_code=5,
                    )
                continue
            mapping.append({"annotation_id": ident, "section": list(section)})
    return mapping


def _change(ctx, path, raw, *, before=None, before_known=False):
    vault_rel(ctx, path)
    if not before_known:
        before = path.read_bytes() if path.exists() else None
    return Change(
        path,
        file_key(ctx.resolved, path),
        "rewrite" if before is not None else "create",
        "discussion",
        digest(before) if before is not None else None,
        digest(raw),
        before,
        raw,
        "",
        False,
    )


def _rewrite_guard(store, context, doc, reader, force_unread, *, preimage=None):
    import os

    doc_id = doc["doc_id"]
    if any(
        a["doc_id"] == doc_id and a["visibility"] == "draft"
        for a in store.rows("annotations")
    ):
        raise ResearchError(
            "DRAFTS_PENDING", "publish document drafts before rewriting", exit_code=5
        )
    if preimage is None:
        path = file_path(context.resolved, doc["file_key"])
        preimage = path.read_bytes() if path.is_file() else None
    if preimage is None or digest(preimage) != doc["disk_sha256"]:
        raise ResearchError(
            "EXTERNAL_EDIT_PENDING", "read external edits before rewriting", exit_code=5
        )
    owner = store.get("discussion_topics", doc["topic_id"])["owner_reader"]
    active_reader = reader or os.environ.get("EXPNOTE_READER") or owner
    if not force_unread and any(
        a["doc_id"] == doc_id for a in store.inbox(active_reader)
    ):
        raise ResearchError(
            "FEEDBACK_UNREAD",
            "read and acknowledge feedback before rewriting",
            exit_code=5,
        )
    return preimage


def publish(
    context,
    *,
    round_id,
    slug,
    title,
    raw,
    kind="report",
    doc_id=None,
    expected_version=None,
    apply=False,
    source="publish",
    model=None,
    dispatcher=None,
    role=None,
    note="",
    reader=None,
    force_unread=False,
):
    """Allocate a report and write bytes while holding the shared vault lock.

    Old annotations stay bound to their original version. Drift is captured as
    an intermediate immutable version before an authorized rewrite.
    """
    safe_slug(round_id)
    safe_slug(slug)
    raw.decode("utf-8")
    ctx = WriteContext.for_project(context)
    project = context.entry.id
    if not apply:
        with AnnotationStore.open_for_preview(project) as store:
            store.get("discussion_topics", round_id)
            if kind == "summary":
                annotation_index(raw.decode("utf-8"), store)
        return CommandResult(
            {"round": round_id, "kind": kind, "sha256": digest(raw), "dryRun": True},
            exit_code=4,
        )
    with AnnotationStore.open_for_preview(project) as preview:
        existing = next(
            (
                d
                for d in preview.rows("discussion_docs")
                if d["doc_id"] == doc_id
                or (
                    kind == "summary"
                    and d["topic_id"] == round_id
                    and d["doc_kind"] == "summary"
                )
            ),
            None,
        )
        if existing:
            _rewrite_guard(preview, context, existing, reader, force_unread)
    ingested = ingest_drift(context, [round_id])
    warnings = []
    with (
        write_lock(ctx),
        contextlib.ExitStack() as restores,
        AnnotationStore.open(project) as store,
    ):
        with store.transaction():
            store.get("discussion_topics", round_id)
            docs = store.rows("discussion_docs")
            if kind == "summary":
                summaries = [
                    d
                    for d in docs
                    if d["topic_id"] == round_id and d["doc_kind"] == "summary"
                ]
                if summaries:
                    doc_id = summaries[0]["doc_id"]
                index = annotation_index(raw.decode("utf-8"), store)
            else:
                index = []
            provenance = dict(
                author_model=model,
                dispatcher=dispatcher,
                author_role=role,
                source=source,
                change_note=note,
            )
            if doc_id:
                old = store.get("discussion_docs", doc_id)
                if old["topic_id"] != round_id or old["doc_kind"] != kind:
                    raise conflict("document round or kind does not match")
                if expected_version != old["current_sha256"]:
                    raise conflict("expected document SHA is required and must match")
                _rewrite_guard(store, context, old, reader, force_unread)
                path = file_path(context.resolved, old["file_key"])
                disk = path.read_bytes()
                restores.enter_context(_restore_preimage(path))
                try:
                    revision_text(project, old["current_sha256"])
                except ResearchError as error:
                    if (
                        error.code != "REVISION_MISSING"
                        or digest(disk) != old["current_sha256"]
                    ):
                        raise
                    persist_revision(project, disk)
                sha = persist_revision(project, raw)
                change = _change(ctx, path, raw)
                if change.before != raw:
                    _apply_one(
                        ctx,
                        change,
                        command="discuss publish",
                        authorization=None,
                        no_quiet=True,
                    )
                doc = store.add_version(
                    doc_id,
                    expected_version=old["current_sha256"],
                    sha256=sha,
                    **provenance,
                )
            else:
                if any(d["topic_id"] == round_id and d["slug"] == slug for d in docs):
                    raise conflict("document slug already exists")
                seq = (
                    max(
                        (d["seq"] or 0 for d in docs if d["topic_id"] == round_id),
                        default=0,
                    )
                    + 1
                )
                root = (
                    document_dir(context.resolved, context.profile, "discuss")
                    / round_id
                )
                path = root / (
                    f"reports/{seq:02d}_{slug}.md" if kind == "report" else f"{slug}.md"
                )
                if not path.resolve().is_relative_to(root.resolve()):
                    raise ResearchError(
                        "STORAGE_PATH", "document escapes round", exit_code=5
                    )
                vault_rel(ctx, path)
                if path.exists():
                    raise conflict("refusing to overwrite an untracked file")
                doc_id = f"DOC-{len(docs) + 1:04d}"
                restores.enter_context(_restore_preimage(path))
                sha = persist_revision(project, raw)
                _apply_one(
                    ctx,
                    _change(ctx, path, raw),
                    command="discuss publish",
                    authorization=None,
                    no_quiet=True,
                )
                doc = store.create_doc(
                    doc_id,
                    round_id=round_id,
                    doc_kind=kind,
                    slug=slug,
                    title=title,
                    file_key=file_key(context.resolved, path),
                    sha256=sha,
                    report_seq=seq if kind == "report" else None,
                    **provenance,
                )
        # Export is deliberately after commit. Nested flock acquisition is avoided
        # by releasing the project lock before sync_export below.
    with AnnotationStore.open(project) as store:
        try:
            annotation_export.sync_export(
                store,
                ctx,
                context.resolved.material_dir / "ops/annotations.jsonl",
                command="discuss publish",
            )
        except (ResearchError, OSError) as error:
            warnings.append(
                {
                    "code": "EXPORT_FAILED",
                    "message": f"SQLite committed; export needs repair: {error}",
                }
            )
    return CommandResult(
        {"document": doc, "annotationIndex": index},
        warnings=warnings,
        meta={"ingested": [a["id"] for a in ingested]},
    )


def versions(store, doc_id):
    store.get("discussion_docs", doc_id)
    annotations = store.rows("annotations")
    return [
        {
            **v,
            "annotation_count": sum(
                a["doc_id"] == doc_id
                and a["version_seq"] == v["version_seq"]
                and a["visibility"] == "published"
                for a in annotations
            ),
        }
        for v in store.rows("doc_versions")
        if v["doc_id"] == doc_id
    ]


def diff(project, store, doc_id, from_version=None, to_version=None):
    history = versions(store, doc_id)
    to_version = to_version or len(history)
    from_version = from_version or max(1, to_version - 1)
    selected = {v["version_seq"]: v for v in history}
    if from_version not in selected or to_version not in selected:
        raise ResearchError("ADDRESS_NOT_FOUND", "version not found", exit_code=3)
    before = revision_text(project, selected[from_version]["sha256"]).splitlines(
        keepends=True
    )
    after = revision_text(project, selected[to_version]["sha256"]).splitlines(
        keepends=True
    )
    hunks = []
    for group in difflib.SequenceMatcher(None, before, after).get_grouped_opcodes(3):
        hunks.append(
            [
                {
                    "tag": tag,
                    "oldStart": i,
                    "oldEnd": j,
                    "newStart": k,
                    "newEnd": end,
                    "oldLines": before[i:j],
                    "newLines": after[k:end],
                }
                for tag, i, j, k, end in group
            ]
        )
    return {
        "unified": "".join(
            difflib.unified_diff(
                before, after, fromfile=f"v{from_version}", tofile=f"v{to_version}"
            )
        ),
        "hunks": hunks,
    }


def translate_integrity(error: sqlite3.IntegrityError):
    raise conflict(str(error)) from None


def export_round(
    context,
    *,
    round_id,
    dest,
    include_annotations=False,
    include_revisions=False,
    force=False,
    apply=False,
):
    """Export only owned paths, preserving unrelated destination files."""
    import dataclasses
    import json

    from expnote.research.writeback import apply_changes

    dest = dest.absolute()
    project = context.entry.id
    # External export paths use an independent root but the same vault lock.
    ctx = dataclasses.replace(
        WriteContext.for_project(context), vault_root=dest, resolved=None, reindex=None
    )
    changes = []
    with AnnotationStore.open_for_preview(project) as store:
        store.get("discussion_topics", round_id)
        docs = [d for d in store.rows("discussion_docs") if d["topic_id"] == round_id]
        payloads = {}
        for doc in docs:
            source = file_path(context.resolved, doc["file_key"])
            root = document_dir(context.resolved, context.profile, "discuss") / round_id
            name = source.relative_to(root).as_posix()
            payloads[name] = source.read_bytes()
            history = versions(store, doc["doc_id"])
            if include_revisions:
                for version in history:
                    sha = version["sha256"]
                    from expnote.research.writeback import project_state_dir

                    payloads[f"_revisions/{sha}.md"] = (
                        project_state_dir(project) / "revisions" / f"{sha}.md"
                    ).read_bytes()
            if include_annotations:
                for version in history:
                    anns = [
                        a
                        for a in store.inbox("export", include_all=True)
                        if a["doc_id"] == doc["doc_id"]
                        and a["version_seq"] == version["version_seq"]
                    ]
                    payloads[
                        f"_annotations/{doc['doc_id']}_v{version['version_seq']}.md"
                    ] = "".join(
                        f"## {a['id']}\n\nAnchor: "
                        f"{json.dumps(a['anchor'], ensure_ascii=False)}"
                        f"\n\n{a['body']}\n\n"
                        + "".join(
                            f"### Reply {r['reply_id']} ({r['author_id']})\n\n"
                            f"{r['body']}\n\n"
                            for r in a["replies"]
                        )
                        for a in anns
                    ).encode()
        if include_annotations:
            payloads["_expnote/FEEDBACK.md"] = feedback_markdown(store, round_id)
            payloads["_annotations/annotations.jsonl"] = annotation_export.export_bytes(
                store, round_id=round_id
            )
    manifest = dest / ".expnote-discuss-export.json"
    previous = json.loads(manifest.read_text()) if manifest.is_file() else {}
    for name, raw in sorted(payloads.items()):
        target = dest / name
        if not target.resolve().is_relative_to(dest.resolve()):
            raise ResearchError(
                "STORAGE_PATH", "export path escapes destination", exit_code=5
            )
        before = target.read_bytes() if target.exists() else None
        if before == raw:
            continue
        if before is not None and digest(before) != previous.get(name) and not force:
            raise ResearchError(
                "EXPORT_DIVERGED", f"external file changed: {target}", exit_code=5
            )
        changes.append(
            Change(
                target,
                name,
                "export",
                "discussion-export",
                digest(before) if before is not None else None,
                digest(raw),
                before,
                raw,
                "",
                False,
            )
        )
    raw = (
        json.dumps({k: digest(v) for k, v in sorted(payloads.items())}, sort_keys=True)
        + "\n"
    ).encode()
    before = manifest.read_bytes() if manifest.exists() else None
    if raw != before:
        changes.append(
            Change(
                manifest,
                manifest.name,
                "export",
                "discussion-export",
                digest(before) if before is not None else None,
                digest(raw),
                before,
                raw,
                "",
                False,
            )
        )
    if apply:
        apply_changes(ctx, changes, command="discuss export", no_quiet=True)
    return CommandResult(
        {"files": sorted(payloads), "dryRun": not apply},
        exit_code=4 if changes and not apply else 0,
    )


def health(context):
    """Read-only checks, absent for projects that never enabled discussions."""
    from expnote.research.annotation_store import store_path
    from expnote.research.writeback import project_state_dir

    root = document_dir(context.resolved, context.profile, "discuss")
    if not store_path(context.entry.id).is_file() and not root.exists():
        return []
    findings = []
    with AnnotationStore.open_for_preview(context.entry.id) as store:
        if int(store.meta_get("schema_version") or 1) < 3:
            return [
                (
                    "DISCUSS_MIGRATION_PENDING",
                    str(store.path),
                    "discussion schema migration required",
                )
            ]
        docs = store.rows("discussion_docs")
        for n in store.rows("map_nodes"):
            for evidence in json.loads(n["evidence_json"]):
                doc = next(
                    (
                        d
                        for d in docs
                        if d["topic_id"] == n["topic_id"]
                        and d["seq"] == evidence["seq"]
                    ),
                    None,
                )
                section = evidence.get("section")
                valid = doc is not None
                if valid and section:
                    text = revision_text(context.entry.id, doc["current_sha256"])
                    valid = any(
                        re.match(
                            "^#{1,6}\\s+(?:\u00a7\\s*)?"
                            + re.escape(section)
                            + "(?:\\s|[.)\u3001:]|$)",
                            line,
                        )
                        for line in text.splitlines()
                    )
                if not valid:
                    findings.append(
                        (
                            "DISCUSS_MAP_BROKEN_EVIDENCE",
                            n["node_id"],
                            f"missing evidence {evidence}",
                        )
                    )
        for topic in store.rows("discussion_topics"):
            target = root / topic["topic_id"] / "_expnote/MAINLINE.md"
            expected = store.meta_get(f"mainline_export_sha256:{topic['topic_id']}")
            if target.is_file() and digest(target.read_bytes()) != expected:
                findings.append(
                    (
                        "DISCUSS_MAINLINE_DIVERGED",
                        str(target),
                        "expnote discuss export-store --apply --force",
                    )
                )
        for round_row in store.rows("discussion_rounds"):
            summaries = [
                d
                for d in docs
                if d["topic_id"] == round_row["topic_id"]
                and d["round_no"] == round_row["round_no"]
                and d["doc_kind"] == "summary"
            ]
            if len(summaries) > 1:
                findings.append(
                    (
                        "DISCUSS_DUPLICATE_SUMMARY",
                        round_row["topic_id"],
                        "round has multiple summaries",
                    )
                )
        tracked = {file_path(context.resolved, d["file_key"]).resolve() for d in docs}
        for path in sorted(root.rglob("*.md")):
            if "_expnote" in path.relative_to(root).parts:
                continue
            if path.resolve() not in tracked:
                findings.append(
                    ("DISCUSS_ORPHAN_FILE", str(path), "untracked discussion file")
                )
        for doc in docs:
            path = file_path(context.resolved, doc["file_key"])
            if path.is_file():
                if digest(path.read_bytes()) != doc["disk_sha256"]:
                    findings.append(
                        (
                            "DISCUSS_EXTERNAL_EDIT",
                            doc["doc_id"],
                            "un-ingested external edits",
                        )
                    )
                try:
                    annotation_index(path.read_text(encoding="utf-8"), store)
                except ResearchError as error:
                    findings.append(
                        ("DISCUSS_BROKEN_ANN_REF", doc["doc_id"], error.message)
                    )
        for v in store.rows("doc_versions"):
            path = (
                project_state_dir(context.entry.id)
                / "revisions"
                / (v["sha256"] + ".md")
            )
            if not path.is_file() or digest(path.read_bytes()) != v["sha256"]:
                findings.append(
                    (
                        "DISCUSS_MISSING_REVISION",
                        v["doc_id"],
                        "missing or corrupt snapshot",
                    )
                )
        target = context.resolved.material_dir / "ops/annotations.jsonl"
        plan = annotation_export.plan_export(
            store, WriteContext.for_project(context), target
        )
        if plan.problem or plan.change:
            findings.append(
                (
                    "DISCUSS_EXPORT_DIVERGED",
                    str(target),
                    "annotations export needs repair: "
                    "expnote discuss export-store --apply",
                )
            )
    return findings


def inbox(
    store,
    context,
    reader,
    *,
    include_all=False,
    round_id=None,
    doc_id=None,
    since=None,
    statuses=None,
):
    from expnote.research.decision_store import read_store

    items = []
    with read_store(context.entry.id) as decisions:
        for ann in store.inbox(reader, include_all=include_all):
            if round_id and ann["topic_id"] != round_id:
                continue
            if doc_id and ann["doc_id"] != doc_id:
                continue
            if since and ann["updated_at"] < since:
                continue
            if statuses and ann["status"] not in statuses:
                continue
            row = (
                decisions.get(ann["decision_number"])
                if decisions and ann["decision_number"]
                else None
            )
            items.append({**ann, "decision": row})
    return items


def create_round(store, context, round_id, title):
    safe_slug(round_id)
    root = document_dir(context.resolved, context.profile, "discuss") / round_id
    if not root.resolve().is_relative_to(
        document_dir(context.resolved, context.profile, "discuss").resolve()
    ):
        raise ResearchError(
            "STORAGE_PATH", "round escapes discussion root", exit_code=5
        )
    row = store.create_round(round_id, title=title)
    if store.path.name != ":memory:":
        (root / "reports").mkdir(parents=True, exist_ok=True)
    return {"round": row}


def round_details(store, context, round_id):
    row = store.get("discussion_topics", round_id)
    docs = [d for d in store.rows("discussion_docs") if d["topic_id"] == round_id]
    annotations = inbox(store, context, "round", include_all=True, round_id=round_id)
    return {
        **row,
        "docs": docs,
        "doc_count": len(docs),
        "open_annotation_count": sum(
            a["status"] in ("open", "needs_research") for a in annotations
        ),
        "unanswered_agent_questions": sum(
            a["kind"] == "agent_question" and a["status"] == "open" for a in annotations
        ),
        "linked_decisions": sorted(
            {
                (a["decision_scope"], a["decision_number"])
                for a in annotations
                if a["decision_number"]
            }
        ),
        "approvals": [
            a
            for a in store.rows("annotations")
            if a["topic_id"] == round_id and a["kind"] == "approval"
        ],
    }


def _source_normalize(value):
    """Compare rendered selections with Markdown without changing stored text."""
    import unicodedata

    value = unicodedata.normalize("NFC", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"^\s*(?:>\s*)+", "", value)
    value = re.sub(r"^\s*(?:#{1,6}\s+|[-+*]\s+|\d+[.)]\s+)", "", value)
    value = value.replace("|", "\t")
    value = re.sub(r"[*_`$]", "", value)
    return " ".join(value.split())


def source_locate(text, anchor):
    """Locate a rendered selection in its original version, with match strength."""
    lines = text.splitlines() or [""]
    section = [_source_normalize(s) for s in anchor.get("sectionPath", [])]
    path = []
    eligible = []
    heading_line = 1
    for number, line in enumerate(lines, 1):
        heading = re.match(r"^(#{1,6})\s+(.+)", line)
        if heading:
            level = len(heading[1])
            path = path[: level - 1] + [_source_normalize(heading[2])]
        if not section or path[: len(section)] == section:
            eligible.append(number)
            if heading and path == section:
                heading_line = number

    exact = anchor.get("exact", "")
    for normalized in (False, True):
        needle = _source_normalize(exact) if normalized else exact
        if not needle:
            continue
        haystack = ""
        positions = []
        for number in eligible:
            fragment = (
                _source_normalize(lines[number - 1])
                if normalized
                else lines[number - 1]
            )
            # Empty Markdown delimiters must not introduce extra rendered spaces.
            if normalized and not fragment:
                continue
            if haystack:
                haystack += " " if normalized else "\n"
                positions.append(number)
            haystack += fragment
            positions.extend([number] * len(fragment))
        matches = []
        pos = haystack.find(needle)
        while pos >= 0:
            matches.append(pos)
            pos = haystack.find(needle, pos + 1)
        if matches:
            offset = matches[0]
            if len(matches) > 1:
                prefix = anchor.get("prefix") or ""
                suffix = anchor.get("suffix") or ""
                if normalized:
                    prefix = _source_normalize(prefix)
                    suffix = _source_normalize(suffix)
                best_score = -1
                for candidate in matches:
                    score = 0
                    if prefix:
                        start_idx = max(0, candidate - len(prefix) - 4)
                        window = haystack[start_idx:candidate]
                        if window.endswith(prefix) or prefix in window:
                            score += 2
                    if suffix:
                        end_idx = candidate + len(needle)
                        window = haystack[end_idx : end_idx + len(suffix) + 4]
                        if window.startswith(suffix) or suffix in window:
                            score += 2
                    if score > best_score:
                        best_score = score
                        offset = candidate
            start, end = positions[offset], positions[offset + len(needle) - 1]
            return _source_result(
                lines, anchor, start, end, "normalized" if normalized else "exact"
            )

    blocks = _source_blocks(text)
    ordinal = anchor.get("blockIndex")
    if isinstance(ordinal, int) and 0 <= ordinal < len(blocks):
        start, end = blocks[ordinal]
        if start in eligible and end in eligible:
            return _source_result(lines, anchor, start, end, "block")
    return _source_result(lines, anchor, heading_line, heading_line, "section")


def _source_blocks(text):
    """Enumerate Markdown blocks in the same DOM preorder as AnnotateMetadata."""
    import markdown
    from markdown.treeprocessors import Treeprocessor

    from expnote.research.render import StashMath, StripComments, strip_frontmatter

    engine = markdown.Markdown(
        extensions=["fenced_code", "sane_lists", "tables", "toc"]
    )
    engine.preprocessors.deregister("html_block")
    engine.inlinePatterns.deregister("html")
    engine.preprocessors.register(StripComments(engine), "strip_comments", 30)
    engine.preprocessors.register(StashMath(engine, False), "stash_math", 29)
    blocks = []
    lines = text.splitlines() or [""]
    normalized = [_source_normalize(line) for line in lines]
    tags = {"p", "li", "blockquote", "pre", "table"} | {f"h{n}" for n in range(1, 7)}

    class Scanner(Treeprocessor):
        def run(self, root):
            cursor = 1

            def walk(el, parent_start=None):
                nonlocal cursor
                start = parent_start or cursor
                if el.tag in tags:
                    import html

                    def unstash(match):
                        raw = engine.htmlStash.rawHtmlBlocks[int(match[1])]
                        return html.unescape(re.sub(r"<[^>]*>", "", raw))

                    content = re.sub(
                        r"\x02wzxhzdk:(\d+)\x03", unstash, "".join(el.itertext())
                    )
                    exact = "".join(
                        _source_normalize(line).replace(" ", "")
                        for line in content.splitlines()
                    )
                    found = None
                    if exact:
                        fragments = []
                        positions = []
                        for number in range(start, len(lines) + 1):
                            fragment = normalized[number - 1].replace(" ", "")
                            if re.fullmatch(r"[|:\s-]+", lines[number - 1]):
                                continue
                            if fragment:
                                fragments.append(fragment)
                                positions.extend([number] * len(fragment))
                        haystack = "".join(fragments)
                        offset = haystack.find(exact)
                        if offset >= 0:
                            found = (
                                positions[offset],
                                positions[offset + len(exact) - 1],
                            )
                    if found is None:
                        # Fenced code is stashed before the tree pass.
                        fences = list(
                            re.finditer(
                                r"(?m)^ *(`{3,}|~{3,}).*\n[\s\S]*?^ *\1 *$", text
                            )
                        )
                        found = next(
                            (
                                (
                                    text[: m.start()].count("\n") + 1,
                                    text[: m.end()].count("\n") + 1,
                                )
                                for m in fences
                                if text[: m.start()].count("\n") + 1 >= start
                            ),
                            (start, start),
                        )
                    blocks.append(found)
                    start = found[0]
                    cursor = found[1] + 1
                for index, child in enumerate(el):
                    walk(
                        child,
                        start
                        if index == 0 and el.tag in {"li", "blockquote"}
                        else None,
                    )

            walk(root)
            return root

    engine.treeprocessors.register(Scanner(engine), "source_blocks", 1)
    engine.convert(strip_frontmatter(text))
    return blocks


def _source_result(lines, anchor, start, end, match):
    return {
        "path": anchor.get("path"),
        "versionSeq": anchor.get("versionSeq"),
        "sha256": anchor.get("sha256"),
        "lineStart": start,
        "lineEnd": end,
        "excerpt": "\n".join(lines[start - 1 : end])[:800],
        "match": match,
    }


def show_document(store, context, doc_id, *, version=None, lines=None):
    doc = store.get("discussion_docs", doc_id)
    seq = version or doc["current_version_seq"]
    selected = next(
        (v for v in versions(store, doc_id) if v["version_seq"] == seq), None
    )
    if selected is None:
        raise ResearchError("ADDRESS_NOT_FOUND", "version not found", exit_code=3)
    text = revision_text(context.entry.id, selected["sha256"])
    start, end = 1, len(text.splitlines())
    if lines is not None:
        try:
            start, end = map(int, lines.split(":"))
            if start < 1 or end < start:
                raise ValueError
        except ValueError:
            raise ResearchError(
                "USAGE_BAD_OPTION", "lines must be a:b with 1 <= a <= b", exit_code=2
            ) from None
    return {
        "doc_id": doc_id,
        "file_key": doc["file_key"],
        "versionSeq": seq,
        "sha256": selected["sha256"],
        "text": "\n".join(
            f"{n}: {line}"
            for n, line in enumerate(text.splitlines(), 1)
            if start <= n <= end
        ),
    }


@contextlib.contextmanager
def _restore_preimage(path):
    """Restore document bytes if the encompassing store transaction fails."""
    before = path.read_bytes() if path.exists() else None
    try:
        yield
    except BaseException:
        if before is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(before)
        raise


def infer_topic(store, context, topic=None, paths=(), reader=None):
    import os

    if topic:
        return store.get("discussion_topics", topic)["topic_id"]
    owners = set()
    for row in store.rows("discussion_topics"):
        root = (
            document_dir(context.resolved, context.profile, "discuss")
            / row["folder_rel"]
        )
        if any(
            __import__("pathlib").Path(p).resolve().is_relative_to(root.resolve())
            for p in paths
        ):
            owners.add(row["topic_id"])
    if not owners:
        owners = {
            r["topic_id"]
            for r in store.rows("discussion_rounds")
            if r["status"] == "open"
        }
        for row in store.rows("discussion_topics"):
            active_reader = (
                reader or os.environ.get("EXPNOTE_READER") or row["owner_reader"]
            )
            if any(
                a["topic_id"] == row["topic_id"] for a in store.inbox(active_reader)
            ):
                owners.add(row["topic_id"])
    if len(owners) != 1:
        raise ResearchError(
            "USAGE_TOPIC_REQUIRED",
            "pass --topic to select a discussion topic",
            exit_code=2,
        )
    return owners.pop()


def resolve_reader(store, topic, reader=None):
    import os

    return (
        reader
        or os.environ.get("EXPNOTE_READER")
        or store.get("discussion_topics", topic)["owner_reader"]
    )


def open_round(store, topic, mode=None):
    from expnote.db import now_iso

    if mode not in (None, "terminal", "documents"):
        raise ResearchError("USAGE_BAD_OPTION", "invalid round mode", exit_code=2)
    rounds = [r for r in store.rows("discussion_rounds") if r["topic_id"] == topic]
    current = next((r for r in rounds if r["status"] == "open"), None)
    if current:
        if mode and current["mode"] != mode:
            if mode == "terminal" and any(
                d["topic_id"] == topic and d["round_no"] == current["round_no"]
                for d in store.rows("discussion_docs")
            ):
                raise conflict("a round with documents cannot become terminal")
            store.conn.execute(
                "UPDATE discussion_rounds SET mode=? WHERE topic_id=? AND round_no=?",
                (mode, topic, current["round_no"]),
            )
            current["mode"] = mode
        return current
    row = dict(
        topic_id=topic,
        round_no=max((r["round_no"] for r in rounds), default=0) + 1,
        mode=mode or "terminal",
        status="open",
        opened_by=store.actor,
        opened_at=now_iso(),
    )
    store.insert("discussion_rounds", row)
    store.event("round", topic, "open", None, row)
    return row


def close_round(store, topic, note=""):
    from expnote.db import now_iso

    store.get("discussion_topics", topic)
    row = next(
        (
            r
            for r in store.rows("discussion_rounds")
            if r["topic_id"] == topic and r["status"] == "open"
        ),
        None,
    )
    if row is None:
        raise conflict("no open round to close")
    closed_at = now_iso()
    store.conn.execute(
        "UPDATE discussion_rounds SET status='closed',close_note=?,closed_at=?,"
        "version=version+1 "
        "WHERE topic_id=? AND round_no=?",
        (note, closed_at, topic, row["round_no"]),
    )
    store.event("round", topic, "close", row, {"note": note})
    updated = dict(
        store.conn.execute(
            "SELECT * FROM discussion_rounds WHERE topic_id=? AND round_no=?",
            (topic, row["round_no"]),
        ).fetchone()
    )
    return {"round": updated}


def parse_author_block(text, path):
    from pathlib import Path

    keys = {
        "\u6a21\u578b": "model",
        "model": "model",
        "\u6d3e\u53d1\u8005": "dispatcher",
        "dispatcher": "dispatcher",
        "\u65e5\u671f": "date",
        "date": "date",
        "\u72b6\u6001": "author_status",
        "status": "author_status",
    }
    result = {}
    for line in text.splitlines()[:40]:
        match = re.match(
            "^\\s*(?:>\\s*)?(?:-\\s*)?([^:\uff1a]+)[:\uff1a]\\s*(.*?)\\s*$", line
        )
        if match and match[1].strip().lower() in keys:
            result[keys[match[1].strip().lower()]] = match[2]
    heading = re.search(r"^#\s+(.+)$", text, re.M)
    result["title"] = heading[1] if heading else Path(path).stem
    name = re.fullmatch(r"(\d+)_(.+)\.md", Path(path).name)
    if not name:
        raise ResearchError(
            "USAGE_BAD_OPTION", "document filename must be NN_slug.md", exit_code=2
        )
    result.update(seq=int(name[1]), slug=name[2])
    return result


def read_items(store, context, topic, reader, include_all=False, since_round=None):
    items = []
    omitted_unread = False
    unread_ids = (
        {a["id"] for a in store.inbox(reader) if a["topic_id"] == topic}
        if include_all and since_round
        else None
    )
    for ann in inbox(store, context, reader, include_all=include_all, round_id=topic):
        if since_round and (ann["round_no"] or 0) < since_round:
            if not include_all or ann["id"] in unread_ids:
                omitted_unread = True
            continue
        doc = store.get("discussion_docs", ann["doc_id"]) if ann["doc_id"] else None
        stored_anchor = ann["anchor"]
        anchor = stored_anchor
        if doc:
            if ann.get("origin") == "external_edit" and (
                "lineStart" in stored_anchor or "insertAt" in stored_anchor
            ):
                anchor = stored_anchor
            else:
                anchor = source_locate(
                    revision_text(context.entry.id, ann["version_sha256"]),
                    stored_anchor,
                )
        base_ver_seq = stored_anchor.get("baseVersionSeq", ann["version_seq"])
        base_sha = stored_anchor.get("baseSha256", ann["version_sha256"])
        is_superseded = (
            base_ver_seq != doc["current_version_seq"]
            if ann.get("origin") == "external_edit"
            else ann["version_seq"] != doc["current_version_seq"]
        ) if doc else False
        items.append(
            {
                **ann,
                "anchor": anchor,
                "doc": None
                if not doc
                else dict(
                    docId=doc["doc_id"],
                    seq=doc["seq"],
                    path=doc["file_key"],
                    versionSeq=ann["version_seq"],
                    baseVersionSeq=base_ver_seq,
                    sha256=ann["version_sha256"],
                    baseSha256=base_sha,
                    canonicalVersionSeq=doc["current_version_seq"],
                    superseded=is_superseded,
                ),
            }
        )
    return dict(
        items=items,
        pendingDrafts=[
            {
                "id": a["id"],
                "doc_id": a["doc_id"],
                "version_seq": a["version_seq"],
                "batch_id": a["batch_id"],
                "created_at": a["created_at"],
                "updated_at": a["updated_at"],
            }
            for a in store.rows("annotations")
            if a["topic_id"] == topic and a["visibility"] == "draft"
        ],
        ingested=[],
        unconfirmed=[
            a
            for a in store.rows("annotations")
            if a["topic_id"] == topic and a["confirmation"] == "unconfirmed"
        ],
        cursor=None
        if omitted_unread
        else max((a["user_rev"] for a in items), default=0),
    )


def relay_item(store, topic, reader, quote, kind="comment", about=None, model=None):
    from expnote.db import now_iso

    if not isinstance(quote, str) or not quote.strip():
        raise ResearchError("USAGE_EMPTY_TEXT", "quote is empty", exit_code=2)
    if kind not in ("comment", "approval"):
        raise ResearchError("USAGE_BAD_OPTION", "invalid relay kind", exit_code=2)
    row = open_round(store, topic)
    number = (
        max(
            store.conn.execute(
                "SELECT COALESCE(MAX(seq),0) FROM sqlite_sequence "
                "WHERE name='annotations'"
            ).fetchone()[0],
            store.conn.execute(
                "SELECT COALESCE(MAX(number),0) FROM annotations"
            ).fetchone()[0],
        )
        + 1
    )
    at = now_iso()
    ann = dict(
        number=number,
        id=f"ANN-{number:04d}",
        topic_id=topic,
        target=about or f"topic:{topic}",
        round_no=row["round_no"],
        origin="relayed",
        confirmation="unconfirmed",
        recorded_by=reader,
        kind=kind,
        visibility="published",
        status="open",
        user_rev=store.next_user_rev(),
        body=quote,
        anchor_json="{}",
        author_type="user",
        author_id="user",
        author_model=model,
        created_at=at,
        updated_at=at,
        published_at=at,
    )
    store.insert("annotations", ann)
    store.event("annotation", ann["id"], "relay", None, ann)
    store.ack(reader, [ann["id"]])
    return ann


def _section_regex(section):
    return (
        "^#{1,6}\\s+(?:\u00a7\\s*)?"
        + re.escape(section)
        + "(?:\\s|[.)\u3001:]|$)"
    )


def resolve_ref(store, context, ref, topic=None):
    from expnote.research.decision_store import read_store

    if re.fullmatch(r"(?:(?:D|DEC)-|#)\d+", ref):
        with read_store(context.entry.id) as decisions:
            if decisions and decisions.get(int(re.search(r"\d+$", ref)[0])):
                return None
        raise ResearchError(
            "ADDRESS_NOT_FOUND", "decision reference missing", exit_code=3
        )
    map_match = re.fullmatch(r"(?:map:)?(N\d+)", ref)
    if map_match:
        node_id = map_match[1]
        found = next(
            (
                n
                for n in store.rows("map_nodes")
                if n["node_id"] == node_id
                and (topic is None or n["topic_id"] == topic)
            ),
            None,
        )
        if not found:
            raise ResearchError(
                "ADDRESS_NOT_FOUND", f"map node reference missing: {ref}", exit_code=3
            )
        return None
    name, _, section = ref.partition(" §")
    docs = [
        d
        for d in store.rows("discussion_docs")
        if topic is None or d["topic_id"] == topic
    ]
    doc = next(
        (
            d
            for d in docs
            if name
            in (str(d["seq"]).zfill(2), str(d["seq"]), d["doc_id"], d["file_key"])
            or d["file_key"].endswith("/" + name)
        ),
        None,
    )
    if not doc:
        raise ResearchError(
            "ADDRESS_NOT_FOUND", f"document reference missing: {ref}", exit_code=3
        )
    text = revision_text(context.entry.id, doc["current_sha256"])
    if section and not any(
        re.match(_section_regex(section), line) for line in text.splitlines()
    ):
        raise ResearchError("ADDRESS_NOT_FOUND", f"section missing: {ref}", exit_code=3)
    return doc


def _memory_image(conn):
    # A deserialized in-memory database cannot open the source WAL sidecar.
    data = bytearray(conn.serialize())
    data[18:20] = b"\x01\x01"
    return bytes(data)


def validate_response(store, context, topic, reader, payload, decisions):
    """Validate the complete response against disposable copies before writing."""
    from pathlib import Path

    from expnote.research.decision_store import DecisionStore

    with AnnotationStore.memory() as preview:
        preview.conn.deserialize(_memory_image(store.conn))
        preview.actor = store.actor
        conn = sqlite3.connect(":memory:", isolation_level=None)
        conn.row_factory = sqlite3.Row
        with DecisionStore(conn, Path(":memory:")) as decision_preview:
            conn.deserialize(_memory_image(decisions.conn))
            with preview.transaction(), decision_preview.transaction():
                _respond_apply(
                    preview, context, topic, reader, payload, decision_preview
                )


def respond(store, context, topic, reader, payload, decisions):
    validate_response(store, context, topic, reader, payload, decisions)
    return _respond_apply(store, context, topic, reader, payload, decisions)


def _respond_apply(store, context, topic, reader, payload, decisions):

    from expnote.db import now_iso
    from expnote.research.view import open_view
    from expnote.research.writes import plan_decision_new

    if not isinstance(payload, dict) or set(payload) - {
        "round",
        "replies",
        "questions",
        "relayed",
        "rulings",
        "settle",
        "ack",
        "cursor",
        "map",
    }:
        raise ResearchError(
            "USAGE_BAD_OPTION", "unknown respond keys or invalid mapping", exit_code=2
        )
    cursor_val = payload.get("cursor")
    if cursor_val is not None and (
        isinstance(cursor_val, bool)
        or not isinstance(cursor_val, int)
        or cursor_val < 0
    ):
        raise ResearchError(
            "USAGE_BAD_OPTION", "cursor must be a non-negative integer", exit_code=2
        )
    fields = {
        "replies": {"to", "body", "status", "refs", "expected_rev"},
        "questions": {"at", "exact", "body"},
        "relayed": {"quote", "about", "kind"},
        "rulings": {
            "title",
            "decided",
            "reason",
            "basis",
            "supersedes",
            "scope",
            "layer",
            "map",
        },
        "settle": {"id", "status", "basis", "expected_rev"},
    }
    for key, allowed in fields.items():
        entries = payload.get(key, [])
        if not isinstance(entries, list):
            raise ResearchError(
                "USAGE_BAD_OPTION", f"{key} must be a list", exit_code=2
            )
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) - allowed:
                raise ResearchError(
                    "USAGE_BAD_OPTION", f"invalid {key} entry", exit_code=2
                )
            for field in ("body", "quote", "title", "decided", "reason"):
                if field in allowed and (field in entry or field != "reason"):
                    if (
                        not isinstance(entry.get(field), str)
                        or not entry[field].strip()
                    ):
                        raise ResearchError(
                            "USAGE_EMPTY_TEXT", f"{field} is empty", exit_code=2
                        )
    # Execute against transaction-owned stores: every failure rolls back the file.
    for entry in payload.get("rulings", []) + payload.get("settle", []):
        basis = entry.get("basis")
        if basis and not re.fullmatch(r"relayed\[\d+\]", basis):
            ann = store.get("annotations", basis)
            if ann["topic_id"] != topic:
                raise conflict("basis belongs to another topic")
            if ann["visibility"] != "published":
                raise ResearchError(
                    "USER_ONLY",
                    "basis must be a published user annotation",
                    exit_code=5,
                )
            if ann["confirmation"] == "corrected":
                raise conflict("basis was corrected by user; cite its replacement")
            if ann["origin"] == "agent" or ann["kind"] == "agent_question":
                raise ResearchError(
                    "USER_ONLY", "basis must contain user-origin words", exit_code=5
                )
    # Validate all addresses and anchors before the first mutation.
    for entry in payload.get("rulings", []) + payload.get("settle", []):
        match = re.fullmatch(r"relayed\[(\d+)\]", entry.get("basis") or "")
        if match and int(match[1]) >= len(payload.get("relayed", [])):
            raise conflict("relayed basis index missing")
    for entry in payload.get("replies", []):
        ann = store.get("annotations", entry["to"])
        if ann["topic_id"] != topic:
            raise conflict("reply belongs to another topic")
        if (
            entry.get("expected_rev") is not None
            and ann["user_rev"] != entry["expected_rev"]
        ):
            raise conflict("annotation received new user activity since read")
        if cursor_val is not None and ann["user_rev"] > cursor_val:
            raise conflict("annotation received new user activity since read")
        for ref in entry.get("refs", []):
            resolve_ref(store, context, ref, topic=topic)
    for entry in payload.get("settle", []):
        ann = store.get("annotations", entry["id"])
        if ann["topic_id"] != topic:
            raise conflict("settle target belongs to another topic")
        if (
            entry.get("expected_rev") is not None
            and ann["user_rev"] != entry["expected_rev"]
        ):
            raise conflict("annotation received new user activity since read")
        if cursor_val is not None and ann["user_rev"] > cursor_val:
            raise conflict("annotation received new user activity since read")

    def _question_anchor(doc, at_ref, exact):
        text = revision_text(context.entry.id, doc["current_sha256"])
        _, _, sec = at_ref.partition(" §")
        section_path = []
        if sec:
            path = []
            for line in text.splitlines():
                h = re.match(r"^(#{1,6})\s+(.+)", line)
                if h:
                    level = len(h[1])
                    path = path[: level - 1] + [h[2]]
                    if re.match(_section_regex(sec), line):
                        section_path = list(path)
                        break
        anchor = source_locate(
            text, {"exact": exact, "sectionPath": section_path}
        )
        if exact and anchor["match"] not in ("exact", "normalized"):
            raise conflict("question exact text not found")
        return anchor

    for entry in payload.get("questions", []):
        doc = resolve_ref(store, context, entry["at"], topic=topic)
        if doc is None:
            raise ResearchError(
                "ADDRESS_NOT_FOUND",
                f"question target must be a document: {entry['at']}",
                exit_code=3,
            )
        _question_anchor(doc, entry["at"], entry.get("exact", ""))
    ack = payload.get("ack")
    if ack == "upto" and cursor_val is None:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "ack='upto' requires an explicit integer cursor",
            exit_code=2,
        )
    if ack is not None and ack != "upto":
        if not isinstance(ack, list):
            raise conflict("ack must be upto or a list of annotation IDs")
        for ann_id in ack:
            ann = store.get("annotations", ann_id)
            if ann["topic_id"] != topic:
                raise conflict("ack target belongs to another topic")
    round_options = payload.get("round", {})
    if not isinstance(round_options, dict) or set(round_options) - {
        "mode",
        "close",
        "note",
    }:
        raise ResearchError("USAGE_BAD_OPTION", "unknown round keys", exit_code=2)
    current = open_round(store, topic, round_options.get("mode"))
    relayed = [
        relay_item(
            store, topic, reader, e["quote"], e.get("kind", "comment"), e.get("about")
        )
        for e in payload.get("relayed", [])
    ]

    def basis_item(value):
        match = re.fullmatch(r"relayed\[(\d+)\]", value or "")
        return relayed[int(match[1])] if match else store.get("annotations", value)

    for entry in payload.get("replies", []):
        for ref in entry.get("refs", []):
            resolve_ref(store, context, ref, topic=topic)
        ann = store.get("annotations", entry["to"])
        if ann["topic_id"] != topic:
            raise conflict("reply belongs to another topic")
        store.reply(
            ann["id"],
            expected_version=ann["version_sha256"],
            expected_ann_version=ann["version"],
            body=entry["body"],
            status=entry.get("status", "answered"),
            refs=entry.get("refs", []),
            reader=reader,
            round_no=current["round_no"],
        )
        store.ack(reader, [ann["id"]], upto_rev=cursor_val)
    for entry in payload.get("questions", []):
        doc = resolve_ref(store, context, entry["at"], topic=topic)
        anchor = _question_anchor(doc, entry["at"], entry.get("exact", ""))
        store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body=entry["body"],
            anchor=anchor,
            kind="agent_question",
            author_type="agent",
            round_no=current["round_no"],
        )
    for entry in payload.get("settle", []):
        basis = basis_item(entry["basis"])
        ann = store.get("annotations", entry["id"])
        store.status(
            ann["id"],
            expected_version=ann["version"],
            status=entry["status"],
            status_by="agent",
            basis=basis["id"],
        )
    map_aliases = map_apply(
        store, context, topic, current["round_no"], payload.get("map", [])
    )
    for entry in payload.get("rulings", []):
        basis = basis_item(entry["basis"]) if entry.get("basis") else None
        scope = entry.get("scope", "research")
        layers = context.profile.decision_layers
        eng_layer = "\u5de5\u7a0b"
        layer = entry.get("layer") or (
            "methodology"
            if not layers or "methodology" in layers
            else eng_layer
            if scope == "engineering" and eng_layer in layers
            else layers[0]
        )
        with open_view(context=context) as view:
            view.snapshot.last_decision_number = decisions.max_number()
            plan = plan_decision_new(
                view,
                title=entry["title"],
                decided=entry["decided"],
                reason=entry.get("reason", ""),
                layer=layer,
                scope=scope,
                status="confirmed" if basis else "proposed",
                authorization=f"{basis['id']}: {basis['body']}" if basis else None,
                supersedes=",".join(
                    re.sub(r"^(?:(?:D|DEC)-|#)(\d+)$", r"\1", str(ref))
                    for ref in entry.get("supersedes", [])
                ),
                targets=f"topic:{topic},round:{topic}#{current['round_no']}",
            )
            plan.store_op.apply(decisions, "cli", now_iso())
            map_apply(
                store,
                context,
                topic,
                current["round_no"],
                [],
                ruling_links=[
                    dict(
                        link,
                        node=map_aliases.get(link["node"], link["node"]),
                        decision_scope=scope,
                        decision_number=decisions.max_number(),
                    )
                    for link in entry.get("map", [])
                ],
            )
    ack = payload.get("ack")
    if ack:
        if ack == "upto":
            ids = [
                a["id"]
                for a in store.inbox(reader)
                if a["topic_id"] == topic
                and (cursor_val is None or a["user_rev"] <= cursor_val)
            ]
            store.ack(reader, ids, upto_rev=cursor_val)
        else:
            store.ack(reader, ack, upto_rev=cursor_val)
    if round_options.get("close"):
        close_round(store, topic, round_options.get("note", ""))
    return {"topic": topic, "round": current["round_no"], "relayed": relayed}


def publish_paths(
    store,
    context,
    topic,
    paths,
    source=None,
    allow_no_author_block=False,
    force_unread=False,
    note="",
    as_note=False,
):
    from pathlib import Path

    from expnote.db import now_iso

    switched = any(
        r["topic_id"] == topic and r["status"] == "open" and r["mode"] == "terminal"
        for r in store.rows("discussion_rounds")
    )
    current = open_round(store, topic, "documents")
    topic_root = (
        document_dir(context.resolved, context.profile, "discuss")
        / store.get("discussion_topics", topic)["folder_rel"]
    ).resolve()
    existing_docs = [
        d for d in store.rows("discussion_docs") if d["topic_id"] == topic
    ]
    taken_seqs = {d["seq"] for d in existing_docs}
    has_summary = any(
        d["doc_kind"] == "summary" and d["round_no"] == current["round_no"]
        for d in existing_docs
    )
    source_bytes = Path(source).read_bytes() if source else None

    # Phase 1: validate and plan every path before mutating SQLite or disk.
    planned = []
    seen_paths = set()
    for value in paths:
        path = Path(value).resolve()
        if path in seen_paths:
            raise conflict("duplicate publish path in invocation")
        seen_paths.add(path)
        if not path.is_relative_to(topic_root):
            raise conflict("publish path must be inside the topic folder")
        disk_bytes = path.read_bytes() if path.is_file() else None
        if source_bytes is not None:
            raw = source_bytes
        else:
            if disk_bytes is None:
                raise ResearchError(
                    "ADDRESS_NOT_FOUND",
                    f"publish file missing: {value}",
                    exit_code=3,
                )
            raw = disk_bytes
        meta = parse_author_block(raw.decode("utf-8"), path)
        if not allow_no_author_block and not all(
            meta.get(k) for k in ("model", "dispatcher", "date", "author_status")
        ):
            raise conflict("author block required")
        kind = (
            "report"
            if path.parent.name == "reports"
            else "note"
            if as_note
            else "summary"
        )
        old = next(
            (
                d
                for d in existing_docs
                if file_path(context.resolved, d["file_key"]).resolve() == path
            ),
            None,
        )
        provenance = dict(
            author_model=meta.get("model"),
            dispatcher=meta.get("dispatcher"),
            change_note=note,
            author_status=meta.get("author_status"),
            round_no=current["round_no"],
        )
        if old:
            _rewrite_guard(
                store, context, old, None, force_unread, preimage=disk_bytes
            )
            if not source:
                raise conflict("tracked rewrites require --from")
            needs_write = True
        else:
            if meta["seq"] in taken_seqs:
                raise conflict("document sequence already taken")
            if kind == "summary" and has_summary:
                raise conflict("round already has a summary")
            taken_seqs.add(meta["seq"])
            if kind == "summary":
                has_summary = True
            needs_write = source_bytes is not None and disk_bytes != raw
        planned.append(
            dict(
                path=path,
                raw=raw,
                disk_bytes=disk_bytes,
                meta=meta,
                kind=kind,
                old=old,
                provenance=provenance,
                needs_write=needs_write,
            )
        )

    # Phase 2: apply SQLite mutations inside caller's transaction, then disk writes.
    results = []
    written = []
    try:
        for item in planned:
            path, raw, meta = item["path"], item["raw"], item["meta"]
            old, provenance = item["old"], item["provenance"]
            sha = (
                digest(raw)
                if store.path.name == ":memory:"
                else persist_revision(context.entry.id, raw)
            )
            if old:
                doc = store.add_version(
                    old["doc_id"],
                    expected_version=old["current_sha256"],
                    sha256=sha,
                    **provenance,
                )
            else:
                doc = dict(
                    doc_id=f"DOC-{len(store.rows('discussion_docs')) + 1:04d}",
                    topic_id=topic,
                    doc_kind=item["kind"],
                    slug=meta["slug"],
                    title=meta["title"],
                    file_key=file_key(context.resolved, path),
                    seq=meta["seq"],
                    round_no=current["round_no"],
                    disk_sha256=sha,
                    current_version_seq=1,
                    current_sha256=sha,
                    created_at=now_iso(),
                    updated_at=now_iso(),
                    version=1,
                )
                store.insert("discussion_docs", doc)
                store._version(doc, sha, None, **provenance)
            store.event("doc", doc["doc_id"], "publish", old, doc)
            results.append(doc)
        write_ctx = (
            WriteContext.for_project(context) if store.path.name != ":memory:" else None
        )
        if write_ctx is not None:
            for item in planned:
                if not item["needs_write"]:
                    continue
                path, raw, before = item["path"], item["raw"], item["disk_bytes"]
                after_sha = digest(raw)
                path.parent.mkdir(parents=True, exist_ok=True)
                _apply_one(
                    write_ctx,
                    _change(write_ctx, path, raw, before=before, before_known=True),
                    command="discuss publish",
                    authorization=None,
                    no_quiet=True,
                    on_written=lambda p=path, b=before, s=after_sha: written.append(
                        (p, b, s)
                    ),
                )
    except BaseException:
        for path, before, after_sha in reversed(written):
            if not path.is_file() or digest(path.read_bytes()) != after_sha:
                continue
            if before is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(before)
        raise

    def _rollback_disk():
        import contextlib

        from expnote.research.writeback import _append_audit

        for path, before, after_sha in reversed(written):
            if not path.is_file() or digest(path.read_bytes()) != after_sha:
                continue
            if before is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(before)
            if write_ctx is not None:
                with contextlib.suppress(OSError):
                    _append_audit(
                        write_ctx,
                        {
                            "command": "discuss publish",
                            "op": "rollback",
                            "path": file_key(context.resolved, path),
                            "revertedSha256": after_sha,
                            "restoredSha256": digest(before)
                            if before is not None
                            else None,
                        },
                    )

    return {
        "documents": results,
        "_rollbacks": [_rollback_disk] if written else [],
        "_warnings": [
            {
                "code": "ROUND_MODE_SWITCHED",
                "message": "Round mode switched to documents",
            }
        ]
        if switched
        else [],
    }


def rulings(context, topic, include_all=False):
    from expnote.research.decision_store import read_store

    with read_store(context.entry.id) as store:
        return (
            [
                r
                for r in store.rows()
                if f"topic:{topic}" in " ".join(r.get("targets", []))
                and (include_all or r["status"] == "confirmed")
            ]
            if store
            else []
        )


def find(store, context, topic, terms, include_versions=False):
    from expnote.research.textkit import fold

    needles = [fold(t) for t in terms.split()]
    hits = []

    def add(kind, body, **fields):
        if all(t in fold(body) for t in needles):
            hits.append(
                dict(
                    type=kind,
                    excerpt=body,
                    **(
                        {
                            "path": None,
                            "sectionPath": [],
                            "seq": None,
                            "line": None,
                            "status": None,
                            "answeredItems": [],
                        }
                        | fields
                    ),
                )
            )

    for ruling in rulings(context, topic):
        add(
            "ruling",
            ruling["decided"],
            status=ruling["status"],
            decisionNumber=ruling["number"],
            destination={
                "kind": "decision",
                "topic": topic,
                "decisionNumber": ruling["number"],
                "scope": ruling.get("scope", "research"),
            },
        )
    for n in map_read(store, context, topic)["nodes"]:
        add(
            "map-node",
            n["statement"],
            status=n["status"],
            node_id=n["node_id"],
            destination={
                "kind": "map-node",
                "topic": topic,
                "nodeId": n["node_id"],
            },
        )
    for doc in store.rows("discussion_docs"):
        if doc["topic_id"] != topic:
            continue
        versions = [
            v
            for v in store.rows("doc_versions")
            if v["doc_id"] == doc["doc_id"]
            and (include_versions or v["version_seq"] == doc["current_version_seq"])
        ]
        for version in versions:
            headings = []
            for line_no, line in enumerate(
                revision_text(context.entry.id, version["sha256"]).splitlines(), 1
            ):
                heading = re.match(r"^(#{1,6})\s+(.+)", line)
                if heading:
                    headings = headings[: len(heading[1]) - 1] + [heading[2]]
                add(
                    f"{doc['doc_kind']}-section",
                    line,
                    docId=doc["doc_id"],
                    versionSeq=version["version_seq"],
                    seq=doc["seq"],
                    path=doc["file_key"],
                    sectionPath=list(headings),
                    status=version.get("author_status"),
                    destination={
                        "kind": "document",
                        "topic": topic,
                        "docId": doc["doc_id"],
                        "versionSeq": version["version_seq"],
                        "section": headings[-1] if headings else None,
                        "line": line_no,
                    },
                    answeredItems=[
                        r["annotation_id"]
                        for r in store.rows("annotation_replies")
                        if any(
                            ref.split(" §")[0]
                            in (
                                str(doc["seq"]),
                                str(doc["seq"]).zfill(2),
                                doc["file_key"],
                            )
                            and (
                                " §" not in ref
                                or any(
                                    h.startswith(ref.split(" §")[1]) for h in headings
                                )
                            )
                            for ref in json.loads(r["refs_json"])
                        )
                    ],
                    line=line_no,
                )
    for ann in store.rows("annotations"):
        if ann["topic_id"] != topic or ann["visibility"] != "published":
            continue
        doc = next(
            (d for d in store.rows("discussion_docs") if d["doc_id"] == ann["doc_id"]),
            None,
        )
        anchor = json.loads(ann["anchor_json"] or "{}")
        location = dict(
            docId=doc["doc_id"] if doc else None,
            versionSeq=ann["version_seq"],
            annId=ann["id"],
            seq=doc["seq"] if doc else None,
            path=doc["file_key"] if doc else None,
            sectionPath=anchor.get("sectionPath", []),
            line=anchor.get("source", anchor).get("lineStart"),
            destination=(
                {
                    "kind": "annotation",
                    "topic": topic,
                    "docId": doc["doc_id"],
                    "versionSeq": ann["version_seq"],
                    "annId": ann["id"],
                }
                if doc
                else {
                    "kind": "topic-annotation",
                    "topic": topic,
                    "annId": ann["id"],
                }
            ),
        )
        add("feedback", ann["body"], status=ann["status"], **location)
        for reply in store.rows("annotation_replies"):
            if reply["annotation_id"] == ann["id"]:
                add(
                    "reply",
                    reply["body"],
                    answeredItems=[ann["id"]],
                    status=ann["status"],
                    **location,
                )
    return hits


def _import_passages(text):
    lines = text.splitlines(keepends=True)
    passages = []
    i = 0
    while i < len(lines):
        column = lines[i].find("by user:")
        if column < 0:
            i += 1
            continue
        start = i
        if column == 0:
            i += 1
            while i < len(lines) and lines[i].strip():
                i += 1
            body = "".join(lines[start:i])
        else:
            body = lines[i][column:]
            i += 1
        anchor = {
            "source": {
                "lineStart": start + 1,
                "lineEnd": i,
                "excerpt": body,
                "match": "exact",
            }
        }
        if column:
            anchor["insertAt"] = {"line": start + 1, "column": column + 1}
        passages.append({"body": body, "anchor": anchor})
    return passages


def plan_import(store, context, source, topic, title=None, mapping=None):
    """Build and validate the entire import without mutating files or SQLite."""
    from pathlib import Path

    source = Path(source)
    safe_slug(topic)
    mapping = mapping or {}
    if not isinstance(mapping, dict):
        raise conflict("import map must be a mapping of relative paths")
    files = sorted(source.rglob("*.md")) if source.is_dir() else [source]
    root = document_dir(context.resolved, context.profile, "discuss") / topic
    existing = [d for d in store.rows("discussion_docs") if d["topic_id"] == topic]
    used = {d["seq"] for d in existing}
    documents = []
    for path in files:
        relative = path.relative_to(source) if source.is_dir() else Path(path.name)
        if "_expnote" in relative.parts:
            continue
        override = mapping.get(relative.as_posix(), {})
        numbered = re.fullmatch(r"(\d+)_(.+)\.md", path.name)
        if not numbered and not all(k in override for k in ("seq", "kind", "round")):
            raise conflict(
                f"{relative}: filename must have an NN_ prefix or a complete map entry"
            )
        seq = override.get("seq", int(numbered[1]) if numbered else None)
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1 or seq in used:
            raise conflict(f"{relative}: duplicate or invalid seq {seq}")
        used.add(seq)
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
        author = parse_author_block(
            text, path if numbered else f"{seq:02d}_{path.name}"
        )
        target = root / relative
        if not target.resolve().is_relative_to(root.resolve()):
            raise conflict("import path escapes topic")
        if target.exists() and (
            target.resolve() != path.resolve() or target.read_bytes() != raw
        ):
            raise conflict(f"refusing to overwrite {target}")
        documents.append(
            dict(
                path=relative.as_posix(),
                file_key=file_key(context.resolved, target),
                seq=seq,
                kind=override.get(
                    "kind", "summary" if len(relative.parts) == 1 else "report"
                ),
                round_no=override.get("round"),
                rule="map" if override else None,
                author=author,
                raw=raw,
                passages=_import_passages(text),
            )
        )
    if not documents:
        raise conflict("no Markdown documents to import")
    documents.sort(key=lambda d: d["seq"])
    offset = max(
        (
            r["round_no"]
            for r in store.rows("discussion_rounds")
            if r["topic_id"] == topic
        ),
        default=0,
    )
    # A newly created topic's automatic initial round is replaced at apply time.
    rounds = []
    tops = [d for d in documents if "/" not in d["path"]]
    for doc in tops:
        if doc["kind"] == "summary":
            number = doc["round_no"] or offset + len(rounds) + 1
            rounds.append(dict(round_no=number, mode="documents", status="closed"))
            doc["round_no"] = number
            doc["rule"] = doc["rule"] or "top_level"
        elif doc["round_no"] is None:
            doc["round_no"] = rounds[-1]["round_no"] if rounds else offset or None
            doc["rule"] = doc["rule"] or "previous_round"
    summaries = [d for d in tops if d["kind"] == "summary"]
    for doc in documents:
        if doc["round_no"] is None:
            citing = next(
                (
                    t
                    for t in summaries
                    if doc["path"] in t["raw"].decode("utf-8-sig")
                    or re.search(
                        rf"(?<!\d){doc['seq']:02d}\s*§", t["raw"].decode("utf-8-sig")
                    )
                ),
                None,
            )
            following = next((t for t in summaries if t["seq"] > doc["seq"]), None)
            selected = citing or following or (summaries[-1] if summaries else None)
            doc["round_no"] = selected["round_no"] if selected else offset or None
            doc["rule"] = (
                f"cited_by:{citing['seq']:02d}"
                if citing
                else "next_top_level"
                if following
                else "last_round"
            )
    known = {r["round_no"] for r in rounds} | {
        r["round_no"] for r in store.rows("discussion_rounds") if r["topic_id"] == topic
    }
    summary_rounds = {d["round_no"] for d in existing if d["doc_kind"] == "summary"}
    for doc in documents:
        if (
            doc["kind"] not in ("summary", "report", "note")
            or doc["round_no"] not in known
        ):
            raise conflict(f"{doc['path']}: invalid kind or round")
        if doc["kind"] == "summary":
            if doc["round_no"] in summary_rounds:
                raise conflict("duplicate summary in round")
            summary_rounds.add(doc["round_no"])
    if len({r["round_no"] for r in rounds}) != len(rounds):
        raise conflict("duplicate planned round")
    return dict(
        topic=topic,
        title=title or topic,
        rounds=rounds,
        documents=documents,
        byUserPassages=sum(len(d["passages"]) for d in documents),
    )


def import_plan_data(plan):
    return {
        **plan,
        "documents": [
            {k: v for k, v in d.items() if k not in ("raw", "passages")}
            for d in plan["documents"]
        ],
    }


def apply_import(store, context, plan, created):
    """Caller holds the lock and transaction; created paths are rollback-owned."""
    from expnote.db import now_iso
    from expnote.research.writeback import project_state_dir

    topic = plan["topic"]
    if not any(t["topic_id"] == topic for t in store.rows("discussion_topics")):
        store.create_round(topic, title=plan["title"])
        store.conn.execute("DELETE FROM discussion_rounds WHERE topic_id=?", (topic,))
    for row in plan["rounds"]:
        store.insert(
            "discussion_rounds",
            dict(
                topic_id=topic,
                **row,
                opened_by=store.actor,
                opened_at=now_iso(),
                closed_at=now_iso(),
            ),
        )
    root = document_dir(context.resolved, context.profile, "discuss") / topic

    def track_dirs(path):
        missing = []
        parent = path.parent
        while not parent.exists():
            missing.append((parent, None))
            parent = parent.parent
        created.extend(reversed(missing))

    for entry in plan["documents"]:
        path = root / entry["path"]
        raw = entry["raw"]
        sha = digest(raw)
        if not path.exists():
            track_dirs(path)
            _apply_one(
                WriteContext.for_project(context),
                _change(
                    WriteContext.for_project(context),
                    path,
                    raw,
                    before=None,
                    before_known=True,
                ),
                command="discuss import",
                authorization=None,
                no_quiet=True,
                on_written=lambda p=path, s=sha: created.append((p, s)),
            )
        revision = project_state_dir(context.entry.id) / "revisions" / f"{sha}.md"
        rev_missing = not revision.exists()
        if rev_missing:
            track_dirs(revision)
        persist_revision(context.entry.id, raw)
        if rev_missing:
            created.append((revision, sha))
        author = entry["author"]
        doc = dict(
            doc_id=f"DOC-{len(store.rows('discussion_docs')) + 1:04d}",
            topic_id=topic,
            doc_kind=entry["kind"],
            slug=author["slug"],
            title=author["title"],
            file_key=file_key(context.resolved, path),
            seq=entry["seq"],
            round_no=entry["round_no"],
            current_sha256=sha,
            disk_sha256=sha,
            current_version_seq=1,
            created_at=now_iso(),
            updated_at=now_iso(),
            version=1,
        )
        store.insert("discussion_docs", doc)
        store._version(
            doc,
            sha,
            None,
            source="import",
            author_model=author.get("model"),
            dispatcher=author.get("dispatcher"),
            author_status=author.get("author_status"),
        )
        store.event("doc", doc["doc_id"], "import", None, doc)
        for passage in entry["passages"]:
            number = (
                max((a["number"] for a in store.rows("annotations")), default=0) + 1
            )
            anchor = passage["anchor"]
            anchor["source"].update(path=doc["file_key"], versionSeq=1, sha256=sha)
            at = now_iso()
            ann = dict(
                number=number,
                id=f"ANN-{number:04d}",
                topic_id=topic,
                doc_id=doc["doc_id"],
                version_seq=1,
                version_sha256=sha,
                kind="comment",
                origin="import",
                author_type="user",
                author_id="user",
                status="open",
                visibility="published",
                user_rev=store.next_user_rev(),
                anchor_json=json.dumps(anchor, ensure_ascii=False),
                body=passage["body"],
                round_no=entry["round_no"],
                created_at=at,
                updated_at=at,
                published_at=at,
                version=1,
            )
            store.insert("annotations", ann)
            store.event("annotation", ann["id"], "import", None, ann)
    return import_plan_data(plan)


def feedback_markdown(store, topic_id) -> bytes:
    store.get("discussion_topics", topic_id)
    parts = [f"# Feedback: {topic_id}\n\n"]
    replies = store.rows("annotation_replies")
    docs_by_id = {d["doc_id"]: d for d in store.rows("discussion_docs")}
    for ann in store.rows("annotations"):
        if ann["topic_id"] != topic_id or ann["visibility"] != "published":
            continue
        anchor = json.loads(ann["anchor_json"] or "{}")
        source = anchor.get("source", {})
        doc = docs_by_id.get(ann["doc_id"]) if ann["doc_id"] else None
        path_str = source.get("path") or anchor.get("path") or (
            doc["file_key"] if doc else ""
        )
        line_start = (
            source.get("lineStart")
            if "lineStart" in source
            else anchor.get("lineStart", anchor.get("insertAt", ""))
        )
        line_end = (
            source.get("lineEnd")
            if "lineEnd" in source
            else anchor.get("lineEnd", anchor.get("insertAt", ""))
        )
        excerpt = source.get("excerpt") or anchor.get("exact", "")
        parts.append(
            f"## {ann['id']}\n\nOrigin: {ann['origin']}; "
            f"author_type: {ann['author_type']}; status: {ann['status']}\n\n"
        )
        parts.append(ann["body"] + "\n\n")
        if line_start != "" or line_end != "":
            parts.append(f"Anchor: {path_str} lines {line_start}:{line_end}\n\n")
        else:
            parts.append(f"Anchor: {path_str or ann.get('target') or 'topic'}\n\n")
        parts.append(excerpt + "\n\n")
        if ann["decision_number"] is not None:
            parts.append(
                f"Ruling: {ann['decision_scope']}:{ann['decision_number']}\n\n"
            )
        for reply in replies:
            if reply["annotation_id"] == ann["id"]:
                parts.append(
                    f"### Reply {reply['reply_id']} ({reply['author_type']})\n\n"
                    + reply["body"]
                    + "\n\n"
                )
    return "".join(parts).encode("utf-8")


def sync_feedback_export(context, store, topic_id, *, force=False):
    from expnote.research.writeback import plan_owned_file

    ctx = WriteContext.for_project(context)
    target = (
        document_dir(context.resolved, context.profile, "discuss")
        / topic_id
        / "_expnote/FEEDBACK.md"
    )
    data = feedback_markdown(store, topic_id)
    key = f"feedback_export_sha256:{topic_id}"
    with write_lock(ctx), store.transaction():
        change = plan_owned_file(ctx, target, data, "discussion-feedback")
        if (
            change
            and change.before_sha256
            and not force
            and change.before_sha256 != store.meta_get(key)
        ):
            raise ResearchError(
                "EXPORT_DIVERGED", f"{target} changed outside expnote", exit_code=5
            )
        if change:
            _apply_one(
                ctx,
                change,
                command="discuss feedback-export",
                authorization=None,
                no_quiet=True,
            )
        store.meta_set(key, digest(data))


def export_topic(context, *, topic_id, **options):
    """Export the topic folder with its original relative document paths."""
    return export_round(context, round_id=topic_id, **options)


def map_read(store, context, topic_id, *, since_round=None):
    """Read the map, deriving display states from current decisions and edges."""
    from expnote.research.decision_store import read_store

    store.get("discussion_topics", topic_id)
    with read_store(context.entry.id) as decisions:
        rows = decisions.rows() if decisions else []
    decisions = {(d.get("scope", "research"), d["number"]): d for d in rows}
    nodes = {
        n["node_id"]: dict(n, evidence=json.loads(n["evidence_json"]))
        for n in store.rows("map_nodes")
        if n["topic_id"] == topic_id
    }
    edges = [e for e in store.rows("map_edges") if e["topic_id"] == topic_id]
    links = [r for r in store.rows("map_rulings") if r["topic_id"] == topic_id]
    fixed = set()
    for ident, n in nodes.items():
        n["status"] = n["own_status"]
        d = decisions.get((n["decision_scope"], n["decision_number"]))
        if n["kind"] == "ruling" and d:
            n["status"] = {
                "proposed": "unconfirmed",
                "confirmed": "ruled",
                "superseded": "superseded",
                "rejected": "rejected",
            }[d["status"]]
            n["statusReason"] = d["id"]
            fixed.add(ident)
            continue
        eligible = [
            (decisions[(r["decision_scope"], r["decision_number"])], r)
            for r in links
            if r["node_id"] == ident
            and (r["decision_scope"], r["decision_number"]) in decisions
            and decisions[(r["decision_scope"], r["decision_number"])]["status"]
            == "confirmed"
        ]
        if eligible:
            d, r = max(eligible, key=lambda pair: (pair[0]["date"], pair[0]["number"]))
            n["status"], n["statusReason"] = r["effect"], d["id"]
            fixed.add(ident)
    # Only rejection suppresses a superseding edge; supersession itself cannot
    # change that predicate, so cycles require no recursive evaluation.
    for e in edges:
        if (
            e["removed_round"] is None
            and e["rel"] == "supersedes"
            and e["src"] in nodes
            and e["dst"] in nodes
            and nodes[e["src"]]["status"] != "rejected"
            and e["dst"] not in fixed
        ):
            nodes[e["dst"]]["status"] = "superseded"
            nodes[e["dst"]]["statusReason"] = f"superseded by {e['src']}"
    changes = [
        dict(
            r,
            before=json.loads(r["before_json"]) if r["before_json"] else None,
            after=json.loads(r["after_json"]) if r["after_json"] else None,
        )
        for r in store.rows("map_changes")
        if r["topic_id"] == topic_id
        and (since_round is None or r["round_no"] > since_round)
    ]
    edge_touched = {
        e["dst"]
        for e in edges
        if since_round is not None
        and e["rel"] == "supersedes"
        and max(e["created_round"], e["removed_round"] or 0) > since_round
    }
    result = {
        "nodes": [
            n
            for n in nodes.values()
            if since_round is None
            or n["updated_round"] > since_round
            or n["node_id"] in edge_touched
        ],
        "edges": [
            e
            for e in edges
            if since_round is None
            or max(e["created_round"], e["removed_round"] or 0) > since_round
        ],
        "changes": changes,
    }
    result["mermaid"] = mermaid_text(result)
    return result


def map_apply(
    store,
    context,
    topic_id,
    round_no,
    ops,
    *,
    actor_type="agent",
    actor="cli",
    ruling_links=None,
):
    """Apply transaction-owned map operations and record every mutation."""
    from expnote.db import now_iso

    store.get("discussion_topics", topic_id)
    aliases = {}

    def node(ref):
        ident = aliases.get(ref, ref)
        row = store.conn.execute(
            "SELECT * FROM map_nodes WHERE topic_id=? AND node_id=?", (topic_id, ident)
        ).fetchone()
        if row is None:
            raise conflict(f"unknown map node: {ref}")
        return dict(row)

    def record(op, target, before, after):
        store.insert(
            "map_changes",
            dict(
                topic_id=topic_id,
                round_no=round_no,
                actor_type=actor_type,
                actor=actor,
                op=op,
                target=target,
                before_json=json.dumps(before) if before else None,
                after_json=json.dumps(after) if after else None,
                at=now_iso(),
            ),
        )

    def evidence(values):
        out = []
        for value in values:
            if isinstance(value, dict):
                out.append(dict(seq=int(value["seq"]), section=value.get("section")))
            else:
                match = re.fullmatch(r"(\d+)(?:\s*§\s*(.+))?", value)
                if not match:
                    raise conflict(f"invalid map evidence: {value}")
                out.append(dict(seq=int(match[1]), section=match[2]))
        return json.dumps(out, ensure_ascii=False)

    if not isinstance(ops, list):
        raise conflict("map must be a list")
    for op in ops:
        if not isinstance(op, dict) or len(op) != 1:
            raise conflict("invalid map operation")
        action, value = next(iter(op.items()))
        if action in ("add", "set"):
            for key in ("status", "own_status"):
                if value.get(key) in ("ruled", "rejected", "parked", "superseded"):
                    raise ResearchError(
                        "MAP_STATUS_DERIVED",
                        "map status is derived from rulings and edges",
                        exit_code=5,
                    )
            if "status" in value or value.get("own_status", "open") not in (
                "open",
                "unconfirmed",
                "supported",
            ):
                raise conflict("use own_status: open, unconfirmed or supported")
            if action == "add" and value.get("kind") not in (
                "claim",
                "question",
                "ruling",
                "route",
                "risk",
                "definition",
            ):
                raise ResearchError(
                    "USAGE_BAD_OPTION",
                    "map node kind must be claim, question, ruling, route, "
                    "risk or definition",
                    exit_code=2,
                )
            before = node(value["id"]) if action == "set" else None
            if before:
                row = dict(before)
            else:
                number = (
                    max(
                        (
                            int(n["node_id"][1:])
                            for n in store.rows("map_nodes")
                            if n["topic_id"] == topic_id
                        ),
                        default=0,
                    )
                    + 1
                )
                row = dict(
                    topic_id=topic_id,
                    node_id=f"N{number}",
                    kind=value["kind"],
                    statement=value["statement"],
                    own_status="open",
                    main_line=1,
                    parent_node=None,
                    evidence_json="[]",
                    decision_scope=None,
                    decision_number=None,
                    created_round=round_no,
                    updated_round=round_no,
                    version=0,
                )
            for key in ("statement", "own_status"):
                if key in value:
                    row[key] = value[key]
            if "main" in value:
                row["main_line"] = int(bool(value["main"]))
            if "parent" in value:
                if value["parent"]:
                    parent_id = node(value["parent"])["node_id"]
                    if parent_id == row["node_id"]:
                        raise conflict("map node cannot be its own parent")
                    cursor_id = parent_id
                    seen_parents = {row["node_id"]}
                    while cursor_id:
                        if cursor_id in seen_parents:
                            raise conflict(
                                "map parent hierarchy cannot contain a cycle"
                            )
                        seen_parents.add(cursor_id)
                        parent_row = store.conn.execute(
                            "SELECT parent_node FROM map_nodes "
                            "WHERE topic_id=? AND node_id=?",
                            (topic_id, cursor_id),
                        ).fetchone()
                        cursor_id = parent_row["parent_node"] if parent_row else None
                    row["parent_node"] = parent_id
                else:
                    row["parent_node"] = None
            if "evidence" in value:
                row["evidence_json"] = evidence(value["evidence"])
            row["updated_round"], row["version"] = round_no, row["version"] + 1
            if before:
                store.conn.execute(
                    "UPDATE map_nodes SET "
                    + ",".join(f"{k}=?" for k in row)
                    + " WHERE topic_id=? AND node_id=?",
                    (*row.values(), topic_id, row["node_id"]),
                )
            else:
                store.insert("map_nodes", row)
            if value.get("ref"):
                if value["ref"] in aliases:
                    raise conflict("duplicate map alias")
                aliases[value["ref"]] = row["node_id"]
            record(action, row["node_id"], before, row)
        elif action in ("link", "unlink"):
            src, rel, dst = value
            if rel not in (
                "supports",
                "depends-on",
                "contradicts",
                "supersedes",
                "answers",
                "raises",
            ):
                raise ResearchError(
                    "USAGE_BAD_OPTION",
                    "map edge rel must be supports, depends-on, contradicts, "
                    "supersedes, answers or raises",
                    exit_code=2,
                )
            src, dst = node(src)["node_id"], node(dst)["node_id"]
            before = store.conn.execute(
                "SELECT * FROM map_edges WHERE topic_id=? "
                "AND src=? AND rel=? AND dst=?",
                (topic_id, src, rel, dst),
            ).fetchone()
            before = dict(before) if before else None
            if action == "unlink" and not before:
                raise conflict("map edge does not exist")
            row = dict(
                topic_id=topic_id,
                src=src,
                rel=rel,
                dst=dst,
                created_round=round_no if action == "link" else before["created_round"],
                removed_round=round_no if action == "unlink" else None,
            )
            store.conn.execute(
                "INSERT OR REPLACE INTO map_edges VALUES (?,?,?,?,?,?)",
                tuple(row.values()),
            )
            if rel == "supersedes":
                store.conn.execute(
                    "UPDATE map_nodes SET updated_round=?,version=version+1 "
                    "WHERE topic_id=? AND node_id=?",
                    (round_no, topic_id, dst),
                )
            record(action, src + ":" + rel + ":" + dst, before, row)
        else:
            raise conflict(f"unknown map operation: {action}")
    for link in ruling_links or []:
        if link.get("effect") not in ("ruled", "rejected", "parked"):
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "map ruling effect must be ruled, rejected or parked",
                exit_code=2,
            )
        target_node = node(link["node"])
        ident = target_node["node_id"]
        row = dict(
            topic_id=topic_id,
            node_id=ident,
            decision_scope=link["decision_scope"],
            decision_number=link["decision_number"],
            effect=link["effect"],
        )
        store.insert("map_rulings", row)
        if target_node["kind"] == "ruling":
            store.conn.execute(
                "UPDATE map_nodes SET decision_scope=?,decision_number=?,"
                "updated_round=?,version=version+1 WHERE topic_id=? AND node_id=?",
                (
                    link["decision_scope"],
                    link["decision_number"],
                    round_no,
                    topic_id,
                    ident,
                ),
            )
        else:
            store.conn.execute(
                "UPDATE map_nodes SET updated_round=?,version=version+1 "
                "WHERE topic_id=? AND node_id=?",
                (round_no, topic_id, ident),
            )
        record("rule", ident, None, row)
    return aliases


def mermaid_text(map_data):
    nodes = {n["node_id"]: n for n in map_data["nodes"] if n["main_line"]}
    lines = ["graph LR"]
    for ident, n in sorted(nodes.items()):
        label = (
            n["statement"]
            .replace("&", "&amp;")
            .replace('"', "&quot;")
            .replace("\n", " ")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        lines.append(f'    {ident}["{label}"]')
    for e in sorted(map_data["edges"], key=lambda e: (e["src"], e["rel"], e["dst"])):
        if e["removed_round"] is None and e["src"] in nodes and e["dst"] in nodes:
            lines.append(f"    {e['src']} -->|{e['rel']}| {e['dst']}")
    return "\n".join(lines) + "\n"


def mainline_export(context, store, topic_id, *, force=False):
    from expnote.research.writeback import plan_owned_file

    data = map_read(store, context, topic_id)

    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        f"# Main line: {topic_id}",
        "",
        "## Current rulings",
        "",
        "| ID | Ruling |",
        "| --- | --- |",
    ]
    for r in rulings(context, topic_id):
        lines.append(f"| {cell(r['id'])} | {cell(r['decided'])} |")
    lines += [
        "",
        "## Nodes",
        "",
        "| id | kind | status | statement | evidence | round |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for n in data["nodes"]:
        evidence_text = ", ".join(
            f"{int(e['seq']):02d} \u00a7{e['section']}"
            if e.get("section")
            else f"{int(e['seq']):02d}"
            for e in n["evidence"]
        )
        lines.append(
            "| "
            + " | ".join(
                cell(v)
                for v in (
                    n["node_id"],
                    n["kind"],
                    n["status"],
                    n["statement"],
                    evidence_text,
                    n["updated_round"],
                )
            )
            + " |"
        )
    lines += ["", "## Edges", ""]
    lines += [
        f"- {e['src']} {e['rel']} {e['dst']}"
        for e in data["edges"]
        if e["removed_round"] is None
    ]
    lines += ["", "```mermaid", data["mermaid"].rstrip(), "```", ""]
    raw = "\n".join(lines).encode()
    target = (
        document_dir(context.resolved, context.profile, "discuss")
        / topic_id
        / "_expnote/MAINLINE.md"
    )
    ctx = WriteContext.for_project(context)
    key = f"mainline_export_sha256:{topic_id}"
    with write_lock(ctx), store.transaction():
        change = plan_owned_file(ctx, target, raw, "discussion-mainline")
        if (
            change
            and change.before_sha256
            and not force
            and change.before_sha256 != store.meta_get(key)
        ):
            raise ResearchError(
                "EXPORT_DIVERGED",
                f"{target} changed outside expnote; "
                "expnote discuss export-store --apply --force",
                exit_code=5,
            )
        if change:
            _apply_one(
                ctx,
                change,
                command="discuss mainline-export",
                authorization=None,
                no_quiet=True,
            )
        store.meta_set(key, digest(raw))
