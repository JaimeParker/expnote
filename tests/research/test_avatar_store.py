"""The user's avatar store (`data_home()/user.sqlite`), its routes, the
bootstrap override map, the bundled logos and the Runs composer's intent."""

from __future__ import annotations

import html
import json
import re
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from expnote import user_store
from expnote.research import app_shell
from expnote.research.agent_products import PRODUCTS
from expnote.research.errors import ResearchError
from expnote.research.web_routes import create_research_app

ROOT = Path(__file__).resolve().parents[2]
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
JPEG = b"\xff\xd8\xff" + b"0" * 20
WEBP = b"RIFF0000WEBP" + b"0" * 20
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


@pytest.fixture(autouse=True)
def homes(monkeypatch, tmp_path):
    monkeypatch.setenv("EXPNOTE_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("EXPNOTE_CONFIG_HOME", str(tmp_path / "config"))
    return tmp_path


def test_store_types_limit_replace_delete():
    assert user_store.list_avatars() == {}
    assert user_store.get_avatar("user") is None
    assert not user_store.path().exists(), "reading creates nothing"
    for key, data, mime in [
        ("user", PNG, "image/png"),
        ("agent:codex", JPEG, "image/jpeg"),
        ("agent:pi", WEBP, "image/webp"),
    ]:
        assert user_store.put_avatar(key, data)["mime"] == mime
    first = user_store.list_avatars()["user"]
    user_store.put_avatar("user", JPEG)
    assert user_store.list_avatars()["user"] != first
    assert user_store.get_avatar("user")["mime"] == "image/jpeg"
    assert user_store.delete_avatar("user") is True
    assert user_store.delete_avatar("user") is False
    assert set(user_store.list_avatars()) == {"agent:codex", "agent:pi"}


@pytest.mark.parametrize(
    "key,data,code",
    [
        ("user", SVG, "AVATAR_BAD_TYPE"),
        ("user", b"GIF89a....", "AVATAR_BAD_TYPE"),
        ("user", PNG + b"0" * user_store.MAX_AVATAR_BYTES, "AVATAR_TOO_LARGE"),
        ("agent:../x", PNG, "USAGE_BAD_VALUE"),
        ("someone", PNG, "USAGE_BAD_VALUE"),
    ],
)
def test_store_refuses(key, data, code):
    with pytest.raises(ResearchError) as error:
        user_store.put_avatar(key, data)
    assert error.value.code == code
    assert user_store.list_avatars() == {}


def test_routes_and_write_protection():
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1")
    token = {"X-Expnote-Token": app.state.research.write_token}
    url = "/api/research/avatars/agent%3Acodex"
    assert client.put(url, content=PNG).status_code == 403
    assert client.delete(url).status_code == 403
    foreign = {**token, "Origin": "http://evil.example"}
    assert client.put(url, content=PNG, headers=foreign).status_code == 403
    assert client.get(url).status_code == 404

    assert client.put(url, content=SVG, headers=token).status_code == 415
    big = PNG + b"0" * user_store.MAX_AVATAR_BYTES
    assert client.put(url, content=big, headers=token).status_code == 413
    saved = client.put(url, content=PNG, headers=token)
    assert saved.status_code == 200
    sha = saved.json()["data"]["sha256"]
    assert client.get("/api/research/avatars").json()["data"]["avatars"] == {
        "agent:codex": sha
    }
    image = client.get(url)
    assert image.content == PNG
    assert image.headers["content-type"] == "image/png"
    assert image.headers["x-content-type-options"] == "nosniff"
    again = client.get(url, headers={"If-None-Match": image.headers["etag"]})
    assert again.status_code == 304

    meta = re.search(
        r'name="expnote-bootstrap" content="([^"]*)"', client.get("/research/").text
    )
    boot = json.loads(html.unescape(meta.group(1)))
    assert boot["avatars"] == {"agent:codex": sha}
    assert boot["agentProducts"] == PRODUCTS
    assert boot["agentLogos"]["claude-code"] == "claude-code.svg"

    assert client.delete(url, headers=token).json()["data"]["removed"] is True
    assert client.get(url).status_code == 404


def test_bundled_logos_are_served_attributed_and_packaged():
    logos = app_shell.bundled_logos()
    assert set(logos) == set(PRODUCTS), "every known product ships a mark"
    client = TestClient(create_research_app(), base_url="http://127.0.0.1")
    attribution = (app_shell.LOGO_DIR / "ATTRIBUTION.md").read_text(encoding="utf-8")
    for name in logos.values():
        response = client.get(f"/research/avatars/{name}")
        assert response.status_code == 200, name
        assert response.headers["content-type"].startswith("image/")
        assert f"`{name}`" in attribution
    assert client.get("/research/avatars/ATTRIBUTION.md").status_code == 404
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "expnote/research/static/avatars/**" in json.dumps(project)
