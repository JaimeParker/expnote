"""Plan-owned ids of evidence pages: the pure numbering rule, then what a
SQLite-carried split project shows and accepts, its figures served from the state
directory, and its vault left alone by a publication."""

from __future__ import annotations

import hashlib
import json
import random
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from test_split_carrier_migration import _carrier, _split_world, ok
from writekit import invoke, run

from expnote.research import discuss_cli, lifecycle
from expnote.research.annotation_store import AnnotationStore
from expnote.research.methodology_views import doc_page_target
from expnote.research.plan_ids import EvidencePage, derive_ids, relabel
from expnote.research.runs import RunRow, RunsJoin
from expnote.research.view import open_view
from expnote.research.web_routes import create_research_app

PLAN = "PLAN-001"
EV, APPENDIX = f"EV-{PLAN}-1", f"EV-{PLAN}-1-A"


def _page(number, plan="PLAN-9A"):
    return EvidencePage(f"DOC-{number:04d}", "evidence", plan)


def _appendix(number, parent):
    return EvidencePage(
        f"DOC-{number:04d}", "evidence-appendix", None, f"DOC-{parent:04d}"
    )


def test_evidence_is_numbered_by_stored_id_within_its_plan():
    pages = [
        _page(3), _appendix(4, 3), _page(9, "PLAN-9B"), _page(9999), _page(10000),
        _appendix(10002, 10000), _appendix(10001, 10000),
    ]  # fmt: skip
    expected = {
        "DOC-0003": "EV-PLAN-9A-1",
        "DOC-0004": "EV-PLAN-9A-1-A",
        "DOC-0009": "EV-PLAN-9B-1",
        "DOC-9999": "EV-PLAN-9A-2",
        "DOC-10000": "EV-PLAN-9A-3",  # by number, not by text
        "DOC-10001": "EV-PLAN-9A-3-A",
        "DOC-10002": "EV-PLAN-9A-3-A2",
    }
    for seed in range(5):  # the order pages are listed in never matters
        random.Random(seed).shuffle(pages)
        assert derive_ids(pages) == expected
    # A later page takes the next number and renames nothing.
    assert derive_ids([*pages, _page(10003)]) == {
        **expected, "DOC-10003": "EV-PLAN-9A-4"
    }  # fmt: skip


def test_a_stored_id_is_kept_and_its_number_is_not_given_again():
    pages = [
        EvidencePage("EV-PLAN-9A-1", "evidence", "PLAN-9A"),
        EvidencePage("EV-PLAN-9A-1-A", "evidence-appendix", None, "EV-PLAN-9A-1"),
        _page(7), EvidencePage("DOC-0008", "evidence-appendix", None, "EV-PLAN-9A-1"),
    ]  # fmt: skip
    assert derive_ids(pages) == {
        "EV-PLAN-9A-1": "EV-PLAN-9A-1",
        "EV-PLAN-9A-1-A": "EV-PLAN-9A-1-A",
        "DOC-0007": "EV-PLAN-9A-2",
        "DOC-0008": "EV-PLAN-9A-1-A2",
    }


def test_a_page_without_a_plan_or_parent_has_no_id():
    assert derive_ids([]) == {}
    assert derive_ids([_page(1, None), _appendix(2, 1), _appendix(3, 77)]) == {}


def test_relabel_replaces_only_labelled_paths():
    labels = {"Study/@docs/DOC-0001.md": "PLAN-9A", "@docs/DOC-0001.md": "PLAN-9A"}
    text = "replace  Study/@docs/DOC-0001.md\nStudy/@docs/DOC-0002.md"
    assert relabel(text, labels) == "replace  PLAN-9A\nStudy/@docs/DOC-0002.md"


# ---- a stored project ---------------------------------------------------------------


def _tree(root):
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def stored(tmp_path, monkeypatch):
    """A split project whose documents live in SQLite and whose evidence location
    is the vault, with a running plan, an execution and an evidence page."""
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)
    monkeypatch.setattr(
        lifecycle,
        "join_runs",
        lambda _names, ids: RunsJoin(
            [RunRow(k, "study", "replication", "running", "", "") for k in ids],
            [], {}, [],
        ),
    )  # fmt: skip
    project, decision = _split_world(tmp_path)
    with open_view() as view:
        pid, state = view.project_id, view.context.resolved.material_dir
        heading = f"## {view.profile.heading_rules}"
        assert view.context.entry.storage("ev") == "vault"
    dry = _carrier("--to", "sqlite")
    done = _carrier(
        "--to", "sqlite", "--apply", "--expected-plan-hash", dry["data"]["planHash"],
        confirm_id=pid,
    )  # fmt: skip
    assert done["_exit"] == 0, done
    from test_split_carrier_migration import _edit_carried

    stage = ok("new", "exec", "--plan", PLAN, "--stage", "S1", "--title", "S1")
    with open_view() as view:
        slug = next(n.stem for n in view.snapshot.notes if n.type == "exec-plan")
    _edit_carried(pid, slug, lambda t: t.replace(heading, heading + "\n\nAs approved."))
    ok("exec", "freeze", stage["id"], "--rules-decision", decision)
    spec = tmp_path / "stages.json"
    spec.write_text(json.dumps({stage["id"]: {"deliverables": ["comparison"]}}))
    ok("plan", "checklist", PLAN, "--from-file", str(spec))
    ok("plan", "advance", PLAN, "--to", "running")
    ok("exec", "advance", stage["id"], "--to", "running", "--run", "current-run")
    made = ok("new", "ev", "--plan", PLAN, "--exec", stage["id"], "--title", "Curve")
    return {
        "pid": pid, "project": project, "state": state, "exec": stage["id"],
        "made": made, "tmp": tmp_path,
    }  # fmt: skip


def _publish(world, ident, embed):
    """Publish `ident` again with `embed` as its figure."""
    from expnote.research.entities import find_by_id
    from expnote.research.workflow import note_raw

    with open_view() as view:
        text = note_raw(world["pid"], find_by_id(view, "evidence", ident)).decode()
    candidate = world["tmp"] / "candidate.md"
    text = text.replace("figures: []", f'figures: ["{embed}"]')
    candidate.write_text(text + f"\n![[{embed}]]\n")
    head = run("ev", "label", "show", ident)["data"]["ev"]["publicationBaseSha256"]
    return ok(
        "ev", "publish", "--new-version", ident, "--from-file", str(candidate),
        "--expected-sha256", head,
    )  # fmt: skip


def _register(world, ident):
    artifact = world["state"] / "evidence" / "curve.json"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text('{"return": 10}')
    outputs = world["tmp"] / "outputs.json"
    outputs.write_text(json.dumps({"comparison": {"curve": "evidence/curve.json"}}))
    return ok(
        "ev", "register", ident, "--exec", world["exec"], "--from-file", str(outputs)
    )


def _client(world):
    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    api = f"/api/research/projects/{world['pid']}"

    def get(path, **params):
        found = client.get(f"{api}/{path}", params={"refresh": True, **params})
        assert found.status_code == 200, found.text
        return found.json()["data"]

    return client, get


def test_a_stored_evidence_page_is_named_by_its_plan(stored):
    evidence, appendix = stored["made"]["created"]
    assert (evidence["pageId"], appendix["pageId"]) == (EV, APPENDIX)
    (row,) = run("ev", "list")["data"]["ev"]
    assert (row["id"], row["appendix"]["id"]) == (EV, APPENDIX)

    # Every form names the same page; no case is needed for the new one.
    for ident in (EV, EV.lower(), row["recordId"], row["stem"]):
        shown = run("ev", "label", "show", ident)
        assert shown["_exit"] == 0 and shown["data"]["ev"]["stem"] == row["stem"]
    read = run("read", EV, APPENDIX)["data"]["items"]
    assert [i["ref"]["ref"] for i in read] == [row["stem"], row["appendix"]["stem"]]
    assert read[0]["ref"]["href"].endswith(f"/ev/{EV}")
    assert run("links", EV)["data"]["ref"] == read[0]["ref"] | {"token": EV}
    assert run("backlinks", EV)["_exit"] == 0
    assert run("ev", "label", "show", f"EV-{PLAN}-2")["_exit"] == 3
    with open_view() as view:
        assert lifecycle._evidence_record(view, EV) == row["recordId"]
        assert lifecycle._evidence_label(view, row["recordId"]) == EV

    # Human output names the page, never its stored DOC number.
    for args in (
        ("ev", "list"), ("ev", "label", "show", EV), ("plan", "show", PLAN),
        ("exec", "show", stored["exec"]), ("note", "show", APPENDIX),
        ("search", "Curve"), ("plan", "bundle", PLAN), ("check",),
    ):  # fmt: skip
        text = invoke(*args).stdout
        assert text and "@docs/" not in text, args
    assert EV in invoke("ev", "list").stdout

    # The web payloads carry the id and the text shown in place of the path.
    _, get = _client(stored)
    assert get(f"ev/{EV}")["ev"]["id"] == EV
    note = get(f"note/{APPENDIX}")["note"]
    assert (note["id"], note["pathLabel"]) == (APPENDIX, APPENDIX)
    assert get(f"plans/{PLAN}")["plan"]["pathLabel"] == PLAN
    # So does the target of a page, for links made from its row.
    with AnnotationStore.open(stored["pid"]) as store:
        doc = dict(store.get("discussion_docs", EV))
    assert doc_page_target(doc)["path"] == f"ev/{EV}"
    # A page held in a file is addressed by its stem, whatever its row is called.
    assert doc_page_target({**doc, "carrier": "file"})["path"] == (
        f"ev/{quote(row['stem'], safe='')}"
    )
    annotated = get(f"ev/{EV}", annotations=True)
    assert annotated["annotation"]["pageLabel"] == EV
    hits = {h["stem"]: h for h in get("search", q="Curve")["hits"]}
    assert hits[row["stem"]]["pathLabel"] == EV
    assert hits[row["stem"]]["href"].endswith(f"/ev/{EV}")


def test_an_open_item_of_the_plan_page_names_its_evidence_page(stored, monkeypatch):
    monkeypatch.setattr(lifecycle, "evidence_review_required", lambda *_: True)
    _, get = _client(stored)
    items = get(f"plans/{PLAN}/bundle")["openItems"]
    assert [i["pageId"] for i in items if i["kind"] == "ev-unlabelled"] == [EV]


def test_publishing_never_writes_the_vault_and_figures_come_from_expnote(stored):
    vault, images = stored["project"].parent, stored["state"] / "images"
    images.mkdir(exist_ok=True)
    (images / "new.png").write_bytes(b"new figure")
    (stored["project"] / "assets").mkdir()
    old = stored["project"] / "assets" / "old.png"
    old.write_bytes(b"vault figure")
    (stored["project"] / "assets" / "new.png").write_bytes(b"an older namesake")
    before = _tree(vault)

    published = _publish(stored, EV, "new.png")
    assert published["pageId"] == EV and published["images"] == []
    client, get = _client(stored)
    (url,) = get(f"ev/{EV}")["ev"]["figureUrls"]
    assert client.get(url).content == b"new figure"  # not its vault namesake
    # An image only the vault holds is copied out of it.
    assert _publish(stored, EV, "old.png")["images"] == ["old.png"]
    assert (images / "old.png").read_bytes() == b"vault figure"
    assert _tree(vault) == before

    # Registered: the page shows its attachments, whatever happens to the files.
    registered = _register(stored, EV)
    assert registered["pageId"] == EV
    for params in ({}, {"annotations": True}):
        shown = get(f"ev/{EV}", **params)["ev"]
        assert all("/attachments/" in u for u in shown["figureUrls"])
        assert shown["html"].count("/attachments/") >= 2
    # Filling and committing the labels edits the page, not its figures.
    said = ("--authorization", "Use this label")
    ok("ev", "label", "set", EV, "--row", "...", "--value", "Value=reviewed", *said)
    assert ok("ev", "label", "commit", EV, *said)["pageId"] == EV
    assert _tree(vault) == before
    (listed,) = get("ev")["ev"]
    assert "/attachments/" in listed["thumbnailUrl"]
    labelled = get(f"ev/{EV}")["ev"]
    assert labelled["labelState"] == "filled" and not labelled["sourceChanged"]
    for path in (old, images / "old.png", images / "new.png"):
        path.unlink()
    for params in ({}, {"annotations": True}):
        shown = get(f"ev/{EV}", **params)["ev"]
        assert all("/attachments/" in u for u in shown["figureUrls"])
        assert shown["html"].count("/attachments/") >= 2
    served = {client.get(u).content for u in shown["figureUrls"]}
    assert served == {b"new figure"}
    # A page published before pages had attachments shows its registered figures.
    with AnnotationStore.open(stored["pid"]) as store:
        rows = store.conn.execute("SELECT * FROM doc_attachments").fetchall()
        store.conn.execute("DELETE FROM doc_attachments")
    shown = get(f"ev/{EV}")["ev"]
    assert all("/revision-image/" in u for u in shown["figureUrls"])
    assert shown["html"].count("/revision-image/") >= 2
    assert {client.get(u).content for u in shown["figureUrls"]} == {b"new figure"}
    with AnnotationStore.open(stored["pid"]) as store:
        marks = ",".join("?" * len(rows[0]))
        store.conn.executemany(
            f"INSERT INTO doc_attachments VALUES ({marks})", [tuple(r) for r in rows]
        )
    # Published again with redrawn files next to the text: they replace the
    # attachments. Files redrawn only in the images folder do not.
    (images / "new.png").write_bytes(b"another")
    (images / "old.png").write_bytes(b"another")
    _publish(stored, EV, "old.png")
    kept = get(f"ev/{EV}")["ev"]
    assert {client.get(u).content for u in kept["figureUrls"]} == {b"new figure"}
    (stored["tmp"] / "new.png").write_bytes(b"redrawn")
    candidate = stored["tmp"] / "candidate.md"
    text = candidate.read_text().replace("Study/.research/images/new.png", "new.png")
    candidate.write_text(text)
    head = run("ev", "label", "show", EV)["data"]["ev"]["publicationBaseSha256"]
    ok("ev", "publish", "--new-version",
    EV, "--from-file", str(candidate), "--expected-sha256", head)
    changed = get(f"ev/{EV}")["ev"]
    assert {client.get(u).content for u in changed["figureUrls"]} == {b"redrawn"}


def test_an_image_kept_in_the_vault_is_not_a_source_change(stored):
    """`submit`, `label commit` and the source check read images where they are."""
    from expnote.research.results import image_plan

    assets = stored["project"] / "assets"
    assets.mkdir()
    (assets / "old.png").write_bytes(b"vault figure")
    with open_view() as view:
        note = next(n for n in view.snapshot.notes if n.type == "evidence")
        source = view.source_path(note)
        _, images = image_plan(view, source, "![[old.png]]", "ev")
        assert not images.copies
        assert list(images.referenced(source)) == [assets / "old.png"]


def test_a_page_created_by_publication_takes_the_next_number(stored):
    vault = stored["project"].parent
    (stored["state"] / "images").mkdir(exist_ok=True)
    (stored["state"] / "images" / "new.png").write_bytes(b"new figure")
    candidate = stored["tmp"] / "second.md"
    candidate.write_text(
        "---\nschema: '3'\ntype: evidence\nproject: study\n"
        f'plan: "[[{_plan_stem()}]]"\nfigures: ["new.png"]\n---\n'
        "# Second\n\n![[new.png]]\n"
    )
    before = _tree(vault)
    command = ("ev", "publish", "--new-version",
    "Second", "--from-file", str(candidate), "--apply")
    text = invoke(*command).stdout
    assert f"EV-{PLAN}-2" in text and "DOC-" not in text
    assert _tree(vault) == before
    client, get = _client(stored)
    (url,) = get(f"ev/EV-{PLAN}-2")["ev"]["figureUrls"]
    assert client.get(url).content == b"new figure"


def _plan_stem():
    with open_view() as view:
        return next(n.stem for n in view.snapshot.notes if n.type == "plan")
