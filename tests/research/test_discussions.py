"""Discussion Phase 1 CLI and byte preservation checks."""

import json

from writekit import data, invoke, registered_vault

from expnote.research.annotation_export import export_bytes, parse_export, restore_rows
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.discussions import doc_text
from expnote.research.registry import open_project


def stored_text(sha):
    with AnnotationStore.open_for_preview("mockid") as store:
        return doc_text(store, sha, "mockid")


def command(*args, code=0):
    result = invoke("discuss", *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def publish_fixture(source, topic="20261207_round", summary=False):
    from pathlib import Path

    from expnote.research.storage_paths import document_dir

    context = open_project("mockid")
    root = document_dir(context.resolved, context.profile, "discuss") / topic
    target = root / ("01_summary.md" if summary else "reports/01_test.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(Path(source).read_bytes())
    result = command(
        "publish", str(target), "--topic", topic, "--allow-no-author-block", "--apply"
    )
    result["data"]["document"] = result["data"]["documents"][0]
    return result


def respond_fixture(tmp_path, payload, code=0, apply=True):
    import yaml

    path = tmp_path / "response.yaml"
    path.write_text(yaml.safe_dump(payload))
    return command("respond", str(path), *(["--apply"] if apply else []), code=code)


def test_publish_rewrite_diff_export_and_dry_run(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", code=4)
    assert not store_path("mockid").exists()
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    source = tmp_path / "report.md"
    source.write_text("“quote” $$x$$ |\n")
    first = publish_fixture(source)["data"]["document"]
    from expnote.research.storage_paths import file_path

    target = file_path(open_project("mockid").resolved, first["file_key"])
    source.write_text("new version\n")
    command(
        "publish",
        "--new-version",
        str(target),
        "--from",
        str(source),
        "--allow-no-author-block",
        "--apply",
    )
    assert stored_text(first["current_sha256"]) == "“quote” $$x$$ |\n"
    assert "-“quote”" in command("diff", first["doc_id"])["data"]["unified"]


def test_verbatim_export_restore_and_draft_exclusion(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    source = tmp_path / "source.md"
    source.write_text('$$x$$ | "quoted"')
    doc = publish_fixture(source)["data"]["document"]
    body = 'straight " curly “ $$x$$ |\n'
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body=body,
            anchor={},
            ask=True,
        )
        batch = store.create_batch(
            doc["doc_id"], expected_version=doc["current_sha256"], author_id="user"
        )
        store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="SECRET DRAFT",
            anchor={},
            batch_id=batch["batch_id"],
        )
        raw = export_bytes(store)
        assert b"SECRET DRAFT" not in raw
    with AnnotationStore.memory() as restored, restored.transaction():
        restore_rows(restored, parse_export(raw))
        assert restored.inbox("agent")[0]["body"] == body
    assert command("read") == command("read")
    assert data("next", "--json")


def test_summary_single_chain_and_decision_reuse(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    source = tmp_path / "summary.md"
    source.write_text("# Summary\n")
    doc = publish_fixture(source, summary=True)["data"]["document"]
    respond_fixture(
        tmp_path, {"questions": [{"at": "01", "exact": "Summary", "body": "What now?"}]}
    )
    basis = command("relay", "--quote", "Accepted", "--apply")["data"]["annotation"]
    respond_fixture(
        tmp_path,
        {
            "rulings": [
                {
                    "title": "Rule",
                    "decided": "Do this",
                    "reason": "Accepted",
                    "basis": basis["id"],
                }
            ]
        },
    )
    assert command("rulings")["data"]["items"][0]["confirmed_by"] == "agent-for-user"
    assert (
        command("versions", doc["doc_id"])["data"]["items"][0]["annotation_count"] == 1
    )


def test_import_folder_and_health(tmp_path):
    registered_vault(tmp_path)
    source = tmp_path / "external"
    (source / "reports").mkdir(parents=True)
    (source / "01_summary.md").write_bytes(b"# Summary\r\n")
    (source / "reports/02_a.md").write_bytes(b"# Report\n")
    result = command("import", "--round", "round", "--source", str(source), "--apply")
    assert len(result["data"]["documents"]) == 2
    assert (source / "01_summary.md").read_bytes() == b"# Summary\r\n"
    from expnote.research.discussions import health

    assert health(open_project("mockid")) == []
    dest = tmp_path / "out"
    command(
        "export",
        "--round",
        "round",
        "--dest",
        str(dest),
        "--include-annotations",
        "--include-revisions",
        "--apply",
    )
    assert (dest / "01_summary.md").read_bytes() == b"# Summary\r\n"
    assert (dest / "_annotations/annotations.jsonl").is_file()


def test_concurrent_report_allocation_and_external_snapshot(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from expnote.research.discussions import publish
    from expnote.research.storage_paths import file_path

    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    context = open_project("mockid")

    def write(slug):
        return publish(
            context,
            round_id="20261207_round",
            slug=slug,
            title=slug,
            raw=slug.encode(),
            apply=True,
        ).data["document"]

    with ThreadPoolExecutor(max_workers=2) as executor:
        docs = list(executor.map(write, ["one", "two"]))
    assert {d["seq"] for d in docs} == {1, 2}
    doc = docs[0]
    path = file_path(context.resolved, doc["file_key"])
    assert not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"external edit")
    from expnote.research.discussions import prepare_store

    prepare_store(context)
    result = publish(
        context,
        force_unread=True,
        round_id="20261207_round",
        slug="one",
        title="one",
        raw=b"new",
        doc_id=doc["doc_id"],
        expected_version=doc["current_sha256"],
        apply=True,
        mode="new-version",
    )
    assert result.data["document"]["current_version_seq"] == 2
    assert path.read_bytes() == b"external edit"
    with AnnotationStore.open_for_preview("mockid") as store:
        history = [
            v for v in store.rows("doc_versions") if v["doc_id"] == doc["doc_id"]
        ]
    assert [v["source"] for v in history] == ["publish", "publish"]
    assert stored_text(history[1]["sha256"]) == "new"


def test_restore_replace_and_mutation_previews(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    ann = command("relay", "--quote", "Question", "--apply")["data"]["annotation"]
    respond_fixture(
        tmp_path,
        {"replies": [{"to": ann["id"], "body": "Answer"}]},
        code=4,
        apply=False,
    )
    command("ack", ann["id"], code=4)
    context = open_project("mockid")
    target = context.resolved.material_dir / "ops/annotations"
    before = {p: p.read_bytes() for p in sorted(target.rglob("*.jsonl"))}
    assert before
    preview = command("restore-store", "--replace", code=4)
    restored = command("restore-store", "--replace", "--apply")
    assert {p: p.read_bytes() for p in sorted(target.rglob("*.jsonl"))} == before
    # The JSONL is a partial backup: both runs say so and name the bundle restore.
    for result in (preview, restored):
        (partial,) = [
            w for w in result["warnings"] if w["code"] == "STORE_RESTORE_PARTIAL"
        ]
        assert "restore-export" in partial["remediation"]
        assert "_warnings" not in result["data"]


def test_round_annotation_export_is_scoped(tmp_path):
    registered_vault(tmp_path)
    for name in ("one", "two"):
        topic = f"20261207_{name}"
        command("topic", "new", topic, "--title", name, "--apply")
        source = tmp_path / f"{name}.md"
        source.write_text(name)
        doc = publish_fixture(str(source), topic=topic, summary=False)["data"][
            "document"
        ]
        with AnnotationStore.open("mockid") as store, store.transaction():
            store.add_annotation(
                doc["doc_id"],
                expected_version=doc["current_sha256"],
                body=f"only-{name}",
                anchor={},
            )
    with AnnotationStore.open_for_preview("mockid") as store:
        raw = export_bytes(store, round_id="20261207_one")
        assert b"only-one" in raw and b"only-two" not in raw
    with AnnotationStore.memory() as restored, restored.transaction():
        restore_rows(restored, parse_export(raw))
        assert len(restored.rows("discussion_rounds")) == 1


def test_health_reports_pending_migration_without_writing(tmp_path):
    from test_annotation_store import legacy_store

    from expnote.research.discussions import health

    registered_vault(tmp_path)
    path = store_path("mockid")
    path.parent.mkdir(parents=True, exist_ok=True)
    legacy_store(path).close()
    before = path.read_bytes()
    assert health(open_project("mockid"))[0][0] == "DISCUSS_MIGRATION_PENDING"
    assert path.read_bytes() == before
    assert not path.with_name("annotations.sqlite.v1.bak").exists()


def test_atomic_import_roundtrip_and_feedback(tmp_path):
    from pathlib import Path

    from expnote.research.discussions import health, sync_feedback_export
    from expnote.research.storage_paths import document_dir

    registered_vault(tmp_path)
    source = Path(__file__).parent / "fixtures/discussion_topic"
    plan = command("import", str(source), "--topic", "fixture", code=4)["data"]
    assert not store_path("mockid").exists()
    assert plan["byUserPassages"] == 3
    assert [d["rule"] for d in plan["documents"] if d["seq"] in (4, 5)] == [
        "cited_by:06"
    ] * 2
    command("import", str(source), "--topic", "fixture", "--apply")
    context = open_project("mockid")
    root = document_dir(context.resolved, context.profile, "discuss") / "fixture"
    with AnnotationStore.open("mockid") as store:
        assert [r["round_no"] for r in store.rows("discussion_rounds")] == [1, 2, 3, 4]
        assert all(r["status"] == "closed" for r in store.rows("discussion_rounds"))
        items = store.rows("annotations")
        assert len(items) == 3 and all(a["origin"] == "import" for a in items)
        feedback = root.parent / "_expnote/FEEDBACK.md"
        assert all(a["body"] in feedback.read_text() for a in items)
        ann = items[0]
        with store.transaction():
            store.reply(
                ann["id"],
                body="Verbatim reply $$x$$\n",
                author_type="agent",
                author_id="main",
                expected_version=ann["version_sha256"],
                expected_ann_version=ann["version"],
            )
        sync_feedback_export(context, store, "fixture")
        assert "Verbatim reply $$x$$\n" in feedback.read_text()
        feedback.write_text("hand edited")
        import pytest

        from expnote.research.errors import ResearchError

        with pytest.raises(ResearchError, match="changed outside"):
            sync_feedback_export(context, store, "fixture")
        sync_feedback_export(context, store, "fixture", force=True)
    assert not [f for f in health(context) if f[0] == "DISCUSS_ORPHAN_FILE"]
    dest = tmp_path / "out"
    command("export", "--topic", "fixture", "--dest", str(dest), "--apply")
    for path in source.rglob("*.md"):
        assert path.read_bytes() == (root / path.relative_to(source)).read_bytes()
        assert path.read_bytes() == (dest / path.relative_to(source)).read_bytes()


def test_import_invalid_plan_writes_nothing(tmp_path):
    from expnote.research.storage_paths import document_dir

    registered_vault(tmp_path)
    source = tmp_path / "bad"
    source.mkdir()
    (source / "01_a.md").write_text("# A")
    (source / "01_z.md").write_text("# Z")
    command("import", str(source), "--apply", code=5)
    assert not store_path("mockid").exists()
    context = open_project("mockid")
    assert not (
        document_dir(context.resolved, context.profile, "discuss") / "bad"
    ).exists()


def test_import_commit_failure_removes_files_and_rows(tmp_path, monkeypatch):
    import contextlib

    import pytest

    from expnote.research.discuss_cli import import_docs
    from expnote.research.storage_paths import document_dir
    from expnote.research.writeback import project_state_dir

    registered_vault(tmp_path)
    source = tmp_path / "failure"
    source.mkdir()
    (source / "01_a.md").write_bytes(b"# A\r\n")
    original = AnnotationStore.transaction

    @contextlib.contextmanager
    def fail_commit(store):
        with original(store):
            yield
            raise OSError("simulated commit failure")

    monkeypatch.setattr(AnnotationStore, "transaction", fail_commit)
    # Invoke the command callback: the injected I/O error ends as the coded
    # IO_ERROR exit (6), after the rollback below.
    import typer

    with pytest.raises(typer.Exit) as exited:
        import_docs(
            source_path=str(source),
            source=None,
            topic="failure",
            title=None,
            map_file=None,
            project="mockid",
            as_json=True,
            apply=True,
        )
    assert exited.value.exit_code == 6
    context = open_project("mockid")
    assert not (
        document_dir(context.resolved, context.profile, "discuss") / "failure"
    ).exists()
    assert not list((project_state_dir("mockid") / "revisions").glob("*.md"))
    with AnnotationStore.open_for_preview("mockid") as store:
        assert store.rows("discussion_topics") == []
        assert store.rows("discussion_docs") == []


def test_import_map_and_generated_directory_exclusion(tmp_path):
    registered_vault(tmp_path)
    source = tmp_path / "mapped"
    (source / "_expnote").mkdir(parents=True)
    (source / "_expnote/FEEDBACK.md").write_text("generated")
    (source / "01_summary.md").write_text("# Summary")
    (source / "note.md").write_text("# Note")
    command("import", str(source), code=5)
    mapping = tmp_path / "map.yaml"
    mapping.write_text("note.md: {seq: 2, kind: note, round: 1}\n")
    result = command("import", str(source), "--map", str(mapping), "--apply")
    assert len(result["data"]["documents"]) == 2


def test_new_topic_id_is_dated_slug(tmp_path):
    """A new topic is `YYYYMMDD_<slug>` with a real date."""
    registered_vault(tmp_path)
    command("topic", "new", "20261207_warmup-method", "--title", "Warmup", code=4)
    command("topic", "new", "20261207_warmup-method", "--title", "Warmup", "--apply")
    command("topic", "new", "20261207_a_b-c_主题", "--title", "Mixed", "--apply")
    listed = command("topic", "list")["data"]["items"]
    assert sorted(t["topic_id"] for t in listed) == [
        "20261207_a_b-c_主题",
        "20261207_warmup-method",
    ]


def test_new_topic_id_refuses_other_names(tmp_path):
    """Creation only: dry run and --apply both refuse a name that is not dated."""
    from writekit import invoke

    from expnote.research.storage_paths import document_dir

    registered_vault(tmp_path)
    context = open_project("mockid")
    root = document_dir(context.resolved, context.profile, "discuss")
    bad_ids = (
        "topic",
        "warmup-method",
        "2026-12-07_topic",
        "20261207-topic",
        "20261207_",
        "20261301_foo",
        "20260230_foo",
        "topic_20261207",
    )
    for topic_id in bad_ids:
        for apply in ((), ("--apply",)):
            error = command(
                "topic", "new", topic_id, "--title", "T", *apply, code=2
            )["error"]
            assert error["code"] == "USAGE_BAD_OPTION", (topic_id, error)
            assert "YYYYMMDD_<slug>" in error["message"]
            assert "YYYYMMDD_<slug>" in error["remediation"]
            assert not (root / topic_id).exists(), topic_id
    text = invoke("discuss", "topic", "new", "topic", "--title", "T", "--apply")
    assert text.exit_code == 2 and "USAGE_BAD_OPTION" in text.output
    assert "Traceback" not in text.output
    with AnnotationStore.open_for_preview("mockid") as store:
        assert store.rows("discussion_topics") == []


def test_legacy_topic_ids_stay_readable(tmp_path):
    """Only creation is validated: existing ids keep working."""
    registered_vault(tmp_path)
    source = tmp_path / "legacy"
    (source / "reports").mkdir(parents=True)
    (source / "01_summary.md").write_text("# Summary\n\nBody.\n")
    (source / "reports/02_a.md").write_text("# Report\n")
    legacy = "placeholder_discussion_20260101"
    command("import", str(source), "--topic", legacy, "--apply")
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.create_round("sample_main_line_20260102", title="In the store")
    assert sorted(t["topic_id"] for t in command("topic", "list")["data"]["items"]) == [
        legacy,
        "sample_main_line_20260102",
    ]
    shown = command("topic", "show", legacy)["data"]["topic"]
    assert shown["topic_id"] == legacy
    command("read", "--topic", legacy)
    command("round", "list", "--topic", legacy)
    command("export", "--topic", legacy, "--dest", str(tmp_path / "out"), "--apply")
    assert (tmp_path / "out" / "01_summary.md").is_file()
