"""Research-object actions from an annotation thread (workflow v2, D).

From a published methodology annotation the reader can, after seeing an
editable preview that carries the original quote, document version and
source:

- create a pending Decision (`DSN-...`, status `open`) or link an existing
  pending one -- a Decision that has already been decided is a different
  act and is refused here (`ANNOTATION_LINK_TARGET_DECIDED`);
- link an existing Plan (by its plan id); creating the plan note itself is a
  vault file write under the same project lock as the link;
- ask the agent for a revision or for research through the existing
  per-item batch mechanism: one new annotation (intent `revision` or
  `research`) in its own draft batch, published at once with
  `methodology_store.publish_request(selection=[...], perItem)`.

Every action appends ONE `linked` outcome (`annotation_outcomes.
record_outcome`) to the ORIGINAL annotation naming its target. Recording
an outcome changes neither the original thread's status nor its version,
and creating a target never settles the original question. The outcome
note carries the source (annotation, document + version, section,
quote) and a stable marker `expnote-annotation-link:<action>:<requestId>`
so a retried submit (double click, timeout) finds the outcome it
already recorded and creates nothing twice. The caller owns the
transaction, as with `record_outcome`.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace

from expnote.research import annotation_outcomes as ao
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import anchor_sha
from expnote.research.discussions import annotation_address_fields
from expnote.research.errors import ResearchError

ACTIONS = (
    "create-decision",
    "link-decision",
    "create-plan",
    "link-plan",
    "request-revision",
    "request-research",
)
REQUEST_ACTIONS = {"request-revision": "revision", "request-research": "research"}
_REQUEST_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{7,63}\Z")
_MAX_QUOTE = 500


def _usage(code, message, remediation=None):
    return ResearchError(code, message, exit_code=2, remediation=remediation)


def _conflict(code, message, remediation=None, details=None):
    return ResearchError(
        code, message, exit_code=5, remediation=remediation, details=details or {}
    )


def _text(body, key, what):
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _usage("ANNOTATION_LINK_EMPTY", f"{what} is required nonempty text")
    return value.strip()


def _marker(action, request_id):
    return f"expnote-annotation-link:{action}:{request_id}"


def check_request_id(value):
    """The client idempotency token of one preview confirmation: stable
    across retries of that confirmation, fresh for the next one."""
    if not isinstance(value, str) or not _REQUEST_ID.match(value or ""):
        raise _usage(
            "ANNOTATION_LINK_REQUEST_ID",
            "a link action carries a requestId (8-64 letters, digits, '.', "
            "'_' or '-') identifying this one confirmation",
            "generate a fresh id when the preview opens and keep it across "
            "retries of the same confirmation",
        )
    return value


def _anchor(ann):
    try:
        anchor = json.loads(ann.get("anchor_json") or "{}")
    except (TypeError, ValueError):
        anchor = {}
    return anchor if isinstance(anchor, dict) else {}


def _one_line(text, limit=_MAX_QUOTE):
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[:limit].rstrip() + "…"


def source_lines(ann):
    """The source every preview and outcome note carries: the annotation,
    its document and version (seq + sha), its section and the quoted
    text, then the thread's own first line."""
    anchor = _anchor(ann)
    quote = anchor.get("exact") or anchor.get("text") or ""
    path = anchor.get("sectionPath") or anchor.get("section_path") or []
    if isinstance(path, str):
        path = [path]
    section = " › ".join(str(p) for p in path if str(p).strip())
    sha = str(ann.get("version_sha256") or "")
    lines = [
        f"Annotation: {annotation_address_fields(ann)['address']}",
        f"Document: {ann.get('doc_id')} v{ann.get('version_seq')}"
        + (f" ({sha[:12]})" if sha else ""),
    ]
    if section:
        lines.append(f"Section: {section}")
    if str(quote).strip():
        lines.append(f"Quote: {_one_line(quote)}")
    lines.append(f"Thread: {_one_line(ann.get('body') or '')}")
    return lines


def _outcomes(store, ann_id):
    return ao.outcomes_by_annotation(store, [ann_id]).get(ann_id, [])


def _by_marker(store, ann_id, marker):
    for outcome in _outcomes(store, ann_id):
        if (
            outcome.get("kind") == "linked"
            and marker == (outcome.get("note") or "").partition("\n")[0]
        ):
            return outcome
    return None


def _by_target(store, ann_id, key, value):
    for outcome in _outcomes(store, ann_id):
        if outcome.get("kind") != "linked":
            continue
        if (outcome.get("target") or {}).get(key) == value:
            return outcome
    return None


def _record(
    store, ann, action, marker, target, headline, extra_lines, user_note, actor
):
    lines = [marker, headline, *source_lines(ann), *extra_lines]
    note = "\n".join(lines)
    if user_note:
        note += f"\nNote: {user_note}"
    return ao.record_outcome(
        store, ann["id"], "linked", note=note, target=target, actor=actor
    )


def _guard(store, ann, body):
    """What every action needs: a published, unarchived, non-Overview
    methodology thread. A draft has no thread to link from; an archived
    one is history; an Overview document publishes on save and has no
    batches to request through."""
    if ann.get("visibility") != "published":
        raise _conflict(
            "ANNOTATION_LINK_DRAFT",
            f"{ann['id']} is a draft; publish it before linking research "
            "objects from its thread",
        )
    if (
        not ann.get("doc_id")
        or ann.get("category") == "note"
        or ann["status"] in ("settled", "dismissed")
    ):
        raise _conflict("ANNOTATION_LINK_INACTIVE", "Select an active document thread")
    archived = ms._archived(store, ann["id"])
    if archived or ann.get("archived"):
        raise _conflict(
            "ANNOTATION_LINK_ARCHIVED",
            f"{ann['id']} is archived read-only history",
        )
    if ann.get("doc_id"):
        row = store.conn.execute(
            "SELECT doc_kind FROM discussion_docs WHERE doc_id=?",
            (ann["doc_id"],),
        ).fetchone()
        if row is not None and row[0] in ms.OVERVIEW_DOC_KINDS:
            raise _conflict(
                "ANNOTATION_LINK_OVERVIEW",
                f"research-object actions are not offered for the Overview "
                f"document {ann['doc_id']}",
                "use the document's own plan pages",
            )
    expected = body.get("expectedVersion")
    if type(expected) is not int:
        raise _usage("ANNOTATION_LINK_VERSION", "expectedVersion must be an integer")
    store._check(ann, expected)


def sources_for(store, key, ident):
    """Derive backlinks from the original relationship, including existing targets."""
    return [
        {
            "address": annotation_address_fields(dict(row))["address"],
            "docId": row["doc_id"],
            "versionSeq": row["version_seq"],
        }
        for row in store.conn.execute(
            "SELECT a.* FROM annotations a WHERE a.id IN ("
            "SELECT annotation_id FROM annotation_outcomes WHERE kind='linked' "
            "AND json_extract(target_json, ?) = ?) ORDER BY a.number",
            ("$." + key, ident),
        )
    ]


def _result(action, outcome, *, deduplicated=False, **extra):
    return {
        "action": action,
        "outcome": outcome,
        "deduplicated": bool(deduplicated),
        **extra,
    }


def _options(body):
    raw = body.get("options")
    if not isinstance(raw, list):
        raise _usage(
            "ANNOTATION_LINK_OPTIONS",
            "a pending decision carries at least two options",
            "send options: [{label, text}, {label, text}]",
        )
    options, seen = [], set()
    for item in raw:
        if isinstance(item, dict):
            label, text = item.get("label"), item.get("text")
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            label, text = item
        else:
            raise _usage("ANNOTATION_LINK_OPTIONS", "each option is {label, text}")
        if (
            not isinstance(label, str)
            or not label.strip()
            or not isinstance(text, str)
            or not text.strip()
        ):
            raise _usage(
                "ANNOTATION_LINK_OPTIONS", "each option has a nonempty label and text"
            )
        label = label.strip()
        if label.casefold() in seen:
            raise _usage(
                "ANNOTATION_LINK_OPTIONS", f"option label {label!r} is used twice"
            )
        seen.add(label.casefold())
        options.append({"label": label, "text": text.strip()})
    if len(options) < 2:
        raise _usage(
            "ANNOTATION_LINK_OPTIONS",
            "a pending decision has at least two options",
            "add another option, or link an existing decision",
        )
    return options


def _create_decision(store, ann, body, marker, actor):
    existing = _by_marker(store, ann["id"], marker)
    if existing is not None:
        return _result(
            "create-decision",
            existing,
            deduplicated=True,
            decisionId=(existing.get("target") or {}).get("recordId"),
        )
    title = _text(body, "title", "the decision's title")
    question = _text(body, "question", "the decision's question")
    options = _options(body)
    note = body.get("note") if isinstance(body.get("note"), str) else ""
    description = "\n".join(source_lines(ann))
    words = ms.page_words(
        ("create-decision",),
        shown=[{"label": "create-decision", "description": _one_line(description)}],
        description=description,
        quote=note.strip() or None,
        topic=ann.get("topic_id"),
    )
    # The backlink is the `linked` outcome below; the decision needs no
    # raised-in link to its topic for this act.
    rec_id = ms.new_decision(
        store,
        title=title,
        question=question,
        options=options,
        by=words,
        reasons=note.strip(),
    )
    outcome = _record(
        store,
        ann,
        "create-decision",
        marker,
        {"recordId": rec_id},
        f"Created pending decision {rec_id}",
        [],
        note.strip(),
        actor,
    )
    view = ms.decision(store, rec_id)
    return _result(
        "create-decision",
        outcome,
        decisionId=rec_id,
        decision={
            "id": rec_id,
            "status": view.get("status"),
            "title": view.get("title"),
        },
    )


def _link_decision(store, ann, body, marker, actor):
    target = _text(body, "targetId", "the pending decision's id")
    existing = _by_marker(store, ann["id"], marker) or _by_target(
        store, ann["id"], "recordId", target
    )
    if existing is not None:
        return _result("link-decision", existing, deduplicated=True, decisionId=target)
    try:
        kind = ms._kind(store, target)
    except ResearchError:
        raise ResearchError(
            "ANNOTATION_LINK_TARGET_NOT_FOUND",
            f"no decision {target}",
            exit_code=3,
            remediation="link a pending DSN-... decision, or create one",
        ) from None
    if kind != "decision":
        raise _usage(
            "ANNOTATION_LINK_TARGET_KIND",
            f"{target} is a {kind}, not a decision",
            "link a DSN-... decision; a plan is linked with link-plan",
        )
    view = ms.decision(store, target)
    if view.get("status") != "open":
        raise _conflict(
            "ANNOTATION_LINK_TARGET_DECIDED",
            f"{target} is {view.get('status')}, not pending; linking a "
            "decision that has been made is a different act",
            "create a new pending decision, or link one still open",
            details={"targetId": target, "status": view.get("status")},
        )
    note = body.get("note") if isinstance(body.get("note"), str) else ""
    outcome = _record(
        store,
        ann,
        "link-decision",
        marker,
        {"recordId": target},
        f"Linked pending decision {target}",
        [],
        note.strip(),
        actor,
    )
    return _result(
        "link-decision",
        outcome,
        decisionId=target,
        decision={
            "id": target,
            "status": view.get("status"),
            "title": view.get("title"),
        },
    )


def _plan_title_id(body):
    plan_id = _text(body, "planId", "the plan's id")
    return plan_id


def _link_plan(store, ann, body, marker, actor, view, *, action):
    plan_id = _plan_title_id(body)
    existing = _by_marker(store, ann["id"], marker) or _by_target(
        store, ann["id"], "planId", plan_id
    )
    if existing is not None:
        return _result(action, existing, deduplicated=True, planId=plan_id)
    if action == "create-plan":
        pattern = view.profile.plan_id_regex
        if pattern and not re.fullmatch(pattern, plan_id):
            raise _usage("ANNOTATION_LINK_PLAN_ID", f"Plan id must match {pattern}")
        if view.context.entry.layout == "split":
            from expnote.research.storage import require_storage_ready

            require_storage_ready(view.context)
        # The caller holds the project write lock and annotation transaction.
        # Stage the link before applying the one file edit, so a failed write
        # rolls it back. A retry after a crash recognises the exact source.
        from expnote.research import newnote
        from expnote.research.writeback import WriteContext, apply_changes, plan_changes

        title = _text(body, "planTitle", "the plan title")
        source = annotation_address_fields(ann)["address"]
        tag = f"<!-- {marker} {source} -->"
        page = view.snapshot.plan_page(plan_id)
        if page is None or tag not in page.text.splitlines():
            plan = newnote.plan_new_plan(view, plan_id=plan_id, title=title)
            (edit,) = plan.edits
            edit = replace(
                edit,
                new_text=edit.new_text.rstrip()
                + f"\n\nSource: {source} · v{ann['version_seq']}\n{tag}\n",
            )
            ctx = WriteContext.for_project(view.context, actor)
            changes = plan_changes(ctx, [edit])
            page = {"title": title}
        else:
            changes = []
    else:
        from expnote.research import entities

        page = entities.find_plan(view, plan_id)
        changes = []
    title = None
    if isinstance(page, dict):
        title = page.get("title")
    else:
        title = getattr(page, "title", None)
    if not title and hasattr(page, "get"):
        try:
            title = page.get("title")
        except Exception:  # noqa: BLE001
            title = None
    note = body.get("note") if isinstance(body.get("note"), str) else ""
    verb = "Created and linked" if action == "create-plan" else "Linked"
    outcome = _record(
        store,
        ann,
        action,
        marker,
        {"planId": plan_id},
        f"{verb} plan {plan_id}",
        [],
        note.strip(),
        actor,
    )
    result = _result(
        action, outcome, planId=plan_id, plan={"id": plan_id, "title": title}
    )
    if changes:
        applied = apply_changes(
            ctx, changes, command="discussion annotation-link", lock_held=True
        )
        result["_warnings"] = [*plan.warnings, *applied.warnings]
    return result


def _request_action(store, ann, body, marker, actor, action, project_id=None):
    intent = REQUEST_ACTIONS[action]
    existing = _by_marker(store, ann["id"], marker)
    if existing is not None:
        return _result(action, existing, deduplicated=True)
    if not ann.get("doc_id"):
        raise _conflict(
            "ANNOTATION_LINK_NO_DOCUMENT",
            f"{ann['id']} has no document to revise or research from",
        )
    text = body.get("body") if isinstance(body.get("body"), str) else ""
    if not text.strip():
        headline = (
            "Please revise the quoted passage."
            if intent == "revision"
            else "Please research the quoted passage."
        )
        text = headline + "\n\n" + "\n".join(source_lines(ann))
    text = text.strip()
    source = source_lines(ann)[0]
    if source not in text.splitlines():
        text += "\n\n" + source
    anchor = _anchor(ann)
    # The copy is anchored on the same text as its source: the revision of the
    # version the source annotation was made on (`anchor_rev`).
    source_sha = anchor_sha(store.conn, ann)
    if project_id and "source" not in anchor:
        # A published anchor normally carries its located source already;
        # resolve it as the publish path does when it does not.
        try:
            from expnote.research import discussions

            doc = store.get("discussion_docs", ann["doc_id"])
            anchor = {
                **anchor,
                "source": discussions.source_locate(
                    discussions.doc_text(store, source_sha, project_id),
                    {
                        **anchor,
                        "path": doc["file_key"],
                        "versionSeq": ann["version_seq"],
                        "sha256": ann["version_sha256"],
                    },
                ),
            }
        except Exception:  # noqa: BLE001 - the anchor as stored still annotates
            anchor = _anchor(ann)
    batch = store.create_batch(
        ann["doc_id"],
        expected_version=ann["version_sha256"],
        author_id="user",
        version_seq=ann["version_seq"],
    )
    category = "revise" if intent == "revision" else "read"
    created = store.add_annotation(
        ann["doc_id"],
        expected_version=source_sha,
        body=text,
        anchor=anchor,
        batch_id=batch["batch_id"],
        category=category,
        intent=intent,
        version_seq=ann["version_seq"],
    )
    fresh = store.get("review_batches", batch["batch_id"])
    published = ms.publish_request(
        store,
        batch["batch_id"],
        expected_version=fresh["version"],
        request={
            "rewrite": intent == "revision",
            "research": intent == "research",
            "note": "",
        },
        counts={"send": 1, "notes": 0},
        selection=[
            {
                "id": created["id"],
                "expectedVersion": created["version"],
                "intent": intent,
            }
        ],
    )
    note = body.get("note") if isinstance(body.get("note"), str) else ""
    published_batch = (published.get("batches") or [{}])[0]
    outcome = _record(
        store,
        ann,
        action,
        marker,
        {
            "docId": ann["doc_id"],
            "versionSeq": ann["version_seq"],
            "requestAnnotationId": created["id"],
            "batchId": published_batch.get("batchId") or batch["batch_id"],
            "requestAddress": annotation_address_fields(created)["address"],
        },
        f"Requested {intent} in batch {batch['batch_id']} ({created['id']})",
        [
            f"Request annotation: {created['id']}",
            f"Batch: {published_batch.get('batchId') or batch['batch_id']}",
        ],
        note.strip(),
        actor,
    )
    return _result(
        action,
        outcome,
        requestAnnotationId=created["id"],
        batchId=published_batch.get("batchId") or batch["batch_id"],
        intent=intent,
    )


def perform(store, ann_id, body, *, actor="gui", view=None, project_id=None):
    """Run one research-object action on annotation `ann_id` and return
    {action, outcome, deduplicated, ...target}. The caller owns the
    transaction. `view` (a ProjectView) validates plans against the
    vault; `project_id` only helps resolve a missing anchor source."""
    if not isinstance(body, dict):
        raise _usage(
            "ANNOTATION_LINK_BAD", "a link action is an object {action, requestId, ...}"
        )
    action = body.get("action")
    if action not in ACTIONS:
        raise _usage(
            "ANNOTATION_LINK_UNKNOWN",
            f"an annotation-link action is one of {', '.join(ACTIONS)}, not {action!r}",
        )
    request_id = check_request_id(body.get("requestId"))
    marker = _marker(action, request_id)
    ann = store.get("annotations", ann_id)
    # A retry of a recorded confirmation succeeds even when the thread
    # has since moved (a reply bumped its version): nothing new is made.
    existing = _by_marker(store, ann_id, marker)
    if existing is not None:
        result = _result(action, existing, deduplicated=True)
        if action in ("create-decision", "link-decision"):
            result["decisionId"] = (existing.get("target") or {}).get("recordId")
        if action in ("create-plan", "link-plan"):
            result["planId"] = (existing.get("target") or {}).get("planId")
        if action in REQUEST_ACTIONS:
            target = existing["target"]
            result.update(
                requestAnnotationId=target["requestAnnotationId"],
                batchId=target["batchId"],
                intent=REQUEST_ACTIONS[action],
            )
        return result
    _guard(store, ann, body)
    if action == "create-decision":
        return _create_decision(store, ann, body, marker, actor)
    if action == "link-decision":
        return _link_decision(store, ann, body, marker, actor)
    if action in ("create-plan", "link-plan"):
        return _link_plan(store, ann, body, marker, actor, view, action=action)
    return _request_action(
        store, ann, body, marker, actor, action, project_id=project_id
    )
