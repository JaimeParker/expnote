"""`respond`: a field of the wrong type is a typed usage error.

All content is invented placeholder text. Every scalar `respond` reads for
the methodology keys (an id, a text, a number, a flag) is checked before
anything is written: a list, a number or a mapping where text is expected
gives the JSON error envelope (exit 2), never a traceback, and the store is
left as it was.
"""

import json

import pytest
import yaml
from writekit import invoke, registered_vault

from expnote.research.annotation_store import AnnotationStore

TOPIC = "20261208_placeholder"
AGENT = ("--agent", "model-x")
QUOTE = {"quote": "Placeholder words of the user."}


def decision(**extra):
    body = {
        "title": "Placeholder",
        "question": "Which placeholder applies?",
        "options": [
            {"label": "a", "text": "First."},
            {"label": "b", "text": "Second."},
        ],
    }
    return {"decision": {**body, **extra}}


def finding(**extra):
    source = extra.pop("source", {})
    return {
        "finding": {
            "statement": "Placeholder statement.",
            "grade": "toy",
            "sources": [{"kind": "zotero", "target": "ABCD2345", **source}],
            **extra,
        }
    }


def propose(**extra):
    body = {"set": "main-line", "title": "Placeholder", "text": "Invented text."}
    return {"ruling": {"propose": {**body, **extra}}}


CASES = {
    "decision.title": {"records": [decision(title=["x"])]},
    "decision.question": {"records": [decision(question=5)]},
    "decision.option label": {
        "records": [decision(options=[{"label": ["a"], "text": "A."}])]
    },
    "decision.option text": {
        "records": [decision(options=[{"label": "a", "text": {"t": 1}}])]
    },
    "decision.recommend": {"records": [decision(recommend={"a": 1})]},
    "decision.depends_on": {"records": [decision(depends_on=5)]},
    "decision.supersedes": {"records": [decision(supersedes=[["DSN-0001"]])]},
    "decision.raised_in": {"records": [decision(raised_in={"x": 1})]},
    "decision.allow_single": {"records": [decision(allow_single="yes")]},
    "question.text": {"records": [{"question": {"text": ["a"]}}]},
    "question.raised_in": {"records": [{"question": {"text": "Q?", "raised_in": 3}}]},
    "finding.statement": {"records": [finding(statement=["x"])]},
    "finding.grade": {"records": [finding(grade=5)]},
    "finding.supports": {"records": [finding(supports=7)]},
    "finding.source target": {"records": [finding(source={"target": ["x"]})]},
    "finding.source version": {
        "records": [finding(source={"kind": "document", "version": "2"})]
    },
    "source.rec": {
        "records": [{"source": {"rec": ["DSN-0001"], "kind": "zotero", "target": "A"}}]
    },
    "source.target": {
        "records": [{"source": {"rec": "DSN-0001", "kind": "zotero", "target": 5}}]
    },
    "no_consequence.id": {
        "records": [{"no_consequence": {"id": ["FND-0001"], "reason": "R."}}]
    },
    "no_consequence.reason": {
        "records": [{"no_consequence": {"id": "FND-0001", "reason": ["R."]}}]
    },
    "risk.statement": {"records": [{"risk": {"statement": 5, "fallback": "F."}}]},
    "risk.fallback": {"records": [{"risk": {"statement": "S.", "fallback": ["F"]}}]},
    "risk.depends_on": {
        "records": [{"risk": {"statement": "S.", "fallback": "F.", "depends_on": [1]}}]
    },
    "ruling.propose.reason": {"records": [propose(reason=["x"])]},
    "ruling.propose.title": {"records": [propose(title=5)]},
    "ruling.propose.supersedes": {"records": [propose(supersedes=3)]},
    "ruling.amend.id": {
        "records": [{"ruling": {"amend": {"id": 5, "text": "T.", "reason": "R."}}}]
    },
    "ruling.amend.text": {
        "records": [
            {"ruling": {"amend": {"id": "RUL-0001", "text": ["T"], "reason": "R."}}}
        ]
    },
    "ruling.retire.reason": {
        "records": [{"ruling": {"retire": {"id": "RUL-0001", "reason": {"a": 1}}}}]
    },
    "flag.id": {"records": [{"flag": {"id": ["DSN-0001"], "reason": "R."}}]},
    "flag.reason": {"records": [{"flag": {"id": "DSN-0001", "reason": ["R."]}}]},
    "flag.source": {
        "records": [{"flag": {"id": "DSN-0001", "reason": "R.", "source": 3}}]
    },
    "default.option": {
        "records": [
            {
                "default": {
                    "id": "DSN-0001",
                    "option": ["a"],
                    "method_ref": "M.",
                    "reasons": "R.",
                }
            }
        ]
    },
    "default.reasons": {
        "records": [
            {
                "default": {
                    "id": "DSN-0001",
                    "option": "a",
                    "method_ref": "M.",
                    "reasons": ["R."],
                }
            }
        ]
    },
    "links.src": {"links": [{"src": ["FND-0001"], "rel": "supports", "dst": "D"}]},
    "links.rel": {"links": [{"src": "FND-0001", "rel": 5, "dst": "DSN-0001"}]},
    "links.note": {
        "links": [
            {"src": "FND-0001", "rel": "supports", "dst": "DSN-0001", "note": ["n"]}
        ]
    },
    "answers.decision": {
        "answers": [{"decision": ["DSN-0001"], "option": "a", **QUOTE}]
    },
    "answers.option": {"answers": [{"decision": "DSN-0001", "option": ["a"], **QUOTE}]},
    "answers.reasons": {
        "answers": [{"decision": "DSN-0001", "option": "a", "reasons": ["r"], **QUOTE}]
    },
    "answers.ruling": {
        "answers": [{"ruling": 5, "text_id": 1, "approve": True, **QUOTE}]
    },
    "answers.text_id": {
        "answers": [{"ruling": "RUL-0001", "text_id": "1", "approve": True, **QUOTE}]
    },
    "answers.agreement": {
        "answers": [
            {"agreement": ["WA-0001"], "approve": True, "expected_text": "T.", **QUOTE}
        ]
    },
    "answers.expected_text": {
        "answers": [
            {"agreement": "WA-0001", "approve": True, "expected_text": 5, **QUOTE}
        ]
    },
    "answers.glossary": {
        "answers": [
            {"glossary": {"id": 1}, "agree": True, "expected_version": 1, **QUOTE}
        ]
    },
    "answers.expected_version": {
        "answers": [
            {"glossary": "TERM-0001", "agree": True, "expected_version": "1", **QUOTE}
        ]
    },
    "round.note": {"round": {"close": True, "note": ["x"], **QUOTE}},
    "glossary.definition": {"glossary": [{"term": "T", "definition": ["D"], **QUOTE}]},
    "glossary.term": {"glossary": [{"term": ["x"], "definition": "D.", **QUOTE}]},
    "glossary.aliases": {
        "glossary": [{"term": "T", "definition": "D.", "aliases": "x", **QUOTE}]
    },
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    registered_vault(tmp_path)
    made = invoke(
        "methodology", "topic", "new", TOPIC, "--title", "Placeholder", "--apply",
        "--json",
    )  # fmt: skip
    assert made.exit_code == 0, made.output
    return tmp_path


def snapshot():
    with AnnotationStore.open_for_preview("mockid") as store:
        return {
            table: store.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("records", "record_events", "user_words", "links")
        }


def test_a_wrong_type_is_a_usage_error_without_a_write(project):
    # One world for every case: each is refused and writes nothing.
    path = project / "respond.yaml"
    before = snapshot()
    for case in sorted(CASES):
        path.write_text(yaml.safe_dump(CASES[case]), encoding="utf-8")
        result = invoke(
            "methodology", "respond", str(path), "--topic", TOPIC, *AGENT,
            "--apply", "--json",
        )  # fmt: skip
        assert result.exception is None or isinstance(result.exception, SystemExit), (
            case,
            result.output,
        )
        assert result.exit_code == 2, (case, result.output)
        error = json.loads(result.stdout)["error"]
        assert error["code"] == "USAGE_BAD_OPTION", (case, error)
        assert snapshot() == before, case
