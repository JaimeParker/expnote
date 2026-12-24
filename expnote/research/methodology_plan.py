"""Methodology links, review marks and gates for the plan lifecycle."""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager

from expnote.db import now_iso
from expnote.research import entities
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import (
    PLAN_EXEMPTION_WARNING,
    AnnotationStore,
    readonly_snapshot,
    store_path,
    workflow_note_ids,
)
from expnote.research.errors import ResearchError

REVIEW_SYNC_REMEDIATION = (
    "restore write access, then run expnote methodology review --sync --apply"
)
UNLINKED = "record a methodology link before approving the plan"
ALREADY_APPROVED = {"approved", "running", "read-out", "confirmed", "closed"}
# A plan closed, withdrawn or superseded is not reported as unlinked
# (LOOP.PLAN_UNLINKED), also when its note names an approving decision.
PLAN_UNLINKED_QUIET = frozenset({"closed", "withdrawn", "superseded"})
LIVE_TEST_TARGET = (
    "(EXISTS (SELECT 1 FROM method_decisions d WHERE d.rec_id={target} "
    "AND d.status IN ('open','decided','review')) "
    "OR EXISTS (SELECT 1 FROM questions q WHERE q.rec_id={target} "
    "AND q.status IN ('open','answered','converted')))"
)
ACTIVE_TEST = (
    "SELECT dst FROM links l WHERE src=? AND rel='tests' AND removed_at IS NULL"
)
LIVE_TEST = ACTIVE_TEST + " AND " + LIVE_TEST_TARGET.format(target="l.dst")
LIVE_DECISION = (
    "SELECT rec_id FROM method_decisions "
    "WHERE status IN ('open','decided','review')"
)
LIVE_QUESTION = "SELECT rec_id FROM questions WHERE status IN ('open','answered')"
LIVE_RISK = "SELECT rec_id FROM risks WHERE status IN ('open','realized')"
LIVE_RULING = "SELECT rec_id FROM rulings WHERE state IN ('proposed','in-force')"
LIVE_RECORDS = f"{LIVE_DECISION} UNION ALL {LIVE_QUESTION} UNION ALL {LIVE_RISK}"
# The map nodes of spec 9.1: an answered Question and a plan without a link
# are not drawn, so neither can be reported as an orphan.
ORPHAN_NODES = f"""
    {LIVE_RULING}
    UNION {LIVE_DECISION}
    UNION SELECT rec_id FROM questions WHERE status='open'
    UNION {LIVE_RISK}
    UNION SELECT rec_id FROM findings WHERE status='recorded'
    UNION SELECT r.rec_id FROM records r WHERE r.kind='plan'
    AND r.rec_id NOT IN (SELECT note_id FROM plan_exemptions)
    AND EXISTS (SELECT 1 FROM links l WHERE (l.src=r.rec_id OR l.dst=r.rec_id)
                AND l.removed_at IS NULL AND l.rel!='raised-in')
"""
ORPHAN_QUERY = f"""WITH nodes(rec_id) AS ({ORPHAN_NODES})
    SELECT n.rec_id FROM nodes n WHERE NOT EXISTS (
        SELECT 1 FROM links l WHERE l.removed_at IS NULL AND l.rel!='raised-in'
        AND ((l.src=n.rec_id AND l.dst IN (SELECT rec_id FROM nodes))
          OR (l.dst=n.rec_id AND l.src IN (SELECT rec_id FROM nodes)))
    ) ORDER BY n.rec_id"""
# Shape of a plan id when the project profile gives no `ids.plan_regex`: a
# letter prefix, a dash, a number, optional suffix parts.
GENERIC_PLAN_ID = r"[A-Za-z][A-Za-z0-9]*-[0-9]+[A-Za-z]*(?:-[A-Za-z0-9]+)*"


def _plan_id_scanner(pattern_text: str) -> re.Pattern[str]:
    inner = pattern_text.strip()
    if inner.startswith("^"):
        inner = inner[1:]
    if inner.endswith("$") and not inner.endswith(r"\$"):
        inner = inner[:-1]
    return re.compile(rf"(?<![A-Za-z0-9_.-])(?:{inner})(?=$|--|[^A-Za-z0-9_.-])")


def link_remediation(plan_id):
    return (
        f"expnote methodology plan link {plan_id} --tests <DSN-or-QST> "
        f'--prediction "<prediction>" --apply, or '
        f'expnote methodology plan request {plan_id} --quote "<user words>" --apply'
    )


@contextmanager
def read_plan_store(project_id):
    """Read a snapshot of an existing v14 store without changing its data."""
    path = store_path(project_id)
    with readonly_snapshot(path) as conn:
        ready = conn is not None and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='plan_links'"
        ).fetchone()
        yield conn if ready else None


def workflow_exempt(project_id, plan_id):
    """Whether the sibling decision store's `workflow` holds `plan_id`: the set
    the move to schema 14 freezes as the exemptions. Where the store is not at
    schema 14 yet (or does not exist), this is the exemption set."""
    return plan_id in workflow_note_ids(store_path(project_id).parent)


def is_exempt(conn, plan_id):
    return (
        conn.execute(
            "SELECT 1 FROM plan_exemptions WHERE note_id=?", (plan_id,)
        ).fetchone()
        is not None
    )


def plan_row(conn, plan_id):
    return conn.execute(
        "SELECT * FROM plan_links WHERE plan_id=?", (plan_id,)
    ).fetchone()


def has_live_test(conn, plan_id):
    return conn.execute(LIVE_TEST, (plan_id,)).fetchone() is not None


def require_approval_link(project_id, plan_id):
    with read_plan_store(project_id) as conn:
        if conn is None:
            if workflow_exempt(project_id, plan_id):
                return
        else:
            if is_exempt(conn, plan_id):
                return
            row = plan_row(conn, plan_id)
            if row and (
                row["origin"] == "user-request"
                or (row["prediction"].strip() and has_live_test(conn, plan_id))
            ):
                return
    raise ResearchError(
        "LOOP.PLAN_UNLINKED",
        f"{plan_id}: {UNLINKED}",
        exit_code=5,
        remediation=link_remediation(plan_id),
    )


def plan_methodology(conn, plan_id):
    """The optional plan bundle section, also used when rendering an export."""
    row = plan_row(conn, plan_id)
    if row is None or is_exempt(conn, plan_id):
        return None
    links = conn.execute(
        "SELECT rel, dst FROM links WHERE src=? AND rel IN ('tests','produced') "
        "AND removed_at IS NULL ORDER BY dst",
        (plan_id,),
    ).fetchall()
    payload = {
        "origin": row["origin"],
        "prediction": row["prediction"],
        "tests": [dst for rel, dst in links if rel == "tests"],
        "produced": [dst for rel, dst in links if rel == "produced"],
        # The agent that wrote the prediction and the tests links; for a plan
        # the user requested, the user's words cover only the request.
        "recordedBy": row["recorded_by"],
    }
    if row["words_id"] is not None:
        payload["wordsId"] = row["words_id"]
    return payload


def _find_plan(view, plan_id):
    try:
        return entities.find_plan(view, plan_id)
    except ResearchError as error:
        if error.code != "PLAN_NOT_FOUND":
            raise
        raise ResearchError(
            "ADDRESS_NOT_FOUND",
            f"no plan with id {plan_id!r}",
            exit_code=3,
            remediation="expnote plan list",
        ) from None


def _require_nonexempt(store, project_id, plan_id):
    exempt = is_exempt(store.conn, plan_id)
    if not exempt and str(store.path) == ":memory:":
        # Preview migrates in memory without looking at sibling files. Project
        # the exemption here only if the disk store has yet to freeze the set.
        with read_plan_store(project_id) as conn:
            if conn is None:
                exempt = plan_id in workflow_note_ids(store_path(project_id).parent)
    if exempt:
        raise ResearchError(
            "PLAN_EXEMPT",
            f"{plan_id} already existed when exemptions were frozen",
            exit_code=5,
            remediation="use expnote plan commands for this exempt plan",
        )


def check_request_choice(words, plan_id, plan_regex=""):
    """Bind a request to the shared prompt and the options the user picked."""
    if words.kind != "choice":
        return
    ms._check_act(words, "request")
    selected = [words.shown_option(item) for item in words.selected]
    selected_text = [
        option.get(field, "")
        for option in selected
        for field in ("label", "description")
    ]
    for item in words.selected:
        if isinstance(item, str):
            selected_text.append(item)
        elif isinstance(item, dict):
            selected_text.extend(
                str(item[field]) for field in ("label", "description") if field in item
            )
    scanner = _plan_id_scanner(plan_regex or GENERIC_PLAN_ID)
    for text in selected_text:
        for match in scanner.finditer(text):
            name = match.group()
            if name != plan_id:
                raise ms._choice_mismatch(
                    f"the selected option names {name} rather than only {plan_id}",
                    code="CHOICE_TEXT_MISMATCH",
                )
    prompt = [words.question or "", words.description or ""]
    if not ms._names_id([*prompt, *selected_text], plan_id):
        raise ms._choice_mismatch(
            f"the dialog prompt and selected options do not name {plan_id}",
            code="CHOICE_TEXT_MISMATCH",
        )


def record_plan(store, view, plan_id, *, tests, prediction, by, requested=False):
    """Record a plan and all its initial links in one transaction.

    A request carries the user's words, and its `plan-link` event is the
    user's: it holds the plan id and the origin, which the words cover. The
    prediction and the tests links the agent supplied are written by the
    agent: the tests links are the agent's `link-add` events, and the
    prediction is the agent's `plan-prediction` event.
    """
    _require_nonexempt(store, view.project_id, plan_id)
    page = _find_plan(view, plan_id)
    if requested:
        event_actor, words = ms._user_only(by, "requests a plan")
        if words.kind not in ("quote", "choice"):
            raise ms._words_required(
                "a plan request requires the user's quote or choice"
            )
        actor = words.relayed_by
        check_request_choice(words, plan_id, view.profile.plan_id_regex)
    else:
        actor = event_actor = ms._agent_only(by, "linking a plan")
        words = None
        if not tests:
            raise ms._usage(
                "a methodology plan tests at least one Decision or Question",
                "pass --tests <DSN-or-QST>",
                code="USAGE_MISSING_OPTION",
            )
    if prediction or not requested:
        prediction = ms._text(prediction, "the plan prediction")
    origin = "user-request" if requested else "methodology"
    with ms.write(store):
        _require_nonexempt(store, view.project_id, plan_id)
        conn = store.conn
        if plan_row(conn, plan_id):
            if page.get("status") in ALREADY_APPROVED or page.get("approved_decision"):
                raise ResearchError(
                    "PLAN_ALREADY_APPROVED",
                    f"{plan_id} already has a methodology link and was approved",
                    exit_code=5,
                    remediation=f"expnote plan bundle {plan_id} --sections methodology",
                )
            raise ms._conflict(
                f"{plan_id} already has a methodology link",
                f"inspect it with expnote plan bundle {plan_id} --sections methodology",
            )
        record = conn.execute(
            "SELECT kind FROM records WHERE rec_id=?", (plan_id,)
        ).fetchone()
        if record is None:
            conn.execute(
                "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
                "VALUES(?,'plan',?,?,?)",
                (plan_id, page.get("title") or page.stem, now_iso(), actor),
            )
        elif record["kind"] != "plan":
            raise ms._conflict(
                f"{plan_id} is already the id of a methodology {record['kind']}",
                "give the plan a unique id",
            )
        for target in dict.fromkeys(tests):
            ms._check_link(store, plan_id, "tests", target)
            if not conn.execute(
                "SELECT 1 WHERE " + LIVE_TEST_TARGET.format(target="?"),
                (target, target),
            ).fetchone():
                raise ms._conflict(
                    f"{target} is no longer a live Decision or Question",
                    "choose an active Decision or Question with --tests",
                )
            if not ms.live_link(store, plan_id, "tests", target):
                ms.add_link(store, plan_id, "tests", target, by=actor)
        words_id = ms._words_id(store, words)
        conn.execute(
            "INSERT INTO plan_links(plan_id, origin, prediction, words_id, "
            "recorded_by, recorded_at) VALUES(?,?,?,?,?,?)",
            (plan_id, origin, prediction, words_id, actor, now_iso()),
        )
        data = plan_methodology(conn, plan_id)
        if requested:
            ms._event(
                store,
                plan_id,
                "plan-link",
                event_actor,
                words_id=words_id,
                after={"origin": origin, "wordsId": words_id},
            )
            if prediction or data["tests"]:
                ms._event(
                    store,
                    plan_id,
                    "plan-prediction",
                    actor,
                    after={
                        "prediction": data["prediction"],
                        "tests": data["tests"],
                    },
                )
        else:
            ms._event(store, plan_id, "plan-link", event_actor, after=data)
        return {"plan": plan_id, "methodology": data}


def require_finding_source(store, view, plan_id, sources):
    _require_nonexempt(store, view.project_id, plan_id)
    _find_plan(view, plan_id)
    if not plan_row(store.conn, plan_id):
        raise ResearchError(
            "LOOP.PLAN_UNLINKED",
            f"{plan_id}: {UNLINKED}",
            exit_code=5,
            remediation=link_remediation(plan_id),
        )
    if not has_finding_source(view, plan_id, sources):
        raise finding_source_error(plan_id)


def finding_source_error(plan_id, finding_ids=()):
    found = ", ".join(finding_ids)
    return ResearchError(
        "FINDING_NEEDS_PLAN_SOURCE",
        f"{plan_id}: Findings missing a live result or analysis citation: {found}"
        if found else f"a Finding produced by {plan_id} must cite its result analysis",
        exit_code=5 if found else 2,
        remediation="expnote methodology source add <finding> --kind plan-material "
        "--plan-part result --target <result-id> --apply, or cite an analysis linked "
        "to the plan with --plan-part analysis. For finding add, pass --source.",
        details={"findings": list(finding_ids)} if finding_ids else None,
    )


def has_finding_source(view, plan_id, sources):
    from expnote.research.bundle import build_bundle

    analysis_docs = None
    for ref in sources:
        if ref.get("kind") != "plan-material" or not isinstance(ref.get("target"), str):
            continue
        target = ref["target"]
        if ref.get("plan_part") == "result":
            try:
                result = entities.find_by_id(view, "result", target)
            except ResearchError as error:
                if error.code != "NOT_FOUND":
                    raise
            else:
                if entities.plan_id_of(view, result) == plan_id:
                    return True
        if ref.get("plan_part") == "analysis":
            if analysis_docs is None:
                bundle, _ = build_bundle(view, plan_id, sections=["analysisDocs"])
                # The bundle only lists linkedRuns that the plan cites. It
                # also includes docs matched by ID alone, with no such links.
                analysis_docs = {
                    f"{doc['workspace']}:{doc['id']}"
                    for doc in bundle["analysisDocs"]
                    if doc["linkedRuns"]
                }
            if target in analysis_docs:
                return True
    return False


def plans_for_checks(snapshot):
    regex = snapshot.profile.plan_id_regex
    return {
        ident
        for note in snapshot.registry
        if snapshot.entity_type(note) == "plan"
        and isinstance(ident := note.get("id"), str)
        and (not regex or re.fullmatch(regex, ident))
    }


def require_produced_source(store, view, plan_id, finding_id):
    """Apply the same source check to a link added after the Finding."""
    _require_nonexempt(store, view.project_id, plan_id)
    ms._check_link(store, plan_id, "produced", finding_id)
    require_finding_source(store, view, plan_id, ms.sources(store, finding_id))


def add_context_link(store, context, src, rel, dst, *, by, note="", refresh=True):
    """Validate a produced link against the project before adding it."""
    if rel == "produced":
        from expnote.research.view import open_view

        with open_view(context=context, refresh=refresh, memory=not refresh) as view:
            require_produced_source(store, view, src, dst)
    return ms.add_link(store, src, rel, dst, by=by, note=note)


def confirmed_results(snapshot, plan_id=None):
    """The plan and result IDs of currently confirmed result analyses."""
    pairs = set()
    for note in snapshot.registry:
        if snapshot.entity_type(note) != "result" or note.get("status") != "confirmed":
            continue
        page = snapshot.plan_page_of(note)
        if page is not None and (ident := page.get("id")):
            if plan_id is None or plan_id == ident:
                pairs.add((ident, note.get("id") or note.stem))
    return sorted(pairs)


def missing_review_marks(conn, results):
    """Find missing marks and pending marks whose Decision needs its transition."""
    for plan_id, result_id in results:
        if is_exempt(conn, plan_id) or plan_row(conn, plan_id) is None:
            continue
        reason = f"Result analysis {result_id} for plan {plan_id} was confirmed."
        for rec_id, kind, status, pending in conn.execute(
            "SELECT l.dst, r.kind, d.status, "
            "(SELECT MAX(m.cleared_at IS NULL) FROM review_marks m "
            "WHERE m.rec_id=l.dst AND m.source=l.src AND m.reason=?) "
            "FROM links l JOIN records r ON r.rec_id=l.dst "
            "LEFT JOIN method_decisions d ON d.rec_id=l.dst "
            "LEFT JOIN questions q ON q.rec_id=l.dst "
            "WHERE l.src=? AND l.rel='tests' AND l.removed_at IS NULL "
            "AND (d.status IN ('decided','review') "
            "OR q.status IN ('open','answered','converted')) "
            "ORDER BY l.dst",
            (reason, plan_id),
        ):
            transition = status == "decided" and (pending is None or pending)
            if pending is None or transition:
                yield {
                    "id": rec_id,
                    "kind": kind,
                    "plan": plan_id,
                    "result": result_id,
                    "reason": reason,
                    "addMark": pending is None,
                    "moveToReview": bool(transition),
                }


def sync_review_marks(store, results, *, actor):
    with ms.write(store):
        items = list(missing_review_marks(store.conn, results))
        for item in items:
            rec_id, reason, plan_id = item["id"], item["reason"], item["plan"]
            if item["kind"] == "decision":
                ms._flag(store, rec_id, reason, plan_id, actor)
            else:
                ms._mark(store, rec_id, reason, plan_id, actor)
    return items


@contextmanager
def _review_sync_errors():
    try:
        yield
    except ResearchError as error:
        if error.code == "ENV_WRITE_LOCKED":
            error.remediation = REVIEW_SYNC_REMEDIATION
            raise
        if error.code == "LOOP.PLAN_STORE_UNREADABLE":
            raise ResearchError(
                "LOOP.REVIEW_MARK_MISSING",
                f"could not record plan review marks: {error.message}",
                exit_code=5,
                remediation=REVIEW_SYNC_REMEDIATION,
            ) from error
        raise
    except (sqlite3.Error, OSError) as error:
        raise ResearchError(
            "LOOP.REVIEW_MARK_MISSING",
            f"could not record plan review marks: {error}",
            exit_code=5,
            remediation=REVIEW_SYNC_REMEDIATION,
        ) from error


def preview_review_sync(project_id, results):
    with _review_sync_errors(), read_plan_store(project_id) as conn:
        return list(missing_review_marks(conn, results)) if conn is not None else []


def apply_plan_review_sync(view, results, command, *, actor="system"):
    """Apply missing marks and audit only a change to the methodology store."""
    from expnote.research.writeback import WriteContext, _append_audit, write_lock

    with _review_sync_errors():
        with read_plan_store(view.project_id) as conn:
            if conn is None or not next(missing_review_marks(conn, results), None):
                return [], []
        ctx = WriteContext.for_project(view.context, actor=actor)
        with write_lock(ctx), AnnotationStore.open(view.project_id) as store:
            items = sync_review_marks(store, results, actor=actor)
            if not items:
                return [], []
            try:
                _append_audit(
                    ctx,
                    {
                        "command": command,
                        "op": "store-mutation",
                        "store": "annotations.sqlite",
                        "address": "review-marks",
                    },
                )
            except OSError as error:
                return items, [{"code": "AUDIT_LOG_IO", "message": str(error)}]
    return items, []


def _produced_status(conn, plan_id):
    return conn.execute(
        f"""WITH live AS ({LIVE_RECORDS}),
        targets AS (SELECT rec_id FROM live UNION ALL {LIVE_RULING})
        SELECT f.rec_id, trim(f.no_consequence) != '' OR EXISTS (
            SELECT 1 FROM links l JOIN targets t ON t.rec_id=l.dst
            WHERE l.src=f.rec_id AND l.rel IN ('supports','contradicts')
            AND l.removed_at IS NULL
        ) OR EXISTS (
            SELECT 1 FROM links l JOIN live r ON r.rec_id=l.src
            WHERE l.dst=f.rec_id AND l.rel='raised-in' AND l.removed_at IS NULL
        ) AS resolved
        FROM findings f JOIN links p ON p.dst=f.rec_id
        WHERE p.src=? AND p.rel='produced' AND p.removed_at IS NULL
        AND f.status='recorded' ORDER BY f.rec_id""",
        (plan_id,),
    ).fetchall()


def _user_plan_reminder(produced):
    if not produced:
        return "the plan's result analysis has no recorded Finding"
    unresolved = [rec_id for rec_id, resolved in produced if not resolved]
    if unresolved:
        return (
            "Findings still need a methodology link or rationale: "
            + ", ".join(unresolved)
        )
    return None


def require_close_findings(view, plan_id):
    """Check the methodology close gate and return a reminder when applicable."""
    with read_plan_store(view.project_id) as conn:
        if conn is None and workflow_exempt(view.project_id, plan_id):
            return []
        if conn is not None and is_exempt(conn, plan_id):
            return []
        row = plan_row(conn, plan_id) if conn is not None else None
        if row is None:
            raise ResearchError(
                "LOOP.PLAN_UNLINKED",
                f"{plan_id}: record a methodology link before closing the plan",
                exit_code=5,
                remediation=link_remediation(plan_id),
            )
        tested = conn.execute(ACTIVE_TEST, (plan_id,)).fetchone() is not None
        if not tested and row["origin"] == "methodology":
            raise ResearchError(
                "LOOP.PLAN_UNTESTED",
                f"{plan_id} has no live tests link",
                exit_code=5,
                remediation=f"expnote methodology link add {plan_id} tests "
                "<DSN-or-QST> --apply, or withdraw the plan",
            )
        produced = _produced_status(conn, plan_id)
        unqualified = [
            rec_id for rec_id, _ in produced
            if not has_finding_source(view, plan_id, ms.source_rows(conn, rec_id))
        ]
        if unqualified:
            raise finding_source_error(plan_id, unqualified)
        if not tested:
            reminder = _user_plan_reminder(produced)
            if not reminder:
                return []
            message = f"{plan_id}: {reminder}"
            return [{"code": "LOOP.USER_PLAN_REMINDER", "message": message}]
        if not produced:
            raise ResearchError(
                "LOOP.NO_FINDING",
                f"{plan_id} has no recorded Finding from its result analysis",
                exit_code=5,
                remediation=f"expnote methodology finding add --plan {plan_id} "
                "--source <plan result analysis> --statement <finding> "
                "--grade <grade> --apply",
            )
        unresolved = [rec_id for rec_id, resolved in produced if not resolved]
        if unresolved:
            raise ResearchError(
                "LOOP.FINDING_UNRESOLVED",
                f"{plan_id} has unresolved Findings: {', '.join(unresolved)}",
                exit_code=5,
                remediation="link each Finding to methodology or run "
                "expnote methodology finding no-consequence <finding> "
                "--reason <why> --apply",
                details={"findings": unresolved},
            )
    return []


def preflight_close(view, plan_id, *, apply, command):
    """Repair the review marks, then check the close gate.

    The repair (spec 8.3) is written before the gate runs, so a refused close
    has already written the marks, and a Decision may have moved to `review`;
    the refusal names them.
    """
    items, warnings = [], []
    if apply:
        items, warnings = apply_plan_review_sync(
            view, confirmed_results(view.snapshot, plan_id), command
        )
    try:
        reminders = require_close_findings(view, plan_id)
    except ResearchError as error:
        if not items:
            raise
        marked = [item["id"] for item in items]
        raise ResearchError(
            error.code,
            error.message,
            exit_code=error.exit_code,
            retryable=error.retryable,
            remediation=(
                f"{error.remediation or ''} This refused close had already "
                f"written review marks for {', '.join(marked)}, and a Decision "
                "may now be under review: see expnote methodology review."
            ).strip(),
            details={**error.details, "reviewMarksWritten": items},
        ) from None
    return [*warnings, *reminders]


def plan_findings(conn, snapshot, plan_id=None, *, exemptions=True):
    """Check persisted methodology links against the research index.

    `exemptions` False (a store read before its move to schema 14, through an
    in-memory copy whose `plan_exemptions` was not seeded) leaves out
    LOOP.EXEMPTION_EMPTY."""
    if conn is None:
        return
    if (
        exemptions
        and plan_id is None
        and conn.execute(
            "SELECT 1 FROM annotation_events WHERE entity_type='store' "
            "AND action='migrate' AND after=? "
            "AND NOT EXISTS (SELECT 1 FROM plan_exemptions)",
            ('{"schema_version": 14}',),
        ).fetchone()
    ):
        yield (
            "WARN",
            "LOOP.EXEMPTION_EMPTY",
            "plan_exemptions",
            PLAN_EXEMPTION_WARNING,
        )
    if snapshot is None:
        return
    plans = plans_for_checks(snapshot)
    for ident, origin in conn.execute(
        "SELECT id, origin FROM ("
        "SELECT plan_id AS id, origin FROM plan_links UNION ALL "
        "SELECT rec_id, NULL FROM records WHERE kind='plan' AND NOT EXISTS "
        "(SELECT 1 FROM plan_links WHERE plan_id=rec_id)) "
        "WHERE (? IS NULL OR id=?) AND id NOT IN (SELECT note_id FROM plan_exemptions) "
        "ORDER BY id",
        (plan_id, plan_id),
    ):
        if ident not in plans:
            yield (
                "FAIL",
                "METHOD.PLAN_DANGLING",
                ident,
                "no matching plan in the research index",
            )
        if conn.execute(ACTIVE_TEST, (ident,)).fetchone() is None:
            if origin == "methodology":
                yield "FAIL", "LOOP.PLAN_UNTESTED", ident, "no live tests link"
            elif origin == "user-request":
                page = snapshot.plan_page(ident)
                if page is not None and page.get("status") == "closed":
                    reminder = _user_plan_reminder(_produced_status(conn, ident))
                    if reminder:
                        yield "WARN", "LOOP.USER_PLAN_REMINDER", ident, reminder
    linked = {row[0] for row in conn.execute("SELECT plan_id FROM plan_links")}
    exempt = {row[0] for row in conn.execute("SELECT note_id FROM plan_exemptions")}
    for ident in sorted(plans - linked - exempt):
        page = snapshot.plan_page(ident)
        if plan_id in (None, ident) and page is not None and (
            page.get("status") in ALREADY_APPROVED - {"closed"}
            or (
                page.get("approved_decision")
                and page.get("status") not in PLAN_UNLINKED_QUIET
            )
        ):
            yield (
                "WARN",
                "LOOP.PLAN_UNLINKED",
                ident,
                f"the plan is {page.get('status') or 'approved'} and has no "
                "methodology link; " + UNLINKED,
            )
    for item in missing_review_marks(conn, confirmed_results(snapshot, plan_id)):
        yield (
            "FAIL",
            "LOOP.REVIEW_MARK_MISSING",
            item["id"],
            f"{item['reason']} Repair with expnote methodology review --sync --apply.",
        )
