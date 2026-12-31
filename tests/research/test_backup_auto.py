"""Backup from the web server: Settings > Backup, the schedule, what is kept."""

from __future__ import annotations

import json
import stat
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_gui import make_client
from test_webdav_backup import (  # noqa: F401 - fixtures
    PASSWORD,
    PNG,
    USER,
    _fast_retries,
    apply_cmd,
    build_managed,
    dav,
    machine,
    ok,
    remote_set,
    run,
    user_gate,
)

from expnote.research import backup, backup_auto, webdav
from expnote.workspace import config_home, data_home

URL = "/api/research/backup"


def form(dav, **changes):  # noqa: F811
    return {"url": dav.url, "username": USER, "password": PASSWORD, "prefix": "",
            "auto": True, "everyHours": 24, "keep": 3, **changes}  # fmt: skip


def page(token=True) -> TestClient:
    client = TestClient(make_client().app, base_url="http://127.0.0.1:8812")
    if token:
        client.headers["X-Expnote-Token"] = client.app.state.research.write_token
    return client


@pytest.fixture
def here(dav, tmp_path, monkeypatch):  # noqa: F811
    """A machine whose password comes from nowhere yet, with something to back up.
    The remote is plain http, which only the command line can allow."""
    machine(tmp_path, monkeypatch, "A", password=None)
    remote_set(dav)
    state, _ = build_managed()
    return state


def later(monkeypatch, **delta):
    now = datetime.now(UTC) + timedelta(**delta)

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(backup_auto, "datetime", Later)


def test_the_page_saves_the_account_and_never_gives_the_password_back(dav, here):  # noqa: F811
    client = page()
    assert client.get(URL).json()["data"]["passwordSource"] == "none"
    saved = client.put(URL, json=form(dav))
    assert saved.status_code == 200, saved.text
    data = saved.json()["data"]
    assert (data["passwordSource"], data["auto"], data["keep"]) == ("file", True, 3)
    path = config_home() / "webdav.key"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    events = (data_home() / "research" / "events.jsonl").read_text()
    config = (config_home() / "backup.toml").read_text()
    for text in (saved.text, client.get(URL).text, events, config):
        assert PASSWORD not in text
    assert client.post(f"{URL}/test").json()["data"]["ok"] is True
    # a blank password keeps it, also for the command line; forgetting removes it
    kept = client.put(URL, json=form(dav, password="")).json()["data"]
    assert kept["passwordSource"] == "file"
    assert ok("backup", "remote", "show")["credentialSource"] == "file"
    gone = client.put(URL, json=form(dav, password="", forgetPassword=True)).json()
    assert gone["data"]["passwordSource"] == "none" and not path.exists()


def test_a_saved_password_is_only_for_its_host_and_account(dav, here):  # noqa: F811
    backup_auto.save(form(dav))
    config = webdav.load_config()
    assert webdav.resolve_credentials(config).source == "file"
    webdav.save_config(url="https://other.example.com/", username=USER)
    assert webdav.resolve_credentials(webdav.load_config()).password is None
    webdav.save_config(url=dav.url, username="someone", allow_insecure_http=True)
    assert webdav.resolve_credentials(webdav.load_config()).password is None


def test_the_page_refuses_bad_values_and_strangers(dav, here):  # noqa: F811
    client = page()
    before = (config_home() / "backup.toml").read_bytes()
    for bad in ({"auto": "yes"}, {"everyHours": 0}, {"everyHours": True}, {"keep": 0},
                {"keep": 101}, {"username": ""}, {"url": "ftp://x/"}, {"password": 1},
                {"url": "http://elsewhere.example/"}):  # fmt: skip
        body = client.put(URL, json=form(dav, **bad))
        assert body.json()["error"]["code"] == "BACKUP_CONFIG_INVALID", bad
    stranger = page(token=False)
    for call in (lambda c: c.put(URL, json=form(dav)), lambda c: c.post(f"{URL}/run"),
                 lambda c: c.post(f"{URL}/test")):  # fmt: skip
        assert call(stranger).status_code == 403
    assert TestClient(client.app, base_url="http://evil.example").get(URL).status_code
    assert (config_home() / "backup.toml").read_bytes() == before
    assert not (config_home() / "webdav.key").exists()


def test_another_remote_or_account_turns_the_schedule_off(dav, here):  # noqa: F811
    backup_auto.save(form(dav, everyHours=6, keep=5))
    remote_set(dav)  # the same again: it stays
    config = webdav.load_config()
    assert (config.auto, config.every_hours, config.keep) == (True, 6, 5)
    ok("backup", "remote", "set", "https://other.example.com/", "--username", USER)
    config = webdav.load_config()
    assert (config.auto, config.every_hours, config.keep) == (False, 6, 5)


def test_the_schedule_uploads_once_a_day_and_only_what_changed(
    dav, here, monkeypatch  # noqa: F811
):  # fmt: skip
    assert backup_auto.run_if_due() is False  # not turned on
    backup_auto.save(form(dav))
    assert backup_auto.run_if_due() is True
    assert dav.manifest()["revision"] == 1
    assert backup_auto.view()["last"]["ok"] is True
    assert backup_auto.run_if_due() is False  # not again the same day
    later(monkeypatch, hours=23)
    assert backup_auto.run_if_due() is False
    later(monkeypatch, hours=25)
    assert backup_auto.run_if_due() is True
    assert dav.manifest()["revision"] == 1  # nothing had changed
    assert backup_auto.view()["last"]["unchanged"] is True
    (here / "images" / "fig.png").write_bytes(PNG + b"new")
    later(monkeypatch, hours=50)
    backup_auto.run_if_due()
    assert dav.manifest()["revision"] == 2
    events = (data_home() / "research" / "events.jsonl").read_text().splitlines()
    pushes = [e for e in map(json.loads, events) if "backup.push" in json.dumps(e)]
    assert len(pushes) == 2 and all('"auto"' in json.dumps(e) for e in pushes)


def test_a_newer_remote_is_never_pulled_or_overwritten(
    dav, here, tmp_path, monkeypatch, user_gate  # noqa: F811
):  # fmt: skip
    backup_auto.save(form(dav))
    backup_auto.run_if_due()
    machine(tmp_path, monkeypatch, "B")
    remote_set(dav)
    assert apply_cmd("pull")["_exit"] == 0
    assert apply_cmd("push")["data"]["revision"] == 2
    machine(tmp_path, monkeypatch, "A", password=None)
    (here / "images" / "fig.png").write_bytes(PNG + b"mine")
    later(monkeypatch, hours=25)
    assert backup_auto.run_if_due() is True
    assert dav.manifest()["revision"] == 2
    assert (here / "images" / "fig.png").read_bytes() == PNG + b"mine"
    last = backup_auto.view()["last"]
    assert last["error"]["code"] == "SYNC_REMOTE_CHANGED"
    # it tries again after an hour, not at every look; saving the form tries at once
    assert backup_auto.run_if_due() is True  # `at` is the real clock, 25 hours ago
    monkeypatch.setattr(backup_auto, "datetime", datetime)
    assert backup_auto.run_if_due() is False
    backup_auto.save(form(dav))
    assert backup_auto.view()["last"] is None


def test_back_up_now_runs_in_the_background_one_at_a_time(dav, here):  # noqa: F811
    client = page()
    client.put(URL, json=form(dav, auto=False))
    assert client.post(f"{URL}/run").json()["data"]["configured"] is True
    client.post(f"{URL}/run")
    for _ in range(200):
        data = client.get(URL).json()["data"]
        if not data["running"]:
            break
        time.sleep(0.05)
    assert data["last"]["ok"] is True and data["lastSyncedRevision"] == 1
    assert data["nextAt"] is None  # the schedule is off
    # another server on this data home is at it: this one leaves it alone
    (data_home() / "backup-auto.json").unlink()
    with backup_auto._claimed() as mine:
        assert mine is True
        backup_auto._run("gui")
    assert backup_auto.view()["last"] is None


def test_a_push_keeps_the_newest_three_without_downloading_them(
    dav, here, monkeypatch, user_gate  # noqa: F811
):  # fmt: skip
    monkeypatch.setenv(webdav.ENV_PASSWORD, PASSWORD)
    for number in range(1, 6):
        (here / "images" / "fig.png").write_bytes(PNG + b"%d" % number)
        done = apply_cmd("push")
        assert done["_exit"] == 0 and not done["warnings"], done
    assert [s["revision"] for s in ok("backup", "list")["snapshots"]] == [5, 4, 3]
    assert len(dav.names("snapshots/")) == 3
    assert dav.count("GET", "/snapshots/") == 0
    # the first pack also holds a figure every revision uses; 2's own pack is gone
    assert len(dav.names("packs/")) == 4
    assert ok("backup", "status")["state"] == "in-sync"
    # the full check agrees that there is nothing left to remove
    dry = run("backup", "prune")
    assert dry["data"]["keep"] == 3
    assert dry["data"]["deleteSnapshots"] == [] and dry["data"]["deletePacks"] == 0


def test_a_clean_up_that_cannot_be_sure_leaves_everything(dav, here, monkeypatch, user_gate):  # noqa: E501, F811
    monkeypatch.setenv(webdav.ENV_PASSWORD, PASSWORD)
    for number in range(3):
        (here / "images" / "fig.png").write_bytes(PNG + b"%d" % number)
        assert apply_cmd("push")["_exit"] == 0
    second = "/dav/" + dav.manifest()["history"][1]["bundlePath"]
    dav.files[second] = (b"cut", '"x"')
    (here / "images" / "fig.png").write_bytes(PNG + b"more")
    done = apply_cmd("push")
    assert done["_exit"] == 0 and done["data"]["revision"] == 4
    assert "PRUNE_FAILED" in [w["code"] for w in done["warnings"]]
    assert len(dav.names("snapshots/")) == 4


def test_a_running_schedule_stops_with_the_server(here, monkeypatch):
    looks = []
    monkeypatch.setattr(backup_auto, "FIRST_CHECK", 0.01)
    monkeypatch.setattr(backup_auto, "CHECK_EVERY", 0.01)
    monkeypatch.setattr(backup_auto, "run_if_due", lambda: looks.append(1) or 1 / 0)
    stop = backup_auto.start_schedule()
    time.sleep(0.3)
    stop.set()
    assert len(looks) > 1  # an error does not end it
    time.sleep(0.05)
    seen = len(looks)
    time.sleep(0.1)
    assert len(looks) == seen


def test_an_old_configuration_has_the_schedule_off(here):
    path = config_home() / "backup.toml"
    path.write_text(path.read_text().split("[auto]")[0])
    config = webdav.load_config()
    assert (config.auto, config.every_hours, config.keep) == (False, 24, 3)
    assert backup.load_state(config) is None
    path.write_text(path.read_text() + '[auto]\nenabled = "yes"\n')
    assert run("backup", "remote", "show")["error"]["code"] == "CONFIG_INVALID"
