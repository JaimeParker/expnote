"""A project's discussions root outside the vault (`discuss root`).

All content is invented placeholder text.
"""

import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
from test_discussions import command, respond_fixture
from writekit import registered_vault

from expnote.research.annotation_store import AnnotationStore
from expnote.research.registry import open_project
from expnote.research.storage_paths import document_dir

AUTHOR = "> - Model: m\n> - Dispatcher: main\n> - Date: 2026-12-03\n> - Status: done\n"
TRANSIENT = (".tmp", ".lock", ".sqlite", "-wal", "-shm", ".bak", ".pyc", ".journal")

TURN_CODES = {
    "UNPUBLISHED_DOCUMENTS",
    "ANSWER_NEEDS_FOLLOW_UP",
    "USER_ITEMS_UNREPLIED",
    "NO_BRIEF_SINCE_USER_ACTIVITY",
}


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def snapshot(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def make_topic(folder):
    write(folder / "01_question.md", "# Question\n\n" + AUTHOR + "\n## 1 Q\n\nWhy?\n")
    write(
        folder / "02_summary.md",
        "# Summary\n\n" + AUTHOR + "\n## 1 Recap\n\nSee 01 §1.\n\n"
        "by user: is this right?\n",
    )
    write(folder / "reports/01-1_note.md", "# Note\n\n" + AUTHOR + "\n## 1 A\n\nA.\n")
    write(folder / "03_check.py", "print('invented')\n")
    write(folder / "03_check_output.txt", "invented output\n")
    return folder


def setup_external(tmp_path):
    root, proj = registered_vault(tmp_path)
    external = tmp_path / "research_repo" / "discussion"
    external.mkdir(parents=True)
    return root, proj, external


def test_unset_root_is_the_default_under_the_project(tmp_path):
    registered_vault(tmp_path)
    data = command("root")["data"]
    context = open_project("mockid")
    assert data["external"] is False and data["setting"] is None
    assert data["root"] == str(
        document_dir(context.resolved, context.profile, "discuss")
    )
    assert Path(data["root"]).is_relative_to(context.resolved.project_dir)


def test_setting_validates_and_is_stored(tmp_path):
    vault, proj, external = setup_external(tmp_path)
    for bad, code in (
        ("relative/dir", 2),
        (str(tmp_path / "missing"), 3),
        (str(vault / "inside"), 2),
        (str(proj), 2),
    ):
        if bad.endswith("inside"):
            Path(bad).mkdir()
        error = command("root", "--set", bad, "--apply", code=code)["error"]
        assert error["remediation"], bad
    dry = command("root", "--set", str(external), code=4)
    assert dry["data"]["dryRun"] and dry["data"]["new"] == str(external)
    command("root", "--set", str(external), "--apply")
    shown = command("root")["data"]
    assert shown == {
        "root": str(external),
        "external": True,
        "setting": str(external),
        "annotationsExport": str(external / "_expnote/annotations"),
    }
    registry = Path(os.environ["EXPNOTE_CONFIG_HOME"]) / "expnote/projects.toml"
    assert f'discussions_dir = "{external}"' in registry.read_text()


def test_in_place_adoption_and_generated_files(tmp_path):
    vault, proj, external = setup_external(tmp_path)
    command("root", "--set", str(external), "--apply")
    write(external / "ROADMAP.md", "# hand-written roadmap (invented)\n")
    topic = make_topic(external / "toy_discussion_20261201")
    before = snapshot(topic)
    vault_before = snapshot(vault)
    plan = command("import", str(topic), code=4)["data"]
    assert plan["inPlace"] is True and plan["topic"] == "toy_discussion_20261201"
    command("import", str(topic), "--apply")
    after = snapshot(topic)
    assert {k: v for k, v in after.items() if not k.startswith("_expnote/")} == before
    with AnnotationStore.open("mockid") as store:
        keys = sorted(d["file_key"] for d in store.rows("discussion_docs"))
    assert keys == [
        "@discuss/toy_discussion_20261201/01_question.md",
        "@discuss/toy_discussion_20261201/02_summary.md",
        "@discuss/toy_discussion_20261201/reports/01-1_note.md",
    ]
    item = command("read")["data"]["items"][0]
    assert item["body"] == "is this right?" and item["doc"]["path"].startswith(
        "@discuss/"
    )
    # A documents round entirely in the external root.
    write(topic / "reports/03_more.md", "# More\n\n" + AUTHOR + "\n## 1 B\n\nB.\n")
    command("publish", "--new-version", "reports/03_more.md", "--apply")
    respond_fixture(
        tmp_path,
        {
            "cursor": item["user_rev"],
            "ack": "upto",
            "relayed": [{"quote": "a constraint"}],
            "replies": [{"to": item["id"], "body": "Yes.", "refs": ["03 §1"]}],
            "rulings": [
                {
                    "title": "Constraint",
                    "decided": "Never X.",
                    "reason": "r",
                    "basis": "relayed[0]",
                    "category": "constraint",
                    "level": "project",
                }
            ],
        },
    )
    expected_generated = {
        "_expnote/annotations/docs/DOC-0001.jsonl",
        "_expnote/annotations/docs/DOC-0002.jsonl",
        "_expnote/annotations/docs/DOC-0003.jsonl",
        "_expnote/annotations/docs/DOC-0004.jsonl",
        "_expnote/annotations/project.jsonl",
        "_expnote/annotations/topics/toy_discussion_20261201.jsonl",
        "_expnote/CONSENSUS.md",
        "_expnote/DECISIONS.md",
        "_expnote/ROADMAP.md",
        "_expnote/FEEDBACK.md",
    }
    files = set(snapshot(external))
    assert expected_generated <= files
    # One set of generated files, in the root; nothing inside a topic folder.
    assert not [f for f in files if "/_expnote/" in f and not f.startswith("_expnote")]
    # The hand-written top-level file is untouched; nothing transient exists.
    assert (external / "ROADMAP.md").read_text().startswith("# hand-written")
    assert not [f for f in files if f.endswith(TRANSIENT) or "__pycache__" in f]
    assert not [f for f in files if Path(f).name.startswith(".")]
    # The vault received no discussion text: only the decision log changed.
    vault_after = snapshot(vault)
    changed = {
        k
        for k in set(vault_before) | set(vault_after)
        if vault_before.get(k) != vault_after.get(k)
    }
    context = open_project("mockid")
    assert not (context.resolved.project_dir / "discussions").exists()
    assert all("discussion" not in k and "annotations" not in k for k in changed), (
        changed
    )
    assert changed == set(), changed
    assert (external / "_expnote/rulings.jsonl").read_text().count('"decision"') == 1
    health = [
        f[0]
        for f in __import__("expnote.research.discussions", fromlist=["health"]).health(
            context
        )
    ]
    assert "DISCUSS_EXTERNAL_EDIT" not in health
    # Loose files and untracked folders of an external root are not checked;
    # untracked Markdown inside a tracked topic folder is.
    assert "DISCUSS_ORPHAN_FILE" not in health
    write(external / "other_folder/notes.md", "# other (invented)\n")
    write(topic / "99_untracked.md", "# untracked\n")
    orphans = [
        f[1]
        for f in __import__("expnote.research.discussions", fromlist=["health"]).health(
            context
        )
        if f[0] == "DISCUSS_ORPHAN_FILE"
    ]
    assert orphans == [str(topic / "99_untracked.md")]


def test_import_from_elsewhere_copies_and_nested_folders_are_refused(tmp_path):
    vault, proj, external = setup_external(tmp_path)
    command("root", "--set", str(external), "--apply")
    outside = make_topic(tmp_path / "elsewhere" / "copied_topic")
    plan = command("import", str(outside), code=4)["data"]
    assert plan["inPlace"] is False
    command("import", str(outside), "--apply")
    assert (external / "copied_topic/02_summary.md").is_file()
    assert (outside / "02_summary.md").is_file()
    nested = make_topic(external / "group" / "nested_topic")
    error = command("import", str(nested), "--apply", code=5)["error"]
    assert "directly under the root" in error["message"] and error["remediation"]
    other = make_topic(external / "named_topic")
    error = command("import", str(other), "--topic", "renamed", "--apply", code=5)[
        "error"
    ]
    assert "folder name" in error["message"]


def test_guard_allows_the_root_and_nothing_else_outside(tmp_path):
    from expnote.research.errors import ResearchError
    from expnote.research.writeback import WriteContext, vault_rel

    vault, proj, external = setup_external(tmp_path)
    command("root", "--set", str(external), "--apply")
    ctx = WriteContext.for_project(open_project("mockid"))
    assert vault_rel(ctx, external / "t" / "x.md") == "@discuss/t/x.md"
    stray = tmp_path / "other_repo" / "x.md"
    try:
        vault_rel(ctx, stray)
    except ResearchError as error:
        assert error.code == "USAGE_PATH_OUTSIDE_VAULT"
    else:
        raise AssertionError("a path outside vault and root was accepted")
    topic = make_topic(external / "t")
    command("import", str(topic), "--apply")
    write(tmp_path / "other_repo/reports/09_x.md", "# X\n\n" + AUTHOR)
    error = command(
        "publish", str(tmp_path / "other_repo/reports/09_x.md"), "--topic", "t",
        "--apply", code=5,
    )["error"]  # fmt: skip
    assert "inside the topic folder" in error["message"]
    assert not (tmp_path / "other_repo/_expnote").exists()


def test_moving_an_internal_project_to_an_external_root_and_back(tmp_path):
    """Existing annotations stay attached; files move, keys are rewritten."""
    vault, proj, external = setup_external(tmp_path)
    context = open_project("mockid")
    internal = document_dir(context.resolved, context.profile, "discuss")
    source = make_topic(tmp_path / "src" / "moved")
    command("import", str(source), "--apply")
    items_before = command("read", "--all")["data"]["items"]
    assert (internal / "moved/02_summary.md").is_file()
    error = command("root", "--set", str(external), "--apply", code=5)["error"]
    assert "--move" in error["remediation"]
    plan = command("root", "--set", str(external), "--move", code=4)["data"]
    assert {m["destination"] for m in plan["moves"]} >= {str(external / "moved")}
    command("root", "--set", str(external), "--move", "--apply")
    assert not (internal / "moved").exists()
    assert (external / "moved/02_summary.md").is_file()
    assert (external / "_expnote/FEEDBACK.md").is_file()
    assert not (external / "moved/_expnote").exists()
    assert (external / "_expnote/annotations/project.jsonl").is_file()
    assert not (context.resolved.material_dir / "ops/annotations").exists()
    items_after = command("read", "--all")["data"]["items"]
    assert [(a["id"], a["body"]) for a in items_after] == [
        (a["id"], a["body"]) for a in items_before
    ]
    assert items_after[0]["doc"]["path"] == "@discuss/moved/02_summary.md"
    assert "ingested" not in command("read")["meta"]
    # And back to the default root.
    command("root", "--clear", "--move", "--apply")
    assert (internal / "moved/02_summary.md").is_file()
    assert not (external / "moved").exists()
    assert command("read", "--all")["data"]["items"][0]["doc"]["path"].startswith(
        "discussions/"
    )


def test_web_ui_serves_external_documents(tmp_path):
    from expnote.research.web_routes import create_research_app

    vault, proj, external = setup_external(tmp_path)
    command("root", "--set", str(external), "--apply")
    topic = make_topic(external / "web_topic")
    command("import", str(topic), "--apply")
    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    base = "/api/research/projects/mockid/discussions"
    detail = client.get(f"{base}/topics/web_topic").json()
    assert detail["ok"], detail
    doc = next(
        d for d in detail["data"]["docs"] if d["file_key"].endswith("02_summary.md")
    )
    page = client.get(f"{base}/docs/{doc['doc_id']}").json()
    assert page["ok"] and "is this right?" in page["data"]["html"]
    assert json.dumps(page).count("@discuss/web_topic/02_summary.md") >= 1


def test_every_discussion_command_runs_with_an_external_root(tmp_path):
    import yaml
    from writekit import invoke

    vault, proj, external = setup_external(tmp_path)
    command("root", "--set", str(external), "--apply")
    topic = make_topic(external / "all_cmds")
    command("import", str(topic), "--apply")
    options = [{"label": "A", "description": "a"}, {"label": "B", "description": "b"}]
    decisions = write(
        tmp_path / "d.yaml",
        yaml.safe_dump({"decisions": [{"question": "Q?", "options": options}]}),
    )
    roadmap = write(
        tmp_path / "r.yaml",
        yaml.safe_dump(
            {
                "subjects": [{"add": {"ref": "s", "title": "Lane"}}],
                "nodes": [{"add": {"subject": "s", "kind": "claim", "statement": "S"}}],
            }
        ),
    )
    command("round", "open", "--mode", "documents", "--note", "n", "--apply")
    command("decision", "add", str(decisions), "--apply")
    respond_fixture(
        tmp_path,
        {"decisions": [{"question": "T?", "options": options,
                        "answer": {"option": "A", "quote": "A"}}]},
    )  # fmt: skip
    for args in (
        ("read",),
        ("find", "invented"),
        ("rulings",),
        ("ruling", "add", "--title", "T", "--decided", "D", "--quote", "q",
         "--apply"),
        ("consensus", "--format", "json"),
        ("roadmap", "apply", str(roadmap), "--apply"),
        ("roadmap", "--format", "json"),
        ("decision", "list", "--status", "all"),
        ("decision", "rule", "DQ-0002", "--title", "Rule", "--apply"),
        ("round", "list"),
        ("doc", "template"),
        ("signatures",),
        ("topic", "show"),
        ("map",),
        ("brief", "--body-file", str(write(tmp_path / "b.md", "Found $x$.")),
         "--model", "m", "--apply"),
        ("turn", "check"),
        ("export-store", "--apply"),
    ):  # fmt: skip
        result = invoke("discuss", *args, "--json")
        assert result.exit_code in (0, 1), (args, result.output)
    result = invoke("check", "--json")
    assert result.exit_code in (0, 1), result.output
    files = set(snapshot(external))
    assert not [f for f in files if f.endswith(TRANSIENT) or "__pycache__" in f]


# ---------------------------------------------------------------- vault boundary


def _closed_round_with_summary(tmp_path, external):
    command("root", "--set", str(external), "--apply")
    topic = make_topic(external / "promo")
    write(
        topic / "02_summary.md",
        "# Summary\n\n" + AUTHOR + "\n## Background\n\nSee [the note]"
        "(reports/01-1_note.md) and [web](https://example.com).\n\n"
        "by user: is this right?\n",
    )
    command("import", str(topic), "--apply")
    return topic


def test_external_root_keeps_discussion_rulings_out_of_the_vault(tmp_path):
    from expnote.research.decision_store import DecisionStore

    vault, proj, external = setup_external(tmp_path)
    _closed_round_with_summary(tmp_path, external)
    with DecisionStore.open("mockid") as decisions, decisions.transaction():
        decisions.insert(
            dict(
                number=1, id="TOY-DEC-0001", title="Plan decision", date="2026-12-03",
                layer="\u7814\u7a76", decided="Use plan A.", reason="r", plans=[],
                targets=["EXAMPLE-9100A"], supersedes=[], source="cli",
                scope="research", status="proposed",
            ),
            actor="cli",
        )  # fmt: skip
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "never X"}],
            "rulings": [
                {"title": "R", "decided": "Never X.", "reason": "r",
                 "basis": "relayed[0]"},
                {"title": "Proposed", "decided": "Maybe Y.", "reason": "r"},
            ],
        },
    )  # fmt: skip
    export = (proj / "ops/decisions.jsonl").read_text()
    assert "Use plan A." in export and "Never X." not in export
    assert "never X" not in export and "Maybe Y." not in export
    backup = (external / "_expnote/rulings.jsonl").read_text()
    assert "Never X." in backup and "Maybe Y." in backup and "plan A" not in backup


def test_internal_root_keeps_exporting_rulings_to_the_vault(tmp_path):
    root, proj = registered_vault(tmp_path)
    command("topic", "new", "20261207_t", "--title", "T", "--apply")
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "never X"}],
            "rulings": [
                {"title": "R", "decided": "Never X.", "reason": "r",
                 "basis": "relayed[0]"}
            ],
        },
    )  # fmt: skip
    assert "Never X." in (proj / "ops/decisions.jsonl").read_text()


def test_root_setting_writes_nothing_until_a_topic_exists(tmp_path):
    vault, proj, external = setup_external(tmp_path)
    command("root", "--set", str(external), "--apply")
    command("root")
    assert list(external.rglob("*")) == []


def _summary_doc():
    with AnnotationStore.open_for_preview("mockid") as store:
        return next(
            d["doc_id"]
            for d in store.rows("discussion_docs")
            if d["file_key"].endswith("02_summary.md")
        )


def test_promote_is_user_only_and_copies_vault_safe_files(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from expnote.cli import app
    from expnote.research import discuss_cli

    def invoke(*args, input=None):
        return CliRunner().invoke(app, [str(a) for a in args], input=input)

    vault, proj, external = setup_external(tmp_path)
    _closed_round_with_summary(tmp_path, external)
    respond_fixture(
        tmp_path,
        {"relayed": [{"quote": "open one"}]},
    )
    open_round = command("round", "list")["data"]["items"][-1]["round"]
    error = command("promote", "--round", str(open_round), code=5)["error"]
    assert "open" in error["message"] and error["remediation"]
    summary_round = next(
        r["round"]
        for r in command("round", "list")["data"]["items"]
        if any(d["path"].endswith("02_summary.md") for d in r["documents"])
    )
    doc = _summary_doc()
    # Two main documents: the user names the one to copy.
    command("promote", "--round", str(summary_round), code=2)
    plan = command("promote", "--round", str(summary_round), "--doc", doc, code=4)[
        "data"
    ]
    settled = proj / "discussions-settled"
    assert sorted(f["target"] for f in plan["files"]) == sorted(
        str(p)
        for p in (
            settled / "promo/02_summary.md",
            settled / "ROADMAP.md",
            settled / "CONSENSUS.md",
            settled / "DECISIONS.md",
        )
    )
    assert not settled.exists()
    # Not a terminal: refused, whatever flags or variables are set.
    monkeypatch.setenv("EXPNOTE_ACTOR", "user")
    refused = command(
        "promote", "--round", str(summary_round), "--doc", doc, "--apply", code=5
    )
    assert refused["error"]["code"] == "PROMOTE_USER_ONLY"
    assert "Web UI" in refused["error"]["remediation"]
    assert not settled.exists()
    # An interactive terminal with the wrong confirmation: nothing copied.
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)
    result = invoke(
        "discuss", "promote", "--round", str(summary_round), "--doc", doc, "--apply",
        input="nope\n",
    )
    assert result.exit_code == 5 and not settled.exists()
    result = invoke(
        "discuss", "promote", "--round", str(summary_round), "--doc", doc, "--apply",
        "--json",
        input="promo\n",
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    copy = (settled / "promo/02_summary.md").read_text()
    assert copy.startswith("> Copy promoted by the user from the expnote discussions")
    assert "`promo/02_summary.md`" in copy.splitlines()[0]
    assert "the note (`reports/01-1_note.md`)" in copy
    assert "[web](https://example.com)" in copy
    assert "@discuss/" not in copy and str(external) not in copy
    for name in ("ROADMAP.md", "CONSENSUS.md", "DECISIONS.md"):
        text = (settled / name).read_text()
        assert text.startswith("> Copy promoted") and "@discuss/" not in text
    assert not (settled / "promo/reports").exists()
    # A vault copy edited by hand is never overwritten.
    (settled / "CONSENSUS.md").write_text("edited in Obsidian\n")
    again = invoke(
        "discuss", "promote", "--round", str(summary_round), "--doc", doc, "--apply",
        "--json",
        input="promo\n",
    )  # fmt: skip
    assert again.exit_code == 5 and "EXPORT_DIVERGED" in again.output


def test_web_ui_promotes_a_closed_round_only(tmp_path):
    from expnote.research.web_routes import create_research_app

    vault, proj, external = setup_external(tmp_path)
    _closed_round_with_summary(tmp_path, external)
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    headers = {"X-Expnote-Token": app.state.research.write_token}
    base = "/api/research/projects/mockid/discussions"
    rounds = command("round", "list")["data"]["items"]
    closed = next(
        r["round"]
        for r in rounds
        if any(d["path"].endswith("02_summary.md") for d in r["documents"])
    )
    assert (
        client.post(f"{base}/topics/promo/rounds/{closed}/promote", json={}).status_code
        == 403
    )
    ok = client.post(
        f"{base}/topics/promo/rounds/{closed}/promote",
        headers=headers,
        json={"docs": [_summary_doc()]},
    ).json()
    assert ok["ok"], ok
    assert (proj / "discussions-settled/promo/02_summary.md").is_file()
    command("round", "open", "--apply")
    current = command("round", "list")["data"]["items"][-1]["round"]
    refused = client.post(
        f"{base}/topics/promo/rounds/{current}/promote", headers=headers, json={}
    ).json()
    assert not refused["ok"] and "open" in refused["error"]["message"]


# ---------------------------------------------------------------- fourth pass


def test_doctor_finds_and_removes_stale_temps_in_the_external_root(tmp_path):
    import time

    from writekit import invoke

    vault, proj, external = setup_external(tmp_path)
    _closed_round_with_summary(tmp_path, external)
    stale = external / "promo" / ".02_summary.md.expnote.1.deadbeef.tmp"
    stale.write_text("leftover")
    old = time.time() - 3 * 3600
    os.utime(stale, (old, old))
    report = json.loads(invoke("doctor", "--json").stdout)
    check = next(c for c in report["data"]["checks"] if c["id"] == "stale-temps")
    assert "@discuss/promo/.02_summary.md.expnote.1.deadbeef.tmp" in check["items"]
    fixed = invoke("doctor", "--apply", "--json")
    assert fixed.exit_code in (0, 1), fixed.output
    assert not stale.exists()


def test_symlinked_topic_folder_is_refused(tmp_path):
    vault, proj, external = setup_external(tmp_path)
    command("root", "--set", str(external), "--apply")
    elsewhere = make_topic(tmp_path / "elsewhere" / "real_topic")
    (external / "linked_topic").symlink_to(elsewhere, target_is_directory=True)
    error = command("import", str(external / "linked_topic"), code=5)["error"]
    assert "symbolic link" in error["message"] and error["remediation"]


def test_unreadable_file_is_a_coded_error(tmp_path):
    from writekit import invoke

    vault, proj, external = setup_external(tmp_path)
    topic = _closed_round_with_summary(tmp_path, external)
    locked = topic / "reports/01-1_note.md"
    locked.chmod(0)
    try:
        if os.access(locked, os.R_OK):  # running as root: permissions not enforced
            return
        # Documents are read from the store: read and publish do not need the
        # file; health reports it, and exporting over it is a coded error.
        read = command("read")
        # Besides the turn check's findings (see test_discussion_turn.py).
        assert [
            w["code"] for w in read["warnings"] if w["code"] not in TURN_CODES
        ] == []
        context = open_project("mockid")
        from expnote.research.discussions import health

        assert "DISCUSS_UNREADABLE" in [f[0] for f in health(context)]
        scratch = write(tmp_path / "new.md", "# New\n")
        published = command(
            "publish", "--new-version", "reports/01-1_note.md", "--from", str(scratch),
            "--allow-no-author-block", "--force-unread", "--apply",
        )["data"]["documents"][0]  # fmt: skip
        locked.chmod(0o644)
        assert locked.read_text() != "# New\n"
        locked.chmod(0)
        result = invoke(
            "methodology", "doc", "export", published["doc_id"], "--apply", "--json"
        )
        assert "Traceback" not in result.output
        error = json.loads(result.stdout)["error"]
        assert error["code"] == "FILE_UNREADABLE" and error["remediation"]
    finally:
        locked.chmod(0o644)


def test_check_passes_with_discussion_rulings(tmp_path):
    from writekit import invoke

    registered_vault(tmp_path)
    baseline = invoke("check", "--json")
    command("topic", "new", "20261207_t", "--title", "T", "--apply")
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "never X"}],
            "rulings": [
                {"title": "R", "decided": "Never X.", "reason": "r",
                 "basis": "relayed[0]"},
            ],
        },
    )  # fmt: skip
    after = invoke("check", "--json")
    assert after.exit_code == baseline.exit_code, after.output
    assert "DEC.SECTION_MISSING" not in after.stdout
    assert "DEC.NO_OPTIONS" not in after.stdout


def test_a_machine_without_the_root_works_and_can_set_it(tmp_path):
    """After a backup is restored on a new machine, only the user knows where the
    discussions folder is: every page opens, and `root --set` binds it."""
    from expnote.research.registry import load_registry, save_registry
    from expnote.research.web_routes import create_research_app

    _, _, external = setup_external(tmp_path)
    command("root", "--set", str(external), "--apply")
    topic = make_topic(external / "toy_topic")
    command("import", str(topic), "--apply")
    registry = load_registry()
    registry.projects["mockid"].discussions_dir = ""
    save_registry(registry)

    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    base = "/api/research/projects/mockid"
    for page in ("home", "plans", "todos", "check", "doctor", "methodology"):
        answer = client.get(f"{base}/{page}")
        assert answer.status_code == 200, (page, answer.text)
    findings = client.get(f"{base}/check").json()["data"]["findings"]
    (unset,) = [f for f in findings if f["code"] == "DISCUSS_ROOT_UNSET"]
    assert "3 document(s)" in unset["message"] and "root --project" in unset["message"]
    assert command("read")["data"]["items"][0]["body"] == "is this right?"

    # What was exported to the default place meanwhile does not stand in the way.
    command("export-store", "--apply")
    before = snapshot(topic)
    dry = command("root", "--set", str(external), code=4)["data"]
    assert dry["moves"] == []
    command("root", "--set", str(external), "--apply")
    assert snapshot(topic) == before
    findings = client.get(f"{base}/check").json()["data"]["findings"]
    assert "DISCUSS_ROOT_UNSET" not in {f["code"] for f in findings}
    write(topic / "reports/03_more.md", "# More\n\n" + AUTHOR + "\n## 1 B\n\nB.\n")
    command("publish", "--new-version", "reports/03_more.md", "--apply")
