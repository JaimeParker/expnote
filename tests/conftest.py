from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolated_expnote_home(tmp_path, monkeypatch):
    # Homes set by the caller (EXPNOTE_* win over XDG_*) must not leak in.
    monkeypatch.delenv("EXPNOTE_CONFIG_HOME", raising=False)
    monkeypatch.delenv("EXPNOTE_DATA_HOME", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".xdg-config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".xdg-data"))
