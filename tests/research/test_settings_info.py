"""GET /api/research/settings-info: what the Settings page shows read-only."""

from __future__ import annotations

from fastapi.testclient import TestClient
from test_gui import make_client, world  # noqa: F401 - fixture

from expnote.workspace import config_home, data_home

URL = "/api/research/settings-info"
TOP = {"about", "agents", "home", "project", "semantic", "sources", "storage"}
KEY = "sk-settings-secret-123456"
PASSWORD = "webdav-password-654321"
USERNAME = "webdav-user-alice"


def local_client() -> TestClient:
    return TestClient(make_client().app, base_url="http://127.0.0.1:8812")


def rows(section) -> dict:
    return {row["id"]: row for row in section["rows"]}


def read(client, **params):
    response = client.get(URL, params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_shape_values_and_the_command_that_changes_each(world):  # noqa: F811
    data = read(local_client(), project="mockid")
    assert set(data) == TOP
    project = data["project"]
    assert (project["id"], project["available"]) == ("mockid", True)
    values = rows(project)
    for ident in (
        "id", "name", "vaultRoot", "projectDir", "materialDir", "discussionsRoot",
        "layout", "carrier", "evidenceStorage", "resultStorage", "profileNote",
        "workspaces", "quietWindowSeconds",
    ):  # fmt: skip
        assert ident in values, ident
    assert values["vaultRoot"]["change"] == {
        "command": "expnote project rebind mockid --vault-root <path>"
    }
    assert values["quietWindowSeconds"]["change"]["file"].endswith("projects.toml")
    assert set(rows(data["agents"])) == {"signatures"}
    assert rows(data["agents"])["signatures"]["source"] == "default"
    assert "--apply" in rows(data["agents"])["signatures"]["change"]["command"]
    assert set(rows(data["sources"])) == {
        "discussionsRoot", "exportDir", "externalRoots", "mediaRoots",
    }  # fmt: skip
    assert set(rows(data["semantic"])) >= {"enabled", "provider", "model", "keyPresent"}
    assert rows(data["semantic"])["keyPresent"]["value"] is False
    about = rows(data["about"])
    assert about["configHome"]["value"] == str(config_home())
    assert about["dataHome"]["value"] == str(data_home())
    assert about["diagnostics"]["change"] == {"command": "expnote doctor"}
    assert str(config_home() / "research-layout.toml") in data["storage"]["typography"]


def test_output_is_deterministic_and_reading_writes_nothing(world):  # noqa: F811
    client = local_client()
    before = sorted(p for p in data_home().rglob("*.sqlite"))
    first = client.get(URL, params={"project": "mockid"})
    second = client.get(URL, params={"project": "mockid"})
    assert first.content == second.content
    assert sorted(p for p in data_home().rglob("*.sqlite")) == before


def test_without_a_project_parameter_the_active_project_is_described(world):  # noqa: F811
    assert read(local_client())["project"]["id"] == "mockid"


def test_without_a_registry_there_is_no_project():
    data = read(local_client())
    assert data["project"] is None and data["agents"] is None
    assert set(rows(data["sources"])) == {"externalRoots", "mediaRoots"}


def test_an_unknown_project_is_not_found(world):  # noqa: F811
    response = local_client().get(URL, params={"project": "nope"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_only_the_local_user_may_read(world):  # noqa: F811
    app = make_client().app
    foreign = TestClient(app, base_url="http://evil.example")
    assert foreign.get(URL).status_code == 403
    client = local_client()
    refused = client.get(URL, headers={"Origin": "http://evil.example"})
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "FORBIDDEN_ORIGIN"


def test_no_secret_is_ever_returned(world, monkeypatch):  # noqa: F811
    config_home().mkdir(parents=True, exist_ok=True)
    key_file = config_home() / "semantic.key"
    key_file.write_text(KEY + "\n", encoding="utf-8")
    key_file.chmod(0o600)
    (config_home() / "semantic.toml").write_text(
        'enabled = true\nprovider = "qwen"\n', encoding="utf-8"
    )
    (config_home() / "backup.toml").write_text(
        'schema_version = 1\ndevice_id = "dev"\n[remote]\n'
        f'url = "https://dav.example.org/x/"\nusername = "{USERNAME}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("EXPNOTE_WEBDAV_PASSWORD", PASSWORD)
    response = local_client().get(URL, params={"project": "mockid"})
    data = response.json()["data"]
    assert rows(data["semantic"])["keyPresent"]["value"] is True
    assert rows(data["semantic"])["enabled"]["value"] is True
    for secret in (KEY, PASSWORD, USERNAME, "semantic.key"):
        assert secret not in response.text, secret
    # Settings > Backup names the account, and only where the password comes from.
    shown = local_client().get("/api/research/backup")
    assert shown.json()["data"]["url"] == "https://dav.example.org/x/"
    assert shown.json()["data"]["passwordSource"] == "env"
    assert PASSWORD not in shown.text

    # A hand-edited URL that carries credentials is refused, not echoed.
    (config_home() / "backup.toml").write_text(
        'schema_version = 1\ndevice_id = "dev"\n[remote]\n'
        f'url = "https://{USERNAME}:{PASSWORD}@dav.example.org/x/"\n',
        encoding="utf-8",
    )
    broken = local_client().get("/api/research/backup")
    assert broken.json()["error"]["code"] == "CONFIG_INVALID"
    assert PASSWORD not in broken.text and USERNAME not in broken.text


def test_the_settings_path_redirects_to_the_page_route(world):  # noqa: F811
    client = local_client()
    for path, target in (
        ("/research/settings", "/research/#/settings"),
        (
            "/research/settings/personal/appearance",
            "/research/#/settings/personal/appearance",
        ),
        ("/settings/project/overview", "/#/settings/project/overview"),
    ):  # fmt: skip
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 307, path
        assert response.headers["location"] == target
