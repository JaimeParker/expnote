"""Attachments of stored pages: storage and versions, the commands, publication,
what a page shows, receipts, the backfill, the web route and the migration."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_managed_workflow import PID
from test_plan_ids import EV, PLAN, _client, _publish, _register, _tree, stored
from test_project_ids import AUTHOR, _apply, _report, old
from test_split_carrier_migration import ok
from writekit import invoke, run

from expnote.research import attachments, lifecycle, render
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.checks import run_checks
from expnote.research.landmarks import note_asset_finder
from expnote.research.view import open_view
from expnote.research.web_routes import create_research_app

__all__ = ["old", "stored"]  # fixtures

SAID = ("--authorization", "Use this label")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _files(page, *args):
    found = run("attach", "list", page, *args)
    assert found["_exit"] == 0, found
    return {item["name"]: item for item in found["data"]["attachments"]}


def _before_attachments(monkeypatch):
    """What an expnote without attachments did when it published."""
    monkeypatch.setattr(attachments, "register", lambda *a, **k: [])


def _figure(world, name, raw):
    folder = world["project"] / "assets"
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(raw)
    return folder / name


# ---- the commands -------------------------------------------------------------------


def test_add_list_export_remove_on_every_kind_of_page(old, tmp_path):
    script = tmp_path / "make_fig.py"
    script.write_bytes(b"print('one')\n")
    table = tmp_path / "curve.csv"
    table.write_bytes(b"step,value\n0,1\n")
    supplement = tmp_path / "extra.md"
    supplement.write_text(f"# Extra\n\n{AUTHOR}\nMore.\n")
    ok("methodology", "doc", "supplement-add", old["first"], "--version", "1",
       "--supplement", str(supplement), "--agent", "test-model")  # fmt: skip
    pages = [old["first"], f"{old['first']}/S01", PLAN_9A(old), old["ev"], old["exec"]]
    for page in pages:
        dry = run("attach", "add", page, str(script), str(table))
        assert dry["_exit"] == 4 and _files(page) == {}, (page, dry)
        assert str(script) in dry["data"]["confirmCommand"]
        ok("attach", "add", page, str(script), str(table), "--agent", "test-model")
        listed = _files(page)
        assert {n: i["role"] for n, i in listed.items()} == {
            "make_fig.py": "script", "curve.csv": "data"
        }  # fmt: skip
        assert listed["make_fig.py"]["addedBy"] == "agent:test-model"
    # The same bytes are stored once.
    kept = attachments.assets_dir(PID) / _sha(script.read_bytes())
    assert kept.read_bytes() == script.read_bytes()

    page = pages[0]
    again = run("attach", "add", page, str(script))
    assert again["_exit"] == 0 and again["data"]["attachments"] == []
    script.write_bytes(b"print('two')\n")
    (change,) = ok("attach", "add", page, str(script))["attachments"]
    assert change["action"] == "replace"
    assert change["replaces"] == _sha(b"print('one')\n")
    assert run("attach", "list", page, "--all")["data"]["count"] == 3
    assert set(_files(page)) == {"make_fig.py", "curve.csv"}

    out = tmp_path / "out"
    assert run("attach", "export", page, "--to", str(out))["_exit"] == 0
    assert (out / "make_fig.py").read_bytes() == b"print('two')\n"
    assert run("attach", "export", page, "--to", str(out))["_exit"] == 0  # again
    (out / "make_fig.py").write_text("edited")
    refused = run("attach", "export", page, "--to", str(out))
    assert refused["error"]["code"] == "TARGET_EXISTS"
    assert (out / "make_fig.py").read_text() == "edited"

    assert run("attach", "remove", page, "make_fig.py")["_exit"] == 4
    ok("attach", "remove", page, "make_fig.py")
    assert set(_files(page)) == {"curve.csv"}
    assert kept.is_file()
    assert run("attach", "remove", page, "make_fig.py")["_exit"] == 3
    assert "curve.csv" in invoke("attach", "list", page).stdout


def PLAN_9A(world):  # noqa: N802 - the plan page, named by its plan
    with open_view(PID) as view:
        return next(n.get("id") for n in view.snapshot.notes if n.type == "plan")


def test_refused_files_and_pages(old, tmp_path, monkeypatch):
    page = old["first"]
    big = tmp_path / "big.npz"
    big.write_bytes(b"x" * 101)
    monkeypatch.setattr(attachments, "MAX_BYTES", 100)
    for args, code in (
        ((page, str(big)), "ATTACHMENT_TOO_LARGE"),
        ((page, str(tmp_path / "none.py")), "NOT_FOUND"),
        (("DOC-0999", str(tmp_path / "x.py")), "NOT_FOUND"),
        ((page, str(tmp_path / "x.py"), "--name", "../x.py"), "USAGE_BAD_VALUE"),
        ((page, str(tmp_path / "x.py"), "--role", "movie"), "USAGE_BAD_VALUE"),
        ((page, str(tmp_path / "x.py"), str(big), "--name", "y"), "USAGE_BAD_OPTION"),
    ):
        (tmp_path / "x.py").write_text("pass")
        assert run("attach", "add", *args, "--apply")["error"]["code"] == code
    assert _files(page) == {}


# ---- publication --------------------------------------------------------------------


def test_a_published_page_attaches_its_figures(stored):
    vault, folder = stored["project"].parent, stored["tmp"]
    _figure(stored, "old.png", b"vault figure")
    (folder / "near.png").write_bytes(b"next to the text")
    before = _tree(vault)
    done = _publish(stored, EV, "near.png")
    assert [(a["name"], a["action"]) for a in done["attachments"]] == [
        ("near.png", "add")
    ]
    done = _publish(stored, EV, "old.png")
    assert [a["name"] for a in done["attachments"]] == ["old.png"]
    assert _tree(vault) == before
    assert {n: i["role"] for n, i in _files(EV).items()} == {
        "near.png": "figure", "old.png": "figure"
    }  # fmt: skip
    # The same text with a redrawn figure: the page has it, without a new version.
    (folder / "near.png").write_bytes(b"redrawn")
    head = run("ev", "label", "show", EV)["data"]["ev"]["publicationBaseSha256"]
    (change,) = ok(
        "ev", "publish", "--new-version",
        EV, "--from-file", str(folder / "candidate.md"),
        "--expected-sha256", head,
    )["attachments"]  # fmt: skip
    assert (change["name"], change["action"]) == ("near.png", "replace")
    for path in (folder / "near.png", stored["project"] / "assets" / "old.png"):
        path.unlink()
    client, get = _client(stored)
    shown = get(f"ev/{EV}")
    assert client.get(shown["ev"]["figureUrls"][0]).content == b"redrawn"
    assert [a["name"] for a in shown["attachments"]] == ["near.png", "old.png"]
    # A missing figure is reported, one that is attached is not.
    done = _publish(stored, EV, "gone.png")
    assert done["unresolvedImages"] == ["gone.png"]
    with open_view() as view:
        codes = [f for f in run_checks(view.snapshot).findings if "gone" in f.message]
        assert {f.code for f in codes} == {"LINK.IMAGE_UNRESOLVED"}
        assert not [
            f for f in run_checks(view.snapshot).findings if "near.png" in f.message
        ]


def test_a_file_that_is_not_next_to_the_text_replaces_nothing(stored):
    path = _figure(stored, "old.png", b"registered")
    _publish(stored, EV, "old.png")
    _register(stored, EV)
    images = stored["state"] / "images"
    for folder in (path, images / "old.png"):
        folder.write_bytes(b"an unrelated figure")
    head = run("ev", "label", "show", EV)["data"]["ev"]["publicationBaseSha256"]
    publish = ("ev", "publish", "--new-version", EV, "--from-file",
               str(stored["tmp"] / "candidate.md"),
               "--expected-sha256", head)  # fmt: skip
    for args in (publish, (*publish, "--apply")):
        done = run(*args)
        assert "attachments" not in done["data"], done
        (warning,) = [w for w in done["warnings"] if w["code"] == "ATTACHMENT_KEPT"]
        for raw in (b"registered", b"an unrelated figure"):
            assert _sha(raw) in warning["message"]
    assert _files(EV)["old.png"]["sha256"] == _sha(b"registered")
    assert _receipt_state()[1]
    # Named by the author, it replaces the figure.
    ok("attach", "add", EV, str(path))
    assert _files(EV)["old.png"]["sha256"] == _sha(b"an unrelated figure")
    # Earlier bytes put back in the folder are listed too, not silently ignored.
    for folder in (path, images / "old.png"):
        folder.write_bytes(b"registered")
    assert [w["code"] for w in run(*publish)["warnings"]] == ["ATTACHMENT_KEPT"]


def test_a_document_keeps_its_figure_when_the_indexed_file_changes(old, tmp_path):
    images = store_path(PID).parent / "images"
    images.mkdir(parents=True, exist_ok=True)
    (images / "fig_a.png").write_bytes(b"first")
    doc = _report(tmp_path, "figures", "![[fig_a.png]]")
    (images / "fig_a.png").write_bytes(b"second")
    text = tmp_path / "figures.md"
    text.write_text(text.read_text() + "\nMore.\n")
    done = run("methodology", "doc", "publish", "--new-version",
               doc, "--from", str(text),
               "--agent", "test-model", "--apply")  # fmt: skip
    assert "ATTACHMENT_KEPT" in [w["code"] for w in done["warnings"]]
    assert _files(doc)["fig_a.png"]["sha256"] == _sha(b"first")


def test_a_replaced_file_in_a_folder_does_not_come_back(stored):
    path = _figure(stored, "old.png", b"first")
    _publish(stored, EV, "old.png")
    better = stored["tmp"] / "better.png"
    better.write_bytes(b"second")
    ok("attach", "add", EV, str(better), "--name", "old.png")
    assert path.read_bytes() == b"first"
    done = _publish(stored, EV, "old.png")
    assert "attachments" not in done
    assert _files(EV)["old.png"]["sha256"] == _sha(b"second")


def test_two_figures_with_one_file_name(stored):
    for folder, raw in (("a", b"A"), ("b", b"B")):
        (stored["tmp"] / folder).mkdir()
        (stored["tmp"] / folder / "fig_a.png").write_bytes(raw)
    _publish(stored, EV, "a/fig_a.png")
    done = _publish(stored, EV, "b/fig_a.png")
    assert [a["name"] for a in done["attachments"]] == ["b/fig_a.png"]
    client, get = _client(stored)
    html = get(f"ev/{EV}")["ev"]["html"]
    links = [part.split('"')[0] for part in html.split('src="')[1:]]
    assert {client.get(u.replace("&amp;", "&")).content for u in links} == {b"A", b"B"}


def test_methodology_documents_keep_the_figure_of_each_version(old, tmp_path):
    text = tmp_path / "report.md"
    figure = tmp_path / "figs" / "fig_a.png"
    figure.parent.mkdir()
    figure.write_bytes(b"one")
    child = tmp_path / "child.md"
    child.write_text(f"# Child\n\n{AUTHOR}\n![[figs/fig_a.png]]\n")
    text.write_text(f"# Report\n\n{AUTHOR}\n![curve](figs/fig_a.png) ![[none.png]]\n")
    args = (
        "methodology", "doc", "new", "--topic", "toy", "--kind", "report", "--slug",
        "figs", "--title", "Figs", "--from", str(text), "--supplement", str(child),
        "--agent", "test-model",
    )  # fmt: skip
    dry = run(*args)
    assert [a["name"] for a in dry["data"]["attachments"]] == ["fig_a.png"] * 2
    assert not attachments.assets_dir(PID).joinpath(_sha(b"one")).exists()
    done = run(*args, "--apply")
    doc_id = done["data"]["document"]["doc_id"]
    assert [a["docId"] for a in done["data"]["attachments"]] == [
        doc_id, f"{doc_id}-S01"
    ]  # fmt: skip
    (warning,) = [w for w in done["warnings"] if w["code"] == "IMAGE_UNRESOLVED"]
    assert "none.png" in warning["message"]
    figure.write_bytes(b"two")
    text.write_text(text.read_text() + "\nMore.\n")
    ok("methodology", "doc", "publish", "--new-version", doc_id, "--from", str(text),
       "--agent", "test-model")  # fmt: skip
    figure.unlink()

    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    base = f"/api/research/projects/{PID}"

    def shown(version=None):
        found = client.get(
            f"{base}/discussions/docs/{doc_id}",
            params={"version": version} if version else {},
        )
        assert found.status_code == 200, found.text
        data = found.json()["data"]
        (link,) = data["html"].split('src="')[1:]
        raw = client.get(link.split('"')[0].replace("&amp;", "&")).content
        return raw, [a["sha256"] for a in data["attachments"]]

    assert shown() == (b"two", [_sha(b"two")])
    assert shown(2) == (b"two", [_sha(b"two")])
    assert shown(1) == (b"one", [_sha(b"one")])
    # A file replaced by hand: version 2 keeps what it was published with only once
    # a third version exists; until then the page shows the new file.
    figure.write_bytes(b"three")
    ok("attach", "add", doc_id, str(figure))
    assert shown()[0] == b"three"
    text.write_text(text.read_text() + "\nAgain.\n")
    figure.unlink()
    ok("methodology", "doc", "publish", "--new-version", doc_id, "--from", str(text),
       "--agent", "test-model")  # fmt: skip
    assert [shown(v)[0] for v in (1, 2, 3)] == [b"one", b"two", b"three"]


def test_an_edited_page_attaches_figures(old, tmp_path):
    """`doc edit --from` publishes a plan page: the files next to the text count."""
    ok("new", "plan", "--id", "PLAN-009", "--title", "Second")
    body = tmp_path / "body.md"
    (tmp_path / "flow.png").write_bytes(b"flow")

    def edit(extra):
        shown = run("methodology", "doc", "show", "PLAN-009")["data"]
        text = run("read", "PLAN-009")["data"]["items"][0]["text"]
        body.write_text(text.split("---\n", 2)[-1] + extra)
        return ok(
            "methodology", "doc", "edit", "PLAN-009", "--new-version",
            "--from", str(body),
            "--expected-sha256", shown["sha256"], "--agent", "test-model",
        )  # fmt: skip

    (added,) = edit("\n![[flow.png]]\n")["attachments"]
    assert (added["name"], added["docId"]) == ("flow.png", "PLAN-009")
    (tmp_path / "flow.png").write_bytes(b"flow, redrawn")
    (changed,) = edit("\nMore.\n")["attachments"]
    assert changed["action"] == "replace"


def test_a_change_of_other_text_attaches_nothing(stored, monkeypatch):
    """A label edit of a page published before pages had attachments: its figure may
    have been redrawn since, so it is left to `attach adopt`."""
    _figure(stored, "old.png", b"vault figure")
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        _publish(stored, EV, "old.png")
    _register(stored, EV)
    _review(stored)
    assert _files(EV, "--all") == {}


# ---- what is shown ------------------------------------------------------------------


def test_the_order_attachment_snapshot_indexed_file(stored):
    images = stored["state"] / "images"
    images.mkdir(exist_ok=True)
    (images / "fig_a.png").write_bytes(b"indexed")
    assets = attachments.assets_dir(stored["pid"])
    assets.mkdir(parents=True, exist_ok=True)
    kept = {"attached": _sha(b"attached"), "snapshot": _sha(b"snapshot")}
    for word, sha in kept.items():
        (assets / sha).write_bytes(word.encode())
    row = {"doc_id": EV, "name": "fig_a.png", "sha256": kept["attached"]}
    attached = {"fig_a.png": row}
    archived = {"images/fig_a.png": kept["snapshot"]}
    with open_view() as view:

        def seen(archived=None, attached=None, name="./fig_a.png"):
            hit = render.find_image(view, name, None, archived, attached)
            url = render.note_image_url(view, name, None, archived, attached)
            assert url == (hit[0] if hit else None)
            return hit and (hit[0].split("/")[5], hit[1].read_bytes())

        args = (archived, attached)
        assert seen(*args, name="fig_a.png") == ("attachments", b"attached")
        assert seen(archived, name="fig_a.png") == ("revision-image", b"snapshot")
        assert seen(name="fig_a.png") == ("image", b"indexed")
        assert seen(*args) == ("attachments", b"attached")
        assert seen(*args, name="none.png") is None
        # The same file name under another path is another file.
        assert seen(None, attached, name="assets/fig_a.png") is None
        # Bytes this machine does not have: no other file takes their place.
        (assets / kept["attached"]).unlink()
        found = render.find_image(view, "fig_a.png", None, *args)
        assert found == (None, assets / kept["attached"])


def test_the_landmark_export_reads_attachments(stored):
    (stored["tmp"] / "fig_a.png").write_bytes(b"figure")
    _publish(stored, EV, "fig_a.png")
    (stored["tmp"] / "fig_a.png").unlink()
    with open_view() as view:
        note = next(n for n in view.snapshot.notes if n.type == "evidence")
        assert note_asset_finder(view, note=note)("fig_a.png") == (
            b"figure", "fig_a.png"
        )  # fmt: skip
        assert note_asset_finder(view)("fig_a.png") is None


def test_an_embedded_page_shows_its_own_attachment(old, tmp_path):
    (tmp_path / "fig_a.png").write_bytes(b"inner")
    inner = _report(tmp_path, "inner", "![[fig_a.png]]")
    (tmp_path / "fig_a.png").unlink()
    outer = _report(tmp_path, "outer", f"![[{inner}]]")
    with open_view(PID) as view:
        html = render.render_markdown(f"![[{inner}]]", view)
    assert outer != inner and f"/attachments/{inner}/fig_a.png" in html


def test_the_web_route(stored):
    folder = stored["tmp"]
    (folder / "fig_a.png").write_bytes(b"\x89PNG figure")
    (folder / "page.html").write_bytes(b"<script>alert(1)</script>")
    _publish(stored, EV, "fig_a.png")
    ok("attach", "add", EV, str(folder / "page.html"))
    client, get = _client(stored)
    base = f"/api/research/projects/{stored['pid']}/attachments"
    image = client.get(f"{base}/{EV}/fig_a.png")
    assert image.headers["content-type"] == "image/png"
    assert "content-disposition" not in image.headers
    other = client.get(f"{base}/{EV}/page.html")
    assert other.content == b"<script>alert(1)</script>"
    assert other.headers["content-disposition"].startswith("attachment")
    assert other.headers["x-content-type-options"] == "nosniff"
    old_sha = _files(EV)["fig_a.png"]["sha256"]
    (folder / "fig_a.png").write_bytes(b"\x89PNG second")
    ok("attach", "add", EV, str(folder / "fig_a.png"))
    assert client.get(f"{base}/{EV}/fig_a.png").content == b"\x89PNG second"
    kept = client.get(f"{base}/{EV}/fig_a.png", params={"sha256": old_sha})
    assert kept.content == b"\x89PNG figure"
    for path in (
        f"{EV}/none.png", "EV-PLAN-9Z-1/fig_a.png", f"{EV}/fig_a.png?sha256={'0' * 64}",
        f"{EV}/..%2F..%2Fprofile.md", f"{EV}/%2Fetc%2Fhostname",
        f"{EV}/..%2F..%2F..%2Fevents.jsonl", f"..%2F{EV}/fig_a.png",
    ):  # fmt: skip
        assert client.get(f"{base}/{path}").status_code == 404, path
    assert [a["role"] for a in get(f"ev/{EV}")["attachments"]] == ["figure", "other"]
    ok("attach", "add", PLAN, str(folder / "page.html"))
    ok("attach", "add", stored["exec"], str(folder / "page.html"))
    assert get(f"plans/{PLAN}")["attachments"][0]["name"] == "page.html"
    assert get(f"note/{stored['exec']}")["attachments"][0]["name"] == "page.html"


# ---- receipts -----------------------------------------------------------------------


def _review(stored):
    _register(stored, EV)
    ok("ev", "label", "set", EV, "--row", "...", "--value", "Value=reviewed", *SAID)
    ok("ev", "label", "commit", EV, *SAID)


def _receipt_state():
    """The stored receipt of the evidence page, whether it is fresh, its state."""
    with open_view() as view:
        note = next(n for n in view.snapshot.notes if n.type == "evidence")
        plan = next(n for n in view.snapshot.notes if n.type == "plan")
        (receipt,) = lifecycle.flow_of(view, plan)["evidence"].values()
        state = lifecycle.state_of(view, note)
        return receipt, lifecycle._fresh(view, receipt), state


def test_a_new_receipt_names_figures_by_attachment(stored):
    path = _figure(stored, "old.png", b"vault figure")
    _publish(stored, EV, "old.png")
    _register(stored, EV)
    receipt, fresh, _ = _receipt_state()
    keys = [key for key in receipt["files"] if key.endswith(".png")]
    with open_view() as view:
        page = next(n.doc_id for n in view.snapshot.notes if n.type == "evidence")
    assert keys == [f"@attach/{page}/old.png"] and fresh
    assert receipt["files"][keys[0]] == _sha(b"vault figure")
    path.unlink()
    (stored["state"] / "images" / "old.png").unlink()
    assert _receipt_state()[1]
    # Another figure under the name, or none, is a change.
    path.write_bytes(b"redrawn")
    ok("attach", "add", EV, str(path))
    assert not _receipt_state()[1]
    path.write_bytes(b"vault figure")
    ok("attach", "add", EV, str(path))
    assert _receipt_state()[1]
    ok("attach", "remove", EV, "old.png")
    assert not _receipt_state()[1]


@pytest.mark.parametrize("folder", ["vault", "images"])
def test_a_reviewed_page_stays_reviewed_when_its_figures_become_attachments(
    stored, monkeypatch, folder
):
    _figure(stored, "old.png", b"vault figure")
    if folder == "images":
        (stored["state"] / "images").mkdir(exist_ok=True)
        (stored["state"] / "images" / "old.png").write_bytes(b"vault figure")
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        _publish(stored, EV, "old.png")
        _review(stored)
    before, fresh, state = _receipt_state()
    assert fresh and state["reviewedEvidence"] == lifecycle._fingerprint(before)
    assert not any(key.startswith("@attach/") for key in before["files"])

    dry = run("attach", "adopt", stored["pid"])
    assert dry["_exit"] == 4 and dry["data"]["summary"]["unresolved"] == 0
    done = run("attach", "adopt", stored["pid"], "--apply", "--expected-plan-hash",
               dry["data"]["planHash"])  # fmt: skip
    assert done["_exit"] == 0, done
    for path in (*stored["project"].rglob("old.png"),
                 *(stored["state"] / "images").rglob("old.png")):  # fmt: skip
        path.unlink()
    run("reindex")
    assert _receipt_state() == (before, True, state)
    # Registering or committing the same page again changes nothing.
    ok("ev", "label", "commit", EV, *SAID)
    ev = run("ev", "label", "show", EV)["data"]["ev"]
    assert ev["labelState"] == "filled"
    _, get = _client(stored)
    assert not get(f"ev/{EV}")["ev"]["sourceChanged"]
    assert _receipt_state()[0] == before
    # The file the receipt names is back with other bytes: the page shows its
    # attachment, so nothing changed.
    _figure(stored, "old.png", b"redrawn")
    assert _receipt_state()[1]


def test_registering_the_same_page_again_keeps_the_old_receipt(stored, monkeypatch):
    _figure(stored, "old.png", b"vault figure")
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        _publish(stored, EV, "old.png")
        _register(stored, EV)
    before = _receipt_state()
    dry = run("attach", "adopt", stored["pid"])
    ok("attach", "adopt", stored["pid"], "--expected-plan-hash",
       dry["data"]["planHash"])  # fmt: skip
    _register(stored, EV)
    assert _receipt_state() == before


# ---- the backfill -------------------------------------------------------------------


def _adopt(*args):
    return run("attach", "adopt", PID, *args)


def test_adopt_is_a_dry_run_then_idempotent(old, tmp_path, monkeypatch):
    images = store_path(PID).parent / "images"
    images.mkdir(parents=True, exist_ok=True)
    (images / "fig_a.png").write_bytes(b"figure")
    (images / "fig_b.png").write_bytes(b"dropped later")
    text = tmp_path / "text.md"
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        doc = _report(tmp_path, "figures", "![[fig_a.png]] ![[fig_b.png]] ![[no.png]]")
        text.write_text(f"# figures\n\n{AUTHOR}\n![[fig_a.png]] ![[no.png]]\n")
        ok("methodology", "doc", "publish", "--new-version", doc, "--from", str(text),
           "--agent", "test-model")  # fmt: skip
    before = store_path(PID).read_bytes()
    dry = _adopt()
    assert dry["_exit"] == 4 and store_path(PID).read_bytes() == before
    assert not attachments.assets_dir(PID).joinpath(_sha(b"figure")).exists()
    (page,) = [p for p in dry["data"]["pages"] if p["docId"] == doc]
    assert [
        (a["name"], a["firstVersion"], a["endVersion"]) for a in page["attached"]
    ] == [("fig_a.png", 1, None), ("fig_b.png", 1, 2)]
    assert page["unresolved"] == [
        {
            "embed": "no.png", "text": "![[no.png]]", "reason": "no file",
            "versions": [1, 2], "current": True,
        }
    ]
    assert "no.png" in invoke("attach", "adopt", PID).stdout
    assert _adopt("--apply")["error"]["code"] == "USAGE_MISSING_OPTION"
    wrong = _adopt("--apply", "--expected-plan-hash", "0" * 64)
    assert wrong["error"]["code"] == "CONFLICT" and _files(doc) == {}

    done = _adopt("--apply", "--expected-plan-hash", dry["data"]["planHash"])
    assert done["_exit"] == 0, done
    assert Path(done["data"]["backup"]).is_file()
    assert set(_files(doc)) == {"fig_a.png"}
    again = _adopt()
    assert again["_exit"] == 0 and again["data"]["nothingToDo"]
    assert again["data"]["summary"]["unresolved"] == 1
    # A file removed by hand, and a page republished since, are left as they are.
    ok("attach", "remove", doc, "fig_a.png")
    assert _adopt()["data"]["nothingToDo"]


# ---- renumbering, the migration, what other tables hold -----------------------------


def test_attachments_follow_a_renamed_page(old, tmp_path):
    figure = tmp_path / "fig_a.png"
    figure.write_bytes(b"figure")
    ok("attach", "add", old["ev"], str(figure))
    listed = _files(old["ev"])
    _apply()
    with AnnotationStore.open(PID) as store:
        ((renamed,),) = map(
            tuple, store.conn.execute("SELECT doc_id FROM doc_attachments")
        )
    assert renamed != old["ev"]
    for name in (old["ev"], renamed):
        assert _files(name)["fig_a.png"]["sha256"] == listed["fig_a.png"]["sha256"]
    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    base = f"/api/research/projects/{PID}/attachments"
    for name in (old["ev"], renamed):
        assert client.get(f"{base}/{name}/fig_a.png").content == b"figure"


def test_the_migration_adds_an_empty_table_and_changes_no_row(old):
    path = store_path(PID)

    def rows():
        conn = sqlite3.connect(path)
        try:
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            ]
            return {
                t: conn.execute(f'SELECT * FROM "{t}"').fetchall()
                for t in tables
                if t not in ("doc_attachments", "meta", "annotation_events",
                             "sqlite_sequence")
            }  # fmt: skip
        finally:
            conn.close()

    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE doc_attachments")
    conn.execute("UPDATE meta SET value='28' WHERE key='schema_version'")
    conn.commit()
    conn.close()
    before = rows()
    with open_view(PID) as view:  # a read of the older store migrates nothing
        assert attachments.page_files(view, old["ev"]) == {}
    assert _files(old["ev"]) == {}
    with AnnotationStore.open(PID) as store:
        assert store.meta_get("schema_version") == "30"
        assert not store.conn.execute("SELECT * FROM doc_attachments").fetchall()
    assert rows() == before
    kept = sqlite3.connect(path.with_name(path.name + ".v28.bak"))
    assert not kept.execute(
        "SELECT 1 FROM sqlite_master WHERE name='doc_attachments'"
    ).fetchall()
    kept.close()


def test_the_audit_names_the_change(old, tmp_path):
    script = tmp_path / "make_fig.py"
    script.write_text("pass")
    ok("attach", "add", old["first"], str(script))
    log = store_path(PID).parent / "events.jsonl"
    events = [json.loads(line)["payload"] for line in log.read_text().splitlines()]
    last = [e for e in events if "attachments" in e][-1]  # then the export is written
    assert (last["command"], last["docId"]) == ("attach add", old["first"])
    assert last["attachments"][0]["name"] == "make_fig.py"
