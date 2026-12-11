"""Light discussion command guarantees."""

import json

from writekit import invoke, registered_vault

from expnote.research.annotation_store import AnnotationStore
from expnote.research.discussions import parse_author_block


def test_author_blocks():
    for keys in [
        ("模型", "派发者", "日期", "状态"),
        ("Model", "Dispatcher", "Date", "Status"),
    ]:
        text = "# Title\n" + "\n".join(
            f"> - {k}: {v}"
            for k, v in zip(keys, ["model", "main", "2026-12-02", "done"], strict=True)
        )
        result = parse_author_block(text, "07_gamma.md")
        assert result == dict(
            model="model",
            dispatcher="main",
            date="2026-12-02",
            author_status="done",
            title="Title",
            seq=7,
            sub_seq=0,
            slug="gamma",
        )


def test_terminal_relay_and_respond(tmp_path):
    registered_vault(tmp_path)

    def run(*args):
        result = invoke("discuss", *args, "--json")
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)["data"]

    run("topic", "new", "20261207_terminal", "--title", "Terminal", "--apply")
    quote = "“Q” $$x$$ | preserved"
    ann = run("relay", "--quote", quote, "--apply")["annotation"]
    assert ann["origin"] == "relayed"
    payload = tmp_path / "respond.yaml"
    payload.write_text(
        f"round: {{close: true, basis: {ann['id']}}}\ncursor: {ann['user_rev']}"
        "\nreplies:\n  - to: "
        + ann["id"]
        + "\n    body: Answer\nack: upto\n"
    )
    run("respond", str(payload), "--apply")
    with AnnotationStore.open("mockid") as store:
        assert store.rows("discussion_rounds")[0]["status"] == "closed"
        assert not store.rows("discussion_docs")


def test_user_only_respond_rolls_back(tmp_path):
    registered_vault(tmp_path)
    result = invoke(
        "discuss", "topic", "new", "20261207_topic", "--title", "Topic",
        "--apply", "--json",
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    result = invoke("discuss", "relay", "--quote", "agent words", "--apply", "--json")
    ann = json.loads(result.stdout)["data"]["annotation"]
    with AnnotationStore.open("mockid") as store, store.transaction():
        # The relay payload carries address fields (address/label/scope/
        # localNo/legacyId) that are not store columns: strip them to reinsert.
        ann = {
            **{
                k: v
                for k, v in ann.items()
                if k not in ("address", "label", "scope", "localNo", "legacyId")
            },
            "number": 2,
            "id": "ANN-0002",
            "local_no": ann.get("local_no", 1) + 1000,
            "origin": "agent",
            "author_type": "agent",
        }
        store.insert("annotations", ann)
        before = store.rows("annotation_events")
    payload = tmp_path / "refuse.yaml"
    payload.write_text(
        "relayed:\n  - quote: must not be saved\nrulings:\n"
        "  - title: Rule\n    decided: Do this\n    reason: Reason\n    basis: "
        + ann["id"]
    )
    result = invoke("discuss", "respond", str(payload), "--apply", "--json")
    assert result.exit_code == 5, result.output
    assert json.loads(result.stdout)["error"]["code"] == "USER_ONLY"
    with AnnotationStore.open("mockid") as store:
        assert store.rows("annotation_events") == before
        assert len(store.rows("annotations")) == 2


def test_ruling_custom_layers(tmp_path):
    registered_vault(tmp_path)
    result = invoke(
        "discuss", "topic", "new", "20261207_topic", "--title", "Topic",
        "--apply", "--json",
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    payload = tmp_path / "rule.yaml"
    payload.write_text(
        "relayed:\n  - quote: Use this rule\nrulings:\n"
        "  - title: Rule\n    decided: Do this\n"
        "    reason: User approval\n    basis: relayed[0]\n"
    )
    result = invoke("discuss", "respond", str(payload), "--apply", "--json")
    assert result.exit_code == 0, result.output


def test_documents_scenarios_and_four_invocations(tmp_path):
    """Scenarios 3–5, 9–10: history, source refs, publish metadata and one cycle."""
    from test_discussions import command, respond_fixture

    from expnote.research.discussions import health
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import document_dir

    registered_vault(tmp_path)
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    original_command = command

    def command(*args, **kwargs):
        return original_command(*args, "--topic", "20261207_topic", **kwargs)

    context = open_project("mockid")
    root = document_dir(context.resolved, context.profile, "discuss")
    root = root / "20261207_topic"
    report = root / "reports/05_beta.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    author = (
        "\n> Model: model\n> Dispatcher: main\n> Date: 2026-12-02\n> Status: done\n"
    )
    report.write_text("# Beta\n" + author + "\n## 1.2 Evidence\n\nneedle\n")
    command("round", "open", "--mode", "terminal", "--apply")
    published = command("publish", str(report), "--apply")
    assert published["warnings"][0]["code"] == "ROUND_MODE_SWITCHED"
    command("round", "close", "--apply", code=7)
    command(
        "round", "close", "--quote", "close it", "--agent", "test-model", "--apply"
    )
    ann = command("relay", "--quote", "needle “Q” $$x$$ |", "--apply")["data"][
        "annotation"
    ]
    assert ann["confirmation"] == "unconfirmed"
    respond_fixture(
        tmp_path,
        {
            "replies": [{"to": ann["id"], "body": "Answer", "refs": ["05 §1.2"]}],
            "round": {"close": True, "basis": ann["id"]},
        },
    )
    with AnnotationStore.open("mockid") as store:
        rounds = store.rows("discussion_rounds")
        assert rounds[-1]["mode"] == "terminal" and rounds[-1]["status"] == "closed"
        assert json.loads(store.rows("annotation_replies")[0]["refs_json"]) == [
            "05 §1.2"
        ]
    assert health(context) == []
    gamma = root / "reports/07_gamma.md"
    gamma.write_text("# Gamma\n" + author)
    summary = root / "08_summary.md"
    summary.write_text("# Summary\n" + author)
    response = tmp_path / "cycle.yaml"
    response.write_text(
        "round: {close: true, basis: " + ann["id"] + "}\nrulings:\n  - title: Rule\n"
        "    decided: needle\n    reason: Approved\n    basis: " + ann["id"]
    )
    calls = []

    def cycle(*args):
        calls.append(args[0])
        return command(*args)

    cursor = cycle("read")["data"]["cursor"]
    docs = cycle("publish", str(gamma), str(summary), "--apply")["data"]["documents"]
    cycle("respond", str(response), "--apply")
    cycle("ack", "--upto", str(cursor), "--apply")
    assert calls == ["read", "publish", "respond", "ack"]
    assert docs[0]["seq"] == 7 and docs[0]["title"] == "Gamma"
    with AnnotationStore.open("mockid") as store:
        version = next(
            v for v in store.rows("doc_versions") if v["doc_id"] == docs[0]["doc_id"]
        )
        assert version["author_status"] == "done"
        assert version["author_model"] == "model"
        assert version["dispatcher"] == "main"
    collision = root / "reports/07_taken.md"
    collision.write_text("# Taken\n" + author)
    command("publish", str(collision), "--apply", code=5)
    command("publish", str(summary), "--apply", code=5)
    second = root / "09_second.md"
    second.write_text("# Second\n" + author)
    command("publish", str(second), "--apply")
    third = root / "10_third.md"
    third.write_text("# Third\n" + author)
    command("publish", str(third), "--apply", code=5)
    hits = command("find", "needle")["data"]["items"]
    assert [h["type"] for h in hits] == ["ruling", "report-section", "feedback"]
    assert all(
        {
            "type",
            "seq",
            "path",
            "sectionPath",
            "line",
            "excerpt",
            "status",
            "answeredItems",
        }
        <= h.keys()
        for h in hits
    )
    assert hits[1]["answeredItems"] == [ann["id"]]
    assert hits[1]["status"] == "done"


def test_rulings_supersede_and_propose(tmp_path):
    from test_discussions import command, respond_fixture

    from expnote.research.decision_store import DecisionStore

    registered_vault(tmp_path)
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    with DecisionStore.open("mockid") as decisions, decisions.transaction():
        decisions.insert(
            dict(
                number=12,
                id="D-012",
                title="Old",
                date="2026-12-02",
                layer="研究",
                decided="Old",
                reason="Old",
                plans=[],
                targets=["topic:20261207_topic"],
                supersedes=[],
                source="cli",
                scope="research",
                status="confirmed",
                confirmed_by="user",
            ),
            actor="cli",
        )
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "Replace old"}],
            "rulings": [
                {
                    "title": "New",
                    "decided": "New",
                    "reason": "Approved",
                    "basis": "relayed[0]",
                    "supersedes": ["D-012"],
                }
            ],
        },
    )
    with DecisionStore.open("mockid") as decisions:
        assert decisions.get(12)["status"] == "superseded"
        assert decisions.get(12)["superseded_by"] == 13
    assert [r["number"] for r in command("rulings")["data"]["items"]] == [13]
    respond_fixture(
        tmp_path,
        {"rulings": [{"title": "Proposal", "decided": "Maybe", "reason": "Consider"}]},
    )
    with DecisionStore.open("mockid") as decisions:
        assert decisions.get(14)["status"] == "proposed"


def test_respond_prevalidates_every_entry_without_writes(tmp_path):
    import yaml
    from test_discussions import command

    from expnote.research.decision_store import store_path as decision_path

    registered_vault(tmp_path)
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    ann = command("relay", "--quote", "Question", "--apply")["data"]["annotation"]
    with AnnotationStore.open("mockid") as store:
        before = {
            t: store.rows(t)
            for t in (
                "annotations",
                "annotation_events",
                "discussion_rounds",
                "annotation_replies",
                "reader_cursors",
            )
        }
    invalid_entries = [
        {"unknown": True},
        {"replies": [{"to": ann["id"], "body": " "}]},
        {"replies": [{"to": ann["id"], "body": "Answer", "refs": ["05 §missing"]}]},
        {"questions": [{"at": "05", "exact": "missing", "body": "Question"}]},
        {
            "rulings": [
                {
                    "title": "Rule",
                    "decided": "Do",
                    "reason": "Why",
                    "basis": "relayed[9]",
                }
            ]
        },
    ]
    for invalid in invalid_entries:
        path = tmp_path / "invalid.yaml"
        path.write_text(
            yaml.safe_dump({"relayed": [{"quote": "must not persist"}], **invalid})
        )
        result = invoke("discuss", "respond", str(path), "--apply", "--json")
        assert result.exit_code in (2, 3, 5), result.output
        assert not decision_path("mockid").exists()
        with AnnotationStore.open("mockid") as store:
            assert {t: store.rows(t) for t in before} == before
    # An agent-origin settlement basis is also forbidden, even after a valid reply.
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.insert(
            "annotations",
            {
                **{
                    k: v
                    for k, v in ann.items()
                    if k
                    not in ("address", "label", "scope", "localNo", "legacyId")
                },
                "id": "ANN-0002",
                "number": 2,
                "local_no": ann.get("local_no", 1) + 1000,
                "origin": "agent",
                "author_type": "agent",
            },
        )
    path.write_text(
        yaml.safe_dump(
            {
                "replies": [{"to": ann["id"], "body": "Answer"}],
                "settle": [{"id": ann["id"], "status": "settled", "basis": "ANN-0002"}],
            }
        )
    )
    result = invoke("discuss", "respond", str(path), "--apply", "--json")
    assert result.exit_code == 5
    assert json.loads(result.stdout)["error"]["code"] == "USER_ONLY"
    with AnnotationStore.open("mockid") as store:
        assert store.rows("annotation_replies") == []


def test_next_includes_discussion_and_confirmation_work(tmp_path):
    from test_discussions import command, respond_fixture

    from expnote.research.registry import open_project
    from expnote.research.todos import next_steps
    from expnote.research.view import open_view

    registered_vault(tmp_path)
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    ann = command(
        "relay", "--quote", "Please investigate", "--adds", "an about", "--apply"
    )["data"]["annotation"]
    respond_fixture(
        tmp_path,
        {
            "rulings": [
                {
                    "title": "Confirmed",
                    "decided": "Do",
                    "reason": "Approved",
                    "basis": ann["id"],
                    "adds": "a scope",
                },
                {"title": "Proposed", "decided": "Maybe", "reason": "Consider"},
            ]
        },
    )
    with open_view(context=open_project("mockid")) as view:
        agent, _ = next_steps(view, "agent")
        user, _ = next_steps(view, "user")
    assert any(s["ref"] == ann["id"] for s in agent["steps"])
    assert any(s["ref"] == ann["id"] for s in user["steps"])
    # A proposed ruling is methodology: a discussion step, not an execution
    # decision to approve.
    assert not any(s["kind"] == "decision-proposed" for s in user["steps"])
    assert any(s["kind"] == "discussion-ruling-proposed" for s in user["steps"])
    assert any(s["kind"] == "discussion-ruling-confirmation" for s in user["steps"])
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.insert(
            "user_confirmations",
            dict(
                target="decision:research:1",
                state="confirmed",
                replacement=None,
                at="2026-12-02",
            ),
        )
    with open_view(context=open_project("mockid")) as view:
        user, _ = next_steps(view, "user")
    assert not any(s["kind"] == "discussion-ruling-confirmation" for s in user["steps"])
