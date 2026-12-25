"""Methodology DOC supplements on the Web reads: Topic `docs` rows, the
single-document payload and `[[S01]]` references in a main document body.

Use actual published documents and version pins in a temporary project.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from minivault import build_vault, make_context
from test_discussions import command
from writekit import registered_vault

from expnote.research import doc_supplements
from expnote.research.annotation_store import AnnotationStore
from expnote.research.render import canonical_html_stream, render_discussion
from expnote.research.view import open_view
from expnote.research.web_routes import create_research_app

P = "/api/research/projects/mockid/discussions"
TOPIC = "20261207_round"
MAIN_TEXT = (
    "# Main\n\n"
    "See [[S01]] and [[S01#3.2]] and [[S02]].\n\n"
    "Code `[[S01]]` and math $x+1$ stay literal.\n"
)
CHILD_TEXT = "# Child\n\nSupplement body.\n"


def publish_doc(tmp_path, name, text, *, topic=TOPIC):
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import document_dir

    context = open_project("mockid")
    root = document_dir(context.resolved, context.profile, "discuss") / topic
    target = root / "reports" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    source = tmp_path / name
    source.write_text(text)
    target.write_text(text)
    result = command(
        "publish",
        str(target),
        "--topic",
        topic,
        "--allow-no-author-block",
        "--apply",
    )
    return result["data"]["documents"][0]


def republish_doc(doc, source):
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import file_path

    target = file_path(open_project("mockid").resolved, doc["file_key"])
    command(
        "publish",
        str(target),
        "--from",
        str(source),
        "--allow-no-author-block",
        "--force-unread",
        "--new-version",
        "--apply",
    )


def world(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", TOPIC, "--title", "Round", "--apply")
    main = publish_doc(tmp_path, "01_main.md", MAIN_TEXT)
    child = publish_doc(tmp_path, "02_child.md", CHILD_TEXT)
    with AnnotationStore.open("mockid") as store:
        (supplement,) = doc_supplements.bind(
            store,
            main["doc_id"],
            1,
            [{"slot": "S01", "docId": child["doc_id"], "versionSeq": 1, "owned": True}],
        )
        (parent,) = doc_supplements.parents_for(store, child["doc_id"], 1)
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    return client, main, child, supplement, parent


def doc_row(payload_docs, doc_id):
    return next(d for d in payload_docs if d["doc_id"] == doc_id)


def test_topic_docs_carry_supplements_and_parents(tmp_path):
    client, main, child, supplement, parent = world(tmp_path)
    data = client.get(P + f"/topics/{TOPIC}").json()["data"]
    # The child keeps its own list row (the page groups it under the main
    # document); neither row carries a body.
    main_row = doc_row(data["docs"], main["doc_id"])
    child_row = doc_row(data["docs"], child["doc_id"])
    assert main_row["supplements"] == [supplement]
    assert main_row["supplementParents"] == []
    assert child_row["supplements"] == []
    assert child_row["supplementParents"] == [parent]
    for entry in main_row["supplements"] + child_row["supplementParents"]:
        assert set(entry) == {
            "slot",
            "address",
            "docId",
            "versionSeq",
            "title",
            "owned",
        }


def test_single_doc_payload_and_body_references(tmp_path):
    client, main, child, supplement, parent = world(tmp_path)
    data = client.get(P + f"/docs/{main['doc_id']}").json()["data"]
    assert data["supplements"] == [supplement]
    assert data["supplementParents"] == []
    base = (
        f"#/p/mockid/methodology/doc/{child['doc_id']}"
        f"?v=1&amp;parent={main['doc_id']}&amp;pv=1&amp;slot=S01"
    )
    assert f'href="{base}"' in data["html"]
    assert f'href="{base}&amp;section=3.2"' in data["html"]
    # Only the two prose references resolve: the code span stays literal
    # and `[[S02]]` (not bound to this version) keeps the plain wikilink.
    assert data["html"].count(f"doc/{child['doc_id']}?v=1") == 2
    assert "`[[S01]]`" in data["html"] or "[[S01]]" in data["html"]
    assert 'class="wl missing"' in data["html"]
    assert 'data-tex="x+1"' in data["html"]

    child_data = client.get(P + f"/docs/{child['doc_id']}").json()["data"]
    assert child_data["supplements"] == []
    assert child_data["supplementParents"] == [parent]


def test_supplement_binding_is_version_bound(tmp_path):
    client, main, child, supplement, parent = world(tmp_path)
    source = tmp_path / "v2.md"
    source.write_text(MAIN_TEXT.replace("# Main", "# Main v2"))
    republish_doc(main, source)

    # Version 1 still resolves against its own binding...
    first = client.get(P + f"/docs/{main['doc_id']}?version=1").json()["data"]
    assert first["versionSeq"] == 1
    assert first["supplements"] == [supplement]
    assert (
        f"doc/{child['doc_id']}?v=1&amp;parent={main['doc_id']}&amp;pv=1"
        in (first["html"])
    )
    # The tracked-path publish also inherits the pin, with a v2 return link.
    current = client.get(P + f"/docs/{main['doc_id']}").json()["data"]
    assert current["versionSeq"] == 2
    assert current["supplements"] == [supplement]
    direct = client.get(P + f"/docs/{child['doc_id']}").json()["data"]
    assert [row["versionSeq"] for row in direct["supplementParents"]] == [2, 1]
    assert (
        f"doc/{child['doc_id']}?v=1&amp;parent={main['doc_id']}&amp;pv=2"
        in (current["html"])
    )


def test_supplement_render_keeps_canonical_offsets(tmp_path):
    root, proj = build_vault(tmp_path)
    text = "See [[S01]] [[S01 #3.2]] [[S01# 3.2]] [[s01|别名]] [[s01]] here."
    entry = {
        "slot": "S01",
        "address": "DOC-0047/S01",
        "docId": "DOC-0048",
        "versionSeq": 1,
        "title": "Child",
        "owned": True,
    }
    with open_view(context=make_context(root, proj)) as view:
        with AnnotationStore.memory() as store:
            plain = render_discussion(text, view, store)
            linked = render_discussion(
                text,
                view,
                store,
                supplements=[entry],
                doc_id="DOC-0047",
                version_seq=1,
            )
    assert "methodology/doc/DOC-0048?v=1&amp;parent=DOC-0047&amp;pv=1" in linked
    assert "slot=S01" not in plain
    # The visible text is identical either way, so annotation anchors
    # computed from the canonical stream do not shift.
    assert canonical_html_stream(linked) == canonical_html_stream(plain)


def test_historical_annotation_link_uses_the_rendered_parent_version(tmp_path):
    from test_doc_supplement_address import CHILD, OTHER, PARENT, add, seeded

    from expnote.research import annotation_address, doc_supplements

    root, proj = build_vault(tmp_path)
    with open_view(context=make_context(root, proj)) as view, seeded() as store:
        add(store, CHILD, "sha2", "Original child")
        add(store, OTHER, "sha3", "Replacement child")
        with store.transaction():
            store.add_version(PARENT, expected_version="sha1", sha256="next")
        for version, target in [(1, CHILD), (2, OTHER)]:
            doc_supplements.bind(
                store,
                PARENT,
                version,
                [{"slot": "S01", "docId": target, "versionSeq": 1}],
            )
        for version, target in [(1, CHILD), (2, OTHER)]:
            html = render_discussion(
                f"[[{PARENT}/S01/ANN-1]]",
                view,
                store,
                context_scope=annotation_address.scope_for_doc(PARENT),
                doc_id=PARENT,
                version_seq=version,
            )
            assert f'data-address="{target}/ANN-1"' in html


# ---- Rounds list the documents of a round, not their supporting documents ----


def round_doc_ids(client):
    data = client.get(P + f"/topics/{TOPIC}").json()["data"]
    (round_row,) = data["rounds"]
    return [d["doc_id"] for d in round_row["docs"]], [d["doc_id"] for d in data["docs"]]


def bind_child(main, child, *, owned):
    with AnnotationStore.open("mockid") as store:
        doc_supplements.bind(
            store,
            main["doc_id"],
            1,
            [
                {
                    "slot": "S01",
                    "docId": child["doc_id"],
                    "versionSeq": 1,
                    "owned": owned,
                }
            ],
        )


def plain_world(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", TOPIC, "--title", "Round", "--apply")
    main = publish_doc(tmp_path, "01_main.md", MAIN_TEXT)
    child = publish_doc(tmp_path, "02_child.md", CHILD_TEXT)
    other = publish_doc(tmp_path, "03_other.md", "# Other\n\nStands alone.\n")
    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    return client, main, child, other


@pytest.mark.parametrize("owned", [True, False])
def test_rounds_hide_owned_and_unowned_supplements(tmp_path, owned):
    client, main, child, other = plain_world(tmp_path)
    in_round, listed = round_doc_ids(client)
    assert set(in_round) == {main["doc_id"], child["doc_id"], other["doc_id"]}
    bind_child(main, child, owned=owned)
    in_round, listed = round_doc_ids(client)
    # The parent and an unrelated document stay; the bound child goes,
    # whatever its `owned` flag says.
    assert set(in_round) == {main["doc_id"], other["doc_id"]}
    # The Documents list is unaffected: it still shows every document.
    assert set(listed) == {main["doc_id"], child["doc_id"], other["doc_id"]}


def test_rounds_filter_by_version_never_by_bare_doc_id(tmp_path):
    client, main, child, other = plain_world(tmp_path)
    bind_child(main, child, owned=True)
    source = tmp_path / "child-v2.md"
    source.write_text(CHILD_TEXT.replace("# Child", "# Child v2"))
    republish_doc(child, source)
    in_round, listed = round_doc_ids(client)
    # The child supports at v1 only; its unbound v2 is a document of the round.
    assert child["doc_id"] in in_round
    assert main["doc_id"] in in_round
    assert child["doc_id"] in listed
