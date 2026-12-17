"""`/info` and `/rows` routes (contract 6.2, 6.3)."""

from __future__ import annotations

import hashlib
import json

import pytest

from tests.test_run_media_support import (
    BLOB,
    NOT_FOUND_BODY,
    PNG,
    file_url,
    make_workspace,
)


@pytest.fixture
def ws(tmp_path):
    return make_workspace(tmp_path)


@pytest.fixture
def client(ws):
    return ws.client()


def info(client, artifact_id="art", run_id="run-a", **params):
    return client.get(file_url(run_id, artifact_id, "info"), params=params)


def rows(client, artifact_id="art", run_id="run-a", **params):
    return client.get(file_url(run_id, artifact_id, "rows"), params=params)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- info ---------------------------------------------------------------------


def test_info_for_a_video(ws, client):
    (ws.root / "v.mp4").write_bytes(BLOB)
    ws.add_artifact(
        "art", "v.mp4", kind="video", sha256=sha(BLOB), size_bytes=len(BLOB)
    )
    response = info(client)
    assert response.status_code == 200
    data = response.json()
    assert data["exists"] is True
    assert data["size"] == len(BLOB)
    assert data["mime"] == "video/mp4"
    assert data["kind"] == "video"
    assert data["sha256"] == sha(BLOB)
    assert "hash_ok" not in data
    assert data["mtime"].endswith("+00:00")
    assert response.headers["cache-control"] == "private, no-cache"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_info_is_deterministic(ws, client):
    (ws.root / "v.mp4").write_bytes(BLOB)
    ws.add_artifact("art", "v.mp4")
    assert info(client).content == info(client).content


def test_info_verify_rehashes_when_a_digest_is_recorded(ws, client):
    (ws.root / "v.mp4").write_bytes(BLOB)
    ws.add_artifact("art", "v.mp4", sha256=sha(BLOB), size_bytes=len(BLOB))
    assert info(client, verify=1).json()["hash_ok"] is True
    (ws.root / "v.mp4").write_bytes(BLOB[::-1])  # same size, other content
    assert info(client, verify=1).json()["hash_ok"] is False
    (ws.root / "v.mp4").write_bytes(BLOB + b"x")  # other size
    assert info(client, verify=1).json()["hash_ok"] is False


def test_info_verify_without_a_digest_has_no_hash_ok(ws, client):
    (ws.root / "v.mp4").write_bytes(BLOB)
    ws.add_artifact("art", "v.mp4")
    data = info(client, verify=1).json()
    assert data["sha256"] is None
    assert "hash_ok" not in data


def test_info_for_a_non_media_file(ws, client):
    (ws.root / "run.bag").write_bytes(b"bagdata")
    ws.add_artifact("art", "run.bag", kind="bag")
    data = info(client).json()
    assert data["exists"] is True and data["size"] == 7
    assert data["mime"] is None and data["kind"] is None


def test_info_for_a_missing_file_inside_the_roots(ws, client):
    ws.add_artifact("art", "gone.mp4", sha256=sha(b"x"))
    data = info(client, verify=1).json()
    assert data["exists"] is False
    assert data["size"] is None and data["sha256"] == sha(b"x")
    assert "hash_ok" not in data


def test_info_through_a_directory_artifact(ws, client):
    (ws.root / "frames").mkdir()
    (ws.root / "frames" / "f.png").write_bytes(PNG)
    ws.add_artifact("art", "frames", kind="video")
    data = info(client, path="f.png").json()
    assert data["exists"] is True and data["mime"] == "image/png"
    assert info(client, path="nope.png").json()["exists"] is False
    assert info(client).status_code == 404  # the directory itself


def test_info_follows_every_confinement_rule(ws, client):
    (ws.outside / "s.png").write_bytes(PNG)
    (ws.root / "link.png").symlink_to(ws.outside / "s.png")
    (ws.root / "frames").mkdir()
    ws.add_artifact("abs", str(ws.outside / "s.png"))
    ws.add_artifact("dotdot", "../outside/s.png")
    ws.add_artifact("link", "link.png")
    ws.add_artifact("http", "https://example.com/a.png")
    ws.add_artifact("deleted", "link.png", deleted=True)
    ws.add_artifact("other-run", "gone.png", run_id="run-b")
    ws.add_artifact("dir", "frames")
    for artifact_id in ("abs", "dotdot", "link", "http", "deleted", "other-run"):
        response = info(client, artifact_id)
        assert response.status_code == 404, artifact_id
        assert response.json() == NOT_FOUND_BODY
    for rel in ("../s.png", "/etc/passwd", "a/../../x", "C:/x", "a\x00b"):
        assert info(client, "dir", path=rel).status_code == 404, rel
    assert info(client, "nope").status_code == 404
    assert info(client, "abs", run_id="no-run").status_code == 404
    ws.delete_run("run-a")
    assert info(client, "dir", path="x.png").status_code == 404


# --- rows ---------------------------------------------------------------------


def write_jsonl(path, count):
    path.write_text(
        "".join(
            json.dumps({"trial_id": f"t{i}", "outcome": "success", "n": i}) + "\n"
            for i in range(count)
        )
    )


def test_rows_from_jsonl(ws, client):
    write_jsonl(ws.root / "trials.jsonl", 5)
    ws.add_artifact("art", "trials.jsonl", kind="trials")
    response = rows(client)
    assert response.status_code == 200
    data = response.json()
    assert data["format"] == "jsonl"
    assert data["columns"] == ["trial_id", "outcome", "n"]
    assert data["total"] == 5 and data["offset"] == 0 and data["limit"] == 500
    assert data["rows"][0] == {"trial_id": "t0", "outcome": "success", "n": 0}
    assert len(data["rows"]) == 5 and data["invalid"] == 0
    assert response.headers["cache-control"] == "private, no-cache"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_rows_pagination(ws, client):
    write_jsonl(ws.root / "trials.jsonl", 10)
    ws.add_artifact("art", "trials.jsonl")
    data = rows(client, offset=3, limit=4).json()
    assert [r["n"] for r in data["rows"]] == [3, 4, 5, 6]
    assert data["total"] == 10 and data["offset"] == 3 and data["limit"] == 4
    assert rows(client, offset=9, limit=4).json()["rows"][0]["n"] == 9
    assert rows(client, offset=50).json()["rows"] == []


def test_rows_limit_is_clamped_to_2000_and_validated(ws, client):
    write_jsonl(ws.root / "trials.jsonl", 3)
    ws.add_artifact("art", "trials.jsonl")
    assert rows(client, limit=999999).json()["limit"] == 2000
    assert rows(client, limit=0).status_code == 422
    assert rows(client, offset=-1).status_code == 422


def test_rows_from_csv(ws, client):
    (ws.root / "trials.csv").write_text(
        'trial_id,outcome,note\nt1,success,ok\nt2,failure,"has, comma"\nt3,success\n',
        encoding="utf-8",
    )
    ws.add_artifact("art", "trials.csv")
    data = rows(client).json()
    assert data["format"] == "csv"
    assert data["columns"] == ["trial_id", "outcome", "note"]
    assert data["total"] == 3
    assert data["rows"][1] == {
        "trial_id": "t2",
        "outcome": "failure",
        "note": "has, comma",
    }
    assert data["rows"][2]["note"] is None


def test_csv_with_a_bom_and_extra_fields(ws, client):
    (ws.root / "t.csv").write_bytes("\ufeffa,b\n1,2,3\n".encode())
    ws.add_artifact("art", "t.csv")
    data = rows(client).json()
    assert data["columns"] == ["a", "b", "_extra"]
    assert data["rows"] == [{"a": "1", "b": "2", "_extra": ["3"]}]


def test_jsonl_tolerates_bad_lines_and_non_objects(ws, client):
    (ws.root / "t.jsonl").write_text(
        '{"a": 1}\n\nnot json\n[1, 2]\n{"a": NaN}\n{"a": 2, "b": 3}\n', encoding="utf-8"
    )
    ws.add_artifact("art", "t.jsonl")
    data = rows(client).json()
    assert data["invalid"] == 2
    assert data["rows"] == [{"a": 1}, {"value": [1, 2]}, {"a": 2, "b": 3}]
    assert data["columns"] == ["a", "value", "b"]
    assert data["total"] == 3


def test_rows_over_the_size_cap_is_413(ws, client, monkeypatch):
    from expnote.run_media import rows as rows_module

    monkeypatch.setattr(rows_module, "MAX_BYTES", 100)
    (ws.root / "big.jsonl").write_text('{"a": "' + "x" * 200 + '"}\n')
    (ws.root / "small.jsonl").write_text('{"a": 1}\n')
    ws.add_artifact("big", "big.jsonl")
    ws.add_artifact("small", "small.jsonl")
    assert rows(client, "big").status_code == 413
    assert rows(client, "small").status_code == 200


def test_rows_size_cap_is_16_mib():
    from expnote.run_media import rows as rows_module

    assert rows_module.MAX_BYTES == 16 * 1024 * 1024
    assert rows_module.MAX_LIMIT == 2000


@pytest.mark.parametrize("name", ["a.json", "a.txt", "a.png", "a.bag", "a.tsv"])
def test_rows_reads_only_jsonl_and_csv(ws, client, name):
    (ws.root / name).write_text("a\n1\n")
    ws.add_artifact("art", name)
    assert rows(client).status_code == 404


def test_rows_through_a_directory_artifact(ws, client):
    (ws.root / "run" / "logs").mkdir(parents=True)
    write_jsonl(ws.root / "run" / "logs" / "trials.jsonl", 2)
    ws.add_artifact("art", "run", kind="trials")
    assert rows(client, path="logs/trials.jsonl").json()["total"] == 2
    assert rows(client).status_code == 404
    assert rows(client, path="../x.jsonl").status_code == 404


def test_rows_follow_every_confinement_rule(ws, client):
    write_jsonl(ws.outside / "t.jsonl", 2)
    write_jsonl(ws.root / "mine.jsonl", 2)
    (ws.root / "link.jsonl").symlink_to(ws.outside / "t.jsonl")
    ws.add_artifact("abs", str(ws.outside / "t.jsonl"))
    ws.add_artifact("dotdot", "../outside/t.jsonl")
    ws.add_artifact("link", "link.jsonl")
    ws.add_artifact("http", "https://example.com/t.jsonl")
    ws.add_artifact("deleted", "mine.jsonl", deleted=True)
    ws.add_artifact("other-run", "mine.jsonl", run_id="run-b")
    ws.add_artifact("gone", "gone.jsonl")
    for artifact_id in (
        "abs",
        "dotdot",
        "link",
        "http",
        "deleted",
        "other-run",
        "gone",
        "nope",
    ):
        response = rows(client, artifact_id)
        assert response.status_code == 404, artifact_id
        assert response.json() == NOT_FOUND_BODY
    ws.add_artifact("ok", "mine.jsonl")
    assert rows(client, "ok").status_code == 200
    ws.delete_run("run-a")
    assert rows(client, "ok").status_code == 404
