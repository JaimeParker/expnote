"""Typer commands of `expnote backup`: WebDAV backup and the machine switch."""

from __future__ import annotations

from typing import Annotated

import typer

from expnote.research.cliutil import confirm_command
from expnote.research.envelope import CommandResult, run_command

backup_app = typer.Typer(
    help="WebDAV backup and sequential single-writer machine switch: remote, "
    "doctor, status, list, push, pull, prune. One machine works at a time: push "
    "when done, pull on the next machine. push, pull and prune --apply are the "
    "user's: they run only in an interactive terminal with a typed "
    "confirmation; the default is a dry run (exit 4).",
    epilog="The password is not an option here: save it in Settings > Backup, set "
    "EXPNOTE_WEBDAV_PASSWORD, or use ~/.netrc or (optional) the keyring.",
)
remote_app = typer.Typer(
    help="The WebDAV remote: set, show, test. The password is read from "
    "EXPNOTE_WEBDAV_PASSWORD, the one saved in Settings, ~/.netrc or the keyring."
)
backup_app.add_typer(remote_app, name="remote")

JsonOption = Annotated[bool, typer.Option("--json", help="Print the JSON envelope.")]


def _lines(data: dict, keys: list[tuple[str, str]]) -> list[str]:
    return [
        f"{label:<18}{data[key]}" for key, label in keys if data.get(key) is not None
    ]


def _dry_run_tail(data: dict) -> list[str]:
    if data.get("dryRun"):
        return [
            "dry-run: nothing was written. To apply, run:",
            f"  {data.get('confirmCommand')}",
        ]
    return []


# ---- remote -------------------------------------------------------------------


def _render_remote(data: dict) -> str:
    lines = _lines(
        data,
        [
            ("url", "url"),
            ("username", "username"),
            ("prefix", "prefix"),
            ("allowInsecureHttp", "insecure http"),
            ("timeoutSeconds", "timeout (s)"),
            ("deviceId", "device id"),
            ("credentialSource", "password from"),
            ("auto", "automatic upload"),
            ("everyHours", "every (hours)"),
            ("keep", "snapshots kept"),
            ("tls", "tls"),
        ],
    )
    return "\n".join(lines)


@remote_app.command("set")
def remote_set(
    url: Annotated[
        str,
        typer.Argument(
            metavar="URL",
            help="The WebDAV collection, https://host/path/ (no credentials, "
            "query or fragment in it).",
        ),
    ],
    username: Annotated[
        str, typer.Option("--username", help="The WebDAV user name.")
    ] = "",
    prefix: Annotated[
        str,
        typer.Option("--prefix", help="A sub-folder below URL for this backup set."),
    ] = "",
    allow_insecure_http: Annotated[
        bool,
        typer.Option(
            "--allow-insecure-http",
            help="Allow plain http:// (credentials travel in clear text; only "
            "for a loopback test server or a trusted LAN).",
        ),
    ] = False,
    timeout: Annotated[
        int, typer.Option("--timeout", help="Seconds per request (default 30).")
    ] = 30,
    as_json: JsonOption = False,
) -> None:
    """Save the remote in backup.toml (mode 0600, never a password)."""

    def action() -> CommandResult:
        from expnote.research import backup, webdav

        config = webdav.save_config(
            url=url,
            username=username,
            prefix=prefix,
            allow_insecure_http=allow_insecure_http,
            timeout_seconds=timeout,
        )
        data = config.view()
        data["credentialSource"] = webdav.resolve_credentials(config).source
        warnings = backup.audit(
            "backup.remote-set",
            {
                "command": "backup remote set",
                "remote": config.remote_id,
                "username": config.username,
                "deviceId": config.device_id,
            },
        )
        return CommandResult(data, warnings=warnings)

    run_command("backup remote set", as_json, action, _render_remote)


@remote_app.command("show")
def remote_show(as_json: JsonOption = False) -> None:
    """Show the saved remote and where the password comes from (never the password)."""

    def action() -> CommandResult:
        from expnote.research import backup

        return backup.remote_show()

    run_command("backup remote show", as_json, action, _render_remote)


@remote_app.command("test")
def remote_test(as_json: JsonOption = False) -> None:
    """Check the remote: OPTIONS, PROPFIND, login, and a write/read probe that is
    deleted again."""

    def action() -> CommandResult:
        from expnote.research import backup

        return backup.remote_test()

    def render(data: dict) -> str:
        return (
            f"ok: {data['remote']} answers, the login works, and a probe file "
            f"was written, read and deleted (password from "
            f"{data['credentialSource']})"
        )

    run_command("backup remote test", as_json, action, render)


# ---- doctor / status / list -------------------------------------------------------


@backup_app.command("doctor")
def doctor_command(as_json: JsonOption = False) -> None:
    """Probe the server: OPTIONS, MKCOL, PUT+ETag, If-Match, MOVE Overwrite: F,
    DELETE, TLS, credentials and local writers. Leaves nothing behind."""

    def action() -> CommandResult:
        from expnote.research import backup

        return backup.doctor()

    def render(data: dict) -> str:
        rows = [
            f"{'ok  ' if c['ok'] else 'FAIL'} {c['name']:<22}{c['detail']}"
            for c in data["checks"]
        ]
        rows.append("all checks passed" if data["ok"] else "some checks failed")
        return "\n".join(rows)

    run_command("backup doctor", as_json, action, render)


@backup_app.command("status")
def status_command(as_json: JsonOption = False) -> None:
    """Compare this machine with the remote (read only): in-sync, ahead, behind,
    diverged or uninitialized."""

    def action() -> CommandResult:
        from expnote.research import backup

        return backup.status()

    def render(data: dict) -> str:
        remote, local = data["remote"], data["local"]
        lines = [
            f"state             {data['state']}",
            "remote revision   "
            + (str(remote["revision"]) if remote else "none (empty remote)"),
            f"last synced       {local['lastSyncedRevision']}",
            f"local changes     {'yes' if local['dirty'] else 'no'}",
            f"next              {data['next']}",
        ]
        return "\n".join(lines)

    run_command("backup status", as_json, action, render)


@backup_app.command("list")
def list_command(as_json: JsonOption = False) -> None:
    """List the snapshots the remote keeps (read only)."""

    def action() -> CommandResult:
        from expnote.research import backup

        return backup.list_snapshots()

    def render(data: dict) -> str:
        if not data["snapshots"]:
            return "the remote holds no snapshots"
        lines = [
            f"{'*' if s['current'] else ' '} rev {s['revision']:<4} {s['snapshotId']}  "
            f"{s['createdAt']}  {s['bundleBytes']} bytes"
            + ("" if s["present"] else "  (file missing)")
            for s in data["snapshots"]
        ]
        if data["orphans"]:
            lines.append("unreferenced files: " + ", ".join(data["orphans"]))
        return "\n".join(lines)

    run_command("backup list", as_json, action, render)


# ---- push / pull / prune -------------------------------------------------------------


ApplyOption = Annotated[
    bool,
    typer.Option(
        "--apply",
        help="Do it (default: dry run, exit 4). Only in an interactive terminal, "
        "with the word typed to confirm. Agents never use it.",
    ),
]


def _render_push(data: dict) -> str:
    blobs = data["blobs"]
    lines = [
        f"push revision {data['revision']} ({data['snapshotId']})",
        f"projects    {', '.join(p['id'] for p in data['projects']) or 'none'}",
        f"workspaces  {', '.join(data['workspaces']) or 'none'}",
        f"files       {data['files']} ({data['stagedBytes']} bytes)",
        f"figures     {blobs['referenced']} referenced, {blobs['alreadyRemote']} "
        f"already on the remote, {blobs['toUpload']} to upload "
        f"({blobs['bytesToUpload']} bytes, in {blobs['packs']} pack(s))",
        f"remote      revision "
        f"{data['remote']['revision'] if data['remote'] else 'none'}; "
        f"last synced here {data['local']['lastSyncedRevision']}",
    ]
    lines += _dry_run_tail(data)
    if data.get("applied"):
        lines.append(f"pushed revision {data['revision']}")
    if data.get("deletedSnapshots"):
        lines.append(
            f"removed {len(data['deletedSnapshots'])} older snapshot(s); the newest "
            f"{data['keep']} stay"
        )
    return "\n".join(lines)


@backup_app.command("push")
def push_command(
    no_assets: Annotated[
        bool,
        typer.Option(
            "--no-assets", help="Leave the figures (images/) out of the snapshot."
        ),
    ] = False,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Publish over a remote revision this machine has not synced.",
        ),
    ] = False,
    apply: ApplyOption = False,
    as_json: JsonOption = False,
) -> None:
    """Publish this machine's whitelisted state as the next revision (dry run by
    default). Refused with SYNC_REMOTE_CHANGED if another machine pushed since
    this one last synced."""

    def action() -> CommandResult:
        from expnote.research import backup

        return backup.push(
            apply=apply,
            no_assets=no_assets,
            force=force,
            confirm_command=confirm_command(),
        )

    run_command("backup push", as_json, action, _render_push)


def _render_pull(data: dict) -> str:
    lines = [
        f"pull revision {data['revision']} ({data['snapshotId']}) from "
        f"{data.get('hostname') or 'another machine'}",
        "projects    "
        + (", ".join(f"{p['id']} ({p['action']})" for p in data["projects"]) or "none"),
        f"workspaces  {', '.join(data['workspaces']) or 'none'}",
        f"local state {'has unsynced changes' if data['localDirty'] else 'is clean'}",
    ]
    for item in data["rebindRequired"]:
        lines.append(f"rebind      {item['project']}: {item['command']}")
    lines += _dry_run_tail(data)
    if data.get("applied"):
        lines.append(
            "pulled; the replaced files are kept under "
            f"{data.get('preBackup') or '(nothing was replaced)'}"
        )
    return "\n".join(lines)


@backup_app.command("pull")
def pull_command(
    rev: Annotated[
        int | None,
        typer.Option("--rev", help="A revision to restore (default: the newest)."),
    ] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="Pull over local changes that were never pushed."),
    ] = False,
    apply: ApplyOption = False,
    as_json: JsonOption = False,
) -> None:
    """Restore a revision on this machine (dry run by default). Refused while a
    web server or writer is running (SYNC_SERVER_RUNNING) or when local changes
    were never pushed (SYNC_LOCAL_DIRTY); replaced files are kept under
    backups/pre-pull-*. Vault-mounted projects are restored but must be rebound."""

    def action() -> CommandResult:
        from expnote.research import backup

        return backup.pull(
            rev=rev, force=force, apply=apply, confirm_command=confirm_command()
        )

    run_command("backup pull", as_json, action, _render_pull)


def _render_prune(data: dict) -> str:
    lines = [
        f"keep {data['keep']} snapshot(s): "
        f"{', '.join(data.get('retained') or []) or 'none (the remote is empty)'}",
        f"delete snapshots  {', '.join(data.get('deleteSnapshots') or []) or 'none'}",
        f"delete figures    {data.get('deleteBlobs', 0)} unreferenced "
        f"({data.get('deleteBlobBytes', 0)} bytes, "
        f"{data.get('deletePacks', 0)} pack(s))",
    ]
    lines += _dry_run_tail(data)
    if data.get("applied"):
        lines.append("pruned")
    return "\n".join(lines)


@backup_app.command("prune")
def prune_command(
    keep: Annotated[
        int | None,
        typer.Option(
            "--keep",
            help="How many of the newest snapshots to keep (at least 1; default: the "
            "number set in Settings, 3 unless changed).",
        ),
    ] = None,
    apply: ApplyOption = False,
    as_json: JsonOption = False,
) -> None:
    """Delete older snapshots and figures nothing references (dry run by default)."""

    def action() -> CommandResult:
        from expnote.research import backup

        return backup.prune(keep=keep, apply=apply, confirm_command=confirm_command())

    run_command("backup prune", as_json, action, _render_prune)
