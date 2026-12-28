"""Supplement annotation aliases: DOC-xxxx/S01/ANN-n (annotation_address).

The document layer (`expnote.research.doc_supplements`) is provided by a
parallel task, so these tests stand in a fake with the same
`resolve(store, address, *, parent_version=None)` /
`bind(store, parent_id, parent_version, items)` surface, backed by an
in-memory binding table, to pin this layer's forwarding in isolation.
The fake's default (no parent_version) is the latest bound version of
that parent; an explicit parent_version must pin exactly that version.
"""

from __future__ import annotations

import re
import sys
import types

import pytest
from test_annotation_address import _overview

from expnote.research import annotation_address as aa
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError

PARENT = "DOC-0001"
CHILD = "DOC-0002"
OTHER = "DOC-0003"
CHILD_B = "DOC-0004"


def seeded():
    store = AnnotationStore.memory()
    docs = [
        (PARENT, "document", "parent", "sha1"),
        (CHILD, "document", "child", "sha2"),
        (OTHER, "document", "other", "sha3"),
        (CHILD_B, "document", "child-b", "sha4"),
    ]
    with store.transaction():
        store.create_round("round", title="Round")
        for seq, (doc_id, kind, slug, sha) in enumerate(docs, start=1):
            store.create_doc(
                doc_id,
                round_id="round",
                doc_kind=kind,
                slug=slug,
                title=slug.title(),
                file_key=f"discussions/round/{slug}.md",
                sha256=sha,
                report_seq=seq,
            )
    return store


def add(store, doc_id, sha, body):
    with store.transaction():
        return store.add_annotation(
            doc_id, expected_version=sha, body=body, anchor={"exact": body}
        )


@pytest.fixture
def supplements(monkeypatch):
    """A fake doc_supplements module with the brief's surface."""
    bindings = {}
    module = types.ModuleType("expnote.research.doc_supplements")

    def _not_found(address):
        return ResearchError(
            "ADDRESS_NOT_FOUND", f"no supplement slot: {address}", exit_code=3
        )

    def resolve(store, address, *, parent_version=None):
        match = re.fullmatch(
            r"DOC-(\d{1,6})/S(\d{2})", str(address), re.IGNORECASE
        )
        if not match or int(match.group(2)) < 1:
            raise _not_found(address)
        parent = f"DOC-{int(match.group(1)):04d}"
        slot = f"S{int(match.group(2)):02d}"
        if parent_version is None:
            versions = [
                version
                for (bound_parent, version, bound_slot) in bindings
                if bound_parent == parent and bound_slot == slot
            ]
            if not versions:
                raise _not_found(address)
            version = max(versions)
        else:
            version = int(parent_version)
        item = bindings.get((parent, version, slot))
        if item is None:
            raise _not_found(address)
        return item["docId"], item["versionSeq"]

    def bind(store, parent_id, parent_version, items):
        bound = []
        for item in items:
            slot = item["slot"]
            key = (parent_id, int(parent_version), slot)
            if key in bindings:
                raise ResearchError(
                    "CONFLICT", f"slot already bound: {slot}", exit_code=5
                )
            bindings[key] = {
                "slot": slot,
                "docId": item["docId"],
                "versionSeq": int(item["versionSeq"]),
                "owned": bool(item.get("owned", False)),
            }
            bound.append(dict(bindings[key]))
        return bound

    module.resolve = resolve
    module.bind = bind
    module._bindings = bindings
    monkeypatch.setitem(sys.modules, "expnote.research.doc_supplements", module)
    import expnote.research as research_package

    monkeypatch.setattr(
        research_package, "doc_supplements", module, raising=False
    )
    return module


def bind_one(module, parent=PARENT, version=1, slot="S01", child=CHILD, seq=1):
    module.bind(
        None,
        parent,
        version,
        [{"slot": slot, "docId": child, "versionSeq": seq, "owned": True}],
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("DOC-0047/S01/ANN-1", ("doc", "DOC-0047", "S01", 1)),
        ("DOC-47/S100/ANN-3", ("doc", "DOC-0047", "S100", 3)),
        ("DOC-47/S02/ANN-3", ("doc", "DOC-0047", "S02", 3)),
        ("doc-0047/s01/ann-1", ("doc", "DOC-0047", "S01", 1)),
        ("  DOC-0047/S99/ANN-12  ", ("doc", "DOC-0047", "S99", 12)),
    ],
)
def test_parse_supplement_address(text, expected):
    parsed = aa.parse_address(text)
    assert (
        parsed.scope_kind,
        parsed.scope_id,
        parsed.supplement_slot,
        parsed.local_no,
    ) == expected
    assert parsed.legacy_id is None
    assert parsed.raw == text.strip()


@pytest.mark.parametrize(
    "text",
    [
        "DOC-0047/S1/ANN-1",
        "DOC-0047/S001/ANN-1",
        "DOC-0047/S00/ANN-1",
        "DOC-0047/X01/ANN-1",
        "DOC-0047/S01",
        "DOC-0047/S01/ANN-0",
        "DOC-0000/S01/ANN-1",
        "topic:toy/S01/ANN-1",
        "PLAN-002C/S01/ANN-1",
        "DOC-0047/S01/ANN-1/extra",
        "DOC-0047//ANN-1",
    ],
)
def test_parse_supplement_rejects_bad_slots(text):
    with pytest.raises(ResearchError) as error:
        aa.parse_address(text)
    assert error.value.code == "USAGE_BAD_OPTION"
    assert error.value.exit_code == 2


def test_render_supplement_address():
    assert (
        aa.render_address("doc", PARENT, 1, supplement_slot="S01")
        == "DOC-0001/S01/ANN-1"
    )
    assert aa.render_address("doc", "DOC-1/S01", 2) == "DOC-0001/S01/ANN-2"
    assert (
        aa.render_address(aa.Scope("doc", "DOC-0001/S01"), 1)
        == "DOC-0001/S01/ANN-1"
    )
    with pytest.raises(ValueError):
        aa.render_address("doc", PARENT, 1, supplement_slot="S1")
    with pytest.raises(ValueError):
        aa.render_address("doc", PARENT, 1, supplement_slot="S00")
    with pytest.raises(ValueError):
        aa.render_address("topic", "toy", 1, supplement_slot="S01")


def test_supplement_alias_resolves_to_child_local_annotation(supplements):
    with seeded() as store:
        bind_one(supplements)
        parent_ann = add(store, PARENT, "sha1", "parent first")
        child_first = add(store, CHILD, "sha2", "child first")
        child_second = add(store, CHILD, "sha2", "child second")
        got = aa.resolve_annotation(store, "DOC-0001/S01/ANN-1")
        assert got["id"] == child_first["id"]
        assert got["doc_id"] == CHILD
        assert got["version_seq"] == 1
        assert aa.resolve_annotation(store, "DOC-0001/S01/ANN-2")["id"] == (
            child_second["id"]
        )
        # Case-insensitive spelling, and the real child address, agree.
        assert aa.resolve_annotation(store, "doc-1/s01/ann-1")["id"] == (
            child_first["id"]
        )
        assert aa.resolve_annotation(store, "DOC-0002/ANN-1")["id"] == (
            child_first["id"]
        )
        # The parent's own ANN-1 is a different annotation.
        assert aa.resolve_annotation(store, "DOC-0001/ANN-1")["id"] == (
            parent_ann["id"]
        )


def test_explicit_parent_version_pins_and_never_falls_to_latest(supplements):
    with seeded() as store:
        bind_one(supplements, version=1, child=CHILD)
        bind_one(supplements, version=2, child=OTHER)
        child_ann = add(store, CHILD, "sha2", "child first")
        other_ann = add(store, OTHER, "sha3", "other first")
        # No locked version: the document layer's default (latest).
        assert aa.resolve_annotation(store, "DOC-0001/S01/ANN-1")["id"] == (
            other_ann["id"]
        )
        # A locked parent version pins that version's binding.
        assert aa.resolve_annotation(
            store, "DOC-0001/S01/ANN-1", parent_version=1
        )["id"] == child_ann["id"]
        assert aa.resolve_annotation(
            store, "DOC-0001/S01/ANN-1", parent_version=2
        )["id"] == other_ann["id"]
        # A locked version with no such slot is not silently latest.
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(
                store, "DOC-0001/S01/ANN-1", parent_version=3
            )
        assert error.value.code == "ADDRESS_NOT_FOUND"
        assert error.value.exit_code == 3


@pytest.mark.parametrize("version", [0, -1, True, 1.5, "latest", ""])
def test_bad_parent_version_is_a_usage_error(supplements, version):
    with seeded() as store:
        bind_one(supplements)
        add(store, CHILD, "sha2", "child first")
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(
                store, "DOC-0001/S01/ANN-1", parent_version=version
            )
        assert error.value.code == "USAGE_BAD_OPTION"
        assert error.value.exit_code == 2


def test_unbound_slot_never_falls_back(supplements):
    with seeded() as store:
        bind_one(supplements)
        add(store, PARENT, "sha1", "parent first")
        add(store, CHILD, "sha2", "child first")
        for ref in ("DOC-0001/S02/ANN-1", "DOC-0001/S99/ANN-1", "DOC-0003/S01/ANN-1"):
            with pytest.raises(ResearchError) as error:
                aa.resolve_annotation(store, ref)
            assert error.value.code == "ADDRESS_NOT_FOUND", ref
            assert error.value.exit_code == 3, ref


def test_missing_child_local_suggests_child_addresses(supplements):
    with seeded() as store:
        bind_one(supplements)
        add(store, PARENT, "sha1", "parent first")
        add(store, CHILD, "sha2", "child first")
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(store, "DOC-0001/S01/ANN-9")
        assert error.value.code == "ADDRESS_NOT_FOUND"
        suggestions = error.value.details["suggestions"]
        assert suggestions
        assert all(s.startswith("DOC-0002/") for s in suggestions)


def test_supplement_alias_respects_published(supplements):
    with seeded() as store:
        bind_one(supplements)
        with store.transaction():
            batch = store.create_batch(
                CHILD, expected_version="sha2", author_id="user"
            )
            draft = store.add_annotation(
                CHILD,
                expected_version="sha2",
                body="draft",
                anchor={},
                batch_id=batch["batch_id"],
            )
        ref = f"DOC-0001/S01/ANN-{draft['local_no']}"
        assert aa.resolve_annotation(store, ref)["id"] == draft["id"]
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(store, ref, published=True)
        assert error.value.code == "ADDRESS_NOT_FOUND"


def test_bare_local_resolves_inside_supplement_context(supplements):
    with seeded() as store:
        bind_one(supplements)
        child_ann = add(store, CHILD, "sha2", "child first")
        scopes = [
            aa.scope_for_doc("DOC-0001/S01"),
            aa.Scope("doc", "DOC-0001/S01"),
            ("doc", "DOC-0001/S01"),
        ]
        for scope in scopes:
            assert aa.resolve_annotation(store, "ANN-1", scope=scope)["id"] == (
                child_ann["id"]
            )
        # An unbound supplement context does not fall back to the parent.
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(
                store, "ANN-1", scope=aa.scope_for_doc("DOC-0001/S02")
            )
        assert error.value.code == "ADDRESS_NOT_FOUND"


@pytest.mark.parametrize(
    "resolved",
    [
        ("DOC-9999", 1),
        ("DOC-0001", 1),
        ("DOC-0002/S01", 1),
        ("DOC-0002", 0),
        ("DOC-0002", None),
        ("DOC-0002", True),
        (None, 1),
        ("DOC-0002",),
        "garbage",
    ],
)
def test_invalid_association_never_misdelivers(supplements, monkeypatch, resolved):
    with seeded() as store:
        add(store, PARENT, "sha1", "parent first")
        add(store, CHILD, "sha2", "child first")
        monkeypatch.setattr(
            supplements, "resolve", lambda *args, **kwargs: resolved
        )
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(store, "DOC-0001/S01/ANN-1")
        assert error.value.code == "ADDRESS_NOT_FOUND"
        assert error.value.exit_code == 3


def test_missing_supplement_layer_is_not_found_not_crash(monkeypatch):
    import expnote.research as research_package

    with seeded() as store:
        child_ann = add(store, CHILD, "sha2", "child first")
        monkeypatch.setitem(
            sys.modules, "expnote.research.doc_supplements", None
        )
        monkeypatch.delattr(
            research_package, "doc_supplements", raising=False
        )
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(store, "DOC-0001/S01/ANN-1")
        assert error.value.code == "ADDRESS_NOT_FOUND"
        # Ordinary addresses are unaffected by the missing layer.
        assert aa.resolve_annotation(store, "DOC-0002/ANN-1")["id"] == (
            child_ann["id"]
        )
        assert aa.resolve_annotation(store, child_ann["id"])["id"] == (
            child_ann["id"]
        )


def test_existing_address_forms_still_resolve(supplements):
    with seeded() as store:
        bind_one(supplements)
        child_ann = add(store, CHILD, "sha2", "child first")
        # Explicit real DOC, legacy internal id and bare-with-context.
        assert aa.resolve_annotation(store, "DOC-0002/ANN-1")["id"] == (
            child_ann["id"]
        )
        assert aa.resolve_annotation(store, child_ann["id"])["id"] == (
            child_ann["id"]
        )
        assert aa.resolve_annotation(
            store, "ANN-1", scope=aa.scope_for_doc(CHILD)
        )["id"] == child_ann["id"]
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(store, "ANN-1")
        assert error.value.code == "ADDRESS_NEEDS_SCOPE"
        # The note_uid alias (parse keeps the non-DOC scope id).
        doc, row = _overview(store)
        parsed = aa.parse_address("PLAN-002C/ANN-1")
        assert (parsed.scope_kind, parsed.scope_id, parsed.supplement_slot) == (
            "doc",
            "PLAN-002C",
            None,
        )
        assert aa.resolve_annotation(store, "PLAN-002C/ANN-1")["id"] == row["id"]
        assert aa.resolve_annotation(store, f"{doc['doc_id']}/ANN-1")["id"] == (
            row["id"]
        )


def test_pinned_alias_excludes_later_child_annotations():
    from expnote.research import doc_supplements

    with seeded() as store:
        doc_supplements.bind(store, PARENT, 1, [
            {"slot": "S01", "docId": CHILD, "versionSeq": 1}
        ])
        with store.transaction():
            store.add_version(CHILD, expected_version="sha2", sha256="later")
        later = add(store, CHILD, "later", "Later annotation")
        assert aa.resolve_annotation(store, f"{CHILD}/ANN-1")["id"] == later["id"]
        with pytest.raises(ResearchError) as exc:
            aa.resolve_annotation(store, f"{PARENT}/S01/ANN-1")
        assert exc.value.code == "ADDRESS_NOT_FOUND"
