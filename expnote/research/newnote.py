"""Create Research notes with the selected Markdown templates."""

from __future__ import annotations

import json
import re
from pathlib import Path

from expnote.research import entities
from expnote.research.edits import edit_frontmatter, yaml_list, yaml_quote
from expnote.research.errors import ResearchError
from expnote.research.frontmatter import (
    FrontmatterError,
    load_frontmatter,
    split_frontmatter,
)
from expnote.research.model import Note
from expnote.research.snapshot import earlier_cycle_links
from expnote.research.textkit import fold, normalize_text
from expnote.research.view import ProjectView
from expnote.research.writeback import FileEdit
from expnote.research.writes import WritePlan, written_date

PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")
BAD_NAME_CHARS = re.compile(r'[/\\:*?"<>|#^\[\]\x00-\x1f]')
# Design 3.1: the suggested profile note name. Escapes keep module code free of
# project-language text; the name is a tool default, not a project constant.
PROFILE_NOTE_NAME = "expnote \u9879\u76ee\u914d\u7f6e.md"

DEFAULT_NAMES = {
    "plan": "{id}--{title}",
    "exec": "exec--{pid} {title}",
    "ev": "EV--{pid} {title}",
    "appendix": "appendix--{stem}",
    "res": "RES--{pid} {title}",
    "analysis": "Analysis--{title}",
}
DEFAULT_FOLDERS = {
    "discuss": "discussions",
    "plan": "plans",
    "exec": "ops",
    "ev": "evidence",
    "appendix": "ops",
    "res": "results",
    "analysis": "analyses",
}
DOC_MARKERS = ("<!-- template-doc:start -->", "<!-- template-doc:end -->")
BUILTIN_TEMPLATES = {
    "plan": """---
schema: 3
type: plan
id: "{{id}}"
title: "{{title}}"
status: draft
created: "{{date}}"
owner: ""
---
# {{id}}: {{title}}

## 1. Question

## 2. Scope

## 3. What to test

- **Q1**:

## 4. Read-out rules

### 4.1 Rules

| Rule | Question | Quantity and where it is read | Condition | Verdict wording |
|---|---|---|---|---|
| R1 | Q1 |  |  |  |

### 4.2 Figure labels

| Label column | Figure | Values | Used for |
|---|---|---|---|

## 5. Alternatives and prior evidence
""",
    "exec": """---
schema: 3
type: exec-plan
id: "{{id}}"
plan: "[[{{plan}}]]"
stage: "{{stage}}"
status: draft
created: "{{date}}"
servers: []
expnote_topic: ""
---
# Execution plan: {{plan_id}} {{title}}

Plan: [[{{plan}}]].

## 1. Setup

## 2. Materials and commands

## {{rules_heading}}

The rules, thresholds and verdicts are those of the plan, section 4; this section
fixes only how each one is computed.

| Rule | Data source | Window and aggregation | Script |
|---|---|---|---|
| R1 |  |  |  |

## 3. Risks and resources
""",
    "ev": """---
schema: 3
type: evidence
created: "{{date}}"
plan: "[[{{plan}}]]"
exec_plan: ""
question: ""
status: rendered
figures: []
runs: []
appendix: "[[{{appendix}}]]"
---
# {{ev}}

Answers (question and rule ids of the plan [[{{plan}}]]):

Numbers, run identity and provenance: see the appendix [[{{appendix}}]].

## Figures

## Endpoint table

## {{label_heading}}

| Run | Value |
|---|---|
| ... |  |

## {{observation_heading}}
""",
    "appendix": """---
schema: 3
type: evidence-appendix
created: "{{date}}"
parent: "[[{{ev}}]]"
plan: "[[{{plan}}]]"
runs: []
expnote_snapshot: ""
generated_by: ""
---
# {{appendix}}

Evidence page: [[{{ev}}]].

## Run identity

## Tables

## Checks
""",
    "res": """---
schema: 3
type: result
id: "{{id}}"
plan: "[[{{plan}}]]"
status: draft
evidence: []
decisions: []
reviewed_by: ""
created: "{{date}}"
---
# RES--{{plan_id}} {{title}}

## 1. Summary

## 2. Execution and deviations

## 3. Verdicts by rule

| Rule | Condition | Observed | Verdict | Evidence |
|---|---|---|---|---|
| R1 |  |  |  |  |

## 4. Interpretation

## 5. Exploratory analysis

## 6. Scope and limits
""",
    "analysis": """---
schema: 3
type: research-analysis
title: "{{title}}"
results: []
created: "{{date}}"
---
<!-- template-doc:start -->
> **How to write this page** (removed when the page is created). It reads like a
> robotics journal paper: the reader gets the answer first, then the terms, then
> the evidence.
>
> - **1. Introduction**: the background, the problem, and the conclusion in two or
>   three sentences, in words that need no definition.
> - **2. Preliminary**: every name, symbol and equation the page uses, defined
>   before its first use. A block equation carries a number, `$$ ... \\tag{1} $$`,
>   and the text cites it as "Eq. (1)".
> - **3. Main Conclusion**: one opening paragraph states the main conclusions.
>   Each subsection then takes one of them: its conclusion first, then the
>   evidence, then the limits. Prefer a schematic, and figures drawn from the
>   measured data; a caption says what is drawn and what it shows.
> - **4. Discussion and Future Work**: what this may change for existing methods,
>   and the questions still open.
> - **5. Appendix**: derivations and details the argument does not need.
> - **6. Changes**: what each version changed. Rewrite a passage that a comment
>   questions; do not append an answer to it.
<!-- template-doc:end -->
# {{title}}

## 1. Introduction

**Results compared**

| Result | Plan | Verdict/status |
|---|---|---|
{{results_table}}

## 2. Preliminary

### 2.1 Names and symbols

| Name or symbol | Meaning |
|---|---|
|  |  |

### 2.2 Equations

## 3. Main Conclusion

## 4. Discussion and Future Work

### 4.1 Consequences for existing methods

Link relevant DSN/RUL/QST/Blueprint items with [[...]].

### 4.2 Open questions

## 5. Appendix

## 6. Changes
""",
    "methodology": """<!-- template-doc:start -->
> **How to write a methodology document** (left out of the document). It studies or
> checks one idea and reads like a robotics journal paper: the answer first, then
> the terms, the idea, and the evidence. This outline is the default; a document
> that does something else (a design record, the state of a method) may have
> another one.
>
> - **Title**: the idea or the question, without a number.
> - **Author block**: the status is one sentence; how the text was checked goes to
>   the appendix.
> - **1. Introduction**: the problem with what is done now; the idea in one or two
>   sentences, with a link to where the user raised it; the questions to answer
>   (Q1, Q2, ..., usually four at most); and the conclusion in two or three
>   sentences: the idea holds, holds in part, does not hold, or the evidence does
>   not decide.
> - **2. Preliminary**: every name, symbol and equation the text uses, defined
>   before its first use. Start from the standard equations of the field and derive
>   the later ones from them. A block equation carries a number,
>   `$$ ... \\tag{1} $$`, and the text cites it as "Eq. (1)". Coin no names, and do
>   not give a standard symbol another meaning.
> - **3. The Idea**: what exactly is proposed, as equations or steps, with a
>   schematic; what it changes in the existing method and what it keeps; what it
>   assumes; and what would count for it and against it.
> - **4. Main Conclusion**: one opening paragraph answers whether the idea holds.
>   Each subsection then answers one question: its conclusion first, then the
>   evidence, then the limits. Say whether the evidence is a paper, a derivation, a
>   real training run or a toy experiment, and mark your own inference. A toy
>   experiment shows what was observed; it does not refute an idea. Prefer figures
>   drawn from real data.
> - **5. Discussion and Future Work**: which decisions in force this may change; what
>   the user has to decide, each with its options, their cost and your
>   recommendation, in the order in which one depends on another; what is still
>   unknown, and the smallest experiment that would show it.
> - **6. Appendix**: long derivations, tables of papers and numbers, sources, how the
>   text was checked. A long one becomes a supplement instead.
> - **7. Changes**: one entry per version. Rewrite a passage that a comment
>   questions; do not append an answer to it or head a section with it.
>
> Sections 1 to 5 together: about 20,000 characters at most. Move the rest to the
> appendix or to a supplement.
<!-- template-doc:end -->
# {{title}}

> - Model: {{model}}
> - Dispatcher: {{dispatcher}}
> - Date: {{date}}
> - Status: draft

## 1. Introduction

## 2. Preliminary

### 2.1 Names and symbols

| Name or symbol | Meaning |
|---|---|
|  |  |

### 2.2 Equations

## 3. The Idea

### 3.1 What is proposed

### 3.2 What differs from existing methods

### 3.3 Assumptions and criteria

## 4. Main Conclusion

## 5. Discussion and Future Work

### 5.1 Consequences for the current method

### 5.2 For the user to decide

### 5.3 Still unknown, and how to test it

## 6. Appendix

## 7. Changes
""",
}


def _section(profile, name: str) -> dict:
    value = profile.raw.get(name)
    return value if isinstance(value, dict) else {}


def names_for(profile) -> dict[str, str]:
    return {**DEFAULT_NAMES, **_section(profile, "names")}


def folders_for(profile) -> dict[str, str]:
    return {**DEFAULT_FOLDERS, **_section(profile, "folders")}


def format_name(pattern: str, **parts: str) -> str:
    try:
        return pattern.format(**parts)
    except (KeyError, IndexError):
        raise ResearchError(
            "PROFILE_INVALID",
            f"profile `names` pattern {pattern!r} uses an unknown placeholder",
            exit_code=6,
        ) from None


def check_name(stem: str) -> str:
    if not stem.strip() or BAD_NAME_CHARS.search(stem):
        raise ResearchError(
            "USAGE_BAD_NAME",
            f"{stem!r} is not a usable note name (no path or reserved characters)",
            exit_code=2,
            remediation='avoid / \\ : * ? " < > | # ^ [ ]',
        )
    return stem.strip()


def _doc_markers(profile) -> tuple[str, ...]:
    """The lines around a template's writing notes: the profile's, else the
    default pair (the built-in templates carry it)."""
    given = tuple(_section(profile, "templates").get("doc_markers") or ())
    return given if len(given) == 2 else DOC_MARKERS


def template_notes(context, kind: str) -> str:
    """The writing notes of the template a new page of `kind` is made from.
    They are left out of the page, so the command that creates it gives them."""
    from expnote.research.templates import active_text

    text = normalize_text(active_text(context, kind))
    for start, end in dict.fromkeys((_doc_markers(context.profile), DOC_MARKERS)):
        if start in text and end in text:
            block = text[text.index(start) + len(start) : text.index(end)]
            return "\n".join(
                line.removeprefix(">").removeprefix(" ")
                for line in block.strip("\n").split("\n")
            )
    return ""


def _strip_doc_block(text: str, markers: tuple[str, ...]) -> str:
    if len(markers) != 2 or markers[0] not in text or markers[1] not in text:
        return text
    start = text.index(markers[0])
    end = text.index(markers[1]) + len(markers[1])
    return text[:start].rstrip("\n") + "\n" + text[end:].lstrip("\n")


def _strip_marker_lines(text: str, markers: tuple[str, ...]) -> str:
    if not markers:
        return text
    kept = [ln for ln in text.split("\n") if not any(m in ln for m in markers)]
    return "\n".join(kept)


def render_template(
    view: ProjectView, kind: str, subs: dict[str, str]
) -> tuple[str, list[str]]:
    """Use the project's selected template for CLI creation and PLAN adoption."""
    from expnote.research.templates import active_text

    return render_template_text(
        view.profile, kind, active_text(view.context, kind), subs
    )


def render_template_text(
    profile, kind: str, template: str, subs: dict[str, str]
) -> tuple[str, list[str]]:
    """Render saved templates and unsaved drafts with the same rules."""
    text = normalize_text(template)
    for markers in dict.fromkeys((_doc_markers(profile), DOC_MARKERS)):
        text = _strip_doc_block(text, markers)
    text = _strip_marker_lines(text, profile.forbidden_markers)
    if kind == "methodology":  # a document of a topic has an author block instead
        text = PLACEHOLDER_RE.sub(lambda m: subs.get(m.group(1), m.group(0)), text)
        return text.strip("\n") + "\n", sorted(set(PLACEHOLDER_RE.findall(text)))
    try:
        front, body = split_frontmatter(text)
    except FrontmatterError as error:
        raise ResearchError(
            "TEMPLATE_INVALID", f"template for {kind}: {error}", exit_code=6
        ) from None
    if front is None:
        raise ResearchError(
            "TEMPLATE_INVALID",
            f"the template for {kind} has no frontmatter",
            exit_code=6,
        )

    def fill(part: str, escape: bool) -> str:
        def sub(match: re.Match) -> str:
            value = subs.get(match.group(1))
            if value is None:
                return match.group(0)
            return json.dumps(value, ensure_ascii=False)[1:-1] if escape else value

        return PLACEHOLDER_RE.sub(sub, part)

    front = fill(front, True)
    text = f"---\n{front}\n---\n{fill(body, False)}"
    try:
        fields, _ = load_frontmatter(front)
    except FrontmatterError as error:
        raise ResearchError(
            "TEMPLATE_INVALID", f"template for {kind}: {error}", exit_code=6
        ) from None
    items = [("schema", "3")]
    initial = {"plan": "draft", "exec": "draft", "ev": "rendered", "res": "draft"}
    if kind in initial and (kind == "res" or not fields.get("status")):
        items.append(("status", initial[kind]))
    # The migrated templates may have stable IDs of their own in Research.
    # Aliases name the template itself; an evidence page gets its own when stored.
    remove = {"record_id", "aliases"}
    if kind in {"ev", "appendix"}:
        remove.add("id")
    text = edit_frontmatter(text, items, remove=remove)
    left = sorted(set(PLACEHOLDER_RE.findall(text)))
    return text.rstrip("\n") + "\n", left


def _default_subs(view: ProjectView, **extra: str) -> dict[str, str]:
    return template_subs(view.context, written_date(view), **extra)


def template_subs(context, date: str, **extra: str) -> dict[str, str]:
    profile = context.profile
    return {
        "date": date,
        "project": context.entry.id,
        "rules_heading": profile.heading_rules,
        "label_heading": profile.heading_labels[0],
        "observation_heading": profile.heading_observation,
        **extra,
    }


def _unique_stem(view: ProjectView, stem: str) -> None:
    if view.snapshot.md_index.get(fold(stem)):
        raise ResearchError(
            "NAME_COLLISION",
            f"a note named {stem!r} already exists in the vault "
            "(names are unique, ignoring case)",
            exit_code=5,
            details={"paths": view.snapshot.md_index[fold(stem)]},
        )


def _note_path(view: ProjectView, kind: str, stem: str) -> Path:
    from expnote.research.storage_paths import document_dir

    if view.context.entry.carrier == "sqlite":
        # A SQLite-carried project has no document folders: the write layer
        # stores the note in annotations.sqlite and lists it at @docs/<doc_id>.md.
        from expnote.research.carriers import virtual_path

        return virtual_path(view.context.resolved.project_dir, stem)
    return document_dir(view.context.resolved, view.profile, kind) / f"{stem}.md"


def _create_edit(view: ProjectView, path: Path, text: str) -> FileEdit:
    """A new note: a file, or (SQLite-carried project) a store document."""
    carrier = "sqlite" if view.context.entry.carrier == "sqlite" else "file"
    return FileEdit(path, "create", "new-file", new_text=text, carrier=carrier)


def _created(view: ProjectView, paths: list[Path]) -> list[dict]:
    resolved = view.context.resolved
    return [{"path": resolved.logical_path(p), "absPath": str(p)} for p in paths]


def _warnings(left: list[str], kind: str) -> list[dict]:
    return [
        {
            "code": "TEMPLATE_PLACEHOLDER_UNFILLED",
            "message": f"{kind} template: {{{{{name}}}}} was not filled",
        }
        for name in left
    ]


def _plan_page(view: ProjectView, plan_id: str):
    return entities.find_plan(view, plan_id)


def _exec_stem(view: ProjectView, exec_ident: str) -> str:
    return entities.find_by_id(view, "exec-plan", exec_ident).stem


def plan_new_plan(view: ProjectView, *, plan_id: str, title: str) -> WritePlan:
    if view.snapshot.plan_page(plan_id) is not None:
        raise ResearchError(
            "ID_EXISTS", f"a plan with id {plan_id!r} already exists", exit_code=5
        )
    stem = check_name(
        format_name(names_for(view.profile)["plan"], id=plan_id, title=title)
    )
    _unique_stem(view, stem)
    text, left = render_template(
        view,
        "plan",
        _default_subs(view, id=plan_id, title=title, plan_id=plan_id, plan=""),
    )
    path = _note_path(view, "plan", stem)
    edit = _create_edit(view, path, text)
    data = {"created": _created(view, [path]), "leftoverPlaceholders": left}
    return WritePlan([edit], data, warnings=_warnings(left, "plan"))


def plan_new_exec(
    view: ProjectView,
    *,
    plan_id: str,
    stage: str,
    title: str,
    exec_id: str | None = None,
) -> WritePlan:
    from expnote.research.lifecycle import create_exec

    page = _plan_page(view, plan_id)
    exec_id = exec_id or f"{plan_id}-{stage}"
    if any(n.get("id") == exec_id for n in entities.notes_of(view, "exec-plan")):
        raise ResearchError(
            "ID_EXISTS", f"an exec-plan with id {exec_id!r} already exists", exit_code=5
        )
    stem = check_name(
        format_name(
            names_for(view.profile)["exec"], pid=plan_id, title=title, id=exec_id
        )
    )
    _unique_stem(view, stem)
    text, left = render_template(
        view,
        "exec",
        _default_subs(
            view,
            id=exec_id,
            title=title,
            plan=page.stem,
            plan_id=plan_id,
            stage=stage,
        ),
    )
    path = _note_path(view, "exec", stem)
    edit = _create_edit(view, path, text)
    data = {
        "id": exec_id,
        "created": _created(view, [path]),
        "leftoverPlaceholders": left,
    }
    return create_exec(
        view, page, WritePlan([edit], data, warnings=_warnings(left, "exec"))
    )


def plan_new_ev(
    view: ProjectView,
    *,
    plan_id: str,
    title: str,
    exec_ident: str | None = None,
) -> WritePlan:
    profile = view.profile
    page = _plan_page(view, plan_id)
    names = names_for(profile)
    ev_stem = check_name(format_name(names["ev"], pid=plan_id, title=title))
    appendix_stem = check_name(format_name(names["appendix"], stem=ev_stem))
    _unique_stem(view, ev_stem)
    _unique_stem(view, appendix_stem)
    subs = _default_subs(
        view,
        title=title,
        plan=page.stem,
        plan_id=plan_id,
        ev=ev_stem,
        appendix=appendix_stem,
    )
    ev_text, left_ev = render_template(view, "ev", subs)
    if exec_ident:
        link = yaml_quote(f"[[{_exec_stem(view, exec_ident)}]]")
        ev_text = edit_frontmatter(ev_text, [("exec_plan", link)])
    appendix_text, left_app = render_template(view, "appendix", subs)
    ev_path = _note_path(view, "ev", ev_stem)
    appendix_path = _note_path(view, "appendix", appendix_stem)
    edits = [
        _create_edit(view, ev_path, ev_text),
        _create_edit(view, appendix_path, appendix_text),
    ]
    left = sorted({*left_ev, *left_app})
    data = {
        "created": _created(view, [ev_path, appendix_path]),
        "leftoverPlaceholders": left,
    }
    return WritePlan(edits, data, warnings=_warnings(left, "ev"))


CYCLE_ID_SUFFIX = re.compile(r"-cycle(\d+)$")


def _cycle_number(view: ProjectView, page) -> int:
    """1 for a never-reopened plan, else one more than the latest earlier cycle.

    A reopen records no counter, but it lists every note of the finished cycle in
    `earlier_cycle`; the earlier results carry their cycle in their id (`...-cycleN`,
    a plain id is cycle 1), so a plan reopened twice reads 3 whatever the history.
    """
    if not (page.get("reopened_on") or earlier_cycle_links(page)):
        return 1
    _, earlier = entities.plan_cycle_members(view, page)
    cycles = [
        int(match.group(1))
        if (match := CYCLE_ID_SUFFIX.search(str(m.get("id") or "")))
        else 1
        for m in earlier
        if view.snapshot.entity_type(m) == "result"
    ]
    return max(cycles, default=1) + 1


def plan_new_res(view: ProjectView, *, plan_id: str, title: str) -> WritePlan:
    profile = view.profile
    page = _plan_page(view, plan_id)
    prefix = _section(profile, "ids").get("res_prefix") or "RES-"
    cycle = _cycle_number(view, page)
    res_id = f"{prefix}{plan_id}" + (f"-cycle{cycle}" if cycle > 1 else "")
    if any(n.get("id") == res_id for n in entities.notes_of(view, "result")):
        raise ResearchError(
            "ID_EXISTS", f"a result with id {res_id!r} already exists", exit_code=5
        )
    pattern = names_for(profile)["res"]
    stem = check_name(format_name(pattern, pid=plan_id, title=title, id=res_id))
    _unique_stem(view, stem)
    text, left = render_template(
        view,
        "res",
        _default_subs(view, id=res_id, title=title, plan=page.stem, plan_id=plan_id),
    )
    # a template may spell the id RES-<plan> instead of {{id}}
    if res_id != f"RES-{plan_id}":
        text = edit_frontmatter(text, [("id", yaml_quote(res_id))])
    path = _note_path(view, "res", stem)
    edit = _create_edit(view, path, text)
    data = {
        "id": res_id,
        "cycle": cycle,
        "created": _created(view, [path]),
        "leftoverPlaceholders": left,
    }
    return WritePlan([edit], data, warnings=_warnings(left, "res"))


def plan_new_analysis(
    view: ProjectView, *, results: list[str], title: str, owner_plan: str | None = None
) -> WritePlan:
    if not results:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "at least one --results RES id is required",
            exit_code=2,
        )

    owner = _plan_page(view, owner_plan) if owner_plan is not None else None
    chosen: list[tuple[Note, str, str]] = []
    seen: set[str] = set()
    for ident in results:
        ident = ident.strip()
        if not ident:
            raise ResearchError(
                "USAGE_BAD_VALUE", "--results cannot be empty", exit_code=2
            )
        if ident in seen:
            continue
        seen.add(ident)
        try:
            note = entities.find_by_id(view, "result", ident)
        except ResearchError as error:
            raise ResearchError(
                "NOT_FOUND",
                f"no Result with id {ident!r}",
                exit_code=3,
                details={"entity": "result", "ident": ident},
            ) from error
        status = entities.normalized_result_status(view, note)
        if status != "confirmed":
            raise ResearchError(
                "RESULT_NOT_CONFIRMED",
                f"Result {ident!r} must be confirmed first",
                exit_code=5,
                details={"result": ident, "status": status or "missing"},
                remediation="run `expnote res review <RES_ID> --verdict pass --apply` "
                "after the required user authorization",
            )
        plan_note = None
        plan_stem = note.link_field("plan")
        if plan_stem:
            plan_note = view.snapshot.note(plan_stem)
        plan_id = (
            str(plan_note.get("id"))
            if plan_note and isinstance(plan_note.get("id"), str)
            else (str(note.get("plan")) if note.get("plan") else "")
        )
        # Link the plan by its note stem: in a vault the bare id is not a note.
        plan_target = plan_note.stem if plan_note is not None else plan_id
        chosen.append((note, plan_target, status))

    profile = view.profile
    stem = check_name(format_name(names_for(profile)["analysis"], title=title))
    _unique_stem(view, stem)
    result_links = [f"[[{note.stem}]]" for note, _plan_id, _status in chosen]
    table_rows = []
    for note, plan_id, status in chosen:
        plan_link = f"[[{plan_id}]]" if plan_id else ""
        table_rows.append(f"| [[{note.stem}]] | {plan_link} | {status} |")
    text, left = render_template(
        view,
        "analysis",
        _default_subs(
            view,
            title=title,
            results=", ".join(result_links),
            results_table="\n".join(table_rows),
        ),
    )
    items = [("results", yaml_list(result_links))]
    if owner is not None:
        items.append(("plan", yaml_quote(f"[[{owner.stem}]]")))
    text = edit_frontmatter(text, items)
    path = _note_path(view, "analysis", stem)
    edit = _create_edit(view, path, text)
    data = {
        "title": title,
        "results": [
            str(note.get("id") or note.stem)
            for note, _plan, _status in chosen
        ],
        **({"plan": owner_plan} if owner is not None else {}),
        "created": _created(view, [path]),
        "leftoverPlaceholders": left,
    }
    return WritePlan([edit], data, warnings=_warnings(left, "analysis"))


# ---- profile scaffold --------------------------------------------------------


def decision_prefix_for(project_id: str) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "-", project_id).strip("-").upper()
    return f"{base or 'PROJECT'}-DEC"


def profile_text(project_id: str, name: str, images_rel: str | None = None) -> str:
    """The section 3.4 profile shape with generic English defaults."""
    images = ['  required_prefix: ""']
    if images_rel:
        images.append(f"  dir: {yaml_quote(images_rel)}")
    lines = [
        "---",
        "type: project-profile",
        'schema: "3"',
        f"project_id: {yaml_quote(project_id)}",
        "images:",
        *images,
        "headings:",
        '  rules: "Rules summary (needs confirmation)"',
        '  labels: ["Figure labels", "User remarks"]',
        '  observation: "Observation"',
        '  decision_required: ["Decision", "Rationale"]',
        '  decision_options: "Options"',
        '  decision_consequences: "Consequences"',
        "decisions:",
        f"  id_prefix: {yaml_quote(decision_prefix_for(project_id))}",
        '  strict_from: "1"',
        '  layers: ["research", "engineering"]',
        '  options_warn_layers: ["research"]',
        "paths:",
        '  deviation_register: "ops/deviations.md"',
        '  decision_export: "ops/decisions.jsonl"',
        '  todo_export: "ops/todos.jsonl"',
        "runs:",
        "  id_regex: '^[a-z0-9]{8}$'",
        "scan:",
        "  skip_dirs: []",
        '  template_dirs: ["templates"]',
        '  archive_dir_names: ["archive"]',
        "  ignore_globs: []",
        "templates:",
        '  doc_markers: ["<!-- template-doc:start -->", "<!-- template-doc:end -->"]',
        "labels:",
        '  value_columns: ["1"]',
        '  remark_prefix: "Remark"',
        "deviation:",
        "  id_regex: 'D-\\d+'",
        "  columns:",
        '    id: "ID"',
        '    date: "Date"',
        '    experiment: "Experiment"',
        '    content: "Deviation"',
        '    impact: "Impact on validity"',
        '    disposition: "Disposition"',
        '    cards: "Related notes"',
        '    status: "Status"',
        '    found: "Found at"',
        '  found_values: ["before data", "after data", "not applicable"]',
        '  closed_marker: "closed"',
        "ids:",
        "  plan_regex: '^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$'",
        "  exec_regex: '^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9]+-S\\d+$'",
        '  res_prefix: "RES-"',
        "names:",
        '  plan: "{id}--{title}"',
        '  exec: "exec--{pid} {title}"',
        '  ev: "EV--{pid} {title}"',
        '  appendix: "appendix--{stem}"',
        '  res: "RES--{pid} {title}"',
        '  analysis: "Analysis--{title}"',
        "folders:",
        '  plan: "plans"',
        '  exec: "ops"',
        '  ev: "evidence"',
        '  appendix: "ops"',
        '  res: "results"',
        '  analysis: "analyses"',
        "---",
        f"# {name}: expnote profile",
        "",
        "Project conventions for the expnote research layer: the frontmatter is the "
        "configuration, and the tool reads this note but never rewrites it. Edit it "
        "here (or with your own editor) when the project's conventions change.",
        "",
    ]
    return "\n".join(lines)


def profile_edit(
    project_dir: Path,
    *,
    project_id: str,
    name: str,
    images_rel: str | None = None,
    path: Path | None = None,
) -> FileEdit:
    """A create edit for the profile note; the writer refuses to overwrite."""
    target = path or project_dir / PROFILE_NOTE_NAME
    text = profile_text(project_id, name, images_rel)
    return FileEdit(target, "create", "profile-scaffold", new_text=text)
