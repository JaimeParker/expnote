"""Streaming hash helper and `artifact verify` (contract 6.1)."""

from __future__ import annotations

import hashlib
import json

import pytest

from expnote.cli import app
from expnote.run_media import hashing
from tests.test_run_media_support import BLOB, PNG, cli, make_workspace, runner


@pytest.fixture
def ws(tmp_path):
    return make_workspace(tmp_path)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify(ws, *extra, run="run-a", ok=True):
    result = cli("artifact", "verify", run, "--json", *ws.args, *extra, ok=ok)
    return result, (json.loads(result.output) if ok else None)


def statuses(data):
    return {item["id"]: item["status"] for item in data}


def test_sha256_file_streams_and_reports_the_size(tmp_path):
    big = tmp_path / "big.bin"
    payload = bytes(range(256)) * 20_000  # 5 MB, several chunks
    big.write_bytes(payload)
    assert hashing.sha256_file(big) == (sha(payload), len(payload))
    empty = tmp_path / "empty"
    empty.write_bytes(b"")
    assert hashing.sha256_file(empty) == (sha(b""), 0)


def test_every_status(ws):
    (ws.root / "ok.mp4").write_bytes(BLOB)
    (ws.root / "same-size.png").write_bytes(PNG)
    (ws.root / "size.png").write_bytes(PNG + b"more")
    (ws.root / "plain.log").write_bytes(b"log")
    (ws.root / "dir").mkdir()
    ws.add_artifact("ok", "ok.mp4", sha256=sha(BLOB), size_bytes=len(BLOB))
    ws.add_artifact(
        "digest", "same-size.png", sha256=sha(b"other"), size_bytes=len(PNG)
    )
    ws.add_artifact("size", "size.png", sha256=sha(PNG), size_bytes=len(PNG))
    ws.add_artifact("nohash", "plain.log")
    ws.add_artifact("missing", "gone.mp4", sha256=sha(b"x"))
    ws.add_artifact("remote", "https://example.com/a.mp4", sha256=sha(b"x"))
    ws.add_artifact("scheme", "s3://bucket/a.mp4")
    ws.add_artifact("dir", "dir")
    result, data = verify(ws)
    assert statuses(data) == {
        "ok": "ok",
        "digest": "changed",
        "size": "changed",
        "nohash": "no-hash",
        "missing": "missing",
        "remote": "remote",
        "scheme": "unsupported",
        "dir": "unsupported",
    }
    reasons = {item["id"]: item.get("reason") for item in data}
    assert reasons["digest"] == "digest" and reasons["size"] == "size"
    assert reasons["ok"] is None


def test_size_only_record_detects_a_changed_size(ws):
    (ws.root / "a.log").write_bytes(b"12345")
    ws.add_artifact("same", "a.log", size_bytes=5)
    ws.add_artifact("diff", "a.log", size_bytes=6)
    _, data = verify(ws)
    assert statuses(data) == {"same": "no-hash", "diff": "changed"}


def test_file_uri_absolute_path_and_relative_path(ws):
    target = ws.root / "sub" / "a.mp4"
    target.parent.mkdir()
    target.write_bytes(BLOB)
    for aid, uri in (
        ("rel", "sub/a.mp4"),
        ("abs", str(target)),
        ("uri", target.as_uri()),
    ):
        ws.add_artifact(aid, uri, sha256=sha(BLOB))
    _, data = verify(ws)
    assert set(statuses(data).values()) == {"ok"}


def test_artifact_id_filter_and_unknown_ids(ws):
    (ws.root / "a.mp4").write_bytes(BLOB)
    ws.add_artifact("one", "a.mp4", sha256=sha(BLOB))
    ws.add_artifact("two", "a.mp4")
    _, data = verify(ws, "--artifact-id", "two")
    assert statuses(data) == {"two": "no-hash"}
    result, _ = verify(ws, "--artifact-id", "nope", ok=False)
    assert result.exit_code == 2
    result, _ = verify(ws, run="no-run", ok=False)
    assert result.exit_code == 2
    ws.add_artifact("other", "a.mp4", run_id="run-b")
    result, _ = verify(ws, "--artifact-id", "other", ok=False)  # another run's artifact
    assert result.exit_code == 2


def test_deleted_artifacts_are_not_verified(ws):
    ws.add_artifact("live", "a.mp4")
    ws.add_artifact("dead", "a.mp4", deleted=True)
    _, data = verify(ws)
    assert statuses(data) == {"live": "missing"}


def test_run_without_artifacts_is_an_empty_list(ws):
    _, data = verify(ws)
    assert data == []


def test_verify_is_read_only_and_deterministic(ws):
    (ws.root / "a.mp4").write_bytes(BLOB)
    ws.add_artifact("b", "a.mp4", sha256=sha(BLOB))
    ws.add_artifact("a", "a.mp4")
    before = (ws.state / "events.jsonl").read_text()
    first = cli("artifact", "verify", "run-a", "--json", *ws.args).output
    second = cli("artifact", "verify", "run-a", "--json", *ws.args).output
    assert first == second
    assert [item["id"] for item in json.loads(first)] == ["a", "b"]
    assert (ws.state / "events.jsonl").read_text() == before
    assert (ws.root / "a.mp4").read_bytes() == BLOB


def test_plain_output_lists_one_line_per_artifact(ws):
    (ws.root / "a.mp4").write_bytes(BLOB)
    ws.add_artifact("x", "a.mp4", sha256=sha(BLOB))
    result = runner.invoke(app, ["artifact", "verify", "run-a", *ws.args])
    assert result.exit_code == 0
    assert result.output.split() == ["x", "ok", "a.mp4"]


def test_artifact_verify_lives_next_to_the_existing_artifact_commands():
    result = runner.invoke(app, ["artifact", "--help"])
    for command in ("add", "list", "delete", "verify"):
        assert command in result.output
