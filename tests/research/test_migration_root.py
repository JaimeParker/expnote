"""P4 verification for a project whose folder IS the vault root (plain folder)."""

from __future__ import annotations

from migkit import build_legacy_vault, full_run, init_project, migrate


def gates(body: dict) -> dict[str, dict]:
    return {g["gate"]: g for g in body["data"]["gates"]}


def test_body_preservation_runs_for_a_root_level_project(tmp_path):
    vault = build_legacy_vault(tmp_path, at_root=True)
    assert vault.proj == vault.root
    init_project(vault)
    full_run(vault)
    body = migrate("verify")
    table = gates(body)
    # notes were compared, not skipped by a "./" prefix that matches nothing
    assert table["7"]["status"] == "PASS", table["7"]
    compared = int(table["7"]["detail"].split(" notes")[0])
    assert compared > 0


def test_verify_catches_a_hand_edited_body_at_the_vault_root(tmp_path):
    vault = build_legacy_vault(tmp_path, at_root=True)
    init_project(vault)
    full_run(vault)
    path = vault.proj / "plans/PLAN-900A--demo.md"
    path.write_text(path.read_text("utf-8") + "\n手改的一段。\n", encoding="utf-8")
    body = migrate("verify")
    assert body["_exit"] == 1 and gates(body)["7"]["status"] == "FAIL"
    assert "PLAN-900A--demo.md" in gates(body)["7"]["items"][0]
