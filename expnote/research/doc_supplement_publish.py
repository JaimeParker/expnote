"""Publishing Methodology documents together with their supplement reports.

A supplement is an explicitly declared UTF-8 Markdown file (or an existing
DOC at a pinned version) bound to one slot (``S01``, ``S02``, ...) of one
version of a parent document. File supplements become ordinary ``report``
documents of the parent's topic, created through `discussions.doc_new` under
their parent's id (``DOC-0047-S01``, read ``DOC-0047/S01``), so their full
version history and annotations are their own, and are
never flattened into the parent's text. The binding itself is owned by
`expnote.research.doc_supplements` (`list_for`, `parents_for`, `resolve`,
`next_slot`, `bind`); this module owns the publishing flow around it:

- `doc new --supplement/--supplements-manifest`: create the parent, create
  or pin each supplement, bind the full list to the parent's first version.
- `doc publish` (new parent version): inherit the previous version's list
  and pinned sub-versions by default. A declared ``slot: S01`` file revises
  that slot's owned child (a new child version); ``slot: S01`` with
  ``doc:/version:`` switches the pin. Unslotted declarations append.
- `doc supplement-add DOC --version N`: append-only backfill of one
  (possibly old) parent version; existing bindings are never overwritten.
- `doc supplement-move` (`doc_supplement_move`): a published report becomes
  a supplement.

Every declared file is read and every pinned DOC/version is checked before
anything is created, and the caller runs the whole action in one store
transaction (`discuss_cli._write`), so a failure anywhere rolls the parent
and all supplements back together. The protections of `doc_new` /
`doc_publish` (author block, unread-feedback and pending-draft refusals)
apply unchanged to the parent and to each owned child that is revised.

Manifests are YAML: a top-level ``supplements:`` list of
``{title?, file, slot?}`` or ``{doc: DOC-0039, version: 2, slot?}`` items.
A ``file`` is resolved relative to the manifest's own location. On the
command line, ``--supplement FILE`` repeats, and ``--supplement S01=FILE``
names the slot directly.
"""

from __future__ import annotations

import re
from pathlib import Path

from expnote.research import discuss_cli, discussions, doc_ids, doc_supplements
from expnote.research.errors import ResearchError

SLOT_RE = re.compile(r"^[Ss](\d+)$")
_SLOT_PREFIX_RE = re.compile(r"^[Ss](\d+)=")
_MANIFEST_KEYS = {"title", "file", "doc", "version", "slot"}


def _usage(message, remediation=None):
    return ResearchError(
        "USAGE_BAD_OPTION", message, exit_code=2, remediation=remediation
    )


def _conflict(message, remediation=None):
    return ResearchError("CONFLICT", message, exit_code=5, remediation=remediation)


def normalize_slot(value) -> str:
    match = SLOT_RE.fullmatch(str(value or "").strip())
    if not match or not int(match.group(1)) >= 1:
        raise _usage(
            f"invalid supplement slot {value!r}: expected S01, S02, ...",
            "name the slot as S followed by its number, e.g. slot: S01",
        )
    return f"S{int(match.group(1)):02d}"


def slot_number(slot) -> int:
    return int(normalize_slot(slot)[1:])


def _next_number(store, parent_id) -> int:
    return slot_number(doc_supplements.next_slot(store, parent_id))


def _allocate(taken, hint) -> str:
    number = max(1, hint)
    while f"S{number:02d}" in taken:
        number += 1
    return f"S{number:02d}"


def _file_spec(raw_path, base, title=None, slot=None):
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise _usage("a supplement needs a Markdown file path")
    path = Path(raw_path)
    if path.suffix.lower() not in {".md", ".markdown"}:
        raise _usage("a supplement must be a UTF-8 Markdown file (.md or .markdown)")
    if base is not None and not path.is_absolute():
        path = base / path
    return {
        "kind": "file",
        "file": path,
        "title": title,
        "slot": normalize_slot(slot) if slot else None,
        "doc": None,
        "version": None,
    }


def parse_supplement_value(value, base=None):
    text = str(value)
    match = _SLOT_PREFIX_RE.match(text)
    if match:
        slot = text[: match.start(1) + len(match.group(1))]
        return _file_spec(text[match.end() :], base, slot=slot)
    return _file_spec(text, base)


def load_manifest(path):
    from expnote.research.frontmatter import import_yaml

    raw = discuss_cli._bytes(str(path))
    text = discuss_cli._utf8(raw, str(path))
    yaml = import_yaml()
    try:
        payload = yaml.load(text, Loader=discuss_cli._unique_key_loader(str(path)))
    except yaml.YAMLError as error:
        raise _usage(f"invalid YAML in {path}: {error}") from None
    if not isinstance(payload, dict) or set(payload) != {"supplements"}:
        raise _usage(
            f"{path}: expected a mapping with one key, supplements",
            "supplements: [{title, file}] or [{doc, version}]",
        )
    items = payload["supplements"]
    if not isinstance(items, list):
        raise _usage(f"{path}: supplements must be a list")
    base = Path(path).absolute().parent if str(path) != "-" else Path.cwd()
    specs = []
    for index, item in enumerate(items, 1):
        where = f"{path} supplements[{index}]"
        if not isinstance(item, dict):
            raise _usage(f"{where}: expected a mapping")
        unknown = set(item) - _MANIFEST_KEYS
        if unknown:
            raise _usage(
                f"{where}: unknown key(s) {', '.join(sorted(map(str, unknown)))}"
            )
        slot = normalize_slot(item["slot"]) if "slot" in item else None
        title = item.get("title")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            raise _usage(f"{where}: title is empty")
        if ("file" in item) == ("doc" in item):
            raise _usage(
                f"{where}: declare exactly one of file or doc",
                "{title, file} for a new report, {doc, version} to pin a DOC",
            )
        if "file" in item:
            if "version" in item:
                raise _usage(f"{where}: version requires an existing doc")
            specs.append(_file_spec(item["file"], base, title=title, slot=slot))
        else:
            if (
                "title" in item
                or not isinstance(item["doc"], str)
                or not re.fullmatch(
                    r"DOC-[0-9]+((/|-)S[0-9]+)*", item["doc"], re.IGNORECASE
                )
            ):
                raise _usage(f"{where}: use doc: DOC-xxxx and optionally version")
            version = item.get("version")
            bad_version = (
                not isinstance(version, int)
                or isinstance(version, bool)
                or not version >= 1
            )
            if version is not None and bad_version:
                raise _usage(f"{where}: version must be a positive integer")
            specs.append(
                {
                    "kind": "doc",
                    "file": None,
                    "title": title,
                    "slot": slot,
                    "doc": str(item["doc"]),
                    "version": version,
                }
            )
    return specs


def collect_specs(supplements=(), manifests=()):
    specs = [parse_supplement_value(v) for v in (supplements or ())]
    for manifest in manifests or ():
        specs.extend(load_manifest(manifest))
    seen = set()
    for spec in specs:
        if spec["slot"]:
            if spec["slot"] in seen:
                raise _usage(f"slot {spec['slot']} is declared twice")
            seen.add(spec["slot"])
    return specs


def _derive_title(spec, text):
    if spec.get("title"):
        return str(spec["title"]).strip()
    for line in text.splitlines():
        match = re.match(r"#\s+(.+)", line)
        if match:
            return match.group(1).strip().strip("#").strip()
    stem = spec["file"].stem.strip()
    return stem.replace("_", " ").replace("-", " ") or "Supplement"


def _derive_slug(spec):
    stem = Path(spec["file"]).stem
    slug = re.sub(r"[^\w-]+", "-", stem, flags=re.UNICODE).strip("-_.")
    if not slug:
        slug = "supplement"
    return slug[:60].strip("-_.") or "supplement"


def _read_file(spec):
    raw = discuss_cli._bytes(str(spec["file"]))
    text = discuss_cli._utf8(raw, str(spec["file"]))
    spec["_raw"] = raw
    spec["title"] = _derive_title(spec, text)
    spec["slug"] = _derive_slug(spec)


def _doc_version(store, spec):
    row = store.get("discussion_docs", spec["doc"])
    version = spec.get("version") or row.get("current_version_seq")
    if not version or version not in {
        v["version_seq"] for v in discussions.versions(store, row["doc_id"])
    }:
        raise ResearchError("ADDRESS_NOT_FOUND", "version not found", exit_code=3)
    return row, int(version)


def prepare_specs(store, specs):
    prepared = [dict(s) for s in specs]
    seen = set()
    for spec in prepared:
        if spec.get("slot"):
            if spec["slot"] in seen:
                raise _usage(f"slot {spec['slot']} is declared twice")
            seen.add(spec["slot"])
        if spec["kind"] == "file":
            _read_file(spec)
        else:
            row, version = _doc_version(store, spec)
            spec.update(doc=row["doc_id"], version=version)
    return prepared


def _create_report(store, context, topic, spec, parent, slot, note=""):
    result = discussions.doc_new(
        store,
        context,
        topic,
        kind="report",
        slug=spec["slug"],
        title=spec["title"],
        raw=spec["_raw"],
        note=note,
        doc_id=doc_ids.supplement_id(parent, slot),
    )
    return _keep_report(spec, result)


def _keep_report(spec, result):
    """The document of `result`; what was attached to it waits on its `spec`."""
    spec["_attachments"] = result.get("attachments", [])
    spec["_unresolved"] = [
        w for w in result["_warnings"] if w["code"] == "IMAGE_UNRESOLVED"
    ]
    return result["document"]


def _reports(prepared, result=None):
    """The attachments and warnings of a parent's `result` and of its supplements."""
    result = result or {}
    attached = list(result.get("attachments", []))
    warnings = list(result.get("_warnings", []))
    for spec in prepared:
        attached += spec.get("_attachments", [])
        warnings += spec.get("_unresolved", [])
    return {
        **({"attachments": attached} if attached else {}),
        "_warnings": warnings,
    }


def _sorted_entries(entries):
    return sorted(entries, key=lambda e: slot_number(e["slot"]))


def publish_new_with_supplements(
    store, context, topic, *, kind, slug, title, raw, round_no=None, note="", specs=()
):
    prepared = prepare_specs(store, specs)
    result = discussions.doc_new(
        store,
        context,
        topic,
        kind=kind,
        slug=slug,
        title=title,
        raw=raw,
        round_no=round_no,
        note=note,
    )
    parent = result["document"]["doc_id"]
    parent_version = result["document"]["current_version_seq"]
    hint = _next_number(store, parent)
    taken = {s["slot"] for s in prepared if s.get("slot")}
    built = []
    for spec in prepared:
        slot = spec["slot"] or _allocate(taken, hint)
        if spec["kind"] == "file":
            child = _create_report(
                store, context, topic, spec, parent, slot, note=note
            )
            built.append(
                {
                    "slot": slot,
                    "docId": child["doc_id"],
                    "versionSeq": int(child["current_version_seq"]),
                    "owned": True,
                }
            )
        else:
            built.append(
                {
                    "slot": slot,
                    "docId": spec["doc"],
                    "versionSeq": int(spec["version"]),
                    "owned": False,
                }
            )
        taken.add(slot)
    if built:
        doc_supplements.bind(store, parent, parent_version, _sorted_entries(built))
    return {
        "document": result["document"],
        "supplements": doc_supplements.list_for(store, parent, parent_version),
        **_reports(prepared, result),
    }


def publish_version_with_supplements(
    store,
    context,
    doc_id,
    raw,
    *,
    note="",
    force_unread=False,
    unread_exempt=(),
    specs=(),
    mode=None,
):
    doc_before = store.get("discussion_docs", doc_id)
    doc_id = doc_before["doc_id"]
    prev_version = doc_before["current_version_seq"]
    inherited = (
        doc_supplements.list_for(store, doc_id, prev_version) if prev_version else []
    )
    by_slot = {item["slot"]: item for item in inherited}
    prepared = prepare_specs(store, specs)
    for spec in prepared:
        slot = spec.get("slot")
        if not slot:
            continue
        if slot not in by_slot:
            raise _usage(
                f"slot {slot} is not bound on {doc_id} version {prev_version}",
                "declare the supplement without a slot to append it as a new slot",
            )
        if spec["kind"] == "file" and not by_slot[slot]["owned"]:
            raise _conflict(
                f"slot {slot} of {doc_id} is not an owned supplement; "
                "a file cannot revise it",
                "declare {slot: " + slot + ", doc: DOC-..., version: N} "
                "to switch the pin, or append the file as a new slot",
            )
        if spec["kind"] == "file":
            pin = by_slot[slot]
            current = store.get("discussion_docs", pin["docId"])
            if current["current_version_seq"] != pin["versionSeq"]:
                raise _conflict(
                    f"{slot} pins an older version of {pin['docId']}",
                    "review the latest version and update the pin before revising it",
                )
    result = discussions.doc_publish(
        store,
        context,
        doc_id,
        raw,
        note=note,
        force_unread=force_unread,
        unread_exempt=unread_exempt,
        inherit_supplements=False,
        mode=mode,
    )
    new_version = result["document"]["current_version_seq"]
    entries = {item["slot"]: item for item in inherited}
    hint = _next_number(store, doc_id)
    taken = set(entries)
    for spec in prepared:
        if spec["kind"] == "file":
            if spec.get("slot"):
                slot = spec["slot"]
                child_id = by_slot[slot]["docId"]
                child_note = note or f"Supplement {slot} revised with {doc_id}"
                child = _keep_report(
                    spec,
                    discussions.doc_publish(
                        store,
                        context,
                        child_id,
                        spec["_raw"],
                        note=child_note,
                        force_unread=force_unread,
                        # A revised owned slot is the supplement's next version,
                        # pinned by the parent's new one.
                        mode="new-version",
                    ),
                )
                entries[slot] = {
                    "slot": slot,
                    "docId": child_id,
                    "versionSeq": int(child["current_version_seq"]),
                    "owned": True,
                }
            else:
                slot = _allocate(taken, hint)
                child = _create_report(
                    store, context, doc_before["topic_id"], spec, doc_id, slot,
                    note=note,
                )
                entries[slot] = {
                    "slot": slot,
                    "docId": child["doc_id"],
                    "versionSeq": int(child["current_version_seq"]),
                    "owned": True,
                }
                taken.add(slot)
        else:
            if spec.get("slot"):
                slot = spec["slot"]
                owned = bool(
                    by_slot[slot]["owned"] and by_slot[slot]["docId"] == spec["doc"]
                )
            else:
                slot = _allocate(taken, hint)
                owned = False
                taken.add(slot)
            entries[slot] = {
                "slot": slot,
                "docId": spec["doc"],
                "versionSeq": int(spec["version"]),
                "owned": owned,
            }
    if entries:
        doc_supplements.bind(
            store, doc_id, new_version, _sorted_entries(entries.values())
        )
    return {
        "document": result["document"],
        "supplements": doc_supplements.list_for(store, doc_id, new_version),
        **_reports(prepared, result),
    }


def add_supplements(store, context, doc_id, *, parent_version, specs=()):
    if not parent_version:
        raise _usage(
            "doc supplement-add needs --version N",
            "name the version of the document to append the supplement to",
        )
    doc = store.get("discussion_docs", doc_id)
    doc_id = doc["doc_id"]
    known = {v["version_seq"] for v in discussions.versions(store, doc_id)}
    if parent_version not in known:
        raise ResearchError("ADDRESS_NOT_FOUND", "version not found", exit_code=3)
    if not specs:
        raise _usage(
            "doc supplement-add needs --supplement or --supplements-manifest",
            "declare the supplement to append explicitly",
        )
    existing = doc_supplements.list_for(store, doc_id, parent_version)
    existing_slots = {item["slot"] for item in existing}
    used = {
        f"S{row[0]:02d}"
        for row in store.conn.execute(
            "SELECT DISTINCT slot_no FROM doc_supplements WHERE parent_doc_id=?",
            (doc_id,),
        )
    }
    prepared = prepare_specs(store, specs)
    for spec in prepared:
        if spec.get("slot") and spec["slot"] in used:
            raise _conflict(
                f"slot {spec['slot']} is already bound on {doc_id} "
                "history; supplement-add never overwrites "
                "an existing binding",
                "append it without a slot to take the next free slot",
            )
    hint = _next_number(store, doc_id)
    taken = set(existing_slots)
    taken.update(s["slot"] for s in prepared if s.get("slot"))
    built = []
    for spec in prepared:
        if spec.get("slot"):
            slot = spec["slot"]
        else:
            slot = _allocate(taken, hint)
            taken.add(slot)
        if spec["kind"] == "file":
            child = _create_report(
                store, context, doc["topic_id"], spec, doc_id, slot
            )
            built.append(
                {
                    "slot": slot,
                    "docId": child["doc_id"],
                    "versionSeq": int(child["current_version_seq"]),
                    "owned": True,
                }
            )
        else:
            built.append(
                {
                    "slot": slot,
                    "docId": spec["doc"],
                    "versionSeq": int(spec["version"]),
                    "owned": False,
                }
            )
    doc_supplements.bind(store, doc_id, parent_version, _sorted_entries(built))
    full = doc_supplements.list_for(store, doc_id, parent_version)
    added_slots = {item["slot"] for item in built}
    return {
        "document": store.get("discussion_docs", doc_id),
        "versionSeq": parent_version,
        "added": [i for i in full if i["slot"] in added_slots],
        "supplements": full,
        **_reports(prepared),
    }
