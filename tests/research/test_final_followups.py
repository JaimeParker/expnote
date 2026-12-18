"""Follow-ups of the final review: attribution of a restored migrated
Decision, `doc export --dest` into expnote's own folders, a terminal choice
whose dialog labels differ from the Decision's, LOOP.PLAN_UNLINKED on plans
that are over, `methodology check` before the move to schema 14, the page's
rejection of a working agreement, the page's TIMEOUT wording and the typed
alias text of a glossary agreement.

All content is invented placeholder text.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from minivault import build_vault
from readkit import register, run
from test_discussion_v3 import command
from test_doc_file_guards import exported
from test_methodology_answers import (
    AGENT as CLI_AGENT,
)
from test_methodology_answers import (
    counts as table_rows,
)
from test_methodology_answers import (
    new_decision,
    respond,
    w,
)
from test_methodology_answers import (
    project as cli_project,  # noqa: F401  (fixture)
)
from test_methodology_answers import (
    rows as cli_rows,
)
from test_methodology_page import (
    P,
    page_words,
    rows,
    stored,
    tally,
    term_card,
    world,  # noqa: F401  (fixture)
)
from test_plan_loop_gate1 import old_store

from expnote.research import discuss_web
from expnote.research import methodology_cli as mc
from expnote.research import methodology_export as me
from expnote.research import methodology_load as ml
from expnote.research import methodology_plan as mp
from expnote.research import methodology_store as ms
from expnote.research import methodology_views as mv
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.errors import ResearchError
from expnote.workspace import config_home, data_home

AGENT = "agent:test-model"
OPTIONS = [("a", "Placeholder option a"), ("b", "Placeholder option b")]


# ---- L1: a restored migrated Decision stays in the migrated group ------------------


def _migrated_decision(store):
    """A Decision decided on a migrated standing, as `methodology load` writes it."""
    store.conn.execute(
        "INSERT INTO records(rec_id, kind, archive_of, title, created_at, "
        "created_by) VALUES('ANN-0901', 'archive', 'annotations', 'Invented', "
        "'2026-01-01T00:00:00+00:00', 'system')"
    )
    rec = ms.new_decision(
        store, title="Placeholder", question="Which one?", options=OPTIONS, by=AGENT
    )
    with ms.write(store):
        words_id = ml._migrated_words(
            store,
            {"archive": "ANN-0901", "standing": "invented migrated standing"},
            AGENT,
            "test",
        )
        ms._decide(
            store, rec, "a", "user", "decided", AGENT, words_id=words_id,
            action="answer",
        )  # fmt: skip
    return rec


def _group_of(text, rec):
    before = text[: text.index(f"#### {rec} ")]
    return [line for line in before.splitlines() if line.startswith("### ")][-1]


def test_a_restored_migrated_decision_stays_in_the_migrated_group():
    store = AnnotationStore.memory()
    old = _migrated_decision(store)
    migrated = "### Decided (migrated; not the user's words here)"
    assert _group_of(me.render_methodology(store), old) == migrated
    new = ms.new_decision(
        store,
        title="Successor",
        question=f"Which one replaces {old}?",
        options=OPTIONS,
        by=AGENT,
        supersedes=[old],
    )
    ms.answer_decision(
        store, new, "a",
        by=ms.quoted(f"Take a; it replaces {old}.", relayed_by=AGENT),
    )  # fmt: skip
    assert ms.decision(store, old)["status"] == "superseded"
    ms.reopen_decision(
        store, new, by=ms.quoted(f"Reopen {new}.", relayed_by=AGENT)
    )
    ms.withdraw_decision(store, new, by=AGENT, reason="Invented reason.")
    restored = ms.decision(store, old)
    assert restored["status"] == "decided"
    assert [(a["outcome"], a["decided_by"]) for a in restored["answers"]][-1] == (
        "kept",
        "system",
    )
    text = me.render_methodology(store)
    assert _group_of(text, old) == migrated
    section = text.split(f"#### {old} ", 1)[1].split("\n#### ", 1)[0]
    assert "- **Status:** decided (by migration)" in section
    # The CLI and the page read the same words behind the restored choice.
    assert mc._standing(store, restored) == "invented migrated standing"
    words = mv._answer_words(store, old, "decided")
    assert [w["kind"] for w in words] == ["migrated"]


# ---- L2: doc export --dest never writes into expnote's own folders -----------------


def test_dest_in_expnote_data_or_config_home_is_refused_even_with_force(tmp_path):
    doc, _path = exported(tmp_path)
    other = data_home() / "research" / "projects" / "other"
    other.mkdir(parents=True, exist_ok=True)
    targets = [
        other / "annotations.sqlite",
        other / "annotations.sqlite-wal",
        other / "annotations.sqlite.v13.bak",
        config_home() / "projects.toml",
        data_home() / "research" / "index",
        data_home(),
        config_home(),
    ]
    for target in targets[:3]:
        target.write_bytes(b"invented store bytes")
    held = {t: t.read_bytes() for t in targets if t.is_file()}
    for dest in targets:
        for extra in ((), ("--force",)):
            for flag in ((), ("--apply",)):
                refused = command(
                    "doc", "export", doc, "--dest", str(dest), *extra, *flag, code=2
                )
                assert refused["error"]["code"] == "USAGE_PATH_PROTECTED", (
                    dest,
                    extra,
                    flag,
                )
    assert {t: t.read_bytes() for t in held} == held
    assert not (data_home() / "research" / "index").is_file()
    link = tmp_path / "registry-link.toml"
    link.symlink_to(config_home() / "projects.toml")
    refused = command(
        "doc", "export", doc, "--dest", str(link), "--force", "--apply", code=2
    )
    assert refused["error"]["code"] == "USAGE_PATH_PROTECTED"
    # A folder of the user's own still takes the export.
    command("doc", "export", doc, "--dest", str(tmp_path / "out"), "--apply")
    assert (tmp_path / "out").is_file()


# ---- L4: a choice may name the option by the dialog's label or by its act ----------


LAYOUT = [("a", "Use the column layout"), ("b", "Use the row layout")]
NUMBERED = [
    {"label": "1", "description": "Use the column layout", "act": "a"},
    {"label": "2", "description": "Use the row layout", "act": "b"},
]


def _layout_decision(store):
    return ms.new_decision(
        store, title="Layout", question="Which layout?", options=LAYOUT, by=AGENT
    )


def test_a_choice_names_the_option_through_the_act_the_dialog_showed():
    store = AnnotationStore.memory()
    rec = _layout_decision(store)
    words = ms.chosen(f"{rec}: which layout?", "1", shown=NUMBERED, relayed_by=AGENT)
    ms.answer_decision(store, rec, "a", by=words)
    assert ms.decision(store, rec)["chosen_label"] == "a"


def test_a_choice_of_another_option_is_still_refused():
    store = AnnotationStore.memory()
    rec = _layout_decision(store)
    before = store.conn.execute("SELECT COUNT(*) FROM user_words").fetchone()[0]
    for selected, shown in (
        # The pick stands for b, the answer is a.
        ("2", NUMBERED),
        # The label names a, the act names b: the pick does not name a alone.
        ("a", [{"label": "a", "act": "b"}, {"label": "c", "act": "a"}]),
    ):
        words = ms.chosen(
            f"{rec}: which layout?", selected, shown=shown, relayed_by=AGENT
        )
        with pytest.raises(ResearchError) as info:
            ms.answer_decision(store, rec, "a", by=words)
        assert info.value.code == "CHOICE_MISMATCH", info.value.message
    assert ms.decision(store, rec)["status"] == "open"
    after = store.conn.execute("SELECT COUNT(*) FROM user_words").fetchone()[0]
    assert after == before


# ---- L3: no LOOP.PLAN_UNLINKED for a plan that is over -----------------------------


class _Note(dict):
    type = "plan"


class _Snapshot:
    class profile:  # noqa: N801
        plan_id_regex = r"^PLAN-\d+[A-Za-z]*(?:-[A-Za-z0-9]+)*$"

    def __init__(self, notes):
        self.registry = notes
        self.by_id = {n["id"]: n for n in notes}

    def entity_type(self, note):
        return "plan"

    def plan_page(self, ident):
        return self.by_id.get(ident)


def test_withdrawn_and_superseded_plans_are_not_reported_unlinked(monkeypatch):
    monkeypatch.setattr(mp, "confirmed_results", lambda snap, plan_id=None: [])
    notes = [
        _Note(id="PLAN-101", status="approved"),
        _Note(id="PLAN-102", status="withdrawn", approved_decision="12"),
        _Note(id="PLAN-103", status="superseded", approved_decision="13"),
        _Note(id="PLAN-104", status="closed", approved_decision="14"),
        _Note(id="PLAN-105", status="draft"),
        _Note(id="PLAN-106", status="draft", approved_decision="16"),
    ]
    store = AnnotationStore.memory()
    found = [
        f[2]
        for f in mp.plan_findings(store.conn, _Snapshot(notes))
        if f[1] == "LOOP.PLAN_UNLINKED"
    ]
    assert found == ["PLAN-101", "PLAN-106"]


# ---- L6: methodology check before the move is silent on exemptions -----------------


def test_check_on_a_v13_store_reports_no_empty_exemptions_and_moves_nothing(
    tmp_path,
):
    root, project = build_vault(tmp_path)
    register(root, project)
    assert not store_path("mockid").exists()
    path = old_store()
    folder = sorted(p.name for p in path.parent.iterdir())
    held = path.read_bytes()
    checked = run("methodology", "check")
    assert checked["_exit"] == 0, checked
    codes = [f["code"] for f in checked["data"]["findings"]]
    codes += [w["code"] for w in checked["warnings"]]
    assert "LOOP.EXEMPTION_EMPTY" not in codes
    assert path.read_bytes() == held
    assert sorted(p.name for p in path.parent.iterdir()) == folder
    with AnnotationStore.open_for_preview("mockid") as store:
        assert store.meta_get("schema_version") == "13"


# ---- the page's rejection of a working agreement reads as the user's reject ------


def test_page_reject_of_an_agreement_is_a_reject_event(world):  # noqa: F811
    with world.store() as s:
        wa = ms.propose_agreement(s, text="A placeholder agreement.", by=AGENT)["wa_id"]
    shown = {"status": "proposed", "text": "A placeholder agreement.", "note": ""}
    before = tally()
    stale = world.post(f"/agreements/{wa}/retire", {"shown": {**shown, "note": "x"}})
    assert stale.status_code == 409, stale.text
    assert tally() == before
    rejected = world.post(f"/agreements/{wa}/retire", {"shown": shown})
    assert rejected.status_code == 200, rejected.text
    (words,) = page_words()
    assert stored(words)[0] == ["reject"]
    events = rows("SELECT * FROM record_events WHERE rec_id=?", wa)
    added = len(events) - len([e for e in before["record_events"] if e["rec_id"] == wa])
    assert added == 1
    assert (events[-1]["action"], events[-1]["actor"], events[-1]["words_id"]) == (
        "reject",
        "web",
        words["words_id"],
    )
    # The agent's withdrawal of its own proposal stays a withdraw.
    with world.store() as s:
        mine = ms.propose_agreement(s, text="Another placeholder.", by=AGENT)["wa_id"]
        ms.retire_agreement(s, mine, by=AGENT)
    (last,) = rows(
        "SELECT action, actor FROM record_events WHERE rec_id=? "
        "ORDER BY seq DESC LIMIT 1",
        mine,
    )
    assert (last["action"], last["actor"]) == ("withdraw", AGENT)


# ---- the page's TIMEOUT wording leaves the outcome open ---------------------------


ROOT = Path(__file__).resolve().parents[2]


def test_timeout_wording_says_the_outcome_is_unknown():
    if not shutil.which("node"):
        pytest.skip("node not found")
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "final_followups.mjs"],
        cwd=Path(__file__).parent / "js",
        env={**os.environ, "RESEARCH_STATIC": str(ROOT / "expnote/research/static")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr


# ---- L7: the typed alias text must read as the aliases applied --------------------


def test_aliases_text_that_reads_as_other_aliases_is_refused(world):  # noqa: F811
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
    url = f"{P}/glossary/{term['id']}/agree"
    before = tally()
    for aliases, text in (
        (["alias one"], "alias one, alias two"),
        (["alias one", "alias two"], "alias one"),
        (["other"], "alias one"),
    ):
        refused = world.client.post(
            url,
            headers=world.headers,
            json={"shown": term_card(term), "aliases": aliases, "aliasesText": text},
        )
        assert refused.status_code == 422, refused.text
        assert refused.json()["error"]["code"] == "USAGE_BAD_VALUE"
    assert tally() == before
    typed = " alias one；alias two ;; "
    agreed = world.client.post(
        url,
        headers=world.headers,
        json={
            "shown": term_card(term),
            "aliases": ["alias one", "alias two"],
            "aliasesText": typed,
        },
    )
    assert agreed.status_code == 200, agreed.text
    (words,) = page_words()
    assert {"label": "aliases", "act": "typed", "text": typed} in stored(words)[2]


def test_split_aliases_follows_the_page_rule():
    assert discuss_web._split_aliases(" a, b，c;d；﻿e ,, ") == [
        "a",
        "b",
        "c",
        "d",
        "e",
    ]
    assert discuss_web._split_aliases(" , ") == []


# ---- a choice names its option by label, or by an act equal to the option's label ---


def _answer_with(store, rec, option, selected, shown):
    words = ms.chosen(f"{rec}: which layout?", selected, shown=shown, relayed_by=AGENT)
    ms.answer_decision(store, rec, option, by=words)


def test_a_raw_act_that_the_dialog_did_not_show_as_a_label_is_refused():
    store = AnnotationStore.memory()
    rec = _layout_decision(store)
    with pytest.raises(ResearchError) as info:
        _answer_with(store, rec, "a", "a", [{"label": "1", "act": "a"}])
    assert info.value.code == "CHOICE_MISMATCH", info.value.message
    assert ms.decision(store, rec)["status"] == "open"


def test_an_act_equal_to_the_label_of_the_option_is_not_read_as_another_options_text():
    store = AnnotationStore.memory()
    options = [("a", "Column layout"), ("b", "a")]
    shown = [{"label": "1", "act": "a"}]
    rec = ms.new_decision(
        store, title="Layout", question="Layout?", options=options, by=AGENT
    )
    other = ms.new_decision(
        store, title="Layout again", question="Layout?", options=options, by=AGENT
    )
    # The entry labelled 1 stands for option a, whose label the act equals exactly.
    _answer_with(store, rec, "a", "1", shown)
    assert ms.decision(store, rec)["chosen_label"] == "a"
    # It does not stand for option b, whose description happens to read "a".
    with pytest.raises(ResearchError) as info:
        _answer_with(store, other, "b", "1", shown)
    assert info.value.code == "CHOICE_MISMATCH", info.value.message
    assert ms.decision(store, other)["status"] == "open"


# A pick matched through a shown entry's description text alone is judged on the
# entry's label, as before the act route existed; the act route needs the label.
def _entry(label, description=None, act=None):
    return {
        "label": label,
        **({"description": description} if description else {}),
        **({"act": act} if act else {}),
    }


_B_BY_TEXT = [_entry("1", "b", "a"), _entry("2", None, "b")]
DESCRIBED = [
    # (what the pick selected, the dialog's entries, the option answered, accepted)
    ("b", _B_BY_TEXT, "a", False),
    ("b", _B_BY_TEXT, "b", False),
    ("a", [_entry("1", "a", "a")], "a", False),
    ("Placeholder option b", [_entry("1", "Placeholder option b", "a")], "a", False),
    ("Placeholder option a", [_entry("1", "Placeholder option a", "a")], "a", False),
    # By the label: the act names the option.
    ("1", [_entry("1", "b", "a")], "a", True),
    ("1: b", [_entry("1", "b", "a")], "a", True),
    ("1", [_entry("1", None, "a")], "a", True),
    # By the description, with a label that names the option: as before.
    ("USE  columns", [_entry("a", "Use columns", "a")], "a", True),
    ("Use columns", [_entry("a", "Use columns", "b")], "a", False),
    # An act that is shown nowhere as a label, and label and act of two options.
    ("a", [_entry("1", None, "a")], "a", False),
    ("b", [_entry("b", None, "a")], "a", False),
    ("b", [_entry("b", None, "a")], "b", False),
]


@pytest.mark.parametrize(("selected", "shown", "option", "accepted"), DESCRIBED)
def test_the_act_route_needs_the_pick_to_name_the_entry_by_its_label(
    selected, shown, option, accepted
):
    store = AnnotationStore.memory()
    options = [("a", "Placeholder option a"), ("b", "Placeholder option b")]
    rec = ms.new_decision(
        store, title="Layout", question="Layout?", options=options, by=AGENT
    )
    if accepted:
        words = ms.chosen(f"{rec}: which?", selected, shown=shown, relayed_by=AGENT)
        ms.answer_decision(store, rec, option, by=words)
        assert ms.decision(store, rec)["chosen_label"] == option
        return
    with pytest.raises(ResearchError) as info:
        words = ms.chosen(f"{rec}: which?", selected, shown=shown, relayed_by=AGENT)
        ms.answer_decision(store, rec, option, by=words)
    assert info.value.code == "CHOICE_MISMATCH", info.value.message
    assert ms.decision(store, rec)["status"] == "open"
    assert store.conn.execute("SELECT COUNT(*) FROM user_words").fetchone()[0] == 0


def _relayed(dsn, selected, shown):
    return {
        "question": f"Which for {dsn}?",
        "selected": selected,
        "shown": shown,
    }


def test_cli_and_respond_refuse_a_pick_that_names_another_option_by_description(
    cli_project,  # noqa: F811
):
    dsn = new_decision()
    shown = [
        {"label": "1", "description": "b", "act": "a"},
        {"label": "2", "act": "b"},
    ]
    before = table_rows()
    choice = _relayed(dsn, "b", shown)
    refused = w(
        "decision", "answer", dsn, "--option", "a", "--choice", json.dumps(choice),
        code=7,
    )  # fmt: skip
    assert refused["error"]["code"] == "CHOICE_MISMATCH"
    refused = respond(
        cli_project,
        {"answers": [{"decision": dsn, "option": "a", "choice": choice}]},
        "--agent", CLI_AGENT, code=7,
    )  # fmt: skip
    assert refused["error"]["code"] == "CHOICE_MISMATCH"
    assert table_rows() == before
    # The label the dialog showed for option a, with the same entries, is accepted.
    good = json.dumps(_relayed(dsn, "1", shown))
    w("decision", "answer", dsn, "--option", "a", "--choice", good)
    (row,) = cli_rows(
        "SELECT o.label FROM method_decisions d JOIN decision_options o "
        "ON o.option_id=d.chosen WHERE d.rec_id=?",
        dsn,
    )
    assert row["label"] == "a"


def test_a_description_match_is_stored_in_the_shown_spelling():
    store = AnnotationStore.memory()
    options = [("a", "Placeholder option a"), ("b", "Placeholder option b")]
    rec = ms.new_decision(
        store, title="Layout", question="Layout?", options=options, by=AGENT
    )
    shown = [{"label": "a", "description": "Use columns", "act": "a"}]
    words = ms.chosen(f"{rec}: which?", "USE  columns", shown=shown, relayed_by=AGENT)
    assert words.selected == ({"label": "a"},)
    ms.answer_decision(store, rec, "a", by=words)
    stored = store.conn.execute("SELECT selected_json FROM user_words").fetchone()[0]
    assert json.loads(stored) == [{"label": "a"}]


def test_an_act_names_an_option_by_its_label_only_never_by_its_description():
    store = AnnotationStore.memory()
    rec = _layout_decision(store)
    with pytest.raises(ResearchError) as info:
        _answer_with(
            store, rec, "a", "1", [{"label": "1", "act": "Use the column layout"}]
        )
    assert info.value.code == "CHOICE_MISMATCH", info.value.message
    assert ms.decision(store, rec)["status"] == "open"
    # The act matches the label exactly after case and space normalisation.
    _answer_with(store, rec, "a", "1", [{"label": "1", "act": "  A "}])
    assert ms.decision(store, rec)["chosen_label"] == "a"


# ---- doc export --dest: the entry that would be replaced is checked too -----------


def _refused_everywhere(doc, dest):
    for extra in ((), ("--force",)):
        for flag in ((), ("--apply",)):
            refused = command(
                "doc", "export", doc, "--dest", str(dest), *extra, *flag, code=2
            )
            assert refused["error"]["code"] == "USAGE_PATH_PROTECTED", (
                dest,
                extra,
                flag,
            )


def test_dest_symlink_inside_a_home_pointing_outside_is_refused(tmp_path):
    doc, _own = exported(tmp_path)
    victim = tmp_path / "victim.md"
    victim.write_text("Invented outside file.")
    leaf = data_home() / "leaf-link.md"
    leaf.parent.mkdir(parents=True, exist_ok=True)
    leaf.symlink_to(victim)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    folder = config_home() / "dir-link"
    folder.parent.mkdir(parents=True, exist_ok=True)
    folder.symlink_to(outside, target_is_directory=True)
    for dest in (leaf, folder / "new.md"):
        _refused_everywhere(doc, dest)
    assert leaf.is_symlink()
    assert victim.read_text() == "Invented outside file."
    assert not (outside / "new.md").exists()


def test_dest_spelled_with_a_leading_double_slash_is_refused(tmp_path):
    doc, _own = exported(tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    victim = tmp_path / "victim.md"
    victim.write_text("Invented outside file.")
    for home in (data_home(), config_home()):
        home.mkdir(parents=True, exist_ok=True)
        folder = home / "dir-link"
        folder.symlink_to(outside, target_is_directory=True)
        leaf = home / "leaf-link.md"
        leaf.symlink_to(victim)
        for dest in (
            f"/{folder}/new.md",
            f"/{leaf}",
            f"/{home}/plain.md",
            f"//{home}/skip/../plain.md",
        ):
            assert dest.startswith("//")
            _refused_everywhere(doc, dest)
        assert leaf.is_symlink() and not (home / "plain.md").exists()
    assert not (outside / "new.md").exists()
    assert victim.read_text() == "Invented outside file."
    # Outside both homes the same spelling still exports.
    command("doc", "export", doc, "--dest", f"/{tmp_path}/ok.md", "--apply")
    assert (tmp_path / "ok.md").is_file()


def test_dest_inside_the_config_home_that_resolves_to_the_own_path_is_refused(tmp_path):
    doc, own = exported(tmp_path)
    alias = config_home() / "alias.md"
    alias.parent.mkdir(parents=True, exist_ok=True)
    alias.symlink_to(own)
    held = Path(own).read_bytes()
    _refused_everywhere(doc, alias)
    assert alias.is_symlink() and Path(own).read_bytes() == held


def test_dest_through_a_symlink_outside_both_homes_still_exports(tmp_path):
    doc, _own = exported(tmp_path)
    target = tmp_path / "real"
    target.mkdir()
    folder_link = tmp_path / "link"
    folder_link.symlink_to(target, target_is_directory=True)
    command("doc", "export", doc, "--dest", str(folder_link / "out.md"), "--apply")
    assert (target / "out.md").is_file()
    leaf_target = tmp_path / "leaf.md"
    leaf_target.write_text("Invented earlier text.")
    leaf_link = tmp_path / "leaf-link.md"
    leaf_link.symlink_to(leaf_target)
    command("doc", "export", doc, "--dest", str(leaf_link), "--force", "--apply")
    assert leaf_link.read_text() != "Invented earlier text."


# ---- aliasesText is split as the page splits it and compared before cleanup -------


def _post_aliases(world, term, text, aliases):  # noqa: F811
    return world.client.post(
        f"{P}/glossary/{term['id']}/agree",
        headers=world.headers,
        json={"shown": term_card(term), "aliasesText": text, "aliases": aliases},
    )


def test_aliases_are_compared_as_split_before_any_cleanup(world):  # noqa: F811
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
    before = tally()
    for text, aliases in (
        ("one; one", ["one"]),
        ("one  two", ["one two"]),
        ("placeholder; one", ["one"]),
        ("one", ["one", "one"]),
        ("\x85one\x85", ["one"]),
        ("one", "one"),
    ):
        refused = _post_aliases(world, term, text, aliases)
        assert refused.status_code == 422, (text, aliases, refused.text)
        assert refused.json()["error"]["code"] == "USAGE_BAD_VALUE"
    assert tally() == before
    typed = "one; one, two"
    agreed = _post_aliases(world, term, typed, ["one", "one", "two"])
    assert agreed.status_code == 200, agreed.text
    (words,) = page_words()
    assert {"label": "aliases", "act": "typed", "text": typed} in stored(words)[2]


def test_split_aliases_trims_exactly_what_javascript_trims():
    split = discuss_web._split_aliases
    assert split("\x85one\x85") == ["\x85one\x85"]
    assert split("\x1c\x1fone") == ["\x1c\x1fone"]
    assert split("﻿ ﻿one﻿ ﻿") == ["one"]
    assert split("  　one  ") == ["one"]
    assert split("one;one,﻿； ，") == ["one", "one"]
