"""The template of a methodology document: seven sections, edited in Settings like
the others, given to an agent by `methodology doc template` with the writing notes
and the user's rules. Publishing does not check it. All content is invented."""

import json
import re

import pytest
from test_batches import TOPIC, World, run
from test_writing_rules import PROJECT, RULE
from test_writing_rules import World as Page
from writekit import invoke

SECTIONS = [
    "1. Introduction", "2. Preliminary", "3. The Idea", "4. Main Conclusion",
    "5. Discussion and Future Work", "6. Appendix", "7. Changes",
]  # fmt: skip
AUTHOR = "- Model: m\n- Dispatcher: main\n- Date: 2026-12-03\n- Status: draft\n"
OWN = """<!-- template-doc:start -->
> Say it in one page.
<!-- template-doc:end -->
- 模型：{{model}}
- 派发者：{{dispatcher}}
- 日期：{{date}}
- 状态：草稿

# {{title}}

## 1 背景
"""


def given():
    result = invoke("methodology", "doc", "template", "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)["data"]


def headings(text):
    return re.findall(r"^## (.+)$", text, re.M)


@pytest.fixture
def page(tmp_path):
    return Page(tmp_path)


def entry(page):
    rows = page.client.get(f"{PROJECT}/templates").json()["data"]["templates"]
    return next(r for r in rows if r["id"] == "methodology")


def save(page, text, code=200, action="save"):
    response = page.client.post(
        f"{PROJECT}/templates",
        headers=page.headers,
        json={
            "action": action, "id": "methodology", "scope": "global", "text": text,
            "expectedVersion": entry(page)["files"]["global"]["version"],
        },
    )  # fmt: skip
    assert response.status_code == code, response.text
    return response.json()


def test_the_builtin_template_has_seven_sections(page):
    data = given()
    assert headings(data["markdown"]) == SECTIONS
    assert "template-doc" not in data["markdown"]
    # The author block is there to fill in; the date is known.
    assert "{{title}}" in data["markdown"] and "{{model}}" in data["markdown"]
    assert "{{date}}" not in data["markdown"]
    notes = data["writing"]["template"]
    assert "20,000 characters" in notes and "\\tag{1}" in notes
    assert data["writing"]["rules"] == []


def test_it_gives_the_users_writing_rules(page):
    page.post(text=RULE)
    assert given()["writing"]["rules"] == [RULE]
    plain = invoke("methodology", "doc", "template")
    assert plain.exit_code == 0, plain.output
    for part in (RULE, "20,000 characters", "## 3. The Idea"):
        assert part in plain.stdout


def test_the_user_edits_it_in_settings(page):
    assert entry(page)["variables"] == ["title", "model", "dispatcher", "date"]
    save(page, OWN)
    data = given()
    assert headings(data["markdown"]) == ["1 背景"]
    assert data["writing"]["template"] == "Say it in one page."
    shown = save(page, OWN, action="preview")["data"]["text"]
    assert "Say it in one page" not in shown and "{{" not in shown


@pytest.mark.parametrize(
    ("was", "now", "said"),
    [
        ("- 模型：{{model}}\n", "", "author block"),
        ("# {{title}}", "# Notes", "{{title}}"),
        ("## 1 背景", "## 1 {{topic}}", "{{topic}}"),
    ],
)
def test_a_template_that_could_not_be_published_is_refused(page, was, now, said):
    error = save(page, OWN.replace(was, now), code=422)["error"]
    assert error["code"] == "TEMPLATE_INVALID" and said in error["message"]


def test_a_document_with_another_outline_is_published_without_a_warning(tmp_path):
    world = World(tmp_path)
    draft = tmp_path / "design.md"
    draft.write_text(f"# Design record\n\n{AUTHOR}\n## 1 Network\n\nTwo layers.\n")
    done = run("doc", "new", "--topic", TOPIC, "--slug", "design", "--title",
               "Design record", "--from", str(draft), "--agent", "model-x",
               "--apply")  # fmt: skip
    assert done["warnings"] == [] and world


def test_the_old_outline_commands_are_gone():
    assert invoke("methodology", "summary", "scaffold").exit_code == 2
