"""The user's writing rules of a project: how its documents should be written.

One row per rule in `annotations.sqlite` (`writing_rules`, schema v31). A project
starts with none, and only the user adds, edits or removes one (Settings →
Templates, or "Make this a rule" on an annotation). Agents are given them where
they start to write or revise: every `new` command, `methodology doc template`,
`methodology inbox` and `project brief`. They are not the working agreements
(`WA-nnnn`), which say how the user and the agents work together.
"""

import sqlite3

from expnote.db import now_iso
from expnote.research.errors import ResearchError

TABLE_SQL = """CREATE TABLE IF NOT EXISTS writing_rules(
    rule_id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL CHECK(length(trim(text)) > 0),
    source TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL)"""


def rows(store) -> list[dict]:
    """Every rule, oldest first. `source`: the address of the annotation it was
    made from, or ''."""
    return [
        {
            "id": r["rule_id"],
            "text": r["text"],
            "source": r["source"],
            "version": r["version"],
            "updatedAt": r["updated_at"],
        }
        for r in store.conn.execute("SELECT * FROM writing_rules ORDER BY rule_id")
    ]


def texts(store) -> list[str]:
    """What an agent is given: the rules' words, oldest first."""
    return [r["text"] for r in rows(store)]


def handout(context, *kinds: str) -> tuple[dict, list[dict]]:
    """`({template, rules}, warnings)`: how to write a page of these kinds. The
    template's notes, which the page itself leaves out, and the user's rules."""
    from expnote.research import newnote
    from expnote.research.annotation_store import store_path
    from expnote.research.methodology_cli import _readonly_preview_store

    notes = [text for k in kinds if (text := newnote.template_notes(context, k))]
    rules, warnings = [], []
    project_id = context.entry.id
    try:
        if store_path(project_id).is_file():
            with _readonly_preview_store(project_id) as store:
                rules = texts(store)
    except (ResearchError, sqlite3.Error, OSError) as error:
        warnings.append({"code": "WRITING_RULES_UNAVAILABLE", "message": str(error)})
    return {"template": "\n\n".join(notes), "rules": rules}, warnings


def _get(store, rule_id: int, version: int):
    row = store.conn.execute(
        "SELECT * FROM writing_rules WHERE rule_id=?", (rule_id,)
    ).fetchone()
    if row is None:
        raise ResearchError(
            "ADDRESS_NOT_FOUND", f"no writing rule {rule_id}", exit_code=3
        )
    if row["version"] != version:
        raise ResearchError(
            "CAS_MISMATCH",
            "this rule was changed elsewhere; reload to see it",
            exit_code=5,
        )
    return dict(row)


def add(store, text: str, source: str = "") -> int:
    now = now_iso()
    rule_id = store.conn.execute(
        "INSERT INTO writing_rules(text, source, created_at, updated_at) "
        "VALUES (?,?,?,?)",
        (text, source, now, now),
    ).lastrowid
    store.event("writing_rule", rule_id, "add", None, {"text": text, "source": source})
    return rule_id


def edit(store, rule_id: int, version: int, text: str) -> None:
    before = _get(store, rule_id, version)
    if before["text"] == text:
        return
    store.conn.execute(
        "UPDATE writing_rules SET text=?, version=version+1, updated_at=? "
        "WHERE rule_id=?",
        (text, now_iso(), rule_id),
    )
    store.event(
        "writing_rule", rule_id, "edit", {"text": before["text"]}, {"text": text}
    )


def remove(store, rule_id: int, version: int) -> None:
    before = _get(store, rule_id, version)
    store.conn.execute("DELETE FROM writing_rules WHERE rule_id=?", (rule_id,))
    store.event("writing_rule", rule_id, "remove", {"text": before["text"]}, None)
