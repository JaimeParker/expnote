"""Which documents can be annotated and edited in the Web UI.

Two switches per document kind, ``annotate`` and ``edit``, resolve in this
order (first match wins)::

    per-document state   frozen / historical version / carrier / status /
                         read-only linked workspace   (``edit`` only)
    project override     ``annotations.sqlite`` meta ``document_capabilities``
    user global          ``<config home>/document-capabilities.toml``
    built-in matrix      ``BUILTIN``

A per-document lock always wins over an override for ``edit``: a switch can
turn editing off for a kind, but never turns it on for a document that cannot
take it (a vault-file carrier, a plan past ``draft``, a recorded older version,
a linked workspace that is read-only). The resolved object names the lock.

The switches are the user's: they are written by ``expnote project doc-caps
set --apply`` (an interactive terminal, typed confirmation) and by the Web UI
settings, never by an agent.
"""

from __future__ import annotations

import json
import tomllib

from expnote.research.errors import ResearchError

# Configurable kinds: the discussion documents (fixed), the four Overview kinds
# and a Runs workspace document.
KINDS = ("methodology", "plan", "evidence", "result", "analysis", "runs_doc")
SWITCHES = ("annotate", "edit")
# `methodology` documents are revised by publishing, and their annotation flow
# is the round workflow: both stay as the model defines them.
FIXED_KINDS = ("methodology",)
META_KEY = "document_capabilities"
GLOBAL_FILE = "document-capabilities.toml"

BUILTIN = {
    "methodology": {"annotate": True, "edit": False},
    "plan": {"annotate": True, "edit": True},
    "result": {"annotate": True, "edit": True},
    "analysis": {"annotate": True, "edit": True},
    "runs_doc": {"annotate": True, "edit": True},
    "evidence": {"annotate": True, "edit": False},
}
# `plan` and `result` are editable only while their status is `draft`.
DRAFT_ONLY_KINDS = ("plan", "result")
DRAFT_STATUS = "draft"
FROZEN_STATUSES = ("frozen",)

LOCKS = (
    "unsupported_kind",
    "carrier_not_sqlite",
    "status_not_draft",
    "frozen",
    "historical_version",
    "readonly_workspace",
    "config_invalid",
)


def _usage(message, remediation=None):
    return ResearchError(
        "USAGE_BAD_VALUE", message, exit_code=2, remediation=remediation
    )


class InvalidLayer(dict):
    """A stored layer that could not be read (corrupt file, recovery pending).

    Never an empty layer: resolving against it fails closed (annotating and
    editing are off) instead of falling back to the defaults, which would
    re-enable what the user switched off."""

    def __init__(self, message):
        super().__init__()
        self.message = message


# ---- settings (project override, user global) -------------------------------


def normalize(raw, *, strict=True):
    """`{kind: {switch: bool}}` from a loosely typed mapping. Unknown kinds,
    switches and non-boolean values raise when `strict`, else are dropped."""
    out = {}
    if raw is None:
        return out
    if not isinstance(raw, dict):
        raise _usage("document capabilities must be an object")
    for kind, switches in raw.items():
        if kind not in KINDS:
            if strict:
                raise _usage(f"unknown document kind: {kind!r}")
            continue
        if not isinstance(switches, dict):
            if strict:
                raise _usage(f"{kind}: expected an object of switches")
            continue
        for name, value in switches.items():
            if name not in SWITCHES:
                if strict:
                    raise _usage(f"{kind}: unknown switch {name!r}")
                continue
            if value is None:
                continue  # inherit
            if not isinstance(value, bool):
                if strict:
                    raise _usage(f"{kind}.{name} must be true, false or inherit")
                continue
            if kind in FIXED_KINDS:
                if strict:
                    raise _usage(
                        f"{kind} documents are not switchable",
                        remediation="their annotations follow the round "
                        "workflow and a revision is published, not edited",
                    )
                continue
            out.setdefault(kind, {})[name] = value
    return out


def global_path():
    from expnote.workspace import config_home

    return config_home() / GLOBAL_FILE


def load_global():
    """The user's global overrides. A missing file is empty (the defaults); an
    unreadable or corrupt one is `CONFIG_INVALID`, never an empty layer: that
    would switch editing back on and the next save would overwrite the file."""
    path = global_path()
    try:
        with path.open("rb") as source:
            raw = tomllib.load(source)
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ResearchError(
            "CONFIG_INVALID",
            f"{GLOBAL_FILE} cannot be read: {error}",
            exit_code=2,
            remediation=f"fix or remove {path}, then try again",
            details={"path": str(path)},
        ) from error
    return normalize(raw, strict=False)
def global_toml(settings):
    lines = ["# expnote document switches (annotate / edit); user-owned\n"]
    for kind in KINDS:
        values = settings.get(kind)
        if not values:
            continue
        lines.append(f"\n[{kind}]\n")
        for name in SWITCHES:
            if name in values:
                lines.append(f"{name} = {'true' if values[name] else 'false'}\n")
    return "".join(lines)


def save_global(settings):
    from expnote.research.layout import atomic_bytes

    settings = normalize(settings)
    try:
        atomic_bytes(global_path(), global_toml(settings).encode("utf-8"))
    except OSError as error:
        raise ResearchError(
            "CAPABILITIES_SAVE_FAILED",
            f"Could not save {GLOBAL_FILE}: {error.strerror or error}",
            exit_code=6,
        ) from error
    return settings


def load_project(store):
    """The project's overrides (`store.meta`): empty when there are none (or the
    store has no meta table); corrupt stored settings are
    `CAPABILITIES_INVALID`, never an empty layer."""
    if store is None:
        return {}
    try:
        raw = store.meta_get(META_KEY)
    except Exception:  # noqa: BLE001 - a store without the meta table
        return {}
    if not raw:
        return {}
    try:
        return normalize(json.loads(raw), strict=False)
    except (ValueError, ResearchError) as error:
        raise ResearchError(
            "CAPABILITIES_INVALID",
            f"the project's stored document switches cannot be read: {error}",
            exit_code=2,
            remediation="reset them with `expnote project doc-caps set` "
            "(inherit), or restore the store",
        ) from error


def read_project_layer(project_id):
    """The project's overrides, read without recovering, migrating or writing
    anything: a pending two-store recovery refuses (`STORE_RECOVERY_PENDING`),
    the store opens `mode=ro` and only its `meta` row is read."""
    import sqlite3

    from expnote.research.annotation_store import store_path
    from expnote.research.refs import refuse_pending_recovery

    refuse_pending_recovery(project_id)
    path = store_path(project_id)
    if not path.is_file():
        return {}
    try:
        conn = sqlite3.connect(
            f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=5
        )
    except sqlite3.Error:
        return {}
    try:
        try:
            row = conn.execute(
                "SELECT value FROM meta WHERE key=?", (META_KEY,)
            ).fetchone()
        except sqlite3.Error:
            return {}  # no meta table: a store that was never written
    finally:
        conn.close()
    if not row or not row[0]:
        return {}
    try:
        return normalize(json.loads(row[0]), strict=False)
    except (ValueError, ResearchError) as error:
        raise ResearchError(
            "CAPABILITIES_INVALID",
            f"the project's stored document switches cannot be read: {error}",
            exit_code=2,
            remediation="reset them with `expnote project doc-caps set` "
            "(inherit), or restore the store",
        ) from error


def project_layer_or_invalid(project_id):
    """`read_project_layer`, with an unreadable layer as an `InvalidLayer`."""
    try:
        return read_project_layer(project_id)
    except ResearchError as error:
        return InvalidLayer(error.message)


def save_project(store, settings):
    """Write the project overrides. The caller holds the store transaction."""
    settings = normalize(settings)
    if settings:
        store.meta_set(META_KEY, json.dumps(settings, sort_keys=True))
    else:
        store.conn.execute("DELETE FROM meta WHERE key=?", (META_KEY,))
    return settings


def apply_change(settings, kind, *, edit=None, annotate=None):
    """`settings` with `kind`'s switches set (True/False) or inherited (None
    keeps, the string "inherit" removes). Returns a new dict."""
    if kind not in KINDS:
        raise _usage(f"kind must be one of {', '.join(KINDS)}")
    out = {k: dict(v) for k, v in settings.items()}
    for name, value in (("edit", edit), ("annotate", annotate)):
        if value is None:
            continue
        if value == "inherit":
            out.get(kind, {}).pop(name, None)
        else:
            out.setdefault(kind, {})[name] = bool(value)
    if not out.get(kind):
        out.pop(kind, None)
    return normalize(out)


def parse_switch(text):
    """`on|off|inherit` -> True | False | "inherit"; None stays None."""
    if text is None:
        return None
    value = str(text).strip().lower()
    if value in ("on", "true", "yes", "1"):
        return True
    if value in ("off", "false", "no", "0"):
        return False
    if value == "inherit":
        return "inherit"
    raise _usage("a switch is on, off or inherit")


# ---- resolution ---------------------------------------------------------------


def _layer(kind, switch, project, global_):
    if switch in (project or {}).get(kind, {}):
        return project[kind][switch], "project"
    if switch in (global_ or {}).get(kind, {}):
        return global_[kind][switch], "global"
    return BUILTIN[kind][switch], "builtin"


def edit_lock(kind, facts):
    """The first per-document reason `edit` is off, else None."""
    if kind in FIXED_KINDS or kind not in BUILTIN:
        return "unsupported_kind"
    if facts.get("readonly"):
        return "readonly_workspace"
    if facts.get("historical"):
        return "historical_version"
    if kind != "runs_doc" and facts.get("carrier") != "sqlite":
        return "carrier_not_sqlite"
    if kind in DRAFT_ONLY_KINDS and (facts.get("status") or "") != DRAFT_STATUS:
        return "status_not_draft"
    if facts.get("frozen"):
        return "frozen"
    return None


def resolve(kind, *, store=None, project=None, global_=None, facts=None):
    """The effective switches of one document.

    `facts` are the per-document states: ``carrier``, ``status``, ``frozen``,
    ``historical``, ``readonly``. `project` / `global_` default to what is
    stored (`store.meta`, the user's TOML) when not given.
    """
    if kind not in BUILTIN:
        return {
            "annotate": False,
            "edit": False,
            "annotateSource": "builtin",
            "editSource": "builtin",
            "editLock": "unsupported_kind",
        }
    facts = facts or {}
    try:
        if project is None:
            project = load_project(store)
        if global_ is None:
            global_ = load_global()
    except ResearchError as error:
        if error.code not in ("CONFIG_INVALID", "CAPABILITIES_INVALID"):
            raise
        project = InvalidLayer(error.message)
    if isinstance(project, InvalidLayer):
        # Fail closed: an unreadable layer never falls back to the defaults.
        return {
            "annotate": False,
            "edit": False,
            "annotateSource": "invalid",
            "editSource": "invalid",
            "editLock": "config_invalid",
            "configError": project.message,
        }
    annotate, annotate_source = _layer(kind, "annotate", project, global_)
    edit, edit_source = _layer(kind, "edit", project, global_)
    lock = edit_lock(kind, facts)
    if lock is not None:
        edit, edit_source = False, "lock"
    return {
        "annotate": bool(annotate),
        "edit": bool(edit),
        "annotateSource": annotate_source,
        "editSource": edit_source,
        "editLock": lock,
    }


# A methodology page: annotated through the round workflow, revised by
# publishing; no settings layer applies. What else a page offers (batches,
# Record decision, Record this version) is its declaration in the client.
METHODOLOGY_PAGE = {
    "annotate": True,
    "edit": False,
    "editLock": "unsupported_kind",
    "readonlyReason": None,
}


def page_capabilities(
    kind, *, store=None, project_layer=None, facts=None, readonly=False,
    historical=False,
):  # fmt: skip
    """The `capabilities` a document page carries.

    `facts` are the other per-document states (``carrier``, ``status``,
    ``frozen``); `store` or `project_layer` gives the project layer. Annotating
    is off on a historical version, in a read-only workspace, with an
    unreadable layer, or when switched off; `readonlyReason` names the first of
    these that applies."""
    if kind in FIXED_KINDS:
        return dict(METHODOLOGY_PAGE)
    resolved = resolve(
        kind,
        store=store,
        project=project_layer,
        facts={**(facts or {}), "readonly": readonly, "historical": historical},
    )
    config_error = resolved.get("configError")
    if historical:
        reason = "historical version"
    elif readonly:
        reason = "readonly workspace"
    elif config_error:
        reason = config_error
    elif not resolved["annotate"]:
        reason = "annotations switched off"
    else:
        reason = None
    return {
        "annotate": reason is None,
        "edit": resolved["edit"],
        "editLock": resolved["editLock"],
        "configError": config_error,
        "editSource": resolved["editSource"],
        "readonlyReason": reason,
    }


def describe(*, store=None, project=None, global_=None):
    """Every kind's configured value per layer and the layer that wins (the
    state the CLI `show` and the settings page present)."""
    if project is None:
        project = load_project(store)
    if global_ is None:
        global_ = load_global()
    rows = []
    for kind in KINDS:
        row = {"kind": kind, "fixed": kind in FIXED_KINDS}
        for name in SWITCHES:
            value, source = _layer(kind, name, project, global_)
            row[name] = {
                "value": value,
                "source": source,
                "builtin": BUILTIN[kind][name],
                "global": global_.get(kind, {}).get(name),
                "project": project.get(kind, {}).get(name),
            }
        rows.append(row)
    return rows


def deny_edit(caps, ident=""):
    """The `ResearchError` for an edit that `caps` does not allow, else None."""
    if caps.get("edit"):
        return None
    lock = caps.get("editLock")
    if lock == "config_invalid":
        return ResearchError(
            "CONFIG_INVALID",
            caps.get("configError")
            or "the document switches cannot be read, so editing is off",
            exit_code=2,
            remediation="fix or remove the unreadable settings file, then try again",
        )
    if lock is None:
        return ResearchError(
            "EDIT_DISABLED",
            f"editing {ident or 'this document'} is switched off",
            exit_code=7,
            remediation="the user turns it on in Settings > Project > Documents "
            "(this project) or Settings > Personal > Defaults (all projects), "
            "or with `expnote project doc-caps set`",
            details={"editSource": caps.get("editSource")},
        )
    if "revise" in caps:
        remediation = (
            f"propose a new version with `expnote plan revise {ident} --from-file "
            'FILE --expected-sha256 <sha256> --reason "<why>" --agent <model>`; it '
            "takes effect when the user approves it"
        )
    else:
        remediation = (
            "a locked document is changed where it lives, or "
            "revised through its own workflow"
        )
    return ResearchError(
        "DOC_LOCKED",
        f"{ident or 'this document'} cannot be edited here ({lock})",
        exit_code=7,
        remediation=remediation,
        details={"editLock": lock},
    )


# ---- reading and writing the stored switches ----------------------------------


def _global_audit(payload):
    """Append one record to the research-wide `events.jsonl` (the global switch
    has no project to belong to)."""
    import os
    import uuid

    from expnote.db import now_iso
    from expnote.research.writeback import AUDIT_TYPE, research_state_dir

    path = research_state_dir() / "events.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "id": uuid.uuid4().hex,
        "type": AUDIT_TYPE,
        "ts": now_iso(),
        "payload": payload,
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _audit_warning(error):
    return {
        "code": "AUDIT_WRITE_FAILED",
        "message": f"the change was saved, but its audit line was not written: {error}",
    }


def _with_warnings(data, warnings):
    return {**data, "warnings": warnings} if warnings else data


def show(project_id=None):
    """`{global, project, effective}` for display; read-only.

    With no `project_id` only the global layer applies."""
    global_ = load_global()
    project = read_project_layer(project_id) if project_id else {}
    return {
        "global": global_,
        "project": project,
        "projectId": project_id,
        "kinds": describe(project=project, global_=global_),
        "path": str(global_path()),
    }


def set_switches(
    scope, kind, *, edit=None, annotate=None, project_id=None, actor="cli-user"
):
    """Change one kind's switches in `scope` ('project' or 'global') and record
    the change in `events.jsonl`. Callers must have the user's consent (a typed
    confirmation in a terminal, or the Web UI's write token)."""
    if scope not in ("project", "global"):
        raise _usage("scope is project or global")
    if kind in FIXED_KINDS:
        raise _usage(
            f"{kind} documents are not switchable",
            remediation="their annotations follow the round workflow and a "
            "revision is published, not edited",
        )
    if scope == "global":
        before = load_global()
        after = apply_change(before, kind, edit=edit, annotate=annotate)
        save_global(after)
        warnings = []
        try:
            _global_audit(
                {
                    "actor": actor,
                    "command": "project doc-caps set",
                    "op": "doc-capabilities",
                    "scope": "global",
                    "kind": kind,
                    "before": before,
                    "after": after,
                }
            )
        except OSError as error:
            # The file is already saved: a failed audit line is a warning on
            # a committed change, never a failure of it.
            warnings.append(_audit_warning(error))
        return _with_warnings(show(project_id), warnings)
    if not project_id:
        raise _usage("a project scope needs --project")
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.registry import open_project
    from expnote.research.writeback import WriteContext, _append_audit, write_lock

    context = open_project(project_id)
    ctx = WriteContext.for_project(context, actor=actor)
    with write_lock(ctx), AnnotationStore.open(context.entry.id) as store:
        store.actor = actor
        with store.transaction():
            before = load_project(store)
            after = apply_change(before, kind, edit=edit, annotate=annotate)
            save_project(store, after)
            store.event("store", META_KEY, "capabilities", before, after, actor=actor)
    warnings = []
    try:
        _append_audit(
            ctx,
            {
                "command": "project doc-caps set",
                "op": "doc-capabilities",
                "scope": "project",
                "kind": kind,
                "before": before,
                "after": after,
            },
        )
    except OSError as error:
        warnings.append(_audit_warning(error))
    return _with_warnings(show(project_id), warnings)
