"""Attachments keep every picture and swap none: figures that share a file name, every
way a text names a file, reviewed revisions, texts outside the page versions, ids given
to another document, and the stored bytes themselves."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_attachments import (
    _before_attachments,
    _files,
    _receipt_state,
    _review,
    _sha,
)
from test_managed_workflow import PID
from test_plan_ids import APPENDIX, EV, PLAN, _client, _register, stored
from test_project_ids import AUTHOR, _apply, _report, old
from test_split_carrier_migration import ok
from writekit import invoke, run

from expnote.research import attachments, carriers, lifecycle, render, web_routes
from expnote.research.annotation_store import (
    AMENDS_TRIGGERS_SQL,
    AnnotationStore,
    store_path,
)
from expnote.research.entities import find_by_id
from expnote.research.view import open_view
from expnote.research.web_routes import create_research_app
from expnote.research.workflow import note_raw, persist_revision

__all__ = ["old", "stored"]  # fixtures

KIND = {EV: "evidence", APPENDIX: "evidence-appendix"}


def _raw(ident):
    with open_view() as view:
        return note_raw(view.project_id, find_by_id(view, KIND[ident], ident))


def _add(world, ident, extra, *flags):
    """Publish the page `ident` with `extra` at its end."""
    raw = _raw(ident)
    candidate = world["tmp"] / "candidate.md"
    candidate.write_text(raw.decode() + extra)
    return ok("ev", "publish", "--new-version", ident, "--from-file", str(candidate),
              "--expected-sha256", _sha(raw), *flags)  # fmt: skip


def _image(world, name, raw):
    path = world["state"] / "images" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def _adopt(project, *, apply=True):
    dry = run("attach", "adopt", project)
    if not apply:
        return dry["data"]
    done = run("attach", "adopt", project, "--apply", "--expected-plan-hash",
               dry["data"]["planHash"])  # fmt: skip
    assert done["_exit"] == 0, done
    return done["data"]


def _page(data, doc_id):
    return next(p for p in data["pages"] if p["docId"] == doc_id)


def _sources(html):
    found = [part.split('"')[0] for part in html.split('src="')[1:]]
    return [url.replace("&amp;", "&") for url in found]


def _forget_files(world):
    for root in (world["project"], world["state"] / "images"):
        for path in root.rglob("*.png"):
            path.unlink()
    run("reindex")


def _web():
    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")

    def get(path, **params):
        found = client.get(
            f"/api/research/projects/{PID}/{path}", params={"refresh": True, **params}
        )
        assert found.status_code == 200, found.text
        return found.json()["data"]

    return client, get


def _versions(page):
    with AnnotationStore.open("study") as store:
        return [
            r[0]
            for r in store.conn.execute(
                "SELECT version_seq FROM doc_versions WHERE doc_id=? ORDER BY 1",
                (page,),
            )
        ]


# ---- one file name, different files -------------------------------------------------


def test_a_page_and_its_appendix_with_one_file_name_stay_reviewed(stored, monkeypatch):
    _image(stored, "figs/x.png", b"A")
    _image(stored, "app/x.png", b"B")
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        _add(stored, EV, "\n![[figs/x.png]]\n")
        _add(stored, APPENDIX, "\n![[app/x.png]]\n")
        _review(stored)
    before = _receipt_state()
    names = {k: v for k, v in before[0]["files"].items() if k.endswith(".png")}
    assert set(names.values()) == {_sha(b"A"), _sha(b"B")} and before[1]
    _adopt(stored["pid"])
    _forget_files(stored)
    assert _receipt_state() == before
    # Registered again, the labels are asked for again, but the gate can open.
    _review(stored)
    assert _receipt_state()[1]
    client, get = _client(stored)
    shown = get(f"ev/{EV}")["ev"]
    assert [client.get(u).content for u in _sources(shown["html"])] == [b"A"]
    assert [client.get(u).content for u in _sources(shown["appendixHtml"])] == [b"B"]


@pytest.mark.parametrize("order", [("a/x.png", "x.png"), ("x.png", "a/x.png")])
def test_each_embed_of_a_page_shows_its_own_file(old, tmp_path, order):
    raw = {"a/x.png": b"A", "x.png": b"B"}
    (tmp_path / "a").mkdir()
    for name, data in raw.items():
        (tmp_path / name).write_bytes(data)
    text = tmp_path / "text.md"
    body = " ".join(f"![[{name}]]" for name in order)
    text.write_text(f"# Two\n\n{AUTHOR}\n{body}\n")
    args = ("methodology", "doc", "new", "--topic", "toy", "--kind", "report",
            "--slug", "two", "--title", "Two", "--from", str(text),
            "--agent", "test-model", "--apply")  # fmt: skip
    done = run(*args)["data"]
    (collision,) = done["nameCollisions"]
    assert {f["embed"]: f["name"] for f in collision["files"]} == {
        "a/x.png": "a/x.png", "x.png": "x.png"
    }  # fmt: skip
    doc = done["document"]["doc_id"]
    assert {n: i["sha256"] for n, i in _files(doc).items()} == {
        n: _sha(b) for n, b in raw.items()
    }
    client, get = _web()
    html = get(f"discussions/docs/{doc}")["html"]
    assert [client.get(u).content for u in _sources(html)] == [raw[n] for n in order]


def test_adopt_keeps_both_files_of_one_name_and_reports_them(
    old, tmp_path, monkeypatch
):
    images = store_path(PID).parent / "images"
    (images / "a").mkdir(parents=True)
    (images / "a" / "x.png").write_bytes(b"A")
    (images / "x.png").write_bytes(b"B")
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        doc = _report(tmp_path, "two", "![[a/x.png]] ![[x.png]] ![[b/x.png]]")
    data = _adopt(PID)
    page = _page(data, doc)
    assert {a["name"]: a["sha256"] for a in page["attached"]} == {
        "a/x.png": _sha(b"A"), "x.png": _sha(b"B")
    }  # fmt: skip
    assert [(u["embed"], u["reason"]) for u in page["unresolved"]] == [
        ("b/x.png", "no file")
    ]
    assert [c["fileName"] for c in page["nameCollisions"]] == ["x.png"]
    assert data["summary"]["nameCollisions"] == 1
    client, get = _web()
    html = get(f"discussions/docs/{doc}")["html"]
    assert [client.get(u).content for u in _sources(html)] == [b"A", b"B"]
    assert "image not found" in html
    # Again: the third embed is still not taken for the attached file.
    again = _page(_adopt(PID, apply=False), doc)
    assert [u["embed"] for u in again["unresolved"]] == ["b/x.png"]
    assert [a["name"] for a in again["alreadyAttached"]] == ["a/x.png", "x.png"]


def test_an_embed_of_another_path_does_not_show_the_attached_file(old, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.png").write_bytes(b"A")
    text = tmp_path / "text.md"
    text.write_text(f"# One\n\n{AUTHOR}\n![[a/x.png]] ![[b/x.png]]\n")
    done = run("methodology", "doc", "new", "--topic", "toy", "--kind", "report",
               "--slug", "one", "--title", "One", "--from", str(text), "--agent",
               "test-model", "--apply")  # fmt: skip
    doc = done["data"]["document"]["doc_id"]
    (warning,) = [w for w in done["warnings"] if w["code"] == "IMAGE_UNRESOLVED"]
    assert "b/x.png" in warning["message"] and "--name b/x.png" in warning["message"]
    client, get = _web()
    html = get(f"discussions/docs/{doc}")["html"]
    assert len(_sources(html)) == 1 and "image not found" in html
    # The command of the warning mends it.
    ok("attach", "add", doc, str(tmp_path / "a" / "x.png"), "--name", "b/x.png")
    assert len(_sources(get(f"discussions/docs/{doc}")["html"])) == 2


def test_one_of_two_paths_of_a_file_is_redrawn(old, tmp_path):
    """The other embed and the earlier version keep the old bytes."""
    (tmp_path / "a").mkdir()
    for name in ("x.png", "a/x.png"):
        (tmp_path / name).write_bytes(b"same")
    text = tmp_path / "two.md"
    text.write_text(f"# Two\n\n{AUTHOR}\n![[x.png]] ![[a/x.png]]\n")
    doc = ok("methodology", "doc", "new", "--topic", "toy", "--kind", "report",
             "--slug", "two", "--title", "Two", "--from", str(text), "--agent",
             "test-model")["document"]["doc_id"]  # fmt: skip
    assert set(_files(doc)) == {"x.png"}  # one file, two paths
    (tmp_path / "a" / "x.png").write_bytes(b"redrawn")
    text.write_text(text.read_text() + "\nMore.\n")
    ok("methodology", "doc", "publish", "--new-version",
       doc, "--from", str(text), "--agent",
       "test-model")  # fmt: skip
    client, get = _web()

    def shown(**params):
        html = get(f"discussions/docs/{doc}", **params)["html"]
        return [client.get(u).content for u in _sources(html)]

    assert shown() == [b"same", b"redrawn"]
    assert shown(version=1) == [b"same", b"same"]


# ---- every way to name a file -------------------------------------------------------

FORMS = """
![a](my fig.png) ![a](fig(1).png) ![a [b]](brackets.png)
![broken
alt](lines.png)

![a][ref] and [data][table]

[ref]: byref.png
[table]: table.csv

![[wiki.png]] ![[wiki.png|200]] ![[gone.png]] ![[paper.pdf]] [[data.csv]]
[code](make_fig.py) [lost](lost.csv) [web](https://example.org/set.csv)
![far](https://example.org/far.png) ![[twice.png]] ![[big.png]]
[page](other.md) [site](https://example.org/about) [[DOC-0001]]

```
![[code1.png]]
```

    ![[code2.png]]

> ```
> ![[code3.png]]
> ```

>     ![a](code4.png)

`![[code5.png]]` <!-- ![[comment.png]] -->
"""


def test_every_form_of_an_embed_is_classified(old, tmp_path, monkeypatch):
    images = store_path(PID).parent / "images"
    for name in (
        "my fig.png", "fig(1).png", "brackets.png", "lines.png", "byref.png",
        "wiki.png", "paper.pdf", "data.csv", "table.csv", "make_fig.py",
        "one/twice.png", "two/twice.png", "big.png",
        *(f"code{n}.png" for n in range(1, 6)), "comment.png",
    ):  # fmt: skip
        path = images / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode() * (20 if name == "big.png" else 1))
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        doc = _report(tmp_path, "forms", FORMS)
    monkeypatch.setattr(attachments, "MAX_BYTES", 100)
    dry = _adopt(PID, apply=False)
    page = _page(dry, doc)
    assert {a["name"]: a["role"] for a in page["attached"]} == {
        "my fig.png": "figure", "fig(1).png": "figure", "brackets.png": "figure",
        "lines.png": "figure", "byref.png": "figure", "wiki.png": "figure",
        "paper.pdf": "other", "data.csv": "data", "table.csv": "data",
        "make_fig.py": "script",
    }  # fmt: skip
    reasons = {u["embed"]: u["reason"] for u in page["unresolved"]}
    assert set(reasons) == {
        "gone.png", "https://example.org/far.png", "twice.png", "big.png"
    }  # fmt: skip
    assert reasons["gone.png"] == "no file"
    assert reasons["https://example.org/far.png"] == "remote"
    assert reasons["twice.png"].startswith("ambiguous name: ")
    assert reasons["big.png"].startswith("over the limit")
    assert "![[gone.png]]" in {u["text"] for u in page["unresolved"]}
    links = {i["link"]: (i["found"], i.get("reason")) for i in page["linkedFiles"]}
    assert links == {
        "paper.pdf": (True, None), "data.csv": (True, None),
        "table.csv": (True, None), "make_fig.py": (True, None),
        "lost.csv": (False, "no file"), "other.md": (False, "a Markdown page"),
        "https://example.org/set.csv": (False, "remote"),
    }  # fmt: skip
    assert dry["summary"]["linkedFiles"] == 7
    text = invoke("attach", "adopt", PID).stdout
    assert "ambiguous name" in text and "lost.csv" in text
    _adopt(PID)
    # Every image with a file is on the page, and nothing is left to attach.
    client, get = _web()
    html = get(f"discussions/docs/{doc}")["html"]
    assert {client.get(u).content.decode() for u in _sources(html)
            if "/attachments/" in u} == {
        "my fig.png", "fig(1).png", "brackets.png", "lines.png", "byref.png",
        "wiki.png",
    }  # fmt: skip
    assert _adopt(PID, apply=False)["nothingToDo"]


def test_publication_attaches_every_form(old, tmp_path):
    names = ["my fig.png", "fig(1).png", "brackets.png", "lines.png", "byref.png"]
    for name in names:
        (tmp_path / name).write_bytes(name.encode())
    doc = _report(tmp_path, "forms", FORMS.split("![[wiki.png]]")[0])
    assert set(_files(doc)) == set(names)


# ---- texts outside the page versions ------------------------------------------------


def test_files_of_one_name_are_one_file_when_their_bytes_are(
    old, tmp_path, monkeypatch
):
    images = store_path(PID).parent / "images"
    for name, raw in {
        "one/same.png": b"same", "second/same.png": b"same",
        "one/twice.png": b"first", "second/twice.png": b"other",
    }.items():  # fmt: skip
        (images / name).parent.mkdir(parents=True, exist_ok=True)
        (images / name).write_bytes(raw)
    text = "![[same.png]]\n\n![[twice.png]]\n"
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        doc = _report(tmp_path, "names", text)

    def listed(message):
        for name, raw in (("one/twice.png", b"first"), ("second/twice.png", b"other")):
            assert f"{name} (sha256 {_sha(raw)})" in message, message
        assert "same.png" not in message

    # The renderer shows the first file, and says so when another one differs.
    client, get = _web()
    html = get(f"discussions/docs/{doc}")["html"]
    assert [client.get(u).content for u in _sources(html)] == [b"same", b"first"]
    assert html.count("names different files") == 1
    listed(html.partition('title="warning: ')[2].partition('"')[0])

    page = _page(_adopt(PID, apply=False), doc)
    assert [(a["name"], a["sha256"]) for a in page["attached"]] == [
        ("same.png", _sha(b"same"))
    ]
    (lost,) = page["unresolved"]
    assert lost["embed"] == "twice.png"
    assert lost["reason"].startswith("ambiguous name: ")
    listed(lost["reason"])

    # A publication attaches the first file, with the warning for the one that differs.
    path = tmp_path / "again.md"
    path.write_text(AUTHOR + "# Again\n\n" + text)
    done = run("methodology", "doc", "publish", "--new-version",
               doc, "--from", str(path),
               "--agent", "test-model", "--apply")  # fmt: skip
    assert done["_exit"] == 0, done
    assert {n: r["sha256"] for n, r in _files(doc).items()} == {
        "same.png": _sha(b"same"), "twice.png": _sha(b"first"),
    }  # fmt: skip
    (warning,) = [w for w in done["warnings"] if w["code"] == "ATTACHMENT_AMBIGUOUS"]
    listed(warning["message"])


def test_a_page_publication_with_files_of_one_name(stored):
    path = stored["tmp"] / "candidate.md"
    for name in ("one/same.png", "second/same.png"):
        _image(stored, name, b"same")
    done = _add(stored, EV, "\n![[same.png]]\n")
    assert not {"ATTACHMENT_AMBIGUOUS", "IMAGE_AMBIGUOUS"} & {
        w["code"] for w in done.get("warnings", [])
    }
    assert _files(EV)["same.png"]["sha256"] == _sha(b"same")
    _image(stored, "one/twice.png", b"first")
    _image(stored, "second/twice.png", b"other")
    path.write_text(_raw(EV).decode() + "\n![[twice.png]]\n")
    failed = run("ev", "publish", "--new-version", EV, "--from-file", str(path),
                 "--expected-sha256", _sha(_raw(EV)))  # fmt: skip
    assert failed["error"]["code"] == "IMAGE_AMBIGUOUS"
    for raw in (b"first", b"other"):
        assert _sha(raw) in failed["error"]["message"]


def test_adopt_reads_texts_that_are_no_page_version(stored):
    for name in ("plan", "decided", "lonely", "note"):
        _image(stored, f"{name}.png", name.encode())
    with open_view() as view:
        plan = next(n for n in view.snapshot.notes if n.type == "plan")
        number = next(n for n, d in view.snapshot.decisions.items() if d.plans)
        frozen = note_raw(view.project_id, plan) + b"\n![[plan.png]]\n"
    sha = persist_revision(stored["pid"], frozen)
    stray = persist_revision(stored["pid"], b"# Stray\n\n![[lonely.png]] ![[no.png]]\n")
    from expnote.research.decision_store import DecisionStore

    with DecisionStore.open(stored["pid"]) as store, store.transaction():
        for (name,) in store.conn.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE '%_text_immutable'"
        ).fetchall():
            store.conn.execute(f"DROP TRIGGER {name}")
        store.conn.execute(
            "UPDATE decisions SET reason='See ![[decided.png]]' WHERE number=?",
            (number,),
        )
    with AnnotationStore.open(stored["pid"]) as store, store.transaction():
        store.conn.execute(
            "UPDATE discussion_docs SET title='![[note.png]]' WHERE doc_id=?", (PLAN,)
        )
    dry = _adopt(stored["pid"], apply=False)
    placed = {
        a["place"]: a["name"]
        for p in dry["pages"]
        for a in p["attached"]
        if "place" in a
    }
    assert placed[f"text:{sha}"] == "plan.png"
    assert placed[f"decision:{number}"] == "decided.png"
    outside = {(o["location"], o["embed"]): o["found"] for o in dry["outsidePages"]}
    assert outside[(f"revisions/{stray}.md", "lonely.png")] is True
    assert outside[(f"revisions/{stray}.md", "no.png")] is False
    assert any(e == "note.png" and "title" in where for where, e in outside)
    assert dry["summary"]["outsidePages"] == len(outside) == 3
    assert dry["summary"]["outsidePagesNotFound"] == 1
    assert "lonely.png" in invoke("attach", "adopt", stored["pid"]).stdout
    _adopt(stored["pid"])
    _forget_files(stored)
    client, get = _client(stored)
    with open_view() as view:
        html = render.render_markdown(
            "![[plan.png]]", view, attached=attachments.text_files(view, sha)
        )
        assert [client.get(u).content for u in _sources(html)] == [b"plan"]
        ident = view.snapshot.decisions[number].decision_id
    shown = get(f"decisions/{ident or number}")["decision"]
    assert [client.get(u).content for u in _sources(str(shown))][:1] == [b"decided"]
    assert "plan.png" not in _files(PLAN)  # not a file of the current page


@pytest.mark.parametrize("record", [True, False], ids=["snapshot", "no snapshot"])
def test_a_registered_revision_that_is_no_version_keeps_its_figures(
    stored, monkeypatch, record
):
    _image(stored, "x.png", b"figure")
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        _add(stored, EV, "\n![[x.png]]\n")
        _review(stored)
        # The page goes on to a version of its own, as when the review's status
        # edit was one.
        _add(stored, EV, "\nMore.\n")
    sha = _receipt_state()[2]["revision"]
    with AnnotationStore.open(stored["pid"]) as store, store.transaction():
        # As in a project whose pages were stored later: the text is no version,
        # so it has no amendments either (the review's status edit made one;
        # amendments are insert-only, so their guard is lifted for this).
        conn = store.conn
        version = conn.execute(
            "SELECT doc_id, version_seq FROM doc_versions WHERE sha256=?", (sha,)
        ).fetchone()
        conn.execute("DROP TRIGGER doc_version_amends_no_delete")
        conn.execute(
            "DELETE FROM doc_version_amends WHERE doc_id=? AND version_seq=?",
            tuple(version),
        )
        for statement in AMENDS_TRIGGERS_SQL:
            conn.execute(statement)
        gone = conn.execute("DELETE FROM doc_versions WHERE sha256=?", (sha,))
        assert gone.rowcount == 1
    if not record:
        _drop_snapshots(stored)
    _adopt(stored["pid"])
    _forget_files(stored)
    client, get = _client(stored)
    for html in (
        get(f"note/{EV}")["revisionHtml"],
        get(f"revision/{sha}")["html"],
        get(f"note/{EV}")["html"],
    ):
        assert [client.get(u).content for u in _sources(html)] == [b"figure"]


def _drop_snapshots(world):
    """Make the project like one registered before figures were kept."""
    import json

    from expnote.research.decision_store import DecisionStore

    with DecisionStore.open(world["pid"]) as store, store.transaction():
        for table in ("workflow", "workflow_events"):
            for row, text in store.conn.execute(
                f"SELECT rowid, state FROM {table}"
            ).fetchall():
                state = json.loads(text)
                state.pop("revisionImages", None)
                state.pop("archivedEvidence", None)
                store.conn.execute(
                    f"UPDATE {table} SET state=? WHERE rowid=?",
                    (json.dumps(state), row),
                )


# ---- a registered revision shows its own bytes --------------------------------------


@pytest.mark.parametrize("act", [_review, lambda world: _register(world, EV)],
                         ids=["reviewed", "registered"])  # fmt: skip
def test_a_reviewed_revision_shows_the_reviewed_bytes(stored, act):
    (stored["tmp"] / "x.png").write_bytes(b"reviewed")
    _add(stored, EV, "\n![[x.png]]\n")
    act(stored)
    state = _receipt_state()[2]
    redrawn = stored["tmp"] / "x.png"
    redrawn.write_bytes(b"redrawn")
    ok("attach", "add", EV, str(redrawn))
    client, get = _client(stored)

    def shown(html):
        return [client.get(u).content for u in _sources(html)]

    revisions = {state.get("reviewedEvidenceRevision"), state["revision"]} - {None}
    for sha in revisions:
        assert shown(get(f"revision/{sha}")["html"]) == [b"reviewed"], sha
    assert shown(get(f"note/{EV}")["revisionHtml"]) == [b"reviewed"]
    assert shown(get(f"ev/{EV}")["ev"]["html"]) == [b"redrawn"]


def test_an_old_version_shows_the_figure_it_was_registered_with(stored):
    figure = stored["tmp"] / "x.png"
    figure.write_bytes(b"first")
    _add(stored, EV, "\n![[x.png]]\n")
    # Redrawn without a new text, then registered: this version was reviewed with it.
    figure.write_bytes(b"second")
    ok("attach", "add", EV, str(figure))
    _register(stored, EV)
    seen = _versions(EV)[-1]
    _add(stored, EV, "\nMore.\n")
    client, get = _client(stored)
    html = get(f"ev/{EV}", annotations=True, version=seen)["ev"]["html"]
    assert [client.get(u).content for u in _sources(html)] == [b"second"]


# ---- ids and old versions -----------------------------------------------------------


def test_a_receipt_survives_a_rename_and_a_new_document_with_the_old_id(old, tmp_path):
    ev = old["ev"]
    figure = tmp_path / "fig_a.png"
    figure.write_bytes(b"figure")
    ok("attach", "add", ev, str(figure))
    text = _stored_text(ev)
    candidate = tmp_path / "candidate.md"
    candidate.write_text(text + "\n![[fig_a.png]]\n")
    ok("ev", "publish", "--new-version",
    ev, "--from-file", str(candidate), "--expected-sha256",
       _sha(text.encode()))  # fmt: skip
    outputs = tmp_path / "outputs.json"
    ok("ev", "register", ev, "--exec", old["exec"], "--from-file", str(outputs))

    def receipt():
        with open_view(PID) as view:
            note = next(n for n in view.snapshot.notes if n.type == "evidence")
            page = next(n for n in view.snapshot.notes if n.type == "plan")
            (found,) = lifecycle.flow_of(view, page)["evidence"].values()
            return note.doc_id, found, lifecycle._fresh(view, found)

    _, before, fresh = receipt()
    assert f"@attach/{ev}/fig_a.png" in before["files"] and fresh
    _apply("--compact-from", "DOC-0001")
    for n in range(8):  # until a new report has the old number of the page
        if _report(tmp_path, f"later{n}", "Text.") == ev:
            break
    else:
        raise AssertionError(f"{ev} was not given again")
    renamed, after, fresh = receipt()
    assert renamed != ev and after == before and fresh


def _stored_text(doc_id):
    with AnnotationStore.open(PID) as store:
        return bytes(
            store.conn.execute(
                "SELECT t.body FROM discussion_docs d JOIN doc_texts t "
                "ON t.sha256=d.current_sha256 WHERE d.doc_id=?",
                (doc_id,),
            ).fetchone()[0]
        ).decode()


def test_an_old_appendix_version_gets_the_figure_it_was_registered_with(
    stored, monkeypatch
):
    figure = _image(stored, "x.png", b"first")
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        _add(stored, APPENDIX, "\n![[x.png]]\n")
        _register(stored, EV)
        first = _versions(APPENDIX)[-1]
        figure.write_bytes(b"second")
        _add(stored, APPENDIX, "\nMore.\n")
        _add(stored, EV, "\nMore.\n")
        _register(stored, EV)
        _image(stored, "y.png", b"y today")
        _add(stored, APPENDIX, "\n![[y.png]]\n")
        _add(stored, APPENDIX, "\nLast.\n")
    data = _adopt(stored["pid"], apply=False)
    items = _page(data, APPENDIX)["attached"]
    x = [(a["sha256"], a["firstVersion"], a["source"], a["maybeNotOriginal"])
         for a in items if a["name"] == "x.png"]  # fmt: skip
    assert x[0] == (_sha(b"first"), first, "snapshot", False)
    assert x[1][0] == _sha(b"second")
    # An old version without a snapshot gets today's file, and the report says so.
    (y,) = [a for a in items if a["name"] == "y.png"]
    assert y["source"] == "file" and y["maybeNotOriginal"]
    assert y["maybeNotOriginalVersions"] == [_versions(APPENDIX)[-2]]
    assert data["summary"]["maybeNotOriginal"] == sum(
        a["maybeNotOriginal"] for p in data["pages"] for a in p["attached"]
    )
    assert "MAYBE NOT THE ORIGINAL" in invoke("attach", "adopt", stored["pid"]).stdout


# ---- the stored bytes ---------------------------------------------------------------


@pytest.mark.parametrize("fault", ["missing", "corrupt"])
def test_lost_bytes_are_found_and_no_other_file_is_shown(stored, fault):
    (stored["tmp"] / "x.png").write_bytes(b"figure")
    _add(stored, EV, "\n![[x.png]] ![alt](x.png)\n")
    _review(stored)
    intact = run("attach", "verify", stored["pid"])
    assert intact["_exit"] == 0 and intact["data"]["ok"] == intact["data"]["checked"]
    _image(stored, "x.png", b"an unrelated file")
    blob = attachments.assets_dir(stored["pid"]) / _sha(b"figure")
    blob.unlink()
    if fault == "corrupt":
        blob.write_bytes(b"figurE")
    found = run("attach", "verify", stored["pid"])
    (item,) = found["data"][fault]
    assert found["_exit"] == 1 and item["sha256"] == _sha(b"figure")
    assert any(use.startswith(f"{EV}/x.png") for use in item["usedBy"])
    assert any("revision" in use for use in item["usedBy"])
    assert _sha(b"figure") in invoke("attach", "verify", stored["pid"]).stdout
    client, get = _client(stored)
    html = get(f"ev/{EV}")["ev"]["html"]
    assert not _sources(html) and html.count("broken-attachment") == 2
    assert not _receipt_state()[1]
    # Attaching the file again repairs it.
    (change,) = ok("attach", "add", EV, str(stored["tmp"] / "x.png"))["attachments"]
    assert change["action"] == "restore" and _receipt_state()[1]
    assert run("attach", "verify", stored["pid"])["_exit"] == 0


def test_verify_covers_retired_rows_and_writes_nothing(old, tmp_path):
    figure = tmp_path / "x.png"
    for raw in (b"one", b"two"):
        figure.write_bytes(raw)
        ok("attach", "add", old["first"], str(figure))
    (attachments.assets_dir(PID) / _sha(b"one")).unlink()
    before = store_path(PID).read_bytes()
    found = run("attach", "verify", PID)
    assert [i["sha256"] for i in found["data"]["missing"]] == [_sha(b"one")]
    assert store_path(PID).read_bytes() == before


def test_an_attachment_is_cached_by_its_hash(old, tmp_path, monkeypatch):
    doc = old["first"]
    for name in ("x.png", "data.csv"):
        (tmp_path / name).write_bytes(name.encode())
        ok("attach", "add", doc, str(tmp_path / name))
    client, _ = _web()
    base = f"/api/research/projects/{PID}/attachments/{doc}"
    assert client.get(f"{base}/x.png").status_code == 200

    # One picture is one request: after the first, none opens the store.
    def opened(_project_id):
        raise AssertionError("the store was opened for a picture")

    with monkeypatch.context() as patch:
        patch.setattr(carriers, "readonly_conn", opened)
        for name in ("x.png", "data.csv"):
            sha = _sha(name.encode())
            found = client.get(f"{base}/{name}", params={"sha256": sha})
            assert found.status_code == 200 and found.content == name.encode()
            assert found.headers["etag"] == f'"{sha}"'
            kept = found.headers["cache-control"]
            assert kept == "private, max-age=31536000, immutable"
            again = client.get(
                f"{base}/{name}", params={"sha256": sha},
                headers={"If-None-Match": found.headers["etag"]},
            )  # fmt: skip
            assert again.status_code == 304 and not again.content
            # Without the hash the address names whatever is attached now.
            live = client.get(f"{base}/{name}")
            assert "immutable" not in live.headers["cache-control"]
    (tmp_path / "x.png").write_bytes(b"new")
    ok("attach", "add", doc, str(tmp_path / "x.png"))
    assert client.get(f"{base}/x.png").content == b"new"


def test_reading_a_store_does_not_rebuild_the_project(old, tmp_path, monkeypatch):
    """A page of figures is one request each: what a reader does to the files of the
    store (an empty WAL that comes and goes, or gets another change time) is no change,
    and the view is built once."""
    doc = old["first"]
    names = [f"fig{n}.png" for n in range(4)]
    for name in names:
        (tmp_path / name).write_bytes(name.encode())
    ok("attach", "add", doc, *(str(tmp_path / name) for name in names))
    built, opened = [], []

    def counted(module, name, calls):
        real = getattr(module, name)

        def call(*args, **kwargs):
            calls.append(name)
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, call)

    counted(web_routes, "snapshot_from_index", built)
    client, _ = _web()
    base = f"/api/research/projects/{PID}/attachments/{doc}"
    wal = store_path(PID).with_name(store_path(PID).name + "-wal")

    def pictures():
        built.clear()
        for name in names:
            assert client.get(f"{base}/{name}").content == name.encode()
            with carriers.readonly_conn(PID) as conn:
                conn.execute("SELECT 1 FROM doc_attachments").fetchone()
            wal.chmod(wal.stat().st_mode)  # as SQLite's fchown does for root

    with AnnotationStore.open(PID):
        pass  # the last writer to close removes the WAL
    assert client.get(f"{base}/{names[0]}").status_code == 200
    counted(attachments, "_rows", opened)
    pictures()
    assert wal.stat().st_size == 0 and (built, opened) == ([], [])
    wal.unlink()
    pictures()
    assert (built, opened) == ([], [])
    # Frames in the WAL are a change, once.
    with AnnotationStore.open(PID) as store:
        store.conn.execute("UPDATE doc_attachments SET added_by='someone'")
        assert wal.stat().st_size > 0
        pictures()
        assert (built, opened) == (["snapshot_from_index"], ["_rows"])


# ---- the export and other publications ----------------------------------------------


def test_every_attach_command_keeps_the_export_current(old, tmp_path, monkeypatch):
    from expnote.research import discussions
    from expnote.research.registry import open_project

    def diverged():
        found = discussions.health(open_project(PID))
        return [f for f in found if f[0] == "DISCUSS_EXPORT_DIVERGED"]

    images = store_path(PID).parent / "images"
    images.mkdir(parents=True, exist_ok=True)
    (images / "x.png").write_bytes(b"x")
    with monkeypatch.context() as patch:
        _before_attachments(patch)
        doc = _report(tmp_path, "figures", "![[x.png]]")
    ok("methodology", "export-store")
    assert not diverged()
    _adopt(PID)
    assert not diverged()
    (tmp_path / "y.png").write_bytes(b"y")
    ok("attach", "add", doc, str(tmp_path / "y.png"))
    assert not diverged()
    ok("attach", "remove", doc, "y.png")
    assert not diverged()


def test_a_result_keeps_its_figures(stored):
    ok("new", "res", "--plan", PLAN, "--title", "Result")
    with open_view() as view:
        note = next(n for n in view.snapshot.notes if n.type == "result")
        raw, ident = note_raw(view.project_id, note), note.get("id")
    (stored["tmp"] / "x.png").write_bytes(b"result figure")
    candidate = stored["tmp"] / "result.md"
    candidate.write_text(raw.decode() + "\n![[x.png]]\n")
    done = ok("res", "publish", "--new-version", ident, "--from-file", str(candidate),
              "--expected-sha256", _sha(raw))  # fmt: skip
    assert [a["name"] for a in done["attachments"]] == ["x.png"]
    (stored["tmp"] / "x.png").unlink()
    client, get = _client(stored)
    html = get(f"note/{ident}")["html"]
    assert [client.get(u).content for u in _sources(html)] == [b"result figure"]


def test_a_rendered_document_body_shows_its_attachments(stored):
    """What the response of an edit in the Web UI is made with."""
    from expnote.research.document_model import load_document

    (stored["tmp"] / "x.png").write_bytes(b"figure")
    _add(stored, EV, "\n![[x.png]]\n")
    with AnnotationStore.open(stored["pid"]) as store, open_view() as view:
        doc = load_document(view, "evidence", EV, store=store)
        assert "/attachments/" in doc.render(doc.shown_text(store), store)
