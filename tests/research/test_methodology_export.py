"""The export bundle (section 11): `export-dir`, `export`, the bundle a user's
round close writes, `restore-export`, and `promote` copying METHODOLOGY.md.

The store here holds what an adopted project holds: two topics, old records
the archive keeps, loaded Rulings and Decisions (one with a migrated
standing), decisions the user answered with a quote and with a dialog,
Findings with sources, a Question, a Risk, working agreements, glossary terms
with the user's words, a closed round with the user's close words, a published
batch with its instruction, replies, and documents with more than one version.

Every id, title and sentence here is invented placeholder text.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path

import pytest
import yaml
from readkit import invoke, register
from test_adopt import AGENT, WORDS, world
from test_discussion_v3 import AUTHOR, web
from test_discussions import command

from expnote.research import methodology_store as ms
from expnote.research.annotation_store import (
    SCHEMA_VERSION,
    AnnotationStore,
    store_path,
)
from expnote.research.errors import ResearchError
from expnote.research.writeback import project_state_dir
from expnote.workspace import config_home

EXPORTED_AT = "2026-02-03T04:05:06Z"
BUNDLE_FILES = ("MANIFEST.json", "METHODOLOGY.md", "records.jsonl")
LOCK_FILE = ".expnote-export.lock"


# ---- helpers ----------------------------------------------------------------------


def m(*args, code=0, project=None, name="methodology"):
    extra = ["--project", project] if project else []
    result = invoke(name, *args, *extra, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def w(*args, code=0, project=None, name="methodology"):
    return m(*args, "--agent", AGENT, "--apply", code=code, project=project, name=name)


def applied(*args, code=0, project=None, name="methodology"):
    """A write that names no agent (a setting, an export, a round open)."""
    extra = ["--project", project] if project else []
    result = invoke(name, *args, *extra, "--apply", "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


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


def words_of(words_id):
    return rows("SELECT * FROM user_words WHERE words_id=?", words_id)[0]


def open_round(topic="toy"):
    """The number of the topic's open round, as the page shows it."""
    return scalar(
        "SELECT round_no FROM discussion_rounds WHERE topic_id=? AND status='open'",
        topic,
    )


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def load_file(tmp_path, payload):
    path = tmp_path / "load.yaml"
    path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return path


def loaded_payload(old):
    """A small batch: a proposed Ruling and a decision on a migrated standing."""
    return {
        "rulings": [
            {
                "key": "r1",
                "set": "subject",
                "title": "Placeholder ruling",
                "text": "The placeholder subject of the invented method.",
                "reason": "Invented reason.",
            }
        ],
        "decisions": [
            {
                "key": "d1",
                "title": "Placeholder migrated decision",
                "question": "Which invented migrated option?",
                "options": [
                    {"label": "a", "text": "First invented option."},
                    {"label": "b", "text": "Second invented option."},
                ],
                "chosen": "a",
                "decided_by": "user",
                "words": {
                    "migrated": {
                        "archive": old,
                        "standing": "invented migrated standing",
                        "said_at": "2026-01-02",
                    }
                },
                "reasons": "Invented reasons.",
                "depends_on": ["r1"],
            }
        ],
        "questions": [
            {"key": "q1", "text": "Can the invented form be reduced?"}
        ],
        "risks": [
            {
                "key": "k1",
                "statement": "The invented risk.",
                "fallback": "The invented fallback.",
            }
        ],
        "agreements": [
            {
                "key": "w1",
                "text": "Discuss the invented plan before researching it.",
                "status": "proposed",
                "note": "invented standing",
            }
        ],
        "glossary": [
            {
                "key": "g1",
                "term": "invented-term",
                "definition": "The invented meaning.",
                "aliases": ["invented alembic"],
            }
        ],
        "links": [["q1", "depends-on", "d1"]],
    }


DIALOG = {
    "question": "Which invented dialog option?",
    "description": "The invented dialog description.",
    "shown": [
        {"label": "Keep", "description": "Keep the invented option.", "act": "Keep"},
        {"label": "Drop", "act": "Drop"},
    ],
    "selected": "Keep",
}


def add_extras(tmp_path, made):
    """The new model's rows a real adopted project holds, on top of the load."""
    # A Decision the user answered with their own sentence.
    dsn = w(
        "decision", "new", "--title", "Placeholder quoted decision",
        "--question", "Which invented quoted option?", "--option",
        "a=First invented option", "--option", "b=Second invented option",
    )["data"]["decision"]["id"]  # fmt: skip
    w(
        "decision", "answer", dsn, "--option", "a",
        "--quote", "Take the first invented option.",
    )  # fmt: skip
    # A Decision the user answered in a terminal dialog with a description.
    other = w(
        "decision", "new", "--title", "Placeholder dialog decision",
        "--question", "Which invented dialog option?", "--option",
        "Keep=Keep the invented option.", "--option", "Drop=Drop the invented option.",
    )["data"]["decision"]["id"]  # fmt: skip
    w(
        "decision", "answer", other, "--option", "Keep",
        "--choice", json.dumps(DIALOG),
    )  # fmt: skip
    # A Decision answered in a dialog that had no description: its shown
    # options are stored as a plain list.
    plain = w(
        "decision", "new", "--title", "Placeholder plain dialog decision",
        "--question", "Which invented plain option?", "--option",
        "a=First plain invented option.", "--option", "b=Second plain invented option.",
    )["data"]["decision"]["id"]  # fmt: skip
    w(
        "decision", "answer", plain, "--option", "a", "--choice",
        json.dumps({
            "question": "Which invented plain option?",
            "shown": [
                {"label": "a", "act": "a"},
                {"label": "b", "act": "b"},
            ],
            "selected": "a",
        }),
    )  # fmt: skip
    # A Finding with two sources, a Question and a Risk linked to it.
    note = write(tmp_path / "notes" / "placeholder.md", "# Note\n\nInvented.\n")
    doc_id = scalar("SELECT doc_id FROM discussion_docs ORDER BY doc_id LIMIT 1")
    fnd = w(
        "finding", "add", "--statement", "Placeholder finding statement.",
        "--grade", "toy", "--source",
        json.dumps({"kind": "markdown", "target": str(note)}),
        "--source", json.dumps({"kind": "document", "target": doc_id, "version": 1}),
        "--supports", dsn,
    )["data"]["finding"]["id"]  # fmt: skip
    w("question", "new", "--text", "Invented question?", "--raised-in", "toy")
    w(
        "risk", "add", "--statement", "Invented risk.", "--fallback",
        "Invented fallback.", "--depends-on", dsn,
    )  # fmt: skip
    # A proposed term (the user agrees to it after adoption: a project-level
    # term is the methodology glossary's, ruled on there).
    respond(
        tmp_path,
        {
            "glossary": [
                {
                    "term": "invented-agreed",
                    "definition": "The invented agreed meaning.",
                    "level": "project",
                }
            ]
        },
    )
    # A second version of a document.
    target = scalar("SELECT doc_id FROM discussion_docs ORDER BY doc_id LIMIT 1")
    second = write(
        tmp_path / "notes" / "v2.md",
        "# Placeholder\n\n" + AUTHOR + "\n## 1 Part\n\nSecond invented version.\n",
    )
    w(
        "doc", "publish", "--new-version", target, "--from", str(second),
        "--note", "Invented second version.",
    )  # fmt: skip
    # A reply to a published annotation.
    with AnnotationStore.open("mockid") as store, store.transaction():
        ann = store.conn.execute(
            "SELECT * FROM annotations WHERE visibility='published' "
            "ORDER BY number LIMIT 1"
        ).fetchone()
        store.reply(
            ann["id"],
            expected_version=ann["version_sha256"],
            expected_ann_version=ann["version"],
            body="An invented reply.",
            author_model=AGENT,
        )
    # A batch instruction on the published batch, in the user's words.
    batch = scalar(
        "SELECT batch_id FROM review_batches WHERE status='published' "
        "ORDER BY batch_id LIMIT 1"
    )
    with AnnotationStore.open("mockid") as store, store.transaction():
        words_id = ms.record_words(
            store, ms.clicked("publish", quote="Publish the invented batch.")
        )
        store.conn.execute(
            "INSERT INTO batch_instructions(batch_id, action_key, instruction, "
            "words_id, status, created_at) VALUES(?,?,?,?,?,?)",
            (batch, "rewrite", "Invented instruction.", words_id, "open",
             "2026-01-03T00:00:00"),
        )
    # The user closes the open round on their own words.
    m("round", "open", "--topic", "toy", "--apply")
    w(
        "round", "close", "--topic", "toy",
        "--quote", "Close the invented round.",
        "--note", "Invented close note.",
    )
    return dict(dsn=dsn, other=other, fnd=fnd, doc_id=doc_id, batch=batch)


def respond(tmp_path, payload):
    """A respond file, applied by the test agent."""
    path = tmp_path / "respond.yaml"
    path.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    body = m(
        "respond", str(path), "--topic", "toy", "--agent", AGENT, "--apply",
    )  # fmt: skip
    assert body["ok"], body
    return body


def finish(tmp_path):
    """The user's acts on the loaded proposals (after the load)."""
    term = rows(
        "SELECT id, version FROM glossary_terms WHERE term='invented-agreed'"
    )[0]
    w(
        "glossary", "agree", term["id"], "--expected-version", str(term["version"]),
        "--quote", "Agree to the invented term.",
    )  # fmt: skip
    agreement = rows(
        "SELECT wa_id, text FROM working_agreements WHERE status='proposed' "
        "ORDER BY wa_id LIMIT 1"
    )[0]
    w(
        "agreement", "approve", agreement["wa_id"], "--expected-text",
        agreement["text"], "--quote", "Agree to the invented agreement.",
    )  # fmt: skip


@pytest.fixture
def rich(tmp_path):
    """An adopted store with the records and the load of a real project.

    The new model's rows are written before adoption (the old `decision
    answer` command is retired once a project is adopted; answering a `DSN-`
    goes through `respond answers` there, section (n)), then the project is
    adopted and the load runs.
    """
    made = world(tmp_path)
    made["extras"] = add_extras(tmp_path, made)
    body = command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    assert body["ok"], body
    path = load_file(tmp_path, loaded_payload(made["ruling"]["id"]))
    w("load", str(path))
    finish(tmp_path)
    return made


def bundle_files(directory: Path) -> dict[str, bytes]:
    """The bundle's files, the export lock (beside them) left out."""
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in sorted(Path(directory).rglob("*"))
        if path.is_file() and path.name != LOCK_FILE
    }


def manifest_of(directory: Path) -> dict:
    return json.loads((Path(directory) / "MANIFEST.json").read_text("utf-8"))


def second_project(tmp_path):
    """A brand-new (empty) project in the same vault: `second`."""
    from minivault import PROFILE_FIXTURE

    root = tmp_path / "vault"
    project = root / "10 Projects" / "Second"
    project.mkdir(parents=True)
    text = PROFILE_FIXTURE.read_text(encoding="utf-8").replace(
        'project_id: "mockid"', 'project_id: "second"'
    )
    (project / PROFILE_FIXTURE.name).write_text(text, encoding="utf-8")
    register(root, project)
    invoke("project", "use", "mockid", "--json")
    return "second"


def export_dir_of():
    return scalar("SELECT value FROM meta WHERE key='export_dir'")


# ---- the setting (11.1) -----------------------------------------------------------


def test_export_dir_is_kept_in_the_store_and_must_lie_outside_the_vault(rich, tmp_path):
    config = config_home() / "projects.toml"
    before = config.read_bytes()
    shown = m("export-dir")["data"]
    assert shown["exportDir"] is None
    # Inside the vault: refused, whichever way the path spells it.
    inside = tmp_path / "vault" / "exported"
    refused = m("export-dir", "--set", str(inside), code=2)
    assert refused["error"]["code"] == "USAGE_PATH_INSIDE_VAULT"
    link = tmp_path / "shortcut"
    link.symlink_to(inside)
    refused = m("export-dir", "--set", str(link), code=2)
    assert refused["error"]["code"] == "USAGE_PATH_INSIDE_VAULT"
    assert export_dir_of() is None
    # Outside: a dry run writes nothing and exits 4.
    outside = tmp_path / "bundle-a"
    preview = m("export-dir", "--set", str(outside), code=4)["data"]
    assert preview["exportDir"] == str(outside)
    assert export_dir_of() is None
    applied_dir = applied("export-dir", "--set", str(outside))["data"]
    assert applied_dir["exportDir"] == str(outside)
    assert export_dir_of() == str(outside)
    # The store holds it; projects.toml is untouched.
    assert config.read_bytes() == before
    assert m("export-dir")["data"]["exportDir"] == str(outside)
    assert not outside.exists()
    cleared = applied("export-dir", "--clear")["data"]
    assert cleared["exportDir"] is None and export_dir_of() is None
    assert m("export-dir", "--clear", code=4)["data"]["applied"] is False


# ---- the bundle (11.3) ------------------------------------------------------------


def test_the_bundle_carries_every_file_and_the_manifest_hashes(rich, tmp_path):
    bundle = tmp_path / "bundle-a"
    body = applied("export-dir", "--set", str(bundle))["data"]
    assert body["exportDir"] == str(bundle)
    dry = m("export", "--exported-at", EXPORTED_AT, code=4)["data"]
    assert dry["applied"] is False and not bundle.exists()
    result = applied("export", "--exported-at", EXPORTED_AT)["data"]
    assert result["exportDir"] == str(bundle)
    files = bundle_files(bundle)
    for name in BUNDLE_FILES:
        assert name in files
    manifest = json.loads(files["MANIFEST.json"])
    assert manifest["exportedAt"] == EXPORTED_AT
    assert manifest["schemaVersion"] == SCHEMA_VERSION
    assert set(manifest["files"]) == set(files) - {"MANIFEST.json"}
    for name, digest in manifest["files"].items():
        assert hashlib.sha256(files[name]).hexdigest() == digest, name
    assert manifest["counts"]["topics"] == len(
        rows("SELECT topic_id FROM discussion_topics")
    )
    assert manifest["counts"]["documents"] == scalar(
        "SELECT count(*) FROM discussion_docs"
    )
    assert manifest["counts"]["documentVersions"] == scalar(
        "SELECT count(*) FROM doc_versions"
    )
    assert manifest["counts"]["recordsByKind"]["ruling"] == scalar(
        "SELECT count(*) FROM records WHERE kind='ruling'"
    )
    # Every document's current version and every version are in topics/.
    for doc in rows("SELECT * FROM discussion_docs"):
        assert f"topics/{doc['topic_id']}" in "".join(files)
    versions = [
        name for name in files if "/versions/" in name and name.endswith(".md")
    ]
    assert len(versions) == scalar("SELECT count(*) FROM doc_versions")
    # The per-topic annotations include the batch instruction.
    notes = "".join(
        data.decode("utf-8")
        for name, data in files.items()
        if name.endswith("annotations.jsonl")
    )
    assert "batch_instructions" in notes and "Invented instruction." in notes
    assert "An invented reply." in notes


def test_export_restore_export_is_byte_for_byte_identical(rich, tmp_path):
    # A multi-version Blueprint rides along: two approved versions, a
    # replaced proposal, a rejected proposal, a waiting proposal, a step
    # comment and a step hint. All of it must survive the round trip.
    from expnote.research import methodology_blueprint as bp

    ruling_id = rows("SELECT rec_id FROM rulings ORDER BY rec_id LIMIT 1")[0][
        "rec_id"
    ]
    decision_id = rows(
        "SELECT rec_id FROM method_decisions ORDER BY rec_id LIMIT 1"
    )[0]["rec_id"]
    question_id = rows("SELECT rec_id FROM questions ORDER BY rec_id LIMIT 1")[0][
        "rec_id"
    ]
    risk_id = rows("SELECT rec_id FROM risks ORDER BY rec_id LIMIT 1")[0]["rec_id"]

    def blueprint_data(title, summary):
        return {
            "reason": "Invented blueprint reason.",
            "phases": [
                {"key": "prepare", "title": "Preparation"},
                {"key": "eval", "title": "Evaluation"},
            ],
            "parts": [
                {"key": "data", "title": "Data"},
                {"key": "model", "title": "Model"},
            ],
            "steps": [
                {
                    "key": "load-data",
                    "phase": "prepare",
                    "part": "data",
                    "title": title,
                    "short_label": "Load data",
                    "summary": summary,
                    "scope": "now",
                    "records": [
                        {"id": decision_id, "role": "settles", "note": ""}
                    ],
                },
                {
                    "key": "score-model",
                    "phase": "eval",
                    "part": "model",
                    "title": "Score the invented model",
                    "summary": "Invented scoring step.",
                    "scope": "now",
                    "records": [{"id": ruling_id, "role": "settles", "note": ""}],
                },
            ],
            "record_groups": [
                {
                    "id": question_id,
                    "group": "principle",
                    "short_title": "Invented principle question",
                    "reason": "Invented reason.",
                }
            ],
            "record_titles": [
                {"id": decision_id, "short_title": "Invented short title"}
            ],
        }

    with AnnotationStore.open("mockid") as store:
        words_id = ms.record_words(
            store,
            ms.quoted(
                "Approve the invented blueprint.", relayed_by=f"agent:{AGENT}"
            ),
        )
        first = bp.propose_blueprint(
            store,
            blueprint_data("Load invented data", "Invented first summary."),
            author=AGENT,
        )
        bp.approve_blueprint(store, first["versionId"], words_id=words_id)
        rejected = bp.propose_blueprint(
            store,
            blueprint_data("Rejected title", "Rejected invented summary."),
            author=AGENT,
        )
        bp.reject_blueprint(store, rejected["versionId"], words_id=words_id)
        replaced = bp.propose_blueprint(
            store,
            blueprint_data("Replaced title", "Replaced invented summary."),
            author=AGENT,
        )
        second = bp.propose_blueprint(
            store,
            blueprint_data("Load invented data v2", "Invented second summary."),
            author=AGENT,
        )
        bp.approve_blueprint(store, second["versionId"], words_id=words_id)
        waiting = bp.propose_blueprint(
            store,
            blueprint_data("Load invented data v3", "Invented third summary."),
            author=AGENT,
        )
        assert replaced["status"] == "proposed" and waiting["status"] == "proposed"
        bp.add_comment(
            store,
            target_kind="step",
            target_key="load-data",
            body="Invented blueprint step comment.",
            words_id=words_id,
        )
        bp.add_step_hint(store, risk_id, "load-data", actor=AGENT)
    source = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(source))
    applied("export", "--exported-at", EXPORTED_AT)
    first = bundle_files(source)
    records = [
        json.loads(line) for line in first["records.jsonl"].decode().splitlines()
    ]
    by_table: dict[str, list[dict]] = {}
    for row in records:
        by_table.setdefault(row["table"], []).append(row)
    # A step's short label travels in the bundle.
    assert {
        row["short_label"] for row in by_table["blueprint_steps"]
    } == {"", "Load data"}
    # The old tables' new columns and the user's words are in the bundle.
    closed = next(
        row for row in by_table["discussion_rounds"] if row["close_words"] is not None
    )
    assert words_of(closed["close_words"])["quote"] == "Close the invented round."
    agreed = next(
        row for row in by_table["glossary_terms"] if row["words_id"] is not None
    )
    assert words_of(agreed["words_id"])["quote"] == "Agree to the invented term."
    migrated = [
        row
        for row in by_table["user_words"]
        if row["kind"] == "migrated"
    ]
    assert migrated and migrated[0]["standing"] == "invented migrated standing"
    assert any(
        json.loads(row["shown_json"])["description"]
        == "The invented dialog description."
        for row in by_table["user_words"]
        if row["kind"] == "choice"
    )
    assert by_table["batch_instructions"]
    # Every blueprint version (approved, replaced, rejected, waiting), its
    # snapshot rows, comment and hint travel in records.jsonl.
    statuses = sorted(r["status"] for r in by_table["blueprint_versions"])
    assert statuses == ["approved", "approved", "proposed", "rejected", "replaced"]
    approved_versions = sorted(
        r["approved_version"]
        for r in by_table["blueprint_versions"]
        if r["approved_version"]
    )
    assert approved_versions == [1, 2]
    assert by_table["blueprint_comments"] and by_table["blueprint_step_hints"]
    assert by_table["blueprint_steps"] and by_table["blueprint_record_groups"]
    methodology_text = first["METHODOLOGY.md"].decode("utf-8")
    assert methodology_text.index("# Blueprint") < methodology_text.index(
        "## Rulings"
    )
    assert "Version to build first" in methodology_text
    # The time from which a batch published without an instruction waits for
    # one (`inbox`) is carried, so the restored store lists the same batches.
    since = scalar("SELECT value FROM meta WHERE key='batch_instructions_since'")
    assert since is not None
    assert {"table": "meta", "key": "batch_instructions_since", "value": since} in (
        by_table["meta"]
    )
    archive = [
        json.loads(line)
        for line in first["archive/archive.jsonl"].decode().splitlines()
    ]
    assert any(row["recordType"] == "annotations" for row in archive)
    assert any(row["recordType"] == "annotation_replies" for row in archive)
    # Restore into a brand-new empty project, then export again.
    project = second_project(tmp_path)
    restored = m(
        "restore-export", str(source), "--project", project, code=4
    )["data"]
    assert restored["applied"] is False
    assert not store_path(project).exists()
    restored_now = m(
        "restore-export", str(source), "--project", project, "--apply"
    )["data"]
    assert restored_now["restored"] is True
    assert store_path(project).is_file()
    with AnnotationStore.open_for_preview(project) as store:
        assert store.meta_get("batch_instructions_since") == since
    second = tmp_path / "bundle-b"
    m(
        "export", "--project", project, "--dest", str(second),
        "--exported-at", EXPORTED_AT, "--apply",
    )
    again = bundle_files(second)
    assert sorted(again) == sorted(first)
    for name, data in first.items():
        assert again[name] == data, name


def test_a_tampered_bundle_is_refused_before_the_store_is_written(rich, tmp_path):
    source = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(source))
    applied("export", "--exported-at", EXPORTED_AT)
    project = second_project(tmp_path)
    target = source / "records.jsonl"
    target.write_bytes(target.read_bytes() + b"{}\n")
    refused = m("restore-export", str(source), "--project", project, "--apply", code=5)
    assert refused["error"]["code"] == "CHECKSUM_MISMATCH"
    assert "records.jsonl" in refused["error"]["message"]
    assert not store_path(project).exists()
    # A file the manifest does not name is refused too.
    applied("export", "--exported-at", EXPORTED_AT)
    (source / "topics" / "stray.md").write_text("Invented extra.\n", encoding="utf-8")
    refused = m("restore-export", str(source), "--project", project, "--apply", code=5)
    assert refused["error"]["code"] == "MANIFEST_INVALID"
    assert not store_path(project).exists()


def test_restore_refuses_a_store_that_holds_rows(rich, tmp_path):
    source = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(source))
    applied("export", "--exported-at", EXPORTED_AT)
    before = store_path("mockid").read_bytes()
    refused = m("restore-export", str(source), "--apply", code=5)
    assert refused["error"]["code"] == "STORE_NOT_EMPTY"
    assert store_path("mockid").read_bytes() == before


def test_manifest_md_reads_shown_of_and_keeps_migrated_words_apart(rich, tmp_path):
    source = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(source))
    applied("export", "--exported-at", EXPORTED_AT)
    text = (source / "METHODOLOGY.md").read_text(encoding="utf-8")
    # The four Ruling sets, the Decision sections, Questions, Risks,
    # agreements and the glossary, in that order.
    order = [
        "## Rulings",
        "## Decisions",
        "## Questions",
        "## Risks",
        "## Working agreements",
        "## Glossary",
    ]
    positions = [text.index(heading) for heading in order]
    assert positions == sorted(positions)
    for heading in (
        "### Research subject",
        "### Hard constraints",
        "### Main line and rejected routes",
        "### Evaluation principles",
        "### Decided by the user",
        "### Decided by the agent under a published method",
    ):
        assert heading in text
    # A migrated standing is marked as such, never quoted as the user's words.
    assert "**Migrated standing:** invented migrated standing" in text
    assert "> invented migrated standing" not in text
    # The dialog's own description is read through `shown_of`.
    assert "The invented dialog description." in text
    # The user's own sentences stay quoted.
    assert '> Take the first invented option.' in text
    assert "> Close the invented round." not in text  # rounds are not in the page
    # A dialog without a description stores shown_json as a plain list;
    # `shown_of` reads both shapes.
    shapes = [
        json.loads(row["shown_json"])
        for row in rows(
            "SELECT shown_json FROM user_words WHERE kind='choice' "
            "ORDER BY words_id"
        )
    ]
    assert any(isinstance(value, list) for value in shapes)
    assert any(isinstance(value, dict) for value in shapes)
    assert 'chose "a" in the dialog "Which invented plain option?"' in text


def test_migrated_decisions_and_term_proposers_in_methodology_md(rich, tmp_path):
    source = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(source))
    applied("export", "--exported-at", EXPORTED_AT)
    text = (source / "METHODOLOGY.md").read_text(encoding="utf-8")
    migrated = rows(
        "SELECT a.rec_id FROM decision_answers a JOIN user_words u "
        "ON u.words_id=a.words_id WHERE u.kind='migrated'"
    )
    assert migrated
    heading = "### Decided (migrated; not the user's words here)\n"
    group = text.split(heading, 1)[1].split("\n### ", 1)[0]
    user = text.split("### Decided by the user\n", 1)[1].split("\n### ", 1)[0]
    for row in migrated:
        assert f"#### {row['rec_id']} " in group
        assert f"#### {row['rec_id']} " not in user
    assert "- **Status:** decided (by migration)" in group
    assert "**Migrated standing:**" in group
    # A Decision the user answered in their own words stays with the user.
    assert "(by user)" in user and "Migrated" not in user
    # A term shows no proposer; a working agreement still does.
    glossary = text.split("## Glossary\n", 1)[1]
    assert "Proposed by" not in glossary
    agreements = text.split("## Working agreements\n", 1)[1].split("\n## ", 1)[0]
    assert "**Proposed by:**" in agreements


def test_stale_topic_files_are_cleaned_up(rich, tmp_path):
    source = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(source))
    applied("export", "--exported-at", EXPORTED_AT)
    stale = source / "topics" / "toy" / "98_stale.md"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("An invented stale file.\n", encoding="utf-8")
    result = applied("export", "--exported-at", EXPORTED_AT)["data"]
    assert "topics/toy/98_stale.md" in result["removes"]
    assert not stale.exists()


# ---- the round close writes the bundle (11.2) -------------------------------------


def test_round_close_writes_the_bundle_when_a_directory_is_set(rich, tmp_path):
    bundle = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(bundle))
    applied("round", "open", "--topic", "toy")
    closed = w(
        "round", "close", "--topic", "toy", "--quote", "Close it on my words."
    )["data"]
    assert closed["export"]["written"] is True
    assert (bundle / "MANIFEST.json").is_file()
    records = (bundle / "records.jsonl").read_text(encoding="utf-8")
    assert "Close it on my words." in records
    # Through a respond file: `round.close` on the user's quote.
    applied("round", "open", "--topic", "toy")
    path = tmp_path / "respond.yaml"
    path.write_text(
        yaml.safe_dump({"round": {"close": True, "quote": "Settled by me."}}),
        encoding="utf-8",
    )
    body = m(
        "respond", str(path), "--topic", "toy", "--agent", AGENT, "--apply"
    )["data"]
    assert body["export"]["written"] is True
    assert "Settled by me." in (bundle / "records.jsonl").read_text("utf-8")
    # Through the page's close button.
    applied("round", "open", "--topic", "toy")
    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    response = client.post(
        f"{base}/topics/toy/rounds/close",
        headers=headers,
        json={"round": open_round(), "note": "done"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["export"]["written"] is True


def test_round_close_without_a_directory_warns_and_still_closes(rich, tmp_path):
    applied("round", "open", "--topic", "toy")
    body = m(
        "round", "close", "--topic", "toy", "--quote", "Close it anyway.",
        "--agent", AGENT, "--apply",
    )  # fmt: skip
    assert body["ok"] is True
    assert body["data"]["export"] == {"written": False, "reason": "EXPORT_DIR_UNSET"}
    assert any(warn["code"] == "EXPORT_DIR_UNSET" for warn in body["warnings"])
    assert scalar(
        "SELECT count(*) FROM discussion_rounds WHERE status='open' AND topic_id='toy'"
    ) == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_failing_export_warns_and_still_closes(rich, tmp_path):
    bundle = tmp_path / "bundle-a"
    bundle.mkdir()
    applied("export-dir", "--set", str(bundle))
    bundle.chmod(0o500)
    try:
        applied("round", "open", "--topic", "toy")
        body = m(
            "round", "close", "--topic", "toy", "--quote", "Close it regardless.",
            "--agent", AGENT, "--apply",
        )  # fmt: skip
    finally:
        bundle.chmod(0o755)
    assert body["ok"] is True
    assert body["data"]["export"]["written"] is False
    assert any(warn["code"] == "EXPORT_FAILED" for warn in body["warnings"])
    assert scalar(
        "SELECT count(*) FROM discussion_rounds WHERE status='open' AND topic_id='toy'"
    ) == 0
    # `export --apply` writes it afterwards.
    assert applied("export", "--exported-at", EXPORTED_AT)["data"]["written"]


def test_round_close_without_the_users_words_neither_closes_nor_exports(
    rich, tmp_path
):
    bundle = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(bundle))
    applied("export", "--exported-at", EXPORTED_AT)
    before = bundle_files(bundle)
    applied("round", "open", "--topic", "toy")
    refused = m("round", "close", "--topic", "toy", "--agent", AGENT, "--apply", code=7)
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    assert scalar(
        "SELECT count(*) FROM discussion_rounds WHERE status='open' AND topic_id='toy'"
    ) == 1
    assert bundle_files(bundle) == before
    path = tmp_path / "respond.yaml"
    path.write_text(yaml.safe_dump({"round": {"close": True}}), encoding="utf-8")
    refused = m("respond", str(path), "--topic", "toy", "--agent", AGENT, code=7)
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    assert bundle_files(bundle) == before


# ---- promote copies METHODOLOGY.md (11.4) -----------------------------------------


def test_promote_copies_the_chosen_document_and_methodology_md(tmp_path):
    from test_discussion_root import (
        _closed_round_with_summary,
        _summary_doc,
        setup_external,
    )

    _vault, project, external = setup_external(tmp_path)
    _closed_round_with_summary(tmp_path, external)
    command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    rounds = command("round", "list")["data"]["items"]
    closed = next(
        r["round"]
        for r in rounds
        if any(d["path"].endswith("02_summary.md") for d in r["documents"])
    )
    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    applied = client.post(
        f"{base}/topics/promo/rounds/{closed}/promote",
        headers=headers,
        json={"docs": [_summary_doc()]},
    ).json()
    assert applied["ok"], applied
    settled = project / "discussions-settled"
    promoted = (settled / "METHODOLOGY.md").read_text(encoding="utf-8")
    assert promoted.startswith(
        "> Copy promoted by the user from the expnote discussions"
    )
    assert "# Methodology" in promoted
    assert (settled / "promo" / "02_summary.md").is_file()
    for name in ("ROADMAP.md", "CONSENSUS.md", "DECISIONS.md"):
        assert not (settled / name).exists()


def test_the_audit_line_names_the_bundle_commands(rich, tmp_path):
    bundle = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(bundle))
    start = len(audit_lines())
    applied("export", "--exported-at", EXPORTED_AT, name="discuss")
    commands = [
        json.loads(line)["payload"].get("command") for line in audit_lines()[start:]
    ]
    assert "discuss export" in commands


def audit_lines():
    path = project_state_dir("mockid") / "events.jsonl"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


# ---- C11a: what the review found ------------------------------------------------


def retampered(bundle: Path, name: str, data: bytes) -> None:
    """`data` as the bundle's `name`, with the manifest's digest updated so the
    checksum guard does not answer first: the content check is under test."""
    (bundle / name).write_bytes(data)
    manifest = manifest_of(bundle)
    manifest["files"][name] = hashlib.sha256(data).hexdigest()
    (bundle / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def records_of(bundle: Path, table: str) -> list[dict]:
    lines = (bundle / "records.jsonl").read_text("utf-8").split("\n")
    return [
        json.loads(line)
        for line in lines
        if line.strip() and json.loads(line).get("table") == table
    ]


def record_index(data: list[bytes], table: str) -> int:
    for index, line in enumerate(data):
        if line.strip() and json.loads(line).get("table") == table:
            return index
    raise AssertionError(f"no {table} row")


def archive_of(bundle: Path) -> list[dict]:
    text = (bundle / "archive" / "archive.jsonl").read_text("utf-8")
    return [json.loads(line) for line in text.split("\n") if line.strip()]


def exported(tmp_path, *args, **kwargs):
    """A bundle written under `export-dir`, returned as (directory, files)."""
    directory = kwargs.pop("directory", None) or tmp_path / "bundle-a"
    applied("export-dir", "--set", str(directory))
    applied("export", "--exported-at", EXPORTED_AT, *args, **kwargs)
    return directory, bundle_files(directory)


def empty_v12_store(project):
    """A store at schema 12 with no rows, as a project used by an old expnote."""
    from expnote.research import annotation_store as st

    path = store_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    store = AnnotationStore(sqlite3.connect(path, isolation_level=None), path)
    store.conn.executescript(st.SCHEMA_SQL)
    store.meta_set("schema_version", "3")
    for step in (
        st._migrate_v3_to_v4,
        st._migrate_v4_to_v5,
        st._migrate_v5_to_v6,
        st._migrate_v6_to_v7,
        st._migrate_v7_to_v8,
        st._migrate_v8_to_v9,
        st._migrate_v9_to_v10,
        st._migrate_v10_to_v11,
        st._migrate_v11_to_v12,
    ):
        step(store, record_event=False)
    # A store that never held a row: the steps' own events and meta aside.
    store.conn.execute("DELETE FROM annotation_events")
    store.conn.execute("DELETE FROM sqlite_sequence")
    store.conn.execute("DELETE FROM meta WHERE key<>'schema_version'")
    store.conn.close()


def test_a_symlinked_bundle_path_is_refused_before_a_write(rich, tmp_path):
    bundle = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(bundle))
    applied("export", "--exported-at", EXPORTED_AT)
    before = bundle_files(bundle)
    # The topics directory is a link to another directory: refused untouched.
    topics = bundle / "topics"
    moved = tmp_path / "elsewhere"
    topics.rename(moved)
    topics.symlink_to(moved, target_is_directory=True)
    try:
        refused = m("export", "--exported-at", EXPORTED_AT, "--apply", code=5)
        assert refused["error"]["code"] == "BUNDLE_NOT_REGULAR"
        outside = {
            path.relative_to(moved).as_posix(): path.read_bytes()
            for path in moved.rglob("*")
            if path.is_file()
        }
        assert outside == {
            name[len("topics/"):]: data
            for name, data in before.items()
            if name.startswith("topics/")
        }
    finally:
        topics.unlink()
        moved.rename(topics)
    # A symlink in place of a bundle file is refused too.
    records = bundle / "records.jsonl"
    target = tmp_path / "records-elsewhere.jsonl"
    records.rename(target)
    records.symlink_to(target)
    try:
        refused = m("export", "--exported-at", EXPORTED_AT, "--apply", code=5)
        assert refused["error"]["code"] == "BUNDLE_NOT_REGULAR"
        assert target.read_bytes() == before["records.jsonl"]
    finally:
        records.unlink()
        target.rename(records)
    # And a symlinked file inside topics/.
    a_topic_file = next(
        bundle / name
        for name in before
        if name.startswith("topics/") and name.endswith(".md")
    )
    real = tmp_path / "real-topic.md"
    a_topic_file.rename(real)
    a_topic_file.symlink_to(real)
    try:
        refused = m("export", "--exported-at", EXPORTED_AT, "--apply", code=5)
        assert refused["error"]["code"] == "BUNDLE_NOT_REGULAR"
    finally:
        a_topic_file.unlink()
        real.rename(a_topic_file)


def test_restore_loads_into_a_held_store_instead_of_swapping_the_file(rich, tmp_path):
    source, _files = exported(tmp_path)
    project = second_project(tmp_path)
    target = store_path(project)
    with AnnotationStore.open(project) as held:
        inode = os.stat(target).st_ino
        restored = m("restore-export", str(source), "--project", project, "--apply")
        assert restored["data"]["restored"] is True
        # The same file, and a connection opened before the restore sees the
        # rows: nothing was swapped out from under it.
        assert os.stat(target).st_ino == inode
        assert held.conn.execute("SELECT count(*) FROM records").fetchone()[0] == (
            scalar("SELECT count(*) FROM records")
        )
        assert held.conn.execute("SELECT count(*) FROM annotations").fetchone()[0] == (
            scalar("SELECT count(*) FROM annotations")
        )


def test_a_dead_store_at_schema_12_restores_cleanly(rich, tmp_path):
    source, first = exported(tmp_path)
    project = second_project(tmp_path)
    empty_v12_store(project)
    restored = m("restore-export", str(source), "--project", project, "--apply")
    assert restored["data"]["restored"] is True
    second = tmp_path / "bundle-b"
    m(
        "export", "--project", project, "--dest", str(second),
        "--exported-at", EXPORTED_AT, "--apply",
    )
    again = bundle_files(second)
    assert sorted(again) == sorted(first)
    for name, data in first.items():
        assert again[name] == data, name


def test_the_bundle_carries_drafts_every_event_and_the_id_marks(rich, tmp_path):
    bundle, _files = exported(tmp_path)
    archive = archive_of(bundle)
    drafts = [
        row for row in archive
        if row.get("recordType") == "annotations" and row.get("visibility") == "draft"
    ]
    assert drafts, "a draft annotation is part of the bundle"
    assert any(
        row.get("recordType") == "review_batches" and row.get("status") == "draft"
        for row in archive
    )
    events = [row for row in archive if row.get("recordType") == "annotation_events"]
    assert len(events) == scalar("SELECT count(*) FROM annotation_events")
    marks = {
        row["name"]: row["seq"]
        for row in archive
        if row.get("recordType") == "sqlite_sequence"
    }
    assert marks["annotations"] == scalar(
        "SELECT seq FROM sqlite_sequence WHERE name='annotations'"
    )
    # The restore keeps the mark, so a new annotation is never given a used id.
    project = second_project(tmp_path)
    m("restore-export", str(bundle), "--project", project, "--apply")
    with AnnotationStore.open(project) as store:
        assert store.conn.execute(
            "SELECT seq FROM sqlite_sequence WHERE name='annotations'"
        ).fetchone()[0] == marks["annotations"]
    with AnnotationStore.open(project) as store, store.transaction():
        doc = dict(
            store.conn.execute(
                "SELECT * FROM discussion_docs ORDER BY doc_id LIMIT 1"
            ).fetchone()
        )
        made = store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="An invented remark after the restore.",
            anchor={},
        )
    assert made["number"] == marks["annotations"] + 1


def test_agent_signatures_and_a_custom_batch_action_round_trip(rich, tmp_path):
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.meta_set("agent_signatures", json.dumps(["test-model", "other-model"]))
        store.conn.execute(
            "INSERT INTO batch_actions(action_key, label, delivers, needs_text, "
            "ordinal, enabled) VALUES('custom-invented', 'Invented custom action', "
            "'any', 0, 99, 1)"
        )
        batch = store.conn.execute(
            "SELECT batch_id FROM review_batches WHERE batch_id NOT IN "
            "(SELECT batch_id FROM batch_instructions) ORDER BY batch_id LIMIT 1"
        ).fetchone()[0]
        words_id = ms.record_words(
            store, ms.clicked("publish", quote="Publish the invented custom batch.")
        )
        store.conn.execute(
            "INSERT INTO batch_instructions(batch_id, action_key, instruction, "
            "words_id, status, created_at) VALUES(?,?,?,?,?,?)",
            (batch, "custom-invented", "Invented custom instruction.", words_id,
             "open", "2026-01-04T00:00:00"),
        )  # fmt: skip
    bundle, first = exported(tmp_path)
    assert any(
        row["action_key"] == "custom-invented"
        for row in records_of(bundle, "batch_actions")
    )
    assert any(
        row["key"] == "agent_signatures" for row in records_of(bundle, "meta")
    )
    project = second_project(tmp_path)
    m("restore-export", str(bundle), "--project", project, "--apply")
    with AnnotationStore.open(project) as store:
        assert store.conn.execute(
            "SELECT count(*) FROM batch_actions WHERE action_key='custom-invented'"
        ).fetchone()[0] == 1
        assert store.conn.execute(
            "SELECT count(*) FROM batch_instructions WHERE action_key='custom-invented'"
        ).fetchone()[0] == 1
        assert json.loads(store.meta_get("agent_signatures")) == [
            "test-model",
            "other-model",
        ]
    second = tmp_path / "bundle-b"
    m(
        "export", "--project", project, "--dest", str(second),
        "--exported-at", EXPORTED_AT, "--apply",
    )
    again = bundle_files(second)
    for name, data in first.items():
        assert again[name] == data, name


def test_a_user_option_keyed_request_round_trips_beside_the_reserved_one(
    rich, tmp_path
):
    """A v16 store may hold an option keyed `request` (an ordinary user key).
    The bundle carries it as it was, the restore keeps it beside the reserved
    `request:send` row, and the old batch keeps its own strict delivery: an
    acknowledgement is not what it asks for."""
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "INSERT INTO batch_actions(action_key, label, delivers, needs_text, "
            "ordinal, enabled) VALUES('request', 'Ask for a document', "
            "'document', 0, 99, 1)"
        )
        batch = store.conn.execute(
            "SELECT batch_id FROM review_batches WHERE batch_id NOT IN "
            "(SELECT batch_id FROM batch_instructions) ORDER BY batch_id LIMIT 1"
        ).fetchone()[0]
        words_id = ms.record_words(
            store,
            ms.clicked("publish", quote="Ask for a document from these comments."),
        )
        store.conn.execute(
            "INSERT INTO batch_instructions(batch_id, action_key, instruction, "
            "words_id, status, created_at) VALUES(?,?,?,?,?,?)",
            (batch, "request", "Ask for a document.", words_id, "open",
             "2026-01-04T00:00:00"),
        )  # fmt: skip
    bundle, first = exported(tmp_path)
    assert any(
        row["action_key"] == "request" for row in records_of(bundle, "batch_actions")
    )
    project = second_project(tmp_path)
    m("restore-export", str(bundle), "--project", project, "--apply")
    with AnnotationStore.open(project) as store:
        rows = {
            r["action_key"]: dict(r)
            for r in store.conn.execute(
                "SELECT * FROM batch_actions "
                "WHERE action_key IN ('request','request:send')"
            )
        }
        assert rows["request"]["delivers"] == "document"
        assert rows["request:send"]["delivers"] == "any"
        assert store.conn.execute(
            "SELECT action_key FROM batch_instructions WHERE batch_id=?", (batch,)
        ).fetchone()[0] == "request"
        with pytest.raises(ResearchError) as refused:
            ms.open_instruction(store, batch, "ack")
        assert refused.value.code == "BATCH_DELIVERY_MISMATCH"
        assert ms.open_instruction(store, batch, "document")[2]["action_key"] == (
            "request"
        )
    # The bundle exports back byte for byte.
    second = tmp_path / "bundle-b"
    m(
        "export", "--project", project, "--dest", str(second),
        "--exported-at", EXPORTED_AT, "--apply",
    )  # fmt: skip
    again = bundle_files(second)
    for name, data in first.items():
        assert again[name] == data, name


def test_document_bytes_keep_a_bom_and_a_revision_only_text_is_added(rich, tmp_path):
    bom = b"\xef\xbb\xbf# Placeholder with a BOM\n\nInvented text.\n"
    bom_sha = hashlib.sha256(bom).hexdigest()
    fallback = b"# Placeholder fallback version\n\nInvented fallback text.\n"
    fallback_sha = hashlib.sha256(fallback).hexdigest()
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "INSERT INTO doc_texts(sha256, body, size, stored_at) VALUES(?,?,?,?)",
            (bom_sha, bom, len(bom), "2026-01-06T00:00:00"),
        )
        doc = dict(
            store.conn.execute(
                "SELECT * FROM discussion_docs ORDER BY doc_id LIMIT 1"
            ).fetchone()
        )
        seq = store.conn.execute(
            "SELECT COALESCE(MAX(version_seq),0)+1 FROM doc_versions WHERE doc_id=?",
            (doc["doc_id"],),
        ).fetchone()[0]
        # A version whose text only the revision file holds (written below,
        # after the open, so the backfill never copies it into doc_texts).
        store.add_version(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            sha256=fallback_sha,
            change_note="Invented fallback version.",
        )
    revision = project_state_dir("mockid") / "revisions" / f"{fallback_sha}.md"
    revision.parent.mkdir(parents=True, exist_ok=True)
    revision.write_bytes(fallback)
    bundle, first = exported(tmp_path)
    texts = {row["sha256"]: row for row in records_of(bundle, "doc_texts")}
    # The BOM is part of the text, byte for byte.
    assert texts[bom_sha]["body"] == bom.decode("utf-8")
    assert texts[bom_sha]["size"] == len(bom)
    # The version that had only a revision file is in the bundle too.
    assert texts[fallback_sha]["body"] == fallback.decode("utf-8")
    version_file = next(
        path for path in (bundle / "topics").rglob(f"*.v{seq}.md")
        if path.read_bytes() == fallback
    )
    assert version_file.read_bytes() == fallback
    # Restore and export again: no byte is lost (and no text is missing).
    project = second_project(tmp_path)
    m("restore-export", str(bundle), "--project", project, "--apply")
    second = tmp_path / "bundle-b"
    m(
        "export", "--project", project, "--dest", str(second),
        "--exported-at", EXPORTED_AT, "--apply",
    )
    again = bundle_files(second)
    assert sorted(again) == sorted(first)
    for name, data in first.items():
        assert again[name] == data, name


def test_a_stored_text_with_the_wrong_size_is_refused_at_restore(rich, tmp_path):
    bundle, _files = exported(tmp_path)
    project = second_project(tmp_path)
    data = (bundle / "records.jsonl").read_bytes().split(b"\n")
    index = record_index(data, "doc_texts")
    row = json.loads(data[index])
    row["size"] = row["size"] + 1
    data[index] = json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8")
    retampered(bundle, "records.jsonl", b"\n".join(data))
    refused = m("restore-export", str(bundle), "--project", project, "--apply", code=5)
    assert refused["error"]["code"] == "RESTORE_INVALID"
    assert "expnote methodology export" in refused["error"]["remediation"]
    assert not store_path(project).exists()


def test_a_settled_chain_restores_in_any_order(rich, tmp_path):
    """A settled on B settled on C: the insert trigger would fire if A were
    inserted before its basis, so the restore loads every row first."""
    at = "2026-01-07T00:00:00"
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc = dict(
            store.conn.execute(
                "SELECT * FROM discussion_docs ORDER BY doc_id LIMIT 1"
            ).fetchone()
        )
        topic = doc["topic_id"]

        def add(number, ident, body, status, status_by, basis):
            reserved = store.reserve_annotation("doc", doc["doc_id"])
            store.conn.execute(
                "INSERT INTO annotations(number, id, doc_id, version_seq, "
                "version_sha256, topic_id, scope_kind, scope_id, local_no, "
                "kind, visibility, status, status_by, "
                "status_basis, anchor_json, body, author_type, author_id, "
                "created_at, updated_at, published_at) VALUES(?,?,?,?,?,?,"
                "?,?,?,'comment','published',?,?,?,'{}',?,'agent','agent:test-model',"
                "?,?,?)",
                (number, ident, doc["doc_id"], doc["current_version_seq"],
                 doc["current_sha256"], topic, reserved["scope_kind"],
                 reserved["scope_id"], reserved["local_no"], status, status_by,
                 basis, body,
                 at, at, at),
            )  # fmt: skip

        # Inserted in dependency order; numbered so the bundle lists A first.
        add(9103, "ANN-9103", "The third invented remark.", "open", "user", None)
        add(9102, "ANN-9102", "The second invented remark.", "settled", "agent",
            "ANN-9103")  # fmt: skip
        add(9101, "ANN-9101", "The first invented remark.", "settled", "agent",
            "ANN-9102")  # fmt: skip
    bundle, first = exported(tmp_path)
    archive_ids = [
        row["id"]
        for row in archive_of(bundle)
        if row.get("recordType") == "annotations"
    ]
    assert archive_ids.index("ANN-9101") < archive_ids.index("ANN-9102")
    project = second_project(tmp_path)
    m("restore-export", str(bundle), "--project", project, "--apply")
    with AnnotationStore.open(project) as store:
        settled = store.conn.execute(
            "SELECT id FROM annotations WHERE id IN "
            "('ANN-9101','ANN-9102') ORDER BY id"
        ).fetchall()
        assert [row[0] for row in settled] == ["ANN-9101", "ANN-9102"]
    second = tmp_path / "bundle-b"
    m(
        "export", "--project", project, "--dest", str(second),
        "--exported-at", EXPORTED_AT, "--apply",
    )
    again = bundle_files(second)
    for name, data in first.items():
        assert again[name] == data, name


def test_the_page_close_stores_the_users_page_words(rich, tmp_path):
    bundle = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(bundle))
    applied("round", "open", "--topic", "toy")
    shown = open_round()
    before = scalar("SELECT count(*) FROM user_words")
    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    response = client.post(
        f"{base}/topics/toy/rounds/close",
        headers=headers,
        json={
            "round": shown,
            "note": "done",
            "words": "Close the invented round on the page.",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["round"]["status"] == "closed"
    assert data["round"]["close_words"] is not None
    # One click, one row of the user's words, and the round points at it.
    assert scalar("SELECT count(*) FROM user_words") == before + 1
    assert data["words"]["wordsId"] == data["round"]["close_words"]
    words = words_of(data["round"]["close_words"])
    assert words["kind"] == "page"
    assert words["quote"] == "Close the invented round on the page."
    assert json.loads(words["selected_json"]) == ["close"]
    assert json.loads(words["shown_json"]) == [
        {"label": "close", "description": f"#{shown}", "act": "close"}
    ]
    # The bundle is written after the close commits, with those words in it.
    assert data["export"]["written"] is True
    assert "Close the invented round on the page." in (
        bundle / "records.jsonl"
    ).read_text(encoding="utf-8")
    events = rows(
        "SELECT * FROM record_events WHERE action='close' AND words_id=?",
        data["round"]["close_words"],
    )
    assert events and events[0]["rec_id"].startswith("toy#")


def test_a_snapshot_error_warns_on_every_close_path(rich, tmp_path, monkeypatch):
    bundle = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(bundle))
    from expnote.research import methodology_export

    def refuse(*args, **kwargs):
        raise sqlite3.OperationalError("snapshot refused")

    monkeypatch.setattr(methodology_export, "bundle", refuse)
    # The CLI closes the round and warns.
    applied("round", "open", "--topic", "toy")
    body = m(
        "round", "close", "--topic", "toy", "--quote", "Close it on my words.",
        "--agent", AGENT, "--apply",
    )  # fmt: skip
    assert body["ok"] is True
    assert body["data"]["export"]["written"] is False
    assert any(warn["code"] == "EXPORT_FAILED" for warn in body["warnings"])
    assert scalar(
        "SELECT count(*) FROM discussion_rounds WHERE status='open' AND topic_id='toy'"
    ) == 0
    # A respond file does the same.
    monkeypatch.setattr(
        methodology_export,
        "bundle",
        lambda *a, **k: (_ for _ in ()).throw(UnicodeError("invented text")),
    )
    applied("round", "open", "--topic", "toy")
    path = tmp_path / "respond.yaml"
    path.write_text(
        yaml.safe_dump({"round": {"close": True, "quote": "Settled by me."}}),
        encoding="utf-8",
    )
    body = m("respond", str(path), "--topic", "toy", "--agent", AGENT, "--apply")
    assert body["ok"] is True
    assert body["data"]["export"]["written"] is False
    assert any(warn["code"] == "EXPORT_FAILED" for warn in body["warnings"])
    # And the page answers 200, never 500.
    monkeypatch.setattr(
        methodology_export,
        "bundle",
        lambda *a, **k: (_ for _ in ()).throw(OSError("invented write error")),
    )
    applied("round", "open", "--topic", "toy")
    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    response = client.post(
        f"{base}/topics/toy/rounds/close",
        headers=headers,
        json={"round": open_round(), "note": "done"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data"]["export"]["written"] is False
    assert any(warn["code"] == "EXPORT_FAILED" for warn in body["warnings"])


def test_an_export_holds_the_destination_lock_while_it_reads(
    rich, tmp_path, monkeypatch
):
    import fcntl

    bundle = tmp_path / "bundle-a"
    applied("export-dir", "--set", str(bundle))
    from expnote.research import methodology_export

    original = methodology_export.bundle
    held = {}

    def probe(store, context):
        fd = os.open(bundle / LOCK_FILE, os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held["yes"] = True
        finally:
            os.close(fd)
        return original(store, context)

    monkeypatch.setattr(methodology_export, "bundle", probe)
    applied("export", "--exported-at", EXPORTED_AT)
    assert held.get("yes") is True
    # The lock is not one of the bundle's files.
    assert LOCK_FILE not in manifest_of(bundle)["files"]
    assert (bundle / LOCK_FILE).is_file()


def test_a_line_separator_in_a_quote_and_an_annotation_round_trips(rich, tmp_path):
    separator = "\u2028"
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc = dict(
            store.conn.execute(
                "SELECT * FROM discussion_docs ORDER BY doc_id LIMIT 1"
            ).fetchone()
        )
        store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body=f"An invented remark{separator}with a separator.",
            anchor={},
        )
    applied("round", "open", "--topic", "toy")
    w(
        "round", "close", "--topic", "toy",
        "--quote", f"Close it{separator}on my words.",
    )  # fmt: skip
    bundle, _files = exported(tmp_path)
    raw = (bundle / "records.jsonl").read_bytes()
    assert separator.encode("utf-8") not in raw
    assert b"\\u2028" in raw
    project = second_project(tmp_path)
    m("restore-export", str(bundle), "--project", project, "--apply")
    with AnnotationStore.open(project) as store:
        assert store.conn.execute(
            "SELECT count(*) FROM annotations WHERE body LIKE ?",
            (f"%{separator}%",),
        ).fetchone()[0] == 1
        assert store.conn.execute(
            "SELECT count(*) FROM user_words WHERE quote LIKE ?",
            (f"%{separator}%",),
        ).fetchone()[0] == 1
    second = tmp_path / "bundle-b"
    m(
        "export", "--project", project, "--dest", str(second),
        "--exported-at", EXPORTED_AT, "--apply",
    )
    again = bundle_files(second)
    assert again["records.jsonl"] == raw


def test_a_records_row_with_an_unknown_column_is_a_structured_error(rich, tmp_path):
    bundle, _files = exported(tmp_path)
    project = second_project(tmp_path)
    data = (bundle / "records.jsonl").read_bytes().split(b"\n")
    index = record_index(data, "records")
    row = json.loads(data[index])
    row["bogusColumn"] = 1
    data[index] = json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8")
    retampered(bundle, "records.jsonl", b"\n".join(data))
    refused = m("restore-export", str(bundle), "--project", project, "--apply", code=5)
    assert refused["error"]["code"] == "BUNDLE_INVALID"
    assert "expnote methodology export" in refused["error"]["remediation"]
    assert "bogusColumn" in refused["error"]["message"]
    assert not store_path(project).exists()


def test_a_git_root_is_allowed_and_a_foreign_entry_is_not(rich, tmp_path):
    bundle, _files = exported(tmp_path)
    project = second_project(tmp_path)
    git = bundle / ".git"
    git.mkdir()
    (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    assert m("restore-export", str(bundle), "--project", project, code=4)["data"][
        "applied"
    ] is False
    # A FIFO under topics/ is refused, unread.
    fifo = bundle / "topics" / "invented.fifo"
    os.mkfifo(fifo)
    try:
        refused = m(
            "restore-export", str(bundle), "--project", project, "--apply", code=5
        )
        assert refused["error"]["code"] == "BUNDLE_NOT_REGULAR"
        assert not store_path(project).exists()
    finally:
        fifo.unlink()
    # A nested MANIFEST.json is refused whether the manifest names it or not.
    nested = bundle / "archive" / "MANIFEST.json"
    nested.write_text("{}\n", encoding="utf-8")
    refused = m("restore-export", str(bundle), "--project", project, "--apply", code=5)
    assert refused["error"]["code"] == "MANIFEST_INVALID"
    nested.unlink()
    manifest = manifest_of(bundle)
    nested.write_text("{}\n", encoding="utf-8")
    manifest["files"]["archive/MANIFEST.json"] = hashlib.sha256(b"{}\n").hexdigest()
    (bundle / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    refused = m("restore-export", str(bundle), "--project", project, "--apply", code=5)
    assert refused["error"]["code"] == "MANIFEST_INVALID"
    nested.unlink()


def test_a_bundle_file_that_is_a_symlink_is_not_followed(rich, tmp_path):
    bundle, files = exported(tmp_path)
    project = second_project(tmp_path)
    records = bundle / "records.jsonl"
    elsewhere = tmp_path / "records-elsewhere.jsonl"
    elsewhere.write_bytes(files["records.jsonl"])
    records.unlink()
    records.symlink_to(elsewhere)
    refused = m("restore-export", str(bundle), "--project", project, "--apply", code=5)
    assert refused["error"]["code"] == "BUNDLE_NOT_REGULAR"
    assert not store_path(project).exists()


def test_the_bundle_names_topic_files_and_methodology_labels_as_the_spec_does(
    rich, tmp_path
):
    import re

    bundle, files = exported(tmp_path)
    for doc in rows("SELECT * FROM discussion_docs"):
        label = f"{int(doc['seq']):02d}"
        if doc["sub_seq"]:
            label += f"-{doc['sub_seq']}"
        assert f"topics/{doc['topic_id']}/{label}_{doc['slug']}.md" in files
        for version in rows(
            "SELECT version_seq FROM doc_versions WHERE doc_id=?", doc["doc_id"]
        ):
            name = (
                f"topics/{doc['topic_id']}/versions/"
                f"{label}_{doc['slug']}.v{version['version_seq']}.md"
            )
            assert name in files, name
    assert not any(re.search(r"/versions/\d+\.\d+_", name) for name in files)
    text = (bundle / "METHODOLOGY.md").read_text(encoding="utf-8")
    # A migrated standing has its own label, never the user's words.
    assert "**Migrated standing:**" in text
    assert "**The user's words (decided):** Migrated" not in text
    # A dialog's question is the agent's, never a user blockquote.
    assert '> Which invented plain option?' not in text
    assert "**The user's words (decided):** chose" in text


def test_undeclared_tmp_file_in_bundle_is_refused(rich, tmp_path):
    bundle, _files = exported(tmp_path)
    project = second_project(tmp_path)
    stray = bundle / "topics" / "stray.md.tmp"
    stray.write_text("stray temp data\n", encoding="utf-8")
    refused = m("restore-export", str(bundle), "--project", project, "--apply", code=5)
    assert refused["error"]["code"] == "MANIFEST_INVALID"
    assert "stray.md.tmp" in refused["error"]["message"]
    assert not store_path(project).exists()


def test_export_snapshots_inside_destination_lock(rich, tmp_path, monkeypatch):
    import contextlib

    import expnote.research.methodology_export as me

    dest = tmp_path / "locked_bundle"
    m("export-dir", "--set", str(dest), "--apply")
    events = []
    real_lock = me.export_lock
    real_copy = me.migrated_copy

    @contextlib.contextmanager
    def tracked_lock(directory):
        events.append("lock_enter")
        with real_lock(directory):
            yield
        events.append("lock_exit")

    def tracked_copy(source):
        events.append("snapshot")
        return real_copy(source)

    monkeypatch.setattr(me, "export_lock", tracked_lock)
    monkeypatch.setattr(me, "migrated_copy", tracked_copy)

    # Manual export: snapshot must happen strictly between lock_enter and lock_exit.
    m("export", "--apply")
    assert events == ["lock_enter", "snapshot", "lock_exit"]

    # Round-close auto-export: snapshot must also happen strictly inside the lock.
    events.clear()
    data, warnings = me.after_round_close("mockid")
    assert warnings == []
    assert data["export"]["written"] is True
    assert events == ["lock_enter", "snapshot", "lock_exit"]


def test_bundle_renders_decision_and_ruling_history(rich, tmp_path):
    actor = f"agent:{AGENT}"

    def user(text):
        return ms.quoted(text, relayed_by=actor)

    with AnnotationStore.open("mockid") as store:
        def new_decision(question, **kwargs):
            return ms.new_decision(
                store, title=question, question=question, by=actor,
                options=[("a", "First"), ("b", "Second")], **kwargs,
            )

        withdrawn = new_decision("Should the sample be extended?")
        ms.withdraw_decision(store, withdrawn, by=user("Withdraw the extension."))
        superseded = new_decision("Which original setting?")
        ms.answer_decision(store, superseded, "a", by=user("Use the first setting."))
        replacement = new_decision(
            "Which replacement setting?", supersedes=[superseded]
        )
        ms.answer_decision(store, replacement, "a", by=user(f"Replace {superseded}."))

        retired = ms.propose_ruling(
            store, set_key="subject", title="Placeholder history", body="Initial text.",
            by=actor, proposed_in="toy",
        )
        first = ms.ruling(store, retired)["pending"]["text_id"]
        ms.approve_ruling(
            store, retired, text_id=first, by=user("Approve initial text.")
        )
        amendment = ms.amend_ruling(
            store, retired, body="Last active text.", reason="Clarify it.", by=actor,
        )
        ms.approve_ruling(
            store, retired, text_id=amendment["text_id"],
            by=user("Approve amended text."),
        )
        retirement = ms.retire_ruling(
            store, retired, reason="The study ended.", by=actor
        )
        ms.approve_ruling(
            store, retired, text_id=retirement["text_id"],
            by=user("Retire this ruling."),
        )

    bundle, files = exported(tmp_path)
    text = files["METHODOLOGY.md"].decode("utf-8")
    decided = text.split("### Decided by the user\n", 1)[1].split("\n### ", 1)[0]
    assert f"#### {replacement} " in decided
    assert all(f"#### {rec_id} " not in decided for rec_id in (withdrawn, superseded))
    for heading, rec_id in (("Superseded", superseded), ("Withdrawn", withdrawn)):
        section = text.split(f"### {heading}\n", 1)[1].split("\n### ", 1)[0]
        assert f"#### {rec_id} " in section
    ruling = text.split(f"#### {retired} ", 1)[1].split("\n###", 1)[0]
    assert "Last active text." in ruling
    assert "Initial text." not in ruling
    assert "Retire this ruling." in ruling

    project = second_project(tmp_path)
    applied("restore-export", str(bundle), project=project)
    again = tmp_path / "export-again"
    applied(
        "export", "--dest", str(again), "--exported-at", EXPORTED_AT, project=project
    )
    assert bundle_files(again) == files


def test_topic_files_skip_null_topic_overview_docs():
    """Overview docs (topic NULL) ride in archive/records, never in topics/."""
    import hashlib

    from expnote.research.methodology_export import (
        _annotations_files,
        _topic_files,
    )

    store = AnnotationStore.memory()
    try:
        doc_sha = hashlib.sha256(b"# Test\n").hexdigest()
        with store.transaction():
            store.create_round("round", title="Round")
            store.create_doc(
                "DOC-0001",
                round_id="round",
                doc_kind="document",
                slug="test",
                title="Test",
                file_key="discussions/round/reports/01_test.md",
                sha256=doc_sha,
                report_seq=1,
            )
            store.conn.execute(
                "INSERT INTO doc_texts(sha256, body, size, stored_at) VALUES(?,?,?,?)",
                (doc_sha, b"# Test\n", 7, "2026-01-01T00:00:00"),
            )
            text = "Plan body\n"
            sha = hashlib.sha256(text.encode()).hexdigest()
            doc = store.ensure_doc(
                "plan",
                file_key="plans/PLAN-1--x.md",
                title="Plan",
                slug="plan-x",
                note_uid="PLAN-1",
            )
            store.ensure_version(doc, sha256=sha, text=text)
        # _doc_bytes is not reached for the Overview doc: no crash on the
        # NULL topic, and no topic file is produced for it.
        files = _topic_files(store, None)
        assert all("plan-x" not in name for name in files)
        assert any(name.startswith("topics/round/") for name in files)
        for data in _annotations_files(store).values():
            assert b"PLAN-1" not in data
    finally:
        store.conn.close()


def test_a_bundle_leaves_out_overview_annotations_and_capability_overrides(
    rich, tmp_path
):
    """R7: Overview annotations and the project's document-capabilities
    override are not methodology data: the bundle neither carries them nor
    restores them, and what it does carry restores cleanly."""
    from expnote.research import doc_capabilities

    marker = "OVERVIEW-ONLY-WORDS-4417"
    client, headers = web()
    block = client.get(
        "/api/research/projects/mockid/plans/PLAN-900A",
        params={"annotations": "1", "refresh": "true"},
    ).json()["data"]["annotation"]
    made = client.post(
        "/api/research/projects/mockid/documents/plan/PLAN-900A/annotations",
        headers=headers,
        json={
            "body": marker,
            "anchor": {"exact": "问题"},
            "expectedSha256": block["sha256"],
        },
    )
    assert made.status_code == 200, made.text
    ident = made.json()["data"]["annotation"]["id"]
    doc_capabilities.set_switches("project", "plan", annotate=True, project_id="mockid")
    assert scalar("SELECT value FROM meta WHERE key='document_capabilities'")
    source = tmp_path / "bundle-overview"
    applied("export-dir", "--set", str(source))
    applied("export", "--exported-at", EXPORTED_AT)
    files = bundle_files(source)
    for name, data in files.items():
        assert marker.encode() not in data, name
    records = [
        json.loads(line)
        for line in files["records.jsonl"].decode().splitlines()
        if line.strip()
    ]
    assert not [r for r in records if r.get("key") == "document_capabilities"]
    assert not [r for r in records if r.get("id") == ident]
    archive = [
        json.loads(line)
        for line in files["archive/archive.jsonl"].decode().splitlines()
        if line.strip()
    ]
    assert not [r for r in archive if marker in json.dumps(r, ensure_ascii=False)]
    project = second_project(tmp_path)
    restored = m("restore-export", str(source), "--project", project, "--apply")
    assert restored["data"]["restored"] is True
    with AnnotationStore.open_for_preview(project) as store:
        assert store.meta_get("document_capabilities") is None
        assert marker not in json.dumps(
            [dict(r) for r in store.conn.execute("SELECT body FROM annotations")]
        )
