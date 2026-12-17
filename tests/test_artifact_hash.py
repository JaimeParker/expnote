"""`artifact add --hash | --sha256 | --meta-json` (contract 6.1)."""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from test_run_templates_cli import cli, cli_json, events, make_workspace  # noqa: F401

from expnote.db import paths_for

DATA = b"synthetic clip bytes" * 1000
DIGEST = hashlib.sha256(DATA).hexdigest()


@pytest.fixture
def ws(tmp_path):
    state = make_workspace(tmp_path)
    cli("run", "add", "--workspace-dir", state, "--collection-id", "m", "--topic",
        "MockTopic", "--run-id", "run-a", "--purpose", "p")  # fmt: skip
    (tmp_path / "clip.mp4").write_bytes(DATA)
    return state


def add(state, *args, ok=True):
    return cli("artifact", "add", "run-a", *args, "--workspace-dir", state, ok=ok)


def listed(state):
    return cli_json("artifact", "list", "run-a", "--workspace-dir", state)


def test_hash_records_digest_and_size_without_copying(ws, tmp_path, monkeypatch):
    monkeypatch.chdir(
        tmp_path / ".."
    )  # relative uris resolve against the workspace root
    out = json.loads(add(ws, "clip.mp4", "--kind", "video", "--hash", "--json").stdout)
    assert out["sha256"] == DIGEST and out["size_bytes"] == len(DATA)
    assert set(out) == {"id", "kind", "run_id", "uri", "sha256", "size_bytes"}
    (row,) = listed(ws)
    assert (row["sha256"], row["size_bytes"], row["uri"]) == (
        DIGEST,
        len(DATA),
        "clip.mp4",
    )
    assert "metadata" not in row
    last = events(ws)[-1]
    assert last["type"] == "artifact.add" and last["payload"]["sha256"] == DIGEST
    assert last["payload"]["size_bytes"] == len(DATA)
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == ["clip.mp4"]


def test_hash_works_for_absolute_paths_and_file_uris(ws, tmp_path):
    path = tmp_path / "clip.mp4"
    add(ws, str(path), "--hash")
    add(ws, path.as_uri(), "--hash")
    assert {row["sha256"] for row in listed(ws)} == {DIGEST}


def test_hash_of_a_large_file_streams(ws, tmp_path):
    big = tmp_path / "big.bin"
    chunk = b"x" * (1 << 20)
    with big.open("wb") as handle:
        for _ in range(5):
            handle.write(chunk)
    out = json.loads(add(ws, "big.bin", "--hash", "--json").stdout)
    assert out["size_bytes"] == 5 << 20
    assert out["sha256"] == hashlib.sha256(chunk * 5).hexdigest()


def test_sha256_records_the_given_digest_only(ws):
    out = json.loads(add(ws, "remote.mp4", "--sha256", DIGEST.upper(), "--json").stdout)
    assert out["sha256"] == DIGEST and "size_bytes" not in out


@pytest.mark.parametrize(
    ("args", "needle"),
    [
        (["clip.mp4", "--hash", "--sha256", "a" * 64], "cannot be combined"),
        (["clip.mp4", "--sha256", "xyz"], "64 hexadecimal"),
        (["clip.mp4", "--sha256", "a" * 63], "64 hexadecimal"),
        (["missing.mp4", "--hash"], "existing local file"),
        (["https://x.example/a.mp4", "--hash"], "local file"),
        (["s3://bucket/a.mp4", "--hash"], "local file"),
        (["clip.mp4", "--meta-json", "[1]"], "JSON object"),
        (["clip.mp4", "--meta-json", "{"], "not valid JSON"),
    ],
)
def test_bad_options_exit_2_and_record_nothing(ws, args, needle):
    result = add(ws, *args, ok=False)
    assert result.exit_code == 2 and needle in result.output
    assert listed(ws) == []


def test_a_directory_cannot_be_hashed(ws, tmp_path):
    (tmp_path / "frames").mkdir()
    result = add(ws, "frames", "--hash", ok=False)
    assert result.exit_code == 2 and "existing local file" in result.output
    out = json.loads(add(ws, "frames", "--kind", "video", "--json").stdout)
    assert "sha256" not in out  # registering a directory without a hash is fine


def test_meta_json_is_saved_as_artifact_metadata(ws):
    meta = {"label": "front", "camera": "cam1", "t_start": 1.5, "nested": {"a": [1]}}
    out = json.loads(
        add(ws, "clip.mp4", "--meta-json", json.dumps(meta), "--json").stdout
    )
    assert out["metadata"] == meta and "sha256" not in out
    (row,) = listed(ws)
    assert row["metadata"] == meta
    assert events(ws)[-1]["payload"]["metadata"] == meta
    conn = sqlite3.connect(paths_for(ws.parent, ws).db_path)
    (stored,) = conn.execute("SELECT metadata_json FROM artifacts").fetchone()
    conn.close()
    assert stored == json.dumps(meta, sort_keys=True, ensure_ascii=False)


def test_empty_meta_json_stays_out_of_the_output(ws):
    out = json.loads(add(ws, "clip.mp4", "--meta-json", "{}", "--json").stdout)
    assert set(out) == {"id", "kind", "run_id", "uri"}


def test_plain_add_is_unchanged(ws):
    out = json.loads(add(ws, "clip.mp4", "--kind", "video", "--json").stdout)
    assert set(out) == {"id", "kind", "run_id", "uri"}
    assert set(listed(ws)[0]) == {
        "created_at", "deleted_at", "id", "kind", "note", "run_id", "uri"
    }  # fmt: skip
