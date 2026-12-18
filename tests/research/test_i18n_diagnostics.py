"""Additive `ui` metadata on Web diagnostics (doctor/checks/todos/storage/writes).

The metadata must never change the existing fields (`message`, `remediation`,
`code`, …), manual TODO text is user-authored and stays verbatim, and every
emitted `ui.*.key` must exist in the `core` catalogs with matching placeholders.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from expnote.research import doctor as doctor_mod
from expnote.research import storage as storage_mod  # noqa: F401  (import guard)
from expnote.research.checks import _FINDING_UI, finding_ui
from expnote.research.doctor import Check, _list_check, _ok
from expnote.research.model import Finding
from expnote.research.todos import _generated_todo_ui, _manual_item
from expnote.research.writes import _gate_rows, gate_failed

# Importing this module turns on the home guard, also outside pytest.
os.environ["EXPNOTE_TEST_MODE"] = "1"

STATIC_DIR = Path(__file__).resolve().parents[2] / "expnote" / "research" / "static"


def _catalog(locale: str) -> dict:
    text = (STATIC_DIR / f"i18n-core-{locale}.js").read_text(encoding="utf-8")
    start = text.index("{")
    end = text.rindex("}") + 1
    return json.loads(text[start:end])


def _placeholders(entry) -> set[str]:
    if isinstance(entry, dict):
        found: set[str] = set()
        for value in entry.values():
            found |= _placeholders(value)
        return found
    return set(re.findall(r"\{([A-Za-z0-9_.-]+)\}", entry))


def _emitted_keys() -> dict[str, dict]:
    """Every ui key the backend can emit, mapped to one example ui dict."""
    emitted: dict[str, dict] = {}
    # doctor: every _list_check id in doctor.py, in both states.
    source = (STATIC_DIR.parent / "doctor.py").read_text(encoding="utf-8")
    for check_id in re.findall(r'_list_check\(\s*"([^"]+)"', source):
        for items in ([], ["one/path.md"]):
            ui = _list_check(
                check_id, list(items), "ok msg", "warn msg", "fix it",
                ui_params={"count": 7, "window": 60},
            ).ui
            assert ui is not None, check_id
            emitted[ui["message"]["key"]] = ui["message"]["params"]
    # doctor: every standard _ok() check carries additive ui metadata too.
    _ok_params = {
        "path": "/vault",
        "projectId": "mockid",
        "schema": 3,
        "builtAt": "2026-01-01",
        "count": 7,
        "store": "decisions.db",
        "export": "decisions.jsonl",
        "changed": 7,
        "elapsed": 60,
        "window": 60,
    }
    for check_id in re.findall(r'_ok\(\s*"([^"]+)"', source):
        ui = _ok(check_id, "ok msg", _ok_params).ui
        assert ui is not None, check_id
        emitted[ui["message"]["key"]] = ui["message"]["params"]
    refreshed = _ok(
        "index-fresh",
        "refreshed",
        _ok_params,
        ui_key="core.diag.doctor.index-fresh.refreshed",
    ).ui
    assert refreshed is not None
    emitted[refreshed["message"]["key"]] = refreshed["message"]["params"]
    # checks / writes gate rows.
    for code in _FINDING_UI:
        finding = Finding(
            "FAIL", code, "notes/x.md", "raw message",
            {"field": "id", "keys": ["a"]},
        )
        ui = finding_ui(finding)
        assert ui is not None, code
        emitted[ui["message"]["key"]] = ui["message"]["params"]
        assert _gate_rows([finding])[0]["ui"] == ui
    # generated todos.
    for kind in ("decision-proposed", "ev-unlabelled", "plan-awaiting-approval"):
        item = {
            "source": "derived", "kind": kind, "ref": "DSN-0001",
            "decisions": ["DSN-0001"],
        }
        ui = _generated_todo_ui(item)
        assert ui is not None, kind
        emitted[ui["message"]["key"]] = ui["message"]["params"]
    # storage preview conflicts.
    emitted["core.diag.storage.conflicts"] = {"count": 2}
    return emitted


def test_doctor_ui_is_additive_and_preserves_existing_fields():
    warn = _list_check(
        "sync-conflicts", ["a.md", "b.md"], "ok text", "warn text", "fix it"
    )
    shown = warn.as_dict(full=False)
    assert shown["message"] == "2 warn text"
    assert shown["remediation"] == "fix it"
    assert shown["count"] == 2
    assert shown["items"] == ["a.md", "b.md"]
    assert shown["ui"] == {
        "message": {"key": "core.diag.doctor.sync-conflicts", "params": {"count": 2}}
    }

    ok = _list_check("sync-conflicts", [], "ok text", "warn text", "fix it")
    assert ok.as_dict(full=True)["message"] == "ok text"
    assert (
        ok.as_dict(full=True)["ui"]["message"]["key"]
        == "core.diag.doctor.sync-conflicts.ok"
    )

    # A plain check (the CLI's usual shape) carries no ui key at all.
    plain = Check("pyyaml", "ok", "PyYAML is installed").as_dict(full=False)
    assert "ui" not in plain
    assert set(plain) == {"id", "status", "message", "remediation", "count", "items"}


def test_finding_ui_keeps_message_and_gate_rows_unchanged():
    finding = Finding(
        "FAIL", "SCHEMA.MISSING_FIELD", "notes/x.md",
        "missing required field `id` (str)", {"field": "id"}
    )
    rows = _gate_rows([finding])
    assert rows[0]["code"] == "SCHEMA.MISSING_FIELD"
    assert rows[0]["message"] == "missing required field `id` (str)"
    assert rows[0]["ok"] is False
    assert rows[0]["ui"]["message"]["params"] == {"field": "id"}
    # Non-curated codes emit nothing: the GUI shows the raw message.
    other = Finding("FAIL", "LINK.UNRESOLVED", "notes/x.md", "raw text", {})
    assert finding_ui(other) is None
    assert "ui" not in _gate_rows([other])[0]


def test_generated_todo_ui_and_manual_text_untouched():
    derived = {"source": "derived", "kind": "ev-unlabelled", "ref": "EV-001"}
    ui = _generated_todo_ui(derived)
    assert ui == {
        "message": {
            "key": "core.diag.todo.ev-unlabelled",
            "params": {"ref": "EV-001"},
        }
    }

    # Manual items are user-authored: no ui metadata, text byte-identical.
    manual = _manual_item(
        {
            "id": "manual:1",
            "owner": "user",
            "text": "手动写的一条待办：联系实验室。",
            "plan": "PLAN-1",
            "state": "open",
            "due": None,
            "by": None,
            "version": 3,
            "done_on": None,
            "dropped_on": None,
            "drop_reason": None,
        }
    )
    assert manual["message"] == "手动写的一条待办：联系实验室。"
    assert "ui" not in manual
    assert _generated_todo_ui(manual) is None


def test_gate_failed_envelope_unchanged():
    error = gate_failed(
        "closing is blocked",
        [{"code": "LIFE.X", "ok": False, "message": "nope"}],
    )
    assert error.code == "GATE_FAILED"
    assert error.message == "closing is blocked"
    assert error.details["gates"] == [
        {"code": "LIFE.X", "ok": False, "message": "nope"}
    ]


def test_storage_conflicts_ui_key_is_emitted_by_the_planner():
    source = (STATIC_DIR.parent / "storage.py").read_text(encoding="utf-8")
    assert '"key": "core.diag.storage.conflicts"' in source
    assert '"conflicts": sorted(set(inv.conflicts))' in source


def test_every_emitted_ui_key_exists_in_en_and_zh_with_matching_placeholders():
    en = _catalog("en")
    zh = _catalog("zh")
    emitted = _emitted_keys()
    assert emitted, "backend emitted no ui keys"
    for key, params in emitted.items():
        assert key in en, f"{key} missing from i18n-core-en.js"
        assert key in zh, f"{key} missing from i18n-core-zh.js"
        assert _placeholders(en[key]) == _placeholders(zh[key]), key
        # Example params must satisfy every placeholder the templates declare.
        assert _placeholders(en[key]) <= set(params), (key, params)


def test_doctor_ok_checks_carry_additive_ui_metadata():
    # The standard _ok() states localize in the GUI from `ui` alone; the
    # existing message/remediation fields are byte-identical.
    ok = _ok("pyyaml", "PyYAML is installed")
    shown = ok.as_dict(full=False)
    assert shown["message"] == "PyYAML is installed"
    assert shown["remediation"] is None
    assert shown["ui"] == {
        "message": {"key": "core.diag.doctor.pyyaml.ok", "params": {}}
    }
    refreshed = _ok(
        "index-fresh",
        "refreshed now: 3 file(s) changed, 12 ms",
        {"changed": 3, "elapsed": 12},
        ui_key="core.diag.doctor.index-fresh.refreshed",
    )
    assert refreshed.as_dict(full=True)["ui"]["message"] == {
        "key": "core.diag.doctor.index-fresh.refreshed",
        "params": {"changed": 3, "elapsed": 12},
    }


def test_doctor_module_has_no_other_ui_emitters():
    # Guard against drift: the doctor ids in the catalogs are exactly the
    # _list_check ids in doctor.py (both states), every _ok() id (.ok), and
    # the refreshed-index variant.
    en = _catalog("en")
    doctor_keys = {k for k in en if k.startswith("core.diag.doctor.")}
    source = (STATIC_DIR.parent / "doctor.py").read_text(encoding="utf-8")
    ids = set(re.findall(r'_list_check\(\s*"([^"]+)"', source))
    ok_ids = set(re.findall(r'_ok\(\s*"([^"]+)"', source))
    assert doctor_keys == (
        {f"core.diag.doctor.{i}" for i in ids}
        | {f"core.diag.doctor.{i}.ok" for i in ids}
        | {f"core.diag.doctor.{i}.ok" for i in ok_ids}
        | {"core.diag.doctor.index-fresh.refreshed"}
    )


def test_core_catalogs_have_no_cjk_in_en_and_pure_placeholders():
    en = _catalog("en")
    assert not re.search(r"[\u4e00-\u9fff]", json.dumps(en, ensure_ascii=False))
    zh = _catalog("zh")
    assert set(en) == set(zh)
    for key in en:
        assert _placeholders(en[key]) == _placeholders(zh[key]), key
    assert doctor_mod is not None and storage_mod is not None
