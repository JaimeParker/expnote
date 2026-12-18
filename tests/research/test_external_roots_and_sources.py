"""External source roots (`external-roots.json`, `project mount ...`) and the
`file` and `uri` source references that use them (schema v25).

All content is invented placeholder text; roots live under the test's tmp dir.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket

import pytest
from fastapi.testclient import TestClient
from readkit import runner
from writekit import invoke as write_invoke
from writekit import registered_vault

from expnote.cli import app as cli_app
from expnote.research import discuss_cli, external_roots
from expnote.research import methodology_cli as mc
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError
from expnote.research.web_routes import create_research_app
from expnote.research.writeback import research_state_dir
from expnote.workspace import config_home, data_home

AGENT = "agent:model-x"
CLI_AGENT = ("--agent", "model-x")
M = "/api/research/projects/mockid/methodology"
LIMIT = 2 * 1024 * 1024


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def mcli(*args, code=0):
    result = write_invoke("methodology", *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def mount(*args, code=0, input=None):
    result = runner.invoke(
        cli_app, ["project", "mount", *map(str, args), "--json"], input=input
    )
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


class World:
    def __init__(self, tmp_path):
        registered_vault(tmp_path)
        self.tmp = tmp_path
        self.root = tmp_path / "ext" / "lab"
        self.root.mkdir(parents=True)
        self.outside = tmp_path / "outside"
        self.outside.mkdir()
        self.client = TestClient(
            create_research_app(), base_url="http://127.0.0.1:8812"
        )

    def put(self, rel, data=b"Placeholder text.\n"):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def store(self):
        return AnnotationStore.open("mockid")

    def risk(self):
        with self.store() as s:
            return ms.add_risk(
                s, statement="Placeholder risk.", fallback="F.", by=AGENT
            )

    def attach(self, rec=None, **options):
        rec = rec or self.risk()
        with self.store() as s:
            return ms.add_source(s, rec, by=AGENT, **options)

    def row(self, ref_id):
        with self.store() as s:
            return ms.source_row(s, ref_id)

    def view(self, ref_id):
        return self.client.get(f"{M}/sources/{ref_id}/view")


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def lab(world):
    external_roots.add_root("lab", str(world.root), "invented")
    return world


@pytest.fixture
def interactive(monkeypatch):
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)


# ---- the registry -----------------------------------------------------------------


def test_registry_crud_in_its_own_file(world):
    assert external_roots.load_roots() == []
    entry = external_roots.add_root("lab", str(world.root), " invented ")
    assert entry.path == world.root.resolve() and entry.label == "invented"
    other = world.tmp / "ext" / "two"
    other.mkdir()
    external_roots.add_root("a.b_c-2", str(other))
    assert [r.id for r in external_roots.load_roots()] == ["a.b_c-2", "lab"]
    document = json.loads((config_home() / "external-roots.json").read_text())
    assert document["kind"] == "expnote-external-roots"
    assert [r["id"] for r in document["roots"]] == ["a.b_c-2", "lab"]
    # Never the media roots' file.
    assert not (config_home() / "run-media.json").exists()
    with pytest.raises(ResearchError) as dup:
        external_roots.add_root("lab", str(other))
    assert dup.value.code == "EXTERNAL_ROOT_EXISTS"
    assert external_roots.remove_root("lab").id == "lab"
    assert [r.id for r in external_roots.load_roots()] == ["a.b_c-2"]
    with pytest.raises(ResearchError) as unknown:
        external_roots.remove_root("lab")
    assert unknown.value.code == "EXTERNAL_ROOT_UNKNOWN"


def test_a_media_root_registry_is_left_alone(world):
    from expnote.run_media import roots as media

    media.add_root(str(world.root))
    before = media.roots_path().read_bytes()
    external_roots.add_root("lab", str(world.root))
    assert media.roots_path().read_bytes() == before
    assert [r.id for r in external_roots.load_roots()] == ["lab"]


@pytest.mark.parametrize("content", ["{not json", "[]", '{"kind": "other"}', "\xff"])
def test_a_corrupt_file_fails_closed_and_is_never_overwritten(world, content):
    path = config_home() / "external-roots.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("latin-1"))
    with pytest.raises(ResearchError) as error:
        external_roots.load_roots()
    assert error.value.code == "CONFIG_INVALID"
    with pytest.raises(ResearchError) as again:
        external_roots.add_root("lab", str(world.root))
    assert again.value.code == "CONFIG_INVALID"
    assert path.read_bytes() == content.encode("latin-1")
    body = mount("list", code=6)
    assert body["error"]["code"] == "CONFIG_INVALID"


def test_a_malformed_entry_is_config_invalid(world):
    path = config_home() / "external-roots.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"id": "bad id", "path": str(world.root)}
    path.write_text(
        json.dumps({"kind": external_roots.KIND, "roots": [entry]}), encoding="utf-8"
    )
    with pytest.raises(ResearchError) as error:
        external_roots.load_roots()
    assert error.value.code == "CONFIG_INVALID"


@pytest.mark.parametrize(
    "root_id", ["", "-x", ".x", "a b", "a:b", "a/b", "x" * 65, "é"]
)
def test_a_bad_root_id_is_refused(world, root_id):
    with pytest.raises(ResearchError) as error:
        external_roots.add_root(root_id, str(world.root))
    assert error.value.code == "EXTERNAL_ROOT_ID"


def test_roots_that_are_too_broad_or_internal_are_refused(world, monkeypatch):
    home = world.tmp / "home"
    (home / "work").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    config_home().mkdir(parents=True, exist_ok=True)
    data_home().mkdir(parents=True, exist_ok=True)
    (config_home() / "inside").mkdir(parents=True, exist_ok=True)
    link = world.tmp / "link"
    link.symlink_to(world.root, target_is_directory=True)
    (world.tmp / "file.txt").write_text("x")
    refused = [
        "/",
        "/tmp",
        "/home",
        str(home),  # the home directory itself
        str(world.tmp),  # holds the home and the expnote homes
        str(home.parent),
        str(config_home()),
        str(config_home().parent),
        str(config_home() / "inside"),
        str(data_home()),
        str(link),  # a symbolic link
        str(world.tmp / "file.txt"),  # not a directory
        str(world.tmp / "missing"),
        "relative/dir",
        "",
        "a\0b",
    ]
    for text in refused:
        with pytest.raises(ResearchError) as error:
            external_roots.validate_root_path(text)
        assert error.value.code == "EXTERNAL_ROOT_REFUSED", text
    # A directory inside the home is fine.
    assert (
        external_roots.validate_root_path(str(home / "work"))
        == (home / "work").resolve()
    )
    assert external_roots.load_roots() == []


# ---- `project mount` --------------------------------------------------------------


def test_mount_list_is_read_only_and_works_for_agents(lab):
    body = mount("list")
    assert body["ok"] and [r["id"] for r in body["data"]["roots"]] == ["lab"]
    assert body["data"]["roots"][0]["path"] == str(lab.root.resolve())
    assert body["data"]["roots"][0]["label"] == "invented"


def test_mount_add_dry_run_writes_nothing(world):
    body = mount("add", "lab", world.root, "--label", "invented", code=4)
    assert body["data"]["dryRun"] is True
    assert body["data"]["root"]["id"] == "lab"
    assert "--apply" in body["data"]["confirmCommand"]
    assert not (config_home() / "external-roots.json").exists()
    bad = mount("add", "lab", world.tmp / "missing", code=2)
    assert bad["error"]["code"] == "EXTERNAL_ROOT_REFUSED"


def test_mount_apply_needs_a_person_at_the_terminal(world, monkeypatch):
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: False)
    body = mount("add", "lab", world.root, "--apply", code=5, input="lab\n")
    assert body["error"]["code"] == "USER_ONLY"
    assert external_roots.load_roots() == []
    external_roots.add_root("lab", str(world.root))
    body = mount("remove", "lab", "--apply", code=5, input="lab\n")
    assert body["error"]["code"] == "USER_ONLY"
    assert [r.id for r in external_roots.load_roots()] == ["lab"]
    assert not (research_state_dir() / "events.jsonl").exists()


def test_mount_add_and_remove_confirmed_in_a_terminal_write_and_audit(
    world, interactive
):
    wrong = mount("add", "lab", world.root, "--apply", code=5, input="nope\n")
    assert wrong["error"]["code"] == "MOUNT_NOT_CONFIRMED"
    assert external_roots.load_roots() == []
    added = mount(
        "add", "lab", world.root, "--label", "invented", "--apply", input="lab\n"
    )
    assert added["data"]["applied"] is True
    assert [r.id for r in external_roots.load_roots()] == ["lab"]
    dry = mount("remove", "lab", code=4)
    assert dry["data"]["dryRun"] is True
    assert [r.id for r in external_roots.load_roots()] == ["lab"]
    gone = mount("remove", "lab", "--apply", input="lab\n")
    assert gone["data"]["applied"] is True
    assert external_roots.load_roots() == []
    missing = mount("remove", "lab", code=2)
    assert missing["error"]["code"] == "EXTERNAL_ROOT_UNKNOWN"
    events = [
        json.loads(line)
        for line in (research_state_dir() / "events.jsonl").read_text().splitlines()
    ]
    assert [e["payload"]["op"] for e in events] == [
        "external-root.add",
        "external-root.remove",
    ]
    assert events[0]["payload"]["root"] == "lab"
    assert events[0]["payload"]["actor"] == "cli-user"


# ---- `file` references -------------------------------------------------------------


def test_a_file_source_snapshots_the_sha_and_defaults_the_title(lab):
    raw = b"Placeholder evidence.\n"
    lab.put("docs/a.txt", raw)
    ref = lab.attach(
        kind="file", target="lab:docs/./a.txt", location="line 1", note="n"
    )
    assert ref["kind"] == "file" and ref["target"] == "lab:docs/a.txt"
    assert ref["content_sha256"] == sha(raw)
    assert ref["title"] == "a.txt" and ref["location"] == "line 1"
    assert ref["note"] == "n" and ref["check_state"] == "ok" and ref["checked_at"]
    # No absolute path is stored.
    assert str(lab.root) not in json.dumps(ref)
    other = lab.attach(
        lab.risk(), kind="file", target="lab:docs/a.txt", title="Chosen", anchor="§1"
    )
    assert other["title"] == "Chosen" and other["anchor"] == "§1"
    with lab.store() as s, pytest.raises(ResearchError) as dup:
        ms.add_source(s, ref["rec_id"], by=AGENT, kind="file", target="lab:docs/a.txt")
    assert dup.value.code == "SOURCE_EXISTS"


def test_the_cli_attaches_a_file_and_a_finding_cites_one(lab):
    lab.put("r.txt")
    rec = lab.risk()
    body = mcli(
        "source", "add", rec, "--file", "lab:r.txt", "--title", "Result", "--note",
        "why", *CLI_AGENT, "--apply",
    )  # fmt: skip
    source = body["data"]["source"]
    assert source["kind"] == "file" and source["target"] == "lab:r.txt"
    assert source["title"] == "Result" and source["note"] == "why"
    assert source["state"] == "ok" and "unrooted" not in source
    assert source["url"].endswith(f"/methodology/sources/{source['ref']}/view")
    found = mcli(
        "finding", "add", "--statement", "Placeholder.", "--grade", "toy",
        "--file", "lab:r.txt", *CLI_AGENT, "--apply",
    )  # fmt: skip
    (cited,) = found["data"]["finding"]["sources"]
    assert cited["kind"] == "file" and cited["target"] == "lab:r.txt"
    # Exactly one way to name the source.
    both = mcli(
        "source", "add", rec, "--file", "lab:r.txt", "--uri", "https://example.invalid/",
        *CLI_AGENT, "--apply", code=2,
    )  # fmt: skip
    assert both["error"]["code"].startswith("USAGE")
    none = mcli("source", "add", rec, *CLI_AGENT, "--apply", code=2)
    assert none["error"]["code"].startswith("USAGE")


def test_check_sees_a_file_ok_then_changed_then_missing(lab):
    path = lab.put("c.txt", b"one\n")
    ref = lab.attach(kind="file", target="lab:c.txt")
    rid = ref["ref_id"]

    def state():
        return mcli("source", "check", rid, *CLI_AGENT, "--apply")["data"]["check"]

    assert state() == "ok"
    path.write_bytes(b"two\n")
    with lab.store() as s:
        found = ms.inspect_source(s, rid)
        assert found["state"] == "changed"
        assert found["current"]["content_sha256"] == sha(b"two\n")
    assert state() == "changed"
    assert lab.row(rid)["check_state"] == "changed"
    check = mcli("check")
    assert "SOURCE.CHANGED" in [f["code"] for f in check["data"]["findings"]]
    with lab.store() as s:
        ms.refresh_source(s, rid, by=AGENT)
        assert ms.source_row(s, rid)["content_sha256"] == sha(b"two\n")
        assert ms.inspect_source(s, rid)["state"] == "ok"
    path.unlink()
    assert state() == "missing"
    check = mcli("check")
    assert "SOURCE.MISSING" in [f["code"] for f in check["data"]["findings"]]
    assert lab.row(rid)["check_state"] == "missing"


def test_a_file_whose_root_is_removed_reads_as_missing(lab):
    lab.put("m.txt")
    ref = lab.attach(kind="file", target="lab:m.txt")
    external_roots.remove_root("lab")
    with lab.store() as s:
        assert ms.inspect_source(s, ref["ref_id"])["state"] == "missing"
        assert ms.check_source(s, ref["ref_id"], by=AGENT) == "missing"
        assert ms.sources(s, ref["rec_id"])[0]["target"] == "lab:m.txt"
    # Still listed: the reference is a pointer, not a copy.
    listed = mcli("source", "list", ref["rec_id"])["data"]["sources"]
    assert [s["kind"] for s in listed] == ["file"]


def test_a_root_that_became_a_link_or_vanished_is_refused_at_use(lab):
    lab.put("m.txt")
    ref = lab.attach(kind="file", target="lab:m.txt")
    moved = lab.root.parent / "moved"
    lab.root.rename(moved)
    with lab.store() as s:
        assert ms.inspect_source(s, ref["ref_id"])["state"] == "missing"
    lab.root.symlink_to(moved, target_is_directory=True)
    with lab.store() as s:
        assert ms.inspect_source(s, ref["ref_id"])["state"] == "missing"


@pytest.mark.parametrize(
    ("target", "code"),
    [
        ("lab:../outside/x.txt", "FILE_REF_INVALID"),
        ("lab:a/../../x.txt", "FILE_REF_INVALID"),
        ("lab:/etc/passwd", "FILE_REF_INVALID"),
        ("lab:\\windows\\x", "FILE_REF_INVALID"),
        ("lab:C:/x", "FILE_REF_INVALID"),
        ("lab:a\0b", "FILE_REF_INVALID"),
        ("lab:", "FILE_REF_INVALID"),
        ("lab:.", "FILE_REF_INVALID"),
        ("lab", "FILE_REF_INVALID"),
        ("/abs/path.txt", "FILE_REF_INVALID"),
        ("nope:x.txt", "EXTERNAL_ROOT_UNKNOWN"),
    ],
)
def test_a_file_target_that_leaves_the_root_is_refused(lab, target, code):
    (lab.outside / "x.txt").write_text("secret\n")
    lab.put("x.txt")
    with lab.store() as s, pytest.raises(ResearchError) as error:
        ms.add_source(s, lab.risk(), by=AGENT, kind="file", target=target)
    assert error.value.code == code


def test_a_symbolic_link_cannot_reach_outside_the_root(lab):
    secret = lab.outside / "secret.txt"
    secret.write_text("secret\n")
    (lab.root / "link.txt").symlink_to(secret)
    (lab.root / "dirlink").symlink_to(lab.outside, target_is_directory=True)
    for target in ("lab:link.txt", "lab:dirlink/secret.txt"):
        with lab.store() as s, pytest.raises(ResearchError) as error:
            ms.add_source(s, lab.risk(), by=AGENT, kind="file", target=target)
        assert error.value.code == "FILE_REF_OUTSIDE_ROOT"
    with lab.store() as s, pytest.raises(ResearchError) as gone:
        ms.add_source(s, lab.risk(), by=AGENT, kind="file", target="lab:nothing.txt")
    assert gone.value.code == "SOURCE_MISSING"
    (lab.root / "adir").mkdir()
    with lab.store() as s, pytest.raises(ResearchError) as folder:
        ms.add_source(s, lab.risk(), by=AGENT, kind="file", target="lab:adir")
    assert folder.value.code == "SOURCE_NOT_A_FILE"


def test_a_file_swapped_for_a_link_reads_as_missing(lab):
    secret = lab.outside / "secret.txt"
    secret.write_text("secret\n")
    path = lab.put("s.txt", b"inside\n")
    ref = lab.attach(kind="file", target="lab:s.txt")
    path.unlink()
    path.symlink_to(secret)
    with lab.store() as s:
        assert ms.inspect_source(s, ref["ref_id"])["state"] == "missing"
        assert ms.check_source(s, ref["ref_id"], by=AGENT) == "missing"


def test_file_options_are_only_for_file_and_uri_sources(lab):
    note = lab.put("n.md")
    with lab.store() as s:
        rec = lab.risk()
        for options in (
            dict(kind="markdown", target=str(note), location="x"),
            dict(kind="markdown", target=str(note), provider="x"),
            dict(kind="file", target="lab:n.md", provider="x"),
            dict(kind="file", target="lab:n.md", citation="x"),
            dict(kind="file", target="lab:n.md", location="a\nb"),
        ):
            with pytest.raises(ResearchError) as error:
                ms.add_source(s, rec, by=AGENT, **options)
            assert error.value.code.startswith("USAGE"), options


# ---- the Web viewer ----------------------------------------------------------------


def test_the_viewer_shows_a_text_file_escaped_without_its_path(lab):
    lab.put("v.txt", "<script>alert(1)</script>\n<b>x</b>\n")
    ref = lab.attach(kind="file", target="lab:v.txt", title="V")
    response = lab.view(ref["ref_id"])
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["kind"] == "file" and data["title"] == "V"
    assert data["path"] == "lab:v.txt" and data["state"] == "ok"
    assert data["sha256"] == ref["content_sha256"]
    assert "<script>" not in data["html"]
    assert "&lt;script&gt;" in data["html"] and "<pre" in data["html"]
    assert str(lab.root) not in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_the_viewer_renders_a_markdown_file(lab):
    lab.put("v.md", "# Invented heading\n\nA paragraph.\n")
    ref = lab.attach(kind="file", target="lab:v.md")
    html = lab.view(ref["ref_id"]).json()["data"]["html"]
    assert "<h1" in html and "Invented heading" in html


def test_the_viewer_reports_a_changed_file(lab):
    path = lab.put("v.txt", "one\n")
    ref = lab.attach(kind="file", target="lab:v.txt")
    path.write_text("two\n")
    assert lab.view(ref["ref_id"]).json()["data"]["state"] == "changed"


def test_the_viewer_refuses_a_file_over_two_mebibytes(lab):
    path = lab.put("big.txt", b"x" * LIMIT)
    ref = lab.attach(kind="file", target="lab:big.txt")
    assert lab.view(ref["ref_id"]).status_code == 200
    path.write_bytes(b"x" * (LIMIT + 1))
    refused = lab.view(ref["ref_id"])
    assert refused.status_code == 413, refused.text
    error = refused.json()["error"]
    assert error["code"] == "SOURCE_FILE_TOO_LARGE"
    assert error["details"] == {"size": LIMIT + 1, "limit": LIMIT}


def test_the_viewer_refuses_binary_and_non_utf8_files(lab):
    path = lab.put("b.bin", b"abc\x00def")
    ref = lab.attach(kind="file", target="lab:b.bin")
    assert lab.view(ref["ref_id"]).json()["error"]["code"] == "SOURCE_NOT_TEXT"
    path.write_bytes(b"\xff\xfe\xfd")
    assert lab.view(ref["ref_id"]).json()["error"]["code"] == "SOURCE_NOT_TEXT"


def test_the_viewer_never_follows_a_swapped_link_or_a_removed_root(lab):
    secret = lab.outside / "secret.txt"
    secret.write_text("TOPSECRET\n")
    path = lab.put("s.txt", b"inside\n")
    ref = lab.attach(kind="file", target="lab:s.txt")
    assert lab.view(ref["ref_id"]).status_code == 200
    path.unlink()
    path.symlink_to(secret)
    swapped = lab.view(ref["ref_id"])
    assert swapped.status_code == 404 and "TOPSECRET" not in swapped.text
    path.unlink()
    path.write_bytes(b"inside\n")
    external_roots.remove_root("lab")
    gone = lab.view(ref["ref_id"])
    assert gone.status_code == 404
    assert gone.json()["error"]["code"] == "SOURCE_MISSING"


def test_the_viewer_serves_only_live_file_or_markdown_sources(lab):
    ref = lab.attach(kind="uri", target="https://example.invalid/p", title="P")
    refused = lab.view(ref["ref_id"])
    assert refused.json()["error"]["code"] == "SOURCE_NOT_SERVED"
    assert lab.view("999").json()["error"]["code"] == "SOURCE_NOT_SERVED"
    assert lab.view("1x").json()["error"]["code"] == "SOURCE_NOT_SERVED"
    lab.put("r.txt")
    file_ref = lab.attach(kind="file", target="lab:r.txt")
    with lab.store() as s:
        ms.remove_source(s, file_ref["ref_id"], by=AGENT, reason="Placeholder.")
        # a finding keeps one source; this is a risk, so it can go
    assert lab.view(file_ref["ref_id"]).json()["error"]["code"] == "SOURCE_NOT_SERVED"


# ---- `uri` references --------------------------------------------------------------


@pytest.fixture
def offline(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a uri source must never be fetched")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.mark.parametrize(
    "uri",
    [
        "https://example.invalid/page?q=1#part",
        "http://example.invalid",
        "HTTPS://Example.invalid/Case",
        "notion://www.notion.so/page-id",
        "obsidian://open?vault=Invented&file=Note",
        "zotero://select/library/items/ABCD1234",
    ],
)
def test_an_allowed_uri_is_kept_unfetched_and_unchecked(lab, offline, uri):
    ref = lab.attach(kind="uri", target=uri, title="Invented page")
    assert ref["target"] == uri and ref["title"] == "Invented page"
    assert ref["content_sha256"] is None
    assert ref["check_state"] == "unchecked" and ref["checked_at"] is None
    with lab.store() as s:
        assert ms.inspect_source(s, ref["ref_id"]) == dict(
            state="unchecked", current=None
        )
        assert ms.check_source(s, ref["ref_id"], by=AGENT) == "unchecked"
        with pytest.raises(ResearchError) as refresh:
            ms.refresh_source(s, ref["ref_id"], by=AGENT)
        assert refresh.value.code.startswith("USAGE")
    codes = [f["code"] for f in mcli("check")["data"]["findings"]]
    assert not [c for c in codes if c.startswith("SOURCE.")]


@pytest.mark.parametrize(
    "uri",
    [
        "file:///etc/passwd",
        "FILE:///etc/passwd",
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "data:text/html,<b>x</b>",
        "vbscript:msgbox(1)",
        "ftp://example.invalid/x",
        "//example.invalid/x",
        "example.invalid/x",
        "/just/a/path",
        "#fragment",
        "https://",
        "http:///x",
        "https:example.invalid",
        "notion:",
        "https://exa mple.invalid/",
        "https://example.invalid/\x01",
        "https://example.invalid/a\nb",
        "https://example.invalid/\\evil",
        "https://example.invalid/" + "a" * 2100,
        "",
    ],
)
def test_a_disallowed_uri_is_refused(lab, offline, uri):
    with lab.store() as s, pytest.raises(ResearchError) as error:
        ms.add_source(s, lab.risk(), by=AGENT, kind="uri", target=uri, title="T")
    assert error.value.code in {"URI_REFUSED", "USAGE_EMPTY_TEXT"}, uri


def test_a_uri_needs_a_title(lab):
    for title in (None, "", "   "):
        with lab.store() as s, pytest.raises(ResearchError) as error:
            ms.add_source(
                s, lab.risk(), by=AGENT, kind="uri",
                target="https://example.invalid/", title=title,
            )  # fmt: skip
        assert error.value.code == "USAGE_EMPTY_TEXT"


def test_the_cli_attaches_a_uri_and_lists_a_safe_link_only(lab, offline):
    rec = lab.risk()
    body = mcli(
        "source", "add", rec, "--uri", "https://example.invalid/p", "--title", "Page",
        "--note", "why", "--provider", "web", "--location", "§2", *CLI_AGENT, "--apply",
    )  # fmt: skip
    source = body["data"]["source"]
    assert source["kind"] == "uri" and source["state"] == "unchecked"
    assert source["url"] == "https://example.invalid/p" and source["title"] == "Page"
    assert source["provider"] == "web" and source["location"] == "§2"
    assert "path" not in source
    refused = mcli(
        "source", "add", rec, "--uri", "javascript:alert(1)", "--title", "x",
        *CLI_AGENT, "--apply", code=2,
    )  # fmt: skip
    assert refused["error"]["code"] == "URI_REFUSED"
    untitled = mcli(
        "source", "add", rec, "--uri", "https://example.invalid/q", *CLI_AGENT,
        "--apply", code=2,
    )  # fmt: skip
    assert untitled["error"]["code"] == "USAGE_EMPTY_TEXT"
    # Whatever a row holds (hand-edited), the page is never given a hostile href.
    hostile = {
        "ref_id": 99, "rec_id": rec, "kind": "uri", "target": "javascript:alert(1)",
        "plan_part": None, "version_seq": None, "anchor": "", "title": "t",
        "library": "", "check_state": "unchecked", "checked_at": None, "note": "",
        "location": "",
    }  # fmt: skip
    assert mc.source_url(hostile, "mockid") == ""
    assert mc.source_view(hostile, "mockid")["url"] == ""


def test_the_page_script_links_only_allowed_schemes():
    from pathlib import Path

    script = (
        Path(__file__).parents[2] / "expnote" / "research" / "static" / "methodology.js"
    ).read_text(encoding="utf-8")
    assert (
        "const URI_SCHEMES = ['https:', 'http:', 'notion:', 'obsidian:', 'zotero:']"
        in script
    )
    assert "rel: 'noopener noreferrer'" in script
    assert ".innerHTML" not in script or "style=" not in script


# ---- legacy kinds ------------------------------------------------------------------


def test_legacy_markdown_and_obsidian_refs_stay_readable_and_are_flagged(lab):
    note = lab.tmp / "legacy" / "n.md"
    note.parent.mkdir()
    note.write_text("# Legacy note\n\nInvented.\n", encoding="utf-8")
    vault = lab.tmp / "vault2"
    vault.mkdir()
    (vault / "p.md").write_text("Invented page.\n", encoding="utf-8")
    rec = lab.risk()
    markdown = lab.attach(rec, kind="markdown", target=str(note))
    obsidian = lab.attach(rec, kind="obsidian", target="p.md", vault_root=str(vault))
    assert markdown["title"] == "Legacy note" and markdown["check_state"] == "ok"
    listed = mcli("source", "list", rec)["data"]["sources"]
    by_kind = {s["kind"]: s for s in listed}
    assert by_kind["markdown"]["unrooted"] is True
    assert "unrooted" not in by_kind["obsidian"]
    assert by_kind["markdown"]["path"] == str(note.resolve())
    with lab.store() as s:
        assert ms.inspect_source(s, markdown["ref_id"])["state"] == "ok"
        assert (
            ms.inspect_source(s, obsidian["ref_id"], vault_root=str(vault))["state"]
            == "ok"
        )
    assert lab.view(markdown["ref_id"]).status_code == 200
    # Registering a root over the note's folder takes the advisory away.
    external_roots.add_root("legacy", str(note.parent))
    listed = mcli("source", "list", rec)["data"]["sources"]
    assert "unrooted" not in {s["kind"]: s for s in listed}["markdown"]
    # An unreadable registry only drops the advisory's knowledge, never the read.
    (config_home() / "external-roots.json").write_text("{bad", encoding="utf-8")
    listed = mcli("source", "list", rec)["data"]["sources"]
    assert {s["kind"]: s for s in listed}["markdown"]["unrooted"] is True
    assert os.path.exists(note)


# ---- review regressions ------------------------------------------------------------


def test_replaced_ancestor_symlink_refused_without_path_leak(lab):
    lab.put("report.txt", b"original\n")
    rec = lab.risk()
    row = lab.attach(rec, kind="file", target="lab:report.txt")
    decoy = lab.tmp / "decoy" / "lab"
    decoy.mkdir(parents=True)
    (decoy / "report.txt").write_text("hijacked\n", encoding="utf-8")
    ext_dir = lab.root.parent
    moved = lab.tmp / "ext-real"
    ext_dir.rename(moved)
    ext_dir.symlink_to(lab.tmp / "decoy", target_is_directory=True)
    try:
        with pytest.raises(ResearchError) as exc:
            external_roots.open_file_ref_fd("lab:report.txt")
        assert exc.value.code == "EXTERNAL_ROOT_REFUSED"
        resp = lab.view(row["ref_id"])
        assert resp.status_code == 404
        assert str(lab.tmp) not in resp.text
        assert not external_roots.is_rooted(decoy / "report.txt")
    finally:
        ext_dir.unlink()
        moved.rename(ext_dir)


def test_viewer_rejects_unregistered_project_host_fifo_and_binary(lab):
    lab.put("plain.txt", b"hello\n")
    lab.put("bin.dat", b"\x00\xff\xfe\xfd")
    rec = lab.risk()
    plain = lab.attach(rec, kind="file", target="lab:plain.txt")
    binary = lab.attach(rec, kind="file", target="lab:bin.dat")

    # Binary / non-UTF-8 -> 415 SOURCE_NOT_TEXT
    r_bin = lab.view(binary["ref_id"])
    assert r_bin.status_code == 415
    assert r_bin.json()["error"]["code"] == "SOURCE_NOT_TEXT"

    # Non-loopback Host and cross-origin Origin are refused
    r_host = lab.client.get(
        f"{M}/sources/{plain['ref_id']}/view",
        headers={"host": "evil.invalid:8812"},
    )
    assert r_host.status_code == 403
    assert r_host.json()["error"]["code"] == "FORBIDDEN_ORIGIN"
    r_orig = lab.client.get(
        f"{M}/sources/{plain['ref_id']}/view",
        headers={"origin": "http://evil.invalid"},
    )
    assert r_orig.status_code == 403
    assert r_orig.json()["error"]["code"] == "FORBIDDEN_ORIGIN"

    # Unregistered project that still has an annotations.sqlite on disk is refused
    from expnote.research.annotation_store import AnnotationStore

    ghost = "ghostproj"
    with AnnotationStore.open(ghost) as s:
        assert s.conn.execute("SELECT 1").fetchone()[0] == 1
    r_ghost = lab.client.get(
        f"/api/research/projects/{ghost}/methodology/sources/1/view"
    )
    assert r_ghost.status_code == 404

    # Directory and FIFO return sanitized errors without host paths
    p = lab.root / "plain.txt"
    p.unlink()
    p.mkdir()
    r_dir = lab.view(plain["ref_id"])
    assert r_dir.status_code == 404
    assert str(lab.tmp) not in r_dir.text
    p.rmdir()
    os.mkfifo(p)
    r_fifo = lab.view(plain["ref_id"])
    assert r_fifo.status_code == 404
    assert str(lab.tmp) not in r_fifo.text


def test_corrupt_registry_schema_relative_nul_and_is_rooted(lab):
    path = config_home() / "external-roots.json"
    for bad in (
        {"kind": external_roots.KIND, "schema_version": 99, "roots": []},
        {"kind": external_roots.KIND, "schema_version": True, "roots": []},
        {
            "kind": external_roots.KIND,
            "schema_version": 1,
            "roots": [{"id": "rel", "path": "relative/dir"}],
        },
        {
            "kind": external_roots.KIND,
            "schema_version": 1,
            "roots": [{"id": "nul", "path": "/tmp/a\x00b/c"}],
        },
    ):
        path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(ResearchError) as exc:
            external_roots.load_roots()
        assert exc.value.code == "CONFIG_INVALID"
    assert external_roots.is_rooted("/tmp/bad\x00path") is False


def test_source_check_rejects_removed_and_persists_directory_error(lab):
    lab.put("target.txt", b"data\n")
    rec = lab.risk()
    row = lab.attach(rec, kind="file", target="lab:target.txt")
    # Replace live file with a directory: CLI reports SOURCE_NOT_A_FILE and
    # still persists check_state='missing'.
    p = lab.root / "target.txt"
    p.unlink()
    p.mkdir()
    failed = mcli(
        "source", "check", str(row["ref_id"]), *CLI_AGENT, "--apply", code=2
    )
    assert failed["error"]["code"] == "SOURCE_NOT_A_FILE"
    assert lab.row(row["ref_id"])["check_state"] == "missing"

    # Removed source is refused by source check.
    mcli(
        "source", "remove", str(row["ref_id"]), "--reason", "gone",
        *CLI_AGENT, "--apply",
    )  # fmt: skip
    removed = mcli(
        "source", "check", str(row["ref_id"]), *CLI_AGENT, "--apply", code=5
    )
    assert removed["error"]["code"] == "CONFLICT"


def test_uri_hardening_and_bundle_restore_invariants(lab):
    from expnote.research import methodology_export as me

    for bad_uri in (
        "https://trusted.invalid@other.invalid/p",
        "https://example.invalid:99999/p",
        "https://example.invalid/\u202eabc",
    ):
        with pytest.raises(ResearchError) as exc:
            external_roots.validate_uri(bad_uri)
        assert exc.value.code == "URI_REFUSED"

    lab.put("bundle.txt", b"bundle text\n")
    rec = lab.risk()
    lab.attach(rec, kind="file", target="lab:bundle.txt", location="L1")
    lab.attach(
        rec,
        kind="uri",
        target="https://example.invalid/doc",
        title="Doc",
        provider="web",
        location="§3",
    )
    from expnote.research.registry import open_project

    out = lab.tmp / "bundle"
    with lab.store() as s:
        exp_plan = me.plan_export(
            s, open_project("mockid"), dest=out, exported_at="2026-03-04T05:06:07Z"
        )
        me.apply_export(exp_plan)
    # Valid round-trip restores cleanly into an empty target project.
    plan = me.plan_restore("emptyproj", out)
    with me._restored(plan) as restored:
        kinds = {
            r[0]
            for r in restored.conn.execute("SELECT kind FROM source_refs").fetchall()
        }
        assert {"file", "uri"} <= kinds

    # Tampered bundle with javascript: URI + fabricated sha256/ok state is refused.
    bad_plan = {
        **plan,
        "records": {
            **plan["records"],
            "source_refs": [
                (
                    {
                        **row,
                        "target": "javascript:alert(1)",
                        "content_sha256": "0" * 64,
                        "check_state": "ok",
                    }
                    if row["kind"] == "uri"
                    else dict(row)
                )
                for row in plan["records"]["source_refs"]
            ],
        },
    }
    with pytest.raises(ResearchError) as exc:
        me._restored(bad_plan)
    assert exc.value.code == "RESTORE_INVALID"


def test_mount_audit_warning_in_envelope_warnings(lab, monkeypatch):
    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(external_roots, "audit", boom)
    extra = lab.tmp / "ext" / "extra"
    extra.mkdir(parents=True)
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)
    body = mount("add", "extra", str(extra), "--apply", input="extra\n")
    assert any(w.get("code") == "AUDIT_WRITE_FAILED" for w in body.get("warnings", []))
    assert "warnings" not in body["data"]


def test_methodology_js_renders_file_uri_and_unrooted_behaviorally(tmp_path):
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    js_dir = Path(__file__).parent / "js"
    static = Path(__file__).parents[2] / "expnote/research/static"
    script = tmp_path / "check_sources.mjs"
    script.write_text(
        """
import assert from 'node:assert/strict';
const { installDom, toHtml } = await import(process.env.JS_DIR + '/dom_shim.mjs');
installDom();
const mod = await import('/research/methodology.js');
const i18n = await import('/research/i18n-research.js');
i18n.setLang('en');
assert.equal(
  mod.sourceHref('p', { kind: 'uri', url: 'https://example.invalid/x' }),
  'https://example.invalid/x'
);
assert.equal(
  mod.sourceHref('p', { kind: 'uri', url: 'javascript:alert(1)' }),
  null
);
assert.equal(
  mod.sourceHref('p', {
    kind: 'file',
    url: '/api/research/projects/p/methodology/sources/7/view',
  }),
  '#/p/p/methodology/source/7'
);
const ul = mod.sourceList('p', [
  {
    ref: 1,
    kind: 'file',
    title: 'Report',
    location: 'L1-L9',
    url: '/api/research/projects/p/methodology/sources/1/view',
  },
  {
    ref: 2,
    kind: 'uri',
    title: 'Spec',
    provider: 'notion',
    location: '§2',
    url: 'https://example.invalid/spec',
  },
  {
    ref: 3,
    kind: 'markdown',
    title: 'Old',
    unrooted: true,
    url: '/api/research/projects/p/methodology/sources/3/view',
  },
]);
const html = toHtml(ul);
assert.ok(html.includes('file') && html.includes('L1-L9'), html);
assert.ok(html.includes('URI') && html.includes('notion') && html.includes('§2'), html);
assert.ok(html.includes('rel="noopener noreferrer"'), html);
assert.ok(html.includes('data-unrooted="true"') && html.includes('Unrooted'), html);
assert.ok(!html.includes('javascript:'), html);
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [node, "--import", "./register.mjs", str(script)],
        cwd=js_dir,
        env={**os.environ, "RESEARCH_STATIC": str(static), "JS_DIR": str(js_dir)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
