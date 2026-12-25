"""Discussion document versioning and read services (no web dependencies)."""

from __future__ import annotations

import contextlib
import difflib
import json
import re
import sqlite3
from datetime import datetime

from expnote.path_guard import (
    NotRegularFileError,
    PathGuardError,
    UnreadableFileError,
    open_regular_nofollow,
    resolve_within,
)
from expnote.research import (
    annotation_address,
    annotation_export,
    attachments,
    doc_ids,
)
from expnote.research.annotation_store import (
    AnnotationStore,
    amend_rev,
    check_version_choice,
    conflict,
    review_pending,
    version_choice_required,
    version_fact,
)
from expnote.research.doc_kinds import DISCUSSION_DOC_KINDS, OVERVIEW_DOC_KINDS
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError
from expnote.research.reanchor import source_lines
from expnote.research.storage_paths import document_dir, file_key, file_path
from expnote.research.workflow import digest, revision_text
from expnote.research.writeback import (
    Change,
    WriteContext,
    _apply_one,
    vault_rel,
    write_lock,
)

GUIDE_REF = "docs/guides/discussion-agent-guide.md"
REMEDIATIONS = {
    "CONFLICT": "run `expnote discuss read --json` (and `topic show --json`) to see "
    f"the current state, then retry; see {GUIDE_REF}",
    "ADDRESS_NOT_FOUND": "check the id or path: `expnote discuss topic show "
    "--json`, `decision list --status all`, `rulings --all`, `round list`",
    "AMBIGUOUS": "pass the DOC id or the full file path, or the full "
    "annotation address such as DOC-0042/ANN-1, instead of the short form",
    "ADDRESS_NEEDS_SCOPE": "write the full address, for example "
    "DOC-0042/ANN-1 or topic:<topic>/ANN-3, or give the document/topic "
    "context the short ANN-1 needs",
    "NOT_FOUND": "check the id with `expnote discuss rulings --all --json`",
    "USAGE_BAD_OPTION": "see `expnote discuss <command> --help` and the respond "
    f"file reference in {GUIDE_REF}",
    "USAGE_EMPTY_TEXT": "give the text; it must not be empty or whitespace",
    "USAGE_TOPIC_REQUIRED": "pass --topic <slug>; `expnote discuss topic list` "
    "shows the topics",
    "USER_ONLY": "relay the user's words first (relayed: [{quote: ...}]) and cite "
    "them as basis",
    "USER_WORDS_REQUIRED": "pass the user's words verbatim (--quote, or the "
    "terminal dialog with --choice; in a respond file quote: or choice:), or let "
    "the user act in the Web UI",
    "USAGE_MISSING_OPTION": "see `expnote discuss <command> --help` for the "
    "options the command needs",
    "USAGE_BAD_ID": "the id names another kind of record; see `expnote "
    "methodology --help` for the commands on methodology records",
    "USAGE_RETIRED_KEY": f"see the respond file reference in {GUIDE_REF}",
    "VERSION_CHOICE_REQUIRED": "add --amend (a small fix: the version number "
    "and its annotations stay, and they follow the edit) or --new-version (a "
    f"substantive rewrite); see {GUIDE_REF}",
    "RETIRED_COMMAND": f"this project is adopted: use the methodology command the "
    f"error names; see {GUIDE_REF} (section (o))",
    "RETIRED_ENDPOINT": f"this project is adopted: use the methodology command the "
    f"error names, or the methodology page; see {GUIDE_REF} (section (o))",
    "PLAN_EXEMPT": "use expnote plan commands for this exempt plan",
    "PLAN_ALREADY_APPROVED": "inspect the link with expnote plan bundle <plan> "
    "--sections methodology",
    "LOOP.PLAN_UNLINKED": "record a methodology plan link or plan request",
    "LOOP.PLAN_UNTESTED": "add a tests link or withdraw the plan",
    "LOOP.NO_FINDING": "record a Finding citing the plan result analysis",
    "LOOP.FINDING_UNRESOLVED": "link each Finding to methodology or mark it "
    "as having no consequence",
    "LOOP.REVIEW_MARK_MISSING": "run expnote methodology review --sync --apply",
    "LOOP.PLAN_STORE_UNREADABLE": "make annotations.sqlite and its SQLite "
    "sidecars readable, or checkpoint the store from a writable directory",
    "FINDING_NEEDS_PLAN_SOURCE": "cite the plan's result note or a linked analysis",
    "BUNDLE_INVALID": "use a fresh bundle from expnote methodology export",
    "RESTORE_INVALID": "repair the source store and run expnote methodology "
    "export again",
    "CHECKSUM_MISMATCH": "restore the original bundle or export a fresh copy",
    "EXPORT_DIR_UNSET": "pass --dest <dir> or configure methodology export-dir",
    "ALREADY_ADOPTED": "nothing to do: `expnote methodology status` shows the "
    "archive and the counts of the first run",
    "ARCHIVED": "the methodology rulings of this project are archived (read-only); "
    "record the change as a new methodology record, or restore the backup "
    "`methodology adopt` wrote",
    "DOC_TEXTS_MISSING": "run `expnote methodology doc write-revisions --apply` "
    "(or repair the revisions it reads), then adopt again",
    "RECOVERY_UNPROVEN": "a two-store commit was interrupted and its decisions "
    "store cannot be read, so the annotations backup is kept too: restore the "
    "decisions store from the backup `methodology adopt` wrote, then open the "
    "project again",
    "ANNOTATION_CATEGORY_UNKNOWN": "pick the category that says what the "
    "annotation asks of the agent: read, dispatch, revise or note",
    "ANNOTATION_INTENT_UNKNOWN": "pick the intent that says what the "
    "annotation is for: comment, question, revision or research (a "
    "record-only note is category=note, not an intent)",
    "USAGE_NOT_A_FILE": "pass a regular file (not a directory, FIFO or device)",
    "USAGE_NOT_UTF8": "save the file as UTF-8 text",
    "USAGE_DUPLICATE_KEY": "give each key of a mapping once in the file",
    "USAGE_PATH_NOT_FOUND": "check the path; input files are relative to the "
    "shell's current directory",
    "MAP_STATUS_DERIVED": "settled/rejected come from a ruling: link it "
    "(rulings[].map or links: [<ruling id>])",
    "EXPORT_DIVERGED": "expnote discuss export-store --apply --force",
    "LOAD_ALREADY_DONE": "record the changes with the `expnote methodology` "
    "write commands, or pass --allow-second-load for a file of new records",
    "EXPORT_OTHER_DOCUMENT": "export to another path, or pass --force to write "
    "this document's text over the other document's file",
    "USAGE_PATH_PROTECTED": "export to a folder outside expnote's own data "
    "and config folders",
    "EXPORT_FAILED": "expnote discuss export-store --apply --force",
    "EXPORT_INVALID": "pass the annotations export directory or JSONL file "
    "written by `expnote discuss export-store`",
    "EXPORT_INCOMPLETE": "put the missing files back (your sync client or git), "
    "or write them again from the store: expnote discuss export-store --apply",
    "EXPORT_UNSAFE_ID": "nothing was exported; the named id has to be a plain "
    "file name (no separators, `..`, reserved or case-colliding names)",
    "VAULT_UNAVAILABLE": "check that the vault or discussions root is mounted "
    "and readable, then run the command again",
    "STORE_NOT_EMPTY": "pass --replace to restore over existing rows",
    "STORE_BACKUP_UNVERIFIED": "check the existing annotations.sqlite.v<N>.bak "
    "(it may be the only good copy), move it aside, then run the command again; "
    "the store was not migrated",
    "USAGE_BAD_PATH": "pass a path to a real directory or file inside the "
    "expected folder, without symbolic links",
    "RESTORE_NEEDS_BUNDLE": "stop the web server and copy a store backup "
    "(annotations.sqlite.v<N>.bak) over annotations.sqlite",
    "DRAFTS_PENDING": "wait for the user's Review complete",
    "REVIEW_NOT_COMPLETE": "reply in the thread and wait for the user's Review "
    "complete before changing the status or recording an outcome",
    "ANNOTATION_LOCKED": "it was answered or sent: add a reply or a new "
    "annotation instead",
    "USAGE_BAD_VALUE": "correct the value the message names, then retry",
    "FEEDBACK_UNREAD": "answer (respond.replies) or acknowledge (ack) the items, "
    "then publish",
    "STORAGE_PATH": "keep document paths inside the topic folder",
    "REVISION_MISSING": "run `expnote check` and repair the revision store",
    "REVISION_INVALID": "run `expnote check` and repair the revision store",
    "AUTHORIZATION_REQUIRED": "pass the user's words verbatim",
    "DEC.TRANSITION": "check the ruling's status with `expnote discuss rulings "
    "--all --json`",
    "DEC.AGENT_NO_AUTH": "a confirmed ruling needs the user's words as basis",
    "DEC.SUPERSEDED_NO_SUCCESSOR": "supersede through a new ruling "
    "(rulings[].supersedes)",
    "DECISION_SCOPES_REQUIRED": "pass scope: research or scope: engineering",
    "USAGE_DECISION_SCOPE": "pass scope: research or scope: engineering",
    "DISCUSS_BROKEN_ANN_REF": "cite only published feedback ids as [[ANN-nnnn]]",
    "ENV_DECISION_STORE": "run `expnote check` and repair decisions.sqlite",
    "GATE_FAILED": "check the ruling's status with `expnote discuss rulings --all`",
    "USAGE_PATH_INSIDE_VAULT": "choose a discussions root outside the vault, the "
    "project and expnote's config and data folders",
    "PROMOTE_USER_ONLY": "the user promotes in their own terminal or with "
    "'Promote to vault' in the Web UI; agents only tell the user",
    "PROMOTE_NOT_CONFIRMED": "run it again and type the topic id exactly",
    "FILE_UNREADABLE": "fix the file's permissions (expnote needs to read it), "
    "then run the command again",
    "IO_ERROR": "check the path, the disk and the permissions, then run the "
    "command again",
    "USAGE_PATH_OUTSIDE_VAULT": "keep document paths inside the vault or the "
    "configured discussions root (`expnote discuss root`)",
    "MAIN_SUBJECT_UNKNOWN": "use a lane id from `expnote discuss roadmap --json` "
    "(subjects[].id), or add the lane with `roadmap apply`",
    "MAIN_NOT_METHODOLOGY": "group only rulings listed by `expnote discuss "
    "rulings --project-wide --all --json`",
    "MAIN_STATEMENT_USER_WORDS": "the user wrote this statement; it can only be "
    "changed in the Web UI (date, subject and members stay editable)",
    "MAIN_MEMBER_TAKEN": "take it out first (`expnote discuss main unassign`) or "
    "list it in the batch file under its new main decision",
    "REVIEW_NOT_PENDING": "it is not in force or the user already reviewed it; "
    "list what awaits review with `expnote discuss review list`",
    "RULING_NOT_IN_FORCE": "name rulings in force (`expnote discuss rulings "
    "--project-wide`)",
    "RULING_SUPERSEDE_SELF": "name the later ruling that restates it with --by",
    "RULING_DOMAIN_MISMATCH": "both must be methodology rulings of the same scope "
    "(`expnote discuss rulings --project-wide --all`)",
    "RULING_NOT_REWORDABLE": "only an agent-worded ruling in force that the user "
    "has not confirmed, corrected or rejected can be reworded; ask the user",
    "DECISION_RULED": "supersede the ruling first (`expnote discuss ruling "
    "supersede OLD --by NEW --authorized-by '<the user's words>'`, or the user "
    "rejects it in the Web UI), or reply under the decision instead "
    "(replies: [{to: DQ-n, body: ...}])",
    "BRIEF_TOO_LONG": "shorten the brief to what this turn found and what the "
    "user has to do; put the detail in a published document and link it",
}
REMEDIATION_FALLBACK = f"see `expnote discuss --help` and {GUIDE_REF}"

# Document kinds: discussion docs belong to a topic; Overview docs are the
# vault documents (plan/evidence/result/analysis) with a NULL topic. Every
# topic projection filters on these, never on ``topic_id is None`` groups.


def _row_get(row, key):
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return row.get(key) if isinstance(row, dict) else None


def _is_discussion_doc(doc):
    return (
        doc is not None
        and _row_get(doc, "doc_kind") in DISCUSSION_DOC_KINDS
        and _row_get(doc, "topic_id") is not None
    )


def _is_overview_doc(doc):
    return doc is not None and _row_get(doc, "doc_kind") in OVERVIEW_DOC_KINDS


def annotation_address_fields(row, *, context_scope=None):
    """The address fields appended to an annotation payload, in fixed order:
    address, label, scope, localNo, legacyId. ``label`` is short inside its
    own scope (``context_scope``) and the full address elsewhere."""
    scope = annotation_address.scope_of(row)
    local_no = _row_get(row, "local_no")
    legacy = _row_get(row, "id")
    if local_no is None:
        return {
            "address": legacy,
            "label": legacy,
            "scope": {"kind": scope.kind, "id": scope.id},
            "localNo": None,
            "legacyId": legacy,
        }
    return {
        "address": annotation_address.render_address(
            scope.kind, scope.id, int(local_no)
        ),
        "label": annotation_address.label_for(row, context_scope=context_scope),
        "scope": {"kind": scope.kind, "id": scope.id},
        "localNo": int(local_no),
        "legacyId": legacy,
    }


def refuse_overview_doc(store, doc_or_id, action="this"):
    """Refuse `action` on an Overview doc (CONFLICT). A doc row or a DOC id."""
    doc = doc_or_id
    if isinstance(doc_or_id, str):
        doc = store.get("discussion_docs", doc_or_id)
    if _is_overview_doc(doc):
        raise ResearchError(
            "CONFLICT",
            f"{action} is refused for an Overview document "
            f"({_row_get(doc, 'doc_id')}, {_row_get(doc, 'doc_kind')}); "
            "Overview documents are annotated where they live, not through "
            "discussions",
            exit_code=5,
            remediation="use `methodology doc show <ref> --annotations` on the "
            "document, or work in the discussion topic",
        )
    return doc


def with_remediation(error):
    """Fill a missing remediation from the catalogue (never leaves it empty)."""
    if not error.remediation:
        error.remediation = REMEDIATIONS.get(error.code, REMEDIATION_FALLBACK)
    return error


def _audit_name(command):
    """`command` ("discuss ...") under the group invoked: discuss or
    methodology (`discuss_cli.invoked`); unchanged outside a command."""
    from expnote.research.discuss_cli import invoked

    return invoked(command)




def _edit_groups(opcodes, new_lines):
    """Non-equal hunks, merged when only blank lines separate them."""
    groups = []
    current = None
    gap = None
    for op in opcodes:
        if op[0] == "equal":
            if current is not None:
                gap = op
            continue
        blank_gap = gap is not None and not "".join(new_lines[gap[3] : gap[4]]).strip()
        if current is not None and blank_gap:
            current += [gap, op]
        else:
            current = [op]
            groups.append(current)
        gap = None
    return groups


def _assumed_items(old_lines, new_lines, op, key, base_loc):
    """v2 classification of one unmarked hunk: comment or edit suggestion."""
    tag, i1, i2, j1, j2 = op
    old_seg, new_seg = old_lines[i1:i2], new_lines[j1:j2]
    if [x.rstrip() for x in new_seg] == [x.rstrip() for x in old_seg]:
        return []
    if not "".join(new_seg).strip() and not "".join(old_seg).strip():
        return []
    start, end = i1 + 1, max(i1 + 1, i2)
    body = "\n".join(new_seg).strip("\n")
    kind, edit = "comment", None
    anchor = {}
    spans = []
    insertion_only = bool(old_seg) and len(old_seg) == len(new_seg)
    if insertion_only:
        for offset, (old, new) in enumerate(zip(old_seg, new_seg, strict=True)):
            for o, a, _b, c, d in difflib.SequenceMatcher(
                None, old, new, autojunk=False
            ).get_opcodes():
                if o == "equal":
                    continue
                if o != "insert":
                    insertion_only = False
                else:
                    spans.append(new[c:d])
                    anchor.setdefault(
                        "insertAt", {"line": i1 + offset + 1, "column": a + 1}
                    )
    if not old_seg:
        start, end = _previous_block_before(old_lines, i1)
    elif insertion_only:
        body = "\n".join(spans)
    else:
        kind = "edit_suggestion"
        before_text = "\n".join(old_seg)
        edit = dict(
            before=before_text,
            after="\n".join(new_seg),
            oldLines=[i1 + 1, i2],
            newLines=[j1 + 1, j2],
        )
        body = edit["after"]
        if not body.strip() and not before_text.strip():
            return []
    if kind == "comment" and not body.strip():
        return []
    anchor.update(_source_result(old_lines, base_loc, start, end, "exact"))
    anchor["attribution"] = "assumed"
    return [
        dict(
            key=key,
            kind=kind,
            body=body,
            edit=edit,
            anchor=anchor,
            attribution="assumed",
        )
    ]


def _tidy(lines):
    """Join lines; runs of blank lines become one; edges trimmed."""
    out = []
    for line in lines:
        if not line.strip():
            if out and out[-1] != "":
                out.append("")
            continue
        out.append(line.rstrip("\r"))
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def edit_items(old_lines, new_lines, base_loc, edit_loc, signatures=None):
    """Feedback items for an edited copy of a document (base text -> edited
    text); `import_comments` keeps the `marked` ones.

    A group is one hunk, or several hunks separated only by blank lines. In a
    group whose added text holds a `by user:` marker:
    - a marker starting a line opens a comment: the text after it and the
      added lines that follow, blank-line separated paragraphs included, up to
      the next marker, heading, horizontal rule or agent signature;
    - a marker after other text on a line: the comment is the rest of that
      line (a table row's closing `|` dropped); the line's text before the
      marker is not part of it;
    - added text that belongs to no comment (before the first marker, after
      a terminator, or before an end-of-line marker) is its own `assumed`
      insertion;
    - a base line rewritten together with a marker gives the comment and an
      `assumed` edit suggestion from the old line to the new text before the
      marker; other rewrites and deletions stay `assumed` edit suggestions.
    A group without a marker yields `assumed` items as before.
    """
    from expnote.research.discuss_marks import (
        DEFAULT_SIGNATURES,
        MARKER,
        is_terminator,
        own_line_marker,
        previous_block,
        strip_row_end,
    )

    signatures = signatures or DEFAULT_SIGNATURES
    opcodes = difflib.SequenceMatcher(
        None, old_lines, new_lines, autojunk=False
    ).get_opcodes()
    out = []
    for g_no, group in enumerate(_edit_groups(opcodes, new_lines), 1):
        added = []  # dicts: line, text, span (prefix, column), base, at, rewrite
        edits = []
        for op in group:
            tag, i1, i2, j1, j2 = op
            old_seg, new_seg = old_lines[i1:i2], new_lines[j1:j2]
            if tag in ("insert", "equal") or (
                tag == "replace" and not "".join(old_seg).strip()
            ):
                added += [
                    dict(line=j1 + k + 1, text=line, span=None, at=i1)
                    for k, line in enumerate(new_seg)
                ]
                continue
            if tag != "replace":
                edits.append(op)
                continue
            # Pair each base line with a later edited line that only adds
            # characters to it; then pair leftover base lines with leftover
            # edited lines that carry a marker (a rewrite plus a comment).
            pieces, unpaired, k_new = [], [], 0
            for oi, old in enumerate(old_seg):
                found = None
                for nj in range(k_new, len(new_seg)):
                    ops = difflib.SequenceMatcher(
                        None, old, new_seg[nj], autojunk=False
                    ).get_opcodes()
                    if old.strip() and all(o[0] in ("equal", "insert") for o in ops):
                        found = (nj, ops)
                        break
                if found is None:
                    unpaired.append(oi)
                    continue
                nj, ops = found
                pieces += [
                    dict(line=j1 + x + 1, text=new_seg[x], span=None, at=i1 + oi)
                    for x in range(k_new, nj)
                ]
                line = new_seg[nj]
                for o, _a, _b, c, d in ops:
                    if o == "insert":
                        pieces.append(
                            dict(
                                line=j1 + nj + 1,
                                text=line[c:d],
                                span=(line[:c], c + 1),
                                base=i1 + oi + 1,
                                at=i1 + oi,
                            )
                        )
                k_new = nj + 1
            pieces += [
                dict(line=j1 + x + 1, text=new_seg[x], span=None, at=i2)
                for x in range(k_new, len(new_seg))
            ]
            leftovers = [oi for oi in unpaired if old_seg[oi].strip()]
            for piece in pieces:
                if (
                    leftovers
                    and piece["span"] is None
                    and MARKER.search(piece["text"])
                ):
                    oi = leftovers.pop(0)
                    piece["rewrite"] = old_seg[oi]
                    piece["base"] = i1 + oi + 1
            added += pieces
            for oi in leftovers:
                edits.append(("delete", i1 + oi, i1 + oi + 1, j1, j1))
        if not any(MARKER.search(e["text"]) for e in added):
            for e_no, op in enumerate([op for op in group if op[0] != "equal"], 1):
                key = g_no if len(group) == 1 else f"{g_no}.{e_no}"
                out += _assumed_items(old_lines, new_lines, op, key, base_loc)
            continue

        comments, inserts, rewrites = [], [], []
        buffer = []
        current = None

        def flush(_inserts=inserts):
            nonlocal buffer
            if any(b["text"].strip() for b in buffer):
                _inserts.append(buffer)
            buffer = []

        for entry in added:
            text = entry["text"]
            match = MARKER.search(text)
            if match:
                if current is not None:
                    comments.append(current)
                    current = None
                after = text[match.end() :].strip()
                if entry["span"] is not None:
                    eol, context = True, entry["span"][0] + text[: match.start()]
                    column = entry["span"][1] + match.start()
                else:
                    eol = not own_line_marker(text, match)
                    context = text[: match.start()]
                    column = match.start() + 1
                    if entry.get("rewrite") is not None:
                        rewrites.append((entry, context.rstrip()))
                    elif eol:
                        buffer.append(dict(entry, text=context.rstrip()))
                flush()
                body = strip_row_end(context, after) if eol else after
                current = dict(
                    line=entry["line"],
                    column=column,
                    base=entry.get("base"),
                    at=entry["at"],
                    eol=eol,
                    before=context.rstrip(),
                    parts=[body],
                    end=entry["line"],
                    open=not eol or not body,
                )
                if not current["open"]:
                    comments.append(current)
                    current = None
                continue
            if entry["span"] is not None:
                # Characters added to a base line, no marker: their own item.
                inserts.append([entry])
                continue
            if current is not None and current["open"]:
                if is_terminator(text, signatures):
                    comments.append(current)
                    current = None
                    buffer.append(entry)
                    continue
                current["parts"].append(text)
                if text.strip():
                    current["end"] = entry["line"]
                continue
            buffer.append(entry)
        if current is not None:
            comments.append(current)
        flush()

        for c_no, comment in enumerate(comments, 1):
            body = _tidy(comment["parts"])
            empty = not body.strip()
            raw_line = new_lines[comment["line"] - 1].strip()
            anchor = _source_result(
                new_lines, edit_loc, comment["line"], comment["end"], "exact"
            )
            if comment["eol"]:
                base_line = comment["base"]
                about = (
                    _source_result(old_lines, base_loc, base_line, base_line, "exact")
                    if base_line
                    else {"lineStart": comment["line"], "lineEnd": comment["line"]}
                )
                about["excerpt"] = comment["before"]
                anchor["insertAt"] = {
                    "line": comment["line"],
                    "column": comment["column"],
                }
            else:
                block = previous_block(old_lines, comment["at"] + 1) or (1, 1)
                about = _source_result(old_lines, base_loc, *block, "exact")
            anchor["about"] = {
                **{k: about.get(k) for k in ("lineStart", "lineEnd", "excerpt")},
                "versionSeq": base_loc.get("versionSeq"),
            }
            anchor["commentLines"] = [comment["line"], comment["end"]]
            anchor["attribution"] = "marked"
            if empty:
                anchor["emptyComment"] = True
            out.append(
                dict(
                    key=f"{g_no}m{c_no}",
                    kind="comment",
                    body=raw_line if empty else body,
                    edit=None,
                    anchor=anchor,
                    attribution="marked",
                    warning=comment["line"] if empty else None,
                )
            )
        for a_no, run in enumerate(inserts, 1):
            first = run[0]
            body = _tidy([e["text"] for e in run])
            if first["span"] is not None:
                anchor = _source_result(
                    old_lines, base_loc, first["base"], first["base"], "exact"
                )
                anchor["insertAt"] = {"line": first["line"], "column": first["span"][1]}
            else:
                start, end = _previous_block_before(old_lines, first["at"])
                anchor = _source_result(old_lines, base_loc, start, end, "exact")
            anchor["addedLines"] = [run[0]["line"], run[-1]["line"]]
            anchor["attribution"] = "assumed"
            out.append(
                dict(
                    key=f"{g_no}a{a_no}",
                    kind="comment",
                    body=body,
                    edit=None,
                    anchor=anchor,
                    attribution="assumed",
                )
            )
        for r_no, (entry, after) in enumerate(rewrites, 1):
            anchor = _source_result(
                old_lines, base_loc, entry["base"], entry["base"], "exact"
            )
            anchor["attribution"] = "assumed"
            out.append(
                dict(
                    key=f"{g_no}r{r_no}",
                    kind="edit_suggestion",
                    body=after,
                    edit=dict(
                        before=entry["rewrite"],
                        after=after,
                        oldLines=[entry["base"], entry["base"]],
                        newLines=[entry["line"], entry["line"]],
                    ),
                    anchor=anchor,
                    attribution="assumed",
                )
            )
        for e_no, op in enumerate(edits, 1):
            out += _assumed_items(old_lines, new_lines, op, f"{g_no}e{e_no}", base_loc)
    return out


def prepare_store(context, *, actor=None):
    """What every discussion command runs before it reads or writes.

    The decision store gets its domain column on the first command
    (`decision_store.ensure_domain`, once per store). The discussion store,
    when the project has one, is opened once: a schema older than this code
    is migrated under the project's write lock, then the `_expnote` store
    backup is rewritten; a current store runs only the open-time steps of
    `AnnotationStore.open`, which write only when a guard, a stored text or
    `meta.batch_instructions_since` is missing and the store's lock is free
    within a fraction of a second. A
    project without a discussion store is left without one. Files on disk
    are not read: a document's text is what the store holds.
    """
    from expnote.research.annotation_store import SCHEMA_VERSION, store_path
    from expnote.research.decision_store import ensure_domain
    from expnote.research.writeback import _append_audit

    project = context.entry.id
    ensure_domain(project)
    if not store_path(project).is_file():
        return
    ctx = WriteContext.for_project(context, actor=actor)
    with AnnotationStore.open_for_preview(project) as store:
        current = int(store.meta_get("schema_version") or 1) >= SCHEMA_VERSION
    if current:
        with AnnotationStore.open(project, actor=ctx.actor):
            return
    with write_lock(ctx), AnnotationStore.open(project, actor=ctx.actor) as store:
        migrated = getattr(store, "migrated", False)
    if not migrated:
        return
    with contextlib.suppress(OSError):
        _append_audit(ctx, {"command": "discuss migrate", "op": "store-mutation"})
    with AnnotationStore.open(project, actor=ctx.actor) as store:
        with contextlib.suppress(ResearchError, OSError):
            annotation_export.sync_export(
                store, ctx, annotations_export_path(context), command="discuss migrate"
            )


def store_text(store, raw):
    """Keep `raw` as a document text in `doc_texts` (once per sha256) and
    return its sha256. A text already stored is left as it is."""
    from expnote.db import now_iso

    sha = digest(raw)
    if not store.conn.execute(
        "SELECT 1 FROM doc_texts WHERE sha256=?", (sha,)
    ).fetchone():
        store.conn.execute(
            "INSERT INTO doc_texts(sha256, body, size, stored_at) VALUES(?,?,?,?)",
            (sha, bytes(raw), len(raw), now_iso()),
        )
    return sha


def _stored_body(store, sha):
    try:
        row = store.conn.execute(
            "SELECT body FROM doc_texts WHERE sha256=?", (sha,)
        ).fetchone()
    except sqlite3.OperationalError as error:
        # A store older than schema 13 has no doc_texts table.
        if "no such table" not in str(error):
            raise
        return None
    if row is None:
        return None
    raw = bytes(row[0])
    if digest(raw) != sha:
        raise ResearchError(
            "REVISION_INVALID", f"stored text does not match {sha}", exit_code=6
        )
    return raw


def doc_bytes(store, sha, project):
    """The bytes of document version `sha`: from `doc_texts` in `store`, or,
    when the store has no text for it, from the revision file (checked by
    `workflow.revision_text`)."""
    raw = _stored_body(store, sha)
    if raw is not None:
        return raw
    from expnote.research.writeback import project_state_dir

    revision_text(project, sha)
    return (project_state_dir(project) / "revisions" / f"{sha}.md").read_bytes()


def doc_text(store, sha, project):
    """The text of document version `sha`: from `doc_texts` in `store`, or,
    when the store has no text for it, `workflow.revision_text`. Every read of
    a document's text on the discussion side goes through here."""
    raw = _stored_body(store, sha)
    if raw is not None:
        return raw.decode("utf-8-sig")
    return revision_text(project, sha)


def _previous_block_before(lines, count):
    """1-based (start, end) of the block ending at or before line `count`."""
    start = end = max(1, count)
    while end > 1 and end <= len(lines) and not lines[end - 1].strip():
        end -= 1
    start = end
    while start > 1 and lines[start - 2].strip():
        start -= 1
    return start, end


def safe_slug(value):
    if not re.fullmatch(r"[\w-]+", value, re.UNICODE) or value in (".", ".."):
        raise ResearchError(
            "USAGE_BAD_OPTION", "expected a safe folder or file slug", exit_code=2
        )
    return value


TOPIC_ID_PATTERN = re.compile(r"(\d{8})_([\w-]+)", re.UNICODE)


def validate_topic_id(value):
    """A new topic id is `YYYYMMDD_<slug>`, the date a real calendar day.

    Only creation validates: existing and imported topic folders keep whatever
    name they have.
    """
    safe_slug(value)
    if value == "_expnote":
        # The root's `_expnote/` holds the generated record files.
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "_expnote is reserved for the generated files; choose another topic id",
            exit_code=2,
        )
    match = TOPIC_ID_PATTERN.fullmatch(value)
    valid = match is not None and match.group(2) not in (".", "..")
    if valid:
        try:
            datetime.strptime(match.group(1), "%Y%m%d")
        except ValueError:
            valid = False
    if not valid:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"{value!r} is not a new topic id: new topic ids are YYYYMMDD_<slug> "
            "with a real date (e.g. 20261207_warmup-method)",
            exit_code=2,
            remediation="create one: expnote discuss topic new "
            "YYYYMMDD_<slug> --title <title> --apply",
        )
    return value


def diagram_list(store, topic_id=None, *, include_archived=False):
    """List stored diagrams in stable topic/slug order."""
    rows = store.rows("discussion_diagrams")
    if topic_id is not None:
        rows = [row for row in rows if row["topic_id"] == topic_id]
    if not include_archived:
        rows = [row for row in rows if row["archived_at"] is None]
    return sorted(rows, key=lambda row: (row["topic_id"], row["slug"]))


def diagram_show(store, topic_id, slug):
    """Return one diagram or a coded not-found error."""
    row = next(
        (
            row
            for row in store.rows("discussion_diagrams")
            if row["topic_id"] == topic_id and row["slug"] == slug
        ),
        None,
    )
    if row is None:
        raise ResearchError(
            "NOT_FOUND",
            f"no diagram {slug!r} in discussion topic {topic_id!r}",
            exit_code=3,
        )
    return row


def diagram_set(
    store,
    context,
    topic_id,
    slug,
    *,
    title,
    mermaid,
    summary="",
    round_no=None,
    actor="agent",
):
    """Create or revise a topic diagram, recording its versioned audit event."""
    safe_slug(slug)
    if store.conn.execute(
        "SELECT 1 FROM discussion_topics WHERE topic_id=?", (topic_id,)
    ).fetchone() is None:
        raise ResearchError(
            "NOT_FOUND", f"no discussion topic {topic_id!r}", exit_code=3
        )
    if not isinstance(mermaid, str) or not mermaid.strip():
        raise ResearchError(
            "USAGE_EMPTY_TEXT", "Mermaid source must not be empty or whitespace",
            exit_code=2,
        )
    from expnote.db import now_iso

    diagram_id = f"{topic_id}:{slug}"
    before = next(
        (
            row
            for row in store.rows("discussion_diagrams")
            if row["diagram_id"] == diagram_id
        ),
        None,
    )
    at = now_iso()
    if before is None:
        after = {
            "diagram_id": diagram_id,
            "topic_id": topic_id,
            "slug": slug,
            "title": title,
            "mermaid": mermaid,
            "summary": summary,
            "round_no": round_no,
            "version": 1,
            "updated_by": actor,
            "created_at": at,
            "updated_at": at,
            "archived_at": None,
        }
        store.insert("discussion_diagrams", after)
    else:
        after = {
            **before,
            "title": title,
            "mermaid": mermaid,
            "summary": summary,
            "round_no": round_no,
            "version": before["version"] + 1,
            "updated_by": actor,
            "updated_at": at,
            "archived_at": None,
        }
        store.conn.execute(
            """UPDATE discussion_diagrams
            SET title=?, mermaid=?, summary=?, round_no=?, version=?,
                updated_by=?, updated_at=?, archived_at=NULL
            WHERE diagram_id=?""",
            (
                after["title"],
                after["mermaid"],
                after["summary"],
                after["round_no"],
                after["version"],
                after["updated_by"],
                after["updated_at"],
                diagram_id,
            ),
        )
    store.event("diagram", diagram_id, "set", before, after, actor=actor)
    return after


def diagram_archive(store, topic_id, slug, *, actor="agent"):
    """Soft-delete one diagram."""
    from expnote.db import now_iso

    before = diagram_show(store, topic_id, slug)
    if before["archived_at"] is not None:
        return before
    at = now_iso()
    after = {
        **before,
        "archived_at": at,
        "updated_at": at,
        "updated_by": actor,
    }
    store.conn.execute(
        "UPDATE discussion_diagrams SET archived_at=?, updated_at=?, updated_by=? "
        "WHERE diagram_id=?",
        (after["archived_at"], after["updated_at"], actor, before["diagram_id"]),
    )
    store.event(
        "diagram", before["diagram_id"], "archive", before, after, actor=actor
    )
    return after


def diagram_restore(store, topic_id, slug, *, actor="agent"):
    """Restore a soft-deleted diagram."""
    from expnote.db import now_iso

    before = diagram_show(store, topic_id, slug)
    if before["archived_at"] is None:
        return before
    at = now_iso()
    after = {
        **before,
        "archived_at": None,
        "updated_at": at,
        "updated_by": actor,
    }
    store.conn.execute(
        "UPDATE discussion_diagrams SET archived_at=NULL, updated_at=?, updated_by=? "
        "WHERE diagram_id=?",
        (at, actor, before["diagram_id"]),
    )
    store.event(
        "diagram", before["diagram_id"], "restore", before, after, actor=actor
    )
    return after


def diagrams_markdown(store):
    """Render the active diagrams as deterministic Markdown."""
    lines = ["# Algorithm Flow Diagrams", ""]
    for row in diagram_list(store):
        source = row["mermaid"]
        longest = max(
            (len(run) for run in re.findall(r"`+", source)),
            default=0,
        )
        fence = "`" * max(3, longest + 1)
        lines.extend(
            [
                f"## {row['title']}",
                "",
                (
                    f"Topic: `{row['topic_id']}` · Slug: `{row['slug']}` · "
                    f"Version: {row['version']} · Round: "
                    f"{row['round_no'] if row['round_no'] is not None else '—'} · "
                    f"Updated: `{row['updated_at']}`"
                ),
            ]
        )
        if row["summary"]:
            lines.extend(["", row["summary"]])
        lines.extend(["", f"{fence}mermaid", source, fence, ""])
    return "\n".join(lines).rstrip() + "\n"


DOC_NAME = re.compile(r"(\d+)(?:-(\d+))?_(.+)\.md")


def seq_label(doc):
    """Display label of a document number: `07`, or `17-1` for a sub-sequence."""
    sub = doc.get("sub_seq") or 0
    return f"{int(doc['seq']):02d}" + (f"-{sub}" if sub else "")


def seq_key(doc):
    return (int(doc["seq"]), int(doc.get("sub_seq") or 0))


def seq_names(doc):
    """Every spelling that addresses this document number in a reference."""
    sub = doc.get("sub_seq") or 0
    if sub:
        return {f"{int(doc['seq']):02d}-{sub}", f"{int(doc['seq'])}-{sub}"}
    return {f"{int(doc['seq']):02d}", str(int(doc["seq"]))}


ANN_REF = re.compile(r"\[\[((?:[^\s/\]]+/)?ANN-\d+)\]\]")


def annotation_index(text, store, *, strict=True, scope=None):
    """``[[...]]`` references in `text`, resolved once through
    annotation_address (an explicit address, a legacy id, or a bare local
    number inside `scope`). Each entry keeps the internal `annotation_id`
    and gains its canonical `address` (and `label` in `scope`)."""
    section = []
    mapping = []
    for line in text.splitlines():
        heading = re.match(r"^(#{1,6})\s+(.+)", line)
        if heading:
            level = len(heading[1])
            section = section[: level - 1] + [heading[2]]
        for ident in ANN_REF.findall(line):
            try:
                ann = annotation_address.resolve_annotation(store, ident, scope=scope)
            except ResearchError:
                if strict:
                    raise
                mapping.append(
                    {
                        "annotation_id": ident,
                        "section": list(section),
                        "address": ident,
                        "missing": True,
                    }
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
            fields = annotation_address_fields(ann, context_scope=scope)
            mapping.append(
                {
                    "annotation_id": ann["id"],
                    "section": list(section),
                    "address": fields["address"],
                    "label": fields["label"],
                }
            )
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


def _rewrite_guard(store, context, doc, reader, force_unread, unread_exempt=()):
    """Refuse a new version while the user has a review in progress on the
    document (saved annotations not handed over, or legacy drafts)
    or, unless `force_unread`, while the reader has unread feedback on it
    other than the items in `unread_exempt` (the annotations of the batch the
    version delivers)."""
    import os

    doc_id = doc["doc_id"]
    archived = {
        r[0] for r in store.conn.execute("SELECT rec_id FROM archive_marks")
    }
    if any(
        a["doc_id"] == doc_id
        and (
            a["visibility"] == "draft"
            or (review_pending(a) and a["id"] not in archived)
        )
        for a in store.rows("annotations")
    ):
        raise ResearchError(
            "DRAFTS_PENDING",
            f"the user has a review in progress on {doc['file_key']}",
            exit_code=5,
            remediation="wait for the user's Review complete in the Web UI (the "
            "annotations then arrive as a batch); reply in their threads to "
            "discuss meanwhile",
        )
    owner = store.get("discussion_topics", doc["topic_id"])["owner_reader"]
    active_reader = reader or os.environ.get("EXPNOTE_READER") or owner
    unread = [
        a["id"]
        for a in store.inbox(active_reader)
        if a["doc_id"] == doc_id and a["id"] not in unread_exempt
    ]
    if not force_unread and unread:
        raise ResearchError(
            "FEEDBACK_UNREAD",
            f"unread feedback on {doc['file_key']}: {', '.join(unread)}; "
            "answer or acknowledge it before rewriting",
            exit_code=5,
            remediation="expnote discuss read --json, then reply in respond "
            f"(replies: [{{to: {unread[0]}, body: ...}}]) or expnote discuss ack "
            f"{' '.join(unread)} --apply; --force-unread overrides",
        )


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
    mode=None,
    command="expnote discuss publish-report --doc-id {doc} --file <file>",
):
    """Publish a report, or the topic's summary, from `raw`.

    The text goes to `doc_texts` and a new version row; no file is written
    and `disk_sha256` is not changed (a new document starts with an empty
    one). Old annotations stay bound to their original version.

    Revising an existing document needs `mode`: `amend` fixes its current
    version in place (the number and its annotations stay), `new-version`
    publishes the next one (VERSION_CHOICE_REQUIRED otherwise)."""
    safe_slug(round_id)
    safe_slug(slug)
    raw.decode("utf-8")
    ctx = WriteContext.for_project(context)
    project = context.entry.id

    def revised(docs):
        return next(
            (
                d
                for d in docs
                if (doc_id and d["doc_id"] == doc_id)
                or (
                    kind == "summary"
                    and d["topic_id"] == round_id
                    and d["doc_kind"] == "summary"
                )
            ),
            None,
        )

    if not apply:
        with AnnotationStore.open_for_preview(project) as store:
            store.get("discussion_topics", round_id)
            if kind == "summary":
                annotation_index(
                    raw.decode("utf-8"), store,
                    scope=annotation_address.scope_for_topic(round_id),
                )
            data = {
                "round": round_id, "kind": kind, "sha256": digest(raw), "dryRun": True
            }
            old = revised(store.rows("discussion_docs"))
            if old is not None:
                data["mode"] = _required_mode(
                    old, mode, command=command, apply=False
                )
                if mode == "amend":
                    data["annotationsFollow"] = amend_effects_of(
                        store, project, old, raw
                    )
        return CommandResult(data, exit_code=4)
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
    prepare_store(context, actor=ctx.actor)
    warnings = []
    with write_lock(ctx), AnnotationStore.open(project, actor=ctx.actor) as store:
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
                index = annotation_index(
                    raw.decode("utf-8"), store,
                    scope=annotation_address.scope_for_topic(round_id),
                )
            else:
                index = []
            provenance = dict(
                author_model=model,
                dispatcher=dispatcher,
                author_role=role,
                source=source,
                change_note=note,
            )
            amended = None
            if doc_id:
                old = store.get("discussion_docs", doc_id)
                doc_id = old["doc_id"]
                if old["topic_id"] != round_id or old["doc_kind"] != kind:
                    raise conflict("document round or kind does not match")
                if expected_version != old["current_sha256"]:
                    raise conflict("expected document SHA is required and must match")
                # The same text as the current one is a no-op, as in
                # `publish_paths`: no version choice, nothing rewritten.
                unchanged = digest(raw) == old["current_sha256"]
                if not unchanged:
                    chosen = _required_mode(old, mode, command=command, apply=True)
                    _rewrite_guard(store, context, old, reader, force_unread)
                sha = store_text(store, raw)
                if unchanged:
                    doc = old
                elif chosen == "amend":
                    effects = amend_effects_of(store, project, old, raw)
                    amended = store.amend_version(
                        doc_id,
                        expected_sha256=old["current_sha256"],
                        sha256=sha,
                        note=note,
                        **_amend_author_of(model, store.actor),
                    )
                    amended["annotationsFollow"] = effects
                    doc = store.get("discussion_docs", doc_id)
                else:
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
                    # Its own file would be this one: the document is not
                    # created over a file expnote did not write.
                    raise conflict("an untracked file is already at that path")
                doc_id = store.allocate_doc_id()
                sha = store_text(store, raw)
                doc = store.create_doc(
                    doc_id,
                    round_id=round_id,
                    doc_kind=kind,
                    slug=slug,
                    title=title,
                    file_key=file_key(context.resolved, path),
                    sha256=sha,
                    report_seq=seq if kind == "report" else None,
                    disk_sha256="",
                    **provenance,
                )
            attached = attachments.attach_text(
                store, context, doc_id, raw, actor=store.actor
            )
            warnings += attached.pop("_warnings", [])
            version = version_fact(
                doc["current_version_seq"],
                amend_rev(store.conn, doc_id, doc["current_version_seq"]),
            )
        # Export is deliberately after commit. Nested flock acquisition is avoided
        # by releasing the project lock before sync_export below.
    with AnnotationStore.open(project) as store:
        try:
            annotation_export.sync_export(
                store,
                ctx,
                annotations_export_path(context),
                command=_audit_name("discuss publish"),
            )
        except (ResearchError, OSError) as error:
            warnings.append(
                {
                    "code": "EXPORT_FAILED",
                    "message": f"SQLite committed; export needs repair: {error}",
                }
            )
    data = {"document": doc, "version": version, "annotationIndex": index, **attached}
    if amended is not None and amended["created"]:
        data["amended"] = True
        data["annotationsFollow"] = amended["annotationsFollow"]
    return CommandResult(data, warnings=warnings)


def _amend_author_of(model, actor) -> dict:
    """The author columns of an amendment: an agent's, named by its `--model`
    (or author block's model) or an `agent:<model>` actor; else `actor`'s
    (`carriers._amend_author`: a plain `cli` actor is the system)."""
    from expnote.research import agent_products
    from expnote.research.carriers import _amend_author

    actor = actor or ""
    if not model and not actor.startswith("agent"):
        return _amend_author(actor)
    model = (model or actor).removeprefix("agent:").removeprefix("agent") or None
    return {
        "author_type": "agent",
        "author_id": f"agent:{model}" if model else None,
        "author_model": model,
        "author_product": agent_products.current(),
    }


def _required_mode(doc, mode, *, command, apply):
    """The version choice for revising `doc`: `mode`, or VERSION_CHOICE_REQUIRED
    when the document has a recorded version and none was given."""
    check_version_choice(mode)
    if mode is None and doc.get("current_version_seq"):
        base = command.format(doc=doc["doc_id"])
        raise version_choice_required(
            doc["doc_id"],
            amend_command=f"{base} --amend --apply",
            new_command=f"{base} --new-version --apply",
        )
    return mode or "new-version"


def amend_effects_of(store, project, doc, raw) -> list:
    """Where the annotations of `doc`'s current version stand once `raw`
    amends it (`reanchor.amend_effects`)."""
    from expnote.research import reanchor

    return reanchor.amend_effects(
        store,
        project,
        doc["doc_id"],
        doc["current_version_seq"],
        doc_text(store, doc["current_sha256"], project),
        bytes(raw).decode("utf-8-sig"),
    )


def versions_map(store, doc_ids):
    """`versions` for several documents from one pass over the store rows.

    Returns `{doc_id: [version, ...]}` in store order; a missing document
    maps to an empty list. Annotation counts are tallied once for all the
    documents instead of once per document.
    """
    from expnote.research.annotation_store import amend_view, amends_by_version

    wanted = set(doc_ids)
    by_doc: dict[str, list] = {doc_id: [] for doc_id in wanted}
    amends = amends_by_version(store.conn, wanted)
    for version in store.rows("doc_versions"):
        if version["doc_id"] in wanted:
            # `sha256` is the text of the version now (its latest amendment's);
            # `original_sha256` the text it was recorded with.
            fixes = amends.get((version["doc_id"], int(version["version_seq"])), [])
            row = dict(version)
            row["original_sha256"] = row["sha256"]
            if fixes:
                row["sha256"] = fixes[-1]["sha256"]
            row["amendRev"] = int(fixes[-1]["rev"]) if fixes else 0
            row["amends"] = [amend_view(a) for a in fixes]
            by_doc[version["doc_id"]].append(row)
    counts: dict[tuple, int] = {}
    for annotation_row in store.rows("annotations"):
        if (
            annotation_row["doc_id"] in wanted
            and annotation_row["visibility"] == "published"
        ):
            key = (annotation_row["doc_id"], annotation_row["version_seq"])
            counts[key] = counts.get(key, 0) + 1
    for doc_id, history in by_doc.items():
        for version in history:
            version["annotation_count"] = counts.get(
                (doc_id, version["version_seq"]), 0
            )
    return by_doc


def versions(store, doc_id):
    doc_id = store.get("discussion_docs", doc_id)["doc_id"]
    return versions_map(store, [doc_id])[doc_id]


def diff(project, store, doc_id, from_version=None, to_version=None):
    history = versions(store, doc_id)
    to_version = to_version or len(history)
    from_version = from_version or max(1, to_version - 1)
    selected = {v["version_seq"]: v for v in history}
    if from_version not in selected or to_version not in selected:
        raise ResearchError("ADDRESS_NOT_FOUND", "version not found", exit_code=3)
    before = doc_text(store, selected[from_version]["sha256"], project).splitlines(
        keepends=True
    )
    after = doc_text(store, selected[to_version]["sha256"], project).splitlines(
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
    if "archived" in str(error):
        raise ResearchError(
            "ARCHIVED",
            "the store refused the write: this project is adopted into the new "
            "model, and its old records are read-only archive",
            exit_code=5,
            remediation=REMEDIATIONS["ARCHIVED"],
        ) from None
    raise conflict(str(error)) from None


def refuse_vault(context, dest, promote: str) -> None:
    """With an external root, discussion text reaches the vault only by the user's
    promotion; the vault that a detached project left takes no export at all."""
    import os

    from expnote.research.registry import user_vault_roots

    resolved = context.resolved
    roots = resolved.entry.former_vault_roots and user_vault_roots(resolved.entry)
    roots = [r for r in roots if r != str(resolved.vault_root)]
    if getattr(resolved, "discussions_dir", None):
        roots.append(str(resolved.vault_root))
    real = dest.resolve()
    if any(real.is_relative_to(os.path.realpath(r)) for r in roots):
        raise ResearchError(
            "USAGE_PATH_INSIDE_VAULT",
            f"{dest} is inside the vault; this project keeps its discussions "
            "outside it",
            exit_code=2,
            remediation="export to a folder outside the vault; a closed round "
            f"reaches the vault only through `{promote}` (the user)",
        )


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
    refuse_vault(context, dest, "expnote discuss promote")
    # External export paths use an independent root but the same vault lock.
    ctx = dataclasses.replace(
        WriteContext.for_project(context), vault_root=dest, resolved=None, reindex=None
    )
    changes = []
    with AnnotationStore.open_for_preview(project) as store:
        store.get("discussion_topics", round_id)
        docs = [
            d
            for d in store.rows("discussion_docs")
            if d["topic_id"] == round_id and d["doc_kind"] in DISCUSSION_DOC_KINDS
        ]
        payloads = {}
        for doc in docs:
            source = file_path(context.resolved, doc["file_key"])
            root = document_dir(context.resolved, context.profile, "discuss") / round_id
            name = source.relative_to(root).as_posix()
            payloads[name] = doc_bytes(store, doc["current_sha256"], project)
            history = versions(store, doc["doc_id"])
            if include_revisions:
                for version in history:
                    # Every text the version has had: its own and each amendment's.
                    for sha in [
                        version["original_sha256"],
                        *(a["sha256"] for a in version["amends"]),
                    ]:
                        payloads[f"_revisions/{sha}.md"] = doc_bytes(
                            store, sha, project
                        )
            if include_annotations:
                for version in history:
                    anns = [
                        a
                        for a in store.inbox("export", include_all=True)
                        if a["doc_id"] == doc["doc_id"]
                        and a["version_seq"] == version["version_seq"]
                    ]
                    doc_scope = annotation_address.scope_for_doc(doc["doc_id"])
                    entries = []
                    for a in anns:
                        label = annotation_address.label_for(
                            a, context_scope=doc_scope
                        )
                        replies = "".join(
                            f"### Reply {r['reply_id']} ({r['author_id']})\n\n"
                            f"{r['body']}\n\n"
                            for r in a["replies"]
                        )
                        entries.append(
                            f"## {label}\n\nAnchor: "
                            f"{json.dumps(a['anchor'], ensure_ascii=False)}"
                            f"\n\n{a['body']}\n\n{replies}"
                        )
                    payloads[
                        f"_annotations/{doc['doc_id']}_v{version['version_seq']}.md"
                    ] = "".join(entries).encode()
        if include_annotations:
            payloads["_expnote/FEEDBACK.md"] = feedback_markdown(store, round_id)
            payloads["_annotations/annotations.jsonl"] = annotation_export.export_bytes(
                store, round_id=round_id
            )
    # Hashes of what the last export wrote, for divergence checks; kept under
    # `_expnote/`, which import and round-trip comparisons ignore.
    manifest = dest / "_expnote" / "export-manifest.json"
    legacy_manifest = dest / ".expnote-discuss-export.json"
    previous = (
        json.loads(manifest.read_text())
        if manifest.is_file()
        else json.loads(legacy_manifest.read_text())
        if legacy_manifest.is_file()
        else {}
    )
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
                "_expnote/" + manifest.name,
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
        apply_changes(
            ctx, changes, command=_audit_name("discuss export"), no_quiet=True
        )
    return CommandResult(
        {"files": sorted(payloads), "dryRun": not apply},
        exit_code=4 if changes and not apply else 0,
    )


EXTERNAL_EDIT_MESSAGE = (
    "the file was changed outside expnote since it was exported; it is not the "
    "document (doc export refuses with EXPORT_DIVERGED until --force)"
)


def disk_state(context, doc):
    """How the file at a document's path relates to what `doc export` wrote.

    Returns ("absent" | "same" | "edited" | "unreadable", detail). A file whose
    bytes differ from the recorded `disk_sha256` was changed outside expnote (or
    was there before the document was published); the next export is refused
    with EXPORT_DIVERGED unless forced.
    """
    path = file_path(context.resolved, doc["file_key"])
    if not path.is_file():
        return "absent", ""
    try:
        disk = path.read_bytes()
    except OSError as error:
        return "unreadable", f"{path}: {error.strerror}"
    if digest(disk) not in (doc["disk_sha256"], doc["current_sha256"]):
        return "edited", EXTERNAL_EDIT_MESSAGE
    return "same", ""


def with_external_edit_warnings(store, context, topic, data):
    """Add a warning per topic file changed outside expnote to command output."""
    warnings = data.setdefault("_warnings", [])
    for doc in sorted(store.rows("discussion_docs"), key=lambda d: d["doc_id"]):
        if doc["topic_id"] != topic or doc["doc_kind"] not in DISCUSSION_DOC_KINDS:
            continue
        state, detail = disk_state(context, doc)
        if state == "edited":
            warnings.append(
                {
                    "code": "DISCUSS_EXTERNAL_EDIT",
                    "message": f"{doc['doc_id']}: {detail}",
                    "topic": topic,
                    "doc": doc["doc_id"],
                }
            )
    return data


def health(context):
    """Read-only checks, absent for projects that never enabled discussions."""
    from expnote.research.annotation_store import store_path

    root = document_dir(context.resolved, context.profile, "discuss")
    if not store_path(context.entry.id).is_file() and not root.exists():
        return []
    findings = []
    with AnnotationStore.read_snapshot(context.entry.id) as store:
        if int(store.meta_get("schema_version") or 1) < 6:
            return [
                (
                    "DISCUSS_MIGRATION_PENDING",
                    str(store.path),
                    "discussion schema migration required",
                )
            ]
        topics = sorted(store.rows("discussion_topics"), key=lambda t: t["topic_id"])
        for topic in topics:
            diagnostics = map_read(store, context, topic["topic_id"])["diagnostics"]
            findings.extend((w["code"], f"topic:{topic['topic_id']}", w["message"])
                            for w in diagnostics["warnings"])
        docs = store.rows("discussion_docs")
        for n in store.rows("map_nodes"):
            for evidence in json.loads(n["evidence_json"]):
                doc = next(
                    (
                        d
                        for d in docs
                        if d["topic_id"] == n["topic_id"]
                        and seq_key(d) == seq_key(evidence)
                    ),
                    None,
                )
                section = evidence.get("section")
                valid = doc is not None
                if valid and section:
                    text = doc_text(store, doc["current_sha256"], context.entry.id)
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
        # Generated files live in the root's _expnote/ only; ones an older
        # version left in a topic folder are stale until the next export
        # removes them.
        for path, _key in legacy_topic_exports(context, store):
            findings.append(
                (
                    "DISCUSS_TOPIC_EXPORT_LEFTOVER",
                    str(path),
                    "a generated file from an older version, no longer updated; "
                    "the next export removes it (expnote discuss export-store "
                    "--apply)",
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
        from expnote.research import discuss_records as records

        open_rounds = {
            (r["topic_id"], r["round_no"])
            for r in store.rows("discussion_rounds")
            if r["status"] == "open"
        }
        required = None
        for doc in docs:
            if doc["doc_kind"] != "summary" or (
                doc["topic_id"],
                doc["round_no"],
            ) not in open_rounds:
                continue
            required = required or records.required_sections(context)
            result = records.check_summary(
                doc_text(store, doc["current_sha256"], context.entry.id), required
            )
            if not result["ok"]:
                findings.append(
                    (
                        "DISCUSS_SUMMARY_SECTIONS",
                        doc["file_key"],
                        "missing: "
                        + ", ".join(result["missing"] + result["notTopLevel"])
                        + ("; out of order: " + ", ".join(result["outOfOrder"])
                           if result["outOfOrder"] else ""),
                    )
                )
        tracked = {file_path(context.resolved, d["file_key"]).resolve() for d in docs}
        # An external root is usually a repository with other material: only
        # Markdown inside tracked topic folders is checked there.
        topic_dirs = [
            (root / t["folder_rel"]).resolve() for t in store.rows("discussion_topics")
        ]
        external = bool(getattr(context.resolved, "discussions_dir", None))
        for path in sorted(root.rglob("*.md")):
            if "_expnote" in path.relative_to(root).parts:
                continue
            if external and not any(
                path.resolve().is_relative_to(d) for d in topic_dirs
            ):
                continue
            if path.resolve() not in tracked:
                findings.append(
                    ("DISCUSS_ORPHAN_FILE", str(path), "untracked discussion file")
                )
        from expnote.research.annotation_store import amends_by_version

        texts = {}
        fixed = [a for rows in amends_by_version(store.conn).values() for a in rows]
        for v in [*store.rows("doc_versions"), *fixed]:
            if v["sha256"] in texts:
                continue
            try:
                texts[v["sha256"]] = doc_text(store, v["sha256"], context.entry.id)
            except (ResearchError, OSError, UnicodeDecodeError):
                texts[v["sha256"]] = None
                findings.append(
                    (
                        "DISCUSS_MISSING_REVISION",
                        v["doc_id"],
                        "no stored text, and the revision file is missing or "
                        "corrupt",
                    )
                )
        for doc in docs:
            text = texts.get(doc["current_sha256"])
            if text is not None:
                try:
                    annotation_index(
                        text, store,
                        scope=annotation_address.scope_for_doc(doc["doc_id"])
                        if _is_overview_doc(doc)
                        else None,
                    )
                except ResearchError as error:
                    findings.append(
                        ("DISCUSS_BROKEN_ANN_REF", doc["doc_id"], error.message)
                    )
            if _is_overview_doc(doc):
                # An Overview doc lives in the vault and changes there; a
                # differing file is its normal state, not an external edit.
                continue
            state, detail = disk_state(context, doc)
            if state == "unreadable":
                findings.append(("DISCUSS_UNREADABLE", doc["doc_id"], detail))
            elif state == "edited":
                findings.append(("DISCUSS_EXTERNAL_EDIT", doc["doc_id"], detail))
        target = annotations_export_path(context)
        plan = annotation_export.plan_export(
            store, WriteContext.for_project(context), target
        )
        problem = plan.problem or plan.legacy_problem
        if problem or plan.change:
            repair = "expnote discuss export-store --apply"
            if problem and problem.code == "EXPORT_DIVERGED":
                repair = f"{problem.message}; {repair} --force"
            elif problem:
                repair = problem.message
            findings.append(
                (
                    "DISCUSS_EXPORT_DIVERGED",
                    str(target),
                    f"annotations export needs repair: {repair}",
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
            items.append(
                {
                    **ann,
                    "decision": row,
                    **annotation_address_fields(ann),
                }
            )
    return items


def create_round(store, context, round_id, title):
    validate_topic_id(round_id)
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
    docs = sorted(
        (
            d
            for d in store.rows("discussion_docs")
            if d["topic_id"] == round_id and d["doc_kind"] in DISCUSSION_DOC_KINDS
        ),
        key=seq_key,
    )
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
    lines = source_lines(text) or [""]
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

    try:
        layout = int(anchor.get("anchorLayout", 1))
    except (TypeError, ValueError):
        layout = 1
    blocks = _source_blocks(text, normalize_lists=(layout >= 2))
    ordinal = anchor.get("blockIndex")
    if isinstance(ordinal, int) and 0 <= ordinal < len(blocks):
        start, end = blocks[ordinal]
        if start in eligible and end in eligible:
            return _source_result(lines, anchor, start, end, "block")
    return _source_result(lines, anchor, heading_line, heading_line, "section")


def _source_blocks(text, *, normalize_lists=True):
    """Enumerate Markdown blocks in the same DOM preorder as AnnotateMetadata."""
    import markdown
    from markdown.treeprocessors import Treeprocessor

    from expnote.research.render import (
        NormalizeTopicLists,
        StashMath,
        StripComments,
        strip_frontmatter,
    )

    engine = markdown.Markdown(
        extensions=["fenced_code", "sane_lists", "tables", "toc"]
    )
    engine.preprocessors.deregister("html_block")
    engine.inlinePatterns.deregister("html")
    engine.preprocessors.register(StripComments(engine), "strip_comments", 30)
    math = StashMath(engine, False)
    engine.preprocessors.register(math, "stash_math", 29)
    if normalize_lists:
        engine.preprocessors.register(NormalizeTopicLists(engine), "topic_lists", 24)
    blocks = []
    lines = source_lines(text) or [""]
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

                    def own_text(node, is_root=False):
                        parts = []
                        if not is_root and node.tag in {"ul", "ol"}:
                            return parts
                        if node.text:
                            parts.append(node.text)
                        for child in node:
                            parts.extend(own_text(child))
                            if child.tail:
                                parts.append(child.tail)
                        return parts

                    raw_text = (
                        "".join(own_text(el, True))
                        if el.tag == "li"
                        else "".join(el.itertext())
                    )
                    content = re.sub(r"\x02wzxhzdk:(\d+)\x03", unstash, raw_text)
                    content = math.plain_text(content)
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
                        if (
                            index == 0 and el.tag in {"li", "blockquote"}
                        ) or (el.tag == "li" and child.tag in {"ul", "ol"})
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
    if doc_ids.is_slot_address(doc_id):
        # A supplement alias (`DOC-0047/S01`): the slot's pinned child --
        # `version`, when given, is the parent version that pins it.
        from expnote.research import doc_supplements

        doc_id, version = doc_supplements.resolve(
            store, doc_id, parent_version=version
        )
    doc = store.get("discussion_docs", doc_id)
    doc_id = doc["doc_id"]
    seq = version or doc["current_version_seq"]
    selected = next(
        (v for v in versions(store, doc_id) if v["version_seq"] == seq), None
    )
    if selected is None:
        raise ResearchError("ADDRESS_NOT_FOUND", "version not found", exit_code=3)
    text = doc_text(store, selected["sha256"], context.entry.id)
    start, end = 1, len(source_lines(text))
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
        "amendRev": selected.get("amendRev", 0),
        "sha256": selected["sha256"],
        "text": "\n".join(
            f"{n}: {line}"
            for n, line in enumerate(source_lines(text), 1)
            if start <= n <= end
        ),
    }


def annotations_export_path(context):
    """The directory of the deterministic JSONL backup of the discussion store:
    one file per document, per topic and for the project.

    `<material dir>/ops/annotations/` by default; with an external discussions
    root it is `<root>/_expnote/annotations/`, so feedback text stays out of
    the vault.
    """
    external = getattr(context.resolved, "discussions_dir", None)
    if external:
        return external / "_expnote" / "annotations"
    return context.resolved.material_dir / "ops/annotations"


def topic_root(context, store, topic):
    return (
        document_dir(context.resolved, context.profile, "discuss")
        / store.get("discussion_topics", topic)["folder_rel"]
    )


def safe_topic_root(context, store, topic):
    """The topic folder, resolved, when it really lies inside the discussions
    directory (the vault one or the configured external root) with no
    symbolic link on the way below that directory; `USAGE_BAD_PATH` otherwise.

    The discussions directory itself may be a configured external root; only
    what lies below it is checked.
    """
    base = document_dir(context.resolved, context.profile, "discuss")
    folder = store.get("discussion_topics", topic)["folder_rel"]
    try:
        return resolve_within(base, folder)
    except PathGuardError as error:
        raise ResearchError(
            "USAGE_BAD_PATH",
            f"the topic folder {folder!r} is refused: {error}",
            exit_code=2,
            remediation="the topic folder must be a real directory inside the "
            "discussions directory, not a symbolic link",
        ) from None


def resolve_doc_path(context, store, topic, value):
    """Where a document path given to a command points.

    Absolute paths are used as given. A relative path is relative to the topic
    folder; a relative path that exists from the current directory inside the
    topic folder is accepted as well.
    """
    from pathlib import Path

    path = Path(value)
    if path.is_absolute():
        return path.resolve()
    root = topic_root(context, store, topic).resolve()
    candidate = (root / path).resolve()
    here = path.resolve()
    if not candidate.exists() and here.exists() and here.is_relative_to(root):
        return here
    return candidate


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
        from pathlib import Path

        if any(
            Path(p).resolve().is_relative_to(root.resolve())
            or (not Path(p).is_absolute() and (root / p).exists())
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
    all_topics = sorted(r["topic_id"] for r in store.rows("discussion_topics"))
    if not owners and len(all_topics) == 1:
        return all_topics[0]
    if len(owners) != 1:
        candidates = sorted(owners) or all_topics
        raise ResearchError(
            "USAGE_TOPIC_REQUIRED",
            "pass --topic to select a discussion topic"
            + (f" (candidates: {', '.join(candidates)})" if candidates else ""),
            exit_code=2,
            remediation="expnote discuss topic list shows the topics"
            if candidates
            else "create one: expnote discuss topic new YYYYMMDD_<slug> "
            "--title <title> --apply",
        )
    return owners.pop()


def resolve_reader(store, topic, reader=None):
    import os

    return (
        reader
        or os.environ.get("EXPNOTE_READER")
        or store.get("discussion_topics", topic)["owner_reader"]
    )


def open_round(store, topic, mode=None, note=None):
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
                raise ResearchError(
                    "CONFLICT",
                    "a round with documents cannot become terminal",
                    exit_code=5,
                    remediation="leave the mode as documents, or close the round "
                    "(on the user's words) and open a terminal round",
                )
            store.conn.execute(
                "UPDATE discussion_rounds SET mode=? WHERE topic_id=? AND round_no=?",
                (mode, topic, current["round_no"]),
            )
            current["mode"] = mode
        if note:
            store.conn.execute(
                "UPDATE discussion_rounds SET open_note=? WHERE topic_id=? "
                "AND round_no=?",
                (note, topic, current["round_no"]),
            )
            current["open_note"] = note
        return current
    row = dict(
        topic_id=topic,
        round_no=max((r["round_no"] for r in rounds), default=0) + 1,
        mode=mode or "terminal",
        status="open",
        opened_by=store.actor,
        opened_at=now_iso(),
        open_note=note or "",
    )
    store.insert("discussion_rounds", row)
    store.event("round", topic, "open", None, row)
    return row


def close_round(store, topic, note="", *, closed_by="user-ui", basis=None):
    """Close the open round on the user's word: in the Web UI, or relayed.

    Open decisions of the round stay open and are returned as carried forward.
    """
    from expnote.db import now_iso

    store.get("discussion_topics", topic)
    if closed_by not in ("user-ui", "relayed", "user-comment"):
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "closed_by is user-ui, relayed or user-comment",
            exit_code=2,
        )
    if closed_by != "user-ui" and not basis:
        raise ResearchError(
            "USER_WORDS_REQUIRED",
            "only the user closes a round; cite the user's words",
            exit_code=5,
            remediation="expnote discuss round close --quote '<the user's words>' "
            "--apply, or let the user close it in the Web UI",
        )
    row = next(
        (
            r
            for r in store.rows("discussion_rounds")
            if r["topic_id"] == topic and r["status"] == "open"
        ),
        None,
    )
    if row is None:
        raise ResearchError(
            "CONFLICT",
            "no open round to close",
            exit_code=5,
            remediation="expnote discuss round list shows the rounds",
        )
    closed_at = now_iso()
    store.conn.execute(
        "UPDATE discussion_rounds SET status='closed',close_note=?,closed_at=?,"
        "closed_by=?,close_basis=?,version=version+1 "
        "WHERE topic_id=? AND round_no=?",
        (note, closed_at, closed_by, basis, topic, row["round_no"]),
    )
    store.event(
        "round",
        topic,
        "close",
        row,
        {"note": note, "closedBy": closed_by, "basis": basis},
    )
    updated = dict(
        store.conn.execute(
            "SELECT * FROM discussion_rounds WHERE topic_id=? AND round_no=?",
            (topic, row["round_no"]),
        ).fetchone()
    )
    return {
        "round": updated,
        "openDecisions": carried_decisions(store, topic, row["round_no"]),
    }


def carried_decisions(store, topic, round_no):
    """The open decisions raised in the topic's round, carried past its close."""
    from expnote.research.discuss_records import list_decisions

    return [
        d
        for d in list_decisions(store, topic=topic, round_no=round_no, status="open")
        if d["raisedIn"] == topic
    ]


def round_list(store, topic):
    """Rounds of a topic with mode, notes, who closed them and their documents."""
    from expnote.research.discuss_records import delegated_flags, review_flags

    flags = review_flags(store)
    delegated = delegated_flags(store)
    docs = [
        d
        for d in store.rows("discussion_docs")
        if d["topic_id"] == topic and d["doc_kind"] in DISCUSSION_DOC_KINDS
    ]
    anns = {a["id"]: a for a in store.rows("annotations") if a["topic_id"] == topic}
    decisions = store.rows("user_decisions")
    out = []
    for r in store.rows("discussion_rounds"):
        if r["topic_id"] != topic:
            continue
        basis = anns.get(r.get("close_basis"))
        review = None
        if r["status"] == "closed":
            review = (
                "user"
                if r.get("closed_by") in ("user", "user-ui", "user-comment")
                else "legacy"
                if not r.get("closed_by")
                else "relayed-reviewed"
                if basis and basis["confirmation"] == "confirmed"
                else "corrected"
                if basis and basis["confirmation"] == "corrected"
                else "relayed-unreviewed"
                if r.get("close_basis") in flags
                else "relayed-delegated"
                if r.get("close_basis") in delegated
                else "relayed"
            )
        # A round the user closed through `round close` points at the user's
        # words (`close_words`); older rounds cite a relayed annotation.
        words = _close_words(store, topic, r["round_no"])
        if words is not None:
            extra = {"closeWords": words}
            quote = words["quote"]
        else:
            extra = {}
            quote = basis["body"] if basis else None
        out.append(
            dict(
                round=r["round_no"],
                mode=r["mode"],
                status=r["status"],
                openNote=r.get("open_note") or "",
                closeNote=r["close_note"],
                closedBy=r.get("closed_by"),
                closeBasis=r.get("close_basis"),
                closeBasisQuote=quote,
                **extra,
                closeReview=review,
                openedAt=r["opened_at"],
                closedAt=r["closed_at"],
                documents=[
                    dict(label=seq_label(d), kind=d["doc_kind"], path=d["file_key"])
                    for d in sorted(docs, key=seq_key)
                    if d["round_no"] == r["round_no"]
                ],
                replies=sum(
                    1
                    for reply in store.rows("annotation_replies")
                    if reply["round_no"] == r["round_no"]
                    and reply["annotation_id"] in anns
                ),
                decisionsRaised=[
                    d["id"]
                    for d in decisions
                    if (d.get("raised_topic") or d["topic_id"]) == topic
                    and d["round_no"] == r["round_no"]
                ],
                decisionsOpen=[
                    d["id"]
                    for d in decisions
                    if (d.get("raised_topic") or d["topic_id"]) == topic
                    and d["round_no"] == r["round_no"]
                    and d["status"] == "open"
                ],
            )
        )
    return out


def _close_words(store, topic, round_no):
    """The user's words that closed a round (`close_words`), as stored; None
    without them."""
    row = store.conn.execute(
        "SELECT w.* FROM discussion_rounds r JOIN user_words w "
        "ON w.words_id = r.close_words WHERE r.topic_id=? AND r.round_no=?",
        (topic, round_no),
    ).fetchone()
    if row is None:
        return None
    return dict(
        wordsId=row["words_id"],
        kind=row["kind"],
        quote=row["quote"],
        question=row["question"],
        selected=json.loads(row["selected_json"]) if row["selected_json"] else None,
        relayedBy=row["relayed_by"],
    )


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
    name = DOC_NAME.fullmatch(Path(path).name)
    if not name:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"document filename must be NN_slug.md or NN-M_slug.md: {Path(path).name}",
            exit_code=2,
            remediation="rename the file to the next free number, e.g. 18_slug.md "
            "or 17-1_slug.md, then publish it",
        )
    result.update(seq=int(name[1]), sub_seq=int(name[2] or 0), slug=name[3])
    return result


def read_items(store, context, topic, reader, include_all=False, since_round=None):
    from expnote.research import discuss_turn as turn
    from expnote.research import glossary
    from expnote.research.annotation_store import amend_rev, anchor_sha, effective_sha
    from expnote.research.discuss_records import (
        list_decisions,
        review_delegation,
        unread_answers,
    )
    from expnote.research.discuss_review import review_list

    answered = unread_answers(store, reader, topic)
    term_changes = glossary.unread_changes(store, reader, topic)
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
            if isinstance(stored_anchor.get("source"), dict) and stored_anchor[
                "source"
            ].get("lineStart"):
                # The location computed when the item was created is exact.
                anchor = {
                    **stored_anchor["source"],
                    **{
                        k: stored_anchor[k]
                        for k in ("insertAt", "commentLines", "raw", "attribution")
                        if k in stored_anchor
                    },
                }
                anchor["path"] = anchor.get("path") or doc["file_key"]
            elif "lineStart" in stored_anchor and "match" in stored_anchor:
                anchor = stored_anchor
            else:
                # The revision the annotation was made on (an amendment since
                # changed the version's text).
                anchor = source_locate(
                    doc_text(store, anchor_sha(store.conn, ann), context.entry.id),
                    {**stored_anchor, "path": doc["file_key"]},
                )
        # Schema v30: the anchor's lines are in the revision of its version it
        # was made on; an amendment since moves them to where the passage is
        # now (as the page payload does), and `doc.sha256` names the text the
        # lines are in.
        anchor_rev = int(ann.get("anchor_rev") or 0)
        head_rev = (
            amend_rev(store.conn, doc["doc_id"], ann["version_seq"]) if doc else 0
        )
        lines_sha = anchor_sha(store.conn, ann) if doc else ann["version_sha256"]
        followed = {}
        if doc and anchor_rev < head_rev:
            from expnote.research.reanchor import reanchor

            now_sha = effective_sha(store.conn, doc["doc_id"], ann["version_seq"])
            moved = reanchor(
                doc_text(store, lines_sha, context.entry.id),
                doc_text(store, now_sha, context.entry.id),
                stored_anchor,
                anchor if anchor.get("lineStart") is not None else None,
            )
            anchor = {
                **{
                    k: v
                    for k, v in anchor.items()
                    if k not in ("startOffset", "endOffset", "start", "end")
                },
                "lineStart": moved["lineStart"],
                "lineEnd": moved["lineEnd"],
                "excerpt": moved["excerpt"],
            }
            lines_sha = now_sha
            if moved.get("passageRemoved"):
                followed["passageRemoved"] = True
            elif moved.get("quoteChange"):
                followed["quoteChange"] = moved["quoteChange"]
        base_ver_seq = stored_anchor.get("baseVersionSeq", ann["version_seq"])
        base_sha = stored_anchor.get("baseSha256", ann["version_sha256"])
        is_superseded = (
            base_ver_seq != doc["current_version_seq"]
            if ann.get("origin") == "external_edit"
            else ann["version_seq"] != doc["current_version_seq"]
        ) if doc else False
        decision = None
        if str(ann.get("target") or "").startswith("dq:"):
            # An ask-back: the user's question on an open decision.
            row = store.conn.execute(
                "SELECT id, question, status FROM user_decisions WHERE id=?",
                (ann["target"][3:],),
            ).fetchone()
            decision = dict(row) if row else {"id": ann["target"][3:]}
        items.append(
            {
                **ann,
                "anchor": anchor,
                "anchorRev": anchor_rev,
                "amendRev": head_rev,
                **followed,
                "decision": decision,
                "doc": None
                if not doc
                else dict(
                    docId=doc["doc_id"],
                    seq=doc["seq"],
                    label=seq_label(doc),
                    path=doc["file_key"],
                    versionSeq=ann["version_seq"],
                    baseVersionSeq=base_ver_seq,
                    sha256=lines_sha,
                    baseSha256=base_sha,
                    canonicalVersionSeq=doc["current_version_seq"],
                    superseded=is_superseded,
                    docKind=doc["doc_kind"],
                ),
                **annotation_address_fields(
                    ann,
                    context_scope=annotation_address.scope_for_topic(topic),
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
        # The user's review queue: the same items as `review list` (flagged,
        # in force, not yet reviewed).
        unconfirmed=review_list(context, store, topic),
        unreviewedRulings=[
            {
                k: r[k]
                for k in ("id", "title", "review", "reviewLabel", "basisQuote", "adds")
            }
            for r in rulings(context, topic, store=store)
            if r["needsReview"]
        ],
        # Delegated confirmation: while on, items written with `adds` are
        # confirmed for the user and stay out of `unconfirmed`.
        reviewDelegation=review_delegation(store),
        answeredDecisions=answered,
        openDecisions=[
            {
                k: d[k]
                for k in (
                    "id", "summary", "question", "link", "round", "carried", "turn"
                )
            }
            for d in list_decisions(store, topic=topic, status="open")
        ],
        latestBrief=next(
            (
                {k: b[k] for k in ("id", "at", "model", "round")}
                for b in turn.briefs(store, topic)[:1]
            ),
            None,
        ),
        # The terms to use: project-level and this topic's, agreed and proposed.
        glossary=glossary.terms(store, topic),
        # The user's glossary actions (agree, reject, retire) not yet acknowledged.
        glossaryChanges=term_changes,
        cursorKind="topic-activity",
        cursor=None
        if omitted_unread
        else max(
            [a["user_rev"] for a in items]
            + [d["userRev"] for d in answered]
            + [t["userRev"] for t in term_changes],
            default=0,
        ),
    )


def relay_item(
    store, topic, reader, quote, kind="comment", about=None, model=None, adds=None
):
    """Record the user's terminal words verbatim (origin relayed).

    They need the user's review only with `adds`: what the agent's framing of
    the words adds beyond them (for example an `about` the user did not say).
    While delegated confirmation is on they are confirmed for the user instead
    (`discuss_records.queue_review`).
    """
    from expnote.db import now_iso
    from expnote.research.discuss_records import adds_text, queue_review

    if not isinstance(quote, str) or not quote.strip():
        raise ResearchError("USAGE_EMPTY_TEXT", "quote is empty", exit_code=2)
    adds = adds_text(adds)
    if kind not in ("comment", "approval"):
        raise ResearchError("USAGE_BAD_OPTION", "invalid relay kind", exit_code=2)
    row = open_round(store, topic)
    reserved = store.reserve_annotation("topic", topic)
    at = now_iso()
    ann = dict(
        number=reserved["number"],
        id=reserved["id"],
        scope_kind=reserved["scope_kind"],
        scope_id=reserved["scope_id"],
        local_no=reserved["local_no"],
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
    if adds is not None:
        queue_review(store, ann["id"], adds)
    ann.update(annotation_address_fields(ann))
    return ann


def _section_regex(section):
    return (
        "^#{1,6}\\s+(?:\u00a7\\s*)?"
        + re.escape(section)
        + "(?:\\s|[.)\u3001:]|$)"
    )


RULING_REF = re.compile(r"(?:(?:D|DEC)-|#)\d+")
MAP_REF = re.compile(r"(?:map:)?(N\d+)")


def find_document(docs, ref, topic=None):
    """(document row, section) a reference names, or (None, section).

    `ref` is a document's number (`17`, `17-1`), doc id or file key, with an
    optional ` §<heading>`; ruling and map-node references name no document.
    """
    if not isinstance(ref, str) or RULING_REF.fullmatch(ref) or MAP_REF.fullmatch(ref):
        return None, None
    name, _, section = ref.partition(" §")

    def matches(d):
        # Overview docs (NULL topic, plan/evidence/result/analysis kinds)
        # are never picked here, also with no topic given: a bare seq or a
        # DOC id must name a discussion document.
        if (
            _row_get(d, "topic_id") is None
            or _row_get(d, "doc_kind") not in DISCUSSION_DOC_KINDS
        ):
            return False
        if topic is not None and d["topic_id"] != topic:
            return False
        names = {d["doc_id"], d["file_key"]}
        if d.get("seq") is not None:
            names |= seq_names(d)
        return name in names or d["file_key"].endswith("/" + name)

    doc = next((d for d in docs if matches(d)), None)
    return doc, section or None


def resolve_ref(store, context, ref, topic=None):
    from expnote.research.decision_store import read_store

    if RULING_REF.fullmatch(ref):
        with read_store(context.entry.id) as decisions:
            if decisions and decisions.get(int(re.search(r"\d+$", ref)[0])):
                return None
        raise ResearchError(
            "ADDRESS_NOT_FOUND", "decision reference missing", exit_code=3
        )
    map_match = MAP_REF.fullmatch(ref)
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
    doc, section = find_document(store.rows("discussion_docs"), ref, topic)
    if not doc:
        raise ResearchError(
            "ADDRESS_NOT_FOUND",
            f"document reference missing: {ref}",
            exit_code=3,
            remediation="cite a published document as NN, NN-M or reports/<file>.md, "
            "optionally with ' §<heading number>'",
        )
    text = doc_text(store, doc["current_sha256"], context.entry.id)
    if section and not section_located(text, section):
        raise ResearchError("ADDRESS_NOT_FOUND", f"section missing: {ref}", exit_code=3)
    return doc


def section_located(text, section):
    """True when a heading of `text` is the section a ` §<heading>` names."""
    return any(re.match(_section_regex(section), line) for line in text.splitlines())


def _memory_image(conn):
    # A deserialized in-memory database cannot open the source WAL sidecar.
    data = bytearray(conn.serialize())
    data[18:20] = b"\x01\x01"
    return bytes(data)


def validate_response(store, context, topic, reader, payload, decisions, agent=None):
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
                    preview, context, topic, reader, payload, decision_preview, agent
                )


def respond(store, context, topic, reader, payload, decisions, agent=None):
    """Apply a respond file; `agent` ('agent:<model>') relays the user's words
    and acts in `records`, `links` and `answers` (5.5)."""
    validate_response(store, context, topic, reader, payload, decisions, agent)
    return _respond_apply(store, context, topic, reader, payload, decisions, agent)


RESPOND_KEYS = {
    "brief",
    "round",
    "replies",
    "questions",
    "relayed",
    "rulings",
    "decisions",
    "settle",
    "ack",
    "cursor",
    "map",
    "roadmap",
    "glossary",
    "records",
    "links",
    "answers",
    "deliver",
}
RESPOND_FIELDS = {
    "replies": {"to", "body", "status", "refs", "expected_rev"},
    "questions": {"at", "exact", "body"},
    "relayed": {"quote", "about", "kind", "adds"},
    "rulings": {
        "adds",
        "title",
        "decided",
        "reason",
        "basis",
        "supersedes",
        "scope",
        "layer",
        "map",
        "category",
        "level",
        "decision",
    },
    "decisions": {"question", "summary", "options", "link", "answer", "project"},
    "settle": {"id", "status", "basis", "expected_rev"},
    "glossary": {"term", "definition", "aliases", "level", "basis", "model"},
}
GUIDE = "docs/guides/discussion-agent-guide.md"


def _user_word_basis(store, topic, ident):
    """A user-origin annotation that may serve as basis for a user-only effect.

    `ident` may be a full address or a legacy id; a bare local number
    resolves in the topic's scope. An Overview annotation (NULL topic) is
    never a basis here: ``None != topic`` must not admit it when no topic
    is given either."""
    scope = annotation_address.scope_for_topic(topic) if topic else None
    ann = annotation_address.resolve_annotation(store, ident, scope=scope)
    if topic is None or ann["topic_id"] is None or ann["topic_id"] != topic:
        raise conflict("basis belongs to another topic")
    if ann["visibility"] != "published":
        raise ResearchError(
            "USER_ONLY", "basis must be a published user annotation", exit_code=5
        )
    if ann["confirmation"] == "corrected":
        raise conflict("basis was corrected by user; cite its replacement")
    if ann["origin"] == "agent" or ann["kind"] == "agent_question":
        raise ResearchError(
            "USER_ONLY",
            "basis must contain user-origin words",
            exit_code=5,
            remediation="relay the user's words first (relayed: [{quote: ...}]) and "
            "cite basis: relayed[0]",
        )
    return ann


def basis_source(ann):
    """Where user words come from, or None when they are not user-authored.

    relayed: terminal words relayed by the agent; user-comment: a `by user:`
    comment in a file, or a direct edit the user marked as theirs in the Web
    UI; user-ui: typed in the Web UI. An unmarked direct edit (`assumed`) is
    not user-authored until the user attributes it to themselves.
    """
    if ann["origin"] == "relayed":
        return "relayed"
    if ann["origin"] == "ui":
        return "user-ui"
    if ann["origin"] in ("external_edit", "import") and (
        ann.get("attribution") == "marked" or ann.get("user_attributed") == "mine"
    ):
        return "user-comment"
    return None


def authored_basis(store, topic, ident, purpose="this"):
    """The annotation as a basis for a user-only effect, and its source."""
    ann = _user_word_basis(store, topic, ident)
    source = basis_source(ann)
    if source is None:
        raise ResearchError(
            "USER_WORDS_REQUIRED",
            f"{ident} cannot be the basis of {purpose}: it is an unmarked direct "
            "edit (assumed), not words the user wrote as a comment",
            exit_code=5,
            remediation="relay the user's words (relayed: [{quote: ...}]) and cite "
            "'relayed[0]', or ask the user to mark the edit as theirs in the Web UI "
            "('this edit is mine')",
        )
    return ann, source


def _close_basis(store, topic, ident):
    return authored_basis(store, topic, ident, "a round close")[0]


def _respond_apply(store, context, topic, reader, payload, decisions, agent=None):
    from expnote.research import discuss_records as records
    from expnote.research import discuss_turn as turn
    from expnote.research import glossary
    from expnote.research import methodology_adopt as adopt
    from expnote.research import respond_methodology as rm
    from expnote.research.annotation_store import annotation_awaiting

    start_seq = store.conn.execute(
        "SELECT COALESCE(MAX(seq),0) FROM annotation_events"
    ).fetchone()[0]
    if not isinstance(payload, dict) or set(payload) - RESPOND_KEYS:
        unknown = (
            sorted(set(payload) - RESPOND_KEYS, key=str)
            if isinstance(payload, dict)
            else []
        )
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"unknown respond keys {unknown} or invalid mapping",
            exit_code=2,
            remediation=f"accepted keys: {', '.join(sorted(RESPOND_KEYS))}; "
            f"see {GUIDE}",
        )
    # 5.5: adopted, the old keys are refused before anything is written.
    adopt.refuse_respond_keys(store, payload)
    cursor_val = payload.get("cursor")
    if cursor_val is not None and (
        isinstance(cursor_val, bool)
        or not isinstance(cursor_val, int)
        or cursor_val < 0
    ):
        raise ResearchError(
            "USAGE_BAD_OPTION", "cursor must be a non-negative integer", exit_code=2
        )
    for key, allowed in RESPOND_FIELDS.items():
        entries = payload.get(key, [])
        if not isinstance(entries, list):
            raise ResearchError(
                "USAGE_BAD_OPTION", f"{key} must be a list", exit_code=2
            )
        # A glossary term may rest on the user's words (quote or choice).
        words_keys = set(rm.WORDS) if key == "glossary" else set()
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) - allowed - words_keys:
                extra = (
                    sorted(set(entry) - allowed - words_keys, key=str)
                    if isinstance(entry, dict)
                    else []
                )
                raise ResearchError(
                    "USAGE_BAD_OPTION",
                    f"invalid {key} entry {extra or ''}".strip(),
                    exit_code=2,
                    remediation=f"{key} entries take: "
                    f"{', '.join(sorted(allowed | words_keys))}",
                )
            for field in ("body", "quote", "title", "decided", "reason"):
                if field in allowed and (field in entry or field != "reason"):
                    if key == "rulings" and field == "decided" and "decision" in entry:
                        continue
                    if (
                        not isinstance(entry.get(field), str)
                        or not entry[field].strip()
                    ):
                        raise ResearchError(
                            "USAGE_EMPTY_TEXT", f"{key}: {field} is empty", exit_code=2
                        )
    rm.check_shapes(payload)
    if rm.uses_methodology(payload):
        rm.need_agent(agent, "a respond file with the user's words or records")
    relayed_count = len(payload.get("relayed", []))
    purposes = {"rulings": "a ruling", "settle": "a settle", "glossary": "a term"}
    for key, purpose in purposes.items():
        for entry in payload.get(key, []):
            basis = entry.get("basis")
            if basis is not None and not isinstance(basis, str):
                raise ResearchError(
                    "USAGE_BAD_OPTION",
                    f"{key}: basis is an id such as relayed[0], ANN-0001 or DQ-0001",
                    exit_code=2,
                )
            match = re.fullmatch(r"relayed\[(\d+)\]", basis or "")
            if match:
                if int(match[1]) >= relayed_count:
                    raise conflict("relayed basis index missing")
            elif basis and re.fullmatch(r"DQ-\d+", basis):
                if key == "settle":
                    raise conflict("settle basis must be a feedback item")
                row = store.get("user_decisions", basis)
                if row["status"] != "answered":
                    raise conflict(f"{basis} is not answered yet")
            elif basis:
                authored_basis(store, topic, basis, purpose)
    reply_plan = []
    for entry in payload.get("replies", []):
        if "to" not in entry:
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "replies: every entry needs `to`",
                exit_code=2,
                remediation="to: ANN-n, DQ-n, relayed[i], round:N, round:N-M, or a "
                "list of them",
            )
        targets = turn.reply_targets(store, topic, entry["to"], relayed_count)
        if len(targets) > 1 and entry.get("expected_rev") is not None:
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "expected_rev applies to a reply to one item",
                exit_code=2,
                remediation="leave expected_rev out; cursor guards a reply to "
                "several items",
            )
        checked = []
        for kind, ident, _given in targets:
            if kind == "annotation":
                checked.append(store.get("annotations", ident))
            elif kind == "decision":
                checked += [
                    a
                    for a in turn.ask_backs(store, ident)
                    if annotation_awaiting(
                        a,
                        [
                            r
                            for r in store.rows("annotation_replies")
                            if r["annotation_id"] == a["id"]
                        ],
                    )
                    == "agent"
                ]
        for ann in checked:
            if (
                entry.get("expected_rev") is not None
                and ann["user_rev"] != entry["expected_rev"]
            ):
                raise conflict("annotation received new user activity since read")
            if cursor_val is not None and ann["user_rev"] > cursor_val:
                raise conflict(
                    f"{ann['id']} received new user activity since read"
                )
        for ref in entry.get("refs", []):
            resolve_ref(store, context, ref, topic=topic)
        reply_plan.append((entry, targets))
    brief = None
    if payload.get("brief") is not None:
        brief = turn.brief_body(payload["brief"])
    for entry in payload.get("settle", []):
        ann = annotation_address.resolve_annotation(
            store, entry["id"], scope=annotation_address.scope_for_topic(topic)
        )
        if ann["topic_id"] is None or ann["topic_id"] != topic:
            raise conflict("settle target belongs to another topic")
        if (
            entry.get("expected_rev") is not None
            and ann["user_rev"] != entry["expected_rev"]
        ):
            raise conflict("annotation received new user activity since read")
        if cursor_val is not None and ann["user_rev"] > cursor_val:
            raise conflict("annotation received new user activity since read")

    def _question_anchor(doc, at_ref, exact):
        text = doc_text(store, doc["current_sha256"], context.entry.id)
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
            text,
            {
                "exact": exact,
                "sectionPath": section_path,
                "path": doc["file_key"],
                "versionSeq": doc["current_version_seq"],
                "sha256": doc["current_sha256"],
            },
        )
        if exact and anchor["match"] not in ("exact", "normalized"):
            raise ResearchError(
                "CONFLICT",
                f"question exact text not found in {doc['file_key']}: {exact!r}",
                exit_code=5,
                remediation="copy `exact` verbatim from the current version "
                "(`expnote discuss show <DOC-ID>`), or leave it out to anchor at the "
                "section",
            )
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
            remediation="copy cursor: <n> from the data.cursor of discuss read --json",
        )
    if ack is not None and ack != "upto":
        if not isinstance(ack, list):
            raise conflict("ack must be upto or a list of annotation IDs")
        for ann_id in ack:
            ann = annotation_address.resolve_annotation(
                store, ann_id, scope=annotation_address.scope_for_topic(topic)
            )
            if ann["topic_id"] is None or ann["topic_id"] != topic:
                raise conflict("ack target belongs to another topic")
    round_options = payload.get("round", {})
    if not isinstance(round_options, dict) or set(round_options) - {
        "mode",
        "close",
        "note",
        "basis",
        "quote",
        "choice",
    }:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "unknown round keys",
            exit_code=2,
            remediation="round takes mode, note, close, and quote or choice",
        )
    close_words = rm._has_words(round_options)
    adopted = rm.adopted(store)
    if adopted and "basis" in round_options:
        raise ResearchError(
            "USAGE_RETIRED_KEY",
            "round.basis is retired: a round closes on the user's words",
            exit_code=2,
            remediation="round: {close: true, quote: '<the user's words>'} or "
            "round: {close: true, choice: {...}}",
        )
    if close_words and not round_options.get("close"):
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "round: quote and choice are the words that close a round",
            exit_code=2,
            remediation="add close: true, or leave the words out",
        )
    if close_words and "basis" in round_options:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "round: the close rests on basis or on quote/choice, not both",
            exit_code=2,
            remediation="round: {close: true, quote: '<the user's words>'}",
        )
    if round_options.get("close") and not close_words:
        basis = round_options.get("basis")
        if not basis:
            raise ResearchError(
                "USER_WORDS_REQUIRED",
                "only the user closes a round; relay the user's words",
                exit_code=7 if adopted else 5,
                remediation="round: {close: true, quote: '<the user's words>'} (or "
                "choice: {...}), or let the user close the round in the Web UI",
            )
        match = re.fullmatch(r"relayed\[(\d+)\]", basis)
        if match and int(match[1]) >= relayed_count:
            raise conflict("relayed basis index missing")
        if not match:
            _close_basis(store, topic, basis)
    current = open_round(store, topic, round_options.get("mode"))
    if round_options.get("note") and not round_options.get("close"):
        store.conn.execute(
            "UPDATE discussion_rounds SET open_note=? WHERE topic_id=? AND round_no=?",
            (round_options["note"], topic, current["round_no"]),
        )
    relayed = [
        relay_item(
            store,
            topic,
            reader,
            e["quote"],
            e.get("kind", "comment"),
            e.get("about"),
            adds=e.get("adds"),
        )
        for e in payload.get("relayed", [])
    ]

    def basis_item(value):
        match = re.fullmatch(r"relayed\[(\d+)\]", value or "")
        if match:
            return relayed[int(match[1])]
        return annotation_address.resolve_annotation(
            store, value, scope=annotation_address.scope_for_topic(topic)
        )

    def word_basis(basis_ref):
        """The user's words a ruling or a term rests on: {id, quote, source}."""
        if re.fullmatch(r"DQ-\d+", basis_ref):
            row = store.get("user_decisions", basis_ref)
            answer = " — ".join(
                x for x in (row["answer_option"], row["answer_text"]) if x
            )
            return dict(
                id=basis_ref,
                quote=row["answer_quote"] or answer,
                user_typed=False,
                source="relayed" if row["answered_by"] == "relayed" else "user-ui",
            )
        item = basis_item(basis_ref)
        return dict(
            id=item["id"],
            quote=item["body"],
            user_typed=False,
            source=basis_source(item),
        )

    replies = []
    for entry, targets in reply_plan:
        status = entry.get("status", "answered")
        for kind, ident, given in targets:
            if kind == "decision":
                answered = turn.reply_to_decision(
                    store,
                    topic,
                    ident,
                    entry["body"],
                    refs=entry.get("refs", []),
                    reader=reader,
                    round_no=current["round_no"],
                )
                replies.append(
                    {"to": ident, "via": given, "askBacks": answered}
                )
                continue
            ann = store.get(
                "annotations",
                relayed[ident]["id"] if kind == "relayed" else ident,
            )
            store.reply(
                ann["id"],
                expected_version=ann["version_sha256"],
                expected_ann_version=ann["version"],
                body=entry["body"],
                status=status,
                refs=entry.get("refs", []),
                reader=reader,
                round_no=current["round_no"],
            )
            replies.append({"to": ann["id"], "status": status, "via": given})
            store.ack(reader, [ann["id"]], upto_rev=cursor_val)
    questions = []
    for entry in payload.get("questions", []):
        doc = resolve_ref(store, context, entry["at"], topic=topic)
        anchor = _question_anchor(doc, entry["at"], entry.get("exact", ""))
        questions.append(
            store.add_annotation(
                doc["doc_id"],
                expected_version=doc["current_sha256"],
                body=entry["body"],
                anchor=anchor,
                kind="agent_question",
                author_type="agent",
                round_no=current["round_no"],
            )["id"]
        )
    settled_ids = []
    for entry in payload.get("settle", []):
        basis = basis_item(entry["basis"])
        ann = annotation_address.resolve_annotation(
            store, entry["id"], scope=annotation_address.scope_for_topic(topic)
        )
        store.status(
            ann["id"],
            expected_version=ann["version"],
            status=entry["status"],
            status_by="agent",
            basis=basis["id"],
        )
        settled_ids.append(ann["id"])
    added_decisions = []
    added_views = []
    for entry in payload.get("decisions", []):
        project_level = bool(entry.get("project"))
        row = records.add_decision(
            store,
            context,
            raised_topic=topic,
            topic=None if project_level else topic,
            round_no=current["round_no"],
            question=entry.get("question"),
            options=entry.get("options"),
            link=entry.get("link"),
            asked_via="terminal" if entry.get("answer") else "expnote",
            summary=entry.get("summary"),
        )
        answer = entry.get("answer")
        if answer is not None:
            if not isinstance(answer, dict) or set(answer) - {
                "option",
                "text",
                "quote",
                "adds",
            }:
                raise ResearchError(
                    "USAGE_BAD_OPTION",
                    "decision answer takes option, text, quote and adds",
                    exit_code=2,
                )
            row = records.answer_decision(
                store,
                row["id"],
                option=answer.get("option"),
                text=answer.get("text"),
                by="relayed",
                quote=answer.get("quote"),
                round_no=current["round_no"],
                reader=reader,
                adds=answer.get("adds"),
            )
        added_decisions.append(row["id"])
        added_views.append(row)
    subject_aliases = {}
    if payload.get("roadmap") is not None:
        subject_aliases = records.roadmap_apply(store, context, payload["roadmap"])
    map_aliases = map_apply(
        store,
        context,
        topic,
        current["round_no"],
        payload.get("map", []),
        subject_aliases=subject_aliases,
    )
    new_rulings = []
    for entry in payload.get("rulings", []):
        scope = entry.get("scope", "research")
        basis_ref = entry.get("basis")
        if entry.get("decision"):
            ruling = records.decision_to_ruling(
                store,
                context,
                decisions,
                entry["decision"],
                title=entry["title"],
                category=entry.get("category", "direction"),
                level=entry.get("level", "topic"),
                decided=entry.get("decided"),
                reason=entry.get("reason", ""),
                supersedes=entry.get("supersedes", []),
                scope=scope,
                round_no=current["round_no"],
                adds=entry.get("adds"),
            )
        else:
            basis = word_basis(basis_ref) if basis_ref else None
            ruling = records.record_ruling(
                store,
                context,
                decisions,
                topic=topic,
                round_no=current["round_no"],
                title=entry["title"],
                decided=entry["decided"],
                reason=entry.get("reason", ""),
                category=entry.get("category", "direction"),
                level=entry.get("level", "topic"),
                basis=basis,
                supersedes=entry.get("supersedes", []),
                scope=scope,
                layer=entry.get("layer"),
                adds=entry.get("adds"),
            )
        new_rulings.append(ruling["id"])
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
                    decision_number=ruling["number"],
                )
                for link in entry.get("map", [])
            ],
        )
    terms = []
    brief_model = brief[1] if brief is not None else None
    for entry in payload.get("glossary", []):
        if rm._has_words(entry):
            terms.append(rm.propose_term(store, entry, agent))
            continue
        terms.append(
            glossary.propose(
                store,
                topic=topic,
                term=entry.get("term"),
                definition=entry.get("definition"),
                aliases=entry.get("aliases"),
                level=entry.get("level", "topic"),
                round_no=current["round_no"],
                proposed_by=entry.get("model") or brief_model or "agent",
                basis=word_basis(entry["basis"]) if entry.get("basis") else None,
            )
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
            records.ack_answers_upto(store, reader, topic, cursor_val)
            glossary.ack_upto(store, reader, topic, cursor_val)
        else:
            ack_ids = [
                annotation_address.resolve_annotation(
                    store, ann_id,
                    scope=annotation_address.scope_for_topic(topic),
                )["id"]
                for ann_id in ack
            ]
            store.ack(reader, ack_ids, upto_rev=cursor_val)
    methodology_written = rm.apply(store, context, topic, payload, agent)
    closed = None
    closed_on_words = False
    if round_options.get("close") and close_words:
        row = rm.close_round(store, topic, round_options, agent)
        closed_on_words = True
        closed = {
            "round": row,
            "openDecisions": carried_decisions(store, topic, row["round_no"]),
        }
    elif round_options.get("close"):
        close_item = basis_item(round_options["basis"])
        closed = close_round(
            store,
            topic,
            round_options.get("note", ""),
            closed_by=basis_source(close_item),
            basis=close_item["id"],
        )
    written_brief = None
    if brief is not None:
        written_brief = turn.write_brief(
            store, context, topic, brief[0], model=brief[1], reader=reader
        )
    previous_respond = turn.last_respond_seq(store, topic)
    turn.record_respond(store, topic, current["round_no"])
    return with_map_diagnostics(store, context, topic, {
        "_warnings": turn.turn_findings(
            store, context, topic, since_respond=previous_respond
        )
        + records.decision_notices(added_views),
        "topic": topic,
        "round": current["round_no"],
        "relayed": relayed,
        "written": {
            "relayed": [r["id"] for r in relayed],
            "replies": replies,
            "questions": questions,
            "settled": settled_ids,
            "decisions": added_decisions,
            "rulings": new_rulings,
            "glossary": [{"id": t["id"], "status": t["status"]} for t in terms],
            "mapOps": len(payload.get("map", [])),
            "roadmap": bool(payload.get("roadmap")),
            "roundClosed": bool(closed),
            "brief": written_brief["id"] if written_brief else None,
            # Items recorded with `adds` that delegated confirmation took out of
            # the user's queue (confirmed for the user by the agent).
            "confirmedForUser": records.delegated_since(store, start_seq),
            **methodology_written,
        },
        "carriedDecisions": (closed or {}).get("openDecisions", []),
        # The export bundle is written after the commit by the caller (11.2),
        # and only for a round the user closed on their own words.
        "roundClosedOnWords": closed_on_words,
    }, decision_rows=decisions.rows())


def _input_bytes(value):
    """`value` itself when it is bytes, else the bytes of the regular file it
    names (`discuss_cli._bytes`: a directory, FIFO or device is refused)."""
    if value is None or isinstance(value, bytes):
        return value
    from expnote.research.discuss_cli import _bytes

    return _bytes(value)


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
    append=None,
    allow_summary_append=False,
    *,
    title=None,
    round_no=None,
    new_only=False,
    inherit_supplements=True,
    unread_exempt=(),
    doc_id=None,
    mode=None,
    command="expnote methodology doc publish {doc} --from <file>",
):
    """Publish documents of `topic`, each named by its path in the topic folder.

    A tracked path needs `mode`: `amend` fixes the current version in place
    (its number, annotations, batches and supplements stay), `new-version`
    takes the next version (VERSION_CHOICE_REQUIRED otherwise). `command`
    names the command in that refusal.

    A tracked path takes a new version: the text of `source` (`--from`) or
    the current text with `append` added. An untracked path is a new
    document: the text of `source`, or of the file at that path. `source`
    and `append` are file paths or bytes. The text goes to `doc_texts` and a
    version row; no file is written and `disk_sha256` is not changed. A new
    document's `disk_sha256` is the sha256 of its text when the file at its path
    holds exactly that text (it is what the path holds), and empty otherwise,
    also when a file with other bytes is there: that file is not something
    `doc export` wrote, so a later `doc export` over it is refused
    (EXPORT_DIVERGED) unless `--force` is given.

    `title` replaces the title taken from the text's heading, `round_no`
    puts a new document in that round of the topic instead of the open one,
    and `new_only` refuses a tracked path or a path with a file at it.
    `unread_exempt` lists feedback items that do not hold up a new version
    as unread (`_rewrite_guard`). `doc_id` is the id of the one new document
    (default: the next DOC number).
    """
    from pathlib import Path

    from expnote.db import now_iso
    from expnote.research import discuss_records as records

    if source and append:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "--from and --append exclude each other",
            exit_code=2,
            remediation="--from replaces the text; --append adds a note at the end",
        )

    if round_no is None:
        switched = any(
            r["topic_id"] == topic and r["status"] == "open" and r["mode"] == "terminal"
            for r in store.rows("discussion_rounds")
        )
        current = open_round(store, topic, "documents")
    else:
        switched = False
        current = next(
            (
                r
                for r in store.rows("discussion_rounds")
                if r["topic_id"] == topic and r["round_no"] == round_no
            ),
            None,
        )
        if current is None:
            raise ResearchError(
                "ADDRESS_NOT_FOUND",
                f"topic {topic} has no round {round_no}",
                exit_code=3,
                remediation="expnote methodology round list shows the rounds",
            )
    topic_root = (
        document_dir(context.resolved, context.profile, "discuss")
        / store.get("discussion_topics", topic)["folder_rel"]
    ).resolve()
    existing_docs = [
        d
        for d in store.rows("discussion_docs")
        if d["topic_id"] == topic and d["doc_kind"] in DISCUSSION_DOC_KINDS
    ]
    taken_seqs = {seq_key(d) for d in existing_docs}
    round_summary = next(
        (
            d
            for d in existing_docs
            if d["doc_kind"] == "summary" and d["round_no"] == current["round_no"]
        ),
        None,
    )
    has_summary = round_summary is not None
    source_bytes = _input_bytes(source)
    append_bytes = _input_bytes(append)
    if append_bytes is not None and not append_bytes.strip():
        raise ResearchError(
            "USAGE_EMPTY_TEXT", "the appended note is empty", exit_code=2
        )
    if append and len(paths) != 1:
        raise ResearchError(
            "USAGE_BAD_OPTION", "--append takes exactly one tracked path", exit_code=2
        )
    summary_warnings = []

    # Phase 1: validate and plan every path before writing to the store.
    planned = []
    seen_paths = set()
    for value in paths:
        path = resolve_doc_path(context, store, topic, value)
        if path in seen_paths:
            raise conflict("duplicate publish path in invocation")
        seen_paths.add(path)
        if not path.is_relative_to(topic_root):
            raise ResearchError(
                "CONFLICT",
                f"publish path must be inside the topic folder {topic_root}: {value}",
                exit_code=5,
                remediation="give the path relative to the topic folder "
                "(reports/NN_slug.md, NN_slug.md) or as an absolute path",
            )
        old = next(
            (
                d
                for d in existing_docs
                if file_path(context.resolved, d["file_key"]).resolve() == path
            ),
            None,
        )
        # The file at the path is read only for a new document: a tracked
        # document's text is the one in the store.
        disk_bytes = (
            Path(path).read_bytes() if old is None and path.is_file() else None
        )
        if new_only and (old is not None or disk_bytes is not None):
            raise ResearchError(
                "CONFLICT",
                f"{file_key(context.resolved, path)} is "
                + ("already a document" if old else "a file expnote does not track")
                + "; a new document is not created over it",
                exit_code=5,
                remediation="choose another slug, or publish that file as it is "
                "with `expnote methodology publish <path> --apply`",
            )
        if append_bytes is not None:
            if old is None:
                raise ResearchError(
                    "ADDRESS_NOT_FOUND",
                    f"--append needs a tracked document: {value}",
                    exit_code=3,
                )
            if old["doc_kind"] == "summary" and not allow_summary_append:
                raise ResearchError(
                    "CONFLICT",
                    f"{old['file_key']} is a summary: revise it as a new "
                    "version instead of appending a correction note",
                    exit_code=5,
                    remediation=f"write the revised summary to a file and run "
                    f"expnote methodology doc publish {old['doc_id']} --from "
                    "<file> --apply (--allow-summary-append overrides this rule)",
                )
            current_text = doc_text(store, old["current_sha256"], context.entry.id)
            raw = attachments.FileBytes.of(
                (
                    current_text.rstrip("\n")
                    + "\n\n"
                    + append_bytes.decode("utf-8").strip("\n")
                    + "\n"
                ).encode("utf-8"),
                getattr(append_bytes, "folder", None),
            )
        elif source_bytes is not None:
            raw = source_bytes
        else:
            if old is not None:
                raise ResearchError(
                    "CONFLICT",
                    f"{old['file_key']} is already a document ({old['doc_id']}); "
                    "its text is kept in the store, so the file is not read",
                    exit_code=5,
                    remediation="write the new text to a file and run expnote "
                    f"methodology doc publish {old['doc_id']} --from <file> --apply",
                )
            if disk_bytes is None:
                raise ResearchError(
                    "ADDRESS_NOT_FOUND",
                    f"publish file missing: {value}",
                    exit_code=3,
                )
            raw = attachments.FileBytes.of(disk_bytes, path.parent)
        meta = parse_author_block(raw.decode("utf-8"), path)
        if title:
            meta["title"] = title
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
        provenance = dict(
            author_model=meta.get("model"),
            dispatcher=meta.get("dispatcher"),
            change_note=note,
            author_status=meta.get("author_status"),
            round_no=current["round_no"],
        )
        # The same text as the current one is a no-op, as `doc record` is: no
        # version choice, nothing rewritten.
        unchanged = bool(old) and digest(raw) == old["current_sha256"]
        if unchanged:
            pass  # nothing to choose or to guard
        elif old:
            _required_mode(old, mode, command=command, apply=True)
            _rewrite_guard(store, context, old, None, force_unread, unread_exempt)
            if not source and not append:
                raise ResearchError(
                    "CONFLICT",
                    f"{old['file_key']} is already published; a change is a new "
                    "version",
                    exit_code=5,
                    remediation=f"write the new text to a scratch file and run "
                    f"expnote methodology doc publish {old['doc_id']} --from <file> "
                    "--apply (or publish <path> --append <note-file> for a "
                    "correction note)",
                )
        else:
            if seq_key(meta) in taken_seqs:
                holder = next(
                    (d for d in existing_docs if seq_key(d) == seq_key(meta)), None
                )
                raise ResearchError(
                    "CONFLICT",
                    f"document number {seq_label(meta)} is already taken"
                    + (f" by {holder['file_key']}" if holder else ""),
                    exit_code=5,
                    remediation="rename the new file to a free number "
                    "(for a report between two numbers use NN-M_slug.md)",
                )
            if kind == "summary" and has_summary:
                holder = round_summary["file_key"] if round_summary else "a summary"
                raise ResearchError(
                    "CONFLICT",
                    f"round {current['round_no']} already has its summary "
                    f"{holder}; a round has exactly one summary",
                    exit_code=5,
                    remediation=f"publish the revision as a new version: expnote "
                    f"methodology publish {holder} --from <new-file> --apply; or "
                    "close the round first (the user's word is needed) and publish "
                    "the next summary in the next round",
                )
            taken_seqs.add(seq_key(meta))
            if kind == "summary":
                has_summary = True
        if kind == "summary" or (old and old["doc_kind"] == "summary"):
            summary_warnings += records.summary_warnings(
                records.check_summary(
                    raw.decode("utf-8"), records.required_sections(context)
                ),
                path.name,
            )
        planned.append(
            dict(
                path=path,
                raw=raw,
                disk_bytes=disk_bytes,
                meta=meta,
                kind=kind,
                old=old,
                provenance=provenance,
                unchanged=unchanged,
            )
        )

    # Phase 2: write the store, inside the caller's transaction.
    results = []
    versions: list[dict] = []
    amends: list[dict] = []
    attached: list[dict] = []
    collisions: list[dict] = []
    for item in planned:
        path, raw, meta = item["path"], item["raw"], item["meta"]
        old, provenance = item["old"], item["provenance"]
        if item["unchanged"]:
            results.append(old)
            versions.append(
                version_fact(
                    old["current_version_seq"],
                    amend_rev(store.conn, old["doc_id"], old["current_version_seq"]),
                )
            )
            continue
        sha = store_text(store, raw)
        amended = False
        if old and mode == "amend":
            effects = amend_effects_of(store, context.entry.id, old, raw)
            store.amend_version(
                old["doc_id"],
                expected_sha256=old["current_sha256"],
                sha256=sha,
                note=note,
                **_amend_author_of(meta.get("model"), store.actor),
            )
            doc = store.get("discussion_docs", old["doc_id"])
            amended = True
            amends.append({"docId": old["doc_id"], "annotationsFollow": effects})
        elif old:
            doc = store.add_version(
                old["doc_id"],
                expected_version=old["current_sha256"],
                sha256=sha,
                inherit_supplements=inherit_supplements,
                **provenance,
            )
        else:
            doc = dict(
                doc_id=doc_id or store.allocate_doc_id(),
                topic_id=topic,
                doc_kind=item["kind"],
                slug=meta["slug"],
                title=meta["title"],
                file_key=file_key(context.resolved, path),
                seq=meta["seq"],
                sub_seq=meta["sub_seq"],
                round_no=current["round_no"],
                disk_sha256=digest(raw) if item["disk_bytes"] == raw else "",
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
        versions.append(
            version_fact(
                doc["current_version_seq"],
                amend_rev(store.conn, doc["doc_id"], doc["current_version_seq"]),
            )
        )
        done = attachments.attach_text(
            store, context, doc["doc_id"], raw, actor=store.actor,
            new_version=amended
            or not old
            or old["current_version_seq"] != doc["current_version_seq"],
        )
        attached += done.get("attachments", [])
        collisions += done.get("nameCollisions", [])
        summary_warnings += done.get("_warnings", [])

    return {
        "documents": results,
        "versions": versions,
        **({"amended": amends} if amends else {}),
        **({"attachments": attached} if attached else {}),
        **({"nameCollisions": collisions} if collisions else {}),
        "_warnings": (
            [
                {
                    "code": "ROUND_MODE_SWITCHED",
                    "message": "Round mode switched to documents",
                }
            ]
            if switched
            else []
        )
        + summary_warnings,
    }


DOC_KINDS = DISCUSSION_DOC_KINDS


def _one_document(result):
    out = {
        "document": result["documents"][0],
        "version": result["versions"][0],
        "_warnings": result["_warnings"],
    }
    if result.get("amended"):
        out["amended"] = True
        out["annotationsFollow"] = result["amended"][0]["annotationsFollow"]
    for key in ("attachments", "nameCollisions"):
        if key in result:
            out[key] = result[key]
    return out


def doc_new(
    store, context, topic, *, kind, slug, title, raw, round_no=None, note="",
    doc_id=None,
):
    """A new document of `topic` from `raw` (`methodology doc new`), stored under
    the next DOC number, or under `doc_id` (a supplement's, made from its parent's).

    Its number is the topic's next free one; its path (`file_key`, where
    `doc export` writes it) follows the naming rule: `reports/NN_slug.md`
    for a report, `NN_slug.md` otherwise. No file is written there.
    """
    if kind not in DOC_KINDS:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"--kind is one of {', '.join(DOC_KINDS)}, not {kind!r}",
            exit_code=2,
        )
    safe_slug(slug)
    if not str(title or "").strip():
        raise ResearchError("USAGE_EMPTY_TEXT", "--title is empty", exit_code=2)
    store.get("discussion_topics", topic)
    seq = (
        max(
            (int(d["seq"] or 0) for d in store.rows("discussion_docs")
             if d["topic_id"] == topic and d["doc_kind"] in DISCUSSION_DOC_KINDS),
            default=0,
        )
        + 1
    )
    name = f"{seq:02d}_{slug}.md"
    result = publish_paths(
        store,
        context,
        topic,
        [f"reports/{name}" if kind == "report" else name],
        raw,
        note=note,
        as_note=kind == "note",
        title=title.strip(),
        round_no=round_no,
        new_only=True,
        doc_id=doc_id,
    )
    return _one_document(result)


def refuse_overview_publish(doc):
    """Refuse `doc publish` on an Overview document (topic_id NULL) with a
    coded error that points at the command that revises it."""
    if doc.get("topic_id") is not None:
        return
    kind = doc.get("doc_kind")
    if kind == "evidence":
        remediation = (
            "publish an EV page or appendix with `expnote ev publish <EV> "
            "--from-file FILE --apply`"
        )
    elif kind == "result":
        remediation = (
            "publish a RES with `expnote res publish <RES> --from-file FILE "
            "--apply`"
        )
    else:
        remediation = (
            f"edit the Overview body with `expnote methodology doc edit "
            f"{doc['doc_id']} --from FILE --expected-sha256 <sha256> --apply "
            "--agent <model>`"
        )
        if kind == "plan":
            remediation += (
                " while it is a draft; an approved plan is revised with `expnote plan "
                "revise <PLAN> --from-file FILE --expected-sha256 <sha256> --reason "
                '"<why>" --agent <model>` and the user\'s approval'
            )
    raise ResearchError(
        "USAGE_BAD_VALUE",
        f"{doc['doc_id']} is an Overview document ({kind}); `doc publish` "
        "only revises discussion documents of a topic",
        exit_code=2,
        remediation=remediation,
    )


def doc_publish(
    store, context, doc_id, raw, *, note="", force_unread=False, unread_exempt=(),
    inherit_supplements=True, mode=None,
    command="expnote methodology doc publish {doc} --from <file>",
):
    """A new version of document `doc_id` from `raw` (`methodology doc
    publish`), or with `mode="amend"` a fix of its current version; the same
    flow as `publish <tracked path> --from <file>`.
    `unread_exempt`: feedback items that are not unread for this version."""
    doc = store.get("discussion_docs", doc_id)
    doc_id = doc["doc_id"]
    refuse_overview_publish(doc)
    result = publish_paths(
        store,
        context,
        doc["topic_id"],
        [str(file_path(context.resolved, doc["file_key"]))],
        raw,
        note=note,
        force_unread=force_unread,
        unread_exempt=unread_exempt,
        inherit_supplements=inherit_supplements,
        mode=mode,
        command=command,
    )
    return _one_document(result)


def import_comments(store, context, doc_id, raw, source_name):
    """The user's `by user:` comments in `raw` as feedback items on the
    current version of `doc_id` (`methodology doc import-comments`).

    `raw` is a copy of the document's text with the user's comments added.
    Only text that carries a `by user:` marker is imported (attribution
    `marked`, read as "How `by user:` is read" in the agent guide describes);
    every other difference from the current version is ignored and counted
    in `ignoredChanges`. Each item is anchored to the current version, at the
    block the comment follows. A comment already imported onto this version
    (the same text after the same block) is not added again.
    """
    doc = store.get("discussion_docs", doc_id)
    doc_id = doc["doc_id"]
    base_sha, base_seq = doc["current_sha256"], doc["current_version_seq"]
    old_lines = doc_text(store, base_sha, context.entry.id).splitlines()
    new_lines = raw.decode("utf-8-sig").splitlines()
    sha = digest(raw)
    base_loc = dict(path=doc["file_key"], versionSeq=base_seq, sha256=base_sha)
    edit_loc = dict(path=source_name, versionSeq=None, sha256=sha)
    imported, already, ignored, warnings = [], 0, 0, []
    last = max(len(old_lines), 1)
    for spec in edit_items(
        old_lines,
        new_lines,
        base_loc,
        edit_loc,
        signatures=mark_signatures(context, store),
    ):
        if spec["attribution"] != "marked":
            ignored += 1
            continue
        found = spec["anchor"].get("about") or {}
        start = int(found.get("lineStart") or 1)
        end = int(found.get("lineEnd") or start)
        inside = 1 <= start <= end <= last
        if not inside:
            start = end = min(max(start, 1), last)
        anchor = _source_result(
            old_lines, base_loc, start, end, "exact" if inside else "block"
        )
        anchor["about"] = found
        anchor["commentLines"] = spec["anchor"]["commentLines"]
        anchor["importedFrom"] = {"name": source_name, "sha256": sha}
        anchor["attribution"] = "marked"
        if spec["anchor"].get("emptyComment"):
            anchor["emptyComment"] = True
        # Keyed by the comment and the block it follows, not by the file: the
        # same comment imported again, from this file or a later copy with
        # more comments, is not added twice.
        item = store.ingest(
            doc_id,
            base_sha=base_sha,
            edited_sha=digest(f"{start}:{end}\n{spec['body']}".encode()),
            hunk_no=0,
            body=spec["body"],
            anchor=anchor,
            kind="comment",
            edited_seq=base_seq,
            base_seq=base_seq,
            attribution="marked",
        )
        if item is None:
            already += 1
            continue
        imported.append(item["id"])
        if spec.get("warning"):
            warnings.append(
                {
                    "code": "EMPTY_USER_COMMENT",
                    "message": f"{source_name}:{spec['warning']}: a by user: "
                    "marker with no comment text; recorded with the marker line "
                    "as its body",
                }
            )
    if ignored:
        warnings.append(
            {
                "code": "UNMARKED_CHANGES_IGNORED",
                "message": f"{ignored} changed passage(s) of {source_name} carry "
                "no by user: marker and were not imported",
            }
        )
    return {
        "document": doc_id,
        "versionSeq": base_seq,
        "sha256": base_sha,
        "imported": imported,
        "alreadyImported": already,
        "ignoredChanges": ignored,
        "_warnings": warnings,
    }


def _inside(root, target):
    """Whether the destination touches `root` (a folder of expnote's own): the
    destination as given (absolute, `..` collapsed, a leading `//` read as
    `/`, the last symlink not followed), the directory entry an export would
    replace (its parent resolved) or the fully resolved target lies in `root`
    or is `root` itself."""
    import os

    def plain(path):
        # abspath keeps a leading "//"; a "//" spelling is the same path as "/".
        return os.path.normpath("/" + os.path.abspath(path).lstrip("/"))

    protected = os.path.realpath(root)
    given = plain(target)
    entry = os.path.join(
        os.path.realpath(os.path.dirname(given)), os.path.basename(given)
    )
    return any(
        path == base or path.startswith(base + os.sep)
        for base in {plain(root), protected}
        for path in (given, entry, os.path.realpath(given))
    )


def _check_export_dest(store, context, doc, target, force):
    """Refuse a `--dest` that names expnote's own files or another document.

    A destination for which the path as given, the directory entry it would
    replace or its resolved target lies in expnote's data home or config home
    (every project's state directory with its store files, their
    `-wal`/`-shm` and backups, `revisions/` and audit log; the research
    index; `projects.toml`) is refused whatever `force` says, also when the
    path is the document's own. The file of another document of the project is
    refused unless `force`.
    """
    import os

    from expnote.workspace import config_home, data_home

    for root in (data_home(), config_home()):
        if _inside(root, target):
            raise ResearchError(
                "USAGE_PATH_PROTECTED",
                f"{target} is inside expnote's own folders ({root}: the "
                "projects' stores, their backups and revision files, the "
                "project registry); nothing is exported there, also with --force",
                exit_code=2,
                remediation="export to a folder of your own",
            )
    real = os.path.realpath(target)
    if force:
        return
    for other in store.rows("discussion_docs"):
        if other["doc_id"] == doc["doc_id"]:
            continue
        if os.path.realpath(file_path(context.resolved, other["file_key"])) == real:
            raise ResearchError(
                "EXPORT_OTHER_DOCUMENT",
                f"{target} is the file of {other['doc_id']}, not of {doc['doc_id']}",
                exit_code=5,
                remediation="export to another path; --force writes this "
                "document's text over that file",
            )


def plan_doc_export(store, context, doc_id, *, version=None, dest=None, force=False):
    """What `methodology doc export` writes, checked against the target.

    Without `dest` the target is the document's own path (`file_key`): a
    file there whose sha256 differs from `disk_sha256` (what expnote last
    wrote) was changed outside expnote. With `dest` (a file, or a directory
    for the document's file name) any other file there counts as changed.
    A changed file is EXPORT_DIVERGED unless `force`.
    """
    import os
    from pathlib import Path

    doc = store.get("discussion_docs", doc_id)
    doc_id = doc["doc_id"]
    # An Overview doc is the vault file itself: writing its recorded text
    # back over it (also to its own path, through a symlink, or forced)
    # would clobber the user's note. Refused before any destination check.
    refuse_overview_doc(store, doc, "doc export")
    seq = version or doc["current_version_seq"]
    selected = next(
        (v for v in versions(store, doc_id) if v["version_seq"] == seq), None
    )
    if selected is None:
        raise ResearchError("ADDRESS_NOT_FOUND", "version not found", exit_code=3)
    raw = doc_bytes(store, selected["sha256"], context.entry.id)
    own = file_path(context.resolved, doc["file_key"])
    if dest is None:
        target = own
    else:
        target = Path(os.path.abspath(Path(dest).expanduser()))
        if target.is_dir():
            target = target / own.name
    if dest is not None:
        _check_export_dest(store, context, doc, target, force)
    tracked = os.path.realpath(target) == os.path.realpath(own)
    if os.path.lexists(target) and not target.is_file():
        raise ResearchError(
            "USAGE_NOT_A_FILE",
            f"{target} is not a regular file; nothing is written there",
            exit_code=2,
            remediation="export to a regular file or a directory",
        )
    before = target.read_bytes() if target.is_file() else None
    expected = doc["disk_sha256"] if tracked else None
    diverged = (
        before is not None and before != raw and digest(before) != expected
    )
    if diverged and not force:
        raise ResearchError(
            "EXPORT_DIVERGED",
            f"{target} was changed outside expnote since "
            + ("it was last exported" if tracked else "it is not this document"),
            exit_code=5,
            remediation="if the user wrote comments into it, import them first "
            f"(expnote methodology doc import-comments {doc_id} --from <file> "
            "--apply); --force overwrites the file",
        )
    return dict(
        doc=doc,
        target=target,
        raw=raw,
        before=before,
        tracked=tracked,
        versionSeq=seq,
        sha256=selected["sha256"],
        diverged=diverged,
    )


def export_view(plan, applied):
    return {
        "document": plan["doc"]["doc_id"],
        "versionSeq": plan["versionSeq"],
        "sha256": plan["sha256"],
        "path": str(plan["target"]),
        "ownPath": plan["tracked"],
        "changed": plan["before"] != plan["raw"],
        "overwroteChangedFile": plan["diverged"],
        "applied": applied,
    }


def apply_doc_export(
    context, doc_id, *, version=None, dest=None, force=False, actor=None
):
    """Write `methodology doc export`: the file, then (for the document's own
    path) `disk_sha256`, both under the project's write lock. `actor` is the
    agent named in the audit line. Returns the plan; the `_expnote` store
    backup is the caller's to refresh."""
    import dataclasses

    ctx = WriteContext.for_project(context, actor)
    with write_lock(ctx), AnnotationStore.open(context.entry.id) as store:
        plan = plan_doc_export(
            store, context, doc_id, version=version, dest=dest, force=force
        )
        target = plan["target"]
        if not plan["tracked"]:
            refuse_vault(context, target, "expnote methodology promote")
            ctx = dataclasses.replace(
                ctx, vault_root=target.parent, resolved=None, reindex=None
            )
        if plan["before"] != plan["raw"]:
            target.parent.mkdir(parents=True, exist_ok=True)
            before = plan["before"]
            change = (
                _change(ctx, target, plan["raw"], before=before, before_known=True)
                if plan["tracked"]
                else Change(
                    target,
                    target.name,
                    "export" if before is not None else "create",
                    "discussion-export",
                    digest(before) if before is not None else None,
                    digest(plan["raw"]),
                    before,
                    plan["raw"],
                    "",
                    False,
                )
            )
            _apply_one(
                ctx,
                change,
                command=_audit_name("discuss doc export"),
                authorization=None,
                no_quiet=True,
            )
        doc = plan["doc"]
        if plan["tracked"] and doc["disk_sha256"] != plan["sha256"]:
            with store.transaction():
                store.conn.execute(
                    "UPDATE discussion_docs SET disk_sha256=?, version=version+1 "
                    "WHERE doc_id=?",
                    (plan["sha256"], doc_id),
                )
                store.event(
                    "doc",
                    doc_id,
                    "export",
                    {"disk_sha256": doc["disk_sha256"]},
                    {"disk_sha256": plan["sha256"], "versionSeq": plan["versionSeq"]},
                )
    return plan


def plan_write_revisions(store, project):
    """The stored texts that have no file under `revisions/`: `(missing,
    present, unusable)`; `missing` is `[(sha256, bytes)]`, `unusable` lists
    the shas whose file there is not a regular file or does not match."""
    import os
    import stat

    from expnote.research.writeback import project_state_dir

    folder = project_state_dir(project) / "revisions"
    try:
        rows = store.conn.execute(
            "SELECT sha256, body FROM doc_texts ORDER BY sha256"
        ).fetchall()
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        rows = []
    missing, present, unusable = [], 0, []
    for sha, body in rows:
        path = folder / f"{sha}.md"
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            raw = bytes(body)
            if digest(raw) != sha:
                unusable.append(sha)
            else:
                missing.append((sha, raw))
            continue
        present += 1
        if not stat.S_ISREG(info.st_mode) or digest(path.read_bytes()) != sha:
            unusable.append(sha)
    return missing, present, unusable


def write_revisions(context, missing, actor=None):
    """Create `revisions/<sha256>.md` for each `(sha256, bytes)` in `missing`.
    A file that is there when its turn comes (planned as missing, created
    since) is kept and must hold the expected bytes, else REVISION_INVALID.
    `actor` is the agent named in the audit line. Returns the shas written."""
    import os
    import stat

    from expnote.research.writeback import (
        _append_audit,
        _create_no_clobber,
        project_state_dir,
    )

    folder = project_state_dir(context.entry.id) / "revisions"
    ctx = WriteContext.for_project(context, actor)
    written, unusable = [], []
    with write_lock(ctx):
        for sha, raw in missing:
            path = folder / f"{sha}.md"
            try:
                _create_no_clobber(path, raw)
            except ResearchError as error:
                if error.code != "TARGET_EXISTS":
                    raise
                info = os.lstat(path)
                if not stat.S_ISREG(info.st_mode) or digest(path.read_bytes()) != sha:
                    unusable.append(sha)
                continue
            written.append(sha)
        if written:
            with contextlib.suppress(OSError):
                _append_audit(
                    ctx,
                    {
                        "command": "discuss doc write-revisions",
                        "op": "revisions",
                        "written": written,
                    },
                )
    if unusable:
        raise ResearchError(
            "REVISION_INVALID",
            f"{len(unusable)} revision file(s) appeared while writing and do not "
            f"hold the expected text: {', '.join(unusable)}",
            exit_code=6,
            details={"written": written, "unusable": unusable},
        )
    return written


def rulings(context, topic, include_all=False, store=None, project=False):
    """Rulings of a topic and project-level ones, with category and review state."""
    from expnote.research.discuss_records import ruling_rows

    if store is not None:
        return ruling_rows(
            context, store, topic, include_all=include_all, project=project
        )
    from expnote.research.annotation_store import migrated_copy

    with AnnotationStore.open_for_preview(context.entry.id) as preview:
        preview = migrated_copy(preview)
        return ruling_rows(
            context, preview, topic, include_all=include_all, project=project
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

    from expnote.research.discuss_records import list_decisions

    for ruling in sorted(
        rulings(context, topic, include_all=True, store=store),
        key=lambda r: (not r["inForce"], r["number"]),
    ):
        text = "\n".join(
            x for x in (ruling["title"], ruling["decided"], ruling.get("reason")) if x
        )
        if not all(t in fold(text) for t in needles):
            continue
        add(
            "ruling",
            text,
            status=ruling["status"],
            decisionNumber=ruling["number"],
            decisionId=ruling["id"],
            superseded=not ruling["inForce"],
            withdrawn=ruling["withdrawn"],
            supersededBy=ruling["supersededById"],
            resolvesTo=ruling.get("resolvesTo"),
            review=ruling["review"],
            category=ruling["category"],
            level=ruling["level"],
            destination={
                "kind": "decision",
                "topic": topic,
                "decisionNumber": ruling["number"],
                "scope": ruling.get("scope", "research"),
            },
        )
    for r in round_list(store, topic):
        text = "\n".join(x for x in (r["openNote"], r["closeNote"]) if x)
        if text:
            add(
                "round",
                text,
                status=r["status"],
                round=r["round"],
                mode=r["mode"],
                destination={"kind": "round", "topic": topic, "round": r["round"]},
            )
    for d in list_decisions(store, topic=topic, status="all"):
        text = "\n".join(
            [d["question"]]
            + [f"{o['label']}: {o['description']}" for o in d["options"]]
            + (
                [d["answer"]["option"] or "", d["answer"]["text"] or ""]
                if d["answer"]
                else []
            )
        )
        add(
            "decision",
            text,
            status=d["status"],
            decisionId=d["id"],
            round=d["round"],
            destination={"kind": "user-decision", "topic": topic, "id": d["id"]},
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
        if (
            doc["topic_id"] != topic
            or doc["doc_kind"] not in DISCUSSION_DOC_KINDS
        ):
            continue
        versions = [
            v
            for v in store.rows("doc_versions")
            if v["doc_id"] == doc["doc_id"]
            and (include_versions or v["version_seq"] == doc["current_version_seq"])
        ]
        from expnote.research.annotation_store import effective_sha

        for version in versions:
            headings = []
            text_sha = effective_sha(
                store.conn, version["doc_id"], version["version_seq"]
            )
            for line_no, line in enumerate(
                source_lines(doc_text(store, text_sha, context.entry.id)), 1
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
                    label=seq_label(doc),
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
                            (
                                ref.split(" §")[0] in seq_names(doc)
                                or ref.split(" §")[0] == doc["file_key"]
                                or doc["file_key"].endswith("/" + ref.split(" §")[0])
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
            **annotation_address_fields(
                ann, context_scope=annotation_address.scope_for_topic(topic)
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


def signature_setting(context, store=None):
    """(signatures, source) that end a `by user:` comment.

    Source order: the project's discussion store (`expnote discuss signatures
    --set ... --apply`), the profile (section `discussions`, key
    `agent_signatures`), then `discuss_marks.DEFAULT_SIGNATURES`.
    """
    from expnote.research.discuss_marks import DEFAULT_SIGNATURES
    from expnote.research.newnote import _section

    if store is not None:
        try:
            raw = store.meta_get("agent_signatures")
        except sqlite3.Error:
            raw = None
        if raw:
            values = json.loads(raw)
            if isinstance(values, list):
                return tuple(values), "store"
    value = _section(context.profile, "discussions").get("agent_signatures")
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(value), "profile"
    return DEFAULT_SIGNATURES, "default"


def mark_signatures(context, store=None):
    return signature_setting(context, store)[0]


def mark_body(mark):
    """Stored body of a mark; an empty comment keeps its marker line verbatim."""
    return mark["body"] if not mark["empty"] else mark["raw"].strip()


def _mark_anchor(lines, mark, located=None):
    """Anchor at the marker line; `about` is what the comment refers to."""
    located = located or {}
    anchor = _source_result(lines, located, mark["line"], mark["end"], "exact")
    anchor["excerpt"] = mark["raw"][:800]
    about = _source_result(
        lines, located, mark["anchorStart"], mark["anchorEnd"], "exact"
    )
    if mark["kind"] == "eol":
        about["excerpt"] = mark["before"]
        anchor["insertAt"] = {"line": mark["line"], "column": mark["column"]}
    anchor["about"] = {k: about[k] for k in ("lineStart", "lineEnd", "excerpt")}
    anchor["commentLines"] = [mark["start"], mark["end"]]
    anchor["raw"] = mark["raw"]
    anchor["attribution"] = "marked"
    if mark["empty"]:
        anchor["emptyComment"] = True
    return anchor


def _import_passages(text, signatures=None):
    from expnote.research.discuss_marks import DEFAULT_SIGNATURES, parse_marks

    lines = text.splitlines()
    passages = []
    for mark in parse_marks(lines, signatures or DEFAULT_SIGNATURES):
        source = _mark_anchor(lines, mark)
        anchor = {"source": source}
        for key in ("insertAt", "commentLines", "raw", "about", "emptyComment"):
            if key in source:
                anchor[key] = source[key]
        passages.append(
            {
                "body": mark_body(mark),
                "anchor": anchor,
                "line": mark["line"],
                "end": mark["end"],
                "endedBy": mark["endedBy"],
                "suspect": mark["suspect"],
                "empty": mark["empty"],
            }
        )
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
    discuss_root = document_dir(context.resolved, context.profile, "discuss")
    root = discuss_root / topic
    import os as _os

    literal = Path(_os.path.abspath(source))
    linked = [
        p
        for p in [literal, *literal.parents]
        if p.is_symlink() and p.is_relative_to(discuss_root)
    ] + ([literal] if source.is_symlink() else [])
    if linked or (
        source.is_dir()
        and literal.is_relative_to(discuss_root)
        and not source.resolve().is_relative_to(discuss_root.resolve())
    ):
        raise ResearchError(
            "CONFLICT",
            f"{source} is a symbolic link; a topic folder must be a real folder "
            "(symlinked files and folders are refused)",
            exit_code=5,
            remediation="replace the link with the folder itself (move it under the "
            "discussions root), then import it in place",
        )
    # A folder already under the discussions root is adopted where it is.
    in_place = source.is_dir() and source.resolve().is_relative_to(
        discuss_root.resolve()
    )
    if in_place and (
        source.resolve().parent != discuss_root.resolve() or source.name != topic
    ):
        raise ResearchError(
            "CONFLICT",
            f"{source} is inside the discussions root; it can be adopted in place "
            "only as a topic folder directly under the root, with the folder name "
            "as topic id",
            exit_code=5,
            remediation=f"expnote discuss import {source} --topic "
            f"{source.name} --apply (topic folders sit directly under "
            f"{discuss_root})",
        )
    existing = [
        d
        for d in store.rows("discussion_docs")
        if d["topic_id"] == topic and d["doc_kind"] in DISCUSSION_DOC_KINDS
    ]
    used = {seq_key(d) for d in existing}
    documents = []
    for path in files:
        relative = path.relative_to(source) if source.is_dir() else Path(path.name)
        if "_expnote" in relative.parts:
            continue
        override = mapping.get(relative.as_posix(), {})
        numbered = DOC_NAME.fullmatch(path.name)
        if not numbered and not all(k in override for k in ("seq", "kind", "round")):
            raise ResearchError(
                "CONFLICT",
                f"{relative}: filename must have an NN_ or NN-M_ prefix "
                "or a complete map entry",
                exit_code=5,
                remediation="rename the file with a number prefix, or pass --map "
                "with {seq, kind, round} for it",
            )
        seq = override.get("seq", int(numbered[1]) if numbered else None)
        sub = override.get("sub_seq", int(numbered[2] or 0) if numbered else 0)
        if (
            not isinstance(seq, int)
            or isinstance(seq, bool)
            or seq < 1
            or not isinstance(sub, int)
            or sub < 0
            or (seq, sub) in used
        ):
            raise ResearchError(
                "CONFLICT",
                f"{relative}: duplicate or invalid seq "
                f"{seq}{'-' + str(sub) if sub else ''}",
                exit_code=5,
                remediation="give each file a distinct number prefix",
            )
        used.add((seq, sub))
        try:
            raw = open_regular_nofollow(path)
        except NotRegularFileError:
            raise ResearchError(
                "CONFLICT",
                f"{relative}: not a regular file (a symbolic link, directory or "
                "device is never read into a topic)",
                exit_code=5,
                remediation="replace it with a regular Markdown file",
            ) from None
        except UnreadableFileError as error:
            raise ResearchError(
                "CONFLICT",
                f"{relative}: cannot be read ({error.error.strerror or error.error})",
                exit_code=5,
            ) from None
        if raw is None:
            raise conflict(f"{relative}: the file vanished during the import")
        text = raw.decode("utf-8-sig")
        author = parse_author_block(
            text,
            path
            if numbered
            else f"{seq:02d}{'-' + str(sub) if sub else ''}_{path.name}",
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
                sub_seq=sub,
                label=seq_label(dict(seq=seq, sub_seq=sub)),
                kind=override.get(
                    "kind", "summary" if len(relative.parts) == 1 else "report"
                ),
                round_no=override.get("round"),
                rule="map" if override else None,
                author=author,
                raw=raw,
                passages=_import_passages(text, mark_signatures(context, store)),
                lines=text.splitlines(),
            )
        )
    if not documents:
        raise conflict("no Markdown documents to import")
    documents.sort(key=seq_key)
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
                        rf"(?<![\d-]){re.escape(doc['label'])}"
                        + ("" if doc["sub_seq"] else r"(?!-\d)")
                        + r"\s*§",
                        t["raw"].decode("utf-8-sig"),
                    )
                ),
                None,
            )
            following = next(
                (t for t in summaries if seq_key(t) > seq_key(doc)), None
            )
            selected = citing or following or (summaries[-1] if summaries else None)
            doc["round_no"] = selected["round_no"] if selected else offset or None
            doc["rule"] = (
                f"cited_by:{citing['label']}"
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
        inPlace=in_place,
        folder=str(root),
        rounds=rounds,
        documents=documents,
        byUserPassages=sum(len(d["passages"]) for d in documents),
        signatures=_signature_report(context, store, documents),
        warnings=[
            {
                "code": "EMPTY_USER_COMMENT",
                "message": f"{d['path']}:{p['line']}: a by user: marker with no "
                "comment text; recorded with the marker line as its body",
            }
            for d in documents
            for p in d["passages"]
            if p["empty"]
        ]
        + [
            {
                "code": "POSSIBLE_AGENT_REPLY",
                "message": f"{d['path']}:{p['line']}-{p['end']}: possible agent "
                f"reply inside this comment's extent (line "
                f"{', '.join(map(str, p['suspect']))}); configure agent_signatures "
                "(expnote discuss signatures --set ...) and re-run the dry run",
            }
            for d in documents
            for p in d["passages"]
            if p["suspect"]
        ]
        + [
            {
                "code": "SIGNATURE_UNUSED",
                "message": f"agent signature {sig!r} matched no line in this "
                "import; check its spelling (blockquote and list markers are "
                "ignored when matching)",
            }
            for sig, count in _signature_report(context, store, documents)[
                "matchedLines"
            ].items()
            if count == 0 and signature_setting(context, store)[1] != "default"
        ],
    )


def _signature_report(context, store, documents):
    from expnote.research.discuss_marks import signature_of

    values, source = signature_setting(context, store)
    matched = {sig: 0 for sig in values}
    for doc in documents:
        fenced = set()
        fence = None
        for number, line in enumerate(doc["lines"], 1):
            stripped = line.strip()
            if fence:
                fenced.add(number)
                if stripped.startswith(fence):
                    fence = None
                continue
            if stripped.startswith(("```", "~~~")):
                fence = stripped[:3]
                continue
            sig = signature_of(line, values) if stripped else None
            if sig is not None:
                matched[sig] += 1
    terminated = {sig: 0 for sig in values}
    for doc in documents:
        for p in doc["passages"]:
            if p["endedBy"].startswith("signature:"):
                terminated[p["endedBy"][len("signature:") :]] += 1
    return dict(
        values=list(values),
        source=source,
        matchedLines=matched,
        terminatedComments=terminated,
    )


def import_plan_data(plan):
    return {
        **{k: v for k, v in plan.items() if k != "warnings"},
        "_warnings": list(plan.get("warnings", [])),
        "documents": [
            {
                **{
                    k: v
                    for k, v in d.items()
                    if k not in ("raw", "passages", "lines")
                },
                "comments": [
                    dict(
                        line=p["line"],
                        extent=[p["line"], p["end"]],
                        endedBy=p["endedBy"],
                        suspectReplyLines=p["suspect"],
                    )
                    for p in d["passages"]
                ],
            }
            for d in plan["documents"]
        ],
    }


def apply_import(store, context, plan, created):
    """Caller holds the lock and transaction; created paths are rollback-owned.
    Each document's text goes to `doc_texts`; a folder from elsewhere is
    copied into the topic folder (a folder imported in place keeps its
    files), so the file at each document's path matches `disk_sha256`."""
    from expnote.db import now_iso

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
        sha = store_text(store, raw)
        if not path.exists():
            track_dirs(path)
            ctx = WriteContext.for_project(context)
            _apply_one(
                ctx,
                _change(ctx, path, raw, before=None, before_known=True),
                command=_audit_name("discuss import"),
                authorization=None,
                no_quiet=True,
                on_written=lambda p=path, s=sha: created.append((p, s)),
            )
        author = entry["author"]
        doc = dict(
            doc_id=store.allocate_doc_id(),
            topic_id=topic,
            doc_kind=entry["kind"],
            slug=author["slug"],
            title=author["title"],
            file_key=file_key(context.resolved, path),
            seq=entry["seq"],
            sub_seq=entry["sub_seq"],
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
            reserved = store.reserve_annotation("doc", doc["doc_id"])
            anchor = passage["anchor"]
            anchor["source"].update(path=doc["file_key"], versionSeq=1, sha256=sha)
            at = now_iso()
            ann = dict(
                number=reserved["number"],
                id=reserved["id"],
                scope_kind=reserved["scope_kind"],
                scope_id=reserved["scope_id"],
                local_no=reserved["local_no"],
                topic_id=topic,
                doc_id=doc["doc_id"],
                version_seq=1,
                version_sha256=sha,
                kind="comment",
                origin="import",
                attribution="marked",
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


def project_feedback_markdown(store) -> bytes:
    """`<root>/_expnote/FEEDBACK.md`: one section per topic (topic id order)."""
    parts = [
        "# Feedback\n\n",
        "Generated by expnote from the discussion store; do not edit by hand.\n\n",
    ]
    for topic in sorted(t["topic_id"] for t in store.rows("discussion_topics")):
        parts.append(feedback_markdown(store, topic, level=2).decode("utf-8"))
    return "".join(parts).encode("utf-8")


def feedback_markdown(store, topic_id, *, level=1) -> bytes:
    """One topic's feedback; `level` is the heading level of its title."""
    from expnote.research import discuss_turn

    store.get("discussion_topics", topic_id)
    mark = "#" * level
    parts = [f"{mark} Feedback: {topic_id}\n\n"]
    topic_briefs = discuss_turn.briefs(store, topic_id)
    if topic_briefs:
        parts.append(f"{mark}# Briefs (latest first)\n\n")
    for brief in topic_briefs:
        parts.append(
            f"{mark}## {brief['id']} · {brief['at']} · {brief['model'] or 'agent'}"
            + (f" · round {brief['round']}" if brief["round"] else "")
            + "\n\n"
            + brief["body"]
            + "\n\n"
        )
        if brief["documents"]:
            parts.append(
                "New documents: "
                + ", ".join(
                    f"{d['label']} {d['title']} ({d['path']})"
                    for d in brief["documents"]
                )
                + "\n\n"
            )
        if brief["openDecisions"] or brief["toConfirm"]:
            parts.append(
                "Needs you at the time: "
                + ", ".join(
                    [
                        f"{d['id']} {d['question']}"
                        + (" (waiting for the agent)"
                           if d.get("turn") == "waiting-for-agent" else "")
                        for d in brief["openDecisions"]
                    ]
                    + ([f"{len(brief['toConfirm'])} item(s) to confirm"]
                       if brief["toConfirm"] else [])
                )
                + "\n\n"
            )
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
        attribution = (
            f"; attribution: {ann['attribution']}" if ann.get("attribution") else ""
        )
        handled = (
            f"; marked handled by the user on {ann['handled_at'][:10]}"
            if ann.get("handled_at")
            else ""
        )
        fields = annotation_address_fields(ann)
        parts.append(
            f"{mark}# {fields['address']}\n\nOrigin: {ann['origin']}{attribution}; "
            f"author_type: {ann['author_type']}; status: {ann['status']}{handled}\n"
            f"Address: {fields['address']} · id: {ann['id']}\n\n"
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
                    f"{mark}## Reply {reply['reply_id']} ({reply['author_type']})\n\n"
                    + reply["body"]
                    + "\n\n"
                )
    return "".join(parts).encode("utf-8")


def sync_feedback_export(context, store, topic_id=None, *, force=False):
    """Write `<root>/_expnote/FEEDBACK.md` (every topic; `topic_id` is unused)."""
    from expnote.research.writeback import plan_owned_file

    del topic_id
    ctx = WriteContext.for_project(context)
    target = (
        document_dir(context.resolved, context.profile, "discuss")
        / "_expnote/FEEDBACK.md"
    )
    data = project_feedback_markdown(store)
    key = "feedback_export_sha256"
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
                command=_audit_name("discuss feedback-export"),
                authorization=None,
                no_quiet=True,
            )
        store.meta_set(key, digest(data))


def export_topic(context, *, topic_id, **options):
    """Export the topic folder with its original relative document paths."""
    return export_round(context, round_id=topic_id, **options)


def map_diagnostics(nodes, edges, *, topic_id=None):
    """Pure, full-topic connectivity diagnostics using already derived states."""
    by_id = {n["node_id"]: n for n in nodes}
    ordered = sorted(by_id, key=_natural_id)
    active = {
        ident for ident in ordered
        if by_id[ident].get("main_line") == 1
        and by_id[ident].get("status") not in {"rejected", "parked", "superseded"}
    }
    neighbors = {ident: set() for ident in ordered if ident in active}
    for edge in edges:
        src, dst = edge["src"], edge["dst"]
        if (edge.get("removed_round") is None and src != dst
                and src in active and dst in active):
            neighbors[src].add(dst)
            neighbors[dst].add(src)
    pending = [ident for ident in ordered if ident in active and (
        by_id[ident].get("missing_upstream") or by_id[ident].get("missing_downstream")
    )]
    unlinked = [ident for ident in ordered if len(active) > 1
                and ident in active and not neighbors[ident] and ident not in pending]
    components = []
    unseen = set(active)
    for ident in ordered:
        if ident not in unseen:
            continue
        todo, component = [ident], set()
        while todo:
            current = todo.pop()
            if current in component:
                continue
            component.add(current)
            todo.extend(neighbors[current] - component)
        unseen -= component
        components.append(sorted(component, key=_natural_id))
    component_of = {ident: i for i, group in enumerate(components) for ident in group}
    warnings, reminders = [], []

    def notice(code, ids, message, remediation):
        return dict(code=code, topic=topic_id, nodeIds=ids,
                    message=message, remediation=remediation)

    if unlinked:
        warnings.append(notice(
            "MAP_UNLINKED_NODES", unlinked,
            "Active main-line nodes have no active main-line connections: "
            + ", ".join(unlinked),
            "Link these nodes, or declare missing_upstream / missing_downstream.",
        ))
    connected = [c for c in components if not (len(c) == 1 and c[0] in pending)]
    if len(connected) >= 2:
        warnings.append(notice(
            "MAP_DISCONNECTED_COMPONENTS",
            sorted((ident for c in connected for ident in c), key=_natural_id),
            f"Active main line has {len(connected)} disconnected components.",
            "Connect the separate main-line components with explicit map edges.",
        ))
    if pending:
        reminders.append(notice(
            "MAP_PENDING_LINKS", pending,
            "Declared missing main-line connections: " + ", ".join(pending),
            "Resolve the declared gaps, then explicitly clear their missing fields.",
        ))
    return dict(
        scope="topic", warnings=warnings, reminders=reminders,
        unlinked=unlinked, pending=pending, components=components,
        nodeFlags={ident: dict(
            unlinked=ident in unlinked, pending=ident in pending,
            missingUpstream=bool(by_id[ident].get("missing_upstream")),
            missingDownstream=bool(by_id[ident].get("missing_downstream")),
            component=component_of.get(ident), activeMainLine=ident in active,
        ) for ident in ordered},
    )


def with_map_diagnostics(store, context, topic, data, *, decision_rows=None):
    """Attach current diagnostics to output only; never persist them in records."""
    diagnostics = map_read(
        store, context, topic, decision_rows=decision_rows
    )["diagnostics"]
    data["diagnostics"] = diagnostics
    warnings = data.setdefault("_warnings", [])
    seen = {(w["code"], w.get("topic")) for w in warnings}
    for warning in diagnostics["warnings"]:
        if (warning["code"], warning.get("topic")) not in seen:
            warnings.append(warning)
    return data


def map_read(store, context, topic_id, *, since_round=None, decision_rows=None):
    """Read the map, deriving display states from current decisions and edges."""
    from expnote.research.decision_store import read_store

    store.get("discussion_topics", topic_id)
    if decision_rows is None:
        with read_store(context.entry.id) as decisions:
            decision_rows = decisions.rows() if decisions else []
    rows = decision_rows
    from expnote.research.discuss_records import chain_links, resolve_target

    by_target = {
        f"decision:{d.get('scope', 'research')}:{d['number']}": d for d in rows
    }
    forward = chain_links(store)[0]
    # A link to a ruling follows its reinstatement or user correction.
    decisions = {
        (d.get("scope", "research"), d["number"]): by_target.get(
            resolve_target(store, target, forward), d
        )
        for target, d in by_target.items()
    }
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
        "diagnostics": map_diagnostics(nodes.values(), edges, topic_id=topic_id),
        "nodes": [
            n
            for n in sorted(nodes.values(), key=lambda n: _natural_id(n["node_id"]))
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
    subject_aliases=None,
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
                item = dict(seq=int(value["seq"]), section=value.get("section"))
                if value.get("sub_seq"):
                    item["sub_seq"] = int(value["sub_seq"])
                out.append(item)
            else:
                match = re.fullmatch(r"(\d+)(?:-(\d+))?(?:\s*§\s*(.+))?", value)
                if not match:
                    raise conflict(f"invalid map evidence: {value}")
                item = dict(seq=int(match[1]), section=match[3])
                if match[2]:
                    item["sub_seq"] = int(match[2])
                out.append(item)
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
                    missing_upstream="",
                    missing_downstream="",
                )
            unknown = set(value) - {
                "ref",
                "id",
                "kind",
                "statement",
                "own_status",
                "main",
                "parent",
                "evidence",
                "subject",
                "date",
                "needs_next",
                "missing_upstream",
                "missing_downstream",
                "links",
                "decision",
            }
            if unknown:
                raise ResearchError(
                    "USAGE_BAD_OPTION",
                    f"unknown map node keys {sorted(unknown)}",
                    exit_code=2,
                )
            for key in ("missing_upstream", "missing_downstream"):
                if key in value:
                    text = value[key]
                    if text is not None and not isinstance(text, str):
                        raise ResearchError(
                            "USAGE_BAD_OPTION", f"{key} must be a string or null",
                            exit_code=2,
                        )
                    row[key] = (text or "").strip()
            for key in ("statement", "own_status", "needs_next"):
                if key in value:
                    row[key] = value[key]
            if "subject" in value:
                subject = (subject_aliases or {}).get(
                    value["subject"], value["subject"]
                )
                if subject is not None and not store.conn.execute(
                    "SELECT 1 FROM roadmap_subjects WHERE subject_id=?", (subject,)
                ).fetchone():
                    raise conflict(f"unknown roadmap subject: {value['subject']}")
                row["subject_id"] = subject
            if hasattr(value.get("date"), "isoformat"):
                value = {**value, "date": value["date"].isoformat()}
            if "date" in value:
                if value["date"] is not None and not re.fullmatch(
                    r"\d{4}-\d{2}-\d{2}", str(value["date"])
                ):
                    raise ResearchError(
                        "USAGE_BAD_OPTION", "date must be YYYY-MM-DD", exit_code=2
                    )
                row["node_date"] = value["date"]
            if "links" in value:
                row["links_json"] = json.dumps(value["links"], ensure_ascii=False)
            if "decision" in value:
                if value["decision"]:
                    store.get("user_decisions", value["decision"])
                row["decision_ref"] = value["decision"]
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


MAP_CLASS = {
    "ruled": "settled",
    "supported": "established",
    "unconfirmed": "in_progress",
    "open": "open",
    "parked": "open",
    "rejected": "rejected",
    "superseded": "rejected",
}


def _natural_id(ident):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", str(ident))]


def mermaid_text(map_data):
    """Main-line nodes; rejected and superseded nodes are drawn dashed."""
    from expnote.research.discuss_records import CLASS_DEFS, _label

    nodes = {n["node_id"]: n for n in map_data["nodes"] if n["main_line"]}
    lines = ["graph LR"]
    for ident in sorted(nodes, key=_natural_id):
        n = nodes[ident]
        cls = MAP_CLASS.get(n.get("status", n.get("own_status")), "open")
        lines.append(f'    {ident}["{_label(n["statement"], 90)}"]:::{cls}')
    for e in sorted(
        map_data["edges"],
        key=lambda e: (_natural_id(e["src"]), e["rel"], _natural_id(e["dst"])),
    ):
        if e["removed_round"] is None and e["src"] in nodes and e["dst"] in nodes:
            lines.append(f"    {e['src']} -->|{e['rel']}| {e['dst']}")
    lines += list(CLASS_DEFS)
    diagnostics = map_data.get("diagnostics") or map_diagnostics(
        map_data["nodes"], map_data["edges"]
    )
    for notice in diagnostics["warnings"] + diagnostics["reminders"]:
        ids = sorted(notice["nodeIds"], key=_natural_id)
        lines.append(f"    %% {notice['code']}: {len(ids)} " + ", ".join(ids))
    return "\n".join(lines) + "\n"


def topic_map_lines(context, store, topic_id):
    """A topic's main-line map for ROADMAP.md: nodes, edges and its mermaid.

    The rulings in force are in CONSENSUS.md; this is the rest of what each
    topic's main line holds.
    """
    data = map_read(store, context, topic_id)

    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        f"### {topic_id}",
        "",
        "| id | kind | status | statement | evidence | round | "
        "Missing upstream | Missing downstream |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for n in sorted(data["nodes"], key=lambda n: _natural_id(n["node_id"])):
        evidence_text = ", ".join(
            f"{seq_label(e)} \u00a7{e['section']}" if e.get("section") else seq_label(e)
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
                    n.get("missing_upstream", ""),
                    n.get("missing_downstream", ""),
                )
            )
            + " |"
        )
    edges = [
        f"- {e['src']} {e['rel']} {e['dst']}"
        for e in sorted(
            data["edges"], key=lambda e: (_natural_id(e["src"]), _natural_id(e["dst"]))
        )
        if e["removed_round"] is None
    ]
    if edges:
        lines += ["", *edges]
    for notice in data["diagnostics"]["warnings"] + data["diagnostics"]["reminders"]:
        lines += ["", f"{notice['code']}: {notice['message']}"]
    lines += ["", "```mermaid", data["mermaid"].rstrip(), "```", ""]
    return lines


def roadmap_bytes(context, store):
    """`<root>/_expnote/ROADMAP.md`: the roadmap, then each topic's map."""
    from expnote.research import discuss_records as records

    text = records.roadmap_markdown(records.roadmap_read(context, store))
    topics = sorted(t["topic_id"] for t in store.rows("discussion_topics"))
    if not topics:
        return text
    lines = ["## Topic maps", ""]
    for topic in topics:
        lines += topic_map_lines(context, store, topic)
    return text + "\n".join(lines).encode("utf-8")


# Files earlier versions generated inside each topic folder (`<topic>/_expnote/`),
# with the first line each began with. Everything generated now lives in the
# root's `_expnote/`; the next export removes these when they are expnote's own.
LEGACY_TOPIC_EXPORTS = {
    "FEEDBACK.md": ("# Feedback: {topic}", "feedback_export_sha256:{topic}"),
    "MAINLINE.md": ("# Main line: {topic}", "mainline_export_sha256:{topic}"),
    "CONSENSUS.md": ("# Consensus record: {topic}", "consensus_export_sha256:{topic}"),
    "DECISIONS.md": ("# Decisions: {topic}", "decisions_export_sha256:{topic}"),
}


def legacy_topic_exports(context, store):
    """(path, meta key) of generated files left in topic folders by older versions.

    A file counts when it has one of the four names and either begins with the
    title expnote wrote for that topic or still has the digest expnote
    recorded when it wrote it. Anything else is left alone.
    """
    root = document_dir(context.resolved, context.profile, "discuss")
    found = []
    for topic in store.rows("discussion_topics"):
        folder = root / topic["folder_rel"] / "_expnote"
        if not folder.is_dir():
            continue
        for name, (title, key) in LEGACY_TOPIC_EXPORTS.items():
            path = folder / name
            if not path.is_file():
                continue
            raw = path.read_bytes()
            first = raw.decode("utf-8", "replace").split("\n", 1)[0].rstrip()
            meta_key = key.format(topic=topic["topic_id"])
            if first == title.format(topic=topic["topic_id"]) or (
                store.meta_get(meta_key) == digest(raw)
            ):
                found.append((path, meta_key))
    return found


def remove_legacy_topic_exports(context, store):
    """Delete the legacy topic-level generated files and empty `_expnote/` dirs."""
    from expnote.research.writeback import delete_paths, remove_empty_directory

    found = legacy_topic_exports(context, store)
    if not found:
        return []
    ctx = WriteContext.for_project(context)
    removed = delete_paths(
        ctx, [path for path, _ in found], command=_audit_name("discuss export-cleanup")
    )
    with store.transaction():
        for _path, key in found:
            store.conn.execute("DELETE FROM meta WHERE key=?", (key,))
    for folder in sorted({path.parent for path, _ in found}):
        if folder.is_dir() and not any(folder.iterdir()):
            remove_empty_directory(ctx, folder)
    return removed


def _sync_owned(context, store, target, data, key, kind, *, force=False):
    from expnote.research.writeback import plan_owned_file

    ctx = WriteContext.for_project(context)
    with write_lock(ctx), store.transaction():
        change = plan_owned_file(ctx, target, data, kind)
        if (
            change
            and change.before_sha256
            and not force
            and change.before_sha256 != store.meta_get(key)
        ):
            raise ResearchError(
                "EXPORT_DIVERGED",
                f"{target} changed outside expnote",
                exit_code=5,
                remediation="expnote discuss export-store --apply --force",
            )
        if change:
            target.parent.mkdir(parents=True, exist_ok=True)
            _apply_one(
                ctx,
                change,
                command=_audit_name(f"discuss {kind}"),
                authorization=None,
                no_quiet=True,
            )
        store.meta_set(key, digest(data))


def _rulings_backup(context, store=None):
    """Discussion rulings and their events, in the decision-export format.

    With an external root they are not in the vault's decision export; this
    file in the root keeps a machine-readable copy next to `CONSENSUS.md`.
    Each ruling line also carries the discussion review: `reviewState` (the
    state `discuss rulings` shows), `needsReview` and `adds`. The `review`
    key is the decision store's own column (an execution decision's review
    date), always empty for a ruling.
    """
    import json

    from expnote.research.decision_export import export_bytes, is_discussion_ruling
    from expnote.research.decision_store import read_store

    with read_store(context.entry.id) as decisions:
        if decisions is None:
            return export_bytes([], [])
        rows = [r for r in decisions.rows() if is_discussion_ruling(r)]
        numbers = {r["number"] for r in rows}
        events = [e for e in decisions.events() if e["number"] in numbers]
    data = export_bytes(rows, events)
    if store is None:
        return data
    from expnote.research.discuss_records import ruling_rows

    states = {
        r["number"]: r
        for r in ruling_rows(context, store, None, include_all=True, project=True)
    }
    lines = []
    for line in data.decode("utf-8").splitlines():
        record = json.loads(line)
        ruling = states.get(record.get("number"))
        if record.get("kind") == "decision" and ruling is not None:
            record.update(
                reviewState=ruling["review"],
                needsReview=ruling["needsReview"],
                adds=ruling["adds"],
            )
        lines.append(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return "".join(lines).encode("utf-8")


def _main_decisions_backup(store):
    """Main decisions and their ordered members, one JSON line each."""
    from expnote.research.main_decisions import backup_bytes

    return backup_bytes(store)


def sync_records_export(context, store, *, force=False):
    """Regenerate the project's generated record files, all in `<root>/_expnote/`.

    `ROADMAP.md` (lanes, then each topic's map), `CONSENSUS.md`,
    `DECISIONS.md`, `GLOSSARY.md` (once a term exists), `FEEDBACK.md` (one
    section per topic), and with an
    external root the `.jsonl` store backups. Nothing is generated inside a
    topic folder; files older versions generated there are removed
    (`remove_legacy_topic_exports`). Returns warnings for files that could not
    be written.

    Once the project is adopted, the records those files hold are the archive
    (3.15): `ROADMAP.md`, `CONSENSUS.md`, `DECISIONS.md` and
    `main-decisions.jsonl` stop being regenerated, so a new topic or record
    never rewrites them (5.6). The feedback, glossary and diagram exports stay
    live.
    """
    from expnote.research import discuss_records as records

    root = document_dir(context.resolved, context.profile, "discuss")
    warnings = []
    outputs = []
    adopted = methodology_adopted(store)
    if not adopted and (
        store.rows("discussion_topics") or store.rows("roadmap_subjects")
    ):
        outputs += [
            (
                root / "_expnote" / "ROADMAP.md",
                lambda: roadmap_bytes(context, store),
                "roadmap_export_sha256",
                "roadmap-export",
            ),
            (
                root / "_expnote" / "CONSENSUS.md",
                lambda: records.consensus_markdown(context, store, None),
                "consensus_export_sha256:",
                "consensus-export",
            ),
            (
                root / "_expnote" / "DECISIONS.md",
                lambda: records.decisions_markdown(store, None),
                "decisions_export_sha256:",
                "decisions-export",
            ),
        ]
    if store.rows("discussion_topics"):
        outputs.append(
            (
                root / "_expnote" / "FEEDBACK.md",
                lambda: project_feedback_markdown(store),
                "feedback_export_sha256",
                "discussion-feedback",
            )
        )
    if store.rows("glossary_terms") or store.meta_get("glossary_export_sha256"):
        from expnote.research.glossary import glossary_markdown

        outputs.append(
            (
                root / "_expnote" / "GLOSSARY.md",
                lambda: glossary_markdown(store),
                "glossary_export_sha256",
                "glossary-export",
            )
        )
    if diagram_list(store) or store.meta_get("diagrams_export_sha256"):
        outputs.append(
            (
                root / "_expnote" / "DIAGRAMS.md",
                lambda: diagrams_markdown(store).encode("utf-8"),
                "diagrams_export_sha256",
                "diagrams-export",
            )
        )
    if getattr(context.resolved, "discussions_dir", None) and (
        store.rows("discussion_topics")
    ):
        outputs.append(
            (
                root / "_expnote" / "rulings.jsonl",
                lambda: _rulings_backup(context, store),
                "rulings_export_sha256",
                "rulings-export",
            )
        )
        if not adopted:
            outputs.append(
                (
                    root / "_expnote" / "main-decisions.jsonl",
                    lambda: _main_decisions_backup(store),
                    "main_decisions_export_sha256",
                    "main-decisions-export",
                )
            )
    for target, build, key, kind in outputs:
        try:
            _sync_owned(context, store, target, build(), key, kind, force=force)
        except (ResearchError, OSError) as error:
            warnings.append({"code": "EXPORT_FAILED", "message": str(error)})
    try:
        remove_legacy_topic_exports(context, store)
    except (ResearchError, OSError) as error:
        warnings.append({"code": "EXPORT_FAILED", "message": str(error)})
    return warnings


def discussions_root_plan(context, store, new_root):
    """Validate a new discussions root and plan moving tracked topic folders.

    `new_root` None means the default root under the project. Returns a dict
    with the current and new root, and the folder moves that keep every
    tracked document under the root in use.
    """
    import dataclasses
    import os
    from pathlib import Path

    from expnote.research.registry import user_vault_roots
    from expnote.workspace import config_home, data_home

    resolved = context.resolved
    current = document_dir(resolved, context.profile, "discuss")
    if new_root is not None:
        target = Path(new_root).expanduser()
        if not target.is_absolute():
            raise ResearchError(
                "USAGE_BAD_OPTION",
                f"the discussions root must be an absolute path: {new_root}",
                exit_code=2,
                remediation="pass the full path, e.g. /home/me/research/discussion",
            )
        if not target.is_dir():
            raise ResearchError(
                "ADDRESS_NOT_FOUND",
                f"{target} is not an existing directory",
                exit_code=3,
                remediation="create the directory first (it may be a git working tree)",
            )
        real = target.resolve()
        forbidden = [Path(r) for r in user_vault_roots(resolved.entry)] + [
            resolved.project_dir,
            data_home(),
            config_home(),
        ]
        for root in forbidden:
            root_real = Path(os.path.realpath(root))
            if real.is_relative_to(root_real) or root_real.is_relative_to(real):
                raise ResearchError(
                    "USAGE_PATH_INSIDE_VAULT",
                    f"{target} overlaps {root}; the discussions root must lie "
                    "outside the vault, the project and expnote's own folders",
                    exit_code=2,
                    remediation="choose a directory outside the vault, e.g. a "
                    "separate research repository",
                )
        entry = dataclasses.replace(resolved.entry, discussions_dir=str(target))
    else:
        entry = dataclasses.replace(resolved.entry, discussions_dir="")
    new_resolved = dataclasses.replace(resolved, entry=entry)
    destination = document_dir(new_resolved, context.profile, "discuss")
    moves = []
    if destination.resolve() != current.resolve():
        for topic in store.rows("discussion_topics"):
            src = current / topic["folder_rel"]
            if src.exists():
                moves.append(
                    dict(
                        topic=topic["topic_id"],
                        source=str(src),
                        destination=str(destination / topic["folder_rel"]),
                    )
                )
        for extra in ("_expnote",):
            src = current / extra
            if src.exists():
                moves.append(
                    dict(
                        topic=None,
                        source=str(src),
                        destination=str(destination / extra),
                    )
                )
        new_context = dataclasses.replace(context, resolved=new_resolved)
        old_dir = annotations_export_path(context)
        new_dir = annotations_export_path(new_context)
        # The export directory, and the single file of earlier versions when
        # it has not been replaced yet.
        for old_export, new_export in (
            (old_dir, new_dir),
            (
                annotation_export.legacy_export_path(old_dir),
                annotation_export.legacy_export_path(new_dir),
            ),
        ):
            if not old_export.exists() or old_export == new_export:
                continue
            # After the folder moves, never before them: moving the export
            # first creates the destination `_expnote/` directory, and the
            # later `_expnote` folder move would then nest inside it
            # (`_expnote/_expnote/`). When the export already rides along
            # inside a moved folder, move it only from where it lands to
            # where the new root wants it (or not at all, when that is the
            # same path).
            source = old_export
            for move in moves:
                folder = Path(move["source"])
                if old_export.is_relative_to(folder):
                    source = Path(move["destination"]) / old_export.relative_to(folder)
                    break
            if source != new_export:
                moves.append(
                    dict(topic=None, source=str(source), destination=str(new_export))
                )
    for move in moves:
        if Path(move["destination"]).exists():
            raise ResearchError(
                "CONFLICT",
                f"{move['destination']} already exists; nothing is overwritten",
                exit_code=5,
                remediation="move or remove it by hand, or import that folder "
                "in place after switching the root",
            )
    return dict(
        current=str(current),
        new=str(destination),
        external=new_root is not None,
        moves=moves,
        entry=entry,
        resolved=new_resolved,
    )


def apply_discussions_root(context, store, plan):
    """Move topic folders, re-key tracked documents and save the setting.

    Caller holds the write lock and the store transaction. Moves already done
    are undone if a later step fails.
    """
    import shutil
    from pathlib import Path

    from expnote.research.registry import load_registry, save_registry

    done = []
    try:
        for move in plan["moves"]:
            Path(move["destination"]).parent.mkdir(parents=True, exist_ok=True)
            source, destination = Path(move["source"]), Path(move["destination"])
            if source.is_dir() and destination.is_dir() and destination != source:
                # A directory destination already created (for example
                # `_expnote/` by an annotations export that landed there
                # first) must be merged into, never nested into:
                # `shutil.move` onto an existing directory would create
                # `_expnote/_expnote/`.
                for child in sorted(source.iterdir(), key=lambda p: p.name):
                    target = destination / child.name
                    if target.exists():
                        raise ResearchError(
                            "CONFLICT",
                            f"{target} already exists; nothing is overwritten",
                            exit_code=5,
                        )
                    sub = dict(
                        topic=move.get("topic"),
                        source=str(child),
                        destination=str(target),
                    )
                    shutil.move(str(child), str(target))
                    done.append(sub)
                source.rmdir()
                continue
            shutil.move(move["source"], move["destination"])
            done.append(move)
        for doc in store.rows("discussion_docs"):
            if _is_overview_doc(doc):
                # Overview docs keep their vault paths; a discussions root
                # move never re-keys them.
                continue
            old_path = file_path(context.resolved, doc["file_key"])
            new_path = None
            for move in plan["moves"]:
                source = Path(move["source"])
                if old_path.is_relative_to(source):
                    new_path = Path(move["destination"]) / old_path.relative_to(
                        source
                    )
            if new_path is None:
                continue
            store.conn.execute(
                "UPDATE discussion_docs SET file_key=?, version=version+1 "
                "WHERE doc_id=?",
                (file_key(plan["resolved"], new_path), doc["doc_id"]),
            )
        store.event(
            "settings",
            "discussions_dir",
            "set",
            {"root": plan["current"]},
            {"root": plan["new"], "moves": plan["moves"]},
        )
        registry = load_registry()
        registry.projects[plan["entry"].id] = plan["entry"]
        save_registry(registry)
    except BaseException:
        for move in reversed(done):
            Path(move["source"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(move["destination"], move["source"])
        raise
    return {k: v for k, v in plan.items() if k not in ("entry", "resolved")}


SETTLED_FOLDER = "discussions-settled"
_LINK = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)\)")


def _vault_safe(text):
    """Links that mean nothing in the vault become plain text references."""

    def plain(match):
        label, target = match[1], match[2]
        if re.match(r"(?i)^(https?:|mailto:|#)", target):
            return match[0]
        return f"{label} (`{target.replace('@discuss/', '')}`)"

    text = _LINK.sub(plain, text)
    return text.replace("@discuss/", "")


def methodology_adopted(store):
    """Whether the project is adopted into the new model (10.3)."""
    from expnote.research import methodology_adopt as adopt

    return adopt.adopted(store)


def promote_plan(context, store, topic, round_no):
    """What `discuss promote` copies into the vault for a closed round."""
    from expnote.research import discuss_records as records

    store.get("discussion_topics", topic)
    round_row = next(
        (
            r
            for r in store.rows("discussion_rounds")
            if r["topic_id"] == topic and r["round_no"] == round_no
        ),
        None,
    )
    if round_row is None:
        raise ResearchError(
            "ADDRESS_NOT_FOUND",
            f"topic {topic} has no round {round_no}",
            exit_code=3,
            remediation="expnote discuss round list shows the rounds",
        )
    if round_row["status"] != "closed":
        raise ResearchError(
            "CONFLICT",
            f"round {round_no} of {topic} is open; only a closed round's summary "
            "can be promoted",
            exit_code=5,
            remediation="the user closes the round first (Web UI or their words)",
        )
    summary = next(
        (
            d
            for d in store.rows("discussion_docs")
            if d["topic_id"] == topic
            and d["round_no"] == round_no
            and d["doc_kind"] == "summary"
        ),
        None,
    )
    if summary is None:
        raise ResearchError(
            "ADDRESS_NOT_FOUND",
            f"round {round_no} of {topic} has no summary to promote",
            exit_code=3,
            remediation="only a documents round with a summary can be promoted",
        )
    root = document_dir(context.resolved, context.profile, "discuss")
    target_dir = context.resolved.project_dir / SETTLED_FOLDER
    version = next(
        v
        for v in store.rows("doc_versions")
        if v["doc_id"] == summary["doc_id"]
        and v["version_seq"] == summary["current_version_seq"]
    )
    source = file_path(context.resolved, summary["file_key"])
    rel = (
        source.relative_to(root).as_posix()
        if source.is_relative_to(root)
        else summary["file_key"]
    )
    today = _now_date()

    def header(label, detail):
        return (
            f"> Copy promoted by the user from the expnote discussions root: "
            f"`{label}` ({detail}). The working original stays there; this copy "
            "is not updated.\n\n"
        )

    copies = [
        dict(
            target=target_dir / topic / source.name,
            source=rel,
            data=(
                header(
                    rel,
                    f"version {summary['current_version_seq']} of "
                    f"{version['created_at'][:10]}, round {round_no}, promoted "
                    f"{today}",
                )
                + _vault_safe(
                    doc_text(store, summary["current_sha256"], context.entry.id)
                )
            ).encode("utf-8"),
        )
    ]
    record_builders = (
        {}
        if methodology_adopted(store)
        else {
            "ROADMAP.md": lambda: roadmap_bytes(context, store),
            "CONSENSUS.md": lambda: records.consensus_markdown(context, store, None),
            "DECISIONS.md": lambda: records.decisions_markdown(store, None),
        }
    )
    if methodology_adopted(store):
        # 11.4: from C11 the methodology store itself is promoted, rendered
        # the same way the export bundle renders it.
        from expnote.research import methodology_export

        copies.append(
            dict(
                target=target_dir / "METHODOLOGY.md",
                source="METHODOLOGY.md",
                data=(
                    header(
                        "METHODOLOGY.md",
                        "rendered from the methodology store; "
                        f"generated {today}",
                    )
                    + _vault_safe(methodology_export.render_methodology(store))
                ).encode("utf-8"),
            )
        )
    for name, build in record_builders.items():
        copies.append(
            dict(
                target=target_dir / name,
                source=f"_expnote/{name}",
                data=(
                    header(f"_expnote/{name}", f"generated {today}")
                    + _vault_safe(build().decode("utf-8"))
                ).encode("utf-8"),
            )
        )
    for copy in copies:
        key = f"promote_sha256:{copy['target']}"
        if copy["target"].exists():
            recorded = store.meta_get(key)
            current = digest(copy["target"].read_bytes())
            if recorded != current:
                raise ResearchError(
                    "EXPORT_DIVERGED",
                    f"{copy['target']} was changed in the vault after it was "
                    "promoted (or not written by promotion); nothing is overwritten",
                    exit_code=5,
                    remediation="rename or move that vault file, then promote again",
                )
    return dict(topic=topic, round=round_no, folder=str(target_dir), copies=copies)


def _now_date():
    from expnote.db import now_iso

    return now_iso()[:10]


def promote_view(plan):
    return dict(
        topic=plan["topic"],
        round=plan["round"],
        folder=plan["folder"],
        files=[
            dict(target=str(c["target"]), source=c["source"], bytes=len(c["data"]))
            for c in plan["copies"]
        ],
    )


def apply_promote(context, store, plan, actor):
    """Write the planned copies into the vault (caller holds the transaction)."""
    from expnote.research.writeback import plan_owned_file

    ctx = WriteContext.for_project(context, actor=actor)
    written = []
    for copy in plan["copies"]:
        change = plan_owned_file(ctx, copy["target"], copy["data"], "promotion")
        if change is not None:
            copy["target"].parent.mkdir(parents=True, exist_ok=True)
            _apply_one(
                ctx,
                change,
                command="discuss promote",
                authorization=None,
                no_quiet=True,
            )
            written.append(str(copy["target"]))
        store.meta_set(f"promote_sha256:{copy['target']}", digest(copy["data"]))
    store.event(
        "promotion",
        f"{plan['topic']}#{plan['round']}",
        "promote",
        None,
        {"files": [str(c["target"]) for c in plan["copies"]]},
        actor=actor,
    )
    return {**promote_view(plan), "written": written, "applied": True}
