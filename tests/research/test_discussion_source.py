"""Source lookup and immutable historical draft regression checks."""

from pathlib import Path

import pytest
from test_annotation_store import seeded

from expnote.research.annotation_store import AnnotationStore
from expnote.research.discussions import _source_blocks, source_locate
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
                            "anchorLayout": 2,
                            "sectionPath": json.loads(
                                block.get("data-section-path", "[]")
                            ),
                        },
                    )
                    assert fallback["match"] == "block", (file.name, exact, fallback)
                    # A short block duplicated earlier in the source is found by
                    # exact search at its first copy; its own block excerpt then
                    # holds the block text instead of overlapping that copy.
                    assert (
                        fallback["lineStart"] <= found["lineEnd"]
                        or exact in fallback["excerpt"]
                    )
                    assert (
                        fallback["lineEnd"] >= found["lineStart"]
                        or exact in fallback["excerpt"]
                    )


def test_empty_cli_reply_and_numbered_show(tmp_path):
    from test_discussions import command, publish_fixture, respond_fixture
    from writekit import registered_vault

    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    source = tmp_path / "source.md"
    source.write_text("# Heading\n\nText\n")
    doc = publish_fixture(str(source), topic="20261207_round", summary=False)[
        "data"
    ]["document"]
    with AnnotationStore.open("mockid") as store, store.transaction():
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
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    context = open_project("mockid")
    args = dict(round_id="20261207_round", slug="test", title="Test", apply=True)
    doc = publish(context, raw=b"original", **args).data["document"]
    path = file_path(context.resolved, doc["file_key"])
    with AnnotationStore.open("mockid") as store, store.transaction():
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
        **args,
        doc_id=doc["doc_id"],
        expected_version=doc["current_sha256"],
        raw=b"new",
        mode="new-version",
    )
    with pytest.raises(ResearchError) as error:
        publish(context, **rewrite)
    assert error.value.code == "DRAFTS_PENDING"
    assert not path.exists()  # publishing writes no file
    with AnnotationStore.open("mockid") as store, store.transaction():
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
    assert not path.exists()
    with AnnotationStore.open("mockid") as store:
        assert store.get("discussion_docs", doc["doc_id"])["current_version_seq"] == 1


def test_reply_cli_uses_annotation_version_and_fixed_agent_identity(tmp_path):
    from test_discussions import command, publish_fixture, respond_fixture
    from writekit import registered_vault

    registered_vault(tmp_path)
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    source = tmp_path / "source.md"
    source.write_text("# Report\n")
    doc = publish_fixture(str(source), topic="20261207_topic", summary=False)[
        "data"
    ]["document"]
    with AnnotationStore.open("mockid") as store, store.transaction():
        ann = store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="question",
            anchor={},
        )
    with AnnotationStore.open("mockid") as store, store.transaction():
        from expnote.research.registry import open_project
        from expnote.research.storage_paths import file_path
        from expnote.research.workflow import persist_revision

        file_path(open_project("mockid").resolved, doc["file_key"]).write_bytes(b"new")
        store.add_version(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            sha256=persist_revision("mockid", b"new"),
        )
    source.write_text("Answer")
    respond_fixture(tmp_path, {"replies": [{"to": ann["id"], "body": "Answer"}]})
    with AnnotationStore.open("mockid") as store:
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


def test_exported_file_edit_is_reported_and_comments_are_imported(tmp_path):
    import json

    from test_discussions import command
    from writekit import registered_vault

    from expnote.research.discussions import apply_doc_export, health, publish
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import file_path

    registered_vault(tmp_path)
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    context = open_project("mockid")
    raw = (FIXTURE / "03_summary_reply_to_02.md").read_bytes()
    args = dict(round_id="20261207_topic", slug="report", title="Report", apply=True)
    doc = publish(context, raw=raw, **args).data["document"]
    path = file_path(context.resolved, doc["file_key"])
    apply_doc_export(context, doc["doc_id"])
    assert path.read_bytes() == raw
    edited = raw.replace(
        b"First placeholder bullet.", b"First placeholder bullet. by user: X"
    )
    assert edited != raw
    path.write_bytes(edited)
    from expnote.research.annotation_store import store_path

    before = store_path("mockid").read_bytes()
    assert any(f[0] == "DISCUSS_EXTERNAL_EDIT" for f in health(context))
    assert store_path("mockid").read_bytes() == before
    # Reading creates nothing from the edited file.
    assert command("read", "--reader", "main")["data"]["items"] == []
    command(
        "doc", "import-comments", doc["doc_id"], "--from", str(path),
        "--agent", "m", "--apply",
    )  # fmt: skip
    with AnnotationStore.open("mockid") as store:
        ann = store.rows("annotations")[0]
        assert ann["body"] == "X"
        assert ann["attribution"] == "marked"
        assert ann["kind"] == "comment"
        anchor = json.loads(ann["anchor_json"])
        assert anchor["match"] == "exact"
        assert "First placeholder bullet." in anchor["about"]["excerpt"]
        current = store.get("discussion_docs", doc["doc_id"])
        assert current["current_sha256"] == doc["current_sha256"]
        assert current["current_version_seq"] == 1
        assert len(store.rows("doc_versions")) == 1
    assert path.read_bytes() == edited
    rewrite = dict(
        **args,
        doc_id=doc["doc_id"],
        expected_version=doc["current_sha256"],
        raw=b"new",
        mode="new-version",
    )
    with pytest.raises(ResearchError) as error:
        publish(context, **rewrite)
    assert error.value.code == "FEEDBACK_UNREAD"
    new = publish(context, force_unread=True, **rewrite).data["document"]
    # disk_sha256 stays what expnote last exported.
    assert new["disk_sha256"] == doc["current_sha256"] != new["current_sha256"]
    assert path.read_bytes() == edited


def test_unmarked_replacement_and_deletion_and_idempotent_store(tmp_path):
    import json

    from test_discussions import command
    from writekit import registered_vault

    from expnote.research.discussions import edit_items, publish
    from expnote.research.registry import open_project

    registered_vault(tmp_path)
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    context = open_project("mockid")
    old = b"Old sentence.\n\nKeep\n\nRemove me\n"
    doc = publish(
        context, round_id="20261207_topic", slug="r", title="R", raw=old, apply=True
    ).data["document"]
    new = b"New sentence.\n\nKeep\n\n"
    loc = dict(path=doc["file_key"], versionSeq=1, sha256=doc["current_sha256"])
    specs = edit_items(
        old.decode().splitlines(), new.decode().splitlines(), loc, dict(loc)
    )
    assert [(x["kind"], x["attribution"]) for x in specs] == [
        ("edit_suggestion", "assumed")
    ] * 2
    assert specs[0]["edit"]["before"] == "Old sentence."
    assert specs[0]["edit"]["after"] == "New sentence."
    assert specs[1]["body"] == "" and specs[1]["edit"]["before"] == "Remove me"
    # import-comments takes none of them: they carry no by user: marker.
    copy = tmp_path / "copy.md"
    copy.write_bytes(new)
    out = command(
        "doc", "import-comments", doc["doc_id"], "--from", str(copy),
        "--agent", "m", "--apply",
    )["data"]  # fmt: skip
    assert out["imported"] == [] and out["ignoredChanges"] == 2
    with AnnotationStore.open("mockid") as store, store.transaction():
        assert store.rows("annotations") == []
        once = dict(
            base_sha=doc["current_sha256"],
            edited_sha="0" * 64,
            hunk_no=1,
            body="kept once",
            anchor={},
        )
        assert store.ingest(doc["doc_id"], **once)["body"] == "kept once"
        assert store.ingest(doc["doc_id"], **once) is None
        assert json.loads(store.rows("annotations")[0]["anchor_json"])[
            "baseSha256"
        ] == doc["current_sha256"]

def test_block_ordinal_fallback():
    text = "# Title\n\n- One\n- Two\n\n> Quote\n\nParagraph\n"
    # DOM preorder: h1, li, li, blockquote, p, p.
    for ordinal, line in [(0, 1), (1, 3), (2, 4), (3, 6), (4, 6), (5, 8)]:
        found = source_locate(text, {"exact": "missing", "blockIndex": ordinal})
        assert found["match"] == "block"
        assert found["lineStart"] == line


def test_source_locate_dual_layout_block_ordinals():
    text = "Paragraph\n- Item $x$\nMore prose\n\n## Heading\n\nFollowing text"
    # Legacy: the list lines stay inside the first paragraph block.
    assert _source_blocks(text, normalize_lists=False) == [(1, 3), (5, 5), (7, 7)]
    # Layout 2: paragraph, item, prose, heading, following paragraph.
    assert _source_blocks(text, normalize_lists=True) == [
        (1, 1),
        (2, 2),
        (3, 3),
        (5, 5),
        (7, 7),
    ]
    legacy = source_locate(text, {"exact": "missing", "blockIndex": 1})
    assert legacy["match"] == "block" and legacy["lineStart"] == 5
    legacy1 = source_locate(
        text, {"exact": "missing", "blockIndex": 1, "anchorLayout": 1}
    )
    assert legacy1["lineStart"] == 5
    modern = source_locate(
        text, {"exact": "missing", "blockIndex": 1, "anchorLayout": 2}
    )
    assert modern["match"] == "block" and modern["lineStart"] == 2
    assert source_locate(
        text, {"exact": "missing", "blockIndex": 2, "anchorLayout": 2}
    )["lineStart"] == 3


def test_source_blocks_nested_list_parent_and_children():
    text = (
        "# T\n\n- parent one\n  - child one\n  - child two\n"
        "- parent two\n\nPara\n"
    )
    expected = [(1, 1), (3, 3), (4, 4), (5, 5), (6, 6), (8, 8)]
    assert _source_blocks(text, normalize_lists=False) == expected
    assert _source_blocks(text, normalize_lists=True) == expected
    for ordinal, line in [(1, 3), (2, 4), (3, 5), (4, 6)]:
        found = source_locate(text, {"exact": "missing", "blockIndex": ordinal})
        assert found["match"] == "block"
        assert found["lineStart"] == line == found["lineEnd"]
