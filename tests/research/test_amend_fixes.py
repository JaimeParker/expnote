"""Regression tests for the review of the amend-a-version feature (phase A)."""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from test_amend_cli import _runs_world
from test_runs_doc_annotations import runner

from expnote.cli import app as cli_app
from expnote.db import paths_for
from expnote.research import runs_docs


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _drift(tmp_path, state, body):
    """Change the Runs document's body behind the sidecar's back."""
    conn = sqlite3.connect(paths_for(tmp_path, state).db_path)
    conn.execute("UPDATE docs SET body=? WHERE id='doc-a'", (body,))
    conn.commit()
    conn.close()


def _amends(state):
    with runs_docs.open_readonly(state) as store:
        return store.rows("doc_version_amends")


# ---- 1. an amend after an unrecorded change stays on the current version ----


def test_doc_update_amend_after_drift_amends_the_current_version(tmp_path):
    client, _h, state, base, ann, old = _runs_world(tmp_path)
    drifted = "# Heading\n\ntext drifted"
    _drift(tmp_path, state, drifted)
    args = ["doc", "update", "doc-a", "--workspace-dir", str(state)]
    done = runner.invoke(
        cli_app, [*args, "--body", drifted + ", fixed", "--amend", "--json"]
    )
    assert done.exit_code == 0, done.output
    assert json.loads(done.stdout)["version"] == {"seq": 1, "amendRev": 1}
    page = client.get(f"{base}/annotations").json()["data"]
    assert (page["versionSeq"], page["amendRev"]) == (1, 1)
    assert [a["id"] for a in page["annotations"]] == [ann["id"]]
    assert page["earlierOpen"] == []
    (row,) = _amends(state)
    assert row["parent_sha256"] == _sha(old)
    assert row["sha256"] == _sha(drifted + ", fixed")
    assert _sha(drifted) in row["note"]
    with runs_docs.open_readonly(state) as store:
        kept = store.conn.execute(
            "SELECT body FROM doc_texts WHERE sha256=?", (_sha(drifted),)
        ).fetchone()
    assert bytes(kept[0]).decode() == drifted


def test_web_amend_after_drift_amends_the_current_version(tmp_path):
    client, headers, state, base, ann, _old = _runs_world(tmp_path)
    drifted = "# Heading\n\ntext drifted"
    _drift(tmp_path, state, drifted)
    done = client.put(
        f"{base}/body", headers=headers,
        json={"body": drifted + "!", "expectedSha256": _sha(drifted), "mode": "amend"},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    data = done.json()["data"]
    assert data["version"] == {"seq": 1, "amendRev": 1}
    page = data["annotation"]
    assert [a["id"] for a in page["annotations"]] == [ann["id"]]
    assert page["earlierOpen"] == []


def test_new_version_after_drift_still_snapshots_the_drifted_text(tmp_path):
    client, _h, state, base, _ann, _old = _runs_world(tmp_path)
    _drift(tmp_path, state, "# Heading\n\ntext drifted")
    args = ["doc", "update", "doc-a", "--workspace-dir", str(state)]
    done = runner.invoke(
        cli_app, [*args, "--body", "# Heading\n\nnew", "--new-version", "--json"]
    )
    assert done.exit_code == 0, done.output
    assert json.loads(done.stdout)["version"] == {"seq": 3, "amendRev": 0}


# ---- 2. `doc update` commits both stores as one ------------------------------


class _FailingCommit:
    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, *args):
        if sql.strip().upper() == "COMMIT":
            raise sqlite3.OperationalError("disk I/O error (injected)")
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_doc_update_sidecar_commit_failure_leaves_the_body(tmp_path, monkeypatch):
    client, _h, state, _base, _ann, old = _runs_world(tmp_path)
    real = runs_docs.open_writable

    import contextlib

    @contextlib.contextmanager
    def failing(state_dir):
        with real(state_dir) as store:
            store.conn = _FailingCommit(store.conn)
            try:
                yield store
            finally:
                store.conn = store.conn._conn

    monkeypatch.setattr(runs_docs, "open_writable", failing)
    args = ["doc", "update", "doc-a", "--workspace-dir", str(state)]
    done = runner.invoke(cli_app, [*args, "--body", "# Heading\n\nx", "--amend"])
    assert done.exit_code != 0
    monkeypatch.setattr(runs_docs, "open_writable", real)
    assert client.get("/api/docs/doc-a").json()["body"] == old
    assert _amends(state) == []


# ---- 7. `doc update` choice handling -----------------------------------------


def test_doc_update_refusal_uses_the_json_error_envelope(tmp_path):
    _client, _h, state, _base, _ann, _old = _runs_world(tmp_path)
    args = ["doc", "update", "doc-a", "--workspace-dir", str(state)]
    refused = runner.invoke(cli_app, [*args, "--body", "y", "--json"])
    assert refused.exit_code == 2
    payload = json.loads(refused.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "VERSION_CHOICE_REQUIRED"
    assert "--amend" in payload["error"]["remediation"]
    assert "--new-version" in payload["error"]["remediation"]


def _plain_workspace(tmp_path):
    from tests.test_runs_shell import _workspace

    return _workspace(tmp_path)


@pytest.mark.parametrize("as_json", [False, True])
def test_doc_update_amend_without_a_recorded_version_is_refused(tmp_path, as_json):
    state = _plain_workspace(tmp_path)
    args = ["doc", "update", "doc-a", "--workspace-dir", str(state), "--body", "x"]
    refused = runner.invoke(
        cli_app, [*args, "--amend", *(["--json"] if as_json else [])]
    )
    assert refused.exit_code == 2
    if as_json:
        assert json.loads(refused.stdout)["error"]["code"] == "NOTHING_TO_AMEND"
    else:
        assert "NOTHING_TO_AMEND" in refused.output
        assert "no recorded version to amend" in refused.output


def test_doc_update_new_version_without_a_recorded_version_is_a_no_op(tmp_path):
    state = _plain_workspace(tmp_path)
    args = ["doc", "update", "doc-a", "--workspace-dir", str(state), "--body", "x"]
    done = runner.invoke(cli_app, [*args, "--new-version", "--json"])
    assert done.exit_code == 0, done.output
    data = json.loads(done.stdout)
    assert data["version"] is None and data["body"] == "x"


# ---- 3. a draft's new anchor records the revision it was made on --------------


def _memory_doc(text):
    from expnote.research import discussions
    from expnote.research.annotation_store import AnnotationStore

    store = AnnotationStore.memory()
    with store.transaction():
        store.create_round("round", title="Round")
        sha = discussions.store_text(store, text)
        store.create_doc(
            "DOC-0001", round_id="round", doc_kind="document", slug="x", title="X",
            file_key="discussions/round/reports/01_x.md", sha256=sha, report_seq=1,
        )  # fmt: skip
    return store, sha


def test_edit_draft_with_a_new_anchor_records_its_revision():
    from expnote.research import discussions

    store, sha = _memory_doc(b"# R\n\nalpha beta gamma.\n")
    with store:
        with store.transaction():
            batch = store.create_batch(
                "DOC-0001", expected_version=sha, author_id="user"
            )
            ann = store.add_annotation(
                "DOC-0001", expected_version=sha, body="b", anchor={"exact": "beta"},
                batch_id=batch["batch_id"], author_type="user", author_id="user",
            )  # fmt: skip
        with store.transaction():
            s2 = discussions.store_text(store, b"# R\n\nalpha BETA2 gamma.\n")
            store.amend_version("DOC-0001", expected_sha256=sha, sha256=s2)
        with store.transaction():
            row = store.get("annotations", ann["id"])
            store.edit_draft(
                ann["id"], expected_version=row["version"], body="b",
                anchor={"exact": "BETA2"}, anchor_sha256=s2,
            )  # fmt: skip
        assert store.get("annotations", ann["id"])["anchor_rev"] == 1
        with store.transaction():
            row = store.get("annotations", ann["id"])
            store.edit_draft(
                ann["id"], expected_version=row["version"], body="b2",
                anchor={"exact": "alpha"}, anchor_sha256=sha,
            )  # fmt: skip
        assert store.get("annotations", ann["id"])["anchor_rev"] == 0
        # A text-only edit keeps the anchor and its revision.
        with store.transaction():
            row = store.get("annotations", ann["id"])
            store.edit_draft(
                ann["id"], expected_version=row["version"], body="b3",
                anchor={"exact": "alpha"},
            )  # fmt: skip
        assert store.get("annotations", ann["id"])["anchor_rev"] == 0
        # A new anchor without the text it was made on: the latest text.
        with store.transaction():
            row = store.get("annotations", ann["id"])
            store.edit_draft(
                ann["id"], expected_version=row["version"], body="b3",
                anchor={"exact": "gamma"},
            )  # fmt: skip
        assert store.get("annotations", ann["id"])["anchor_rev"] == 1


# ---- 5. a copied annotation keeps its source's revision -----------------------


def test_a_requested_revision_copies_the_source_anchor_rev(tmp_path, monkeypatch):
    from test_annotation_links import ann_row, link, published_one
    from test_batches import World

    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    world = World(tmp_path)
    fixed = "First line of placeholder text, fixed."
    world.publish(world.doc["doc_id"], fixed, "--amend")
    _batch, ann = published_one(world)
    assert ann_row(ann["id"])["anchor_rev"] == 1
    done = link(world, ann["id"], action="request-revision", body="Please revise.")
    assert done.status_code == 200, done.text
    copy = ann_row(done.json()["data"]["requestAnnotationId"])
    assert copy["anchor_rev"] == 1


# ---- 6. the dry run's `moved` is false for an untouched annotation -------------


def test_amend_effects_untouched_annotation_has_not_moved():
    from expnote.research import reanchor

    old = b"# R\n\nalpha beta gamma.\n\nother line.\n"
    store, sha = _memory_doc(old)
    with store:
        with store.transaction():
            store.add_annotation(
                "DOC-0001", expected_version=sha, body="b", anchor={"exact": "beta"},
                author_type="user", author_id="user",
            )  # fmt: skip
        new = old.replace(b"other line.", b"other line, fixed.")
        (item,) = reanchor.amend_effects(
            store, "mockid", "DOC-0001", 1, old.decode(), new.decode()
        )
        assert item["moved"] is False and item["lineStart"] == 3
        shifted = b"# R\n\nIntro.\n\n" + old[len(b"# R\n\n"):]
        (item,) = reanchor.amend_effects(
            store, "mockid", "DOC-0001", 1, old.decode(), shifted.decode()
        )
        assert item["moved"] is True and item["lineStart"] == 5


# ---- 9. reanchor: "\n" lines, prefix/suffix within the lines, code points ------


def test_reanchor_counts_lines_on_newlines_only():
    from expnote.research.reanchor import reanchor

    for sep in ("\u2028", "\x85", "\x0c", "\r"):
        old = f"# T\n\nA{sep}B quick brown fox.\n\nend\n"
        new = old.replace("end", "END")
        at = {"lineStart": 3, "lineEnd": 3}
        out = reanchor(old, new, {"exact": "quick brown fox"}, at)
        assert new[out["startOffset"]:out["endOffset"]] == "quick brown fox"
        assert (out["lineStart"], out["lineEnd"]) == (3, 3), sep
        assert out["excerpt"] == f"A{sep}B quick brown fox.", sep
        assert "quoteChange" not in out


def test_reanchor_picks_the_occurrence_by_prefix_and_suffix_within_the_lines():
    from expnote.research.reanchor import reanchor

    old = "# T\n\nthe fox ran; then the fox sat.\n"
    new = old.replace("the fox sat", "the cat sat")
    out = reanchor(
        old, new, {"exact": "the fox", "prefix": "then ", "suffix": " sat"},
        {"lineStart": 3, "lineEnd": 3},
    )  # fmt: skip
    assert out["quoteChange"] == {"before": "the fox", "after": "the cat"}
    first = reanchor(
        old, new, {"exact": "the fox", "prefix": "", "suffix": " ran"},
        {"lineStart": 3, "lineEnd": 3},
    )  # fmt: skip
    assert "quoteChange" not in first


def test_reanchor_offsets_are_code_points():
    from expnote.research.reanchor import reanchor

    old = "# 标题 😀\n\n这是一个测试句子。\n"
    new = old.replace("测试", "实验")
    out = reanchor(old, new, {"exact": "一个测试句子"}, None)
    assert new[out["startOffset"]:out["endOffset"]] == "一个实验句子"


# ---- 4. the agent read feed maps anchors to the amended text ------------------


def test_read_items_follow_an_amendment(tmp_path, monkeypatch):
    from test_annotation_links import published_one
    from test_batches import TOPIC, World

    from expnote.research import discussions
    from expnote.research.annotation_store import AnnotationStore, effective_sha
    from expnote.research.registry import open_project

    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    world = World(tmp_path)
    _batch, ann = published_one(world)

    def item():
        with AnnotationStore.open("mockid") as store:
            read = discussions.read_items(
                store, open_project("mockid"), TOPIC, "main", True
            )
            (found,) = [i for i in read["items"] if i["id"] == ann["id"]]
            now = effective_sha(store.conn, found["doc_id"], found["version_seq"])
            return found, now, ann_text(store, now)

    def ann_text(store, sha):
        return discussions.doc_text(store, sha, "mockid").split("\n")

    before, _sha_now, lines = item()
    assert (before["anchorRev"], before["amendRev"]) == (0, 0)
    assert "placeholder" in lines[before["anchor"]["lineStart"] - 1]
    assert "quoteChange" not in before and "passageRemoved" not in before
    world.publish(
        world.doc["doc_id"], "An intro.\n\nFirst line of stand-in text.", "--amend",
        "--force-unread",
    )
    after, sha_now, lines = item()
    assert (after["anchorRev"], after["amendRev"]) == (0, 1)
    assert after["anchor"]["lineStart"] == before["anchor"]["lineStart"] + 2
    assert "stand-in" in lines[after["anchor"]["lineStart"] - 1]
    assert after["quoteChange"] == {"before": "placeholder", "after": "stand-in"}
    assert after["doc"]["sha256"] == sha_now
    assert after["doc"]["versionSeq"] == before["doc"]["versionSeq"]


# ---- 8. `revised` counts amendments after the annotation was published --------


def test_revised_rule_measures_from_publication():
    from expnote.research import discussions
    from expnote.research import methodology_store as ms
    from expnote.research.errors import ResearchError

    store, sha = _memory_doc(b"# R\n\nalpha beta gamma.\n")
    with store:
        with store.transaction():
            s2 = discussions.store_text(store, b"# R\n\nalpha BETA gamma.\n")
            store.amend_version("DOC-0001", expected_sha256=sha, sha256=s2)
        ann = {
            "id": "ANN-9", "doc_id": "DOC-0001", "version_seq": 1,
            "topic_id": "round", "intent": "revision",
            "created_at": "2000-01-01T00:00:00Z",
            "published_at": "2999-01-01T00:00:00Z",
        }  # fmt: skip
        target = {"docId": "DOC-0001", "versionSeq": 1}
        with pytest.raises(ResearchError) as refused:
            ms._reply_outcome(store, ann, "revision", "settled", "revised", target)
        assert refused.value.code == "OUTCOME_TARGET_MISMATCH"
        # A draft never published: its creation time is the measure.
        ms._reply_outcome(
            store, {**ann, "published_at": None}, "revision", "settled",
            "revised", target,
        )  # fmt: skip


# ---- 10. publishing the current text again is a no-op without a choice --------


def test_doc_publish_of_the_current_text_needs_no_choice(tmp_path, monkeypatch):
    from test_batches import AGENT, World, run

    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    world = World(tmp_path)
    doc_id = world.doc["doc_id"]
    same = world.source("same.md", "First line of placeholder text.")
    done = run("doc", "publish", doc_id, "--from", same, *AGENT, "--apply")
    assert done["data"]["document"]["current_version_seq"] == 1
    assert done["data"]["version"] == {"seq": 1, "amendRev": 0}
    again = run(
        "doc", "publish", doc_id, "--from", same, *AGENT, "--new-version", "--apply"
    )
    assert again["data"]["version"] == {"seq": 1, "amendRev": 0}
    changed = world.source("changed.md", "First line, changed.")
    refused = run(
        "doc", "publish", doc_id, "--from", changed, *AGENT, "--apply", code=2
    )
    assert refused["error"]["code"] == "VERSION_CHOICE_REQUIRED"


# ---- 11. "Record this version" names its mode once a version exists ----------


def _plan_world(tmp_path):
    from test_document_routes import _world

    client, headers, _root, proj = _world(tmp_path)
    return client, headers, proj / "plans/PLAN-900A--demo.md"


PLAN_URL = "/api/research/projects/mockid/plans/PLAN-900A"
PLAN_VERSIONS = "/api/research/projects/mockid/documents/plan/PLAN-900A/versions"


def _plan_sha(client):
    return client.get(
        PLAN_URL, params={"annotations": "1", "refresh": "true"}
    ).json()["data"]["annotation"]["sha256"]


def test_overview_record_version_requires_the_mode_once_recorded(tmp_path):
    client, headers, plan = _plan_world(tmp_path)
    first = client.post(
        PLAN_VERSIONS, headers=headers, json={"expectedSha256": _plan_sha(client)}
    )
    assert first.status_code == 200, first.text
    plan.write_text(plan.read_text(encoding="utf-8") + "\nAdded.\n", encoding="utf-8")
    sha = _plan_sha(client)
    refused = client.post(PLAN_VERSIONS, headers=headers, json={"expectedSha256": sha})
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "VERSION_CHOICE_REQUIRED"
    amended = client.post(
        PLAN_VERSIONS, headers=headers, json={"expectedSha256": sha, "mode": "amend"}
    )
    assert amended.status_code == 200, amended.text
    data = amended.json()["data"]
    assert (data["versionSeq"], data["amendRev"], data["amended"]) == (1, 1, True)
    plan.write_text(plan.read_text(encoding="utf-8") + "\nMore.\n", encoding="utf-8")
    sha = _plan_sha(client)
    newer = client.post(
        PLAN_VERSIONS, headers=headers,
        json={"expectedSha256": sha, "mode": "new-version"},
    )  # fmt: skip
    assert newer.status_code == 200, newer.text
    assert (newer.json()["data"]["versionSeq"], newer.json()["data"]["amendRev"]) == (
        2,
        0,
    )


def test_record_version_of_an_earlier_text_records_it_after_the_current(tmp_path):
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.document_model import load_document
    from expnote.research.view import open_view

    client, headers, plan = _plan_world(tmp_path)
    original = plan.read_text(encoding="utf-8")

    def record(mode=None):
        with open_view("mockid") as view:
            doc = load_document(view, "plan", "PLAN-900A")
            with AnnotationStore.open("mockid") as store, store.transaction():
                return doc.record_version(
                    store, expected_sha256=doc.body_sha256(), mode=mode
                )

    assert record()["versionSeq"] == 1
    plan.write_text(original + "\nAdded.\n", encoding="utf-8")
    assert record("new-version")["versionSeq"] == 2
    plan.write_text(original, encoding="utf-8")
    back = record()
    assert (back["versionSeq"], back["created"]) == (3, True)


def test_runs_record_version_requires_the_mode_once_recorded(tmp_path):
    client, headers, state, base, ann, _old = _runs_world(tmp_path)
    drifted = "# Heading\n\ntext drifted"
    _drift(tmp_path, state, drifted)
    refused = client.post(
        f"{base}/versions", headers=headers, json={"expectedSha256": _sha(drifted)}
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "VERSION_CHOICE_REQUIRED"
    done = client.post(
        f"{base}/versions", headers=headers,
        json={"expectedSha256": _sha(drifted), "mode": "amend"},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    data = done.json()["data"]
    assert (data["versionSeq"], data["amendRev"]) == (1, 1)
    page = client.get(f"{base}/annotations").json()["data"]
    assert [a["id"] for a in page["annotations"]] == [ann["id"]]
    _drift(tmp_path, state, "# Heading\n\ntext")  # back to v1's own text
    newer = client.post(
        f"{base}/versions", headers=headers,
        json={"expectedSha256": _sha("# Heading\n\ntext"), "mode": "new-version"},
    )  # fmt: skip
    assert newer.status_code == 200, newer.text
    assert newer.json()["data"]["versionSeq"] == 2


# ---- 12. system writes of a stored page's metadata amend it -------------------


def test_label_and_result_review_writes_amend_the_page(tmp_path, monkeypatch):
    import test_managed_workflow as wf
    from writekit import invoke

    from expnote.research import lifecycle
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.runs import RunRow, RunsJoin
    from expnote.research.view import open_view
    from expnote.research.writeback import project_state_dir

    monkeypatch.setattr(wf, "PID", "mockid")
    statuses = {"current-run": "running"}

    def runs(_workspaces, ids):
        rows = [RunRow(k, "study", "replication", statuses[k], "", "") for k in ids]
        return RunsJoin(rows, [], {}, [])

    monkeypatch.setattr(lifecycle, "join_runs", runs)
    assert invoke("project", "init", "mockid", "--apply", "--json").exit_code == 0
    plan = wf.PLAN
    wf.ok("new", "plan", "--id", plan, "--title", "Comparison")
    decision = wf.approve(tmp_path)
    made = wf.ok("new", "exec", "--plan", plan, "--stage", "S1", "--title", "S1")
    exec_id, exec_doc = made["id"], made["created"][0]["docId"]
    with open_view("mockid") as view:
        heading = f"## {view.profile.heading_rules}"
    wf.edit_doc(
        exec_doc, lambda t: t.replace(heading, heading + "\n\nUse the protocol.")
    )
    wf.ok("exec", "freeze", exec_id, "--rules-decision", decision)
    stages = wf.spec(
        tmp_path / "stages.json", {exec_id: {"deliverables": ["comparison"]}}
    )
    wf.ok("plan", "checklist", plan, "--from-file", stages)
    wf.ok("plan", "advance", plan, "--to", "running")
    wf.ok("exec", "advance", exec_id, "--to", "running", "--run", "current-run")
    res = wf.ok("new", "res", "--plan", plan, "--title", "Result")["created"][0]
    made = wf.ok("new", "ev", "--plan", plan, "--exec", exec_id, "--title", "Curve")
    ev = made["created"][0]["docId"]
    with open_view("mockid") as view:
        root = view.context.resolved.material_dir
        ident = next(n.get("record_id") for n in view.snapshot.notes if n.doc_id == ev)
    (root / "evidence").mkdir(parents=True, exist_ok=True)
    (root / "evidence" / "curve.json").write_text('{"return": 10}')
    receipt = wf.spec(
        tmp_path / "outputs.json", {"comparison": {"curve": "evidence/curve.json"}}
    )
    wf.ok("ev", "register", ident, "--exec", exec_id, "--from-file", receipt)

    def head(doc_id):
        with AnnotationStore.open("mockid") as store:
            row = store.get("discussion_docs", doc_id)
            amends = store.conn.execute(
                "SELECT COUNT(*) FROM doc_version_amends WHERE doc_id=? "
                "AND version_seq=?",
                (doc_id, row["current_version_seq"]),
            ).fetchone()[0]
            return row["current_version_seq"], amends

    def annotate(doc_id):
        with open_view("mockid") as view:
            from expnote.research.document_model import load_document

            note = next(n for n in view.snapshot.notes if n.doc_id == doc_id)
            kind = "evidence" if note.type.endswith("evidence") else "result"
            doc = load_document(view, kind, note.stem)
            with AnnotationStore.open("mockid") as store, store.transaction():
                return doc.create_annotation(
                    store, body="note", anchor={"exact": "Curve"},
                    expected_sha256=doc.body_sha256(),
                )["id"]  # fmt: skip

    ev_ann = annotate(ev)
    ev_seq, _ = head(ev)
    said = ("--authorization", "Use this label")
    value = ("--value", "Value=reviewed")
    wf.ok("ev", "label", "set", ident, "--row", "...", *value, *said)
    wf.ok("ev", "label", "commit", ident, *said)
    seq, amends = head(ev)
    # (a managed project keeps the label commit in its workflow state)
    assert seq == ev_seq and amends >= 1
    statuses["current-run"] = "finished"
    wf.ok("exec", "advance", exec_id, "--to", "done")
    res_doc = res["docId"]
    res_seq, _ = head(res_doc)
    wf.ok("res", "submit", f"RES-{plan}", "--deviation-impact", "none")
    wf.ok("res", "review", f"RES-{plan}", "--verdict", "pass",
          "--authorization", "I confirm")  # fmt: skip
    seq, amends = head(res_doc)
    # (a managed project keeps the result review in its workflow state)
    assert seq == res_seq
    with AnnotationStore.open("mockid") as store:
        row = store.get("annotations", ev_ann)
        assert row["version_seq"] == store.get("discussion_docs", ev)[
            "current_version_seq"
        ]
    events = [
        json.loads(line)
        for line in (project_state_dir("mockid") / "events.jsonl")
        .read_text()
        .splitlines()
    ]
    ops = {
        (e["payload"].get("command"), e["payload"].get("op"))
        for e in events
        if e["payload"].get("docId") in (ev, res_doc)
    }
    assert ("ev label set", "edit-row.amend") in ops


def test_metadata_edits_amend_and_a_reopen_mark_is_a_new_version():
    from types import SimpleNamespace

    from expnote.research import writes

    class View:
        def edit(self, note, op, address, **kwargs):
            return kwargs

        def file_sha256(self, rel):
            return "0" * 64

    note = SimpleNamespace(rel="x.md")
    items = [("status", "done")]
    assert writes._fm_edit(View(), note, items, None)["version_mode"] == "amend"
    assert writes._result_edit(View(), note, items, None)["version_mode"] == "amend"
    kept = writes._fm_edit(View(), note, items, None, version_mode=None)
    assert kept["version_mode"] is None


# ---- review round 2: authors, empty amends, the Runs app's save ---------------


def test_doc_update_amend_is_recorded_as_the_system(tmp_path):
    _client, _h, state, _base, _ann, _old = _runs_world(tmp_path)
    args = ["doc", "update", "doc-a", "--workspace-dir", str(state)]
    done = runner.invoke(cli_app, [*args, "--body", "# Heading\n\nfixed", "--amend"])
    assert done.exit_code == 0, done.output
    (row,) = _amends(state)
    assert (row["author_type"], row["author_model"]) == ("system", None)


def test_an_amendment_without_a_model_is_the_actors():
    from expnote.research.discussions import _amend_author_of

    assert _amend_author_of(None, "cli")["author_type"] == "system"
    assert _amend_author_of(None, "gui")["author_type"] == "user"
    agent = _amend_author_of(None, "agent:model-x")
    assert (agent["author_type"], agent["author_model"]) == ("agent", "model-x")
    named = _amend_author_of("model-y", "cli")
    assert (named["author_type"], named["author_model"]) == ("agent", "model-y")


def test_saving_a_drifted_body_back_to_its_recorded_text_is_no_amendment(tmp_path):
    client, headers, state, base, _ann, old = _runs_world(tmp_path)
    _drift(tmp_path, state, "# Heading\n\ntext drifted")
    done = client.put(
        f"{base}/body", headers=headers,
        json={"body": old, "expectedSha256": _sha("# Heading\n\ntext drifted"),
              "mode": "amend"},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    data = done.json()["data"]
    assert data["version"] == {"seq": 1, "amendRev": 0}
    assert data["amended"] is False
    assert _amends(state) == []
    with runs_docs.open_readonly(state) as store:
        actions = [
            r[0] for r in store.conn.execute("SELECT action FROM annotation_events")
        ]
    assert "amend" not in actions


def test_publishing_a_report_again_unchanged_is_a_no_op(tmp_path, monkeypatch):
    from test_batches import TOPIC, World, text

    from expnote.research import discussions
    from expnote.research.registry import open_project

    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    world = World(tmp_path)
    doc = world.doc

    def publish(mode):
        return discussions.publish(
            open_project("mockid"), round_id=TOPIC, slug="first", title="First",
            raw=text("Placeholder", "First line of placeholder text."),
            doc_id=doc["doc_id"], expected_version=doc["current_sha256"],
            model="model-x", dispatcher="d", mode=mode, apply=True,
        ).data  # fmt: skip

    for mode in (None, "amend", "new-version"):
        data = publish(mode)
        assert data["version"] == {"seq": 1, "amendRev": 0}, mode
        assert "amended" not in data, mode


def test_the_runs_app_save_reports_and_audits_its_version(tmp_path):
    client, headers, state, _base, _ann, _old = _runs_world(tmp_path)
    row = client.get("/api/docs/doc-a").json()
    done = client.patch(
        "/api/docs/doc-a", headers=headers,
        json={"body": "# Heading\n\ntext, fixed", "mode": "amend",
              "expected_updated_at": row["updated_at"]},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    data = done.json()
    assert data["version"] == {"seq": 1, "amendRev": 1} and data["amended"] is True
    events = [
        json.loads(line)
        for line in (state / "events.jsonl").read_text().splitlines()
        if '"doc.update"' in line
    ]
    payload = events[-1]["payload"]
    assert payload["version"] == {"seq": 1, "amendRev": 1}
    assert payload["amended"] is True
