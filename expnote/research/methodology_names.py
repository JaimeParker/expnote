"""The names of the methodology record kinds, defined in this one place.

Each kind has its tables, the prefix of the ids expnote gives it, its CLI noun
and its page title. Code and pages take the names from here; renaming a kind
changes this table and needs one data migration of the store.
"""

from __future__ import annotations

from typing import NamedTuple


class Kind(NamedTuple):
    kind: str
    tables: tuple[str, ...]
    # None: the record keeps the id it already has (a plan id, a topic id, an
    # old id kept as an archive record).
    prefix: str | None
    noun: str | None
    title: str | None


KINDS = (
    Kind("ruling", ("rulings", "ruling_texts"), "RUL-", "ruling", "Rulings"),
    Kind(
        "decision",
        ("method_decisions", "decision_options", "decision_answers"),
        "DSN-",
        "decision",
        "Decisions",
    ),
    Kind("question", ("questions",), "QST-", "question", "Questions"),
    Kind("finding", ("findings",), "FND-", "finding", "Findings"),
    Kind("risk", ("risks",), "RSK-", "risk", "Risks"),
    Kind("plan", ("plan_links",), None, "plan", "Plans"),
    Kind("topic", ("discussion_topics",), None, "topic", "Topics"),
    Kind("document", ("discussion_docs",), "DOC-", "doc", "Documents"),
    Kind("annotation", ("annotations",), "ANN-", None, None),
    Kind("archive", (), None, None, "Archive"),
)
BY_KIND = {k.kind: k for k in KINDS}
KIND_NAMES = tuple(k.kind for k in KINDS)

# Working agreements are not linkable records; their ids use this prefix.
AGREEMENT_PREFIX = "WA-"
