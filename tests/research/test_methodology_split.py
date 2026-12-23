"""Execution decisions and methodology rulings kept apart; main decisions; the
project home's Methodology section.

All content is invented placeholder text.
"""

import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from test_discussion_v3 import P, imported, topic_root, web, write
from test_discussions import command, respond_fixture
from writekit import registered_vault, run

from expnote.research.annotation_store import AnnotationStore
from expnote.research.decision_store import (
    COLUMNS,
    ENGINEERING,
    RESEARCH,
    DecisionStore,
    _schema,
    read_store,
    store_path,
)

DOMAIN_CLAUSE = (
    ",\n    domain TEXT NOT NULL DEFAULT 'execution'\n"
    "        CHECK(domain IN ('execution', 'methodology'))"
)


# ---------------------------------------------------------------- the backfill


def _old_row(number, *, targets, status="confirmed", superseded_by=None):
    row = DecisionStore._complete(
        dict(
            number=number,
            id=f"DEC-{number:04d}",
            title=f"Decision {number}",
            date="2026-11-01",
            layer="research",
            decided=f"Invented decision {number}.",
            reason="invented",
            plans=[],
            targets=targets,
            supersedes=[],
            source="cli",
            confirmed_by="user" if status != "proposed" else None,
            confirmed_on="2026-11-01" if status != "proposed" else None,
        ),
        status,
        "2026-11-01T00:00:00+00:00",
    )
    row["superseded_by"] = superseded_by
    return row


def _write_old_store(path, rows_by_scope):
    """A decision store as the previous version wrote it: no `domain` column."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    for scope in (RESEARCH, ENGINEERING):
        for statement in _schema(scope):
            conn.execute(statement.replace(DOMAIN_CLAUSE, ""))
    conn.execute(
        "CREATE TABLE decision_sources(number INTEGER PRIMARY KEY, markdown TEXT "
        "NOT NULL)"
    )
    columns = [c for c in COLUMNS if c != "domain"]
    for scope, rows in rows_by_scope.items():
        table = "decisions" if scope == RESEARCH else "engineering_decisions"
        for row in rows:
            values = [
                json.dumps(row[c])
                if c in ("plans", "targets", "supersedes")
                else int(row[c])
                if c == "legacy"
                else row[c]
                for c in columns
            ]
            conn.execute(
                f"INSERT INTO {table}({','.join(columns)}) "
                f"VALUES({','.join('?' * len(columns))})",
                values,
            )
    conn.execute("INSERT INTO meta VALUES('schema', '2'), ('project', 'mockid')")
    conn.execute("INSERT INTO meta VALUES('last_decision_number', '230')")
    conn.commit()
    conn.close()


def _real_shape():
    """133 older research decisions and 36 engineering ones (numbers 1-169), one
    older research decision targeting `project`, and 61 rulings 170-230
    (confirmed 54, proposed 6, superseded 1), all targeting their topic."""
    engineering_numbers = set(sorted(n for n in range(1, 170) if n % 4 == 2)[:36])
    assert len(engineering_numbers) == 36
    research = []
    for n in range(1, 170):
        if n in engineering_numbers:
            continue
        research.append(_old_row(n, targets=["project"] if n == 7 else ["PLAN-001"]))
    assert len(research) == 133
    for n in range(170, 231):
        status = "superseded" if n == 200 else "proposed" if n >= 225 else "confirmed"
        research.append(
            _old_row(
                n,
                targets=["topic:toy", "round:toy#3"],
                status=status,
                superseded_by=201 if n == 200 else None,
            )
        )
    engineering = [
        _old_row(n, targets=["engineering"]) for n in sorted(engineering_numbers)
    ]
    return {RESEARCH: research, ENGINEERING: engineering}


def _reference_rulings(numbers):
    with AnnotationStore.open("mockid") as store, store.transaction():
        for n in numbers:
            store.insert(
                "ruling_meta",
                dict(
                    target=f"decision:research:{n}",
                    decision_scope="research",
                    decision_number=n,
                    topic_id="toy",
                    level="topic",
                    category="direction",
                    origin="relayed",
                    created_at="2026-11-01T00:00:00+00:00",
                ),
            )


def _domains():
    conn = sqlite3.connect(store_path("mockid"))
    try:
        return {
            (table, n): d
            for table in ("decisions", "engineering_decisions")
            for n, d in conn.execute(f"SELECT number, domain FROM {table}")
        }
    finally:
        conn.close()


def test_backfill_on_the_real_store_shape(tmp_path):
    registered_vault(tmp_path)
    shape = _real_shape()
    _write_old_store(store_path("mockid"), shape)
    # Rulings 170-230 are what the discussion store references; #7 is not.
    _reference_rulings(range(170, 231))
    path = store_path("mockid")
    before = path.read_bytes()
    # A read before the migration derives the same domains and writes nothing.
    with read_store("mockid") as store:
        derived = {r["number"]: r["domain"] for r in store.rows()}
    assert path.read_bytes() == before
    assert not list(path.parent.glob("decisions.sqlite.v*.bak"))
    # The first discuss command runs the migration.
    command("topic", "list")
    backup = path.with_name("decisions.sqlite.v2.bak")
    assert backup.is_file()
    conn = sqlite3.connect(backup)
    assert "domain" not in {r[1] for r in conn.execute("PRAGMA table_info(decisions)")}
    assert conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 194
    conn.close()
    domains = _domains()
    methodology = {n for (t, n), d in domains.items() if d == "methodology"}
    assert methodology == set(range(170, 231)) | {7}
    assert all(d == "execution" for (t, _), d in domains.items() if t != "decisions")
    assert sum(d == "execution" for (t, _), d in domains.items()) == 132 + 36
    assert derived == {n: d for (t, n), d in domains.items() if t == "decisions"} | {
        n: "execution" for (t, n) in domains if t != "decisions"
    }
    with read_store("mockid") as store:
        statuses = [r["status"] for r in store.rows() if r["number"] >= 170]
        assert (statuses.count("confirmed"), statuses.count("proposed")) == (54, 6)
        assert statuses.count("superseded") == 1
        assert store.max_number() == 230
    # Idempotent: no second backup, nothing changes.
    snapshot = _domains()
    command("topic", "list")
    DecisionStore.open("mockid").close()
    assert _domains() == snapshot
    assert sorted(p.name for p in path.parent.glob("decisions.sqlite.v*")) == [
        "decisions.sqlite.v2.bak"
    ]
    # The export carries `domain` only where it cannot be derived: execution
    # lines read as before, so the vault's export bytes do not change.
    from expnote.research.decision_export import export_bytes

    with read_store("mockid") as store:
        rows = store.rows(RESEARCH)
    lines = [json.loads(x) for x in export_bytes(rows, []).splitlines()]
    keyed = {x["number"]: x["domain"] for x in lines if "domain" in x}
    assert keyed == {n: "methodology" for n in [7, *range(170, 231)]}
    # Project side: execution only (132 research decisions).
    listed = run("decision", "list")["data"]["decisions"]
    assert len(listed) == 132
    assert not {d["number"] for d in listed} & ({7} | set(range(170, 231)))
    # Rollback is copying the backup back.
    shutil.copyfile(backup, path)
    with read_store("mockid") as store:
        assert {r["number"] for r in store.rows() if r["domain"] == "methodology"} == (
            set(range(170, 231)) | {7}
        )


def test_backfill_referenced_wins_over_targets(tmp_path):
    registered_vault(tmp_path)
    rows = {
        RESEARCH: [_old_row(1, targets=[]), _old_row(2, targets=["PLAN-001"])],
        ENGINEERING: [_old_row(3, targets=["project"])],
    }
    _write_old_store(store_path("mockid"), rows)
    _reference_rulings([1])
    DecisionStore.open("mockid").close()
    assert _domains() == {
        ("decisions", 1): "methodology",
        ("decisions", 2): "execution",
        ("engineering_decisions", 3): "execution",
    }


def test_restore_of_an_export_without_domain_derives_it(tmp_path):
    from expnote.research.decision_export import export_bytes, parse_export

    registered_vault(tmp_path)
    rows = [_old_row(1, targets=["topic:toy"]), _old_row(2, targets=["PLAN-001"])]
    data = export_bytes([dict(r) for r in rows], [])
    old = b"".join(
        json.dumps(
            {k: v for k, v in json.loads(line).items() if k != "domain"},
            ensure_ascii=False,
            sort_keys=True,
        ).encode()
        + b"\n"
        for line in data.splitlines()
    )
    parsed, events = parse_export(old)
    assert [r["domain"] for r in parsed] == ["methodology", "execution"]
    with DecisionStore.open("mockid") as store, store.transaction():
        store.replace_all(parsed, events)
        assert {r["number"]: r["domain"] for r in store.rows()} == {
            1: "methodology",
            2: "execution",
        }


# ---------------------------------------------------------------- live split


def _ruling(title, quote, topic="toy", adds=None):
    return command(
        "ruling", "add", "--title", title, "--decided", f"{title}.", "--quote", quote,
        "--topic", topic, *(("--adds", adds) if adds else ()), "--apply",
    )["data"]["ruling"]  # fmt: skip


def test_new_rulings_are_methodology_and_stay_off_the_project_side(tmp_path):
    imported(tmp_path)
    ruling = _ruling("Use A", "use A")
    with read_store("mockid") as store:
        assert store.get(ruling["number"])["domain"] == "methodology"
    # An ordinary decision that targets the project stays execution.
    made = run(
        "decision", "new", "--layer", LAYER, "--title", "Ship",
        "--decided", "Ship it.", "--reason", "r", "--targets", "project", "--apply",
    )  # fmt: skip
    assert made["_exit"] == 0, made
    number = made["data"]["number"]
    with read_store("mockid") as store:
        assert store.get(number)["domain"] == "execution"
    listed = {d["number"] for d in run("decision", "list")["data"]["decisions"]}
    assert number in listed and ruling["number"] not in listed
    rulings = command("rulings", "--project-wide", "--all")["data"]["items"]
    assert [r["number"] for r in rulings] == [ruling["number"]]
    client, _ = web()
    topic = client.get(f"{P}/topics/toy").json()["data"]
    assert [r["number"] for r in topic["rulings"]] == [ruling["number"]]
    assert ["research", number] not in topic["linked_decisions"]
    home = client.get("/api/research/projects/mockid/home").json()["data"]
    assert home["decisions"]["total"] == len(listed)
    # A direct link still opens the ruling, labelled with its topic.
    detail = client.get(
        f"/api/research/projects/mockid/decisions/{ruling['number']}"
    ).json()["data"]["decision"]
    assert detail["domain"] == "methodology"
    info = detail["methodology"]
    assert (info["topic"], info["level"]) == ("toy", "topic")
    # Its review, so the page offers what the ruling card offers.
    review = info["review"]
    assert (review["target"], review["review"], review["needsReview"]) == (
        f"decision:research:{ruling['number']}",
        "relayed",
        False,
    )
    # Checks do not hold a ruling to decision-note rules.
    codes = {
        (f["code"], f["where"])
        for f in run("check", "--level", "INFO")["data"]["findings"]
    }
    assert not any(where == f"#{ruling['number']}" for _, where in codes)


# ---------------------------------------------------------------- main decisions


ROADMAP = (
    "subjects:\n  - add: {ref: a, title: Objective}\n"
    "  - add: {ref: b, title: Evaluation}\n"
)


def _grouping_world(tmp_path, flagged=False):
    """Five rulings; `flagged`: each with an adds note (in the review queue)."""
    imported(tmp_path)
    command("roadmap", "apply", str(write(tmp_path / "r.yaml", ROADMAP)), "--apply")
    made = [
        _ruling(f"Rule {i}", f"words {i}", adds="a detail" if flagged else None)
        for i in range(1, 6)
    ]
    TARGETS.clear()
    TARGETS.update({r["id"]: f"decision:research:{r['number']}" for r in made})
    return [r["id"] for r in made]


TARGETS: dict[str, str] = {}
LAYER = "\u7814\u7a76"  # the profile's research layer


def test_main_decision_cli_and_batch(tmp_path):
    ids = _grouping_world(tmp_path, flagged=True)
    dry = command(
        "main", "create", "--subject", "L1", "--date", "2026-12-02", "--statement",
        "Objective is A", "-m", ids[0], "-m", ids[1], "--author", "model-x", code=4,
    )  # fmt: skip
    assert dry["data"]["dryRun"] and dry["data"]["mainDecision"]["id"] == "MD-0001"
    made = command(
        "main", "create", "--subject", "l1", "--date", "2026-12-02", "--statement",
        "Objective is A", "-m", f"{ids[0]},{ids[1]}", "--author", "model-x", "--apply",
    )["data"]["mainDecision"]  # fmt: skip
    assert made["members"] == [TARGETS[i] for i in ids[:2]]
    assert made["statement_by"] == "agent" and made["author"] == "model-x"
    # A ruling belongs to at most one main decision.
    taken = command(
        "main", "create", "--subject", "L2", "--date", "2026-12-03", "--statement",
        "Other", "-m", ids[0], "--apply", code=5,
    )["error"]  # fmt: skip
    assert taken["code"] == "MAIN_MEMBER_TAKEN" and taken["remediation"]
    bad_subject = command(
        "main", "create", "--subject", "L9", "--date", "2026-12-03", "--statement",
        "S", "--apply", code=3,
    )["error"]  # fmt: skip
    assert bad_subject["code"] == "MAIN_SUBJECT_UNKNOWN"
    bad_date = command(
        "main", "create", "--subject", "L1", "--date", "Dec 3", "--statement", "S",
        "--apply", code=2,
    )["error"]  # fmt: skip
    assert bad_date["code"] == "USAGE_BAD_OPTION"
    plain = run(
        "decision", "new", "--layer", LAYER, "--title", "Ship",
        "--decided", "Ship it.", "--reason", "r", "--apply",
    )["data"]["number"]  # fmt: skip
    not_ruling = command("main", "assign", "MD-0001", str(plain), "--apply", code=2)
    assert not_ruling["error"]["code"] == "MAIN_NOT_METHODOLOGY"
    command("main", "reorder", "MD-0001", ids[1], ids[0], "--apply")
    shown = command("main", "show", "1")["data"]["mainDecision"]
    assert [m["id"] for m in shown["members"]] == [ids[1], ids[0]]
    # Batch: a new main decision takes ids[1] from MD-0001; ids[4] is unassigned.
    command("main", "assign", "MD-0001", ids[4], "--apply")
    batch = write(
        tmp_path / "batch.yaml",
        "main_decisions:\n"
        f"  - {{subject: L2, date: 2026-12-03, statement: Evaluate on B, "
        f"members: [{ids[1]}, {ids[2]}]}}\n"
        f"  - {{id: MD-0001, date: 2026-12-01}}\n"
        f"unassign: [{ids[4]}]\n",
    )
    preview = command("main", "apply", str(batch), code=4)["data"]
    assert preview["created"] == ["MD-0002"] and preview["moved"]
    result = command("main", "apply", str(batch), "--apply")["data"]
    assert result["created"] == ["MD-0002"] and result["changed"] == ["MD-0001"]
    listing = command("main", "list")["data"]
    assert [g["id"] for g in listing["groups"]] == ["MD-0001", "MD-0002"]
    first, second = listing["groups"]
    assert [m["id"] for m in first["members"]] == [ids[0]]
    assert [m["id"] for m in second["members"]] == [ids[1], ids[2]]
    assert first["date"] == "2026-12-01" and first["statementLabel"] == "agent summary"
    assert {r["id"] for r in listing["ungrouped"]} == {ids[3], ids[4]}
    # Grouping changes nothing in a ruling.
    rulings = {r["id"]: r for r in command("rulings", "--all")["data"]["items"]}
    assert all(rulings[i]["review"] == "relayed-unreviewed" for i in ids)
    # The consensus record: main decisions by subject, members under each.
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    order = [
        consensus.index(x)
        for x in (
            "## Main decisions",
            "### Objective (L1)",
            "#### MD-0001 · Objective is A",
            f"##### {ids[0]}",
            "### Evaluation (L2)",
            "#### MD-0002 · Evaluate on B",
            "## Ungrouped rulings",
            f"#### {ids[3]}",
        )
    ]
    assert order == sorted(order)
    assert "- Statement: agent summary (model-x)" in consensus
    roadmap = command("roadmap", "--format", "json")["data"]
    assert [s["mainDecisions"] for s in roadmap["subjects"][:2]] == [
        ["MD-0001"],
        ["MD-0002"],
    ]
    # Unassign.
    command("main", "unassign", ids[0], "--apply")
    assert command("main", "show", "MD-0001")["data"]["mainDecision"]["members"] == []


def test_main_decisions_in_the_web_ui(tmp_path):
    ids = _grouping_world(tmp_path, flagged=True)
    command(
        "main", "create", "--subject", "L1", "--date", "2026-12-02", "--statement",
        "Objective is A", "-m", ids[0], "-m", ids[1], "--apply",
    )  # fmt: skip
    command(
        "main", "create", "--subject", "L1", "--date", "2026-12-03", "--statement",
        "Later", "-m", ids[2], "--apply",
    )  # fmt: skip
    client, headers = web()
    data = client.get(f"{P}/topics/toy").json()["data"]
    groups = data["main_decisions"]["groups"]
    assert [g["id"] for g in groups] == ["MD-0002", "MD-0001"]  # newest first
    group = groups[1]
    assert group["awaitingReview"] == 2 and group["statementLabel"] == "agent summary"
    # Each ruling card stands for its relayed words (mergedRelay).
    queue = {u["target"]: u for u in data["unconfirmed"]}
    assert all(queue[t]["mergedRelay"] for t in group["awaitingTargets"])
    before = len(data["unconfirmed"])
    stale = client.post(
        f"{P}/topics/toy/confirm-all",
        headers=headers,
        json={"group": "MD-0001", "expectedTargets": group["awaitingTargets"][:1]},
    )
    assert stale.status_code == 409, stale.text
    done = client.post(
        f"{P}/topics/toy/confirm-all",
        headers=headers,
        json={"group": "MD-0001", "expectedTargets": group["awaitingTargets"]},
    )
    assert done.status_code == 200, done.text
    after = client.get(f"{P}/topics/toy").json()["data"]
    assert len(after["unconfirmed"]) == before - 2
    rulings = {r["id"]: r for r in command("rulings")["data"]["items"]}
    assert [rulings[i]["review"] for i in ids[:3]] == [
        "relayed-reviewed",
        "relayed-reviewed",
        "relayed-unreviewed",
    ]
    # The user's own statement.
    edited = client.post(
        f"{P}/main-decisions/MD-0001/statement",
        headers=headers,
        json={"statement": "A is the objective", "expectedVersion": group["version"]},
    )
    assert edited.status_code == 200, edited.text
    conflict = client.post(
        f"{P}/main-decisions/MD-0001/statement",
        headers=headers,
        json={"statement": "again", "expectedVersion": group["version"]},
    )
    assert conflict.status_code == 409
    shown = command("main", "show", "MD-0001")["data"]["mainDecision"]
    assert (shown["statement"], shown["statementLabel"]) == (
        "A is the objective",
        "your words",
    )
    # The statement is never a queue item or a basis.
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    assert not any("objective" in (u.get("quote") or "") for u in queue)
    # Not in force when every member ended.
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": TARGETS[ids[2]], "state": "rejected"},
    )
    assert response.status_code == 200, response.text
    later = command("main", "show", "MD-0002")["data"]["mainDecision"]
    assert later["inForce"] is False


def test_home_methodology_section(tmp_path):
    ids = _grouping_world(tmp_path, flagged=True)
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": "Q?",
                    "options": [
                        {"label": "Yes", "description": "y"},
                        {"label": "No", "description": "n"},
                    ],
                }
            ]
        },
    )
    client, _ = web()
    home = client.get("/api/research/projects/mockid/home").json()["data"]
    topic = client.get(f"{P}/topics/toy").json()["data"]
    section = home["methodology"]
    assert section["count"] == 1
    entry = section["topics"][0]
    assert entry["id"] == "toy" and entry["title"] == topic["topic"]["title"]
    assert entry["toConfirm"] == len(topic["unconfirmed"]) == 5
    assert entry["undecided"] == 1
    open_round = topic["open_round"]
    assert entry["openRound"] == (open_round["round_no"] if open_round else None)
    # No main decision yet: the newest rulings in force, by title.
    assert [x["kind"] for x in entry["latest"]] == ["ruling"] * 3
    for n, date in enumerate(("2026-12-01", "2026-12-03", "2026-12-02", "2026-11-30")):
        command(
            "main", "create", "--subject", "L1", "--date", date, "--statement",
            f"Main {n}", "-m", ids[n], "--apply",
        )  # fmt: skip
    entry = client.get("/api/research/projects/mockid/home").json()["data"][
        "methodology"
    ]["topics"][0]
    assert [(x["date"], x["text"]) for x in entry["latest"]] == [
        ("2026-12-03", "Main 1"),
        ("2026-12-02", "Main 2"),
        ("2026-12-01", "Main 0"),
    ]
    assert entry["updated"] >= "2026-12"


def test_home_methodology_without_discussions(tmp_path):
    registered_vault(tmp_path)
    client, _ = web()
    home = client.get("/api/research/projects/mockid/home").json()["data"]
    assert home["methodology"] == {
        "count": 0,
        "topics": [],
        "queue": {
            "count": 0, "blueprintProposals": 0, "rulingTexts": 0,
            "openDecisions": 0, "reviewDecisions": 0,
        },
    }  # fmt: skip


# ---------------------------------------------------------------- small items


def test_relayed_answer_and_its_ruling_share_one_card(tmp_path):
    imported(tmp_path)
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": "Keep A?",
                    "options": [
                        {"label": "Yes", "description": "y"},
                        {"label": "No", "description": "n"},
                    ],
                    "answer": {"option": "Yes", "quote": "yes, keep it"},
                }
            ]
        },
    )
    ruling = command(
        "decision", "rule", "DQ-0001", "--title", "Keep A", "--adds", "says A",
        "--apply",
    )["data"]["ruling"]  # fmt: skip
    client, headers = web()
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    target = f"decision:research:{ruling['number']}"
    assert [u["target"] for u in queue if u["target"] in (target, "dq:DQ-0001")] == [
        target
    ]
    card = next(u for u in queue if u["target"] == target)
    assert card["mergedAnswer"] == "dq:DQ-0001" and card["quote"] == "yes, keep it"
    response = client.post(
        f"{P}/confirmations", headers=headers, json={"target": target}
    )
    assert response.status_code == 200, response.text
    answer = command("decision", "list", "--status", "all")["data"]["items"][0]
    assert answer["answer"]["review"] == "relayed-reviewed"
    assert not [
        u
        for u in client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
        if u["target"] in (target, "dq:DQ-0001")
    ]


def test_export_into_the_vault_is_refused_with_an_external_root(tmp_path):
    vault, _ = registered_vault(tmp_path)
    external = tmp_path / "outside" / "discussion"
    external.mkdir(parents=True)
    command("root", "--set", str(external), "--apply")
    command("topic", "new", "20261207_toy", "--title", "Toy", "--apply")
    for apply in ((), ("--apply",)):
        error = command(
            "export",
            "--topic",
            "20261207_toy",
            "--dest",
            str(vault / "copy"),
            *apply,
            code=2,
        )["error"]
        assert error["code"] == "USAGE_PATH_INSIDE_VAULT" and error["remediation"]
    assert not (vault / "copy").exists()
    ok = command(
        "export",
        "--topic",
        "20261207_toy",
        "--dest",
        str(tmp_path / "elsewhere"),
        "--apply",
    )
    assert ok["ok"]


def test_grouping_backup_in_the_external_root(tmp_path):
    vault, _ = registered_vault(tmp_path)
    external = tmp_path / "outside" / "discussion"
    external.mkdir(parents=True)
    command("root", "--set", str(external), "--apply")
    command("topic", "new", "20261207_toy", "--title", "Toy", "--apply")
    command("round", "open", "--topic", "20261207_toy", "--apply")
    command("roadmap", "apply", str(write(tmp_path / "r.yaml", ROADMAP)), "--apply")
    ruling = _ruling("Rule", "words", topic="20261207_toy")
    command(
        "main", "create", "--subject", "L1", "--date", "2026-12-02", "--statement",
        "S", "-m", ruling["id"], "--apply",
    )  # fmt: skip
    lines = (external / "_expnote/main-decisions.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["members"] == [f"decision:research:{ruling['number']}"]
    # The rulings backup carries the discussion review: state, flag and note.
    backed = [
        json.loads(x)
        for x in (external / "_expnote/rulings.jsonl").read_text().splitlines()
    ]
    line = next(x for x in backed if x.get("number") == ruling["number"])
    assert (line["reviewState"], line["needsReview"], line["adds"]) == (
        "relayed",
        False,
        None,
    )
    assert "main_decisions" in (
        external / "_expnote/annotations/project.jsonl"
    ).read_text()
    exported = vault.rglob("*.jsonl")
    assert not any("main_decision" in p.read_text() for p in exported)
    assert not any("Rule" in p.read_text() for p in vault.rglob("decisions.jsonl"))


# ---------------------------------------------------------------- the pages (node)


def _node(script, env):
    if not shutil.which("node"):
        pytest.skip("node not found")
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        ["node", "--import", "./register.mjs", script],
        cwd=Path(__file__).parent / "js",
        env={
            **os.environ,
            "RESEARCH_STATIC": str(root / "expnote/research/static"),
            **env,
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout


AGENT = "agent:model-x"


def _methodology_world(tmp_path):
    """The methodology records of every kind on topic `toy` (invented text): a Ruling
    in force, a merge of two (its retire texts pending with it), a draft Ruling; a
    Decision the user decided, an open one that supersedes it, one under review with a
    Finding against it, one an agent decided; a Question, a Risk, a Finding with a
    markdown source; a proposed working agreement and a proposed project-level term;
    a round closed on the page with the user's sentence and an open round."""
    from expnote.research import methodology_store as ms

    note = write(
        tmp_path / "notes" / "source.md", "# Placeholder source\n\nInvented.\n"
    )
    said = ms.quoted("Placeholder words of the user.", relayed_by=AGENT)

    def approve(s, rec):
        text = ms.ruling(s, rec)["pending"]["text_id"]
        ms.approve_ruling(s, rec, text_id=text, by=said)

    def decision(s, title, **extra):
        return ms.new_decision(
            s, title=title, question=f"{title}?", by=AGENT, raised_in=["toy"],
            options=[("a", "Placeholder option a"), ("b", "Placeholder option b")],
            **extra,
        )  # fmt: skip

    ids = {}
    with AnnotationStore.open("mockid") as s:
        olds = []
        for n in (1, 2):
            rec = ms.propose_ruling(
                s, set_key="subject", title=f"Old {n}", body=f"Old ruling text {n}.",
                proposed_in="toy", by=AGENT,
            )  # fmt: skip
            approve(s, rec)
            olds.append(rec)
        ids["merge"] = ms.propose_ruling(
            s, set_key="subject", title="Merged", body="Merged ruling text.",
            proposed_in="toy", by=AGENT, reason="Placeholder reason.", supersedes=olds,
        )  # fmt: skip
        ids["olds"] = olds
        ids["draft"] = ms.propose_ruling(
            s, set_key="constraints", title="Draft", body="Draft ruling text.",
            proposed_in="toy", by=AGENT,
        )  # fmt: skip
        ids["first"] = decision(s, "First placeholder")
        ms.answer_decision(s, ids["first"], "a", by=said)
        ids["open"] = decision(s, "Open placeholder", supersedes=[ids["first"]])
        ids["review"] = decision(s, "Reviewed placeholder")
        ms.answer_decision(s, ids["review"], "a", by=said)
        ids["finding"] = ms.add_finding(
            s, statement="Placeholder finding.", grade="toy", by=AGENT,
            contradicts=[ids["review"]], raised_in=["toy"],
            sources=[{"kind": "markdown", "target": str(note)}],
        )  # fmt: skip
        ms.flag_decision(
            s, ids["review"], reason="Placeholder review reason.", by=AGENT,
            source=ids["finding"],
        )  # fmt: skip
        ids["default"] = decision(s, "Defaulted placeholder")
        ms.default_decision(
            s, ids["default"], "b", method_ref="Invented Author, 2026.", reasons="R.",
            by=AGENT,
        )  # fmt: skip
        ids["question"] = ms.new_question(
            s, text="Placeholder question?", by=AGENT, raised_in=["toy"]
        )
        ids["risk"] = ms.add_risk(
            s, statement="Placeholder risk.", fallback="Placeholder fallback.", by=AGENT
        )
        ms.add_link(s, ids["risk"], "raised-in", "toy", by=AGENT)
        ids["agreement"] = ms.propose_agreement(
            s, text="Placeholder agreement.", by=AGENT, note="Placeholder note."
        )["wa_id"]
        ids["term"] = ms.propose_term(
            s, term="placeholder term", definition="An invented definition.", by=AGENT
        )["id"]
    return ids


def test_pages_render_new_and_old_payloads(tmp_path):
    ids = _grouping_world(tmp_path, flagged=True)
    command(
        "main", "create", "--subject", "L1", "--date", "2026-12-02", "--statement",
        "Objective is A", "-m", ids[0], "-m", ids[1], "--apply",
    )  # fmt: skip
    records = _methodology_world(tmp_path)
    from expnote.research import methodology_blueprint as bp

    with AnnotationStore.open("mockid") as s:
        bp.propose_blueprint(
            s,
            {
                "reason": "Invented waiting blueprint reason.",
                "phases": [{"key": "prepare", "title": "Preparation"}],
                "parts": [{"key": "data", "title": "Data"}],
                "steps": [
                    {
                        "key": "dedup",
                        "phase": "prepare",
                        "part": "data",
                        "title": "Remove duplicates",
                        "summary": "Invented pending summary.",
                        "scope": "now",
                        "records": [],
                    }
                ],
                "record_groups": [],
            },
            author=AGENT,
            reason="Invented waiting blueprint reason.",
        )
    client, headers = web()
    topic = client.get(f"{P}/topics/toy").json()["data"]
    if topic["open_round"] is None:
        command("round", "open", "--topic", "toy", "--apply")
        topic = client.get(f"{P}/topics/toy").json()["data"]
    closed = client.post(
        f"{P}/topics/toy/rounds/close",
        headers=headers,
        json={
            "round": topic["open_round"]["round_no"],
            "words": "Invented closing words.",
        },
    )
    assert closed.status_code == 200, closed.text
    command("round", "open", "--topic", "toy", "--apply")
    base = "/api/research/projects/mockid"
    m = f"{base}/methodology"
    bodies = {
        name: client.get(f"{base}/{name}").json()
        for name in ("home", "plans", "decisions", "todos")
    }
    page = client.get(m).json()
    # blueprint, merge, draft, open, reviewed
    assert page["data"]["queue"]["count"] == 5
    assert page["data"]["queue"]["blueprintProposals"] == 1
    topic = client.get(f"{P}/topics/toy").json()
    doc_id = topic["data"]["docs"][0]["doc_id"]
    document = client.get(f"{P}/docs/{doc_id}").json()
    (ref,) = client.get(f"{m}/records/{records['finding']}").json()["data"]["sources"]
    path = tmp_path / "pages.json"
    path.write_text(
        json.dumps(
            {
                "bodies": bodies,
                "page": page,
                "topic": topic,
                "document": document,
                "ids": records,
                "record": client.get(f"{m}/records/{records['review']}").json(),
                "trace": client.get(f"{m}/trace/{records['review']}").json(),
                "source": client.get(f"{m}/sources/{ref['ref']}/view").json(),
            }
        )
    )
    _node("methodology_pages.mjs", {"PAGES_PAYLOAD": str(path)})


def test_a_user_written_statement_cannot_be_changed_from_the_cli(tmp_path):
    ids = _grouping_world(tmp_path)
    command(
        "main", "create", "--subject", "L1", "--date", "2026-12-02", "--statement",
        "Agent words", "-m", ids[0], "--apply",
    )  # fmt: skip
    client, headers = web()
    edited = client.post(
        f"{P}/main-decisions/MD-0001/statement",
        headers=headers,
        json={"statement": "My words", "expectedVersion": 1},
    )
    assert edited.status_code == 200, edited.text
    for apply in ((), ("--apply",)):
        error = command(
            "main", "edit", "MD-0001", "--statement", "Other", *apply, code=5
        )["error"]
        assert error["code"] == "MAIN_STATEMENT_USER_WORDS"
        assert "only be changed in the Web UI" in error["remediation"]
    # Other fields stay editable; repeating the statement is a no-op.
    command("main", "edit", "MD-0001", "--date", "2026-12-03", "--apply")
    command("main", "edit", "MD-0001", "--statement", "My words", "--apply")
    command("main", "assign", "MD-0001", ids[1], "--apply")
    shown = command("main", "show", "MD-0001")["data"]["mainDecision"]
    assert (shown["statement"], shown["statementBy"], shown["date"]) == (
        "My words",
        "user",
        "2026-12-03",
    )
    assert [m["id"] for m in shown["members"]] == ids[:2]


def test_a_batch_changing_a_user_statement_fails_before_writing(tmp_path):
    ids = _grouping_world(tmp_path)
    command(
        "main", "create", "--subject", "L1", "--date", "2026-12-02", "--statement",
        "Agent words", "-m", ids[0], "--apply",
    )  # fmt: skip
    client, headers = web()
    client.post(
        f"{P}/main-decisions/MD-0001/statement",
        headers=headers,
        json={"statement": "My words", "expectedVersion": 1},
    )
    before = command("main", "list")["data"]
    bad = write(
        tmp_path / "bad.yaml",
        "main_decisions:\n"
        f"  - {{subject: L2, date: 2026-12-03, statement: New, members: [{ids[2]}]}}\n"
        "  - {id: MD-0001, statement: Changed}\n"
        f"unassign: [{ids[0]}]\n",
    )
    for apply in ((), ("--apply",)):
        error = command("main", "apply", str(bad), *apply, code=5)["error"]
        assert error["code"] == "MAIN_STATEMENT_USER_WORDS"
    assert command("main", "list")["data"] == before
    same = write(
        tmp_path / "same.yaml",
        "main_decisions:\n  - {id: MD-0001, statement: My words, subject: L2}\n",
    )
    command("main", "apply", str(same), "--apply")
    shown = command("main", "show", "MD-0001")["data"]["mainDecision"]
    assert (shown["statement"], shown["statementBy"], shown["subject"]) == (
        "My words",
        "user",
        "L2",
    )


# ---------------------------------------------------------------- counting and merging


def test_headline_counts_are_main_decisions(tmp_path):
    ids = _grouping_world(tmp_path)
    for n, members in enumerate(([ids[0], ids[1]], [ids[2]])):
        command(
            "main", "create", "--subject", "L1", "--date", f"2026-12-0{n + 1}",
            "--statement", f"Main {n}", *[x for m in members for x in ("-m", m)],
            "--apply",
        )  # fmt: skip
    client, _ = web()
    topic = client.get(f"{P}/topics/toy").json()["data"]
    counts = topic["main_decisions"]["counts"]
    assert counts == {
        "decisions": 2,
        "ungrouped": 2,
        "label": "2 decisions · 2 ungrouped",
    }
    entry = client.get("/api/research/projects/mockid/home").json()["data"][
        "methodology"
    ]["topics"][0]
    assert (entry["mainDecisions"], entry["ungrouped"], entry["countLabel"]) == (
        2,
        2,
        "2 decisions · 2 ungrouped",
    )
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    assert "In force: 2 decisions · 2 ungrouped." in consensus
    # Nothing is flagged, so nothing is counted as waiting.
    assert entry["toConfirm"] == 0
    assert all(g["awaitingReview"] == 0 for g in topic["main_decisions"]["groups"])


def test_supersede_retires_a_restated_ruling(tmp_path):
    ids = _grouping_world(tmp_path)
    command(
        "main", "create", "--subject", "L1", "--date", "2026-12-02", "--statement",
        "Objective is A", "-m", ids[0], "--apply",
    )  # fmt: skip
    command("review", "flag", ids[0], "--adds", "a detail", "--apply")
    args = ("ruling", "supersede", ids[0], "--by", ids[1], "--reason", "restated")
    missing = command(*args, "--apply", code=7)["error"]
    assert missing["code"] == "USER_ONLY"
    words = ("--authorized-by", "yes, 1 is said again by 2")
    dry = command(*args, *words, code=4)["data"]
    assert dry["dryRun"] and dry["superseded"] == ids[0]
    done = command(*args, *words, "--apply")["data"]
    assert done["by"] == ids[1] and done["joinedMainDecision"] == "MD-0001"
    rows = {r["id"]: r for r in command("rulings", "--all")["data"]["items"]}
    assert rows[ids[0]]["status"] == "superseded" and not rows[ids[0]]["inForce"]
    assert rows[ids[0]]["supersededById"] == ids[1]
    assert [x["id"] for x in rows[ids[1]]["restatedFrom"]] == [ids[0]]
    assert rows[ids[1]]["restatedFrom"][0]["basisQuote"] == "words 1"
    assert command("review", "list")["data"]["items"] == []
    group = command("main", "show", "MD-0001")["data"]["mainDecision"]
    assert [m["id"] for m in group["members"]] == [ids[0], ids[1]]
    assert group["inForce"] and group["membersInForce"] == 1
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    assert f"- Restates {ids[0]} (superseded into this ruling)" in consensus
    history = consensus.split("## History")[1]
    assert f"{ids[0]} · Rule 1 — superseded by {ids[1]}" in history
    # Refusals.
    for old, new, code, exit_code in (
        (ids[0], ids[2], "RULING_NOT_IN_FORCE", 5),
        (ids[2], ids[0], "RULING_NOT_IN_FORCE", 5),
        (ids[2], ids[2], "RULING_SUPERSEDE_SELF", 2),
    ):
        error = command(
            "ruling", "supersede", old, "--by", new, "--reason", "r", *words,
            code=exit_code,
        )["error"]  # fmt: skip
        assert error["code"] == code and error["remediation"], error
    plain = run(
        "decision", "new", "--layer", LAYER, "--title", "Ship",
        "--decided", "Ship it.", "--reason", "r", "--apply",
    )["data"]["number"]  # fmt: skip
    mixed = command(
        "ruling", "supersede", ids[2], "--by", str(plain), "--reason", "r", *words,
        code=2,
    )["error"]  # fmt: skip
    assert mixed["code"] == "RULING_DOMAIN_MISMATCH"
