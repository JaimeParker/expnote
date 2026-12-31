"""WebDAV backup and the sequential single-writer machine switch.

An in-process stdlib fake WebDAV server (loopback, Basic auth, ETag, If-Match,
If-None-Match, MOVE Overwrite: F, fault injection) stands in for the remote.
Every test runs under the temporary config and data homes with synthetic ids.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import tarfile
import threading
import uuid
import xml.sax.saxutils as xml_escape
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from minivault import IMAGES_REL, build_vault
from readkit import register, runner

from expnote.cli import app
from expnote.research import annotation_store, discuss_cli, webdav
from expnote.research.annotation_store import AnnotationStore
from expnote.research.carriers import SqliteCarrier
from expnote.research.decision_store import DecisionStore
from expnote.research.registry import load_registry
from expnote.research.todo_store import TodoStore
from expnote.research.writeback import project_state_dir
from expnote.workspace import config_home, data_home

USER, PASSWORD = "alice", "s3cr3t-pw-7731"
MANAGED, VAULT = "mockman", "mockid"
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000001e221bc330000000049454e44ae426082"
)
ANALYSIS = (
    "---\ntype: research-guide\ntitle: Demo guide\n---\n# Demo guide\n\n"
    "Guide paragraph about the standalone project.\n"
)


# ---- the fake server -----------------------------------------------------------------


class FakeDav:
    """A tiny WebDAV store. `faults` maps `METHOD` or `METHOD /path` to a list
    of statuses to answer with (popped one per request); `flags` toggles
    misbehaviour (`ignore_if_match`, `redirect`, `dtd`, `corrupt:<path>`).
    `nutstore` answers the way that service was seen to: ETags without quotes and only
    from GET, `If-None-Match` ignored, 409 for a MOVE onto a file, no folder deletion;
    `limit` is how many requests it takes before it says 503."""

    def __init__(self):
        self.files: dict[str, tuple[bytes, str]] = {}
        self.dirs: set[str] = {"/dav/"}
        self.faults: dict[str, list[int]] = {}
        self.flags: set[str] = set()
        self.xml: bytes | None = None  # a PROPFIND body to answer with instead
        self.log: list[tuple[str, str]] = []
        self.counter = 0
        self.limit: int | None = None
        self.mutex = threading.Lock()
        dav = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # silence
                pass

            def _send(self, status, body=b"", headers=None, head=False):
                self.send_response(status)
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if not head:
                    self.wfile.write(body)

            def _auth_ok(self):
                raw = self.headers.get("Authorization", "")
                want = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
                return raw == f"Basic {want}"

            def _path(self):
                return unquote(urlsplit(self.path).path)

            def _dispatch(self):
                method, path = self.command, self._path()
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                with dav.mutex:
                    dav.log.append((method, path))
                    if not self._auth_ok():
                        return self._send(
                            401, headers={"WWW-Authenticate": 'Basic realm="dav"'}
                        )
                    if dav.limit is not None and len(dav.log) > dav.limit:
                        return self._send(503)
                    for key in (f"{method} {path}", method):
                        queue = dav.faults.get(key)
                        if queue:
                            return self._send(queue.pop(0))
                    if "redirect" in dav.flags:
                        return self._send(
                            302, headers={"Location": "http://evil.invalid/dav/"}
                        )
                    return getattr(self, f"_do_{method}")(path, body)

            do_OPTIONS = do_PROPFIND = do_MKCOL = do_HEAD = do_GET = _dispatch
            do_PUT = do_MOVE = do_DELETE = _dispatch

            def _do_OPTIONS(self, path, body):
                headers = {
                    "DAV": "1, 2",
                    "Allow": "OPTIONS, GET, HEAD, PUT, DELETE, MKCOL, PROPFIND, MOVE",
                }
                if "reflect_auth" in dav.flags:  # a hostile server echoes secrets
                    raw = self.headers.get("Authorization", "")
                    headers["DAV"] = f"1, {raw}"
                    headers["Allow"] = f"Authorization: {raw} {PASSWORD}"
                    headers["Server"] = raw
                self._send(200, headers=headers)

            def _parent_ok(self, path):
                parent = path.rstrip("/").rsplit("/", 1)[0] + "/"
                return parent in dav.dirs

            def _do_MKCOL(self, path, body):
                key = path if path.endswith("/") else path + "/"
                if key in dav.dirs or key.rstrip("/") in dav.files:
                    return self._send(405)
                if not self._parent_ok(key):
                    return self._send(409)
                dav.dirs.add(key)
                self._send(201)

            def _etag(self):
                dav.counter += 1
                tag = f"e{dav.counter}"
                return tag if "nutstore" in dav.flags else f'"{tag}"'

            def _do_PUT(self, path, body):
                if not self._parent_ok(path) or path + "/" in dav.dirs:
                    return self._send(409)
                current = dav.files.get(path)
                match = self.headers.get("If-Match")
                if match and "ignore_if_match" not in dav.flags:
                    if current is None or current[1] != match:
                        return self._send(412)
                nutstore = "nutstore" in dav.flags
                if (
                    self.headers.get("If-None-Match") == "*"
                    and current is not None
                    and not nutstore
                ):
                    return self._send(412)
                etag = self._etag()
                dav.files[path] = (body, etag)
                headers = {} if nutstore else {"ETag": etag}
                self._send(204 if current else 201, headers=headers)

            def _do_GET(self, path, body, head=False):
                found = dav.files.get(path)
                if found is None:
                    return self._send(404, head=head)
                data = found[0]
                if f"truncate:{path}" in dav.flags and not head and len(data) > 1:
                    dav.flags.discard(f"truncate:{path}")  # one broken answer
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data[: len(data) // 2])
                    self.wfile.flush()
                    self.close_connection = True
                    return
                if f"corrupt:{path}" in dav.flags and data:
                    data = bytes([data[0] ^ 0xFF]) + data[1:]
                hidden = head and "nutstore" in dav.flags
                self._send(200, data, {} if hidden else {"ETag": found[1]}, head=head)

            def _do_HEAD(self, path, body):
                self._do_GET(path, body, head=True)

            def _do_DELETE(self, path, body):
                key = path.rstrip("/")
                hit = False
                if key in dav.files:
                    del dav.files[key]
                    hit = True
                if key + "/" in dav.dirs:
                    if "nutstore" in dav.flags:
                        return self._send(403)
                    for name in [n for n in dav.files if n.startswith(key + "/")]:
                        del dav.files[name]
                    dav.dirs = {d for d in dav.dirs if not d.startswith(key + "/")}
                    hit = True
                self._send(204 if hit else 404)

            def _do_MOVE(self, path, body):
                found = dav.files.get(path)
                dest = unquote(urlsplit(self.headers.get("Destination", "")).path)
                if found is None:
                    return self._send(404)
                if not self._parent_ok(dest):
                    return self._send(409)
                exists = dest in dav.files
                if exists and self.headers.get("Overwrite") == "F":
                    return self._send(409 if "nutstore" in dav.flags else 412)
                del dav.files[path]
                dav.files[dest] = found
                self._send(204 if exists else 201)

            def _do_PROPFIND(self, path, body):
                key = path if path.endswith("/") else path + "/"
                if dav.xml is not None:
                    return self._send(207, dav.xml)
                if "dtd" in dav.flags:
                    evil = (
                        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]>'
                        b'<d:multistatus xmlns:d="DAV:"/>'
                    )
                    return self._send(207, evil)
                rows = []
                if key in dav.dirs:
                    rows.append((key, True, None, None))
                    for d in sorted(dav.dirs):
                        rest = d[len(key) :]
                        if d.startswith(key) and rest and "/" not in rest.rstrip("/"):
                            rows.append((d, True, None, None))
                    for name, (data, etag) in sorted(dav.files.items()):
                        rest = name[len(key) :]
                        if name.startswith(key) and "/" not in rest:
                            rows.append((name, False, len(data), etag))
                elif path in dav.files:
                    data, etag = dav.files[path]
                    rows.append((path, False, len(data), etag))
                else:
                    return self._send(404)
                if self.headers.get("Depth") == "0":
                    rows = rows[:1]
                parts = []
                for href, is_dir, size, etag in rows:
                    kind = (
                        "<d:resourcetype><d:collection/></d:resourcetype>"
                        if is_dir
                        else "<d:resourcetype/>"
                    )
                    extra = ""
                    if size is not None:
                        extra += f"<d:getcontentlength>{size}</d:getcontentlength>"
                        extra += f"<d:getetag>{xml_escape.escape(etag)}</d:getetag>"
                    parts.append(
                        f"<d:response><d:href>{xml_escape.escape(href)}</d:href>"
                        f"<d:propstat><d:prop>{kind}{extra}</d:prop>"
                        "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
                    )
                xml = (
                    '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">'
                    + "".join(parts)
                    + "</d:multistatus>"
                )
                self._send(207, xml.encode(), {"Content-Type": "application/xml"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/dav/"

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def manifest(self) -> dict:
        return json.loads(self.files["/dav/manifest.json"][0])

    def names(self, prefix: str) -> list[str]:
        return sorted(n for n in self.files if n.startswith("/dav/" + prefix))

    def count(self, method: str, contains: str = "") -> int:
        return sum(1 for m, p in self.log if m == method and contains in p)


# ---- fixtures and helpers ------------------------------------------------------------


def pack_members(dav) -> dict[str, dict[str, bytes]]:
    """`{path of a pack: {sha256: content}}`."""
    out = {}
    for path in dav.names("packs/"):
        with tarfile.open(fileobj=io.BytesIO(dav.files[path][0])) as tar:
            out[path] = {m.name: tar.extractfile(m).read() for m in tar}
    return out


def blob_shas(dav) -> set[str]:
    """Every figure and document on the remote, in a pack or as a file of its own."""
    loose = {n.rsplit("/", 1)[-1] for n in dav.names("blobs/")}
    return loose.union(*pack_members(dav).values())


def to_loose(dav) -> None:
    """Turn the remote into what an expnote before packs left: one file per content."""
    for path, members in pack_members(dav).items():
        del dav.files[path]
        for sha, content in members.items():
            dav.files[f"/dav/blobs/{sha[:2]}/{sha}"] = (content, f'"{sha[:8]}"')
            dav.dirs |= {"/dav/blobs/", f"/dav/blobs/{sha[:2]}/"}

    def old(manifest):
        manifest.pop("packs", None)
        for sha, info in manifest["blobs"].items():
            info["path"] = f"blobs/{sha[:2]}/{sha}"

    set_manifest(dav, old)


@pytest.fixture(autouse=True)
def _fast_retries(monkeypatch):
    monkeypatch.setattr(webdav, "RETRY_DELAY", 0)
    monkeypatch.delenv(webdav.ENV_PASSWORD, raising=False)


@pytest.fixture
def dav():
    server = FakeDav()
    yield server
    server.close()


def machine(tmp_path, monkeypatch, name, *, password=PASSWORD):
    """Switch this process to machine `name`: fresh config, data and home."""
    base = tmp_path / f"machine-{name}"
    (base / "home").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("EXPNOTE_CONFIG_HOME", str(base / "cfg"))
    monkeypatch.setenv("EXPNOTE_DATA_HOME", str(base / "data"))
    monkeypatch.setenv("HOME", str(base / "home"))
    if password is None:
        monkeypatch.delenv(webdav.ENV_PASSWORD, raising=False)
    else:
        monkeypatch.setenv(webdav.ENV_PASSWORD, password)
    return base


def cli(*args, input=None):
    return runner.invoke(app, [str(a) for a in args], input=input)


def run(*args, input=None):
    """Invoke with --json: the parsed envelope plus `_exit`."""
    result = cli(*args, "--json", input=input)
    assert result.stdout, result.output
    body = json.loads(result.stdout)
    body["_exit"] = result.exit_code
    return body


def ok(*args, input=None):
    body = run(*args, input=input)
    assert body["ok"] is True and body["_exit"] == 0, body
    return body["data"]


def remote_set(dav, **extra):
    args = ["backup", "remote", "set", dav.url, "--username", USER,
            "--allow-insecure-http"]  # fmt: skip
    for key, value in extra.items():
        args += [f"--{key}", value]
    return ok(*args)


@pytest.fixture
def user_gate(monkeypatch):
    """Pretend a person sits at the terminal (the typed word comes via input=)."""
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)


def apply_cmd(verb, *args):
    return run("backup", verb, *args, "--apply", input=f"{verb}\n")


def tree_hash(root: Path) -> dict:
    out = {}
    if root.exists():
        for path in sorted(root.rglob("*")):
            # SQLite itself leaves empty -wal/-shm files after any read of a
            # WAL-mode store (the app's own read-only commands do too).
            if path.name.endswith(("-wal", "-shm")) and not path.read_bytes():
                continue
            if path.name.endswith("-shm"):
                continue
            if path.is_file() or path.is_symlink():
                out[str(path.relative_to(root))] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
    return out


def diff(before: dict, after: dict) -> dict:
    out = {}
    for where in before:
        for key in before[where].keys() | after[where].keys():
            if before[where].get(key) != after[where].get(key):
                out[f"{where}/{key}"] = (
                    before[where].get(key, "-")[:8],
                    after[where].get(key, "-")[:8],
                )
    return out


def homes() -> dict:
    return {"config": tree_hash(config_home()), "data": tree_hash(data_home())}


def build_managed(*, images=True):
    """Machine A's zero-vault project with a workspace, stores and figures."""
    assert (
        cli("project", "init", MANAGED, "--workspace", "ws1", "--apply").exit_code == 0
    )
    assert cli("init", "--workspace", "ws1").exit_code == 0
    wdir = data_home() / "workspaces" / "ws1"
    for ident, title, body in (
        ("a", "Source", "Cites [[Later Doc]]."),
        ("b", "Later Doc", "No links."),
    ):
        result = cli("doc", "add", "--workspace", "ws1", "--doc-id", ident,
                     "--collection-id", "default", "--title", title,
                     "--body", body)  # fmt: skip
        assert result.exit_code == 0, result.output
    state = project_state_dir(MANAGED)
    with AnnotationStore.open(MANAGED) as store:
        SqliteCarrier(store, actor="cli").create(
            kind="analysis", slug="Demo guide", title="Demo guide",
            data=ANALYSIS.encode(),
        )  # fmt: skip
    DecisionStore.open(MANAGED).conn.close()
    TodoStore.open(MANAGED).conn.close()
    AnnotationStore.open_at(wdir / "annotations.sqlite").conn.close()
    (state / "revisions").mkdir(exist_ok=True)
    (state / "revisions" / "REV-1.md").write_text("# revision one\n")
    (wdir / "doc-assets" / "a").mkdir(parents=True)
    (wdir / "doc-assets" / "a" / "charts.json").write_text('{"charts": []}')
    if images:
        (state / "images").mkdir(exist_ok=True)
        (state / "images" / "fig.png").write_bytes(PNG)
        (state / "images" / "sub").mkdir(exist_ok=True)
        (state / "images" / "sub" / "dup.png").write_bytes(PNG)  # same bytes
    return state, wdir


def build_vault_project(tmp_path):
    root, proj = build_vault(tmp_path / "vaultdir")
    register(root, proj)
    (root / IMAGES_REL).mkdir(parents=True, exist_ok=True)
    (root / IMAGES_REL / "vault-fig.png").write_bytes(PNG + b"\0vault")
    AnnotationStore.open(VAULT).conn.close()
    DecisionStore.open(VAULT).conn.close()
    return root, proj


def bundle_members(dav, rev=None) -> dict[str, bytes]:
    manifest = dav.manifest()
    path = "/dav/" + manifest["bundlePath"]
    out = {}
    with tarfile.open(fileobj=io.BytesIO(dav.files[path][0]), mode="r:gz") as tar:
        for member in tar:
            assert member.isreg(), member.name
            out[member.name] = tar.extractfile(member).read()
    return out


def sqlite_ok(blob: bytes, tmp_path: Path, name="x.sqlite"):
    path = tmp_path / f"chk-{uuid.uuid4().hex[:6]}-{name}"
    path.write_bytes(blob)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"


def replace_bundle(dav, members: dict[str, bytes | tuple[tarfile.TarInfo, bytes]]):
    """Swap the pushed bundle for a hand-made one and fix the manifest to match."""
    manifest = dav.manifest()
    path = "/dav/" + manifest["bundlePath"]
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for name, item in members.items():
            if isinstance(item, tuple):
                info, data = item
            else:
                info, data = tarfile.TarInfo(name), item
                info.size = len(data)
            tar.addfile(info, io.BytesIO(data) if info.isreg() else None)
    body = raw.getvalue()
    dav.files[path] = (body, dav.files[path][1])
    manifest["bundleSha256"] = hashlib.sha256(body).hexdigest()
    manifest["bundleBytes"] = len(body)
    dav.files["/dav/manifest.json"] = (
        json.dumps(manifest).encode(),
        dav.files["/dav/manifest.json"][1],
    )


def push_a(dav, *extra):
    """A real, interactive push."""
    return apply_cmd("push", *extra)


# ---- 1. configuration, credentials, redaction ----------------------------------------


def test_remote_set_show_test_permissions_and_redaction(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "A")
    data = remote_set(dav, prefix="team/notes")
    path = config_home() / "backup.toml"
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    text = path.read_text()
    assert PASSWORD not in text and "password" not in text.lower()
    assert data["deviceId"] and data["credentialSource"] == "env"
    device = data["deviceId"]
    again = remote_set(dav, prefix="team/notes")
    assert again["deviceId"] == device  # generated once

    shown = ok("backup", "remote", "show")
    assert shown["credentialSource"] == "env" and shown["passwordSet"] is True
    assert PASSWORD not in json.dumps(shown)

    tested = ok("backup", "remote", "test")
    assert tested["ok"] and tested["read"] and tested["wrote"]
    assert not [n for n in dav.files if ".expnote-probe" in n]  # no stray file

    events = (data_home() / "research" / "events.jsonl").read_text()
    assert PASSWORD not in events and "backup.remote-set" in events


def test_netrc_and_missing_credentials(dav, tmp_path, monkeypatch):
    base = machine(tmp_path, monkeypatch, "A", password=None)
    remote_set(dav)
    shown = ok("backup", "remote", "show")
    assert shown["credentialSource"] == "none" and shown["passwordSet"] is False
    failed = run("backup", "remote", "test")  # no .netrc at all: tolerated
    assert failed["ok"] is False and failed["error"]["code"] == "WEBDAV_AUTH_FAILED"
    assert failed["_exit"] == 6
    netrc = base / "home" / ".netrc"
    netrc.write_text(f"machine 127.0.0.1 login {USER} password {PASSWORD}\n")
    netrc.chmod(0o600)
    assert ok("backup", "remote", "show")["credentialSource"] == "netrc"
    assert ok("backup", "remote", "test")["credentialSource"] == "netrc"


def test_wrong_password_never_leaks(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "A", password="not-the-password-99")
    remote_set(dav)
    for args in (("backup", "remote", "test"), ("backup", "status"),
                 ("backup", "push"), ("backup", "doctor")):  # fmt: skip
        result = cli(*args, "--json")
        assert "not-the-password-99" not in result.output
        assert PASSWORD not in result.output
    human = cli("backup", "remote", "test")
    assert "not-the-password-99" not in human.output
    assert (
        webdav.redact_secrets("Authorization: Basic abc and http://u:pw123@h/", "pw123")
        == "Authorization: Basic *** and http://u:***@h/"
    )
    token = base64.b64encode(b"u:pw123").decode()
    assert "pw123" not in webdav.redact_secrets(
        f"x {token} pw123", "pw123", username="u"
    )


def test_config_validation_and_fail_closed(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "A")
    for url, why in (
        ("https://u:pw@dav.example.com/x/", "credentials"),
        ("https://dav.example.com/x/?a=1", "query"),
        ("https://dav.example.com/x/#frag", "fragment"),
        ("http://dav.example.com/x/", "http"),
        ("ftp://dav.example.com/", "scheme"),
    ):
        body = run("backup", "remote", "set", url)
        assert body["ok"] is False, why
        assert body["error"]["code"] == "BACKUP_CONFIG_INVALID" and body["_exit"] == 2
    assert not (config_home() / "backup.toml").exists()
    assert ok("backup", "remote", "set", "https://dav.example.com/x/")["url"]
    # a corrupt file is never treated as empty and never overwritten
    path = config_home() / "backup.toml"
    path.write_text("this is [not toml")
    for args in (("backup", "remote", "show"), ("backup", "status"),
                 ("backup", "remote", "set",
                  "https://dav.example.com/y/")):  # fmt: skip
        body = run(*args)
        assert body["error"]["code"] == "CONFIG_INVALID" and body["_exit"] == 6
    assert path.read_text() == "this is [not toml"
    # a secret key in the file is refused too
    path.write_text(
        'schema_version = 1\ndevice_id = "d"\npassword = "x"\n'
        '[remote]\nurl = "https://dav.example.com/x/"\n'
    )
    assert run("backup", "remote", "show")["error"]["code"] == "CONFIG_INVALID"
    # an unconfigured machine says so
    path.unlink()
    assert run("backup", "status")["error"]["code"] == "BACKUP_NOT_CONFIGURED"


def test_client_retries_redirects_and_xml_limits(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "A")
    config = webdav.save_config(url=dav.url, username=USER, allow_insecure_http=True)
    client = webdav.WebDavClient(
        config, webdav.resolve_credentials(config), retry_delay=0
    )
    dav.faults["PUT /dav/f"] = [429, 503]
    assert client.put("f", b"x")  # two transient failures, then success
    assert dav.count("PUT", "/dav/f") == 3
    dav.faults["GET /dav/f"] = [503, 503, 503, 503]
    with pytest.raises(webdav.WebDavError) as caught:
        client.get("f")
    assert caught.value.code == "WEBDAV_BUSY" and caught.value.status == 503
    assert caught.value.retryable is True
    dav.flags.add("redirect")
    with pytest.raises(webdav.WebDavError) as caught:
        client.get("f")
    assert caught.value.code == "WEBDAV_REDIRECT_REFUSED"
    assert dav.count("GET", "/dav/f") == 5  # the redirect was not followed
    dav.flags.clear()
    dav.flags.add("dtd")
    with pytest.raises(webdav.WebDavError) as caught:
        client.propfind("", "0")
    assert caught.value.code == "WEBDAV_XML_UNSAFE"
    dav.flags.clear()
    rows = client.propfind("", "1")
    assert any(r["path"] == "f" and r["bytes"] == 1 for r in rows)


# ---- 2. doctor -----------------------------------------------------------------------


def test_doctor_passes_and_flags_problems(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav, prefix="p")
    body = run("backup", "doctor")
    assert body["_exit"] == 0 and body["data"]["ok"], body
    assert {c["name"] for c in body["data"]["checks"]} >= {
        "options",
        "mkcol",
        "put-etag",
        "if-match",
        "move-overwrite-false",
        "delete",
    }
    assert not [n for n in dav.files if "doctor" in n]  # nothing left behind

    dav.flags.add("ignore_if_match")
    flagged = run("backup", "doctor")
    assert flagged["_exit"] == 1
    failed = {c["name"] for c in flagged["data"]["checks"] if not c["ok"]}
    assert "if-match" in failed
    dav.flags.clear()

    dav.flags.add("redirect")
    redirected = run("backup", "doctor")
    assert redirected["_exit"] == 1
    assert any("redirect" in c["detail"] for c in redirected["data"]["checks"])
    dav.flags.clear()

    monkeypatch.setenv(webdav.ENV_PASSWORD, "wrong")
    denied = run("backup", "doctor")
    assert denied["_exit"] == 1 and "wrong" not in json.dumps(denied)
    assert any(c["name"] == "options" and not c["ok"] for c in denied["data"]["checks"])


# ---- 3. the strict whitelist ---------------------------------------------------------


def test_bundle_holds_only_the_whitelist(dav, tmp_path, monkeypatch, user_gate):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    state, wdir = build_managed()
    root, proj = build_vault_project(tmp_path)
    # transient and derived files that must never travel
    junk = [
        state / "annotations.sqlite.v24.bak", state / "decisions.sqlite.v1.bak",
        state / "stray.sqlite-wal", state / "stray.sqlite-shm", state / "x.lock",
        state / "journal" / "j1.json", state / "migration" / "m.json",
        state / "ops" / "annotations.jsonl", state / "backups" / "b.tar",
        state / "spill" / "s.bin", state / ".two_store.lock",
        wdir / "expnote.pre-v8-1.sqlite", wdir / "expnote.pre-collection-1.sqlite",
        wdir / "cache" / "c.json", wdir / "events.jsonl.bak",
        data_home() / "research" / "index" / "k" / "index.sqlite",
        data_home() / "research" / "index" / "k" / "xsearch.sqlite",
        data_home() / "research" / "index" / "k" / "semantic.sqlite",
        data_home() / "web-servers.json",
        config_home() / "external-roots.json", config_home() / "run-media.json",
        config_home() / "document-capabilities.toml",
    ]  # fmt: skip
    for path in junk:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("transient")
    (data_home() / "web-servers.json").write_text("{}")
    (state / "revisions" / "REV-link.md").symlink_to(state / "revisions" / "REV-1.md")
    (state / "images" / "evil.png").symlink_to("/etc/hostname")
    (wdir / "doc-assets" / "a" / "alias.json").symlink_to(
        wdir / "doc-assets" / "a" / "charts.json"
    )

    pushed = apply_cmd("push")
    assert pushed["ok"] and pushed["_exit"] == 0, pushed
    members = bundle_members(dav)
    names = set(members)
    forbidden = re.compile(
        r"\.bak|\.pre-|/index/|xsearch|semantic|/journal/|/migration/|/ops/|"
        r"/backups/|/spill/|-wal|-shm|\.lock|web-servers|backup-state|backup\.toml|"
        r"external-roots|run-media|projects\.toml|cache/|link|alias|evil|stray"
    )
    assert not [n for n in names if forbidden.search(n)], sorted(names)
    must = {
        f"projects/{MANAGED}/annotations.sqlite",
        f"projects/{MANAGED}/decisions.sqlite",
        f"projects/{MANAGED}/todos.sqlite",
        f"projects/{MANAGED}/events.jsonl",
        f"projects/{MANAGED}/profile.md",
        f"projects/{MANAGED}/revisions/REV-1.md",
        f"projects/{MANAGED}/image-index.json",
        f"projects/{VAULT}/annotations.sqlite",
        f"projects/{VAULT}/decisions.sqlite",
        "workspaces/ws1/expnote.sqlite",
        "workspaces/ws1/annotations.sqlite",
        "workspaces/ws1/config.toml",
        "workspaces/ws1/doc-assets/a/charts.json",
        "projects-manifest.json",
        "config/document-capabilities.toml",
        "research/events.jsonl",
    }
    assert must <= names, sorted(must - names)
    assert not [n for n in names if n.endswith((".png", ".jpg"))]  # in packs
    for name, blob in members.items():
        if name.endswith(".sqlite"):
            sqlite_ok(blob, tmp_path, name.replace("/", "_"))

    def schema(name, key):
        with closing(sqlite3.connect(_write(tmp_path, members[name]))) as conn:
            sql = "SELECT value FROM meta WHERE key=?"
            return conn.execute(sql, (key,)).fetchone()[0]

    assert int(schema(f"projects/{MANAGED}/annotations.sqlite", "schema_version")) == (
        annotation_store.SCHEMA_VERSION
    )
    assert int(schema("workspaces/ws1/expnote.sqlite", "schema_version")) == 8
    portable = json.loads(members["projects-manifest.json"])
    assert {p["id"] for p in portable["projects"]} == {MANAGED, VAULT}
    text = json.dumps(portable)
    assert str(tmp_path) not in text and "vault_root" not in text
    # figures: once per content, in one pack named by its own hash
    index = json.loads(members[f"projects/{MANAGED}/image-index.json"])
    assert set(index) == {"fig.png", "sub/dup.png"} and len(set(index.values())) == 1
    sha = next(iter(index.values()))
    ((path, held),) = pack_members(dav).items()
    assert path == f"/dav/packs/{hashlib.sha256(dav.files[path][0]).hexdigest()}.tar.gz"
    assert len(held) == pushed["data"]["blobs"]["referenced"] and held[sha] == PNG
    assert dav.names("blobs/") == []
    assert not dav.names("tmp/")  # staging area is emptied by the MOVE


def _write(tmp_path, blob):
    path = tmp_path / f"w-{uuid.uuid4().hex[:6]}.sqlite"
    path.write_bytes(blob)
    return path


# ---- 4. the human-only gate ----------------------------------------------------------


def test_apply_needs_a_person_and_dry_run_writes_nothing(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    before = (homes(), dict(dav.files), set(dav.dirs))
    dry = run("backup", "push")
    assert dry["_exit"] == 4 and dry["data"]["dryRun"] is True
    assert dry["data"]["confirmCommand"].endswith("backup push --apply")
    assert (homes(), dict(dav.files), set(dav.dirs)) == before
    for verb, extra in (("push", ()), ("pull", ()), ("prune", ("--keep", "1"))):
        body = run("backup", verb, *extra, "--apply")
        assert body["error"]["code"] == "USER_ONLY" and body["_exit"] == 5, verb
    assert (homes(), dict(dav.files), set(dav.dirs)) == before

    # a person who types the wrong word changes nothing
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)
    wrong = run("backup", "push", "--apply", input="nope\n")
    assert wrong["error"]["code"] == "BACKUP_NOT_CONFIRMED"
    assert (homes(), dict(dav.files), set(dav.dirs)) == before
    assert apply_cmd("push")["data"]["applied"] is True


# ---- 5. the sequential multi-machine switch ------------------------------------------


def test_machine_switch_round_trip(dav, tmp_path, monkeypatch, user_gate):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    build_vault_project(tmp_path)
    first = apply_cmd("push")
    assert first["_exit"] == 0 and first["data"]["revision"] == 1
    figures = first["data"]["blobs"]["toUpload"]
    assert figures >= 2 and len(blob_shas(dav)) == figures
    uploads = dav.count("PUT", "/dav/tmp/")
    # a second push is a new revision, but every figure is already on the
    # remote: known from the manifest and one listing, not asked for one by one
    asked = dav.count("HEAD")
    second = apply_cmd("push")
    assert dav.count("HEAD") == asked
    assert second["data"]["revision"] == 2
    assert second["data"]["blobs"] == {
        "referenced": figures, "alreadyRemote": figures, "toUpload": 0,
        "bytesToUpload": 0, "packs": 0,
    }  # fmt: skip
    assert dav.count("PUT", "/dav/tmp/") == uploads + 1  # only the bundle

    # ---- machine B: nothing configured, nothing local
    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    assert ok("backup", "status")["state"] == "behind"
    quiet = homes()
    dry = run("backup", "pull")
    assert dry["_exit"] == 4 and dry["data"]["revision"] == 2
    actions = {p["id"]: p["action"] for p in dry["data"]["projects"]}
    assert actions == {MANAGED: "register", VAULT: "rebind-required"}
    assert diff(quiet, homes()) == {}  # a dry run wrote nothing

    pulled = apply_cmd("pull")
    assert pulled["_exit"] == 0, pulled
    data = pulled["data"]
    assert data["registered"] == [MANAGED] and data["preBackup"] is None
    registry = load_registry()
    entry = registry.projects[MANAGED]
    assert (entry.layout, entry.carrier) == ("managed", "sqlite")
    assert Path(entry.project_dir) == project_state_dir(MANAGED)
    assert VAULT not in registry.projects  # no invented host path
    (rebind,) = data["rebindRequired"]
    assert rebind["project"] == VAULT
    assert "expnote project register" in rebind["command"]
    assert any("expnote project rebind" in line for line in rebind["instructions"])
    assert (project_state_dir(VAULT) / "annotations.sqlite").is_file()

    listing = ok("project", "list")
    assert [p["id"] for p in listing["projects"]] == [MANAGED]
    assert run("read", "AN-0001", "--project", MANAGED)["_exit"] == 0
    links = json.loads(cli("doc", "links", "b", "--workspace", "ws1", "--json").output)
    assert links["doc_id"] == "b" and len(links["backlinks"]) == 1
    figure = project_state_dir(MANAGED) / "images"
    assert (figure / "fig.png").read_bytes() == PNG
    assert (figure / "sub" / "dup.png").read_bytes() == PNG
    assert ok("backup", "status")["state"] == "in-sync"

    # B works, pushes the baton back; A pulls and sees B's work
    assert cli("doc", "update", "b", "--workspace", "ws1", "--append-body",
               "From B.").exit_code == 0  # fmt: skip
    assert ok("backup", "status")["state"] == "ahead"
    third = apply_cmd("push")
    assert third["data"]["revision"] == 3
    machine(tmp_path, monkeypatch, "A")
    assert ok("backup", "status")["state"] == "behind"
    assert apply_cmd("pull")["data"]["applied"] is True
    with closing(
        sqlite3.connect(data_home() / "workspaces" / "ws1" / "expnote.sqlite")
    ) as conn:
        assert any("From B." in r[0] for r in conn.execute("SELECT body FROM docs"))
    assert ok("backup", "status")["state"] == "in-sync"


def test_the_documents_of_the_state_folder_travel(
    dav, tmp_path, monkeypatch, user_gate
):
    """Execution plans, templates and proposals have no other copy than these files."""
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    state, _ = build_managed()
    profile = state / "profile.md"
    text = profile.read_text()
    assert text.startswith("---\n")
    if "\ntemplates:" in text:
        text = re.sub(r"\ntemplates:\n(?:[ ]+.*\n)*", "\n", text)
    profile.write_text(text.replace("---\n", "---\ntemplates:\n  dir: own/forms\n", 1))
    material = {
        "ops/执行方案--one.md": "# Plan one\n", "ops/deep/journal/log.json": "{}",
        "templates/plan.md": "# Template\n", "proposals/aa.md": "# Proposal\n",
        "protocols/units.md": "# Units\n", "evidence/readout.md": "# Readout\n",
        "own/forms/plan.md": "# Form\n", "template-sources.toml": 'plan = "project"\n',
    }  # fmt: skip
    for rel, body in material.items():
        (state / rel).parent.mkdir(parents=True, exist_ok=True)
        (state / rel).write_text(body)
    (state / "ops" / "old.md.bak").write_text("a copy")
    (state / "ops" / "link.md").symlink_to("/etc/hostname")
    (state / "scratch").mkdir()
    (state / "journal").mkdir(exist_ok=True)

    def held(folder):
        return {rel: (folder / rel).read_text() for rel in material}

    pushed = apply_cmd("push")
    assert pushed["_exit"] == 0, pushed
    index = json.loads(bundle_members(dav)[f"projects/{MANAGED}/material-index.json"])
    assert set(index) == set(material)
    assert dav.manifest()["schemaVersion"] == 3
    (left,) = [w for w in pushed["warnings"] if w["code"] == "STATE_NOT_INCLUDED"]
    assert "scratch" in left["message"] and "ops/link.md" in left["message"]
    assert "journal" not in left["message"] and ".bak" not in left["message"]
    assert run("backup", "status")["data"]["state"] == "in-sync"

    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    done = apply_cmd("pull")
    assert done["_exit"] == 0, done
    assert done["data"]["materialFilesRestored"] == len(material)
    there = project_state_dir(MANAGED)
    assert held(there) == material and not (there / "scratch").exists()
    assert run("backup", "status")["data"]["local"]["dirty"] is False
    # an edit counts as a local change; a deleted file is gone on the other machine too
    (there / "ops/执行方案--one.md").write_text("# Plan one, edited on B\n")
    assert run("backup", "status")["data"]["local"]["dirty"] is True
    (there / "proposals/aa.md").unlink()
    assert apply_cmd("push")["_exit"] == 0

    machine(tmp_path, monkeypatch, "A")
    back = apply_cmd("pull")
    assert back["_exit"] == 0, back
    assert "edited on B" in (state / "ops/执行方案--one.md").read_text()
    assert not (state / "proposals/aa.md").exists()
    aside = Path(back["data"]["preBackup"])
    assert [p.read_text() for p in aside.rglob("aa.md")] == ["# Proposal\n"]
    assert (state / "scratch").is_dir() and (state / "ops/old.md.bak").is_file()
    # a prune keeps what a retained snapshot names; a bare snapshot removes nothing
    assert apply_cmd("prune", "--keep", "1")["_exit"] == 0
    assert apply_cmd("push", "--no-assets")["_exit"] == 0
    bare = apply_cmd("pull", "--force")
    assert bare["_exit"] == 0 and "materialFilesRestored" not in bare["data"]
    assert (state / "protocols/units.md").is_file()
    shutil.rmtree(state / "ops")
    again = apply_cmd("pull", "--rev", "2", "--force")
    assert again["_exit"] == 0, again
    assert "edited on B" in (state / "ops/执行方案--one.md").read_text()


@pytest.mark.parametrize(
    "rel", ["images/x.png", "annotations.sqlite", "../x.md", ".hidden/x.md", "loose.md"]
)
def test_a_material_index_cannot_name_another_place(
    dav, tmp_path, monkeypatch, user_gate, rel
):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    state, _ = build_managed()
    (state / "ops").mkdir(exist_ok=True)
    (state / "ops" / "a.md").write_text("# A\n")
    assert apply_cmd("push")["_exit"] == 0
    good = bundle_members(dav)
    name = f"projects/{MANAGED}/material-index.json"
    (sha,) = {v for k, v in json.loads(good[name]).items() if k == "ops/a.md"}
    replace_bundle(dav, {**good, name: json.dumps({rel: sha}).encode()})
    refused_pull(dav, tmp_path, monkeypatch, "BACKUP_CORRUPT")


def test_workspaces_outside_the_data_home_do_not_stop_a_pull(
    dav, tmp_path, monkeypatch, user_gate
):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    outside = tmp_path / "elsewhere"
    for name in ("gone", "kept"):
        made = cli("init", "--workspace", name, "--workspace-dir", outside / name)
        assert made.exit_code == 0, made.output
    shutil.rmtree(outside / "gone")
    assert apply_cmd("push")["_exit"] == 0
    kept = dump((outside / "kept" / "expnote.sqlite").read_bytes(), tmp_path)
    done = apply_cmd("pull")
    assert done["_exit"] == 0, done
    assert dump((outside / "kept" / "expnote.sqlite").read_bytes(), tmp_path) == kept
    assert not (outside / "gone").exists()
    # a writer in such a workspace is still seen
    with open(outside / "kept" / ".two_store.lock", "a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        held = apply_cmd("pull")
    assert held["error"]["code"] == "SYNC_SERVER_RUNNING", held


def test_push_without_assets_skips_figures(dav, tmp_path, monkeypatch, user_gate):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    pushed = apply_cmd("push", "--no-assets")
    assert pushed["_exit"] == 0 and pushed["data"]["assetsIncluded"] is False
    assert blob_shas(dav) == set()
    assert dav.manifest()["assetsIncluded"] is False and dav.manifest()["blobs"] == {}
    assert f"projects/{MANAGED}/image-index.json" not in bundle_members(dav)
    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    assert apply_cmd("pull")["_exit"] == 0
    assert not (project_state_dir(MANAGED) / "images" / "fig.png").exists()
    assert (project_state_dir(MANAGED) / "annotations.sqlite").is_file()


# ---- 6. conflicts, locks and refusing bad archives -----------------------------------


def two_machines(dav, tmp_path, monkeypatch):
    """A pushes revision 1; B pulled it. Returns with B active."""
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    assert apply_cmd("push")["_exit"] == 0
    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    assert apply_cmd("pull")["_exit"] == 0


def test_remote_changed_and_etag_race(dav, tmp_path, monkeypatch, user_gate):
    two_machines(dav, tmp_path, monkeypatch)
    # B pushes revision 2 while A (at 1) is behind
    assert cli("doc", "update", "b", "--workspace", "ws1", "--append-body",
               "B was here").exit_code == 0  # fmt: skip
    assert apply_cmd("push")["data"]["revision"] == 2
    machine(tmp_path, monkeypatch, "A")
    before = dict(dav.files)
    for args in (("backup", "push"),):
        body = run(*args)
        assert body["error"]["code"] == "SYNC_REMOTE_CHANGED" and body["_exit"] == 5
    body = apply_cmd("push")
    assert body["error"]["code"] == "SYNC_REMOTE_CHANGED"
    assert dict(dav.files) == before  # nothing was uploaded
    # a 412 on the conditional manifest write is the same refusal
    assert apply_cmd("pull")["_exit"] == 0
    assert cli("doc", "update", "a", "--workspace", "ws1", "--append-body",
               "A again").exit_code == 0  # fmt: skip
    dav.faults["PUT /dav/manifest.json"] = [412]
    raced = apply_cmd("push")
    assert raced["error"]["code"] == "SYNC_REMOTE_CHANGED"
    assert dav.manifest()["revision"] == 2
    assert apply_cmd("push")["data"]["revision"] == 3
    # --force publishes over a revision this machine never synced
    machine(tmp_path, monkeypatch, "B")
    forced = apply_cmd("push", "--force")
    assert forced["data"]["revision"] == 4 and forced["data"]["forced"] is True


def test_local_dirty_guard_and_pre_pull_backup(dav, tmp_path, monkeypatch, user_gate):
    two_machines(dav, tmp_path, monkeypatch)
    state = project_state_dir(MANAGED)
    wdir = data_home() / "workspaces" / "ws1"
    assert ok("backup", "status")["local"]["dirty"] is False
    assert cli("doc", "update", "b", "--workspace", "ws1", "--append-body",
               "unsynced work").exit_code == 0  # fmt: skip
    assert ok("backup", "status")["state"] == "ahead"
    live = homes()
    for args in (("backup", "pull"),):
        body = run(*args)
        assert body["error"]["code"] == "SYNC_LOCAL_DIRTY" and body["_exit"] == 5
    assert apply_cmd("pull")["error"]["code"] == "SYNC_LOCAL_DIRTY"
    assert homes() == live

    # --force pulls over it; the replaced files are kept, stale -wal/-shm go
    (wdir / "expnote.sqlite-wal").write_bytes(b"stale")
    (wdir / "expnote.sqlite-shm").write_bytes(b"stale")
    (state / "annotations.sqlite-wal").write_bytes(b"stale")
    forced = apply_cmd("pull", "--force")
    assert forced["_exit"] == 0 and forced["data"]["forced"] is True
    for stale in (wdir / "expnote.sqlite-wal", wdir / "expnote.sqlite-shm",
                  state / "annotations.sqlite-wal"):  # fmt: skip
        assert not stale.exists(), stale
    (backup_dir,) = (data_home() / "backups").glob("pre-pull-*")
    assert Path(forced["data"]["preBackup"]) == backup_dir
    kept = backup_dir / "data" / "workspaces" / "ws1" / "expnote.sqlite"
    assert kept.is_file()
    with closing(sqlite3.connect(kept)) as conn:  # the replaced file has the work
        bodies = [r[0] for r in conn.execute("SELECT body FROM docs")]
    assert any("unsynced work" in b for b in bodies)
    with closing(sqlite3.connect(wdir / "expnote.sqlite")) as conn:
        assert not any(
            "unsynced work" in r[0] for r in conn.execute("SELECT body FROM docs")
        )
    assert ok("backup", "status")["state"] == "in-sync"


def test_never_synced_machine_with_projects_is_dirty(
    dav, tmp_path, monkeypatch, user_gate
):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    assert apply_cmd("push")["_exit"] == 0
    machine(tmp_path, monkeypatch, "C")
    remote_set(dav)
    assert cli("project", "init", "mockother", "--apply").exit_code == 0
    assert ok("backup", "status")["state"] == "diverged"
    body = apply_cmd("pull")
    assert body["error"]["code"] == "SYNC_LOCAL_DIRTY"
    assert apply_cmd("pull", "--force")["_exit"] == 0
    assert any(
        p.name.startswith("pre-pull-") for p in (data_home() / "backups").iterdir()
    )


def test_running_server_and_held_locks_refuse_pull(
    dav, tmp_path, monkeypatch, user_gate
):
    two_machines(dav, tmp_path, monkeypatch)
    live = homes()
    servers = data_home() / "web-servers.json"
    servers.write_text(json.dumps({"8765": {"pid": os.getpid(), "port": 8765}}))
    live = homes()
    for call in (lambda: run("backup", "pull"), lambda: apply_cmd("pull"),
                 lambda: apply_cmd("pull", "--force")):  # fmt: skip
        body = call()
        assert body["error"]["code"] == "SYNC_SERVER_RUNNING" and body["_exit"] == 5
    assert homes() == live
    servers.unlink()
    live = homes()
    state = project_state_dir(MANAGED)
    for name in (
        state / ".two_store.lock",
        data_home() / "workspaces" / "ws1" / ".two_store.lock",
    ):
        name.parent.mkdir(parents=True, exist_ok=True)
        with open(name, "a+") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            body = run("backup", "pull")
            assert body["error"]["code"] == "SYNC_SERVER_RUNNING", name
    (write_lock,) = data_home().glob("research/*/write.lock")
    with open(write_lock, "a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        body = apply_cmd("pull", "--force")
        assert body["error"]["code"] == "SYNC_SERVER_RUNNING"
    assert diff(live, homes()) == {}
    assert run("backup", "pull")["_exit"] == 4  # free again


def _fresh_b(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    return homes()


def test_bad_archives_are_refused_before_touching_local_data(
    dav, tmp_path, monkeypatch, user_gate
):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    assert apply_cmd("push")["_exit"] == 0
    good = bundle_members(dav)
    manifest_path = "/dav/manifest.json"
    bundle_path = "/dav/" + dav.manifest()["bundlePath"]
    original = (dict(dav.files),)

    def refused(code):
        live = _fresh_b(dav, tmp_path, monkeypatch)
        body = apply_cmd("pull")
        assert body["error"]["code"] == code, body
        assert homes() == live and not (data_home() / "backups").exists()

    # a flipped byte on the wire: SHA-256 no longer matches
    dav.flags.add(f"corrupt:{bundle_path}")
    refused("BACKUP_CORRUPT")
    dav.flags.clear()
    # a corrupt pack of figures, and a corrupt figure of a remote before packs
    dav.flags.add(f"corrupt:{dav.names('packs/')[0]}")
    refused("BACKUP_CORRUPT")
    dav.flags.clear()
    to_loose(dav)
    dav.flags.add(f"corrupt:{dav.names('blobs/')[0]}")
    refused("BACKUP_CORRUPT")
    dav.flags.clear()
    dav.files.clear()
    dav.files.update(original[0])
    # a manifest that names a different hash
    manifest = dav.manifest()
    bad = dict(manifest, bundleSha256="0" * 64)
    dav.files[manifest_path] = (json.dumps(bad).encode(), dav.files[manifest_path][1])
    refused("BACKUP_CORRUPT")
    dav.files.clear()
    dav.files.update(original[0])
    # path traversal, absolute names, links and devices
    tmp_info = tarfile.TarInfo
    link = tmp_info(f"projects/{MANAGED}/profile.md")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    for members in (
        {**good, "../evil.txt": b"x"},
        {**good, "/abs/evil.txt": b"x"},
        {**good, "projects/mockman/../../evil.txt": b"x"},
        {**good, "projects/mockman/index.sqlite": b"x"},  # not on the whitelist
        {**good, "projects/mockman/annotations.sqlite.bak": b"x"},
        {**{k: v for k, v in good.items() if k != link.name}, link.name: (link, b"")},
    ):
        replace_bundle(dav, members)
        refused("BACKUP_CORRUPT")
    # a store newer than this expnote
    future = _write(tmp_path, good[f"projects/{MANAGED}/annotations.sqlite"])
    with closing(sqlite3.connect(future)) as conn:
        conn.execute("UPDATE meta SET value='99' WHERE key='schema_version'")
        conn.commit()
    replace_bundle(
        dav, {**good, f"projects/{MANAGED}/annotations.sqlite": future.read_bytes()}
    )
    refused("BACKUP_SCHEMA_TOO_NEW")
    # a damaged SQLite file
    replace_bundle(
        dav, {**good, f"projects/{MANAGED}/todos.sqlite": b"not sqlite" * 50}
    )
    refused("BACKUP_CORRUPT")
    # not a gzip at all
    raw = b"definitely not a tar.gz"
    dav.files[bundle_path] = (raw, dav.files[bundle_path][1])
    bad = dict(
        manifest, bundleSha256=hashlib.sha256(raw).hexdigest(), bundleBytes=len(raw)
    )
    dav.files[manifest_path] = (json.dumps(bad).encode(), dav.files[manifest_path][1])
    refused("BACKUP_CORRUPT")


def test_pull_applies_a_good_bundle_after_all_that(
    dav, tmp_path, monkeypatch, user_gate
):
    """Sanity: the same flow with an untampered bundle succeeds."""
    two_machines(dav, tmp_path, monkeypatch)
    assert ok("backup", "status")["state"] == "in-sync"


def test_old_schema_limit_comes_from_the_running_expnote(
    dav, tmp_path, monkeypatch, user_gate
):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    assert apply_cmd("push")["_exit"] == 0
    _fresh_b(dav, tmp_path, monkeypatch)
    monkeypatch.setattr(annotation_store, "SCHEMA_VERSION", 24)
    body = apply_cmd("pull")
    assert body["error"]["code"] == "BACKUP_SCHEMA_TOO_NEW" and body["_exit"] == 5


# ---- 7. status, list, prune ----------------------------------------------------------


@pytest.mark.parametrize("fault", ["missing", "corrupt"])
def test_push_names_attachments_without_good_bytes(
    dav, tmp_path, monkeypatch, user_gate, fault
):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    state, _ = build_managed()
    script = tmp_path / "make_fig.py"
    script.write_bytes(b"pass")
    add = ("attach", "add", "AN-0001", str(script), "--project", MANAGED, "--apply")
    assert run(*add)["_exit"] == 0
    sha = hashlib.sha256(b"pass").hexdigest()
    blob = state / "revisions" / "assets" / sha
    blob.unlink()
    if fault == "corrupt":
        blob.write_bytes(b"pasS")
    pushed = apply_cmd("push")
    assert pushed["_exit"] == 0
    (warning,) = [
        w for w in pushed["warnings"] if w["code"] == "ATTACHMENT_BYTES_MISSING"
    ]
    assert "AN-0001/make_fig.py" in warning["message"]
    assert sha[:12] in warning["message"]


def test_attachments_and_registered_figures_travel_with_a_snapshot(
    dav, tmp_path, monkeypatch, user_gate
):
    """The files of `revisions/assets` (attachments, figures kept at registration)
    are blobs of a snapshot. `revisions` is replaced as a whole by a pull, so what a
    snapshot without them does not bring must stay."""
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    state, _ = build_managed()
    assert apply_cmd("push")["data"]["revision"] == 1  # before pages had attachments
    script = tmp_path / "make_fig.py"
    script.write_bytes(b"print('fig')\n")
    registered = PNG + b"registered"
    kept = state / "revisions" / "assets" / hashlib.sha256(registered).hexdigest()
    kept.parent.mkdir()
    kept.write_bytes(registered)
    (kept.parent / "not-a-hash").write_text("ignored")
    add = ("attach", "add", "AN-0001", str(script), "--project", MANAGED)
    assert run(*add, "--apply")["_exit"] == 0
    assert ok("backup", "status")["state"] == "ahead"
    assert apply_cmd("push")["data"]["revision"] == 2
    index = json.loads(bundle_members(dav)[f"projects/{MANAGED}/asset-index.json"])
    script_sha = hashlib.sha256(script.read_bytes()).hexdigest()
    assert set(index) == {kept.name, script_sha}
    assert apply_cmd("push", "--no-assets")["data"]["revision"] == 3

    def restored():
        out = tmp_path / "out"
        done = run("attach", "export", "AN-0001", "--to", str(out),
                   "--project", MANAGED)  # fmt: skip
        assert done["_exit"] == 0, done
        assert (out / "make_fig.py").read_bytes() == script.read_bytes()
        shutil.rmtree(out)
        folder = project_state_dir(MANAGED) / "revisions"
        assert (folder / "assets" / kept.name).read_bytes() == registered
        assert (folder / "REV-1.md").is_file()

    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    assert apply_cmd("pull", "--rev", "2", "--force")["_exit"] == 0
    restored()
    # A snapshot without the files keeps those of this machine.
    assert apply_cmd("pull", "--force")["_exit"] == 0
    restored()
    # Pruning keeps the files of the snapshots that stay.
    assert apply_cmd("push")["data"]["revision"] == 4
    assert apply_cmd("prune", "--keep", "1")["_exit"] == 0
    machine(tmp_path, monkeypatch, "C")
    remote_set(dav)
    assert apply_cmd("pull")["_exit"] == 0
    restored()
    assert ok("backup", "status")["state"] == "in-sync"


def test_status_list_and_prune(dav, tmp_path, monkeypatch, user_gate):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    state, _ = build_managed()
    assert ok("backup", "status")["state"] == "uninitialized"
    assert ok("backup", "list")["snapshots"] == []
    assert apply_cmd("push")["data"]["revision"] == 1
    assert ok("backup", "status")["state"] == "in-sync"
    first_blob = hashlib.sha256(PNG).hexdigest()
    # rev 2 swaps the figure for another one
    (state / "images" / "fig.png").unlink()
    (state / "images" / "sub" / "dup.png").write_bytes(PNG + b"second")
    assert ok("backup", "status")["state"] == "ahead"
    assert apply_cmd("push")["data"]["revision"] == 2
    (state / "images" / "sub" / "dup.png").write_bytes(PNG + b"third")
    assert apply_cmd("push")["data"]["revision"] == 3
    listed = ok("backup", "list")
    assert [s["revision"] for s in listed["snapshots"]] == [3, 2, 1]
    assert [s["current"] for s in listed["snapshots"]] == [True, False, False]
    assert all(s["present"] for s in listed["snapshots"]) and listed["orphans"] == []
    assert len(dav.names("snapshots/")) == 3 and len(blob_shas(dav)) == 3

    before = dict(dav.files)
    dry = run("backup", "prune", "--keep", "1")
    assert dry["_exit"] == 4 and dry["data"]["dryRun"] is True
    assert len(dry["data"]["deleteSnapshots"]) == 2 and dry["data"]["deleteBlobs"] == 2
    assert dry["data"]["deletePacks"] == 2
    assert dict(dav.files) == before
    assert run("backup", "prune", "--keep", "0")["error"]["code"] == "USAGE_BAD_VALUE"

    done = apply_cmd("prune", "--keep", "1")
    assert done["_exit"] == 0 and done["data"]["applied"] is True
    assert len(dav.names("snapshots/")) == 1
    head = dav.manifest()
    assert head["revision"] == 3 and head["history"] == []
    kept = blob_shas(dav)
    assert len(kept) == 1 and first_blob not in kept  # referenced figure survives
    assert len(dav.names("packs/")) == 1 and len(head["packs"]) == 1
    assert [s["revision"] for s in ok("backup", "list")["snapshots"]] == [3]
    assert ok("backup", "status")["state"] == "in-sync"  # prune is not a revision
    # the kept snapshot still restores; a pruned revision is gone
    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    gone = run("backup", "pull", "--rev", "1")
    assert gone["error"]["code"] == "BACKUP_REV_NOT_FOUND" and gone["_exit"] == 3
    assert apply_cmd("pull")["_exit"] == 0
    assert (project_state_dir(MANAGED) / "images" / "sub" / "dup.png").read_bytes() == (
        PNG + b"third"
    )
    events = (data_home() / "research" / "events.jsonl").read_text()
    assert "backup.pull" in events and PASSWORD not in events


def test_secrets_never_reach_disk_or_output(dav, tmp_path, monkeypatch, user_gate):
    base = machine(tmp_path, monkeypatch, "A")
    outputs = []
    result = cli("backup", "remote", "set", dav.url, "--username", USER,
                 "--allow-insecure-http", "--json")  # fmt: skip
    outputs.append(result.output)
    build_managed()
    for args in (("backup", "remote", "show"), ("backup", "remote", "test"),
                 ("backup", "doctor"), ("backup", "status"), ("backup", "push"),
                 ("backup", "list")):  # fmt: skip
        outputs.append(cli(*args, "--json").output)
        outputs.append(cli(*args).output)
    outputs.append(cli("backup", "push", "--apply", "--json", input="push\n").output)
    outputs.append(cli("backup", "status", "--json").output)
    token = base64.b64encode(f"{USER}:{PASSWORD}".encode())
    assert not any(PASSWORD in text for text in outputs)
    assert not any(token.decode() in text for text in outputs)
    for path in base.rglob("*"):
        if path.is_file():
            body = path.read_bytes()
            assert PASSWORD.encode() not in body and token not in body, path
    for blob, _etag in dav.files.values():
        assert PASSWORD.encode() not in blob and token not in blob
    for member in bundle_members(dav).values():
        assert PASSWORD.encode() not in member and token not in member
    state = json.loads((data_home() / "backup-state.json").read_text())
    assert state["lastSyncedRevision"] == 1 and "password" not in json.dumps(state)
    assert (data_home() / "backup-state.json").stat().st_mode & 0o777 == 0o600


# ---- 8. review fixes: regression tests ------------------------------------------


def refused_pull(dav, tmp_path, monkeypatch, code):
    """A fresh machine B whose pull must fail with `code` and change nothing."""
    live = _fresh_b(dav, tmp_path, monkeypatch)
    body = apply_cmd("pull")
    assert body["error"]["code"] == code, body
    assert homes() == live and not (data_home() / "backups").exists()


def set_manifest(dav, mutate):
    path = "/dav/manifest.json"
    manifest = json.loads(dav.files[path][0])
    mutate(manifest)
    dav.files[path] = (json.dumps(manifest).encode(), dav.files[path][1])


def advance_from_a(tmp_path, monkeypatch, text="A moved on"):
    """Machine A (in sync) edits and pushes the next revision."""
    machine(tmp_path, monkeypatch, "A")
    assert cli("doc", "update", "b", "--workspace", "ws1", "--append-body",
               text).exit_code == 0  # fmt: skip
    pushed = apply_cmd("push")
    assert pushed["_exit"] == 0, pushed
    return pushed


def dump(blob: bytes, tmp_path) -> str:
    with closing(sqlite3.connect(_write(tmp_path, blob))) as conn:
        return "\n".join(conn.iterdump())


# 1: vault projects that are not bound on the middle machine


def test_unresolved_vault_project_survives_a_to_b_to_c(
    dav, tmp_path, monkeypatch, user_gate
):
    from expnote.research.index import index_dir
    from expnote.research.registry import open_project

    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    build_vault_project(tmp_path)
    assert apply_cmd("push")["data"]["revision"] == 1
    first = bundle_members(dav)
    original = dump(first[f"projects/{VAULT}/annotations.sqlite"], tmp_path)
    figure = PNG + b"\0vault"

    machine(tmp_path, monkeypatch, "B")  # B never binds the vault
    remote_set(dav)
    pulled = apply_cmd("pull")
    assert [r["project"] for r in pulled["data"]["rebindRequired"]] == [VAULT]
    saved = json.loads((data_home() / "backup-state.json").read_text())
    assert saved["unresolvedProjects"][VAULT]["layout"] != "managed"
    assert (
        project_state_dir(VAULT) / "images-restored" / "vault-fig.png"
    ).read_bytes() == figure
    status = run("backup", "status")
    assert (
        status["data"]["state"] == "in-sync"
        and VAULT in status["data"]["local"]["projects"]
    )
    assert not [
        w for w in status["warnings"] if w["code"] == "UNREGISTERED_STATE_SKIPPED"
    ]
    assert cli("doc", "update", "b", "--workspace", "ws1", "--append-body",
               "B edit").exit_code == 0  # fmt: skip
    pushed = apply_cmd("push")
    assert pushed["data"]["revision"] == 2
    members = bundle_members(dav)
    assert dump(members[f"projects/{VAULT}/annotations.sqlite"], tmp_path) == original
    assert f"projects/{VAULT}/decisions.sqlite" in members
    index = json.loads(members[f"projects/{VAULT}/image-index.json"])
    assert index["vault-fig.png"] == hashlib.sha256(figure).hexdigest()
    portable = json.loads(members["projects-manifest.json"])
    assert {p["id"] for p in portable["projects"]} == {MANAGED, VAULT}
    assert not [
        w for w in pushed["warnings"] if w["code"] == "UNREGISTERED_STATE_SKIPPED"
    ]

    assert apply_cmd("prune", "--keep", "1")["_exit"] == 0
    assert hashlib.sha256(figure).hexdigest() in blob_shas(dav)

    machine(tmp_path, monkeypatch, "C")
    remote_set(dav)
    assert apply_cmd("pull")["_exit"] == 0
    assert (
        dump((project_state_dir(VAULT) / "annotations.sqlite").read_bytes(), tmp_path)
        == original
    )
    assert (project_state_dir(VAULT) / "decisions.sqlite").is_file()
    assert (
        project_state_dir(VAULT) / "images-restored" / "vault-fig.png"
    ).read_bytes() == figure
    assert apply_cmd("push")["data"]["revision"] == 3  # C carries it on too
    assert f"projects/{VAULT}/annotations.sqlite" in bundle_members(dav)

    # A (vault bound) pulls revision 3: its stale derived vault index is cleared
    machine(tmp_path, monkeypatch, "A")
    stale = index_dir(open_project(VAULT).resolved.index_id)
    stale.mkdir(parents=True, exist_ok=True)
    (stale / "stale.marker").write_text("old")
    assert apply_cmd("pull")["_exit"] == 0
    assert not (stale / "stale.marker").exists()


# 2: links on pull and on push


def test_pull_refuses_links_in_restore_targets(dav, tmp_path, monkeypatch, user_gate):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    assert apply_cmd("push")["_exit"] == 0
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("precious")

    def prepare_b(kind):
        machine(tmp_path, monkeypatch, f"B-{kind}")
        remote_set(dav)
        state = project_state_dir(MANAGED)
        (state / "images").mkdir(parents=True)
        return state

    state = prepare_b("sub")
    (state / "images" / "sub").symlink_to(outside)
    for _ in range(2):  # the dry run is clean; the apply refuses
        body = apply_cmd("pull")
        assert body["error"]["code"] == "BACKUP_PATH_UNSAFE" and body["_exit"] == 5
    assert list(outside.iterdir()) == []
    assert not (state / "annotations.sqlite").exists()
    assert not (data_home() / "backups").exists()

    state = prepare_b("images")
    (state / "images").rmdir()
    (state / "images").symlink_to(outside)
    assert apply_cmd("pull")["error"]["code"] == "BACKUP_PATH_UNSAFE"
    assert list(outside.iterdir()) == []

    state = prepare_b("leaf")
    (state / "images" / "fig.png").symlink_to(victim)
    assert apply_cmd("pull")["error"]["code"] == "BACKUP_PATH_UNSAFE"
    assert victim.read_text() == "precious" and list(outside.iterdir()) == []


def test_push_refuses_a_linked_store(dav, tmp_path, monkeypatch, user_gate):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    state, _ = build_managed()
    elsewhere = tmp_path / "elsewhere.sqlite"
    (state / "decisions.sqlite").rename(elsewhere)
    (state / "decisions.sqlite").symlink_to(elsewhere)
    for args in (("backup", "status"), ("backup", "push")):
        body = run(*args)
        assert body["error"]["code"] == "BACKUP_PATH_UNSAFE" and body["_exit"] == 5
    assert apply_cmd("push")["error"]["code"] == "BACKUP_PATH_UNSAFE"
    assert not dav.names("manifest.json")


# 3: pull TOCTOU and lock retention


def test_pull_rechecks_dirty_under_the_locks_and_keeps_them_through_rollback(
    dav, tmp_path, monkeypatch, user_gate
):
    from expnote.research import backup

    two_machines(dav, tmp_path, monkeypatch)
    advance_from_a(tmp_path, monkeypatch)
    machine(tmp_path, monkeypatch, "B")
    state = project_state_dir(MANAGED)
    wdir = data_home() / "workspaces" / "ws1"
    lock = wdir / ".two_store.lock"
    lock.touch()
    registry_file = config_home() / "projects.toml"
    registry_before = registry_file.read_bytes()
    extract = backup.safe_extract

    def edit_while_downloading(*args, **kwargs):
        sizes = extract(*args, **kwargs)  # the bundle is down; now B is edited
        (state / "revisions" / "REV-1.md").write_text("edited in the download window")
        return sizes

    monkeypatch.setattr(backup, "safe_extract", edit_while_downloading)
    body = apply_cmd("pull")
    assert body["error"]["code"] == "SYNC_LOCAL_DIRTY" and body["_exit"] == 5
    assert (
        state / "revisions" / "REV-1.md"
    ).read_text() == "edited in the download window"
    assert registry_file.read_bytes() == registry_before
    assert not (data_home() / "backups").exists()
    monkeypatch.setattr(backup, "safe_extract", extract)

    # a failing swap rolls back while every writer lock is still held
    db_before = hashlib.sha256((wdir / "expnote.sqlite").read_bytes()).hexdigest()
    held = []
    rollback = backup.Swapper.rollback

    def probing_rollback(self):
        with open(lock, "a+") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.append(False)
            except OSError:
                held.append(True)
        rollback(self)

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(backup.Swapper, "rollback", probing_rollback)
    monkeypatch.setattr(backup, "_merge_events", boom)
    failed = apply_cmd("pull", "--force")
    assert failed["error"]["code"] == "BACKUP_PULL_FAILED"
    assert held == [True]
    assert registry_file.read_bytes() == registry_before
    assert (
        hashlib.sha256((wdir / "expnote.sqlite").read_bytes()).hexdigest() == db_before
    )
    assert (
        state / "revisions" / "REV-1.md"
    ).read_text() == "edited in the download window"
    (folder,) = (data_home() / "backups").glob("pre-pull-*")
    assert (
        json.loads((folder / "swap-journal.json").read_text())["state"] == "rolled-back"
    )


# 4: prune


def pushes_with_distinct_figures(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    state, _ = build_managed()
    (state / "images" / "fig.png").write_bytes(PNG + b"one")
    shas = {"one": hashlib.sha256(PNG + b"one").hexdigest(),
            "shared": hashlib.sha256(PNG).hexdigest()}  # fmt: skip
    assert apply_cmd("push")["data"]["revision"] == 1  # figures: one, shared
    (state / "images" / "fig.png").write_bytes(PNG + b"two")
    shas["two"] = hashlib.sha256(PNG + b"two").hexdigest()
    assert apply_cmd("push")["data"]["revision"] == 2  # two, shared
    (state / "images" / "sub" / "dup.png").write_bytes(PNG + b"three")
    shas["three"] = hashlib.sha256(PNG + b"three").hexdigest()
    assert apply_cmd("push")["data"]["revision"] == 3  # two, three
    return shas


def test_prune_keeps_a_pack_while_one_of_its_files_is_needed(
    dav, tmp_path, monkeypatch, user_gate
):
    shas = pushes_with_distinct_figures(dav, tmp_path, monkeypatch)
    # packs: {one, shared}, {two}, {three}; `shared` is in revision 2, which stays
    done = apply_cmd("prune", "--keep", "2")
    assert done["_exit"] == 0 and done["data"]["deletedBlobs"] == []
    assert blob_shas(dav) == set(shas.values()) and len(dav.manifest()["packs"]) == 3
    # a pack that a broken-off push left is not in the manifest and goes as well
    dav.files[f"/dav/packs/{'a' * 64}.tar.gz"] = (b"left", '"x"')
    done = apply_cmd("prune", "--keep", "1")
    assert set(done["data"]["deletedBlobs"]) == {shas["one"], shas["shared"]}
    assert done["data"]["deletePacks"] == 2
    assert blob_shas(dav) == {shas["two"], shas["three"]}
    assert len(dav.manifest()["packs"]) == len(dav.names("packs/")) == 2
    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    assert apply_cmd("pull")["_exit"] == 0


def test_prune_keeps_every_retained_snapshots_figures(
    dav, tmp_path, monkeypatch, user_gate
):
    shas = pushes_with_distinct_figures(dav, tmp_path, monkeypatch)
    to_loose(dav)
    assert blob_shas(dav) == set(shas.values())
    dry = run("backup", "prune", "--keep", "2")
    assert dry["_exit"] == 4 and dry["data"]["deleteBlobs"] == 1
    assert dry["data"]["deletedBlobs"] == [] and dry["data"]["deletedSnapshots"] == []
    done = apply_cmd("prune", "--keep", "2")
    assert done["_exit"] == 0 and done["data"]["deletedBlobs"] == [shas["one"]]
    # `shared` is only in revision 2 (retained, not the head): it must survive
    assert blob_shas(dav) == {shas["shared"], shas["two"], shas["three"]}
    assert [s["revision"] for s in ok("backup", "list")["snapshots"]] == [3, 2]


def test_prune_refuses_when_a_retained_snapshot_is_unverifiable(
    dav, tmp_path, monkeypatch, user_gate
):
    pushes_with_distinct_figures(dav, tmp_path, monkeypatch)
    before = dict(dav.files)
    rev2 = "/dav/" + next(
        e["bundlePath"] for e in dav.manifest()["history"] if e["revision"] == 2
    )
    dav.flags.add(f"corrupt:{rev2}")
    body = apply_cmd("prune", "--keep", "2")
    assert body["error"]["code"] == "BACKUP_CORRUPT" and body["_exit"] == 5
    dav.flags.clear()
    del dav.files[rev2]  # the retained bundle is gone
    assert apply_cmd("prune", "--keep", "2")["error"]["code"] == "BACKUP_CORRUPT"
    dav.files[rev2] = before[rev2]
    set_manifest(dav, lambda m: m["history"][1].pop("bundleSha256"))
    broken = dict(dav.files)
    for args in (("backup", "prune", "--keep", "2"), ("backup", "status")):
        assert run(*args)["error"]["code"] == "BACKUP_CORRUPT"
    assert apply_cmd("prune", "--keep", "2")["error"]["code"] == "BACKUP_CORRUPT"
    assert dict(dav.files) == broken  # nothing was deleted along the way
    assert dav.names("packs/") == sorted(n for n in before if "/packs/" in n)


def test_prune_skips_blob_deletion_when_the_manifest_moved(
    dav, tmp_path, monkeypatch, user_gate
):
    from expnote.research import backup

    shas = pushes_with_distinct_figures(dav, tmp_path, monkeypatch)
    fetch = backup.fetch_manifest
    calls = []

    def moved(client):
        calls.append(1)
        manifest, etag = fetch(client)
        return (manifest, '"another-push"') if len(calls) >= 2 else (manifest, etag)

    monkeypatch.setattr(backup, "fetch_manifest", moved)
    body = apply_cmd("prune", "--keep", "1")
    assert body["_exit"] == 0
    assert [w["code"] for w in body["warnings"] if w["code"] == "PRUNE_BLOBS_SKIPPED"]
    assert len(dav.names("snapshots/")) == 1
    assert blob_shas(dav) == set(shas.values())  # no figure was deleted


# 15: empty remote prune


def test_prune_on_an_empty_remote_renders_and_is_consistent(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    dry = run("backup", "prune", "--keep", "1")
    assert dry["_exit"] == 4 and dry["data"]["dryRun"] is True
    for key in ("retained", "deletedSnapshots", "deletedBlobs", "deleteSnapshots"):
        assert dry["data"][key] == []
    human = cli("backup", "prune", "--keep", "1")
    assert human.exit_code == 4 and "Traceback" not in human.output
    assert "KeyError" not in human.output and "dry-run" in human.output
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)
    applied = run("backup", "prune", "--keep", "1", "--apply", input="prune\n")
    assert applied["_exit"] == 0 and applied["data"]["dryRun"] is False
    assert applied["data"]["retained"] == [] and applied["data"]["deletedBlobs"] == []
    human = cli("backup", "prune", "--keep", "1", "--apply", input="prune\n")
    assert human.exit_code == 0 and "KeyError" not in human.output


# 5: writer detection


def test_foreground_web_and_open_transactions_block_pull_and_recovery_blocks_push(
    dav, tmp_path, monkeypatch, user_gate
):
    import uvicorn

    from expnote import cli as cli_mod
    from expnote.research import backup
    from expnote.research.errors import ResearchError

    two_machines(dav, tmp_path, monkeypatch)
    seen = {}

    def fake_run(app_obj, **kwargs):  # stands in for the foreground server
        try:
            with backup.hold_no_writers():
                seen["blocked"] = None
        except ResearchError as error:
            seen["blocked"] = error.code

    monkeypatch.setattr(uvicorn, "run", fake_run)
    result = cli("web", "--workspace", "ws1", "--no-open", "--port", "8791")
    assert result.exit_code == 0, result.output
    assert seen["blocked"] == "SYNC_SERVER_RUNNING"
    with backup.hold_no_writers():  # released once the server stopped
        pass
    first, second = cli_mod._hold_web_lock(), cli_mod._hold_web_lock()  # coexist
    assert run("backup", "pull")["error"]["code"] == "SYNC_SERVER_RUNNING"
    first.close()
    assert run("backup", "pull")["error"]["code"] == "SYNC_SERVER_RUNNING"
    second.close()
    assert run("backup", "pull")["_exit"] == 4

    # a writer in the middle of a transaction
    wdir = data_home() / "workspaces" / "ws1"
    conn = sqlite3.connect(wdir / "expnote.sqlite", isolation_level=None)
    conn.execute("BEGIN IMMEDIATE")
    try:
        assert apply_cmd("pull")["error"]["code"] == "SYNC_SERVER_RUNNING"
    finally:
        conn.execute("ROLLBACK")
        conn.close()
    assert not (data_home() / "backups").exists()

    # an interrupted two-store commit refuses push (project and workspace)
    machine(tmp_path, monkeypatch, "A")
    for marker in (
        data_home() / "workspaces" / "ws1" / ".two_store_pending.json",
        project_state_dir(MANAGED) / ".two_store_pending.json",
    ):
        marker.write_text("{}")
        for args in (("backup", "push"), ("backup", "status")):
            body = run(*args)
            assert body["error"]["code"] == "STORE_RECOVERY_PENDING", marker
        assert apply_cmd("push")["error"]["code"] == "STORE_RECOVERY_PENDING"
        marker.unlink()


# 6: credentials in diagnostics


def test_urls_and_server_text_never_leak_credentials(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "A")
    for url in (
        "https://user\uff1apw-secret@h.example/x/",
        "https://user:pw-secret@h.example/x/",
        "https://h.example/x/ pw-secret",
        "https://h.example/\x07pw-secret/",
        "https://[pw-secret/",
    ):
        for args in (("--json",), ()):
            result = cli("backup", "remote", "set", url, *args)
            assert result.exit_code == 2, result.output
            assert "pw-secret" not in result.output
    remote_set(dav)
    token = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
    dav.flags.add("reflect_auth")  # the server echoes the credentials back
    outputs = [
        cli("backup", "remote", "test", "--json").output,
        cli("backup", "remote", "test").output,
        cli("backup", "doctor", "--json").output,
        cli("backup", "doctor").output,
    ]
    for text in outputs:
        assert PASSWORD not in text and token not in text, text
    events = (data_home() / "research" / "events.jsonl").read_text()
    assert PASSWORD not in events and token not in events


# 7: streaming caps, retry reset, XML


def test_download_caps_retry_reset_and_encoding_independent_xml_screen(
    dav, tmp_path, monkeypatch
):
    machine(tmp_path, monkeypatch, "A")
    config = webdav.save_config(url=dav.url, username=USER, allow_insecure_http=True)
    client = webdav.WebDavClient(
        config, webdav.resolve_credentials(config), retry_delay=0
    )
    client.put("big", b"x" * 100)
    for call in (
        lambda: client.get("big", max_bytes=10),
        lambda: client.get_to_file("big", tmp_path / "capped", max_bytes=10),
    ):
        with pytest.raises(webdav.WebDavError) as caught:
            call()
        assert caught.value.code == "WEBDAV_RESPONSE_TOO_LARGE"
    data = os.urandom(6000)
    client.put("blob", data)
    dav.flags.add("truncate:/dav/blob")  # the first answer breaks mid-body
    sha, size, _ = client.get_to_file("blob", tmp_path / "got")
    assert (sha, size) == (hashlib.sha256(data).hexdigest(), len(data))
    assert (tmp_path / "got").read_bytes() == data
    assert dav.count("GET", "/dav/blob") == 2

    doc = '<d:multistatus xmlns:d="DAV:"/>'
    bomb = '<!DOCTYPE x [<!ENTITY a "b">]>'
    for encoding, head in (
        ("utf-16", '<?xml version="1.0" encoding="utf-16"?>'),
        ("utf-16-le", '<?xml version="1.0" encoding="UTF-16LE"?>'),
        ("utf-16-be", '<?xml version="1.0" encoding="UTF-16BE"?>'),
        ("latin-1", '<?xml version="1.0" encoding="ISO-8859-1"?>'),
        ("utf-8", '<?xml version="1.0"?>'),
    ):
        dav.xml = (head + bomb + doc).encode(encoding)
        with pytest.raises(webdav.WebDavError) as caught:
            client.propfind("", "0")
        assert caught.value.code == "WEBDAV_XML_UNSAFE", encoding
    dav.xml = b"<not-xml"
    with pytest.raises(webdav.WebDavError) as caught:
        client.propfind("", "0")
    assert caught.value.code == "WEBDAV_XML_REFUSED"
    dav.xml = None
    assert client.propfind("", "0") is not None


# 8: exclusions on nested paths


def test_exclusions_apply_to_every_nested_path_and_figure(
    dav, tmp_path, monkeypatch, user_gate
):
    from expnote.research import backup

    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    state, wdir = build_managed()
    assets = wdir / "doc-assets" / "a"
    for rel in ("backup.toml", "ops/x.json", "foo-cache/y.json", "z.bak",
                "sub/z.pre-1.sqlite", "sub/web-servers.json", "sub/db-wal",
                "journal/j.json", "projects.toml"):  # fmt: skip
        (assets / rel).parent.mkdir(parents=True, exist_ok=True)
        (assets / rel).write_text("nope")
    images = state / "images"
    for rel in ("spill/p.png", "projects.toml", "a.png-wal", "journal/j.png",
                "ok-cache/z.png", "run-media.json", "sub/x.lock"):  # fmt: skip
        (images / rel).parent.mkdir(parents=True, exist_ok=True)
        (images / rel).write_bytes(PNG + rel.encode())
    assert apply_cmd("push")["_exit"] == 0
    members = bundle_members(dav)
    bad = re.compile(
        r"backup\.toml|/ops/|-cache/|\.bak|\.pre-|web-servers|-wal|/journal/|projects\.toml"
    )
    assert not [n for n in members if bad.search(n)], sorted(members)
    assert "workspaces/ws1/doc-assets/a/charts.json" in members
    index = json.loads(members[f"projects/{MANAGED}/image-index.json"])
    assert set(index) == {"fig.png", "sub/dup.png"}
    assert len(blob_shas(dav)) == 1
    assert not backup.allowed_member("workspaces/ws1/doc-assets/a/backup.toml")
    assert not backup.allowed_member("workspaces/ws1/doc-assets/ops/x.json")
    assert not backup.allowed_member("workspaces/ws1/doc-assets/a-cache/x.json")
    assert backup.allowed_member("workspaces/ws1/doc-assets/a/charts.json")
    assert not backup.safe_rel("spill/p.png") and backup.safe_rel("sub/p.png")

    good = bundle_members(dav)
    replace_bundle(dav, {**good, "workspaces/ws1/doc-assets/a/backup.toml": b"x"})
    refused_pull(dav, tmp_path, monkeypatch, "BACKUP_CORRUPT")
    sha = next(iter(index.values()))
    tampered = json.dumps({"spill/p.png": sha}).encode()
    replace_bundle(dav, {**good, f"projects/{MANAGED}/image-index.json": tampered})
    refused_pull(dav, tmp_path, monkeypatch, "BACKUP_CORRUPT")


# 9: fail-closed metadata


def test_pull_requires_a_valid_schema_version_in_every_store(
    dav, tmp_path, monkeypatch, user_gate
):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    assert apply_cmd("push")["_exit"] == 0
    good = bundle_members(dav)
    for arc, key in (
        (f"projects/{MANAGED}/annotations.sqlite", "schema_version"),
        (f"projects/{MANAGED}/decisions.sqlite", "schema"),
        (f"projects/{MANAGED}/todos.sqlite", "schema"),
        ("workspaces/ws1/expnote.sqlite", "schema_version"),
        ("workspaces/ws1/annotations.sqlite", "schema_version"),
    ):
        for value in (None, "0", "abc", "1.5", "-1", ""):
            path = _write(tmp_path, good[arc])
            with closing(sqlite3.connect(path)) as conn:
                if value is None:
                    conn.execute("DELETE FROM meta WHERE key=?", (key,))
                else:
                    conn.execute("UPDATE meta SET value=? WHERE key=?", (value, key))
                conn.commit()
            replace_bundle(dav, {**good, arc: path.read_bytes()})
            refused_pull(dav, tmp_path, monkeypatch, "BACKUP_CORRUPT")
        path = _write(tmp_path, good[arc])
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("UPDATE meta SET value='99' WHERE key=?", (key,))
            conn.commit()
        replace_bundle(dav, {**good, arc: path.read_bytes()})
        refused_pull(dav, tmp_path, monkeypatch, "BACKUP_SCHEMA_TOO_NEW")
    replace_bundle(dav, good)  # the untouched bundle still pulls
    machine(tmp_path, monkeypatch, "Z")
    remote_set(dav)
    assert apply_cmd("pull")["_exit"] == 0


def test_manifests_are_validated_fail_closed(dav, tmp_path, monkeypatch, user_gate):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    assert apply_cmd("push")["_exit"] == 0
    assert apply_cmd("push")["_exit"] == 0  # a history row exists
    pristine = dict(dav.files)
    manifest = dav.manifest()
    sha = manifest["bundleSha256"]
    mutations = [
        lambda m: m.update(schemaVersion="1"),
        lambda m: m.update(schemaVersion=True),
        lambda m: m.update(schemaVersion=0),
        lambda m: m.update(revision=True),
        lambda m: m.update(revision="2"),
        lambda m: m.update(revision=0),
        lambda m: m.update(assetsIncluded="yes"),
        lambda m: m.update(snapshotId="../x"),
        lambda m: m.update(snapshotId=7),
        lambda m: m.update(bundlePath="../evil.tar.gz"),
        lambda m: m.update(bundlePath="snapshots/../x.tar.gz"),
        lambda m: m.update(bundleSha256="xyz"),
        lambda m: m.update(deviceId=None),
        lambda m: m.update(blobs={"nothex": {"path": "blobs/no/nothex", "bytes": 1}}),
        lambda m: m.update(blobs={sha: {"path": "../x", "bytes": 1}}),
        lambda m: m.update(packs=[]),
        lambda m: m.update(packs={"nothex": {"bytes": 1, "blobs": {sha: 1}}}),
        lambda m: m.update(packs={sha: {"bytes": True, "blobs": {sha: 1}}}),
        lambda m: m.update(packs={sha: {"bytes": 1, "blobs": {}}}),
        lambda m: m.update(packs={sha: {"bytes": 1, "blobs": {"../x": 1}}}),
        lambda m: m.update(packs={}),  # the figures say they are in a pack
        lambda m: m.update(history="nope"),
        lambda m: m["history"][0].update(assetsIncluded=1),
        lambda m: m["history"][0].update(revision=m["revision"]),
        lambda m: m["history"].append("junk"),
    ]
    for mutate in mutations:
        dav.files.clear()
        dav.files.update(pristine)
        set_manifest(dav, mutate)
        body = run("backup", "status")
        assert body["error"]["code"] == "BACKUP_CORRUPT", body
    dav.files.clear()
    dav.files.update(pristine)
    set_manifest(dav, lambda m: m.update(schemaVersion=4))
    assert run("backup", "status")["error"]["code"] == "BACKUP_SCHEMA_TOO_NEW"
    dav.files.clear()
    dav.files.update(pristine)

    good = bundle_members(dav)
    portable = json.loads(good["projects-manifest.json"])
    project = portable["projects"][0]

    def bundle_with(mutate):
        meta = json.loads(json.dumps(portable))
        mutate(meta, meta["projects"][0])
        replace_bundle(
            dav, {**good, "projects-manifest.json": json.dumps(meta).encode()}
        )

    assert project["id"] == MANAGED
    for mutate in (
        lambda m, p: m.update(schemaVersion="1"),
        lambda m, p: m.update(schemaVersion=4),
        lambda m, p: m.update(projects="nope"),
        lambda m, p: p.update(id="../evil"),
        lambda m, p: p.update(id="a/b"),
        lambda m, p: p.update(id="a..b"),
        lambda m, p: p.update(id="a\\b"),
        lambda m, p: p.update(id="a\0b"),
        lambda m, p: p.update(layout="weird"),
        lambda m, p: p.update(carrier="x"),
        lambda m, p: p.pop("layout"),
        lambda m, p: p.update(workspaces=["../ws"]),
        lambda m, p: p.update(workspaces=["/abs"]),
        lambda m, p: p.update(workspaces=["a/b"]),
        lambda m, p: p.update(workspaces=["a\\b"]),
        lambda m, p: p.update(workspaces=["w" * 65]),
        lambda m, p: p.update(workspaces=["a..b"]),
        lambda m, p: p.update(workspaces="ws1"),
        lambda m, p: m["projects"].append(dict(p)),  # a repeated id
    ):
        bundle_with(mutate)
        refused_pull(dav, tmp_path, monkeypatch, "BACKUP_CORRUPT")


# 10: complete restore and a crash-safe swap


def test_pull_mirrors_deletions_with_unique_backups_and_a_journal(
    dav, tmp_path, monkeypatch, user_gate
):
    from expnote.research import backup
    from expnote.research.index import index_dir, index_path
    from expnote.research.registry import open_project

    two_machines(dav, tmp_path, monkeypatch)  # B has everything of revision 1
    machine(tmp_path, monkeypatch, "A")
    state = project_state_dir(MANAGED)
    wdir = data_home() / "workspaces" / "ws1"
    (state / "images" / "sub" / "dup.png").unlink()
    (state / "revisions" / "REV-1.md").unlink()
    for path in list(state.glob("decisions.sqlite*")) + list(
        state.glob("todos.sqlite*")
    ):
        path.unlink()
    (wdir / "doc-assets" / "a" / "charts.json").unlink()
    assert apply_cmd("push")["data"]["revision"] == 2
    published = bundle_members(dav)
    gone = (
        f"projects/{MANAGED}/decisions.sqlite", f"projects/{MANAGED}/todos.sqlite",
        f"projects/{MANAGED}/revisions/REV-1.md",
        "workspaces/ws1/doc-assets/a/charts.json",
    )  # fmt: skip
    assert not [a for a in gone if a in published]

    machine(tmp_path, monkeypatch, "B")
    state, wdir = project_state_dir(MANAGED), data_home() / "workspaces" / "ws1"
    assert (state / "decisions.sqlite").is_file()
    shutil_rmtree = __import__("shutil").rmtree
    folder = index_dir(open_project(MANAGED).resolved.index_id)
    shutil_rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    (folder / "stale.marker").write_text("old")
    pulled = apply_cmd("pull")
    assert pulled["_exit"] == 0, pulled
    for path in (state / "images" / "sub" / "dup.png", state / "revisions",
                 state / "decisions.sqlite", state / "todos.sqlite",
                 wdir / "doc-assets"):  # fmt: skip
        assert not path.exists(), path
    assert (state / "images" / "fig.png").is_file()
    backup_dir = Path(pulled["data"]["preBackup"])
    for rel in ("images/sub/dup.png", "revisions/REV-1.md", "decisions.sqlite"):
        assert (backup_dir / "data" / "research" / "projects" / MANAGED / rel).is_file()
    assert (
        backup_dir / "data" / "workspaces" / "ws1" / "doc-assets" / "a" / "charts.json"
    ).is_file()
    journal = json.loads((backup_dir / "swap-journal.json").read_text())
    assert journal["state"] == "committed" and journal["entries"]
    # the stale derived index was dropped and rebuilt for the unchanged project
    assert (
        not (folder / "stale.marker").exists()
        and index_path(open_project(MANAGED).resolved.index_id).is_file()
    )
    # what was deleted is not republished
    assert ok("backup", "status")["state"] == "in-sync"
    assert apply_cmd("push")["data"]["revision"] == 3
    assert not [a for a in gone if a in bundle_members(dav)]

    # two pulls in the same second get two different backup folders
    fixed = backup.datetime(2026, 1, 1, 12, 0, 0, tzinfo=backup.UTC)
    monkeypatch.setattr(backup, "_now", lambda: fixed)
    first = apply_cmd("pull", "--force")["data"]["preBackup"]
    second = apply_cmd("pull", "--force")["data"]["preBackup"]
    assert first and second and first != second
    assert Path(first).name.startswith("pre-pull-20260101T120000Z-")


def test_interrupted_swap_is_detected_and_rolled_back(tmp_path, monkeypatch):
    from expnote.research import backup

    machine(tmp_path, monkeypatch, "A")
    live = data_home() / "live"
    target, fresh = live / "a.txt", live / "b.txt"
    live.mkdir(parents=True)
    target.write_text("original")
    staged = tmp_path / "staged.txt"
    staged.write_text("new")
    swapper = backup.Swapper()
    swapper.begin([target, fresh])
    journal = json.loads((swapper.root / "swap-journal.json").read_text())
    assert journal["state"] == "in-progress"
    assert {e["dst"]: e["hadOriginal"] for e in journal["entries"]} == {
        str(target): True, str(fresh): False,
    }  # fmt: skip
    swapper.install(swapper.prepare(staged, target, data_home()), target, data_home())
    swapper.install(swapper.prepare(staged, fresh, data_home()), fresh, data_home())
    assert target.read_text() == "new" and fresh.exists()
    # ... the process dies here: nothing committed
    assert [w["code"] for w in backup.interrupted_swaps()] == ["SWAP_INTERRUPTED"]
    assert [w["code"] for w in backup.recover_interrupted_swaps()] == ["SWAP_RECOVERED"]
    assert target.read_text() == "original" and not fresh.exists()
    assert backup.interrupted_swaps() == []
    assert (
        json.loads((swapper.root / "swap-journal.json").read_text())["state"]
        == "recovered"
    )


# 11: blob dedup and MOVE


def test_pack_move_conflicts_and_damaged_packs_are_refused(
    dav, tmp_path, monkeypatch, user_gate
):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    dav.faults["MOVE"] = [409]  # the first MOVE is the pack: nothing is there
    body = apply_cmd("push")
    assert body["error"]["code"] == "WEBDAV_PRECONDITION_FAILED", body
    assert "/dav/manifest.json" not in dav.files and not dav.names("packs/")
    assert not dav.names("tmp/")  # the staged upload was cleaned up
    # broken off after the pack: the next push finds it and does not send it again
    dav.faults["PUT /dav/manifest.json"] = [403]
    assert apply_cmd("push")["ok"] is False
    (pack,) = dav.names("packs/")
    # not listed, so sent again: the refused MOVE (412, or 409 there) is no failure,
    # the pack is there and whole; what stops this push is the manifest once more
    for flags in (set(), {"nutstore"}):
        dav.flags = flags
        dav.faults["PROPFIND /dav/packs/"] = [404]
        dav.faults["PUT /dav/manifest.json"] = [403]
        sent = dav.count("PUT", "/dav/tmp/")
        body = apply_cmd("push")
        assert "PUT" in body["error"]["message"], body
        assert dav.count("PUT", "/dav/tmp/") == sent + 2
        assert dav.names("packs/") == [pack]
    dav.flags = set()
    sent = dav.count("PUT", "/dav/tmp/")
    assert apply_cmd("push")["_exit"] == 0
    assert dav.count("PUT", "/dav/tmp/") == sent + 1  # only the bundle
    # a truncated pack is never trusted
    whole = dav.files[pack]
    dav.files[pack] = (whole[0][:10], whole[1])
    body = apply_cmd("push")
    assert body["error"]["code"] == "BACKUP_CORRUPT", body
    assert dav.manifest()["revision"] == 1 and not dav.names("tmp/")
    # one that is gone is sent again, and the push says so
    del dav.files[pack]
    body = apply_cmd("push")
    assert body["_exit"] == 0 and dav.names("packs/") == [pack]
    assert "BACKUP_PACK_LOST" in [w["code"] for w in body["warnings"]]


def test_a_remote_from_before_packs_is_read_and_moves_to_packs(
    dav, tmp_path, monkeypatch, user_gate
):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    assert apply_cmd("push")["_exit"] == 0
    to_loose(dav)
    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    assert apply_cmd("pull")["_exit"] == 0
    image = project_state_dir(MANAGED) / "images" / "fig.png"
    assert image.read_bytes() == PNG
    assert apply_cmd("push")["_exit"] == 0
    assert len(dav.names("packs/")) == 1


def test_files_are_grouped_by_size_and_the_same_way_every_time(tmp_path, monkeypatch):
    from expnote.research import backup_packs

    monkeypatch.setattr(backup_packs, "PACK_BYTES", 10)
    sizes = {"a": 4, "b": 6, "c": 25, "d": 1, "e": 10}
    assert backup_packs.groups(sizes, sizes) == [["a", "b"], ["c"], ["d"], ["e"]]
    assert backup_packs.groups(reversed(sizes), sizes) == [
        ["a", "b"], ["c"], ["d"], ["e"],
    ]  # fmt: skip
    assert backup_packs.groups([], sizes) == []


def test_a_server_like_nutstore(dav, tmp_path, monkeypatch, user_gate):
    """Its other status codes are understood, and it is called rarely."""
    dav.flags.add("nutstore")
    machine(tmp_path, monkeypatch, "A")
    ok("backup", "remote", "set", dav.url, "--username", USER, "--prefix", "expnote",
       "--allow-insecure-http")  # fmt: skip
    doctor = ok("backup", "doctor")
    assert doctor["ok"] is True, doctor
    assert not [n for n in dav.files if "doctor" in n]
    state, _ = build_managed()
    for number in range(60):
        (state / "images" / f"n{number}.png").write_bytes(PNG + b"%d" % number)

    def requests(action):
        before = len(dav.log)
        body = action()
        assert body["_exit"] == 0, body
        return len(dav.log) - before

    assert requests(lambda: apply_cmd("push")) < 30
    assert requests(lambda: apply_cmd("push")) < 30
    machine(tmp_path, monkeypatch, "B")
    ok("backup", "remote", "set", dav.url, "--username", USER, "--prefix", "expnote",
       "--allow-insecure-http")  # fmt: skip
    assert requests(lambda: apply_cmd("pull")) < 30
    images = project_state_dir(MANAGED) / "images"
    assert (images / "n59.png").read_bytes() == PNG + b"59"
    assert requests(lambda: apply_cmd("prune", "--keep", "1")) < 30

    # B publishes; A, behind by then, is refused as on any server
    machine(tmp_path, monkeypatch, "B")
    (images / "n0.png").write_bytes(PNG + b"b")
    assert apply_cmd("push")["_exit"] == 0
    machine(tmp_path, monkeypatch, "A")
    assert run("backup", "status")["data"]["state"] in ("behind", "diverged")
    assert apply_cmd("push")["ok"] is False
    # out of requests: said plainly, worth trying again later
    dav.limit = len(dav.log) + 1
    error = run("backup", "list")["error"]
    assert error["code"] == "WEBDAV_BUSY" and error["retryable"] is True


def test_a_first_push_looks_again_before_it_writes(
    dav, tmp_path, monkeypatch, user_gate
):
    """A server that ignores `If-None-Match` would overwrite the other machine's."""
    from expnote.research import backup

    dav.flags.add("nutstore")
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    assert apply_cmd("push")["_exit"] == 0
    other = dav.files.pop("/dav/manifest.json")
    fetch, calls = backup.fetch_manifest, []

    def late(client):
        calls.append(1)
        if len(calls) == 2:  # published while this one was uploading
            dav.files["/dav/manifest.json"] = other
        return fetch(client)

    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    monkeypatch.setattr(backup, "fetch_manifest", late)
    assert apply_cmd("push")["error"]["code"] == "SYNC_REMOTE_CHANGED"
    assert dav.files["/dav/manifest.json"] == other


# 12: configuration


def test_config_rejects_nested_secrets_encoded_traversal_and_serializes_first_set(
    dav, tmp_path, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor

    machine(tmp_path, monkeypatch, "A")
    with ThreadPoolExecutor(8) as pool:
        configs = list(
            pool.map(
                lambda _: webdav.save_config(
                    url=dav.url, username=USER, allow_insecure_http=True
                ),
                range(8),
            )
        )
    assert len({c.device_id for c in configs}) == 1
    assert webdav.load_config().device_id == configs[0].device_id
    path = config_home() / "backup.toml"
    base = path.read_text()
    for extra in (
        '\n[remote.auth]\ntoken = "x"\n',
        '\n[remote.deep.er]\nPassword = "x"\n',
        '\n[extra]\nnested = { secret = "x" }\n',
        '\n[[more]]\npasswd = "x"\n',
    ):
        path.write_text(base + extra)
        assert run("backup", "remote", "show")["error"]["code"] == "CONFIG_INVALID"
    path.write_text(base)
    for url in (
        "https://dav.example.com/a/%2e%2e/",
        "https://dav.example.com/%2E/",
        "https://dav.example.com/a%2fb/",
        "https://dav.example.com/a%5Cb/",
    ):
        assert (
            run("backup", "remote", "set", url)["error"]["code"]
            == "BACKUP_CONFIG_INVALID"
        )
    for prefix in ("%2e%2e", "a%2Fb", "x/%5c/y"):
        body = run(
            "backup", "remote", "set", "https://dav.example.com/", "--prefix", prefix
        )
        assert body["error"]["code"] == "BACKUP_CONFIG_INVALID"


# 13: dry runs never open a store writable


def test_snapshots_never_fall_back_to_a_writable_connection(dav, tmp_path, monkeypatch):
    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    real = sqlite3.connect
    opened = []
    refuse = {"on": False}

    def spy(target, *args, **kwargs):
        text = str(target)
        if str(data_home()) in text:
            opened.append(text)
            if refuse["on"] and "annotations.sqlite" in text:
                raise sqlite3.OperationalError("unable to open database file")
        return real(target, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    assert ok("backup", "status")["state"] == "uninitialized"
    assert opened and all("mode=ro" in text for text in opened)
    opened.clear()
    refuse["on"] = True
    body = run("backup", "status")
    assert body["error"]["code"] == "BACKUP_CORRUPT" and body["_exit"] == 5
    assert opened and all("mode=ro" in text for text in opened)


# Final Codex re-check regressions


def test_recheck_manifest_history_and_project_validation_and_redaction(
    dav, tmp_path, monkeypatch, user_gate
):
    from expnote.research import backup, webdav

    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    ok("backup", "push", "--apply", input="push\n")

    # Leading/trailing control characters in URL are rejected before strip().
    with pytest.raises(ValueError):
        webdav.validate_url("\r\nhttps://dav.example.com/\n", allow_insecure_http=False)

    # Array-valued layout returns None instead of TypeError.
    assert backup._project_item({"id": "p1", "layout": ["managed"]}) is None

    # History revision >= head is rejected so prune can never drop head.
    mkey = "/dav/manifest.json"
    raw = json.loads(dav.files[mkey][0])
    etag = dav.files[mkey][1]
    bad_hist = dict(raw)
    bad_hist["history"] = [{**backup._history_entry(raw), "revision": 99}]
    dav.files[mkey] = (json.dumps(bad_hist).encode(), etag)
    assert run("backup", "prune", "--keep", "1")["error"]["code"] == "BACKUP_CORRUPT"

    # Unsafe workspace name in remote manifest is rejected.
    bad_ws = dict(raw)
    bad_ws["workspaces"] = ["../escape"]
    dav.files[mkey] = (json.dumps(bad_ws).encode(), etag)
    assert run("backup", "status")["error"]["code"] == "BACKUP_CORRUPT"

    # Server-reflected secret inside manifest hostname is redacted.
    secret_manifest = dict(raw)
    secret_manifest["hostname"] = f"leak-{PASSWORD}"
    dav.files[mkey] = (json.dumps(secret_manifest).encode(), etag)
    st = ok("backup", "status")
    assert PASSWORD not in json.dumps(st)


def test_recheck_journal_bounds_upload_caps_and_dirty_recovery(
    dav, tmp_path, monkeypatch, user_gate
):
    from expnote.research import backup, webdav

    machine(tmp_path, monkeypatch, "A")
    remote_set(dav)
    build_managed()
    ok("backup", "push", "--apply", input="push\n")

    # Push refuses a bundle larger than MAX_BUNDLE_BYTES so it never publishes
    # an unrestorable snapshot.
    with monkeypatch.context() as mp:
        mp.setattr(webdav, "MAX_BUNDLE_BYTES", 10)
        too_big = run("backup", "push", "--apply", "--force", input="push\n")
        assert too_big["error"]["code"] == "BACKUP_TOO_LARGE"

    # Recovery refuses a swap journal pointing outside managed roots.
    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    outside = tmp_path / "outside-victim.txt"
    outside.write_text("keep me", encoding="utf-8")
    folder = data_home() / "backups" / "pre-pull-20260101T000000Z-deadbeef"
    folder.mkdir(parents=True)
    (folder / "swap-journal.json").write_text(
        json.dumps(
            {
                "kind": "expnote-pull-swap",
                "state": "in-progress",
                "entries": [
                    {
                        "dst": str(outside),
                        "aside": str(folder / "data" / "x"),
                        "hadOriginal": False,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    bad_rec = run("backup", "pull", "--apply", input="pull\n")
    assert bad_rec["error"]["code"] == "BACKUP_CORRUPT"
    assert outside.read_text(encoding="utf-8") == "keep me"
    shutil.rmtree(folder)

    # First-time pull rollback removes newly created projects.toml when swap fails.
    assert not (config_home() / "projects.toml").exists()
    orig_merge = backup._merge_events

    def boom(*_args, **_kwargs):
        raise OSError("simulated crash")

    monkeypatch.setattr(backup, "_merge_events", boom)
    failed = run("backup", "pull", "--apply", input="pull\n")
    assert failed["_exit"] != 0
    assert not (config_home() / "projects.toml").exists()
    monkeypatch.setattr(backup, "_merge_events", orig_merge)

    # Clean pull works after fixing crash, and an interrupted swap that made
    # local state look dirty still recovers before the dirty check!
    ok("backup", "pull", "--apply", input="pull\n")
    target_db = data_home() / "research" / "projects" / "mockman" / "events.jsonl"
    orig_bytes = target_db.read_bytes()
    jdir = data_home() / "backups" / "pre-pull-20260101T000001Z-cafebabe"
    aside = jdir / "data" / "research" / "projects" / "mockman" / "events.jsonl"
    aside.parent.mkdir(parents=True)
    aside.write_bytes(orig_bytes)
    target_db.write_bytes(orig_bytes + b'{"id":"dirty"}\n')
    (jdir / "swap-journal.json").write_text(
        json.dumps(
            {
                "kind": "expnote-pull-swap",
                "state": "in-progress",
                "entries": [
                    {
                        "dst": str(target_db),
                        "aside": str(aside),
                        "hadOriginal": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    recovered = run("backup", "pull", "--apply", input="pull\n")
    assert recovered["_exit"] == 0, recovered
    assert any(w["code"] == "SWAP_RECOVERED" for w in recovered.get("warnings", []))
