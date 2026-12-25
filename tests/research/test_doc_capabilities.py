"""Edit and annotate switches: precedence, the user-only CLI, the Web endpoints
and the body-only edit of a SQLite-carried Overview document."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import tomllib
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from readkit import invoke

from expnote.research import discuss_cli
from expnote.research import doc_capabilities as caps
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.carriers import SqliteCarrier
from expnote.research.document_model import load_document
from expnote.research.errors import ResearchError
from expnote.research.view import open_view
from expnote.research.web_routes import create_research_app
from expnote.research.writeback import project_state_dir
from expnote.workspace import config_home

PID = "demo-standalone"
BASE = f"/api/research/projects/{PID}"
ANALYSIS = (
    "---\ntype: research-guide\ntitle: Demo guide\n---\n# Demo guide\n\n"
    "Guide paragraph about the standalone project.\n"
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _events():
    path = project_state_dir(PID) / "events.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture
def world(tmp_path):
    assert invoke("project", "init", PID, "--apply", "--json").exit_code == 0
    made = invoke(
        "new", "plan", "--id", "PLAN-1", "--title", "Demo plan", "--apply",
        "--json", "--project", PID,
    )  # fmt: skip
    assert made.exit_code == 0, made.output
    with AnnotationStore.open(PID) as store, store.transaction():
        SqliteCarrier(store, actor="cli").create(
            kind="analysis",
            slug="Demo guide",
            title="Demo guide",
            data=ANALYSIS.encode(),
        )
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    headers = {"X-Expnote-Token": app.state.research.write_token}
    return client, headers


def _annotation_block(client, kind, ident):
    page = "plans" if kind == "plan" else "note"
    response = client.get(
        f"{BASE}/{page}/{ident}", params={"annotations": "1", "refresh": "true"}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["annotation"]


# ---- precedence --------------------------------------------------------------


def test_builtin_matrix():
    sqlite = {"carrier": "sqlite", "status": "draft"}
    expected = {
        "methodology": (True, False),
        "plan": (True, True),
        "result": (True, True),
        "analysis": (True, True),
        "runs_doc": (True, True),
        "evidence": (True, False),
    }
    assert set(caps.KINDS) == set(expected)
    for kind, (annotate, edit) in expected.items():
        got = caps.resolve(kind, project={}, global_={}, facts=sqlite)
        assert (got["annotate"], got["edit"]) == (annotate, edit), kind
    assert caps.resolve("plain-note", project={}, global_={})["annotate"] is False


def test_project_beats_global_beats_builtin():
    facts = {"carrier": "sqlite", "status": "draft"}
    on = caps.resolve("evidence", project={}, global_={"evidence": {"edit": True}},
                      facts=facts)  # fmt: skip
    assert on["edit"] is True and on["editSource"] == "global"
    off = caps.resolve(
        "evidence",
        project={"evidence": {"edit": False}},
        global_={"evidence": {"edit": True}},
        facts=facts,
    )
    assert off["edit"] is False and off["editSource"] == "project"
    plain = caps.resolve("plan", project={}, global_={}, facts=facts)
    assert plain["editSource"] == "builtin"
    # `annotate` and `edit` resolve independently.
    mixed = caps.resolve(
        "plan",
        project={"plan": {"annotate": False}},
        global_={"plan": {"edit": False}},
        facts=facts,
    )
    assert (mixed["annotate"], mixed["edit"]) == (False, False)
    assert (mixed["annotateSource"], mixed["editSource"]) == ("project", "global")


@pytest.mark.parametrize(
    ("kind", "facts", "lock"),
    [
        ("plan", {"carrier": "file", "status": "draft"}, "carrier_not_sqlite"),
        ("analysis", {"carrier": "file"}, "carrier_not_sqlite"),
        ("plan", {"carrier": "sqlite", "status": "approved"}, "status_not_draft"),
        ("result", {"carrier": "sqlite", "status": "first-read"}, "status_not_draft"),
        ("analysis", {"carrier": "sqlite", "frozen": True}, "frozen"),
        ("analysis", {"carrier": "sqlite", "historical": True}, "historical_version"),
        ("runs_doc", {"readonly": True}, "readonly_workspace"),
    ],
)
def test_a_document_lock_beats_every_override(kind, facts, lock):
    everything_on = {kind: {"edit": True, "annotate": True}}
    got = caps.resolve(kind, project=everything_on, global_=everything_on,
                       facts=facts)  # fmt: skip
    assert got["edit"] is False
    assert got["editLock"] == lock and got["editSource"] == "lock"
    assert got["annotate"] is True
    denied = caps.deny_edit(got, "X")
    assert denied.code == "DOC_LOCKED" and denied.details["editLock"] == lock


def _page_caps(**changed):
    """A Runs/Overview page's capabilities: all on, less what `changed` says."""
    return {
        "annotate": True,
        "edit": True,
        "editLock": None,
        "configError": None,
        "editSource": "builtin",
        "readonlyReason": None,
        **changed,
    }


_OFF = {"annotate": False}
_LOCKED = {"edit": False, "editSource": "lock"}


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, _page_caps()),
        (
            {"readonly": True},
            _page_caps(**_OFF, **_LOCKED, editLock="readonly_workspace",
                       readonlyReason="readonly workspace"),
        ),
        (
            {"historical": True},
            _page_caps(**_OFF, **_LOCKED, editLock="historical_version",
                       readonlyReason="historical version"),
        ),
        (
            {"readonly": True, "historical": True},
            _page_caps(**_OFF, **_LOCKED, editLock="readonly_workspace",
                       readonlyReason="historical version"),
        ),
        (
            {"project_layer": {"runs_doc": {"annotate": False}}},
            _page_caps(**_OFF, readonlyReason="annotations switched off"),
        ),
    ],
)  # fmt: skip
def test_runs_page_capabilities(kwargs, expected):
    from expnote.research import runs_docs

    assert runs_docs.capabilities(**kwargs) == expected


def test_an_unreadable_project_layer_closes_a_runs_page():
    """An `InvalidLayer` is never read as "no overrides" (it is an empty
    dict, so `layer or {}` would have been)."""
    from expnote.research import runs_docs

    got = runs_docs.capabilities(project_layer=caps.InvalidLayer("bad layer"))
    assert got == _page_caps(
        **_OFF,
        edit=False,
        editLock="config_invalid",
        editSource="invalid",
        configError="bad layer",
        readonlyReason="bad layer",
    )


def test_a_methodology_page_reads_no_layer():
    fixed = {
        "annotate": True,
        "edit": False,
        "editLock": "unsupported_kind",
        "readonlyReason": None,
    }
    off = {"methodology": {"annotate": False}}
    assert caps.page_capabilities("methodology") == fixed
    assert caps.page_capabilities("methodology", project_layer=off) == fixed
    unreadable = caps.InvalidLayer("bad layer")
    assert caps.page_capabilities("methodology", project_layer=unreadable) == fixed


def test_a_switched_off_edit_is_not_a_lock():
    got = caps.resolve(
        "plan",
        project={"plan": {"edit": False}},
        global_={},
        facts={"carrier": "sqlite", "status": "draft"},
    )
    assert got["editLock"] is None
    assert caps.deny_edit(got).code == "EDIT_DISABLED"


def test_settings_are_validated():
    assert caps.normalize({"plan": {"edit": False}, "runs_doc": {"annotate": True}})
    for bad in (
        {"nonsense": {"edit": True}},
        {"plan": {"nonsense": True}},
        {"plan": {"edit": "yes"}},
        {"methodology": {"edit": True}},
    ):
        with pytest.raises(ResearchError):
            caps.normalize(bad)
    assert caps.normalize({"nonsense": {}, "plan": {"edit": 3}}, strict=False) == {}
    assert caps.apply_change({"plan": {"edit": False}}, "plan", edit="inherit") == {}


def test_global_file_round_trips_and_a_corrupt_one_fails_closed(tmp_path):
    assert caps.load_global() == {}
    caps.save_global({"plan": {"edit": False}, "runs_doc": {"annotate": False}})
    path = config_home() / caps.GLOBAL_FILE
    assert tomllib.loads(path.read_text()) == {
        "plan": {"edit": False},
        "runs_doc": {"annotate": False},
    }
    assert caps.load_global() == {
        "plan": {"edit": False},
        "runs_doc": {"annotate": False},
    }
    path.write_text("not = [valid")
    with pytest.raises(ResearchError) as error:
        caps.load_global()
    assert error.value.code == "CONFIG_INVALID"
    # a corrupt file is never read as "no overrides": resolving closes
    resolved = caps.resolve("runs_doc", facts={})
    assert (resolved["annotate"], resolved["edit"]) == (False, False)
    assert resolved["editLock"] == "config_invalid"
    # ... and a save is refused, so the user's file is not overwritten
    with pytest.raises(ResearchError):
        caps.set_switches("global", "plan", edit=False)
    assert path.read_text() == "not = [valid"


# ---- the user-only CLI ---------------------------------------------------------


def test_show_lists_every_kind(world):
    result = invoke("project", "doc-caps", "show", "--project", PID, "--json")
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)["data"]
    kinds = {row["kind"]: row for row in data["kinds"]}
    assert set(kinds) == set(caps.KINDS)
    assert kinds["plan"]["edit"] == {
        "value": True, "source": "builtin", "builtin": True,
        "global": None, "project": None,
    }  # fmt: skip
    assert kinds["evidence"]["edit"]["value"] is False


def test_set_is_a_dry_run_by_default(world):
    result = invoke("project", "doc-caps", "set", "--kind", "plan", "--edit", "off",
                    "--project", PID, "--json")  # fmt: skip
    assert result.exit_code == 4, result.output
    data = json.loads(result.stdout)["data"]
    assert data["dryRun"] is True and data["after"] == {"plan": {"edit": False}}
    assert "--apply" in data["confirmCommand"]
    with AnnotationStore.open_for_preview(PID) as store:
        assert caps.load_project(store) == {}


def test_set_apply_is_refused_without_a_terminal(world):
    result = invoke("project", "doc-caps", "set", "--kind", "plan", "--edit", "off",
                    "--project", PID, "--apply", "--json")  # fmt: skip
    assert result.exit_code == 5, result.output
    assert json.loads(result.stdout)["error"]["code"] == "USER_ONLY"
    with AnnotationStore.open_for_preview(PID) as store:
        assert caps.load_project(store) == {}


def test_set_apply_in_a_terminal_confirms_writes_and_audits(world, monkeypatch):
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)
    wrong = invoke("project", "doc-caps", "set", "--kind", "plan", "--edit", "off",
                   "--project", PID, "--apply", "--json", )  # fmt: skip
    assert wrong.exit_code != 0  # no input typed: not confirmed
    from typer.testing import CliRunner

    from expnote.cli import app

    typed = CliRunner().invoke(
        app,
        ["project", "doc-caps", "set", "--kind", "plan", "--edit", "off",
         "--project", PID, "--apply", "--json"],
        input="plan\n",
    )  # fmt: skip
    assert typed.exit_code == 0, typed.output
    with AnnotationStore.open_for_preview(PID) as store:
        assert caps.load_project(store) == {"plan": {"edit": False}}
    audit = [
        e["payload"] for e in _events() if e["payload"].get("op") == "doc-capabilities"
    ]
    assert audit and audit[-1]["scope"] == "project" and audit[-1]["kind"] == "plan"
    assert audit[-1]["after"] == {"plan": {"edit": False}}
    mismatch = CliRunner().invoke(
        app,
        ["project", "doc-caps", "set", "--kind", "plan", "--edit", "inherit",
         "--project", PID, "--apply", "--json"],
        input="result\n",
    )  # fmt: skip
    assert mismatch.exit_code == 5
    with AnnotationStore.open_for_preview(PID) as store:
        assert caps.load_project(store) == {"plan": {"edit": False}}


def test_set_global_scope_writes_the_user_file(world, monkeypatch):
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)
    from typer.testing import CliRunner

    from expnote.cli import app

    done = CliRunner().invoke(
        app,
        ["project", "doc-caps", "set", "--kind", "runs_doc", "--annotate", "off",
         "--scope", "global", "--apply", "--json"],
        input="runs_doc\n",
    )  # fmt: skip
    assert done.exit_code == 0, done.output
    assert caps.load_global() == {"runs_doc": {"annotate": False}}
    audit = (project_state_dir(PID).parent.parent / "events.jsonl").read_text()
    assert "doc-capabilities" in audit and '"scope": "global"' in audit


def test_methodology_and_unknown_kinds_cannot_be_set(world):
    for kind in ("methodology", "bogus"):
        result = invoke("project", "doc-caps", "set", "--kind", kind, "--edit", "on",
                        "--project", PID, "--json")  # fmt: skip
        assert result.exit_code == 2, result.output


# ---- the Web endpoints ---------------------------------------------------------


def test_web_capabilities_need_the_token_and_are_audited(world):
    client, headers = world
    url = f"{BASE}/document-capabilities"
    got = client.get(url)
    assert got.status_code == 200
    assert {r["kind"] for r in got.json()["data"]["kinds"]} == set(caps.KINDS)
    refused = client.put(url, json={"kind": "plan", "edit": False})
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "FORBIDDEN_TOKEN"
    put = client.put(url, headers=headers, json={"kind": "plan", "edit": False})
    assert put.status_code == 200, put.text
    plan = next(r for r in put.json()["data"]["kinds"] if r["kind"] == "plan")
    assert plan["edit"]["value"] is False and plan["edit"]["source"] == "project"
    ops = [
        e["payload"] for e in _events() if e["payload"].get("op") == "doc-capabilities"
    ]
    assert ops[-1]["actor"] == "gui"
    bad = client.put(url, headers=headers, json={"kind": "methodology", "edit": True})
    assert bad.status_code == 422
    inherit = client.put(url, headers=headers, json={"kind": "plan", "edit": "inherit"})
    plan = next(r for r in inherit.json()["data"]["kinds"] if r["kind"] == "plan")
    assert plan["edit"]["source"] == "builtin"


def test_web_global_capabilities(world):
    client, headers = world
    url = "/api/research/document-capabilities"
    assert client.put(url, json={"kind": "runs_doc", "edit": False}).status_code == 403
    put = client.put(url, headers=headers, json={"kind": "runs_doc", "edit": False})
    assert put.status_code == 200, put.text
    assert caps.load_global() == {"runs_doc": {"edit": False}}
    assert client.get(url).json()["data"]["global"] == {"runs_doc": {"edit": False}}


# ---- the body-only edit --------------------------------------------------------


def _plan(client):
    block = _annotation_block(client, "plan", "PLAN-1")
    return block


def test_overview_get_carries_capabilities(world):
    client, _ = world
    block = _plan(client)
    assert block["capabilities"]["edit"] is True
    assert block["capabilities"]["editLock"] is None
    guide = _annotation_block(client, "analysis", "Demo guide")
    assert guide["capabilities"]["edit"] is True


def test_edit_replaces_the_body_and_keeps_the_frontmatter(world):
    client, headers = world
    url = f"{BASE}/documents/plan/PLAN-1/body"
    read = client.get(url)
    assert read.status_code == 200, read.text
    shown = read.json()["data"]
    assert "---" not in shown["body"].split("\n")[0]
    with open_view(PID) as view:
        before = load_document(view, "plan", "PLAN-1")
        stored_text = before.carried_text()
    head = stored_text[: stored_text.index(shown["body"])]
    assert head.startswith("---\n") and head.rstrip().endswith("---")
    new_body = shown["body"] + "\nAn added line.\n"
    done = client.put(
        url,
        headers=headers,
        json={"mode": "new-version",
            "body": new_body, "expectedSha256": shown["sha256"],
              "changeNote": "add a line"},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    data = done.json()["data"]
    assert data["versionSeq"] == 2 and data["body"] == new_body
    assert "An added line." in data["html"]
    assert data["capabilities"]["edit"] is True
    assert data["annotation"]["versionSeq"] == 2
    with open_view(PID) as view:
        after = load_document(view, "plan", "PLAN-1")
        assert after.carried_text() == head + new_body
    with closing(sqlite3.connect(store_path(PID))) as conn:
        rows = conn.execute(
            "SELECT version_seq, source, change_note FROM doc_versions "
            "WHERE doc_id=(SELECT doc_id FROM discussion_docs "
            "WHERE slug LIKE '%PLAN-1%'"
            " AND doc_kind='plan') ORDER BY version_seq"
        ).fetchall()
    assert rows[-1] == (2, "edit", "add a line")
    ops = [e["payload"] for e in _events() if e["payload"].get("op") == "doc.edit"]
    assert ops and ops[-1]["afterSha256"] == data["sha256"]
    assert ops[-1]["beforeSha256"] == shown["sha256"]


def test_edit_refuses_a_stale_hash(world):
    client, headers = world
    url = f"{BASE}/documents/plan/PLAN-1/body"
    shown = client.get(url).json()["data"]
    stale = client.put(
        url, headers=headers,
        json={"mode": "new-version",
            "body": "x\n", "expectedSha256": _sha("not the text")},
    )  # fmt: skip
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "CONFLICT"
    again = client.get(url).json()["data"]
    assert again["sha256"] == shown["sha256"] and again["body"] == shown["body"]
    missing = client.put(url, headers=headers, json={"mode": "new-version",
        "body": "x\n"})
    assert missing.status_code == 422
    assert (
        client.put(url, json={"mode": "new-version",
            "body": "x\n", "expectedSha256": "a" * 64}).status_code
        == 403
    )


def test_edit_refuses_when_switched_off_or_locked(world, monkeypatch):
    client, headers = world
    url = f"{BASE}/documents/plan/PLAN-1/body"
    shown = client.get(url).json()["data"]
    client.put(f"{BASE}/document-capabilities", headers=headers,
               json={"kind": "plan", "edit": False})  # fmt: skip
    off = client.put(
        url,
        headers=headers,
        json={"mode": "new-version", "body": "x\n", "expectedSha256": shown["sha256"]},
    )
    assert off.status_code == 403, off.text
    assert off.json()["error"]["code"] == "EDIT_DISABLED"
    client.put(f"{BASE}/document-capabilities", headers=headers,
               json={"kind": "plan", "edit": "inherit"})  # fmt: skip
    # A plan past `draft` (its status comes from the workflow overlay) is
    # locked, whatever the switches say.
    from expnote.research.document_model import OverviewDoc

    real = OverviewDoc.doc_facts

    def approved(self, *, historical=False):
        return {**real(self, historical=historical), "status": "approved"}

    monkeypatch.setattr(OverviewDoc, "doc_facts", approved)
    client.put(f"{BASE}/document-capabilities", headers=headers,
               json={"kind": "plan", "edit": True})  # fmt: skip
    block = _annotation_block(client, "plan", "PLAN-1")
    assert block["capabilities"]["edit"] is False
    assert block["capabilities"]["editLock"] == "status_not_draft"
    fresh = client.get(url).json()["data"]
    locked = client.put(
        url,
        headers=headers,
        json={"mode": "new-version", "body": "x\n", "expectedSha256": fresh["sha256"]},
    )
    assert locked.status_code == 403, locked.text
    assert locked.json()["error"]["code"] == "DOC_LOCKED"
    # Annotating is a separate switch: it still works on a locked plan.
    assert block["capabilities"]["annotate"] is True


def test_an_annotation_stays_on_the_version_it_was_made_on(world):
    client, headers = world
    block = _plan(client)
    made = client.post(
        f"{BASE}/documents/plan/PLAN-1/annotations",
        headers=headers,
        json={"body": "before the edit", "anchor": {"exact": "Demo"},
              "expectedSha256": block["sha256"]},
    )  # fmt: skip
    assert made.status_code == 200, made.text
    annotation = made.json()["data"]["annotation"]
    url = f"{BASE}/documents/plan/PLAN-1/body"
    shown = client.get(url).json()["data"]
    done = client.put(url, headers=headers,
                      json={"mode": "new-version", "body": shown["body"] + "\nMore.\n",
                            "expectedSha256": shown["sha256"]})  # fmt: skip
    assert done.status_code == 200, done.text
    now = _annotation_block(client, "plan", "PLAN-1")
    assert now["versionSeq"] == 2 and now["annotations"] == []
    old = client.get(
        f"{BASE}/plans/PLAN-1",
        params={"annotations": "1", "version": "1", "refresh": "true"},
    ).json()["data"]["annotation"]
    assert [a["id"] for a in old["annotations"]] == [annotation["id"]]
    assert old["capabilities"]["edit"] is False
    assert old["capabilities"]["editLock"] == "historical_version"
    assert [v["source"] for v in old["versions"]][-1] == "edit"


def test_annotating_can_be_switched_off(world):
    client, headers = world
    client.put(f"{BASE}/document-capabilities", headers=headers,
               json={"kind": "plan", "annotate": False})  # fmt: skip
    block = _plan(client)
    assert block["capabilities"]["annotate"] is False
    refused = client.post(
        f"{BASE}/documents/plan/PLAN-1/annotations",
        headers=headers,
        json={"body": "x", "anchor": {}, "expectedSha256": block["sha256"]},
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "ANNOTATE_DISABLED"


def test_a_vault_file_document_cannot_be_edited(tmp_path):
    from writekit import registered_vault

    registered_vault(tmp_path)
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    headers = {"X-Expnote-Token": app.state.research.write_token}
    block = client.get(
        "/api/research/projects/mockid/plans/PLAN-900A",
        params={"annotations": "1", "refresh": "true"},
    ).json()["data"]["annotation"]
    assert block["capabilities"]["edit"] is False
    assert block["capabilities"]["editLock"] == "carrier_not_sqlite"
    refused = client.put(
        "/api/research/projects/mockid/documents/plan/PLAN-900A/body",
        headers=headers,
        json={"mode": "new-version", "body": "x\n", "expectedSha256": block["sha256"]},
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "DOC_LOCKED"
