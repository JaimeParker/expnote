"""Document carriers: where a document's text lives (schema v23).

A *carrier* holds the bytes of a document. `FileCarrier` is the legacy one: a
Markdown file in the mounted vault (or split folder). `SqliteCarrier` keeps the
whole note text, frontmatter included, in `annotations.sqlite` (`doc_texts`,
keyed by sha256) so `parse_note`, the index and the checks see one
representation whichever carrier a document uses.

A SQLite-carried Overview document is addressed by a *virtual path*
`<project dir>/@docs/<name>.md`. Nothing exists at that path on disk: the index
lists it (`files.rel` is `@docs/<doc_id>.md`), `Note.path` points at it, and
the write layer (`writeback`) routes any edit aimed at it to the store.

Frontmatter inside the stored text stays the single source of a document's
status, plan id and note type; `discussion_docs` carries no duplicate of them.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Protocol

from expnote.db import now_iso
from expnote.path_guard import PathGuardError, open_regular_nofollow
from expnote.research.errors import ResearchError

VIRTUAL_DIR = "@docs"
CARRIERS = ("file", "sqlite")
# Frontmatter `type` -> the Overview kind its document registers as.
KIND_OF_TYPE = {
    "plan": "plan",
    "exec-plan": "plan",
    "evidence": "evidence",
    "evidence-appendix": "evidence",
    "result": "result",
    "research-analysis": "analysis",
    "research-guide": "analysis",
}


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


# ---- virtual paths ------------------------------------------------------------
#
# A path never says where a document lives: a vault may hold a real `@docs/`
# folder. `Note.carrier` / `Note.doc_id` (and `FileEdit.carrier` / `.doc_id`)
# say it. The virtual path only names the SQLite document in listings.


def virtual_path(base_dir: Path, name: str) -> Path:
    """`<base>/@docs/<name>.md`: the listing path of a SQLite-carried document."""
    return Path(base_dir) / VIRTUAL_DIR / f"{name}.md"


def virtual_rel(prefix: str, doc_id: str) -> str:
    """The `files.rel` of a SQLite-carried document."""
    return f"{prefix}/{VIRTUAL_DIR}/{doc_id}.md" if prefix else (
        f"{VIRTUAL_DIR}/{doc_id}.md"
    )


def kind_for_type(note_type: str | None) -> str:
    kind = KIND_OF_TYPE.get(note_type or "")
    if kind is None:
        raise ResearchError(
            "CARRIER_UNSUPPORTED_TYPE",
            f"a SQLite-carried project stores plan, exec-plan, evidence, "
            f"evidence-appendix, result and analysis notes, not type {note_type!r}",
            exit_code=2,
        )
    return kind


def fmt_of(raw: bytes, source_rel: str | None = None) -> dict:
    """The BOM / line-ending facts of `raw` (informational; writes re-encode
    with the format the stored bytes already have) and, for a migrated note,
    `source_rel`: the vault-relative path it was read from."""
    fmt: dict = {}
    if raw.startswith(b"\xef\xbb\xbf"):
        fmt["bom"] = True
    if b"\r\n" in raw:
        fmt["eol"] = "crlf"
    if source_rel:
        fmt["source_rel"] = source_rel
    return fmt


def source_rel_of(fmt_json: str | None) -> str | None:
    """`source_rel` recorded in a row's `fmt_json`, else None."""
    try:
        value = json.loads(fmt_json or "{}").get("source_rel")
    except (TypeError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) and value else None


def fmt_json_for(
    raw: bytes, previous: str | None, source_rel: str | None = None
) -> str:
    """`fmt_json` for new text; the logical source path survives rewrites."""
    return json.dumps(
        fmt_of(raw, source_rel or source_rel_of(previous)), sort_keys=True
    )


# ---- carriers ----------------------------------------------------------------


class DocumentCarrier(Protocol):
    """What a carrier offers: the bytes of a document, and a CAS write."""

    name: str

    def read(self, key: str) -> bytes | None: ...

    def write(
        self, key: str, data: bytes, *, expected_sha256: str | None, **kwargs
    ) -> dict: ...


class FileCarrier:
    """The legacy carrier: a regular file under the project (never through a link)."""

    name = "file"

    def __init__(self, resolved):
        self.resolved = resolved

    def read(self, key: str) -> bytes | None:
        try:
            return open_regular_nofollow(self.resolved.physical_path(key))
        except (PathGuardError, OSError):
            return None

    def write(self, key, data, *, expected_sha256, **kwargs):
        # File writes go through `writeback` (journal, quiet window, audit).
        raise ResearchError(
            "CARRIER_FILE_WRITE",
            "file documents are written through the write layer",
            exit_code=2,
        )


def _provenance(actor: str | None) -> dict:
    actor = actor or "cli"
    if actor.startswith("agent"):
        return {"author_type": "agent", "author_model": actor}
    if actor in ("user", "gui", "web"):
        return {"author_type": "user"}
    return {"author_type": "system"}


def _amend_author(actor: str | None) -> dict:
    """The author columns of an amendment made by `actor`."""
    from expnote.research import agent_products

    found = _provenance(actor)
    if found["author_type"] == "agent":
        return {
            **found,
            "author_id": actor,
            "author_product": agent_products.current(),
        }
    return {**found, "author_id": actor or None}


class SqliteCarrier:
    """Documents whose text lives in `doc_texts` of the project store.

    Every method expects a writable `AnnotationStore` and runs inside the
    caller's transaction (`store.transaction()`), like the store's own writers.
    """

    name = "sqlite"

    def __init__(self, store, *, actor: str | None = None):
        self.store = store
        self.actor = actor

    # -- reading --------------------------------------------------------------
    def row(self, doc_id: str) -> dict:
        return self.store.get("discussion_docs", doc_id)

    def text_by_sha(self, sha256: str) -> bytes | None:
        row = self.store.conn.execute(
            "SELECT body FROM doc_texts WHERE sha256=?", (sha256,)
        ).fetchone()
        return bytes(row[0]) if row else None

    def read(self, doc_id: str) -> bytes | None:
        row = self.row(doc_id)
        sha = row["current_sha256"]
        return self.text_by_sha(sha) if sha else None

    def by_slug(self, slug: str, *, kind: str | None = None) -> dict | None:
        """The one SQLite-carried Overview doc named `slug` (case-folded)."""
        rows = [
            r
            for r in self.store.rows("discussion_docs")
            if r.get("carrier") == "sqlite"
            and r.get("topic_id") is None
            and (r["slug"] or "").casefold() == slug.casefold()
            and (kind is None or r["doc_kind"] == kind)
        ]
        if len(rows) > 1:
            raise ResearchError(
                "AMBIGUOUS",
                f"{len(rows)} documents are named {slug!r}",
                exit_code=5,
                details={"candidates": [r["doc_id"] for r in rows]},
            )
        return rows[0] if rows else None

    # -- writing --------------------------------------------------------------
    def _store_text(self, raw: bytes) -> str:
        """Put `raw` into the content-addressed `doc_texts`; an existing row
        for the same sha must still hash to it (a damaged row fails loudly)."""
        sha = sha256_bytes(raw)
        row = self.store.conn.execute(
            "SELECT body FROM doc_texts WHERE sha256=?", (sha,)
        ).fetchone()
        if row is not None:
            if sha256_bytes(bytes(row[0])) != sha:
                raise ResearchError(
                    "REVISION_INVALID",
                    f"the stored text for {sha[:12]} does not hash to its key; "
                    "the store is damaged",
                    exit_code=6,
                    remediation="restore annotations.sqlite from a backup",
                )
            return sha
        self.store.conn.execute(
            "INSERT INTO doc_texts(sha256, body, size, stored_at) VALUES(?,?,?,?)",
            (sha, raw, len(raw), now_iso()),
        )
        return sha

    def create(
        self,
        *,
        kind: str,
        slug: str,
        title: str,
        data: bytes,
        note_uid: str | None = None,
        file_key: str | None = None,
        source_rel: str | None = None,
        source: str = "initial",
        change_note: str = "",
        actor: str | None = None,
        plan: str | None = None,
    ) -> dict:
        """Register a new SQLite-carried Overview doc with `data` as version 1.

        Its id is made from its note type, own id and plan (`plan_ids.name_page`);
        `plan` gives the plan's id when the store does not hold that plan.

        `file_key` is the key of the file this text came from (a migrated
        note) and `source_rel` its vault-relative path; the default key is the
        virtual `@docs/<doc_id>.md`."""
        if kind not in ("plan", "evidence", "result", "analysis"):
            raise ResearchError(
                "USAGE_BAD_OPTION", f"not an Overview doc kind: {kind!r}", exit_code=2
            )
        clash = self.by_slug(slug)
        if clash is not None:
            raise ResearchError(
                "TARGET_EXISTS",
                f"a document named {slug!r} already exists ({clash['doc_id']}); "
                "this command never overwrites",
                exit_code=5,
                details={"docId": clash["doc_id"]},
            )
        store = self.store
        from expnote.research import plan_ids
        from expnote.research.edits import decode_note
        from expnote.research.model import parse_note

        note = parse_note(Path(slug + ".md"), slug + ".md", decode_note(data)[0])
        facts = plan_ids.note_facts(store, note, plan=plan)
        if note.type not in KIND_OF_TYPE:
            facts = facts._replace(type=kind)
        doc_id = store.allocate_page_id(facts)
        key = file_key or f"{VIRTUAL_DIR}/{doc_id}.md"
        if store.conn.execute(
            "SELECT 1 FROM discussion_docs WHERE file_key=?", (key,)
        ).fetchone():
            raise ResearchError(
                "CONFLICT",
                f"{key} is already registered as a document",
                exit_code=5,
            )
        sha = self._store_text(data)
        at = now_iso()
        row = dict(
            doc_id=doc_id,
            topic_id=None,
            doc_kind=kind,
            slug=slug,
            title=title,
            file_key=key,
            seq=0,
            sub_seq=0,
            round_no=None,
            disk_sha256=sha,
            current_version_seq=1,
            current_sha256=sha,
            created_at=at,
            updated_at=at,
            version=1,
            note_uid=note_uid,
            carrier="sqlite",
            fmt_json=fmt_json_for(data, None, source_rel),
        )
        store.insert("discussion_docs", row)
        store._version(
            row,
            sha,
            None,
            source=source,
            change_note=change_note,
            **_provenance(actor or self.actor),
        )
        store.event("doc", doc_id, "create", None, row)
        return {"docId": doc_id, "versionSeq": 1, "sha256": sha, "created": True}

    def write(
        self,
        doc_id: str,
        data: bytes,
        *,
        expected_sha256: str | None,
        source: str = "publish",
        change_note: str = "",
        actor: str | None = None,
        cas_code: str = "CONFLICT",
        amend: bool = False,
    ) -> dict:
        """Append `data` as the next version of `doc_id` (CAS on the current
        sha), or with `amend` record it as the next amendment of the current
        version (its number and annotations stay). The pre-image stays in
        `doc_texts`; nothing is overwritten.

        `cas_code` names the error of a stale `expected_sha256`; the write
        layer passes its own code (`CAS_MISMATCH`, exit 5 like `CONFLICT`)."""
        store = self.store
        old = self.row(doc_id)
        if old.get("carrier") != "sqlite":
            raise ResearchError(
                "CONFLICT",
                f"{doc_id} is not SQLite-carried",
                exit_code=5,
            )
        if expected_sha256 is not None and old["current_sha256"] != expected_sha256:
            raise ResearchError(
                cas_code,
                f"{doc_id} changed since it was read (expected "
                f"{expected_sha256[:12]}, now {old['current_sha256'][:12]})",
                exit_code=5,
                remediation="re-read the document and redo the edit on its "
                "current text",
                details={
                    "docId": doc_id,
                    "expectedSha256": expected_sha256,
                    "currentSha256": old["current_sha256"],
                },
            )
        from expnote.research.annotation_store import amend_rev

        sha = self._store_text(data)
        if sha == old["current_sha256"]:
            return {
                "docId": doc_id,
                "versionSeq": int(old["current_version_seq"]),
                "amendRev": amend_rev(
                    store.conn, old["doc_id"], old["current_version_seq"]
                ),
                "sha256": sha,
                "created": False,
            }
        if amend and old["current_version_seq"]:
            done = store.amend_version(
                old["doc_id"],
                expected_sha256=old["current_sha256"],
                sha256=sha,
                note=change_note,
                **_amend_author(actor or self.actor),
            )
            store.conn.execute(
                "UPDATE discussion_docs SET disk_sha256=?, fmt_json=? WHERE doc_id=?",
                (sha, fmt_json_for(data, old.get("fmt_json")), old["doc_id"]),
            )
            return {
                "docId": done["docId"],
                "versionSeq": done["versionSeq"],
                "amendRev": done["amendRev"],
                "sha256": sha,
                "created": True,
                "amended": True,
            }
        new_seq = int(
            store.conn.execute(
                "SELECT COALESCE(MAX(version_seq),0)+1 FROM doc_versions "
                "WHERE doc_id=?",
                (doc_id,),
            ).fetchone()[0]
        )
        at = now_iso()
        new = {
            **old,
            "current_sha256": sha,
            "current_version_seq": new_seq,
            "disk_sha256": sha,
            "version": old["version"] + 1,
            "updated_at": at,
            "fmt_json": fmt_json_for(data, old.get("fmt_json")),
        }
        store.conn.execute(
            "UPDATE discussion_docs SET current_sha256=?, current_version_seq=?, "
            "disk_sha256=?, version=?, updated_at=?, fmt_json=? WHERE doc_id=?",
            (
                sha,
                new_seq,
                sha,
                new["version"],
                at,
                new["fmt_json"],
                doc_id,
            ),
        )
        store._version(
            new,
            sha,
            old["current_sha256"] or None,
            source=source,
            change_note=change_note,
            **_provenance(actor or self.actor),
        )
        store.event("doc", doc_id, "rewrite", old, new)
        return {
            "docId": doc_id,
            "versionSeq": new_seq,
            "amendRev": 0,
            "sha256": sha,
            "created": True,
        }

    def adopt(
        self,
        doc_id: str,
        data: bytes,
        *,
        expected_sha256: str | None = None,
        file_key: str | None = None,
        slug: str | None = None,
        title: str | None = None,
        note_uid: str | None = None,
        source_rel: str | None = None,
        actor: str | None = None,
        change_note: str = "migrated to the SQLite carrier",
    ) -> dict:
        """Relink a registered doc (`carrier='file'`) to this carrier.

        Inside the caller's transaction the row must still be file-carried and
        its current text must be `expected_sha256` (when given): the head the
        plan was made against. Keeps `doc_id`, versions and annotations; takes
        the identity of the note as it is now (`file_key`, `slug`, `title`,
        `note_uid`, `source_rel`), so a renamed note leaves no stale path.
        When `data` is already the current version only the carrier flips;
        else a `migration` version is appended so the stored text always
        matches `data`."""
        store = self.store
        old = self.row(doc_id)
        if old.get("carrier") != "file":
            raise ResearchError(
                "CONFLICT",
                f"{doc_id} is not file-carried (it changed since the plan)",
                exit_code=5,
                remediation="run the dry run again for a new planHash",
            )
        if expected_sha256 is not None and old["current_sha256"] != expected_sha256:
            raise ResearchError(
                "CONFLICT",
                f"{doc_id} changed since the plan was made (expected "
                f"{expected_sha256[:12]}, now {(old['current_sha256'] or '-')[:12]})",
                exit_code=5,
                remediation="run the dry run again for a new planHash",
                details={
                    "docId": doc_id,
                    "expectedSha256": expected_sha256,
                    "currentSha256": old["current_sha256"],
                },
            )
        new_key = file_key or old["file_key"]
        new_slug = slug or old["slug"]
        if new_key != old["file_key"] and store.conn.execute(
            "SELECT 1 FROM discussion_docs WHERE file_key=? AND doc_id!=?",
            (new_key, doc_id),
        ).fetchone():
            raise ResearchError(
                "CONFLICT", f"{new_key} is already registered", exit_code=5
            )
        clash = self.by_slug(new_slug)
        if clash is not None and clash["doc_id"] != doc_id:
            raise ResearchError(
                "TARGET_EXISTS",
                f"a document named {new_slug!r} already exists ({clash['doc_id']})",
                exit_code=5,
                details={"docId": clash["doc_id"]},
            )
        sha = self._store_text(data)
        at = now_iso()
        flip_only = bool(old["current_version_seq"]) and old["current_sha256"] == sha
        seq = (
            int(old["current_version_seq"])
            if flip_only
            else int(
                store.conn.execute(
                    "SELECT COALESCE(MAX(version_seq),0)+1 FROM doc_versions "
                    "WHERE doc_id=?",
                    (doc_id,),
                ).fetchone()[0]
            )
        )
        new = {
            **old,
            "carrier": "sqlite",
            "file_key": new_key,
            "slug": new_slug,
            "title": title or old["title"],
            # The note as it is now: a note that lost its id no longer has the
            # old one (a stale uid would keep resolving to it).
            "note_uid": note_uid,
            "disk_sha256": sha,
            "current_sha256": sha,
            "current_version_seq": seq,
            "updated_at": at,
            "version": old["version"] + 1,
            "fmt_json": fmt_json_for(data, None, source_rel),
        }
        store.conn.execute(
            "UPDATE discussion_docs SET carrier='sqlite', file_key=?, slug=?, "
            "title=?, note_uid=?, disk_sha256=?, current_sha256=?, "
            "current_version_seq=?, updated_at=?, version=?, fmt_json=? "
            "WHERE doc_id=?",
            (
                new_key,
                new_slug,
                new["title"],
                new["note_uid"],
                sha,
                sha,
                seq,
                at,
                new["version"],
                new["fmt_json"],
                doc_id,
            ),
        )
        if not flip_only:
            store._version(
                new,
                sha,
                old["current_sha256"] or None,
                source="migration",
                change_note=change_note,
                **_provenance(actor or self.actor),
            )
        store.event("doc", doc_id, "carrier", old, new)
        return {
            "docId": doc_id,
            "versionSeq": seq,
            "sha256": sha,
            "created": not flip_only,
        }


# ---- read-only access (no recovery, no migration) ------------------------------


@dataclasses.dataclass(frozen=True)
class CarriedDoc:
    doc_id: str
    kind: str
    slug: str
    title: str
    sha256: str
    size: int
    file_key: str = ""
    version: int = 0
    fmt_json: str = "{}"
    raw: bytes = b""

    @property
    def source_rel(self) -> str | None:
        return source_rel_of(self.fmt_json)

    @property
    def stamp(self) -> str:
        """Everything that decides how the listing of this document looks:
        the index re-reads it when any part changes."""
        material = "\x1f".join(
            [
                self.sha256,
                self.slug,
                self.title,
                self.file_key,
                self.fmt_json,
                str(self.version),
            ]
        )
        return sha256_bytes(material.encode("utf-8"))


@contextlib.contextmanager
def readonly_conn(project_id: str):
    """A read-only connection to the project's store (one consistent snapshot),
    or None when it has none or predates schema v23.

    Never opens the store through `AnnotationStore.open`: no recovery, no
    migration, no backup is written by a read. While a two-store recovery is
    pending the answer is unknown, so this raises `STORE_RECOVERY_PENDING`
    instead of reporting an empty store."""
    from expnote.research.annotation_store import readonly_snapshot, store_path
    from expnote.research.refs import refuse_pending_recovery

    refuse_pending_recovery(project_id)
    path = store_path(project_id)
    try:
        present = path.is_file()
    except OSError:
        present = False
    if not present:
        yield None
        return
    with readonly_snapshot(path) as conn:
        if conn is None:
            yield None
            return
        try:
            columns = {r[1] for r in conn.execute("PRAGMA table_info(discussion_docs)")}
        except Exception:  # noqa: BLE001 - not a methodology store
            yield None
            return
        yield conn if "carrier" in columns else None


def carried_docs(project_id: str) -> list[CarriedDoc]:
    """SQLite-carried Overview docs with their stored text, in doc id order.

    Metadata and bytes come from one snapshot; missing or checksum-corrupt text
    raises `DOC_STORE_DAMAGED` (never silently listed)."""
    with readonly_conn(project_id) as conn:
        if conn is None:
            return []
        rows = conn.execute(
            "SELECT d.doc_id, d.doc_kind, d.slug, d.title, d.current_sha256, "
            "t.body, d.file_key, d.version, d.fmt_json FROM discussion_docs d "
            "LEFT JOIN doc_texts t ON t.sha256=d.current_sha256 "
            "WHERE d.carrier='sqlite' AND d.topic_id IS NULL ORDER BY d.doc_id"
        ).fetchall()
    out = []
    for r in rows:
        if r[5] is None:
            raise ResearchError(
                "DOC_STORE_DAMAGED",
                f"{r[0]}: its stored text ({(r[4] or '-')[:12]}) is missing from "
                "the store; the document would silently disappear",
                exit_code=6,
                remediation="restore annotations.sqlite from a backup "
                "(`expnote project carrier --restore`)",
                details={"docId": r[0], "sha256": r[4]},
            )
        raw = bytes(r[5])
        if sha256_bytes(raw) != r[4]:
            raise ResearchError(
                "DOC_STORE_DAMAGED",
                f"{r[0]}: the stored text does not hash to its version "
                f"({r[4][:12]}); the store is damaged",
                exit_code=6,
                remediation="restore annotations.sqlite from a backup",
                details={"docId": r[0], "sha256": r[4]},
            )
        out.append(
            CarriedDoc(
                r[0], r[1], r[2], r[3], r[4], len(raw), r[6], int(r[7]), r[8], raw
            )
        )
    return out


def carried_texts(project_id: str, doc_ids: list[str]) -> dict[str, bytes]:
    """Current text bytes of the named SQLite-carried docs (verified)."""
    out: dict[str, bytes] = {}
    if not doc_ids:
        return out
    with readonly_conn(project_id) as conn:
        if conn is None:
            return out
        for doc_id in doc_ids:
            row = conn.execute(
                "SELECT t.body, d.current_sha256 FROM discussion_docs d LEFT JOIN "
                "doc_texts t ON t.sha256=d.current_sha256 "
                "WHERE d.doc_id=? AND d.carrier='sqlite'",
                (doc_id,),
            ).fetchone()
            if row is None:
                continue
            if row[0] is None:
                raise ResearchError(
                    "DOC_STORE_DAMAGED",
                    f"{doc_id}: its stored text is missing from the store",
                    exit_code=6,
                    remediation="restore annotations.sqlite from a backup",
                    details={"docId": doc_id, "sha256": row[1]},
                )
            raw = bytes(row[0])
            if sha256_bytes(raw) != row[1]:
                raise ResearchError(
                    "DOC_STORE_DAMAGED",
                    f"{doc_id}: the stored text does not hash to its version",
                    exit_code=6,
                    remediation="restore annotations.sqlite from a backup",
                    details={"docId": doc_id, "sha256": row[1]},
                )
            out[doc_id] = raw
    return out


def note_bytes(project_id: str, note) -> bytes | None:
    """The bytes behind a note, whichever carrier holds them (None: absent)."""
    if note.carrier == "sqlite":
        return carried_texts(project_id, [note.doc_id]).get(note.doc_id)
    try:
        return open_regular_nofollow(note.path)
    except (PathGuardError, OSError):
        return None


def _open_ro(project_id: str):
    import sqlite3

    from expnote.research.annotation_store import store_path

    path = store_path(project_id)
    if not path.is_file():
        return None
    try:
        return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as error:
        raise ResearchError(
            "REVISION_INVALID",
            f"cannot read the project store: {error}",
            exit_code=6,
        ) from None


def stored_revision(project_id: str, sha256: str) -> bytes | None:
    """The bytes `doc_texts` holds for `sha256`, verified against it.

    None: the store has no such text (a missing revision). A store that cannot
    be read, or a text that does not hash to its key, raises
    `REVISION_INVALID` (a damaged revision, not an absent one)."""
    import sqlite3

    from expnote.research.refs import refuse_pending_recovery

    refuse_pending_recovery(project_id)
    conn = _open_ro(project_id)
    if conn is None:
        return None
    try:
        row = conn.execute(
            "SELECT body FROM doc_texts WHERE sha256=?", (sha256,)
        ).fetchone()
    except sqlite3.Error as error:
        if "no such table" in str(error):
            return None
        raise ResearchError(
            "REVISION_INVALID", f"cannot read revision {sha256}: {error}", exit_code=6
        ) from None
    finally:
        conn.close()
    if row is None:
        return None
    raw = bytes(row[0])
    if sha256_bytes(raw) != sha256:
        raise ResearchError(
            "REVISION_INVALID",
            f"revision checksum mismatch in the project store: {sha256}",
            exit_code=6,
        )
    return raw


def stored_revision_known(project_id: str, sha256: str) -> bool:
    """True when some SQLite-carried document has a version (or an amendment
    of one) with this sha."""
    import sqlite3

    from expnote.research.refs import refuse_pending_recovery

    refuse_pending_recovery(project_id)
    conn = _open_ro(project_id)
    if conn is None:
        return False
    try:
        if conn.execute(
            "SELECT 1 FROM doc_versions v JOIN doc_texts t ON t.sha256=v.sha256 "
            "WHERE v.sha256=? LIMIT 1",
            (sha256,),
        ).fetchone():
            return True
        # The text an amendment gave a version is a revision of it as well.
        return bool(
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='doc_version_amends'"
            ).fetchone()
            and conn.execute(
                "SELECT 1 FROM doc_version_amends a JOIN doc_texts t "
                "ON t.sha256=a.sha256 WHERE a.sha256=? LIMIT 1",
                (sha256,),
            ).fetchone()
        )
    except sqlite3.Error as error:
        if "no such table" in str(error):
            return False
        raise ResearchError(
            "REVISION_INVALID", f"cannot read the project store: {error}", exit_code=6
        ) from None
    finally:
        conn.close()
