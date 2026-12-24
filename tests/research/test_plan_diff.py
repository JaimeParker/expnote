"""What `plan_diff` detects between two PLAN texts."""

import pytest

from expnote.research.plan_diff import cites, flagged, known_ids, plan_diff

PLAN = """# Method A vs baseline

## 1. Rules

| Id | Rule | Threshold |
|---|---|---|
| R1 | Method A beats the baseline | ≥ 5% |
| R2 | The runs are stable | 3 seeds |

## 2. Questions

- **Q1.** Does method A help?
  - Read it from the curve.
- Q2: Is it stable?

## 3. Background

The first paragraph runs over
some lines with a tpyo.

The step size is 1e-3 and the offset -0.1.

```
steps = 100
```
"""


def diff(old, new):
    assert PLAN.count(old) == 1
    return plan_diff(PLAN, PLAN.replace(old, new))


def test_a_change_that_names_no_id_is_unmapped():
    ruled = PLAN + "\n## Extra\n\n- R9: at least 3 seeds.\n"
    named = plan_diff(ruled, ruled.replace("3 seeds.", "4 seeds."))
    assert named["ids"] == ["R9"] and named["unmapped"] is False
    both = plan_diff(ruled, ruled.replace("3 seeds.", "4 seeds.") + "\nAt most 5.\n")
    assert both["ids"] == ["R9"] and both["unmapped"] is True


def test_the_excerpt_of_a_long_paragraph_is_centred_on_each_change():
    long = " ".join(["filler"] * 80)
    old = f"{long} at least 3 seeds {long}\n\nKept.\n\n{long} below 7 {long}\n"
    new = old.replace("3 seeds", "4 seeds").replace("below 7", "below 8")
    first, second = plan_diff(old, new)["lines"]
    assert "3 seeds" in first["before"] and "4 seeds" in first["after"]
    assert "below 7" in second["before"] and "below 8" in second["after"]


def test_same_text():
    empty = {"ids": [], "tables": [], "lines": [], "unmapped": False,
             "sections": []}  # fmt: skip
    for text in (PLAN, PLAN.replace("\n", "\r\n")):
        changed = plan_diff(PLAN, text)
        assert changed.pop("digest") and changed == empty


@pytest.mark.parametrize(
    "old, new",
    [
        ("| R2 | The runs are stable | 3 seeds |",
         "| R2   | The runs are stable |  3 seeds   |"),
        ("|---|---|---|", "|:---|:---:|---:|"),
        ("over\nsome lines", "over some\nlines"),
    ],
)  # fmt: skip
def test_reflow_is_no_change(old, new):
    changed = diff(old, new)
    assert not flagged(changed) and changed["sections"] == []


def test_plain_wording_is_not_flagged():
    changed = diff("tpyo", "typo")
    assert changed["sections"] == ["3. Background"] and not flagged(changed)
    text = PLAN + "\n## 4. Related work\n\nOthers wrote about this.\n"
    changed = plan_diff(text, text.replace("4. Related", "4. Earlier"))
    assert changed["sections"] == ["4. Related work", "4. Earlier work"]
    assert not flagged(changed)
    moved = text.replace("Others wrote", "Hello.\n\nOthers wrote")
    assert not flagged(plan_diff(text, moved))


@pytest.mark.parametrize(
    "old, new, ids",
    [
        ("≥ 5%", "≥ 8%", ["R1"]),
        ("≥ 5%", "≤ 5%", ["R1"]),
        ("| R2 | The runs are stable | 3 seeds |\n", "", ["R2"]),
        ("| R2 |", "| R3 |", ["R2", "R3"]),
        ("Does method A help?", "Does method A hurt?", ["Q1"]),
        ("from the curve", "from the table", ["Q1"]),  # below the item of Q1
        ("Is it stable?", "Was it stable?", ["Q2"]),
    ],
)
def test_rule_and_question_ids(old, new, ids):
    changed = diff(old, new)
    assert changed["ids"] == ids and flagged(changed)
    assert changed["tables"] == (["1. Rules"] if ids[0][0] == "R" else [])


@pytest.mark.parametrize(
    "old, new",
    [("1e-3", "1e3"), ("1e-3", "2e-3"), ("-0.1", "0.1"), ("steps = 100", "steps = 200"),
     ("The step size is 1e-3 and the offset -0.1.\n", "")],
)  # fmt: skip
def test_numbers_in_prose_and_code(old, new):
    changed = diff(old, new)
    assert changed["ids"] == [] and len(changed["lines"]) == 1
    assert changed["lines"][0]["section"] == "3. Background"
    assert {"number", "code"} & set(changed["lines"][0]["why"])


def test_a_dash_is_no_change_and_a_moved_number_is():
    assert not flagged(diff("-0.1", "−0.1"))
    paragraph = "The step size is 1e-3 and the offset -0.1.\n\n"
    moved = PLAN.replace(paragraph, "").replace(
        "## 3. Background\n\n", "## 3. Background\n\n" + paragraph
    )
    changed = plan_diff(PLAN, moved)
    assert changed["sections"] == ["3. Background"] and flagged(changed)


def test_section_named_by_an_id():
    text = "### R4 Stopping\n\nStop when it is flat.\n\n### Other\n\nText.\n"
    changed = plan_diff(text, text.replace("flat", "level"))
    assert changed["ids"] == ["R4"]
    assert plan_diff(text, text.replace("Text.", "Words."))["ids"] == []


def test_chinese_plan():
    text = (
        "## 1. 规则\n\n| 编号 | 规则 | 阈值 |\n|---|---|---|\n"
        "| **R1** | 方法 A 更好 | 5 |\n\n"
        "## 2. 背景\n\n这一段有错别字。\n\n用了３个种子。\n"
    )  # fmt: skip
    changed = plan_diff(text, text.replace("| 5 |", "| 6 |"))
    assert changed["ids"] == ["R1"] and changed["tables"] == ["1. 规则"]
    changed = plan_diff(text, text.replace("错别字", "错字"))
    assert changed["sections"] == ["2. 背景"] and not flagged(changed)
    assert not flagged(plan_diff(text, text.replace("３", "3")))
    assert plan_diff(text, text.replace("３", "4"))["lines"]


def test_text_without_ids_and_duplicate_headings():
    text = "# A\n\nwords\n\n# A\n\n| x |\n|---|\n| y |\n"
    assert not flagged(plan_diff(text, text.replace("words", "other")))
    changed = plan_diff(text, text.replace("| y |", "| z |"))
    assert changed["ids"] == [] and changed["tables"] == changed["sections"] == ["A"]
    (line,) = changed["lines"]
    assert (line["before"], line["after"]) == ("| y |", "| z |")


# A change of what a rule says, in every form a plan may write it.
@pytest.mark.parametrize(
    "before, after",
    [
        (r"Pass if $x \ge 0.5$ holds.", r"Pass if $x \le 0.5$ holds."),
        ("Pass if 0.1 < CI.", "Pass if 0.1 > CI."),
        ("Pass if $a > b$.", "Pass if $a < b$."),
        ("The value $a + b$ counts.", "The value $a - b$ counts."),
        ("```\nif a > b: ok\n```", "```\nif a < b: ok\n```"),
        ("Use at least 3 seeds.", "Use at most 3 seeds."),
        ("Use at least three seeds.", "Use at least four seeds."),
        ("Train 10 seeds.", "Train 10 steps."),
        ("tau is .5", "tau is 5"),
        ("value 10^3", "value 10^-3"),
        ("value 10³", "value 103"),
        (r"\frac{1}{2}", r"\frac{2}{1}"),
        ("Rule R1: pass if all runs win.", "Rule R1: pass if any run wins."),
        ("By rule R1 the curve rises.", "By rule R1 the curve falls."),
        ("规则 R1：曲线上升才算数。", "规则 R1：曲线下降才算数。"),
        ("规则1：曲线上升才算数。", "规则1：曲线下降才算数。"),
        ("规则一：全部运行都好。", "规则一：任一运行就好。"),
        ("至少三个种子", "至少两个种子"),
        ("用三个种子", "用两个种子"),
        ("> R1: the curve rises.", "> R1: the curve falls."),
        ("> [!note]\n> R1: the curve rises.", "> [!note]\n> R1: the curve falls."),
        ("- [ ] R1: rises", "- [ ] R1: falls"),
        ("Rules:\nR1: it rises\nR2: it falls", "Rules:\nR1: it bends\nR2: it falls"),
        ("Ｒ1: rises", "Ｒ1: falls"),
        ("RULE1: rises", "RULE1: falls"),
        ("R-1: rises", "R-1: falls"),
        ("> | a | rises |", "> | a | falls |"),
        ("Id | Text\n--- | ---\na | rises", "Id | Text\n--- | ---\na | falls"),
        ("<tr><td>a</td><td>rises</td></tr>", "<tr><td>a</td><td>falls</td></tr>"),
        ("<table>\n<tr><td>\nrises\n</td></tr>\n</table>",
         "<table>\n<tr><td>\nfalls\n</td></tr>\n</table>"),
        ("| R1 | x |\n|---|---|\n| a | y |", "| R1 | x |\n|---|---|\n| a | z |"),
        ("```\n| R1 | a |\n```", "| R1 | a |"),
        ("Then the verdict is inconclusive.", "Then the verdict is supported."),
        ("It does not count.", "It does count."),
        ("## Pass if\n\nit rises\n\n## Fail if\n\nit bends",
         "## Pass if\n\nit bends\n\n## Fail if\n\nit rises"),
        ("## A\n\nit rises\n\n## B\n\nit bends",
         "## A\n\nit bends\n\n## B\n\nit rises"),
        ("## Pass\n\n| a |\n|---|\n| x |\n\n## Fail\n\n| a |\n|---|\n| y |",
         "## Pass\n\n| a |\n|---|\n| y |\n\n## Fail\n\n| a |\n|---|\n| x |"),
        ("## In force\n\ngo to 5", "## Withdrawn\n\ngo to 5"),
        ("## 10 seeds\n\nText.", "## 20 seeds\n\nText."),
        ("go to 5", "~~go to 5~~"),
        ("Text.", "~~Text.~~"),
        ("Text.", "<!-- Text. -->"),
        ("A\n\nText.\n\nB", "A\n\n<!--\n\nText.\n\n-->\n\nB"),
    ],
)  # fmt: skip
def test_a_changed_rule_is_flagged_in_any_form(before, after):
    for old, new in ((before, after), (after, before)):
        changed = plan_diff(f"# Plan\n\n{old}\n", f"# Plan\n\n{new}\n")
        assert flagged(changed), changed
        assert changed["lines"] and changed["lines"][0]["why"]


def test_every_change_in_a_rule_section_is_flagged():
    text = (
        "# Plan\n\nHello there.\n\n## Method\n\nWe look.\n\n### Table\n\n| a |\n|---|\n"
        "| b |\n\n### Prose\n\nWe listen.\n\n## Judging\n\nR1: it rises\n\nWe wait.\n\n"
        "## Fail if\n\nWe sleep.\n\n## Notes\n\nWe eat.\n"
    )
    for word, hit in {
        "look": True, "listen": True, "wait": True, "sleep": True,
        "eat": False, "there": False,
    }.items():  # fmt: skip
        changed = plan_diff(text, text.replace(word, "other"))
        assert flagged(changed) is hit, word
        if hit:
            assert "section" in changed["lines"][0]["why"]


def test_a_changed_heading_or_comment_changes_the_rules_below():
    text = "## Rules in force\n\nR1: it rises\n"
    changed = plan_diff(text, text.replace("in force", "of old"))
    assert changed["ids"] == ["R1"] and "heading" in changed["lines"][0]["why"]
    assert plan_diff(text, text.replace("R1: it rises", "<!--\n\nR1: it rises\n\n-->"))[
        "ids"
    ] == ["R1"]
    table = "| Id | At least |\n|---|---|\n| R1 | 5 |\n"
    assert plan_diff(table, table.replace("least", "most"))["ids"] == ["R1"]


def test_a_long_line_shows_where_it_differs():
    start = "word " * 100
    (line,) = plan_diff(f"R1: {start}one", f"R1: {start}two")["lines"]
    assert line["before"].endswith("one") and line["after"].endswith("two")


def test_cites_and_known_ids():
    assert cites("见规则R1，以及 R10 与 PLAN-R2", ["R1", "R2", "R3"]) == ["R1"]
    assert known_ids(PLAN) == ["Q1", "Q2", "R1", "R2"]
    assert cites("as R-1 says", ["R1"]) == ["R1"]
    assert known_ids("See R3.\n\nR-1: it rises\n\nDEC-0001 says so.") == ["R1"]


BACKGROUND = "# Plan\n\n## Background\n\n{}\n"


@pytest.mark.parametrize(
    "before, after, hit",
    [
        # A typo elsewhere in a paragraph with numbers and deciding words.
        ("In 2020 it was not clear whether, dear raeder, 5% matters to the reader.",
         "In 2020 it was not clear whether, dear reader, 5% matters to the reader.",
         False),
        ("前人在 2020 年用了 10 个种子，结论不一致。这里有一个错别字，后来改正了。",
         "前人在 2020 年用了 10 个种子，结论不一致。这里有一个错字，后来改正了。",
         False),
        ("The curve $a > b$ is discused in the text.",
         "The curve $a > b$ is discussed in the text.", False),
        ("~~Old~~ words stay here with a tpyo.", "~~Old~~ words stay here with a typo.",
         False),
        ("It ran for 5 days.", "It ran for 5 days. We liked the colours.", False),
        # A change in or next to one.
        ("We trained 10 seeds in all.", "We trained 10 steps in all.", True),
        ("We trained **10** seeds.", "We trained **10** steps.", True),
        ("一共训练了 10 个种子。", "一共训练了 10 个步骤。", True),
        ("The step is .5 here.", "The step is 5 here.", True),
        ("The offset is -0.1 here.", "The offset is 0.1 here.", True),
        ("The sum $a + b$ is used.", "The sum $a - b$ is used.", True),
        ("The sum a + b is used.", "The sum a - b is used.", True),
        ("The verdict is inconclusive here.", "The verdict is supported here.", True),
        ("We use at least some runs.", "We use at most some runs.", True),
        ("We use at least some runs.", "We use roughly some runs.", True),
        ("训练至少几轮。", "训练至多几轮。", True),
        ("It does not help the runs.", "It does help the runs.", True),
        ("The mean return is shown.", "The median return is shown.", True),
        ("Go up to there.", "Go down to there.", True),
        ("Hello there.", "Hello there.\n\nThe limit is 5.", True),
        ("Hello there.", "Hello there.\n\nMore words follow.".replace("More", "Some"),
         False),
        ("version 1. 5 runs", "version 1.5 runs", True),
    ],
)  # fmt: skip
def test_background_is_flagged_for_what_changed_in_it(before, after, hit):
    for old, new in ((before, after), (after, before)):
        changed = plan_diff(BACKGROUND.format(old), BACKGROUND.format(new))
        assert flagged(changed) is hit, changed["lines"]
        for line in changed["lines"]:
            assert line["before"] != line["after"]


@pytest.mark.parametrize(
    "before, after",
    [
        # A heading inserted above, or taken away from, a sentence of a rule section.
        ("## Rules\n\nWe look.\n\nWe listen.",
         "## Rules\n\nWe look.\n\n## Side remarks\n\nWe listen."),
        ("## Rules\n\nWe look.\n\n### Extra\n\nWe listen.",
         "## Rules\n\nWe look.\n\n## Extra\n\nWe listen."),
        ("## Rules\n\nWe look.", "## Notes\n\nWe look."),
        ("Rules\n-----\n\nWe look.", "Rules\n-----\n\nWe listen."),
        ("Intro\n=====\n\nRules\n-----\n\nWe look.",
         "Intro\n=====\n\nRules\n-----\n\nWe listen."),
        ("**Rules**\n\nWe look.", "**Rules**\n\nWe listen."),
        ("**Rules:**\nWe look.", "**Rules:**\nWe listen."),
        ("## Rules\n\n1. use A\n2. use B", "## Rules\n\n2. use A\n1. use B"),
        ("## Rules\n\n1. use A\n2. use B", "## Rules\n\n1. use B\n2. use A"),
        ("## Evaluation\n\nWe look.", "## Evaluation\n\nWe listen."),
        ("## Metrics\n\nWe look.", "## Metrics\n\nWe listen."),
        ("## 评价标准\n\n看曲线。", "## 评价标准\n\n看表格。"),
        ("## 指标口径\n\n看曲线。", "## 指标口径\n\n看表格。"),
    ],
)  # fmt: skip
def test_a_rule_section_cannot_lose_or_change_content_unseen(before, after):
    text = "# Plan\n\n## Background\n\nHello.\n\n{}\n"
    for old, new in ((before, after), (after, before)):
        assert flagged(plan_diff(text.format(old), text.format(new)))


def test_headings_that_are_none():
    plain = "# Plan\n\n## Notes\n\n{}\n"
    for old, new in (
        ("**This rule is a bold sentence.**\n\nWe look.",) * 2,
        ("- a rule\n---\n\nWe look.",) * 2,
    ):
        new = new.replace("We look", "We listen")
        assert not flagged(plan_diff(plain.format(old), plain.format(new)))
    # Numbers of a list outside the rules, and a full rewrite of its bullets.
    listed = plain.format("1. use A\n2. use B")
    assert not flagged(plan_diff(listed, plain.format("2. use A\n1. use B")))


def test_the_digest_covers_the_full_texts():
    long = " ".join(f"word{i}" for i in range(80))
    row = f"| R1 | {long} | {{}} |\n| R2 | {{}} |"
    base = "| Id | Rule |\n|---|---|\n" + row
    old = base.format("5", "3 seeds")
    one, two = (
        plan_diff(old, base.format("5", seeds).replace("word0 ", "other "))
        for seeds in ("4 seeds", "1 seeds")
    )
    assert one["ids"] == two["ids"] and one["lines"] == two["lines"]
    assert one["digest"] != two["digest"]


def test_a_question_section_is_read_like_other_text():
    text = (
        "# 计划\n\n## 1. 问题\n\n前人的工作用了 10 个种子，这里有一个错别字，大家看看。"
        "\n\n"
        "- Q1：方法 A 有帮助吗？\n\n| Q2 | 是否稳定 |\n|---|---|\n| Q3 | 是否快 |\n\n"
        "## 2. 规则\n\n看曲线。\n"
    )  # fmt: skip
    for title in ("1. 问题", "背景与问题", "Questions", "1. Open questions"):
        body = text.replace("1. 问题", title)
        assert not flagged(plan_diff(body, body.replace("错别字", "错字"))), title
        asked = plan_diff(body, body.replace("有帮助吗", "有害吗"))
        assert asked["ids"] == ["Q1"] and flagged(asked)
        assert plan_diff(body, body.replace("是否快", "是否慢"))["ids"] == ["Q3"]
        assert flagged(plan_diff(body, body.replace("看曲线", "看表格")))
    # Rules inside, or in the title, are rules.
    for title in ("问题与判据", "Questions and rules"):
        body = text.replace("1. 问题", title)
        assert flagged(plan_diff(body, body.replace("错别字", "错字"))), title
    nested = text.replace("前人的", "### 判据\n\n前人的")
    assert flagged(plan_diff(nested, nested.replace("错别字", "错字")))


@pytest.mark.parametrize(
    "before, after, hit",
    [
        ("We look at taskname-medium-v2 here.", "We look at othertask-medium-v2 here.",
         True),
        ("We look at task_small here.", "We look at task_large here.", True),
        ("We compare with ABC-N here.", "We compare with XYZ here.", True),
        ("We compare with ABC here.", "We compare with XYZ here.", True),
        ("We load `runner` here.", "We load `walker` here.", True),
        ("We look at taskv here.", "We look at taskv2 here.", True),
        ("We look at method A here.", "We look at method B here.", True),
        ("范围是方法 A 的曲线。", "范围是方法 B 的曲线。", True),
        ("范围是 ABC 的曲线。", "范围是 XYZ 的曲线。", True),
        # A name next to the change is no change of the name.
        ("We look at task-medium-v2 heer.", "We look at task-medium-v2 here.", False),
        ("The curves of ABC look nise.", "The curves of ABC look nice.", False),
        ("The curves look nise.", "The curves look nice.", False),
        ("范围是 ABC 的取线。", "范围是 ABC 的曲线。", False),
    ],
)  # fmt: skip
def test_a_changed_name_is_flagged(before, after, hit):
    for old, new in ((before, after), (after, before)):
        changed = plan_diff(BACKGROUND.format(old), BACKGROUND.format(new))
        assert flagged(changed) is hit, changed["lines"]
        assert not hit or "name" in changed["lines"][0]["why"]
