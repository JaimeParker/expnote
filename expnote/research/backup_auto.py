"""Backup from the web server: what Settings > Backup shows and saves, "back up now",
and the scheduled upload.

The schedule is the user's choice on that page (`[auto]` in `backup.toml`). While
`expnote web` runs, a thread looks every few minutes whether an upload is due. It only
ever uploads: nothing here restores or overwrites local data, and a remote that another
machine moved on is refused as it is for `expnote backup push` without `--force`. When
nothing changed since the last upload, no new snapshot is made. What the last run did is
kept in `backup-auto.json` in the data home.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

from expnote.research import backup, webdav
from expnote.research.errors import ResearchError
from expnote.workspace import data_home

STATUS_FILE = "backup-auto.json"
RUN_LOCK = ".backup-run.lock"
GUI_TIMEOUT = 300  # seconds per request: a pack on a slow line takes a while
FIRST_CHECK = 60.0
CHECK_EVERY = 600.0
RETRY_AFTER = timedelta(hours=1)

_running = threading.Lock()


def _bad(message: str) -> ResearchError:
    return ResearchError("BACKUP_CONFIG_INVALID", message, exit_code=2)


# ---- the last run ----------------------------------------------------------------


def _last(config: webdav.BackupConfig) -> dict | None:
    """What the last run with this remote did."""
    try:
        data = json.loads((data_home() / STATUS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("remote") != config.remote_id:
        return None
    return data if _moment(data.get("at")) else None


def _record(config: webdav.BackupConfig, **fields) -> None:
    body = {"remote": config.remote_id, "at": backup._iso(backup._now()), **fields}
    webdav.write_private(
        data_home() / STATUS_FILE,
        (json.dumps(body, sort_keys=True, indent=2) + "\n").encode("utf-8"),
    )


def _moment(value: object) -> datetime | None:
    try:
        found = datetime.fromisoformat(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return found if found.tzinfo else None


def _next_at(config: webdav.BackupConfig) -> datetime | None:
    """When the next automatic upload is due; None when they are off."""
    if not config.auto:
        return None
    every = timedelta(hours=config.every_hours)
    last = _last(config)
    if last and not last.get("ok"):
        return _moment(last["at"]) + min(RETRY_AFTER, every)
    state = backup.load_state(config) or {}
    done = [_moment(last["at"]) if last else None, _moment(state.get("lastSyncedAt"))]
    return max((d + every for d in done if d), default=datetime.now(UTC))


# ---- running ---------------------------------------------------------------------


@contextlib.contextmanager
def _claimed() -> Iterator[bool]:
    """Whether this process may run one: several servers share a data home."""
    path = data_home() / RUN_LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def _run(actor: str) -> None:
    """Upload what changed and keep the outcome. The caller holds `_running`."""
    config = webdav.load_config(required=False)
    if config is None:
        return
    with _claimed() as mine:
        # Another server may have done it between the look and the claim.
        if not mine or (actor == "auto" and not _due(config)):
            return
        try:
            result = backup.push(
                apply=True,
                no_assets=False,
                force=False,
                confirm_command=None,
                actor=actor,
                only_if_changed=True,
            )
        except ResearchError as error:
            _record(
                config,
                ok=False,
                actor=actor,
                error={
                    "code": error.code,
                    "message": error.message,
                    "remediation": error.remediation,
                },
            )
        except Exception as error:  # noqa: BLE001 - shown on the page, tried again
            _record(
                config,
                ok=False,
                actor=actor,
                error={"code": "BACKUP_FAILED", "message": type(error).__name__},
            )
        else:
            _record(
                config,
                ok=True,
                actor=actor,
                revision=result.data["revision"],
                unchanged=bool(result.data.get("unchanged")),
                warnings=[
                    {"code": w["code"], "message": w["message"]}
                    for w in result.warnings
                ],
            )


def _due(config: webdav.BackupConfig) -> bool:
    when = _next_at(config)
    return when is not None and when <= datetime.now(UTC)


def run_if_due() -> bool:
    """One look of the schedule; whether an upload was tried."""
    config = webdav.load_config(required=False)
    if config is None or not _due(config) or not _running.acquire(blocking=False):
        return False
    try:
        _run("auto")
    finally:
        _running.release()
    return True


def start_now() -> dict:
    """"Back up now": start an upload in the background and return the page's data."""
    webdav.load_config()  # not configured: say so
    if _running.acquire(blocking=False):

        def work() -> None:
            try:
                _run("gui")
            finally:
                _running.release()

        threading.Thread(target=work, name="expnote-backup", daemon=True).start()
    return view()


def start_schedule() -> threading.Event:
    """Look every few minutes until the returned event is set."""
    stop = threading.Event()

    def loop() -> None:
        wait = FIRST_CHECK
        while not stop.wait(wait):
            wait = CHECK_EVERY
            with contextlib.suppress(Exception):  # e.g. a broken file: the page says so
                run_if_due()

    threading.Thread(target=loop, name="expnote-backup-schedule", daemon=True).start()
    return stop


# ---- the page --------------------------------------------------------------------


def view() -> dict:
    """What Settings > Backup shows. The password is only "saved here or there"."""
    config = webdav.load_config(required=False)
    if config is None:
        return {
            "configured": False,
            "url": "",
            "username": "",
            "prefix": "",
            "passwordSource": "none",
            "auto": True,  # what the form starts from
            "everyHours": webdav.DEFAULT_EVERY_HOURS,
            "keep": webdav.DEFAULT_KEEP,
            "running": False,
            "lastSyncedAt": None,
            "lastSyncedRevision": None,
            "last": None,
            "nextAt": None,
        }
    credentials = webdav.resolve_credentials(config)
    state = backup.load_state(config) or {}
    when = _next_at(config)
    last = _last(config)
    if last:
        last = {k: v for k, v in last.items() if k != "remote"}
    return {
        "configured": True,
        "url": config.url,
        "username": credentials.username,
        "prefix": config.prefix,
        "passwordSource": credentials.source,
        "auto": config.auto,
        "everyHours": config.every_hours,
        "keep": config.keep,
        "running": _running.locked(),
        "lastSyncedAt": state.get("lastSyncedAt"),
        "lastSyncedRevision": state.get("lastSyncedRevision"),
        "last": last,
        "nextAt": backup._iso(when.replace(microsecond=0)) if when else None,
    }


def _field(body: dict, key: str) -> str:
    value = body.get(key, "")
    if not isinstance(value, str) or "\n" in value or "\0" in value:
        raise _bad(f"{key} is one line of text")
    return value


def save(body: dict) -> dict:
    """Save the page's form. A blank password keeps the one there is;
    `forgetPassword` removes the one saved here."""
    old = webdav.load_config(required=False)
    url = _field(body, "url").strip()
    username = _field(body, "username").strip()
    password = _field(body, "password")
    if not isinstance(body.get("auto"), bool):
        raise _bad("auto is true or false")
    limits = {"everyHours": webdav.MAX_EVERY_HOURS, "keep": webdav.MAX_KEEP}
    for key, most in limits.items():
        if not webdav._whole(body.get(key), most):
            raise _bad(f"{key} is a whole number from 1 to {most}")
    if not username:
        raise _bad("the account is empty")
    # Plain http:// only for the very address it was allowed for on the command line.
    config = webdav.save_config(
        url=url,
        username=username,
        prefix=_field(body, "prefix"),
        allow_insecure_http=bool(old and old.allow_insecure_http and old.url == url),
        timeout_seconds=max(old.timeout_seconds if old else 0, GUI_TIMEOUT),
        auto=body["auto"],
        every_hours=body["everyHours"],
        keep=body["keep"],
    )
    if password:
        webdav.save_password(config, password)
    elif body.get("forgetPassword") is True:
        webdav.save_password(config, None)
    last = _last(config)
    if last and not last.get("ok"):  # it may work now: do not wait for the retry
        (data_home() / STATUS_FILE).unlink(missing_ok=True)
    backup.audit(
        "backup.settings",
        {
            "actor": "gui",
            "remote": config.remote_id,
            "deviceId": config.device_id,
            "auto": config.auto,
            "everyHours": config.every_hours,
            "keep": config.keep,
            "passwordChanged": bool(password) or body.get("forgetPassword") is True,
        },
    )
    return view()


def test() -> dict:
    """Log in, write a small file, read it back and delete it."""
    data = backup.remote_test().data
    return {"ok": data["ok"], "remote": data["remote"]}
