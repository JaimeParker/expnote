"""Source lookup and immutable historical draft regression checks."""

from pathlib import Path

import pytest
from test_annotation_store import seeded

from expnote.research.annotation_store import AnnotationStore
from expnote.research.discussions import source_locate
from expnote.research.errors import ResearchError

FIXTURE = Path(__file__).parent / "fixtures/discussion_topic"


@pytest.mark.parametrize(
    "exact,line",
    [
        ("An inline formula x accompanies bold text, code, and a link label.", 20),
        ("Second placeholder bullet. by user: Keep this note.", 23),
        ("A quoted placeholder paragraph.", 25),
        ("x + y = z", 28),
        ("a_i", 33),
        ("sample placeholder", 36),
        ("2 Examples", 18),
    ],
)
def test_source_normalization(exact, line):
    text = (FIXTURE / "03_summary_reply_to_02.md").read_text()
    found = source_locate(
        text, {"exact": exact, "sectionPath": ["Placeholder summary", "2 Examples"]}
    )
    assert found["match"] in {"exact", "normalized"}
    assert found["lineStart"] <= line <= found["lineEnd"]
    assert len(found["excerpt"]) <= 800


def test_section_restricts_duplicate_text():
    text = "# Title\n\n## A\n\nSame text\n\n## **B**\n\nSame text\n"
    found = source_locate(text, {"exact": "Same text", "sectionPath": ["Title", "B"]})
    assert found["lineStart"] == 9


def test_historical_drafts_remain_publishable():
    with seeded() as store, store.transaction():
        batch = store.create_batch("DOC-0001", expected_version="abc", author_id="user")
        ann = store.add_annotation(
            "DOC-0001",
            expected_version="abc",
            body="draft",
            anchor={},
            batch_id=batch["batch_id"],
        )
        store.add_version("DOC-0001", expected_version="abc", sha256="def")
        store.publish_batch(
            batch["batch_id"],
            expected_version=store.get("review_batches", batch["batch_id"])["version"],
        )
        assert store.get("annotations", ann["id"])["version_seq"] == 1


@pytest.mark.parametrize("body", ["", "  \n\t"])
def test_empty_store_reply(body):
    with seeded() as store, store.transaction():
        ann = store.add_annotation(
            "DOC-0001", expected_version="abc", body="question", anchor={}
        )
        with pytest.raises(ResearchError, match="nonempty"):
            store.reply(
                ann["id"], expected_version="abc", expected_ann_version=1, body=body
            )
        assert store.rows("annotation_replies") == []


def test_fixture_rendered_blocks(tmp_path):
    import json
    import xml.etree.ElementTree as ET

    from minivault import build_vault, make_context

    from expnote.research.render import render_discussion
    from expnote.research.view import open_view

    root, proj = build_vault(tmp_path)
    with open_view(context=make_context(root, proj)) as view, seeded() as store:
        for file in FIXTURE.rglob("*.md"):
            text = file.read_text()
            html = render_discussion(text, view, store)
            tree = ET.fromstring("<div>" + html + "</div>")
            for block in tree.iter():
                if (
                    block.tag
                    not in {
                        "p",
                        "li",
                        "td",
                        "th",
                        "h1",
                        "h2",
                        "h3",
                        "blockquote",
                        "pre",
                    }
                    and "math" not in block.get("class", "").split()
                ):
                    continue
                exact = "".join(block.itertext()).strip()
                found = source_locate(
                    text,
                    {
                        "exact": exact,
                        "sectionPath": json.loads(block.get("data-section-path", "[]")),
                    },
                )
                assert found["match"] in {"exact", "normalized"}, (
                    file.name,
                    exact,
                    found,
                )
                if block.get("data-block-idx") is not None:
                    fallback = source_locate(
                        text,
                        {
                            "exact": "nonexistent selection",
                            "blockIndex": int(block.get("data-block-idx")),
                            "sectionPath": json.loads(
                                block.get("data-section-path", "[]")
                            ),
                        },
                    )
                    assert fallback["match"] == "block", (file.name, exact, fallback)
                    assert fallback["lineStart"] <= found["lineEnd"]
                    assert fallback["lineEnd"] >= found["lineStart"]


def test_empty_cli_reply_and_numbered_show(tmp_path):
    from test_discussions import command, publish_fixture, respond_fixture
    from writekit import registered_vault

    registered_vault(tmp_path)
    command("topic", "new", "round", "--title", "Round", "--apply")
    source = tmp_path / "source.md"
    source.write_text("# Heading\n\nText\n")
    doc = publish_fixture(str(source), topic="round", summary=False)["data"]["document"]
    with AnnotationStore.open("off2on") as store, store.transaction():
        ann = store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="question",
            anchor={},
        )
    source.write_text(" \n\t")
    respond_fixture(
        tmp_path, {"replies": [{"to": ann["id"], "body": source.read_text()}]}, code=2
    )
    shown = command("show", doc["doc_id"], "--lines", "2:3")["data"]
    assert shown["text"] == "2: \n3: Text"
    assert shown["file_key"] == doc["file_key"]


def test_rewrite_drafts_and_store_failure_preserve_disk(tmp_path, monkeypatch):
    from test_discussions import command
    from writekit import registered_vault

    from expnote.research.discussions import publish
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import file_path

    registered_vault(tmp_path)
    command("topic", "new", "round", "--title", "Round", "--apply")
    context = open_project("off2on")
    args = dict(round_id="round", slug="test", title="Test", apply=True)
    doc = publish(context, raw=b"original", **args).data["document"]
    path = file_path(context.resolved, doc["file_key"])
    with AnnotationStore.open("off2on") as store, store.transaction():
        batch = store.create_batch(
            doc["doc_id"], expected_version=doc["current_sha256"], author_id="user"
        )
        store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="draft",
            anchor={},
            batch_id=batch["batch_id"],
        )
    rewrite = dict(
        **args, doc_id=doc["doc_id"], expected_version=doc["current_sha256"], raw=b"new"
    )
    with pytest.raises(ResearchError) as error:
        publish(context, **rewrite)
    assert error.value.code == "DRAFTS_PENDING"
    assert path.read_bytes() == b"original"
    with AnnotationStore.open("off2on") as store, store.transaction():
        store.publish_batch(
            batch["batch_id"],
            expected_version=store.get("review_batches", batch["batch_id"])["version"],
        )
        store.ack("main", [a["id"] for a in store.rows("annotations")])

    def fail(*args, **kwargs):
        raise RuntimeError("injected store failure")

    monkeypatch.setattr(AnnotationStore, "add_version", fail)
    with pytest.raises(RuntimeError, match="injected"):
        publish(context, **rewrite)
    assert path.read_bytes() == b"original"
    with AnnotationStore.open("off2on") as store:
        assert store.get("discussion_docs", doc["doc_id"])["current_version_seq"] == 1


def test_reply_cli_uses_annotation_version_and_fixed_agent_identity(tmp_path):
    from test_discussions import command, publish_fixture, respond_fixture
    from writekit import registered_vault

    registered_vault(tmp_path)
    command("topic", "new", "topic", "--title", "Topic", "--apply")
    source = tmp_path / "source.md"
    source.write_text("# Report\n")
    doc = publish_fixture(str(source), topic="topic", summary=False)["data"]["document"]
    with AnnotationStore.open("off2on") as store, store.transaction():
        ann = store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="question",
            anchor={},
        )
    with AnnotationStore.open("off2on") as store, store.transaction():
        from expnote.research.registry import open_project
        from expnote.research.storage_paths import file_path
        from expnote.research.workflow import persist_revision

        file_path(open_project("off2on").resolved, doc["file_key"]).write_bytes(b"new")
        store.add_version(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            sha256=persist_revision("off2on", b"new"),
        )
    source.write_text("Answer")
    respond_fixture(tmp_path, {"replies": [{"to": ann["id"], "body": "Answer"}]})
    with AnnotationStore.open("off2on") as store:
        reply = store.rows("annotation_replies")[0]
    assert reply["target_version_sha256"] == doc["current_sha256"]
    assert reply["author_type"] == "agent"
    assert reply["author_id"] == "agent"


@pytest.mark.parametrize("option", ["--expected-version", "--author-id"])
def test_reply_rejects_removed_options(option):
    from test_discussions import invoke

    result = invoke(
        "discuss",
        "respond",
        "response.yaml",
        option,
        "value",
    )
    assert result.exit_code == 2
    assert "No such option" in result.output


def test_ingest_inline_and_rewrite_guards(tmp_path):
    import json

    from test_discussions import command
    from writekit import registered_vault

    from expnote.research.discussions import health, publish
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import file_path

    registered_vault(tmp_path)
    command("topic", "new", "topic", "--title", "Topic", "--apply")
    context = open_project("off2on")
    raw = (FIXTURE / "03_summary_reply_to_02.md").read_bytes()
    args = dict(round_id="topic", slug="report", title="Report", apply=True)
    doc = publish(context, raw=raw, **args).data["document"]
    path = file_path(context.resolved, doc["file_key"])
    edited = raw.replace(
        b"First placeholder bullet.", b"First placeholder bullet. by user: X"
    )
    assert edited != raw
    path.write_bytes(edited)
    from expnote.research.annotation_store import store_path

    before = store_path("off2on").read_bytes()
    assert any(f[0] == "DISCUSS_EXTERNAL_EDIT" for f in health(context))
    assert store_path("off2on").read_bytes() == before
    rewrite = dict(
        **args, doc_id=doc["doc_id"], expected_version=doc["current_sha256"], raw=b"new"
    )
    with pytest.raises(ResearchError) as error:
        publish(context, force_unread=True, **rewrite)
    assert error.value.code == "EXTERNAL_EDIT_PENDING"
    result = command("read", "--reader", "main")
    assert len(result["meta"]["ingested"]) == 1
    with AnnotationStore.open("off2on") as store:
        ann = store.rows("annotations")[0]
        assert ann["body"] == "X"
        assert ann["attribution"] == "marked"
        assert ann["kind"] == "comment"
        anchor = json.loads(ann["anchor_json"])
        assert anchor["match"] == "exact"
        assert anchor["insertAt"]["column"] > 1
        current = store.get("discussion_docs", doc["doc_id"])
        assert current["current_sha256"] == doc["current_sha256"]
        assert current["current_version_seq"] == 1
        assert store.rows("doc_versions")[-1]["canonical"] == 0
    assert path.read_bytes() == edited
    assert command("read", "--reader", "main")["meta"]["ingested"] == []
    with pytest.raises(ResearchError) as error:
        publish(context, **rewrite)
    assert error.value.code == "FEEDBACK_UNREAD"
    new = publish(context, force_unread=True, **rewrite).data["document"]
    assert new["disk_sha256"] == new["current_sha256"]
    assert command("read", "--reader", "main")["meta"]["ingested"] == []


def test_ingest_replacement_deletion_and_idempotent_store(tmp_path):
    import json

    from test_discussions import command
    from writekit import registered_vault

    from expnote.research.discussions import ingest_drift, publish
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import file_path

    registered_vault(tmp_path)
    command("topic", "new", "topic", "--title", "Topic", "--apply")
    context = open_project("off2on")
    doc = publish(
        context,
        round_id="topic",
        slug="r",
        title="R",
        raw=b"Old sentence.\n\nKeep\n\nRemove me\n",
        apply=True,
    ).data["document"]
    path = file_path(context.resolved, doc["file_key"])
    path.write_bytes(b"New sentence.\n\nKeep\n\n")
    items = ingest_drift(context)
    assert len(items) == 2
    assert all(a["kind"] == "edit_suggestion" for a in items)
    assert json.loads(items[0]["edit_json"])["before"] == "Old sentence."
    assert json.loads(items[0]["edit_json"])["after"] == "New sentence."
    assert items[1]["body"] == ""
    assert json.loads(items[1]["edit_json"])["before"] == "Remove me"
    assert ingest_drift(context) == []
    with AnnotationStore.open("off2on") as store, store.transaction():
        assert (
            store.ingest(
                doc["doc_id"],
                base_sha=doc["current_sha256"],
                edited_sha=store.get("discussion_docs", doc["doc_id"])["disk_sha256"],
                hunk_no=1,
                body="ignored",
                anchor={},
            )
            is None
        )


def test_block_ordinal_fallback():
    text = "# Title\n\n- One\n- Two\n\n> Quote\n\nParagraph\n"
    # DOM preorder: h1, li, li, blockquote, p, p.
    for ordinal, line in [(0, 1), (1, 3), (2, 4), (3, 6), (4, 6), (5, 8)]:
        found = source_locate(text, {"exact": "missing", "blockIndex": ordinal})
        assert found["match"] == "block"
        assert found["lineStart"] == line
