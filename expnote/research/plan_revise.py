"""`plan revise`: a new version of an approved PLAN's text, and the version history.

A proposal is stored beside the page: the approved text stays in force, and on the
page, until the user approves the proposal's decision. Two kinds:

- `text`: nothing downstream moves (`lifecycle.revision` and `.approval` stay);
- `contract`: an impact list says what happens to the stages, evidence and result."""

from __future__ import annotations

import json
import sqlite3

from expnote.research import entities, lifecycle
from expnote.research.decision_store import RESEARCH, decision_id, store_path
from expnote.research.decisions import parse_decision_ref
from expnote.research.errors import ResearchError
from expnote.research.model import reparse
from expnote.research.plan_diff import (
    DETECTED_NONE,
    changed_lines,
    cites,
    flagged,
    known_ids,
    plan_diff,
    unified,
)
from expnote.research.plan_ids import page_id
from expnote.research.textkit import fold, normalize_text
from expnote.research.workflow import (
    NEEDS_REVISE,
    base_approval,
    digest,
    identity,
    note_raw,
    pending_submissions,
    revision_kind,
    revision_text,
    submission_digest,
    submission_write,
)

COMMAND = "plan revise"
# What the tool writes into a proposal; nobody may pass it off as a judgement.
SUGGESTED = "suggested by expnote, not judged"
FROZEN = {"frozen", "running", "done"}
REVISABLE = ("approved", "running", "read-out", "confirmed")


def _refuse(code, message, remediation=None, *, exit_code=1, **details):
    return ResearchError(
        code, message, exit_code=exit_code, remediation=remediation,
        details=details or None,
    )  # fmt: skip


# ---- what a plan has, and what a revision would do to it -------------------------


def approved_body(view, page) -> str:
    """The body of the text in force (the page's own text when no version is stored)."""
    revision = lifecycle.state_of(view, page).get("revision")
    text = (
        revision_text(view.project_id, revision)
        if revision
        else note_raw(view.project_id, page).decode("utf-8-sig")
    )
    return reparse(page, normalize_text(text)).body


def downstream(view, page) -> dict:
    """The stages, evidence and result that were made under the approved plan:
    `{exec: {id: note}, running: set, evidence: {id: note}, result: [note]}`."""
    flow = lifecycle.flow_of(view, page)
    members = lifecycle.inventory(view, page)
    notes = {
        identity(view.project_id, note): note
        for note in entities.lifecycle_members(view, page)
    }
    stages, evidence = {}, {}
    running = lifecycle._running_stages(flow, members)
    if flow:
        bound = {*flow["checklist"], *flow["carry"]}
        for ident, state in members.items():
            note = notes[ident]
            if note.type == "exec-plan" and (
                ident in bound
                or (
                    state.get("execApproval") == flow["approval"]
                    and note.get("status") in FROZEN
                )
            ):
                stages[ident] = note
        evidence = {ident: notes.get(ident) for ident in flow["evidence"]}
    else:
        for ident, note in notes.items():
            if note.type == "exec-plan" and note.get("status") in FROZEN:
                stages[ident] = note
            if note.type == "evidence":
                evidence[ident] = note
    return {
        "exec": stages,
        "running": running,
        "evidence": evidence,
        "result": lifecycle._final_results(view, page),
    }


def _page_text(view, note) -> str:
    """The text of a page, with that of its appendix."""
    if note is None:
        return ""
    appendix = view.snapshot.note(note.link_field("appendix") or "")
    return note.body + ("\n" + appendix.body if appendix else "")


def _stage_names(stages) -> set[str]:
    return {ident.rsplit("-", 1)[-1] for ident in stages}


def suggest_impact(view, page, below, changed, rules, deliverables=None) -> dict:
    """An impact list to start from; the user approves the one that is submitted.

    `rules`: the ids the plan defines. Evidence is reused only when it names one of them
    and none that changed; what it rests on is unknown when it names none, or when a
    change names no id, so then it goes to review. Nothing is suggested that the checks
    of `lifecycle.proposal` would refuse."""
    names = [ident for ident in rules if ident not in _stage_names(below["exec"])]
    known = changed["ids"] and not changed["unmapped"]
    evidence = {}
    for ident, note in below["evidence"].items():
        text = _page_text(view, note)
        sure = known and cites(text, names) and not cites(text, changed["ids"])
        most = lifecycle.evidence_carry(view, page, ident, deliverables)
        evidence[ident] = "review" if most == "reuse" and not sure else most
    impact = {
        "exec": {
            ident: lifecycle.stage_carry(view, page, ident)
            if note.get("status") in FROZEN
            else "history"
            for ident, note in below["exec"].items()
        },
        "running": {ident: "finish" for ident in sorted(below["running"])},
        "evidence": evidence,
    }
    if below["result"]:
        impact["result"] = "rewrite"
    if citing := _reuse_citing(view, below, impact, changed):
        impact["unaffected"] = dict.fromkeys(citing, "")  # each needs a reason
    return impact


def _reuse_citing(view, below, impact, changed) -> dict[str, list[str]]:
    """The reused pages that name a changed rule or question: `{id: [rule ids]}`."""
    out = {}
    for group in ("exec", "evidence"):
        for ident, action in (impact.get(group) or {}).items():
            if action == "reuse":
                hits = cites(_page_text(view, below[group].get(ident)), changed["ids"])
                if hits:
                    out[ident] = hits
    return out


def _claim(text, option) -> str:
    """The proposer's reason why something still holds. The tool's own sentences say
    what it detected or suggested, so they are no reason."""
    text = " ".join(str(text).split())
    if text.lower().startswith(("expnote ", SUGGESTED)):
        raise _refuse(
            "REVISION_CLAIM_AUTOMATIC",
            f"{option} repeats a sentence that expnote wrote: {text!r}",
            "say in your own words why nothing downstream changes, or list the impact",
            exit_code=2,
        )
    return text


# ---- proposing -------------------------------------------------------------------


def _page(view, plan_id):
    """The plan page, in a state that `plan revise` can revise."""
    if not view.context.entry.workflow:
        raise _refuse(
            "SPLIT_REQUIRED",
            "plan revise requires the split or the standalone (managed) layout",
            exit_code=2,
        )
    page = entities.find_plan(view, plan_id)
    status = page.get("status")
    if status == "draft":
        raise _refuse(
            "PLAN_DRAFT",
            f"{plan_id} is a draft: its text is still edited on the page",
            "edit it with `expnote methodology doc edit`; an already submitted draft "
            "is submitted again with `expnote plan submit --replace`",
        )
    if status == "closed":
        raise _refuse(
            "PLAN_CLOSED",
            f"{plan_id} is closed; reopen it before revising it",
            f"expnote plan submit {plan_id} --decision <a proposed decision> "
            '--workflow <json with "reopen": true>'
            if lifecycle.flow_of(view, page)
            else f"expnote plan reopen {plan_id} --decision <a confirmed decision>",
        )
    if status in entities.PLAN_TERMINAL:
        raise _refuse(
            "PLAN_STATE",
            f"{plan_id} is {status}: that is final, so its text cannot be revised",
            "write a new plan: expnote new plan --id <PLAN> --title <title>",
        )
    if status not in REVISABLE:
        raise _refuse("PLAN_STATE", f"{plan_id} is {status!r} and cannot be revised")
    if page.carrier != "sqlite":
        raise _refuse(
            "CARRIER_NOT_SQLITE",
            f"{plan_id} is kept as a file; plan revise writes stored pages only",
            "edit the file, then `expnote plan submit` the new version",
            exit_code=2,
        )
    return page


def _proposed_bytes(page, head: bytes, approved: str, body: str | None) -> bytes:
    from expnote.research.attachments import image_names
    from expnote.research.document_model import replace_body
    from expnote.research.edits import decode_note, frontmatter_end

    if body is None:
        return replace_body(head, approved)
    body = normalize_text(body)
    if frontmatter_end(body.split("\n")) is not None:
        raise _refuse(
            "REVISION_FRONTMATTER",
            "the file starts with a frontmatter block; plan revise changes the body "
            "only",
            "pass the text below the frontmatter; title and owner cannot be revised",
            exit_code=2,
        )
    raw = replace_body(head, body)
    known = {fold(name) for name in image_names(decode_note(head)[0])}
    known |= {fold(name) for name in image_names(approved)}
    fresh = [n for n in image_names(decode_note(raw)[0]) if fold(n) not in known]
    if fresh:
        raise _refuse(
            "REVISION_NEW_IMAGE",
            f"the revision embeds images the plan does not have: {', '.join(fresh)}",
            "a revision cannot add images yet: describe the figure in words, or put "
            "it on an evidence page",
            exit_code=2,
        )
    return raw


def _pending(view, plan_id, number, replace) -> None:
    """One pending version per plan; `--replace` updates that one."""
    for pending in pending_submissions(view, plan_id):
        name = decision_id(view.profile.decision_id_prefix, pending)
        kind = revision_kind(view.cache["proposals"].get(pending))
        if pending == number and replace and kind:
            continue
        raise _refuse(
            "REVISION_PENDING",
            f"{name} already holds a version of {plan_id} that waits for the user",
            f"update it with --replace --decision {name}, or have the user approve "
            "or reject it first"
            if kind
            else "it was made by `plan submit`: have the user approve or reject it "
            "first",
            decision=name,
        )


def _new_decision(view, page, reason, by_user) -> dict:
    from expnote.research.writes import _decisions_wording, _stem_link, written_date

    plan_id, profile = str(page.get("id")), view.profile
    number = view.snapshot.last_decision_number + 1
    record = {
        "number": number,
        "id": decision_id(profile.decision_id_prefix, number),
        "title": _decisions_wording(
            view, "revise_title", f"Revise the approved text of {plan_id}", plan_id
        ),
        "date": written_date(view),
        "status": "proposed",
        "layer": profile.decision_layers[0] if profile.decision_layers else "",
        "decided": _decisions_wording(
            view,
            "revise_decided",
            f"Replace the approved text of {plan_id} with the version proposed with "
            "this decision.",
            plan_id,
        ),
        "reason": reason,
        "options": _decisions_wording(
            view, "revise_options", "Reject: the approved text stays.", plan_id
        ),
        "lands": "",
        "plans": [plan_id],
        "targets": [_stem_link(page)],
        "supersedes": [],
        "review_by": None,
        "status_raw": "",
        "source": "gui" if by_user else "cli",
    }
    if view.snapshot.separated_decisions:
        record["scope"] = RESEARCH
    return record


def _suggestion_help(suggested) -> str:
    """How to use `details.suggestedImpact`, which is refused as it stands while the
    reasons in it are empty."""
    text = "start from details.suggestedImpact"
    if reused := suggested.get("unaffected"):
        text += (
            '; in its "unaffected", fill in the reason for each reused page: '
            f"{', '.join(reused)}"
        )
    return text


def _explained(error, changed, suggested, drift):
    """`error`, with what a reader without --json needs of its details."""
    error.lines = changed_lines(changed)
    if suggested:
        impact = json.dumps(suggested, ensure_ascii=False, indent=2)
        error.lines += ["suggested impact:", impact]
    if drift:
        error.message += f"; {drift}"
        error.args = (error.message,)
        error.details["pageDrift"] = True
    return error


def _impact_required(changed, suggested, message=None, *, by_user=False, drift=None):
    if by_user:  # the Web form, for a plan that has no impact list
        how = "say in the form why nothing downstream changes"
    elif suggested:
        how = (
            f"say what happens to them with --impact <json> "
            f"({_suggestion_help(suggested)}), or state with "
            '--unaffected "<why>" that nothing downstream changes'
        )
    else:
        how = 'state with --unaffected "<why>" that nothing downstream changes'
    error = _refuse(
        "REVISION_IMPACT_REQUIRED",
        message
        or "the revision touches a rule, table, number, comparison, name or rule "
        "section of a plan that already has frozen stages, evidence or a result",
        how,
        changed=changed,
        suggestedImpact=suggested,
    )
    return _explained(error, changed, suggested, drift)


def _record_ids(view, below, impact, reasons) -> tuple[dict, dict]:
    """The impact list and reasons by record id; evidence may be named by the id that
    its page shows."""
    shown = {}
    for group in ("exec", "evidence"):
        for ident, note in below[group].items():
            if note is not None:
                shown |= dict.fromkeys((page_id(view, note), note.stem), ident)

    def named(rows):
        out = {}
        for key, value in rows.items():
            ident = key if key in below["evidence"] else shown.get(key, key)
            if ident in out:
                raise _refuse(
                    "WORKFLOW_INVALID", f"the impact names {ident} twice", exit_code=2
                )
            out[ident] = value
        return out

    groups = {
        group: named(rows)
        for group in ("exec", "running", "evidence")
        if isinstance(rows := impact.get(group), dict)
    }
    return {**impact, **groups}, named(reasons)


def _contract_proposal(view, page, below, changed, impact, workflow, drift=None):
    """The `contract` proposal: today's impact checks, plus that every page made under
    the old version is named and a reused page citing a changed rule has a reason."""
    flow = lifecycle.flow_of(view, page)
    if workflow is not None:
        extra = workflow.keys() - {"deliverables", "impact"}
        if extra:
            raise _refuse(
                "WORKFLOW_INVALID",
                "--workflow takes deliverables and impact, not "
                + ", ".join(sorted(extra)),
                exit_code=2,
            )
        deliverables = workflow.get("deliverables")
        impact = workflow.get("impact", {}) if impact is None else impact
    else:
        deliverables = _listed(flow["deliverables"])
    impact = dict(lifecycle._object(impact or {}, "impact"))
    reasons = lifecycle._object(impact.pop("unaffected", {}), "impact.unaffected")
    impact, reasons = _record_ids(view, below, impact, reasons)
    missing = {
        group: sorted(below[group].keys() - (impact.get(group) or {}).keys())
        for group in ("exec", "evidence")
    }
    if any(missing.values()):
        suggested = suggest_impact(
            view, page, below, changed, known_ids(approved_body(view, page)),
            lifecycle._contract({"deliverables": deliverables}),
        )  # fmt: skip
        error = _refuse(
            "REVISION_IMPACT_INCOMPLETE",
            "the impact list leaves out "
            + "; ".join(f"{k}: {', '.join(v)}" for k, v in missing.items() if v),
            "name every stage and registered evidence page; "
            + _suggestion_help(suggested),
            missing=missing,
            changed=changed,
            suggestedImpact=suggested,
        )
        raise _explained(error, changed, suggested, drift)
    proposed = lifecycle.proposal(
        view, page, {"deliverables": deliverables, "impact": impact}
    )
    citing = _reuse_citing(view, below, impact, changed)
    unexplained = {
        ident: ids
        for ident, ids in citing.items()
        if not str(reasons.get(ident) or "").strip()
    }
    if unexplained:
        raise _refuse(
            "REVISION_REUSE_REASON",
            "reused pages name a changed rule or question, and no reason says why they "
            "still hold: "
            + "; ".join(f"{k} ({', '.join(v)})" for k, v in unexplained.items()),
            "fill in the reason for each reused page in impact.unaffected: "
            '{"<id>": "<why it still holds>"}, or do not reuse it',
            citing=unexplained,
        )
    reused = {
        ident
        for group in ("exec", "evidence")
        for ident, action in proposed["impact"][group].items()
        if action == "reuse"
    }
    if unknown := reasons.keys() - reused:
        raise _refuse(
            "WORKFLOW_INVALID",
            f"impact.unaffected names pages that are not reused: "
            f"{', '.join(sorted(unknown))}",
            exit_code=2,
        )
    proposed["impact"]["unaffected"] = {
        ident: lifecycle._text(why, f"impact.unaffected.{ident}")
        for ident, why in reasons.items()
    }
    for ident in proposed["carry"]:
        if proposed["impact"]["running"].get(ident) == "finish":
            proposed["carry"][ident]["continues"] = True  # new runs may still be added
    return proposed


def _web_reasons(view, below, suggested, changed) -> dict:
    """The user's own edit in the browser starts from the suggested impact: say on it
    that nobody judged the reused pages."""
    out = {}
    if changed["unmapped"]:
        reused = [k for k, action in suggested.get("exec", {}).items()
                  if action == "reuse"]  # fmt: skip
        out = dict.fromkeys(
            reused, f"{SUGGESTED}: a change names no rule, so what rests on it is open"
        )
    return out | {
        ident: f"{SUGGESTED}: the page names {', '.join(ids)}"
        for ident, ids in _reuse_citing(view, below, suggested, changed).items()
    }


def _same_change(one, other) -> bool:
    return all(one.get(k) == other.get(k) for k in ("ids", "tables", "digest"))


def _kept_workflow(view, page, below, prior, changed) -> dict | None:
    """The deliverables and impact list of the pending proposal that the user edits in
    the browser: the list is kept while the edit leaves the flagged changes alone."""
    if revision_kind(prior) != "contract" or not _same_change(
        prior["changed"], changed
    ):
        return None
    kept = {
        "deliverables": _listed(prior["deliverables"]),
        "impact": prior["impact"],
    }
    try:  # evidence may have been registered since
        _contract_proposal(view, page, below, changed, None, kept)
    except ResearchError:
        return None
    return kept


def _listed(deliverables) -> list[dict]:
    return [{"id": ident, **item} for ident, item in deliverables.items()]


def _restore(view, page, plan_id, head, approved, *, waits, reason, author):
    """The `WritePlan` that puts the approved text back on a page that differs from it.
    It writes no byte that the user has not approved, so it needs no new approval."""
    from expnote.research.document_model import replace_body
    from expnote.research.edits import decode_note
    from expnote.research.writes import WritePlan

    if waits:
        raise _refuse(
            "REVISION_PENDING",
            f"the page of {plan_id} differs from its approved text, and a proposed "
            "revision waits for the user",
            "have the user reject the proposal, then restore the page",
        )
    text = decode_note(replace_body(head, approved))[0]
    shown = reparse(page, normalize_text(head.decode("utf-8-sig"))).body
    edit = view.edit(
        page, "replace", "plan-revision", transform=lambda _text: text,
        expected_sha256=digest(head),
        change_note=f"{COMMAND}: {author} put the approved text back: {reason}",
    )  # fmt: skip
    return WritePlan(
        [edit],
        {
            "id": plan_id,
            "restored": lifecycle.state_of(view, page).get("revision"),
            "diff": unified(shown, approved, "page", "approved PLAN"),
        },
    )


def propose(
    view, plan_id, *, body=None, expected_sha256, reason, author, unaffected=None,
    impact=None, workflow=None, decision=None, replace=False, apply=False,
    suggest=False,
):  # fmt: skip
    """The `WritePlan` of a proposed revision. `suggest` (the Web editor): a flagged
    change without options takes the suggested impact instead of being refused."""
    from expnote.research.writeback import cas_mismatch

    by_user = author == "user"
    reason = (reason or "").strip()
    if not reason:
        raise _refuse("USAGE_EMPTY_TEXT", "the reason is empty", exit_code=2)
    if unaffected is not None:
        unaffected = unaffected.strip()
        if not unaffected:
            raise _refuse("USAGE_EMPTY_TEXT", "--unaffected is empty", exit_code=2)
        if impact is not None or workflow is not None:
            raise _refuse(
                "USAGE_BAD_OPTION",
                "--unaffected says that nothing downstream changes; it does not go "
                "with --impact or --workflow",
                exit_code=2,
            )
        unaffected = _claim(unaffected, "--unaffected")
    if impact is not None and workflow is not None and "impact" in workflow:
        raise _refuse(
            "USAGE_BAD_OPTION", "give the impact once: --impact or in --workflow",
            exit_code=2,
        )  # fmt: skip
    if replace and not decision:
        raise _refuse(
            "USAGE_MISSING_OPTION",
            "--replace needs --decision <the pending decision>",
            exit_code=2,
        )
    listed = impact if impact is not None else (workflow or {}).get("impact")
    if isinstance(listed, dict) and isinstance(listed.get("unaffected"), dict):
        for ident, why in listed["unaffected"].items():
            _claim(why, f"impact.unaffected.{ident}")
    page = _page(view, plan_id)
    head = note_raw(view.project_id, page)
    head_sha = digest(head)
    if (expected_sha256 or "").strip() != head_sha:
        raise cas_mismatch(page.path, str(expected_sha256), head_sha)
    number, row = _target(view, plan_id, decision)
    _pending(view, plan_id, number, replace)

    flow = lifecycle.flow_of(view, page)
    if flow is None and (impact is not None or workflow is not None):
        raise _refuse(
            "REVISION_NO_CONTRACT",
            f"{plan_id} has no approved deliverables, so there is no impact to list",
            "revise its text without --impact/--workflow, or enrol it with `expnote "
            "plan submit --workflow`",
        )
    before = approved_body(view, page)
    raw = _proposed_bytes(page, head, before, body)
    after = reparse(page, normalize_text(raw.decode("utf-8-sig"))).body
    drifted = _page_drift(view, page, before)
    if before == after and impact is None and workflow is None:
        if drifted and not by_user and _submitted(view, page):
            if unaffected is not None or (row is not None and not replace):
                raise _refuse(
                    "USAGE_BAD_OPTION",
                    f"this puts the approved text of {plan_id} back; it proposes "
                    "nothing, so --unaffected and --decision have no effect",
                    "run it again without them",
                    exit_code=2,
                )
            return _restore(
                view, page, plan_id, head, before, reason=reason, author=author,
                waits=bool(pending_submissions(view, plan_id)),
            )  # fmt: skip
        raise _refuse(
            "REVISION_EMPTY", f"the proposed text is the approved text of {plan_id}"
        )
    drift = (
        f"the page of {plan_id} differs from its approved text, so the changes listed "
        "here may include some that were made on the page earlier"
        if drifted
        else None
    )
    changed = plan_diff(before, after)
    below = downstream(view, page)
    made = bool(below["exec"] or below["running"] or below["evidence"]
                or below["result"])  # fmt: skip
    suggested = {}
    if flow and made:
        given = workflow and lifecycle._contract(
            {"deliverables": workflow.get("deliverables")}
        )
        suggested = suggest_impact(
            view, page, below, changed, known_ids(before), given or None
        )
    prior = view.cache["proposals"].get(number) or {}
    if suggest and flow and unaffected is None:
        workflow = _kept_workflow(view, page, below, prior, changed)
    contract = impact is not None or workflow is not None
    if not contract and unaffected is None and flagged(changed):
        if made and not (flow and suggest):
            raise _impact_required(changed, suggested, by_user=by_user, drift=drift)
        if flow:
            contract, impact = True, dict(suggested)
            impact["unaffected"] = _web_reasons(view, below, suggested, changed)
    if contract and workflow is not None and made:
        if impact is None and "impact" not in workflow:
            raise _impact_required(
                changed, suggested, "--workflow needs an impact", drift=drift
            )
    if contract:
        from expnote.research.methodology_plan import require_approval_link

        proposed = _contract_proposal(
            view, page, below, changed, impact, workflow, drift
        )
        proposed["revisedApproval"] = proposed["baseApproval"]
        require_approval_link(view.project_id, plan_id)
        kind = "contract"
    else:
        proposed, kind = {}, "text"
    proposed |= {
        "kind": kind,
        "reason": reason,
        "author": author,
        "changed": changed,
        "unaffected": None if contract else unaffected,  # the proposer's words only
        "detected": None if flagged(changed) else DETECTED_NONE,
        "baseRevision": lifecycle.state_of(view, page).get("revision"),
        "headSha": head_sha,
        "baseApproval": NEEDS_REVISE,
    }
    # The user's edit in the browser may drop an impact list: say so before approval.
    if suggest and (
        prior.get("impactReplaced")
        or (
            revision_kind(prior) == "contract"
            and any(
                prior.get(k) != proposed.get(k) for k in ("deliverables", "impact")
            )
        )
    ):
        proposed["impactReplaced"] = True
    record = None
    if number is None:
        record = _new_decision(view, page, reason, by_user)
        number, version = record["number"], 1
    else:
        version = row.version
    ident = decision_id(view.profile.decision_id_prefix, number)
    plan = submission_write(
        view, page, plan_id, number, version, raw, head_sha, proposed,
        apply=apply, replace=replace, decision_id=ident, record=record,
        action="plan-revise",
    )  # fmt: skip
    submission = submission_digest(plan_id, plan.data["revision"], proposed)
    diff = unified(before, after, "approved PLAN", "proposed PLAN")
    plan.store_op.summary = diff or "(the text does not change)"
    plan.data = {
        "id": plan_id,
        "decision": ident,
        "revision": plan.data["revision"],
        "submission": submission,
        "baseRevision": proposed["baseRevision"],
        "approveCommand": f"expnote decision set {ident} --status confirmed "
        f"--expected-revision {submission} "
        '--authorization "<the user\'s words>" --apply',
        "kind": kind,
        "flagged": flagged(changed),
        "changed": changed,
        "unaffected": proposed["unaffected"],
        "detected": proposed["detected"],
        "impact": proposed.get("impact"),
        "suggestedImpact": suggested or None,
        "diff": diff,
    }
    if row is not None and row.reason_text == prior.get("reason") != reason:
        plan.warnings.append(
            {
                "code": "DECISION_REASON_KEPT",
                "message": f"the text of {ident} cannot change, so it keeps the "
                "first reason; the proposal and `plan versions` show the new one",
            }
        )
    if drifted:
        plan.warnings.append(
            {
                "code": "PLAN_PAGE_DRIFT",
                "message": f"the page of {plan_id} differs from its approved text; the "
                "diff is against the approved text, and approval replaces the whole "
                "body",
            }
        )
    if _frontmatter_diff(view, page, proposed["baseRevision"], raw):
        plan.warnings.append(
            {
                "code": "PLAN_FRONTMATTER_DRIFT",
                "message": f"the frontmatter of {plan_id} differs from the approved "
                "version; approval takes it as it is on the page now",
            }
        )
    return plan


def _page_drift(view, page, before) -> bool:
    """Whether the page's own text is not the approved one (`before`)."""
    head = note_raw(view.project_id, page).decode("utf-8-sig")
    return reparse(page, normalize_text(head)).body != before


def _submitted(view, page) -> bool:
    """Whether the user approved the text in force; an imported baseline is only the
    text that the page had on the day of the migration."""
    state = lifecycle.state_of(view, page)
    return bool(state.get("revision")) and state.get("origin") == "submitted"


def _frontmatter_diff(view, page, base, raw) -> str:
    """How the frontmatter that would be approved differs from the approved one."""
    from expnote.research.edits import frontmatter_end

    if not base:
        return ""

    def block(text):
        lines = normalize_text(text).split("\n")
        end = frontmatter_end(lines)
        return "\n".join(lines[: end + 1]) if end is not None else ""

    return unified(
        block(revision_text(view.project_id, base)),
        block(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw),
        "approved frontmatter",
        "proposed frontmatter",
    )


def _target(view, plan_id, decision):
    """`(number, decision)` of `--decision`, or `(None, None)` for a new one."""
    if not decision:
        return None, None
    from expnote.research.writes import _decision

    number, row = _decision(view, decision, scope=RESEARCH)
    if row.status != "proposed" or row.source != "db":
        raise _refuse("DECISION_NOT_PROPOSED", "use a proposed decision")
    if plan_id not in row.plans:
        raise _refuse(
            "DECISION_UNRELATED", "set the decision's --plans to this PLAN explicitly"
        )
    return number, row


# ---- a pending revision ----------------------------------------------------------


def stale_reasons(view, page, proposal) -> list[str]:
    """What changed since the proposal, so that it can no longer be approved."""
    state = lifecycle.state_of(view, page)
    out = []
    if page.get("status") not in REVISABLE:
        out.append(f"the plan is {page.get('status')}")
    if state.get("revision") != proposal["baseRevision"]:
        out.append("another version of the plan was approved")
    if view.file_sha256(page.rel) != proposal["headSha"]:
        out.append("the page of the plan changed")
    if proposal["kind"] == "contract":
        flow = lifecycle.flow_of(view, page) or {}
        members = lifecycle.inventory(view, page)
        if (
            flow.get("approval") != base_approval(proposal)
            or lifecycle.inventory_fingerprint(members) != proposal["basis"]
        ):
            out.append("a stage, evidence page or result changed")
    return out


def _refresh_hint(page, plan_id, name) -> str:
    if page.get("status") not in REVISABLE:
        return "have the user reject it"
    command = f"expnote plan revise {plan_id} --replace --decision {name}"
    return f"refresh it with `{command}`"


def _find_page(view, plan_id):
    try:
        return entities.find_plan(view, plan_id)
    except ResearchError:
        return None


def _drift_findings(view, plan_id) -> list[tuple[str, str, str, str]]:
    """The stored plan pages that do not hold their approved text. An expnote from
    before `plan revise` left one when it approved a revision."""
    out = []
    if not view.context.entry.workflow:
        return out
    for page in entities.plan_pages(view):
        name = str(page.get("id"))
        if (
            (plan_id and name != plan_id)
            or page.carrier != "sqlite"
            or page.get("status") not in REVISABLE
            or not _submitted(view, page)
        ):
            continue
        try:
            drifted = _page_drift(view, page, approved_body(view, page))
        except ResearchError:  # an unreadable revision has a finding of its own
            continue
        if drifted:
            out.append(
                ("WARN", "FLOW.PLAN_PAGE_DRIFT", page.rel,
                 f"the page of {name} differs from its approved text; put the approved "
                 f"text back with `expnote plan revise {name} --expected-sha256 <the "
                 'page\'s sha256> --reason "restore the approved text" --apply` (no '
                 "--from-file), or propose the page's text as a revision")
            )  # fmt: skip
    return out


def revision_findings(view, plan_id=None) -> list[tuple[str, str, str, str]]:
    """`(level, code, where, message)` for each revision that waits for the user, and
    each page that lost its approved text."""
    out = _drift_findings(view, plan_id)
    for number, proposal in sorted(view.cache.get("proposals", {}).items()):
        if not revision_kind(proposal) or number not in view.cache["submissions"]:
            continue
        owner = view.cache["submissions"][number][0]
        if plan_id and owner != plan_id:
            continue
        if number not in pending_submissions(view, owner):
            continue
        page = _find_page(view, owner)
        if page is None:
            continue
        name = decision_id(view.profile.decision_id_prefix, number)
        out.append(
            ("INFO", "FLOW.REVISION_PENDING", page.rel,
             f"a revision of {owner} waits for the user in {name}")
        )  # fmt: skip
        if reasons := stale_reasons(view, page, proposal):
            out.append(
                ("WARN", "FLOW.REVISION_STALE", page.rel,
                 f"the revision proposed in {name} cannot be approved: "
                 f"{'; '.join(reasons)}; {_refresh_hint(page, owner, name)}")
            )  # fmt: skip
    return out


def revision_facts(view, number) -> dict | None:
    """What an approver sees of a `plan revise` proposal, next to its diff."""
    proposal = view.cache.get("proposals", {}).get(number)
    if not revision_kind(proposal):
        return None
    owner, sha = view.cache["submissions"][number]
    page = _find_page(view, owner)
    if page is None:
        return None
    decision = view.snapshot.decisions.get(number)
    waits = number in pending_submissions(view, owner)
    base = proposal["baseRevision"]
    before = (
        reparse(page, normalize_text(revision_text(view.project_id, base))).body
        if base
        else approved_body(view, page)
    )
    proposed = revision_text(view.project_id, sha)
    after = reparse(page, normalize_text(proposed)).body
    impact = proposal.get("impact")
    named = {
        ident for key in ("exec", "evidence") for ident in (impact or {}).get(key) or {}
    }
    labels = {}
    for note in entities.lifecycle_members(view, page):
        ident = identity(view.project_id, note)
        if ident in named:
            labels[ident] = page_id(view, note) or note.stem
    return {
        "revision": sha,
        # An approval names it: it covers this submission and no other.
        "submission": submission_digest(owner, sha, proposal),
        "kind": proposal["kind"],
        "reason": proposal["reason"],
        "author": proposal["author"],
        "changed": proposal["changed"],
        "flagged": flagged(proposal["changed"]),
        "unaffected": proposal.get("unaffected"),
        "detected": proposal.get("detected"),
        "impactReplaced": bool(proposal.get("impactReplaced")),
        "pageDrift": waits and _page_drift(view, page, before),
        "frontmatterDiff": _frontmatter_diff(view, page, base, proposed),
        "impact": impact,
        "labels": labels,
        "runningDetails": proposal.get("runningDetails") or {},
        "body": after,
        "deliverables": proposal.get("deliverables"),
        "stale": stale_reasons(view, page, proposal) if waits else [],
        "decisionVersion": decision.version if decision else None,
        "diff": unified(before, after, "approved PLAN", "proposed PLAN"),
    }


# ---- versions ----------------------------------------------------------------------


def plan_versions(view, plan_id) -> list[dict]:
    """The approved versions of a plan, oldest first, from the workflow history. They
    are counted apart from the page's document versions, which include drafts."""
    page = entities.find_plan(view, plan_id)
    ident = identity(view.project_id, page)
    out: list[dict] = []
    for action, state, actor, at in _events(view.project_id, ident):
        revision = state.get("revision")
        if not revision or action in ("plan-submit", "plan-revise"):
            continue
        if out and action != "plan-approve" and out[-1]["revision"] == revision:
            continue
        number = parse_decision_ref(
            state.get("fields", {}).get("approved_decision"), view.profile, lenient=True
        )
        proposal = view.cache.get("proposals", {}).get(number) or {}
        decision = view.snapshot.decisions.get(number)
        out.append(
            {
                "version": len(out) + 1,
                "revision": revision,
                "submission": state.get("submission"),
                "kind": proposal.get("kind"),
                "flagged": flagged(proposal["changed"])
                if proposal.get("changed")
                else None,
                "action": action,
                "at": at,
                "actor": actor,
                "decision": decision_id(view.profile.decision_id_prefix, number)
                if number is not None
                else None,
                "reason": proposal.get("reason")
                or (decision.reason_text if decision else None),
                "author": proposal.get("author"),
                "confirmedBy": decision.confirmed_by if decision else None,
                "confirmedOn": decision.confirmed_on if decision else None,
                "authorization": decision.authorization if decision else None,
                "current": False,
            }
        )
    if out and out[-1]["revision"] == lifecycle.state_of(view, page).get("revision"):
        out[-1]["current"] = True
    return out


def _events(project, ident) -> list[tuple]:
    path = store_path(project)
    if not path.is_file():
        return []
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT action, state, actor, at FROM workflow_events WHERE id=? "
            "ORDER BY seq",
            (ident,),
        ).fetchall()
    except sqlite3.OperationalError:  # no workflow in this store
        return []
    finally:
        conn.close()
    return [(action, json.loads(state), actor, at) for action, state, actor, at in rows]


def _version(versions, wanted, plan_id) -> dict:
    text = str(wanted).strip().lower().removeprefix("v")
    for item in versions:
        if text == str(item["version"]):
            return item
    raise _refuse(
        "VERSION_NOT_FOUND",
        f"{plan_id} has no approved version {wanted}",
        f"expnote plan versions {plan_id}",
        exit_code=3,
        known=[item["version"] for item in versions],
    )


def versions_data(view, plan_id, pair=None) -> dict:
    versions = plan_versions(view, plan_id)
    page = entities.find_plan(view, plan_id)
    proposals = view.cache.get("proposals", {})
    pending = [
        {
            "decision": decision_id(view.profile.decision_id_prefix, number),
            "revision": view.cache["submissions"][number][1],
            "submission": submission_digest(
                *view.cache["submissions"][number], proposals.get(number)
            ),
            "kind": revision_kind(proposals.get(number)),
            "author": (proposals.get(number) or {}).get("author"),
            "reason": (proposals.get(number) or {}).get("reason"),
        }
        for number in pending_submissions(view, plan_id)
    ]
    data = {"id": plan_id, "versions": versions, "pending": pending}
    if pair:
        old, new = (_version(versions, item, plan_id) for item in pair)
        before, after = (
            reparse(
                page, normalize_text(revision_text(view.project_id, v["revision"]))
            ).body
            for v in (old, new)
        )
        data["diff"] = {
            "from": old["version"],
            "to": new["version"],
            "changed": plan_diff(before, after),
            "text": unified(
                before, after, f"version {old['version']}", f"version {new['version']}"
            ),
        }
    return data


def made_under(view, note) -> dict | None:
    """The approved plan version an execution, evidence or result page was made under:
    `{plan, version, revision, current, latest, later, labelled}`. `version`: None when
    it was not recorded; `later`: `{version, change}` of each one since; `labelled`: the
    version in force when the evidence labels were committed."""
    if not view.context.entry.workflow or note is None:
        return None
    if note.type not in ("exec-plan", "evidence", "result"):
        return None
    page = view.snapshot.plan_page_of(note)
    if page is None:
        return None
    state = lifecycle.state_of(view, note)
    started = (state.get("start") or {}).get("planRevision")
    submitted = (state.get("resultSubmission") or {}).get("planRevision")
    revision = state.get("planRevision") or submitted or started
    if not revision and not (state.get("revision") and lifecycle.flow_of(view, page)):
        return None  # a draft, or a page from before plans had approved versions
    plan_id = str(page.get("id"))
    versions = plan_versions(view, plan_id)
    if not versions:
        return None
    hits = [v for v in versions if v["revision"] == revision]
    reviewed = state.get("reviewedEvidence") and state.get("reviewedPlanRevision")
    labelled = [v["version"] for v in versions if v["revision"] == reviewed]
    now = lifecycle.state_of(view, page).get("revision")
    return {
        "plan": plan_id,
        "version": hits[-1]["version"] if hits else None,
        "revision": revision,
        "current": revision == now,
        "latest": versions[-1]["version"],
        "later": [
            {"version": v["version"], "change": _change(v)}
            for v in versions[hits[-1]["version"] :]
        ]
        if hits
        else [],
        "labelled": labelled[-1] if labelled else None,
    }


def _change(version) -> str:
    """What a version changed, in one word."""
    if version["kind"] != "text":
        return version["kind"] or "submitted"
    return "claimed" if version["flagged"] else "wording"

