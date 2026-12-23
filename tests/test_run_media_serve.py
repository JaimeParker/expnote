"""`/api/runs/{run}/artifacts/{id}/file`: confinement, MIME, headers, Range
(contract 6.2 - 6.4)."""

from __future__ import annotations

import json
import os

import pytest

from expnote.research import app_shell
from tests.test_run_media_support import (
    BLOB,
    NOT_FOUND_BODY,
    PNG,
    cli,
    file_url,
    make_workspace,
)


@pytest.fixture
def ws(tmp_path):
    return make_workspace(tmp_path)


@pytest.fixture
def client(ws):
    return ws.client()


def assert_not_found(response, case=None):
    assert response.status_code == 404, case
    assert response.json() == NOT_FOUND_BODY, case


# --- happy paths ----------------------------------------------------------


def test_serves_a_relative_uri_against_the_workspace_root(ws, client):
    (ws.root / "figs").mkdir()
    (ws.root / "figs" / "a.png").write_bytes(PNG)
    ws.add_artifact("art-1", "figs/a.png", kind="image")
    response = client.get(file_url("run-a", "art-1"))
    assert response.status_code == 200
    assert response.content == PNG
    assert response.headers["content-type"] == "image/png"


def test_serves_an_absolute_path_and_a_file_uri_inside_the_workspace_dir(ws, client):
    (ws.state / "plots").mkdir()
    target = ws.state / "plots" / "p.jpeg"
    target.write_bytes(PNG)
    ws.add_artifact("abs", str(target))
    ws.add_artifact("uri", target.as_uri())
    ws.add_artifact("local", "file://localhost" + str(target))
    for artifact_id in ("abs", "uri", "local"):
        response = client.get(file_url("run-a", artifact_id))
        assert response.status_code == 200, artifact_id
        assert response.headers["content-type"] == "image/jpeg"


def test_serves_a_percent_encoded_file_uri(ws, client):
    target = ws.root / "my clip.mp4"
    target.write_bytes(BLOB)
    ws.add_artifact("enc", target.as_uri())
    assert "%20" in target.as_uri()
    assert client.get(file_url("run-a", "enc")).content == BLOB


MIME = {
    "a.png": "image/png",
    "a.jpg": "image/jpeg",
    "a.jpeg": "image/jpeg",
    "a.webp": "image/webp",
    "a.gif": "image/gif",
    "a.svg": "image/svg+xml",
    "a.mp4": "video/mp4",
    "a.m4v": "video/mp4",
    "a.webm": "video/webm",
    "a.mov": "video/quicktime",
    "a.ogv": "video/ogg",
    "a.pdf": "application/pdf",
    "UPPER.PNG": "image/png",
}


def test_mime_comes_from_the_extension_table(ws, client):
    for index, (name, mime) in enumerate(sorted(MIME.items())):
        (ws.root / name).write_bytes(b"content")
        ws.add_artifact(f"art-{index}", name)
        response = client.get(file_url("run-a", f"art-{index}"))
        assert response.status_code == 200, name
        assert response.headers["content-type"] == mime, name


def test_mime_never_comes_from_the_file_content(ws, client):
    (ws.root / "html-in-png.png").write_bytes(b"<html><script>x</script></html>")
    ws.add_artifact("art", "html-in-png.png")
    assert client.get(file_url("run-a", "art")).headers["content-type"] == "image/png"


def test_directory_artifact_serves_a_file_inside_by_path(ws, client):
    frames = ws.root / "frames" / "sub"
    frames.mkdir(parents=True)
    (frames / "f0.png").write_bytes(PNG)
    ws.add_artifact("dir", "frames", kind="video")
    response = client.get(file_url("run-a", "dir"), params={"path": "sub/f0.png"})
    assert response.status_code == 200
    assert response.content == PNG
    assert_not_found(client.get(file_url("run-a", "dir")))  # a directory itself


def test_user_level_root_allows_a_file_outside_the_workspace(ws, client, monkeypatch):
    from expnote.run_media import roots

    (ws.outside / "ext").mkdir()
    (ws.outside / "ext" / "v.mp4").write_bytes(BLOB)
    ws.add_artifact("ext", str(ws.outside / "ext" / "v.mp4"))
    assert_not_found(client.get(file_url("run-a", "ext")))
    roots.add_root(str(ws.outside / "ext"))
    assert client.get(file_url("run-a", "ext")).content == BLOB


# --- confinement: every rule of 6.3 has a negative test -------------------


def test_run_is_unknown(ws, client):
    (ws.root / "a.png").write_bytes(PNG)
    ws.add_artifact("art", "a.png")
    assert_not_found(client.get(file_url("no-such-run", "art")))


def test_run_is_soft_deleted(ws, client):
    (ws.root / "a.png").write_bytes(PNG)
    ws.add_artifact("art", "a.png")
    assert client.get(file_url("run-a", "art")).status_code == 200
    ws.delete_run("run-a")
    assert_not_found(client.get(file_url("run-a", "art")))


def test_artifact_is_soft_deleted(ws, client):
    (ws.root / "a.png").write_bytes(PNG)
    ws.add_artifact("art", "a.png", deleted=True)
    assert_not_found(client.get(file_url("run-a", "art")))


def test_artifact_belongs_to_another_run(ws, client):
    (ws.root / "a.png").write_bytes(PNG)
    ws.add_artifact("art", "a.png", run_id="run-b")
    assert_not_found(client.get(file_url("run-a", "art")))
    assert client.get(file_url("run-b", "art")).status_code == 200


def test_unknown_artifact(ws, client):
    assert_not_found(client.get(file_url("run-a", "missing")))


@pytest.mark.parametrize(
    "uri",
    [
        "http://example.com/a.png",
        "https://example.com/a.png",
        "ftp://example.com/a.png",
        "s3://bucket/a.png",
        "data:image/png;base64,AAAA",
        "file://remote-host/etc/a.png",
        "C:\\data\\a.png",
        "c:/data/a.png",
        "",
    ],
)
def test_non_local_uri_is_not_served(ws, client, uri):
    ws.add_artifact("art", uri)
    assert_not_found(client.get(file_url("run-a", "art")))


def test_relative_uri_with_dotdot_escaping_the_roots(ws, client):
    (ws.outside / "secret.png").write_bytes(PNG)
    ws.add_artifact("art", "../outside/secret.png")
    assert_not_found(client.get(file_url("run-a", "art")))


def test_absolute_path_outside_every_root(ws, client):
    (ws.outside / "secret.png").write_bytes(PNG)
    ws.add_artifact("abs", str(ws.outside / "secret.png"))
    ws.add_artifact("uri", (ws.outside / "secret.png").as_uri())
    assert_not_found(client.get(file_url("run-a", "abs")))
    assert_not_found(client.get(file_url("run-a", "uri")))


def test_sibling_directory_sharing_a_string_prefix_is_not_inside(ws, client):
    sibling = ws.base / "vault-extra"  # "<root>-extra" starts with "<root>"
    sibling.mkdir()
    (sibling / "a.png").write_bytes(PNG)
    ws.add_artifact("art", str(sibling / "a.png"))
    assert_not_found(client.get(file_url("run-a", "art")))


def test_symlink_pointing_out_of_the_roots(ws, client):
    (ws.outside / "secret.png").write_bytes(PNG)
    (ws.root / "link.png").symlink_to(ws.outside / "secret.png")
    ws.add_artifact("art", "link.png")
    assert_not_found(client.get(file_url("run-a", "art")))


def test_symlinked_directory_pointing_out_of_the_roots(ws, client):
    (ws.outside / "secret.png").write_bytes(PNG)
    (ws.root / "linkdir").symlink_to(ws.outside, target_is_directory=True)
    ws.add_artifact("art", "linkdir/secret.png")
    ws.add_artifact("dir", "linkdir")
    assert_not_found(client.get(file_url("run-a", "art")))
    assert_not_found(
        client.get(file_url("run-a", "dir"), params={"path": "secret.png"})
    )


def test_symlink_that_stays_inside_the_roots_is_served(ws, client):
    (ws.root / "real.png").write_bytes(PNG)
    (ws.root / "link.png").symlink_to(ws.root / "real.png")
    ws.add_artifact("art", "link.png")
    assert client.get(file_url("run-a", "art")).content == PNG


OUTSIDE_ALLOWLIST = [
    "a.csv",
    "a.json",
    "a.jsonl",
    "a.yaml",
    "a.bag",
    "a.mcap",
    "a.h5",
    "a.log",
    "a.txt",
    "a.html",
    "a",
]


def test_extension_outside_the_allowlist(ws, client):
    for index, name in enumerate(OUTSIDE_ALLOWLIST):
        (ws.root / name).write_bytes(b"data")
        ws.add_artifact(f"art-{index}", name)
        assert_not_found(client.get(file_url("run-a", f"art-{index}")), name)


def test_missing_file_is_not_found(ws, client):
    ws.add_artifact("art", "nothing.png")
    assert_not_found(client.get(file_url("run-a", "art")))


def test_path_param_on_a_plain_file_artifact(ws, client):
    (ws.root / "a.png").write_bytes(PNG)
    ws.add_artifact("art", "a.png")
    assert_not_found(client.get(file_url("run-a", "art"), params={"path": "a.png"}))
    assert_not_found(client.get(file_url("run-a", "art"), params={"path": ""}))


@pytest.mark.parametrize(
    "rel",
    [
        "../secret.png",
        "sub/../../secret.png",
        "..\\secret.png",
        "sub/..",
        "/etc/passwd.png",
        "\\secret.png",
        "C:/secret.png",
        "c:secret.png",
        "a\x00.png",
        "",
    ],
)
def test_directory_path_param_cannot_escape(ws, client, rel):
    (ws.root / "frames" / "sub").mkdir(parents=True)
    (ws.root / "frames" / "ok.png").write_bytes(PNG)
    (ws.root / "secret.png").write_bytes(PNG)  # inside the root, outside the dir
    (ws.outside / "secret.png").write_bytes(PNG)
    ws.add_artifact("dir", "frames")
    assert_not_found(client.get(file_url("run-a", "dir"), params={"path": rel}))
    # control: a clean relative path works
    assert (
        client.get(file_url("run-a", "dir"), params={"path": "ok.png"}).status_code
        == 200
    )


def test_directory_path_param_symlink_cannot_leave_the_directory(ws, client):
    (ws.root / "frames").mkdir()
    (ws.root / "elsewhere.png").write_bytes(PNG)  # allowed root, other directory
    (ws.root / "frames" / "link.png").symlink_to(ws.root / "elsewhere.png")
    ws.add_artifact("dir", "frames")
    assert_not_found(client.get(file_url("run-a", "dir"), params={"path": "link.png"}))


def test_config_home_is_never_servable(ws, tmp_path, monkeypatch):
    home = ws.root / "cfg"
    monkeypatch.setenv("EXPNOTE_CONFIG_HOME", str(home))
    config = home / "expnote"
    config.mkdir(parents=True)
    (config / "stolen.png").write_bytes(PNG)
    (ws.root / "fine.png").write_bytes(PNG)
    ws.add_artifact("bad", "cfg/expnote/stolen.png")
    ws.add_artifact("ok", "fine.png")
    client = ws.client()
    assert_not_found(client.get(file_url("run-a", "bad")))
    assert client.get(file_url("run-a", "ok")).status_code == 200


def test_bad_workspace_key_is_the_same_404(ws, client):
    (ws.root / "a.png").write_bytes(PNG)
    ws.add_artifact("art", "a.png")
    assert_not_found(client.get(file_url("run-a", "art"), params={"ws": "nope"}))


def test_404_message_never_contains_a_path(ws, client):
    (ws.outside / "secret.png").write_bytes(PNG)
    ws.add_artifact("art", str(ws.outside / "secret.png"))
    body = client.get(file_url("run-a", "art")).text
    assert str(ws.outside) not in body and "secret" not in body


def test_all_failures_share_one_body(ws, client):
    (ws.outside / "s.png").write_bytes(PNG)
    ws.add_artifact("outside", str(ws.outside / "s.png"))
    ws.add_artifact("remote", "http://example.com/a.png")
    ws.add_artifact("gone", "gone.png")
    bodies = {
        client.get(file_url("run-a", "outside")).content,
        client.get(file_url("run-a", "remote")).content,
        client.get(file_url("run-a", "gone")).content,
        client.get(file_url("run-a", "unknown")).content,
        client.get(file_url("nope", "outside")).content,
    }
    assert len(bodies) == 1


# --- headers ----------------------------------------------------------------


def test_image_and_video_headers(ws, client):
    (ws.root / "a.png").write_bytes(PNG)
    (ws.root / "a.mp4").write_bytes(BLOB)
    ws.add_artifact("img", "a.png")
    ws.add_artifact("vid", "a.mp4")
    for artifact_id in ("img", "vid"):
        headers = client.get(file_url("run-a", artifact_id)).headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["content-security-policy"] == "default-src 'none'; sandbox"
        assert headers["content-disposition"] == "inline"
        assert headers["cross-origin-resource-policy"] == "same-origin"
        assert headers["cache-control"] == "private, no-cache"
        assert headers["accept-ranges"] == "bytes"
        assert headers["etag"].startswith('"')
        assert headers["last-modified"].endswith("GMT")


def test_pdf_headers_have_no_csp(ws, client):
    (ws.root / "a.pdf").write_bytes(b"%PDF-1.4 synthetic")
    ws.add_artifact("pdf", "a.pdf")
    headers = client.get(file_url("run-a", "pdf")).headers
    assert headers["content-type"] == "application/pdf"
    assert "content-security-policy" not in headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["content-disposition"] == "inline"
    assert headers["cross-origin-resource-policy"] == "same-origin"
    assert headers["cache-control"] == "private, no-cache"
    assert headers["accept-ranges"] == "bytes"
    assert "etag" in headers and "last-modified" in headers


def test_conditional_get_honoured(ws, client):
    (ws.root / "a.png").write_bytes(PNG)
    ws.add_artifact("art", "a.png")
    first = client.get(file_url("run-a", "art"))
    etag, modified = first.headers["etag"], first.headers["last-modified"]
    by_etag = client.get(file_url("run-a", "art"), headers={"If-None-Match": etag})
    assert by_etag.status_code == 304 and by_etag.content == b""
    assert by_etag.headers["etag"] == etag
    weak = client.get(
        file_url("run-a", "art"), headers={"If-None-Match": f'W/{etag}, "x"'}
    )
    assert weak.status_code == 304
    star = client.get(file_url("run-a", "art"), headers={"If-None-Match": "*"})
    assert star.status_code == 304
    other = client.get(file_url("run-a", "art"), headers={"If-None-Match": '"other"'})
    assert other.status_code == 200
    by_date = client.get(
        file_url("run-a", "art"), headers={"If-Modified-Since": modified}
    )
    assert by_date.status_code == 304
    old = client.get(
        file_url("run-a", "art"),
        headers={"If-Modified-Since": "Mon, 01 Jan 2001 00:00:00 GMT"},
    )
    assert old.status_code == 200
    bad = client.get(file_url("run-a", "art"), headers={"If-Modified-Since": "garbage"})
    assert bad.status_code == 200


def test_etag_changes_when_the_file_changes(ws, client):
    target = ws.root / "a.png"
    target.write_bytes(PNG)
    ws.add_artifact("art", "a.png")
    before = client.get(file_url("run-a", "art")).headers["etag"]
    target.write_bytes(PNG + b"more")
    os.utime(target, ns=(2_000_000_000_000_000_000, 2_000_000_000_000_000_000))
    after = client.get(file_url("run-a", "art")).headers["etag"]
    assert before != after


def test_head_returns_headers_without_a_body(ws, client):
    (ws.root / "a.mp4").write_bytes(BLOB)
    ws.add_artifact("art", "a.mp4")
    response = client.head(file_url("run-a", "art"))
    assert response.status_code == 200
    assert response.content == b""
    assert response.headers["content-length"] == str(len(BLOB))
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["accept-ranges"] == "bytes"
    ranged = client.head(file_url("run-a", "art"), headers={"Range": "bytes=0-9"})
    assert ranged.status_code == 206
    assert ranged.headers["content-range"] == f"bytes 0-9/{len(BLOB)}"
    assert ranged.headers["content-length"] == "10"
    assert_not_found(client.get(file_url("run-a", "none")))
    assert client.head(file_url("run-a", "none")).status_code == 404


# --- Range (6.4) -----------------------------------------------------------


@pytest.fixture
def video(ws, client):
    (ws.root / "v.mp4").write_bytes(BLOB)
    ws.add_artifact("vid", "v.mp4")
    return client, file_url("run-a", "vid")


def ranged(video, value, **extra):
    client, url = video
    return client.get(url, headers={"Range": value, **extra})


def test_range_closed(video):
    response = ranged(video, "bytes=10-19")
    assert response.status_code == 206
    assert response.content == BLOB[10:20]
    assert response.headers["content-range"] == "bytes 10-19/1024"
    assert response.headers["content-length"] == "10"
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert response.headers["etag"]


def test_artifact_bytes_are_never_gzipped(video):
    # A gzipped 206 would count Content-Range in the wrong bytes and lose its
    # Content-Length; the client asks for gzip as a browser does.
    for extra in ({}, {"Range": "bytes=10-19"}):
        client, url = video
        response = client.get(url, headers={"Accept-Encoding": "gzip", **extra})
        assert "content-encoding" not in response.headers
        assert response.headers["content-length"] == str(len(response.content))
        assert response.content == (BLOB[10:20] if extra else BLOB)


def test_range_open_ended(video):
    response = ranged(video, "bytes=1000-")
    assert response.status_code == 206
    assert response.content == BLOB[1000:]
    assert response.headers["content-range"] == "bytes 1000-1023/1024"


def test_range_suffix(video):
    response = ranged(video, "bytes=-24")
    assert response.status_code == 206
    assert response.content == BLOB[-24:]
    assert response.headers["content-range"] == "bytes 1000-1023/1024"


def test_range_suffix_longer_than_the_file_is_the_whole_file(video):
    response = ranged(video, "bytes=-99999")
    assert response.status_code == 206
    assert response.content == BLOB
    assert response.headers["content-range"] == "bytes 0-1023/1024"


def test_range_end_past_the_file_is_clamped(video):
    response = ranged(video, "bytes=1000-99999")
    assert response.status_code == 206
    assert response.content == BLOB[1000:]
    assert response.headers["content-range"] == "bytes 1000-1023/1024"


def test_range_first_byte_and_last_byte(video):
    assert ranged(video, "bytes=0-0").content == BLOB[:1]
    assert ranged(video, "bytes=1023-1023").content == BLOB[-1:]


@pytest.mark.parametrize("value", ["bytes=1024-", "bytes=5000-6000", "bytes=-0"])
def test_unsatisfiable_range_is_416(video, value):
    response = ranged(video, value)
    assert response.status_code == 416
    assert response.headers["content-range"] == "bytes */1024"


def test_empty_file_range_is_416(ws, client):
    (ws.root / "empty.mp4").write_bytes(b"")
    ws.add_artifact("e", "empty.mp4")
    assert client.get(file_url("run-a", "e")).status_code == 200
    response = client.get(file_url("run-a", "e"), headers={"Range": "bytes=0-"})
    assert response.status_code == 416
    assert response.headers["content-range"] == "bytes */0"


def test_multiple_ranges_are_ignored(video):
    response = ranged(video, "bytes=0-1,5-6")
    assert response.status_code == 200
    assert response.content == BLOB
    assert "content-range" not in response.headers


@pytest.mark.parametrize(
    "value",
    ["bytes=abc", "bytes=5-2", "items=0-5", "bytes=", "bytes=-", "0-5", "bytes=a-b"],
)
def test_malformed_range_is_ignored(video, value):
    response = ranged(video, value)
    assert response.status_code == 200
    assert response.content == BLOB


def test_if_range(video):
    client, url = video
    etag = client.get(url).headers["etag"]
    same = ranged(video, "bytes=0-9", **{"If-Range": etag})
    assert same.status_code == 206
    stale = ranged(video, "bytes=0-9", **{"If-Range": '"other"'})
    assert stale.status_code == 200 and stale.content == BLOB
    weak = ranged(video, "bytes=0-9", **{"If-Range": f"W/{etag}"})
    assert weak.status_code == 200
    modified = client.get(url).headers["last-modified"]
    by_date = ranged(video, "bytes=0-9", **{"If-Range": modified})
    assert by_date.status_code == 206


def test_range_on_a_pdf(ws, client):
    (ws.root / "a.pdf").write_bytes(b"%PDF-" + bytes(100))
    ws.add_artifact("pdf", "a.pdf")
    response = client.get(file_url("run-a", "pdf"), headers={"Range": "bytes=0-4"})
    assert response.status_code == 206
    assert response.content == b"%PDF-"


def test_range_does_not_bypass_confinement(ws, client):
    (ws.outside / "s.mp4").write_bytes(BLOB)
    ws.add_artifact("art", str(ws.outside / "s.mp4"))
    response = client.get(file_url("run-a", "art"), headers={"Range": "bytes=0-9"})
    assert_not_found(response)


def test_large_file_streams_in_chunks(ws, client):
    data = os.urandom(300_000)
    (ws.root / "big.mp4").write_bytes(data)
    ws.add_artifact("big", "big.mp4")
    assert client.get(file_url("run-a", "big")).content == data
    response = client.get(
        file_url("run-a", "big"), headers={"Range": "bytes=65530-200000"}
    )
    assert response.content == data[65530:200001]


# --- linked (read-only) workspaces -----------------------------------------


def test_linked_workspace_file_with_ws_key(ws, tmp_path, monkeypatch):
    other_root = tmp_path / "other"
    other_root.mkdir()
    other_state = other_root / ".expnote"
    other_args = ["--workspace-dir", str(other_state)]
    cli("init", *other_args, "--obsidian-root", str(other_root))
    cli("collection", "add", *other_args, "--collection-id", "m2", "--title", "M2")
    cli("topic", "add", "T2", *other_args, "--collection-id", "m2")
    cli(
        "run",
        "add",
        *other_args,
        "--collection-id",
        "m2",
        "--topic",
        "T2",
        "--run-id",
        "far-run",
        "--purpose",
        "p",
    )
    (other_root / "far.png").write_bytes(PNG)
    from expnote.db import now_iso, transaction

    with transaction(other_root, state_dir=other_state) as conn:
        conn.execute(
            "INSERT INTO artifacts(id, run_id, kind, uri, note, created_at) "
            "VALUES('far-art', 'far-run', 'image', 'far.png', '', ?)",
            (now_iso(),),
        )
    key = app_shell.workspace_key("other")
    from expnote.workspace import WorkspaceContext

    monkeypatch.setattr(
        app_shell,
        "linked_workspaces",
        lambda current: [app_shell.LinkedWorkspace(key, "other")],
    )
    monkeypatch.setattr(
        "expnote.workspace.resolve_workspace",
        lambda workspace=None, **_: WorkspaceContext(
            root=other_root,
            workspace_dir=other_state,
            obsidian_root=None,
            name=workspace,
        ),
    )
    client = ws.client()
    response = client.get(file_url("far-run", "far-art"), params={"ws": key})
    assert response.status_code == 200 and response.content == PNG
    # the linked artifact is not reachable without its key
    assert_not_found(client.get(file_url("far-run", "far-art")))
    # a path of the current workspace is not allowed through the linked one
    (ws.root / "mine.png").write_bytes(PNG)
    with transaction(other_root, state_dir=other_state) as conn:
        conn.execute(
            "INSERT INTO artifacts(id, run_id, kind, uri, note, created_at) "
            "VALUES('cross', 'far-run', 'image', ?, '', ?)",
            (str(ws.root / "mine.png"), now_iso()),
        )
    assert_not_found(client.get(file_url("far-run", "cross"), params={"ws": key}))


# --- the existing doc-asset route is unchanged -----------------------------


def test_doc_asset_route_is_unchanged(ws, client):
    args = ws.args
    cli(
        "doc",
        "add",
        *args,
        "--collection-id",
        "m",
        "--doc-id",
        "d1",
        "--title",
        "D",
        "--body",
        "x",
    )
    assets = ws.state / "doc-assets" / "d1"
    assets.mkdir(parents=True)
    (assets / "pic.png").write_bytes(PNG)
    (assets / "data.csv").write_text("a,b\n1,2\n")
    ok = client.get("/api/docs/d1/assets/pic.png")
    assert ok.status_code == 200
    assert ok.content == PNG
    assert ok.headers["content-type"] == "image/png"
    assert ok.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert ok.headers["x-content-type-options"] == "nosniff"
    assert "cross-origin-resource-policy" not in ok.headers
    assert "content-disposition" not in ok.headers
    assert client.get("/api/docs/d1/assets/data.csv").status_code == 404
    assert client.get("/api/docs/d1/assets/missing.png").status_code == 404
    assert client.get("/api/docs/d1/assets/../../../etc/passwd").status_code in (
        400,
        404,
    )
    assert json.loads(client.get("/api/docs/d1/assets/data.csv").text) == {
        "detail": "asset not found"
    }
