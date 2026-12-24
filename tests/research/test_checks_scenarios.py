"""Check codes on the mini vault: every scenario must produce its expected codes."""

from __future__ import annotations

import dataclasses

import pytest
from minivault import (
    APPENDIX_PATH,
    EV_PATH,
    EXEC_BODY,
    EXEC_PATH,
    IMAGES_REL,
    PLAN_PATH,
    PROFILE_FIXTURE,
    RES_PATH,
    SCENARIOS,
    make_context,
    scenario_vault,
)

from expnote.research.checks import (
    NEW_CODES,
    rules_sha256,
    run_checks,
    split_new_codes,
)
from expnote.research.profile import read_profile_note
from expnote.research.snapshot import scan_vault


def run(tmp_path, name, plan_id=None):
    root, proj = scenario_vault(tmp_path, name)
    return run_checks(scan_vault(make_context(root, proj)), plan_id)


def codes(result, level=None):
    return {f.code for f in result.findings if level is None or f.level == level}


# Scenarios whose expected codes (bar LINK.UNRESOLVED) must be at FAIL level.
MUST_FAIL = {
    "res_decision_not_linking",
    "ev_no_appendix",
    "ev_agent_without_authorization",
    "frozen_rules_edited",
    "plan_without_result",
    "plan_running_needs_frozen_exec",
}
# Scenarios that must have no FAIL finding at all.
NO_FAIL = {
    "ev_agent_authorization_row4",
    "ev_agent_authorization_quote",
    "legacy_ev_exempt",
    "legacy_exec_exempt",
    "superseded_result_allowed",
    "frozen_rules_amended",
    "archived_duplicate_plan_id_ignored",
    "ignored_preview_folder",
    "alias_resolves_link",
    "nfd_filename_link",
}


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_scenario_produces_expected_codes(tmp_path, name):
    assert MUST_FAIL | NO_FAIL <= set(SCENARIOS)
    expected = SCENARIOS[name][1]
    result = run(tmp_path, name)
    found = codes(result)
    assert expected <= found, (name, expected - found)
    if name in MUST_FAIL:
        assert codes(result, "FAIL") >= expected - {"LINK.UNRESOLVED"}, name
    if name in NO_FAIL:
        assert codes(result, "FAIL") == set(), name


def test_base_vault_has_no_fail_and_only_info_new_codes(tmp_path):
    result = run(tmp_path, "base")
    regular, new = split_new_codes(result.findings)
    assert [f for f in result.findings if f.level == "FAIL"] == []
    assert {f.code for f in new} == {"SCHEMA.OLD"}
    assert {f.code for f in regular} <= {"LINK.ORPHAN_IMAGES", "SCHEMA.LEGACY_FORMAT"}


def test_levels_of_selected_codes(tmp_path):
    level_of = {}
    for name in (
        "ev_figure_missing_and_not_embedded",
        "reserved_char_filename",
        "decision_no_backref_info",
        "duplicate_plan_id",
    ):
        for f in run(tmp_path / name, name).findings:
            level_of.setdefault(f.code, set()).add(f.level)
    assert level_of["EV.FIGURE_UNRESOLVED"] == {"FAIL"}
    assert level_of["EV.FIGURE_NOT_EMBEDDED"] == {"WARN"}
    assert level_of["NAME.RESERVED_CHAR"] == {"WARN"}
    assert level_of["DEC.NO_BACKREF"] == {"INFO"}
    assert level_of["SCHEMA.ID_DUPLICATE"] == {"WARN"}


def test_where_conventions(tmp_path):
    result = run(tmp_path, "frozen_rules_edited")
    assert any(f.where == "ops/执行方案--PLAN-900A S1.md" for f in result.findings)
    result = run(tmp_path / "d", "decision_superseded_without_successor")
    assert any(
        f.where == "#7" and f.code == "DEC.SUPERSEDED_NO_SUCCESSOR"
        for f in result.findings
    )


def test_code_in_fences_and_spans_is_not_linked(tmp_path):
    unresolved = [
        f.message
        for f in run(tmp_path, "unresolved_link_in_code_ignored").findings
        if f.code == "LINK.UNRESOLVED"
    ]
    assert unresolved == ["link not found: [[nope3]]"]


def test_plan_scope_limits_notes_but_not_vault_wide_checks(tmp_path):
    result = run(tmp_path, "two_active_results", "PLAN-900B")
    assert result.scope["notes"] == 1
    assert "LIFE.RES_MULTIPLE_ACTIVE" not in codes(result)
    missing = run(tmp_path / "m", "base", "PLAN-NOPE")
    assert any(
        f.code == "SCHEMA.PLAN_NOT_FOUND" and f.where == "PLAN-NOPE"
        for f in missing.findings
    )


def test_plan_scope_reports_legacy_decision_detail_and_open_deviations(tmp_path):
    result = run(tmp_path, "base", "PLAN-900A")
    detail = {f.where for f in result.findings if f.code == "DEC.LEGACY_STATUS"}
    assert detail == {"#2", "#3"}  # only pre-cutover wording needs a mapping note
    assert any(
        f.code == "DEV.OPEN_FOR_PLAN" and f.where == "D-02" for f in result.findings
    )
    assert any(
        f.code == "DEV.CLOSED_BY_DISPOSITION" and f.where == "D-01"
        for f in result.findings
    )


def test_findings_are_unique_and_sorted(tmp_path):
    result = run(tmp_path, "decisions_new_vocabulary_and_columns")
    keys = [f.key for f in result.findings]
    assert len(keys) == len(set(keys))
    order = {"FAIL": 0, "WARN": 1, "INFO": 2}
    ranks = [order[f.level] for f in result.findings]
    assert ranks == sorted(ranks)


def test_stats_counts(tmp_path):
    stats = run(tmp_path, "base").stats
    assert stats["parse"] == {"notes": 11, "failed": 0}
    assert stats["decisions"]["count"] == 8
    assert stats["deviations"]["count"] == 2
    assert stats["images"] == {"total": 1, "orphans": 0}


def test_templates_are_parsed_but_not_link_checked(tmp_path):
    result = run(tmp_path, "template_note_not_checked_but_parsed")
    assert any(f.code == "FM.DUPLICATE_KEY" for f in result.findings)
    assert not any(f.code == "LINK.UNRESOLVED" for f in result.findings)


def test_new_codes_constant_matches_design():
    assert {
        "GEN.STATUS_TAIL_PRESENT",
        "PROSE.RAW_NUMBERS",
        "SCHEMA.OLD",
        "DEC.AUTH_WEAK",
        "DEC.NO_OPTIONS",
        "LIFE.PLAN_FORCED_CLOSE",
    } <= NEW_CODES
    assert "DEC.BODY_CHANGED" not in NEW_CODES


def test_status_tail_marker_in_code_is_documentation(tmp_path):
    root, proj = scenario_vault(tmp_path, "base")
    plan = proj / "plans/PLAN-900A--demo.md"
    plan.write_text(
        plan.read_text(encoding="utf-8")
        + "\nUse `<!-- vault:status:start -->` blocks.\n",
        encoding="utf-8",
    )
    result = run_checks(scan_vault(make_context(root, proj)))
    assert "GEN.STATUS_TAIL_PRESENT" not in codes(result)


def test_raw_numbers_heuristic(tmp_path):
    root, proj = scenario_vault(tmp_path, "base")
    result_note = proj / "results/RES--PLAN-900A 判读.md"
    prose = (
        "\nRate improved to 0.85 and 12% after 5 steps; see PLAN-900A, D-02, #4, "
        "2026-10-21, `0.5`, v2.1, S1, and [[note 1.2]].\n"
    )
    result_note.write_text(
        result_note.read_text(encoding="utf-8") + prose, encoding="utf-8"
    )
    result = run_checks(scan_vault(make_context(root, proj)))
    hits = [f for f in result.findings if f.code == "PROSE.RAW_NUMBERS"]
    assert len(hits) == 1 and hits[0].level == "WARN"
    assert hits[0].data["samples"] == ["0.85", "12%", "5 steps"]


def test_raw_numbers_not_flagged_in_evidence_or_legacy_plan(tmp_path):
    root, proj = scenario_vault(tmp_path, "base")
    plan = proj / "plans/PLAN-900A--demo.md"
    plan.write_text(
        plan.read_text(encoding="utf-8").replace(
            "status: closed", "status: closed\nlegacy: true"
        )
        + "\n0.85\n",
        encoding="utf-8",
    )
    result = run_checks(scan_vault(make_context(root, proj)))
    assert "PROSE.RAW_NUMBERS" not in codes(result)


# ---- numbered headings, tables, pages without figures ----------------------------


def swap(proj, rel, *pairs):
    path = proj / rel
    text = path.read_text(encoding="utf-8")
    for old, new in pairs:
        assert old in text, old
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


def test_old_style_pages_keep_their_findings_and_rules_hash(tmp_path):
    """Recorded before numbered headings were read: the rules heading with its
    suffix, an unnumbered observation heading, the old label columns."""
    result = run(tmp_path, "base")
    assert [(f.level, f.code, f.where) for f in result.findings] == [
        ("INFO", "LINK.ORPHAN_IMAGES", IMAGES_REL),
        ("INFO", "SCHEMA.LEGACY_FORMAT", "plans/PLAN-900B--other.md"),
        ("INFO", "SCHEMA.OLD", EV_PATH),
        ("INFO", "SCHEMA.OLD", EXEC_PATH),
        ("INFO", "SCHEMA.OLD", APPENDIX_PATH),
        ("INFO", "SCHEMA.OLD", PLAN_PATH),
        ("INFO", "SCHEMA.OLD", RES_PATH),
    ]
    profile = read_profile_note(PROFILE_FIXTURE).profile
    old = "2a7cd79ca311ca67a26a5fd580a4589880ce1329cc574e154b3f10ad4a936cba"
    assert rules_sha256(EXEC_BODY, profile) == old
    # A shorter heading in the profile, and a number, find the same text.
    shorter = dataclasses.replace(profile, heading_rules="规则摘要")
    assert rules_sha256(EXEC_BODY, shorter) == old
    numbered = EXEC_BODY.replace("## 规则摘要（须确认）", "## 3. 规则摘要")
    assert rules_sha256(numbered, shorter) == old
    assert rules_sha256(numbered, profile) is None  # the profile's words still count


def test_numbered_rules_and_observation_headings_are_read(tmp_path):
    root, proj = scenario_vault(tmp_path, "base")
    swap(proj, EXEC_PATH, ("## 规则摘要", "## 3. 规则摘要"))
    swap(
        proj,
        EV_PATH,
        ("## 观察", "## 4. 观察"),
        ("status: labelled", "status: rendered"),
    )
    found = codes(run_checks(scan_vault(make_context(root, proj))), "FAIL")
    assert found == {"EV.OBSERVATION_BEFORE_LABEL", "LIFE.PLAN_EV_UNLABELLED"}


def test_numbers_in_tables_are_not_raw_numbers(tmp_path):
    root, proj = scenario_vault(tmp_path, "base")
    path = proj / RES_PATH
    table = "\n| Rule | Condition |\n|---|---|\n| R1 | difference ≥ 2.5, 3 seeds |\n"
    path.write_text(path.read_text(encoding="utf-8") + table, encoding="utf-8")
    context = make_context(root, proj)
    assert "PROSE.RAW_NUMBERS" not in codes(run_checks(scan_vault(context)))
    prose = "\nIt rose by 2.6 points.\n"
    path.write_text(path.read_text(encoding="utf-8") + prose, encoding="utf-8")
    (hit,) = [
        f
        for f in run_checks(scan_vault(context)).findings
        if f.code == "PROSE.RAW_NUMBERS"
    ]
    assert hit.data["samples"] == ["2.6"]


def test_only_a_label_na_page_may_have_no_figures(tmp_path):
    root, proj = scenario_vault(tmp_path, "base")
    swap(proj, EV_PATH, ('figures: ["demo_plot.png"]', "figures: []"))
    context = make_context(root, proj)

    def missing():
        findings = run_checks(scan_vault(context)).findings
        return [f.data["field"] for f in findings if f.code == "SCHEMA.MISSING_FIELD"]

    assert missing() == ["figures"]
    swap(proj, EV_PATH, ("status: labelled", "status: label-na"))
    assert missing() == []
    swap(proj, EV_PATH, ("appendix: ", "other: "))
    assert missing() == ["appendix"]


def test_two_headings_for_one_section_are_reported(tmp_path):
    root, proj = scenario_vault(tmp_path, "base")
    for rel, extra in (
        (EXEC_PATH, "\n## 9. 规则摘要（须确认）\n\nsecond\n"),
        (EV_PATH, "\n## 9. 观察\n\nsecond\n"),
    ):
        path = proj / rel
        path.write_text(path.read_text(encoding="utf-8") + extra, encoding="utf-8")
    result = run_checks(scan_vault(make_context(root, proj)))
    regular, new = split_new_codes(result.findings)
    found = {f.code: f for f in new if f.code.endswith("_AMBIGUOUS")}
    assert set(found) == {"EXEC.RULES_AMBIGUOUS", "EV.OBSERVATION_AMBIGUOUS"}
    assert "9. 观察" in found["EV.OBSERVATION_AMBIGUOUS"].message
    # The section read before, and the headline counts, stay as they were.
    assert not [f for f in regular if f.level != "INFO"]
