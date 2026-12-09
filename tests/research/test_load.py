"""`methodology load` (10.4): one YAML file becomes one batch of records on an
adopted project, validated whole; the user's words of a migrated Decision are
its standing, never the agent's wording; the same file loaded again skips
every record it made.

Every id, title and sentence here is invented placeholder text.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3

import pytest
import yaml
from readkit import data, invoke, vault_id
from test_adopt import AGENT as ADOPT_AGENT
from test_adopt import world
from test_discussion_v3 import imported, write
from test_discussions import command
from writekit import registered_vault

from expnote.research.annotation_store import store_path
from expnote.research.index import index_path
from expnote.research.writeback import project_state_dir

AGENT = "test-model"
WORDS = "Move this placeholder project to the new model."

NEW_TABLES = (
    "records",
    "rulings",
    "ruling_texts",
    "method_decisions",
    "decision_options",
    "decision_answers",
    "questions",
    "risks",
    "working_agreements",
    "glossary_terms",
    "links",
    "source_refs",
    "user_words",
    "record_events",
    "record_aliases",
    "archive_marks",
)


def rows(sql, *params):
    conn = sqlite3.connect(store_path("mockid"))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def scalar(sql, *params):
    found = rows(sql, *params)
    return found[0][list(found[0])[0]] if found else None


def counts():
    return {name: scalar(f"SELECT count(*) FROM {name}") for name in NEW_TABLES}


def write_file(tmp_path, payload, name="load.yaml"):
    """The YAML file as the load reads it: dumped, then written as UTF-8."""
    path = tmp_path / name
    path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return path


def load_file(
    path, *, code=4, apply=False, agent=AGENT, name="methodology", second=False
):
    args = ["load", str(path)]
    if agent is not None:
        args += ["--agent", agent]
    if second:
        args.append("--allow-second-load")
    if apply:
        args.append("--apply")
    result = invoke(name, *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def apply(path, *, code=0, name="methodology", second=False):
    return load_file(path, code=code, apply=True, name=name, second=second)


@pytest.fixture
def adopted(tmp_path):
    """An adopted project; also the archive records the load points at."""
    made = world(tmp_path)
    body = command("adopt", "--quote", WORDS, "--agent", ADOPT_AGENT, "--apply")
    assert body["ok"], body
    made["data"] = body["data"]
    return made


def archive_id(adopted):
    """An old ruling the archive holds (a supersedes target)."""
    return adopted["ruling"]["id"]


def batch(adopted, **extra):
    """A file of every section, pointing at the fixtures' archive records."""
    old = archive_id(adopted)
    payload = {
        "rulings": [
            {
                "key": "r1",
                "set": "subject",
                "title": "Placeholder ruling",
                "text": "The placeholder subject of the invented method.",
                "reason": "Invented reason.",
                "supersedes": [old],
            }
        ],
        "decisions": [
            {
                "key": "d1",
                "title": "Placeholder decision",
                "question": "Which invented option?",
                "options": [
                    {"label": "a", "text": "First invented option."},
                    {"label": "b", "text": "Second invented option."},
                ],
                "chosen": "a",
                "decided_by": "user",
                "words": {
                    "migrated": {
                        "archive": old,
                        "standing": "invented standing label",
                        "said_at": "2026-01-02",
                    }
                },
                "reasons": "Invented reasons.",
                "provenance": "Invented provenance.",
                "depends_on": ["r1"],
                "supersedes": [old],
            },
            {
                "key": "d2",
                "title": "Placeholder open decision",
                "question": "Which invented open option?",
                "options": [
                    {"label": "x", "text": "Invented x."},
                    {"label": "y", "text": "Invented y."},
                ],
                "recommend": "y",
            },
            {
                "key": "d3",
                "title": "Placeholder agent decision",
                "question": "Which invented default option?",
                "options": [{"label": "only", "text": "The invented only option."}],
                "chosen": "only",
                "decided_by": "agent-default",
                "method_ref": "Invented published method (2026).",
                "reasons": "Invented reasons.",
            },
        ],
        "questions": [
            {
                "key": "q1",
                "text": "Can the invented form be reduced to two factors?",
                "depends_on": ["d2"],
            }
        ],
        "risks": [
            {
                "key": "k1",
                "statement": "The invented risk.",
                "fallback": "The invented fallback.",
                "depends_on": ["d3"],
            }
        ],
        "agreements": [
            {
                "key": "w1",
                "text": "Discuss the invented plan before researching it.",
                "status": "proposed",
                "note": "invented standing label",
                "replaces": [old],
            }
        ],
        "glossary": [
            {
                "key": "g1",
                "term": "invented-term",
                "definition": "The invented meaning.",
                "aliases": ["invented alembic"],
                "basis": old,
            },
            {
                "key": "g2",
                "term": "invented-other",
                "definition": "Another invented meaning.",
            },
        ],
        "links": [
            ["q1", "depends-on", "d1"],
            {"src": "k1", "rel": "depends-on", "dst": "d2", "note": "invented note"},
        ],
    }
    payload.update(extra)
    return payload


# ---------------------------------------------------------------- the switch


def test_load_before_adoption_is_refused(tmp_path):
    imported(tmp_path)
    before = counts()
    path = write_file(tmp_path, batch({"ruling": {"id": "DQ-0001"}}))
    for apply in (False, True):
        body = load_file(path, code=5, apply=apply)
        assert body["error"]["code"] == "NOT_ADOPTED"
    assert counts() == before
    assert scalar("SELECT count(*) FROM records WHERE kind='ruling'") == 0


def test_dry_run_lists_the_keys_and_writes_nothing(adopted, tmp_path):
    before = counts()
    body = load_file(write_file(tmp_path, batch(adopted)))
    assert body["ok"] is True
    assert body["data"]["applied"] is False
    keys = body["data"]["keys"]
    assert sorted(keys) == ["d1", "d2", "d3", "g1", "g2", "k1", "q1", "r1", "w1"]
    assert keys["d1"].startswith("DSN-")
    assert counts() == before


def test_load_writes_every_section(adopted, tmp_path):
    before = counts()
    body = apply(write_file(tmp_path, batch(adopted)))
    keys = body["data"]["keys"]
    created = body["data"]["created"]
    assert created["rulings"] == 1
    assert created["decisions"] == 3
    assert created["questions"] == 1
    assert created["risks"] == 1
    assert created["agreements"] == 1
    assert created["glossary"] == 2
    assert created["links"] == 7
    after = counts()
    assert after["rulings"] == before["rulings"] + 1
    assert after["method_decisions"] == before["method_decisions"] + 3
    # The Ruling is a proposal, proposed in nothing (a load approves no text).
    ruling = rows("SELECT * FROM rulings WHERE rec_id=?", keys["r1"])[0]
    assert ruling["state"] == "proposed"
    text = rows("SELECT * FROM ruling_texts WHERE rec_id=?", keys["r1"])[0]
    assert (text["status"], text["action"]) == ("proposed", "create")
    assert text["proposed_in"] is None
    # The decided Decision: chosen, decided by the user, its standing stored.
    made = rows("SELECT * FROM method_decisions WHERE rec_id=?", keys["d1"])[0]
    assert (made["status"], made["decided_by"]) == ("decided", "user")
    assert made["provenance"] == "Invented provenance."
    words = rows(
        "SELECT * FROM user_words WHERE words_id=("
        "SELECT words_id FROM decision_answers WHERE rec_id=?)",
        keys["d1"],
    )[0]
    assert words["kind"] == "migrated"
    assert words["archive_ref"] == archive_id(adopted)
    assert words["standing"] == "invented standing label"
    assert words["said_at"] == "2026-01-02"
    assert words["quote"] is None
    assert words["relayed_by"] == "migration"
    # The open Decision and the agent-default one.
    opened = rows("SELECT * FROM method_decisions WHERE rec_id=?", keys["d2"])[0]
    assert (opened["status"], opened["decided_by"], opened["chosen"]) == (
        "open",
        None,
        None,
    )
    assert scalar(
        "SELECT recommended FROM decision_options WHERE rec_id=? AND label='y'",
        keys["d2"],
    ) == 1
    defaulted = rows("SELECT * FROM method_decisions WHERE rec_id=?", keys["d3"])[0]
    assert (defaulted["status"], defaulted["decided_by"]) == (
        "decided",
        "agent-default",
    )
    assert defaulted["method_ref"] == "Invented published method (2026)."
    # The links: the dependencies in the file, and the supersedes links.
    rels = {
        (r["src"], r["rel"], r["dst"]) for r in rows("SELECT src, rel, dst FROM links")
    }
    assert (keys["q1"], "depends-on", keys["d1"]) in rels
    assert (keys["k1"], "depends-on", keys["d2"]) in rels
    assert (keys["k1"], "depends-on", keys["d3"]) in rels
    assert (keys["d1"], "depends-on", keys["r1"]) in rels
    assert (keys["r1"], "supersedes", archive_id(adopted)) in rels
    assert (keys["d1"], "supersedes", archive_id(adopted)) in rels
    note = rows(
        "SELECT note FROM links WHERE src=? AND dst=?", keys["k1"], keys["d2"]
    )[0]
    assert note["note"] == "invented note"
    # The agreement is a proposal that replaces an old record.
    wa = rows("SELECT * FROM working_agreements WHERE wa_id=?", keys["w1"])[0]
    assert (wa["status"], wa["words_id"], wa["proposed_by"]) == (
        "proposed",
        None,
        f"agent:{AGENT}",
    )
    assert json.loads(wa["replaces_json"]) == [archive_id(adopted)]
    # One term rests on the archive record, the other is the agent's proposal.
    agreed = rows("SELECT * FROM glossary_terms WHERE id=?", keys["g1"])[0]
    assert (agreed["status"], agreed["agreed_by"]) == ("agreed", "relayed")
    assert agreed["basis_id"] == archive_id(adopted)
    proposed = rows("SELECT * FROM glossary_terms WHERE id=?", keys["g2"])[0]
    assert (proposed["status"], proposed["agreed_by"]) == ("proposed", None)
    # The audit line names the command and the group invoked.
    audit = (project_state_dir("mockid") / "events.jsonl").read_text(encoding="utf-8")
    ours = [
        json.loads(line)["payload"]["command"]
        for line in audit.splitlines()
        if '"command"' in line
    ]
    assert "methodology load" in ours


def test_the_same_file_again_skips_everything(adopted, tmp_path):
    path = write_file(tmp_path, batch(adopted))
    first = apply(path)["data"]
    before = counts()
    audit = project_state_dir("mockid") / "events.jsonl"
    before_audit = audit.read_bytes()
    second = apply(path)["data"]
    assert audit.read_bytes() == before_audit
    assert second["alreadyLoaded"] is True
    assert second["keys"] == first["keys"]
    assert second["links"] == first["links"]
    assert set(second["created"].values()) == {0}
    assert second["skipped"]["rulings"] == 1
    assert second["skipped"]["decisions"] == 3
    assert second["skipped"]["glossary"] == 2
    assert second["skipped"]["links"] == first["created"]["links"]
    assert counts() == before


def test_another_file_on_a_store_that_holds_a_load_is_refused(adopted, tmp_path):
    path = write_file(tmp_path, batch(adopted))
    first = apply(path)["data"]
    before = counts()
    edited = batch(adopted)
    edited["questions"][0]["text"] = "An invented question, reworded."
    other = write_file(tmp_path, edited, name="edited.yaml")
    for run_apply in (False, True):
        refused = load_file(other, code=5, apply=run_apply)
        assert refused["error"]["code"] == "LOAD_ALREADY_DONE"
        assert "--allow-second-load" in refused["error"]["remediation"]
        assert refused["error"]["details"]["loaded"] == [
            hashlib.sha256(path.read_bytes()).hexdigest()
        ]
    assert counts() == before
    assert scalar("SELECT count(*) FROM meta WHERE key LIKE 'load:%'") == 1
    # The exact file again is still the no-op it was.
    again = apply(path)["data"]
    assert again["alreadyLoaded"] is True and again["keys"] == first["keys"]
    assert counts() == before
    # The flag allows a second load, whose own marker then replays.
    extra = write_file(
        tmp_path,
        {"glossary": [{"term": "second-term", "definition": "Invented."}]},
        name="extra.yaml",
    )
    second = apply(extra, second=True)["data"]
    assert second["created"]["glossary"] == 1
    assert scalar("SELECT count(*) FROM meta WHERE key LIKE 'load:%'") == 2
    assert apply(extra)["data"]["alreadyLoaded"] is True
    assert apply(path)["data"]["alreadyLoaded"] is True


def test_a_failing_item_writes_nothing(adopted, tmp_path):
    payload = batch(adopted)
    payload["links"] = [["q1", "depends-on", "DSN-9999"]]
    before = counts()
    body = load_file(write_file(tmp_path, payload), code=3, apply=True)
    assert body["error"]["code"] == "ADDRESS_NOT_FOUND"
    assert counts() == before
    assert scalar("SELECT count(*) FROM meta WHERE key LIKE 'load:%'") == 0


def test_a_conflict_on_the_last_item_rolls_back_every_row(adopted, tmp_path):
    """The rows before the failing item are written inside the transaction,
    then the whole load rolls back: no record, no link, no marker."""
    first = apply(
        write_file(
            tmp_path,
            {"glossary": [{"term": "invented-term", "definition": "Invented."}]},
            name="term.yaml",
        )
    )
    assert first["data"]["created"]["glossary"] == 1
    before = counts()
    payload = batch(adopted)
    payload["glossary"][-1]["term"] = "invented-term"
    body = load_file(
        write_file(tmp_path, payload, name="clash.yaml"), code=5, second=True
    )
    assert body["error"]["code"] == "CONFLICT"
    assert counts() == before
    assert scalar("SELECT count(*) FROM meta WHERE key LIKE 'load:%'") == 1


def test_a_bad_option_on_the_last_item_writes_nothing(adopted, tmp_path):
    payload = batch(adopted)
    payload["glossary"][-1]["definition"] = ""
    before = counts()
    body = load_file(write_file(tmp_path, payload), code=2, apply=True)
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    assert counts() == before


# ---------------------------------------------------------------- the items


def only(payload, *keep):
    """The file with only the named sections (the rest dropped)."""
    return {name: payload[name] for name in keep}


def keys_values(keys, names):
    return [keys[name] for name in names]


def test_single_option_decided_is_allowed_and_open_is_not(adopted, tmp_path):
    payload = batch(adopted)
    payload["decisions"] = [
        {
            "key": "d1",
            "title": "Placeholder single",
            "question": "Which invented single option?",
            "options": [{"label": "only", "text": "The invented only option."}],
            "chosen": "only",
            "decided_by": "user",
            "words": {"quote": "the invented only option, verbatim"},
        }
    ]
    body = apply(write_file(tmp_path, only(payload, "decisions")))
    assert body["data"]["created"]["decisions"] == 1
    payload["decisions"][0]["chosen"] = None
    for field in ("decided_by", "words"):
        payload["decisions"][0].pop(field)
    before = counts()
    bad = load_file(
        write_file(tmp_path, only(payload, "decisions"), name="open.yaml"), code=2
    )
    assert bad["error"]["code"] == "USAGE_BAD_OPTION"
    assert counts() == before


def test_migrated_words_point_at_the_archive_only(adopted, tmp_path):
    payload = batch(adopted)
    # A record of this store that is not an archive record.
    live = apply(write_file(tmp_path, {"questions": [{"key": "q0", "text": "Q?"}]}))
    live_id = live["data"]["keys"]["q0"]
    payload["decisions"] = [payload["decisions"][0]]
    payload["decisions"][0]["words"]["migrated"]["archive"] = live_id
    body = load_file(
        write_file(tmp_path, only(payload, "rulings", "decisions")),
        code=2,
        apply=True,
        second=True,
    )
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    payload["decisions"][0]["words"]["migrated"]["archive"] = "DQ-9999"
    body = load_file(
        write_file(tmp_path, only(payload, "rulings", "decisions"), name="gone.yaml"),
        code=3,
        apply=True,
        second=True,
    )
    assert body["error"]["code"] == "ADDRESS_NOT_FOUND"


def test_the_ruling_cannot_be_approved_by_a_load(adopted, tmp_path):
    payload = batch(adopted)
    payload["rulings"][0]["approved"] = True
    body = load_file(write_file(tmp_path, payload), code=2)
    assert body["error"]["code"] == "USAGE_UNKNOWN_KEY"
    # Nor does a `chosen`/`decided_by` pair on a Ruling mean anything.
    payload = batch(adopted)
    payload["rulings"][0]["chosen"] = "a"
    body = load_file(write_file(tmp_path, payload), code=2)
    assert body["error"]["code"] == "USAGE_UNKNOWN_KEY"


def test_decided_by_needs_its_evidence(adopted, tmp_path):
    payload = batch(adopted)
    default = dict(payload["decisions"][2])
    default.pop("method_ref")
    body = load_file(write_file(tmp_path, {"decisions": [default]}), code=2)
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    default["method_ref"] = "Invented method."
    default["words"] = {"quote": "invented words"}
    body = load_file(
        write_file(tmp_path, {"decisions": [default]}, name="both.yaml"), code=2
    )
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    by_user = dict(payload["decisions"][0])
    by_user.pop("words")
    body = load_file(
        write_file(tmp_path, {"decisions": [by_user]}, name="nowords.yaml"), code=2
    )
    assert body["error"]["code"] == "USAGE_BAD_OPTION"


def test_a_choice_is_checked_against_the_option(adopted, tmp_path):
    payload = batch(adopted)
    payload["decisions"] = [
        {
            "key": "d1",
            "title": "Placeholder choice",
            "question": "Which invented choice?",
            "options": [
                {"label": "a", "text": "Invented a."},
                {"label": "b", "text": "Invented b."},
            ],
            "chosen": "a",
            "decided_by": "user",
            "words": {
                "choice": {
                    "question": "Which invented choice? DSN-0001",
                    "shown": [
                        {"label": "a", "description": "Invented a.", "act": "a"},
                        {"label": "b", "description": "Invented b.", "act": "b"},
                    ],
                    "selected": "b",
                }
            },
        }
    ]
    before = counts()
    body = load_file(
        write_file(tmp_path, only(payload, "decisions")), code=7, apply=True
    )
    assert body["error"]["code"] == "CHOICE_MISMATCH"
    assert counts() == before


def test_agreements_and_terms_keep_the_agent_out_of_the_user_s_words(
    adopted, tmp_path
):
    payload = batch(adopted)
    payload["agreements"] = [
        {"key": "w1", "text": "The invented agreement.", "status": "proposed"},
    ]
    payload["glossary"] = [
        {"key": "g1", "term": "invented-one", "definition": "Invented one."},
        {"key": "g2", "term": "invented-two", "definition": "Invented two."},
    ]
    # An agreed agreement needs the user's words.
    payload["agreements"][0]["status"] = "agreed"
    body = load_file(write_file(tmp_path, payload), code=2)
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    payload["agreements"][0]["words"] = {"quote": "invented agreement words"}
    body = apply(write_file(tmp_path, payload, name="agreed.yaml"))
    keys = body["data"]["keys"]
    wa = rows("SELECT * FROM working_agreements WHERE wa_id=?", keys["w1"])[0]
    assert wa["status"] == "agreed"
    words = rows("SELECT * FROM user_words WHERE words_id=?", wa["words_id"])[0]
    assert (words["kind"], words["quote"]) == ("quote", "invented agreement words")
    # With no basis and no words, a term is the agent's proposal.
    for term in keys_values(keys, ("g1", "g2")):
        row = rows("SELECT * FROM glossary_terms WHERE id=?", term)[0]
        assert (row["status"], row["agreed_by"], row["words_id"]) == (
            "proposed",
            None,
            None,
        )


def test_sources_are_read_and_loaded_once(adopted, tmp_path):
    note = tmp_path / "notes" / "placeholder.md"
    write(note, "# Placeholder note\n\nInvented.\n")
    payload = batch(adopted)
    payload["decisions"] = [dict(payload["decisions"][0])]
    payload["decisions"][0]["sources"] = [{"kind": "markdown", "target": str(note)}]
    path = write_file(tmp_path, only(payload, "rulings", "decisions"))
    body = apply(path)
    keys = body["data"]["keys"]
    assert body["data"]["created"]["sources"] == 1
    refs = rows("SELECT * FROM source_refs WHERE rec_id=?", keys["d1"])
    assert len(refs) == 1
    assert refs[0]["kind"] == "markdown"
    assert refs[0]["content_sha256"]
    again = apply(path)["data"]
    assert again["created"]["sources"] == 0
    assert len(rows("SELECT * FROM source_refs WHERE rec_id=?", keys["d1"])) == 1


# ---------------------------------------------------------------- the file


def test_unknown_top_level_keys_are_refused(adopted, tmp_path):
    payload = batch(adopted)
    payload["rulez"] = []
    body = load_file(write_file(tmp_path, payload), code=2)
    assert body["error"]["code"] == "USAGE_UNKNOWN_KEY"


def test_a_key_given_twice_is_refused(adopted, tmp_path):
    path = tmp_path / "dup.yaml"
    path.write_text(
        'questions:\n  - key: q1\n    key: q2\n    text: "One?"\n',
        encoding="utf-8",
    )
    before = counts()
    body = load_file(path, code=2, apply=True)
    assert body["error"]["code"] == "USAGE_DUPLICATE_KEY"
    assert counts() == before
    # One `key` for two items is the load's own check.
    path.write_text(
        'questions:\n  - {key: q1, text: "One?"}\n'
        '  - {key: q1, text: "Two?"}\n',
        encoding="utf-8",
    )
    body = load_file(path, code=2, apply=True)
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    assert counts() == before


def test_yaml_files_are_regular_utf8(adopted, tmp_path):
    latin = tmp_path / "latin.yaml"
    latin.write_bytes("questions: [{key: q1, text: 'caf\xe9'}]\n".encode("latin-1"))
    body = load_file(latin, code=2)
    assert body["error"]["code"] == "USAGE_NOT_UTF8"
    fifo = tmp_path / "pipe.yaml"
    os.mkfifo(fifo)
    body = load_file(fifo, code=2)
    assert body["error"]["code"] == "USAGE_NOT_A_FILE"
    body = load_file(tmp_path, code=2)
    assert body["error"]["code"] == "USAGE_NOT_A_FILE"


def test_an_unpaired_surrogate_is_a_typed_error(adopted, tmp_path):
    path = tmp_path / "surrogate.yaml"
    path.write_bytes(b'questions: [{key: q1, text: "\\uD800"}]\n')
    before = counts()
    body = load_file(path, code=2, apply=True)
    assert body["error"]["code"] == "USAGE_BAD_TEXT"
    assert counts() == before


def test_both_names_write_the_records(adopted, tmp_path):
    payload = {"questions": [{"key": "q1", "text": "An invented question?"}]}
    body = apply(write_file(tmp_path, payload), name="discuss")
    assert body["data"]["keys"]["q1"].startswith("QST-")
    audit = (project_state_dir("mockid") / "events.jsonl").read_text(encoding="utf-8")
    ours = [
        json.loads(line)["payload"]["command"]
        for line in audit.splitlines()
        if '"command"' in line
    ]
    assert "discuss load" in ours


# ---------------------------------------------------------------- the fixes (C10a)


def user_words(said_at_only=False):
    return rows("SELECT kind, quote, standing, archive_ref, said_at FROM user_words")


def mutate_meta(key, value):
    conn = sqlite3.connect(store_path("mockid"))
    try:
        conn.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(value), key))
        conn.commit()
    finally:
        conn.close()


def one_decision(**extra):
    """A one-option decided Decision on the fixtures' archive record."""
    made = {
        "key": "d1",
        "title": "Placeholder decision",
        "question": "Which invented option?",
        "options": [{"label": "a", "text": "The invented option."}],
        "chosen": "a",
        "decided_by": "user",
        "words": {"quote": "the invented option, verbatim"},
    }
    made.update(extra)
    return {"decisions": [made]}


def test_a_standing_is_never_the_user_s_words_for_an_agreement_or_a_term(
    adopted, tmp_path
):
    """`words.migrated` is the standing of an old Decision only."""
    old = archive_id(adopted)
    standing = {"migrated": {"archive": old, "standing": "invented standing"}}
    for name, section in (
        (
            "agreements",
            [
                {
                    "key": "w1",
                    "text": "The invented agreement.",
                    "status": "agreed",
                    "words": standing,
                }
            ],
        ),
        (
            "glossary",
            [
                {
                    "key": "g1",
                    "term": "invented-term",
                    "definition": "The invented meaning.",
                    "words": standing,
                }
            ],
        ),
    ):
        before = counts()
        body = load_file(
            write_file(tmp_path, {name: section}, name=f"{name}.yaml"),
            code=2,
            apply=True,
        )
        assert body["error"]["code"] == "USAGE_BAD_OPTION", body
        assert counts() == before
    assert scalar("SELECT count(*) FROM user_words WHERE kind='migrated'") == 0


def test_an_agreed_agreement_or_term_needs_the_user_s_own_words(adopted, tmp_path):
    """Agreed still works on a quote; a term also on an archive basis."""
    payload = {
        "agreements": [
            {
                "key": "w1",
                "text": "The invented agreement.",
                "status": "agreed",
                "words": {"quote": "the invented agreement words"},
            }
        ],
        "glossary": [
            {
                "key": "g1",
                "term": "invented-term",
                "definition": "The invented meaning.",
                "basis": archive_id(adopted),
            }
        ],
    }
    body = apply(write_file(tmp_path, payload))
    keys = body["data"]["keys"]
    wa = rows("SELECT * FROM working_agreements WHERE wa_id=?", keys["w1"])[0]
    assert wa["status"] == "agreed"
    term = rows("SELECT * FROM glossary_terms WHERE id=?", keys["g1"])[0]
    assert (term["status"], term["agreed_by"]) == ("agreed", "relayed")


def test_a_replay_needs_the_whole_sha256_not_its_first_12_characters(
    adopted, tmp_path
):
    path = write_file(tmp_path, one_decision())
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    first = apply(path)["data"]
    assert first["sha256"] == sha and len(sha) == 64
    marker = rows("SELECT key, value FROM meta WHERE key LIKE 'load:%'")[0]
    assert marker["key"] == f"load:{sha[:12]}"
    stored = json.loads(marker["value"])
    assert stored["sha256"] == sha
    # The same 12 characters with another digest is another file: no replay.
    mutate_meta(marker["key"], {**stored, "sha256": "0" * 64})
    before = counts()
    body = load_file(path, code=5, apply=True)
    assert body["error"]["code"] == "CONFLICT"
    assert counts() == before
    # And the untouched file is still a replay.
    mutate_meta(marker["key"], stored)
    again = apply(path)["data"]
    assert again["alreadyLoaded"] is True
    assert set(again["created"].values()) == {0}


def test_supersedes_points_at_an_archive_record_and_nowhere_else(adopted, tmp_path):
    """A per-record supersedes and a top-level one both name the archive."""
    live = apply(
        write_file(
            tmp_path,
            {"questions": [{"key": "q0", "text": "An invented question?"}]},
            name="live.yaml",
        )
    )["data"]["keys"]["q0"]
    before = counts()
    body = load_file(
        write_file(
            tmp_path,
            {
                "questions": [
                    {"key": "q1", "text": "Another invented?", "supersedes": [live]}
                ]
            },
            name="record.yaml",
        ),
        code=2,
        apply=True,
        second=True,
    )
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    body = load_file(
        write_file(
            tmp_path,
            {
                "questions": [{"key": "q1", "text": "Another invented?"}],
                "links": [["q1", "supersedes", live]],
            },
            name="link.yaml",
        ),
        code=2,
        apply=True,
        second=True,
    )
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    assert counts() == before
    # A record made in the same file is refused too.
    body = load_file(
        write_file(
            tmp_path,
            {
                "questions": [
                    {"key": "q1", "text": "One invented?"},
                    {"key": "q2", "text": "Two invented?", "supersedes": ["q1"]},
                ]
            },
            name="batch.yaml",
        ),
        code=2,
        apply=True,
        second=True,
    )
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    assert counts() == before


def test_a_choice_shows_the_decisions_own_option_text(adopted, tmp_path):
    def payload(shown):
        return {
            "decisions": [
                {
                    "key": "d1",
                    "title": "Placeholder choice",
                    "question": "Which invented option?",
                    "options": [{"label": "a", "text": "Invented enable checks."}],
                    "chosen": "a",
                    "decided_by": "user",
                    "words": {
                        "choice": {
                            "question": "Which invented option?",
                            "shown": [{"label": "a", "description": shown, "act": "a"}],
                            "selected": "a",
                        }
                    },
                }
            ]
        }

    before = counts()
    body = load_file(
        write_file(tmp_path, payload("Invented disable checks."), name="other.yaml"),
        code=7,
        apply=True,
    )
    assert body["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    assert counts() == before
    body = apply(
        write_file(tmp_path, payload("Invented enable checks."), name="same.yaml")
    )
    made = rows(
        "SELECT * FROM method_decisions WHERE rec_id=?", body["data"]["keys"]["d1"]
    )
    assert made[0]["chosen"]
    answer = rows(
        "SELECT words_id FROM decision_answers WHERE rec_id=?", made[0]["rec_id"]
    )
    words = rows(
        "SELECT kind, shown_json FROM user_words WHERE words_id=?",
        answer[0]["words_id"],
    )[0]
    assert words["kind"] == "choice"
    assert "Invented enable checks." in words["shown_json"]


def test_an_alias_that_already_names_another_record_is_a_conflict(adopted, tmp_path):
    """The alias insert is strict: a stale row rolls the load back."""
    path = write_file(tmp_path, {"questions": [{"key": "q1", "text": "One?"}]})
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    apply(path)
    conn = sqlite3.connect(store_path("mockid"))
    try:
        # The marker goes (as by a hand edit); the alias stays.
        conn.execute("DELETE FROM meta WHERE key=?", (f"load:{sha[:12]}",))
        conn.commit()
    finally:
        conn.close()
    before = counts()
    body = load_file(path, code=5, apply=True)
    assert body["error"]["code"] == "CONFLICT"
    assert counts() == before


def test_a_refused_load_creates_no_store(tmp_path):
    """NOT_ADOPTED before a store is opened for writing, dry run or apply."""
    registered_vault(tmp_path)
    assert not store_path("mockid").exists()
    path = write_file(tmp_path, one_decision())
    for apply_it in (False, True):
        body = load_file(path, code=5, apply=apply_it)
        assert body["error"]["code"] == "NOT_ADOPTED"
        assert not store_path("mockid").exists()


def test_a_malformed_file_is_a_typed_error_not_a_traceback(adopted, tmp_path):
    before = counts()
    # A mapping key that is not text.
    numbered = tmp_path / "numbered.yaml"
    numbered.write_text("1: []\nquestions: []\n", encoding="utf-8")
    body = load_file(numbered, code=2, apply=True)
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    # A YAML alias that reaches its own container.
    cyclic = tmp_path / "cyclic.yaml"
    cyclic.write_text(
        'questions:\n  - &item\n    key: q1\n    text: "One?"\n    sources: *item\n',
        encoding="utf-8",
    )
    body = load_file(cyclic, code=2, apply=True)
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    # Source fields of the wrong type, before source creation.
    for source in (
        {"kind": None, "target": "notes/placeholder.md"},
        {"kind": "markdown", "target": "notes/placeholder.md", "anchor": ["x"]},
        {"kind": "document", "target": "DOC-0001", "version": "one"},
        {"kind": "zotero", "target": "ABCD2345", "title": ["x"], "citation": "c"},
    ):
        payload = one_decision()
        payload["decisions"][0]["sources"] = [source]
        body = load_file(
            write_file(tmp_path, payload, name="source.yaml"), code=2, apply=True
        )
        assert body["error"]["code"] == "USAGE_BAD_OPTION", source
    assert counts() == before


def test_a_migrated_standing_keeps_its_date(adopted, tmp_path):
    old = archive_id(adopted)

    def with_words(words):
        return one_decision(
            words={
                **words,
                "migrated": {"archive": old, "standing": "invented standing"},
            }
        )

    # The date beside `migrated` is stored.
    outer = with_words({"said_at": "2026-02-03"})
    apply(write_file(tmp_path, outer, name="outer.yaml"))
    words = rows("SELECT said_at FROM user_words WHERE kind='migrated'")
    assert [row["said_at"] for row in words] == ["2026-02-03"]
    # The date inside it is stored too.
    inside = one_decision(
        words={"migrated": {"archive": old, "standing": "x", "said_at": "2026-04-05"}}
    )
    apply(write_file(tmp_path, inside, name="inner.yaml"), second=True)
    assert "2026-04-05" in [
        row["said_at"] for row in rows("SELECT said_at FROM user_words")
    ]
    # Two different dates are a usage error, and nothing is written.
    before = counts()
    conflicting = one_decision(
        words={
            "migrated": {"archive": old, "standing": "x", "said_at": "2026-04-05"},
            "said_at": "2026-04-06",
        }
    )
    body = load_file(
        write_file(tmp_path, conflicting, name="clash.yaml"),
        code=2,
        apply=True,
        second=True,
    )
    assert body["error"]["code"] == "USAGE_BAD_OPTION"
    assert counts() == before


def test_option_labels_are_stripped_for_every_match(adopted, tmp_path):
    payload = {
        "decisions": [
            {
                "key": "d1",
                "title": "Placeholder open",
                "question": "Which invented option?",
                "options": [
                    {"label": " A ", "text": "Invented A."},
                    {"label": "b", "text": "Invented B."},
                ],
                "recommend": "a",
            },
            {
                "key": "d2",
                "title": "Placeholder decided",
                "question": "Which invented chosen?",
                "options": [{"label": " A ", "text": "Invented A."}],
                "chosen": " a ",
                "decided_by": "user",
                "words": {"quote": "the invented a"},
            },
        ]
    }
    keys = apply(write_file(tmp_path, payload))["data"]["keys"]
    labels = [
        row["label"]
        for row in rows(
            "SELECT label FROM decision_options WHERE rec_id=?", keys["d1"]
        )
    ]
    assert sorted(labels) == ["A", "b"]
    assert scalar(
        "SELECT recommended FROM decision_options WHERE rec_id=? AND label='A'",
        keys["d1"],
    ) == 1
    decided = rows("SELECT chosen FROM method_decisions WHERE rec_id=?", keys["d2"])[0]
    assert rows("SELECT label FROM decision_options WHERE option_id=?",
                decided["chosen"])[0]["label"] == "A"


def test_a_dry_run_reads_the_research_index_without_refreshing_it(adopted, tmp_path):
    data("reindex")
    path = index_path(vault_id())
    before = (path.stat().st_mtime_ns, path.stat().st_size)
    before_files = sorted(p.name for p in path.parent.iterdir())
    payload = one_decision(
        sources=[
            {
                "kind": "plan-material",
                "plan_part": "plan",
                "target": "PLAN-900A",
            }
        ]
    )
    body = load_file(write_file(tmp_path, payload), code=4)
    assert body["data"]["created"]["sources"] == 1
    assert (path.stat().st_mtime_ns, path.stat().st_size) == before
    assert sorted(p.name for p in path.parent.iterdir()) == before_files
    applied = apply(write_file(tmp_path, payload, name="applied.yaml"))
    assert applied["data"]["created"]["sources"] == 1
    assert scalar("SELECT count(*) FROM source_refs") == 1


def test_inbox_does_not_list_a_migrated_standing_as_the_user_s_answer(
    adopted, tmp_path
):
    """A loaded Decision's migrated standing is not the user's words: the
    agent's `inbox` lists the user's own words only, and its cursor still
    moves past the standing."""
    since = scalar("SELECT max(words_id) FROM user_words")
    apply(write_file(tmp_path, only(batch(adopted), "rulings", "decisions")))
    migrated = scalar(
        "SELECT max(words_id) FROM user_words WHERE kind='migrated'"
    )
    assert migrated is not None and migrated > since
    result = invoke("methodology", "inbox", "--since", str(since), "--json")
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)["data"]
    assert body["answers"] == []
    assert body["cursor"] == migrated


@pytest.mark.parametrize("write_changes", [False, True])
def test_load_produced_links_validate_the_plan_and_source(
    adopted, tmp_path, write_changes
):
    from expnote.research.annotation_store import AnnotationStore

    plan = "PLAN-900A"
    with AnnotationStore.open("mockid") as store:
        store.conn.execute("DELETE FROM plan_exemptions WHERE note_id=?", (plan,))
    requested = invoke(
        "methodology", "plan", "request", plan, "--quote", "Please run this study.",
        "--agent", AGENT, "--apply", "--json",
    )
    assert requested.exit_code == 0, requested.output
    note = write(tmp_path / "citation.md", "# Placeholder citation")

    def record(source):
        result = invoke(
            "methodology", "finding", "add", "--statement", "The measures agreed.",
            "--grade", "toy", "--source", json.dumps(source), "--agent", AGENT,
            "--apply", "--json",
        )
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)["data"]["finding"]["id"]

    unsupported = record({"kind": "markdown", "target": str(note)})
    supported = record({
        "kind": "plan-material", "plan_part": "result", "target": "RES-PLAN-900A",
    })

    def load(finding, code, plan_id=plan):
        path = write_file(tmp_path, {"links": [[plan_id, "produced", finding]]})
        return load_file(path, apply=write_changes, code=code, second=True)

    before = counts()
    assert load(unsupported, 2)["error"]["code"] == "FINDING_NEEDS_PLAN_SOURCE"
    assert counts() == before
    assert load(supported, 0 if write_changes else 4)["ok"]
    exempt_plan = "PLAN-900B"
    with AnnotationStore.open("mockid") as store:
        store.conn.execute(
            "INSERT OR IGNORE INTO plan_exemptions VALUES (?,?)",
            (exempt_plan, "2026-01-02"),
        )
    assert load(unsupported, 5, exempt_plan)["error"]["code"] == "PLAN_EXEMPT"


def test_load_preview_rejects_deleted_result_without_refreshing_index(
    adopted, tmp_path
):
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.registry import open_project

    plan = "PLAN-900A"
    with AnnotationStore.open("mockid") as store:
        store.conn.execute("DELETE FROM plan_exemptions WHERE note_id=?", (plan,))
    requested = invoke(
        "methodology", "plan", "request", plan, "--quote", "Please run this study.",
        "--agent", AGENT, "--apply", "--json",
    )
    assert requested.exit_code == 0, requested.output
    added = invoke(
        "methodology", "finding", "add", "--statement", "The measures agreed.",
        "--grade", "toy", "--source", json.dumps(
            {"kind": "plan-material", "plan_part": "result", "target": "RES-PLAN-900A"}
        ), "--agent", AGENT, "--apply", "--json",
    )
    assert added.exit_code == 0, added.output
    finding = json.loads(added.stdout)["data"]["finding"]["id"]
    data("reindex")
    idx = index_path(vault_id())
    before = (idx.stat().st_mtime_ns, idx.stat().st_size)
    before_files = sorted(p.name for p in idx.parent.iterdir())
    project_dir = open_project("mockid").resolved.project_dir
    result_file = next(
        p for p in project_dir.rglob("*.md")
        if "id: RES-PLAN-900A" in p.read_text(encoding="utf-8")
    )
    result_file.unlink()
    path = write_file(tmp_path, {"links": [[plan, "produced", finding]]})
    preview = load_file(path, apply=False, code=2)
    assert preview["error"]["code"] == "FINDING_NEEDS_PLAN_SOURCE"
    assert (idx.stat().st_mtime_ns, idx.stat().st_size) == before
    assert sorted(p.name for p in idx.parent.iterdir()) == before_files
    # Even a damaged on-disk index must not break or be touched by preview.
    idx.write_bytes(b"corrupt")
    preview_corrupt = load_file(path, apply=False, code=2)
    assert preview_corrupt["error"]["code"] == "FINDING_NEEDS_PLAN_SOURCE"
    assert idx.read_bytes() == b"corrupt"
    applied = load_file(path, apply=True, code=2)
    assert applied["error"]["code"] == "FINDING_NEEDS_PLAN_SOURCE"
