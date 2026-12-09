# Methodology Discussions & Annotation Feedback — Technical Design Specification

> Superseded in part by the methodology design: a document's text is kept in the discussion store (`doc_texts`), not in a file. Publishing writes no file. A document's file is written by `methodology doc export`, and a folder imported from elsewhere is copied into the topic folder by `discuss import`; `discuss export` writes the generated export files, and `promote` (the user, in a terminal) copies a closed round into the vault. A file changed on disk is read back only by `methodology doc import-comments` (`by user:` comments); see `docs/guides/discussion-agent-guide.md`.
>
> Superseded in part as well: once a project is adopted (`methodology adopt`), methodology Rulings live in the store's own `rulings` table, not in `decisions.sqlite` (D5, section 400 and the commands of section 453); the old rows there, like the old `DQ-` decisions, topic maps, roadmap and main decisions, are archived and read-only, and the old commands that wrote them are retired.

- **Status**: Approved Direction / Implementation Contract (`v1.0`)
- **Date**: 2026-12-02
- **Scope**: `expnote` Research Layer (`expnote/research/`)
- **Requirements Source**: [annotation-feedback.md](annotation-feedback.md) + User Decisions (2026-12-02)
- **Audience**: Implementing & reviewing agents working on `expnote`.

---

## 0. Mandatory Compliance Rules for Implementing Agents

> **READ FIRST.** Every implementing agent MUST adhere to the invariants below. Do NOT silently simplify, skip, or reinterpret them. If a constraint conflicts with the codebase, stop and report before deviating.

1. **Belongs to `expnote research` (Pre-Plan Stage)**: This feature extends the Research Layer upstream of `Plan`:
   `Methodology / Discussion → Decision → Plan → Exec → Evidence → Result`.
   Do NOT build a separate parallel web app or modify Run Registry (`expnote/db.py`, `expnote/web.py`) schemas.
2. **Plain Markdown Stays Clean on Disk**: Discussion documents MUST remain plain Markdown files readable by Git and Obsidian. NEVER inject `by user:`, HTML comment markers, or annotation payloads into document Markdown bodies.
3. **Batch Review Publish Flow**: User annotations in the Web UI MUST follow:
   `Select (text / table cell / KaTeX formula) → Add annotation → Save as draft → ... → Click "Complete Review / Publish Batch"`.
   Draft annotations are persisted in SQLite (surviving page reload) and are **invisible** to `discuss inbox` until the user explicitly publishes the review batch.
4. **Rewrite = Archive Old Doc + Old Annotations; New Version Starts Clean**:
   When an existing document is rewritten (`v(k) → v(k+1)`):
   - Auto-archive `v(k)` bytes in `revisions/<sha256>.md` and keep all annotations bound to `v(k)` intact on `v(k)`;
   - `v(k+1)` MUST default to **0 active annotations** (do NOT auto-copy or fuzzy-re-anchor old annotations onto `v(k+1)`);
   - `v(k+1)` MUST expose a prominent link to browse `v(k)` with its original annotations intact AND a git-diff-style comparison between any two versions (`v(a) ↔ v(b)`).
5. **Maximize Reuse of Existing `DecisionStore`**:
   Methodology rulings MUST reuse `decisions.sqlite` (`expnote/research/decision_store.py`) rather than inventing a parallel ruling database. Both Web UI (`confirmed_by="user"`) and CLI agents (`confirmed_by="agent-for-user"` with authorization, or `status="proposed"`) MUST be supported via the existing Decision rules.
6. **External Import & One-Click Export**:
   MUST provide:
   - Agent CLI to import existing external Markdown files/folders into the Research project's discussion area;
   - One-click export CLI to export a round (or all discussions) out to an external target directory.
7. **Read-Only Inbox + Explicit Ack**:
   `discuss inbox` MUST be strictly read-only (never auto-advance read cursors on read). Advancing per-reader state MUST happen via explicit `discuss ack`.
8. **Research Layer Conventions**:
   - Mount CLI commands directly on root `app` (`expnote discuss ...`) under `rich_help_panel="Research layer (vault)"` (matching `plan`, `decision`, `exec`, `ev`, `res`, `deviation`, `todo`).
   - All CLI commands MUST support `--json` with the standard Research envelope (`expnote/research/envelope.py`).
   - All mutating CLI commands MUST default to dry-run (exit code `4` when changes are pending) and require `--apply`.
   - All GUI writes MUST pass `ResearchService.authorize_write` (`X-Expnote-Token` + loopback `Host`/`Origin`).
   - All file writes MUST go through `writeback.py` (`flock`, SHA-256 CAS, atomic replacement, pre-image journal, audit).
   - SQLite mutations MUST write audit events and maintain deterministic `ops/annotations.jsonl` export with `EXPORT_DIVERGED` protection (matching `decision_export.py` & `todo_export.py`).
9. **Non-Goals (DO NOT BUILD)**:
   - No rich WYSIWYG Markdown editor in the Web UI.
   - No brittle cross-version fuzzy anchor migration engine.
   - No frontend build step / bundler / npm toolchain (`expnote/research/static/` stays plain HTML/CSS/ES modules).

---

## 1. Confirmed User Decisions & Traceability

| # | Decision Topic | Confirmed Specification |
|---|---|---|
| D1 | **Storage home + I/O** | Live natively inside the `expnote research` project (`discussions/`). Provide one-click **export** to an external directory and **import** for agents to bring existing external Markdown into the project. |
| D2 | **Annotation submission UX** | **Batch publish**: `select → add annotation → save draft → ... → "文档批注完成" (publish batch)`. |
| D3 | **Snapshot capture policy** | Expnote-managed writes always persist immutable snapshots; if an external edit is detected on open/reindex/publish, capture a defensive snapshot automatically. Primary workflow runs inside expnote. |
| D4 | **Document rewrite & history** | Rewriting an existing document automatically backs up the previous document + its annotations under the previous version. The rewritten document starts clean (no carried-over annotations), retains a direct link to browse the previous version's annotations, and supports git-diff-style comparison between any two versions. |
| D5 | **Rulings & Decision reuse** | Both Web UI and CLI agents (with existing authorization rules) may record/link decisions. Reuse existing `expnote research` `decision` capabilities (`decisions.sqlite`, `research`/`engineering` scopes, `layer`, `targets`) as the upstream Methodology stage before `Plan`. |

### Requirement Coverage Map (from [annotation-feedback.md](annotation-feedback.md))

- **User requirements**: `U1` (rendered annotation on text/table/formula), `U2` (auto user attribution without editing body), `U3` (threaded replies on same page), `U4` (open items & agent questions inbox), `U5` (gitless version history + diff), `U5a` (satisfied cleanly via D4: annotations remain exact on their archived version, never silently dropped or mis-anchored), `U6` (ruling via Decision link/promotion), `U7` (round approvals shown in UI), `U8`/`R2` (KaTeX + tables rendered in annotation view).
- **Agent requirements**: `A1`–`A2` (stable IDs, verbatim body/anchor, read-only `inbox` + persistent `ack` cursor), `A3` (CLI reply/status/decide), `A4` (verbatim text + `[[ANN-xxxx]]` ID expansion without manual copying), `A5` (`discuss approve`), `A6` (context-loss-safe reconstruction from SQLite), `A7` (first-class `agent_question` via `discuss ask`), `A8` (flock-safe concurrent `publish-report` + single-summary enforcement), `A9` (`--expected-version` stale-read rejection).
- **Structural & durability requirements**: `P1` (structured provenance per version), `S1` (settled conclusions represented as confirmed Decisions linked to docs/annotations), `R1` (round layout checks + auto-generated `annotation -> section` index), `F1`–`F2` (plain Markdown on disk + `ops/annotations.jsonl` deterministic export/restore + `check`/`doctor` integration).

---

## 2. Architecture & Filesystem Layout

### 2.1 On-Disk Paths

Inside an existing Research project (`ResolvedProject` from `expnote/research/registry.py`):

| Artifact | Location | Owner / Truth |
|---|---|---|
| Discussion Markdown files | `<material_dir>/<folders["discuss"]>/<round_id>/...` (default folder: `discussions/`, configurable via profile `folders.discuss`, overridable to vault/research following `storage_paths.py`) | Plain Markdown files (authored by agents/users via `expnote`) |
| Immutable version snapshots | `<project_state_dir>/revisions/<sha256>.md` (reusing `workflow.persist_revision()` & `workflow.revision_text()`) | Content-addressed immutable bytes |
| Annotation & discussion store | `<project_state_dir>/annotations.sqlite` | SQLite source of truth for rounds, versions, batches, annotations, replies, approvals, cursors, events |
| Derived JSONL backup export | `<material_dir>/ops/annotations.jsonl` | Derived deterministic export (mirrors `ops/decisions.jsonl` & `ops/todos.jsonl`) |
| Decisions (reused) | `<project_state_dir>/decisions.sqlite` + `<material_dir>/ops/decisions.jsonl` | Existing `DecisionStore` — NO schema rewrite required |

#### Round Folder Convention

```text
discussions/
└── 20261201_topic-I/          # round_id (slug)
    ├── summary.md                    # (or 03_summary.md) at most ONE active summary doc per round
    └── reports/                      # agent-written sub-reports
        ├── 01_literature-survey.md
        └── 02_derivation-check.md
```

Single standalone methodology documents (outside a multi-report round) are also supported by creating a round with `kind="note"` or placing a `doc_kind="note"` document in a round.

### 2.2 Module Map

**New Backend Modules (`expnote/research/`)**:
- `annotation_store.py` — SQLite schema, triggers, transactions, optimistic concurrency, cursor/batch/version/round/annotation CRUD (`annotations.sqlite`).
- `annotation_export.py` — Deterministic JSONL export/restore (`ops/annotations.jsonl`) with `EXPORT_DIVERGED` check (mirrors `decision_export.py` / `todo_export.py`).
- `discussions.py` — Domain logic & write planners for rounds, `import`, `export`, `publish-report`, `publish-summary`, defensive snapshotting, version diffing, `[[ANN-xxxx]]` reference resolution & auto-generated `annotation -> section` tables, `inbox`/`ack`/`reply`/`ask`/`status`/`decide`/`approve`.
- `discuss_cli.py` — Typer command group `discuss_app` (`expnote discuss ...`).

**Existing Backend Modules to Extend (Surgical Changes Only)**:
- `expnote/cli.py` — Mount `discuss_app` as `name="discuss"`, `rich_help_panel="Research layer (vault)"`.
- `expnote/research/newnote.py` & `expnote/research/storage_paths.py` — Add `"discuss": "discussions"` to `DEFAULT_FOLDERS` and resolve discussion document root safely.
- `expnote/research/render.py` — Add `data-tex` & `data-math-index` in `StashMath`; add optional annotatable block/cell metadata (`data-block-idx`, `data-section-path`, `data-table-idx`, `data-row`, `data-col`) and `[[ANN-xxxx]]` reference expansion.
- `expnote/research/web_routes.py` — Register `/api/research/projects/{project_id}/discussions/...` read/write endpoints using `ResearchService.authorize_write`.
- `expnote/research/checks.py`, `doctor.py`, `todos.py`, `guide` — Integrate discussion round checks, `EXPORT_DIVERGED` health checks for `ops/annotations.jsonl`, unanswered `agent_question` / open batch visibility in `next`, and `guide research --json` documentation.

**New & Extended Frontend Modules (`expnote/research/static/`)**:
- `discussions.js` — Discussions list, Round detail (reports, summary, approvals, linked decisions, open questions), Document detail with version switcher & original-annotation link.
- `annotator.js` — Rendered selection handler (text selection, table cell click, KaTeX formula click), compact annotation composer popover, Draft Queue bar & `"文档批注完成"` batch publisher, inline highlights, side thread panel, and `"关联/创建 Decision"` action.
- `diff-view.js` — Git-diff-style viewer (Unified / Split toggle) for comparing any two `doc_versions`.
- `research.js`, `pages.js`, `ui.js`, `research.css` — Register `Discussions` tab in `SECTIONS` (between `Overview` and `Decisions`) and add routes `#/p/<project>/discussions`, `#/p/<project>/discuss/<round>`, `#/p/<project>/discuss-doc/<doc_id>`.

---

## 3. Data Model & SQLite Schema (`annotations.sqlite`)

Store file: `project_state_dir(project_id) / "annotations.sqlite"`.
Connection settings: `BUSY_TIMEOUT_SECONDS = 15`, `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`.

### 3.1 Tables

```sql
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Keys: 'schema_version' = '1', 'export_sha256' = '<sha256>'

CREATE TABLE discussion_rounds (
    round_id TEXT PRIMARY KEY,              -- e.g. '20261201_topic-I'
    title TEXT NOT NULL,
    folder_rel TEXT NOT NULL UNIQUE,        -- relative to discussions root, e.g. '20261201_topic-I'
    status TEXT NOT NULL DEFAULT 'open'
        CHECK(status IN ('open', 'settled', 'archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE discussion_docs (
    doc_id TEXT PRIMARY KEY,                -- stable id, e.g. 'DOC-20261201-summary' or 'DOC-0001'
    round_id TEXT NOT NULL REFERENCES discussion_rounds(round_id),
    doc_kind TEXT NOT NULL CHECK(doc_kind IN ('summary', 'report', 'note')),
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    file_key TEXT NOT NULL UNIQUE,          -- storage_paths.file_key() relative path
    report_seq INTEGER,                     -- monotonic per-round sequence for doc_kind='report'
    current_version_seq INTEGER NOT NULL,
    current_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);

-- Enforces at most ONE summary document per round at the database level (A8 / R1):
CREATE UNIQUE INDEX idx_one_summary_per_round
    ON discussion_docs(round_id)
    WHERE doc_kind = 'summary';

CREATE UNIQUE INDEX idx_unique_report_seq
    ON discussion_docs(round_id, report_seq)
    WHERE doc_kind = 'report' AND report_seq IS NOT NULL;

CREATE TABLE doc_versions (
    doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    version_seq INTEGER NOT NULL,           -- 1, 2, 3, ...
    sha256 TEXT NOT NULL,                   -- points to revisions/<sha256>.md
    parent_sha256 TEXT,                     -- NULL for v1
    author_type TEXT NOT NULL CHECK(author_type IN ('user', 'agent', 'system')),
    author_model TEXT,                      -- e.g. 'gpt-6.1-sol', 'claude-sonnet-5-5'
    dispatcher TEXT,                        -- e.g. 'main-session', 'user'
    author_role TEXT,                       -- e.g. 'main', 'researcher', 'reviewer'
    source TEXT NOT NULL CHECK(source IN ('publish', 'import', 'external_snapshot', 'initial')),
    change_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (doc_id, version_seq)
);

CREATE INDEX idx_doc_versions_sha ON doc_versions(doc_id, sha256);

CREATE TABLE review_batches (
    batch_id TEXT PRIMARY KEY,              -- e.g. 'BAT-0001'
    doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    version_seq INTEGER NOT NULL,
    version_sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('draft', 'published')),
    author_id TEXT NOT NULL,
    summary_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    published_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (doc_id, version_seq) REFERENCES doc_versions(doc_id, version_seq)
);

CREATE TABLE annotations (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,                -- deterministic display id: 'ANN-0001'
    doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    version_seq INTEGER NOT NULL,
    version_sha256 TEXT NOT NULL,
    batch_id TEXT REFERENCES review_batches(batch_id),
    kind TEXT NOT NULL CHECK(kind IN ('comment', 'agent_question')),
    visibility TEXT NOT NULL CHECK(visibility IN ('draft', 'published')),
    status TEXT NOT NULL CHECK(status IN (
        'draft', 'open', 'needs_research', 'answered', 'settled', 'dismissed'
    )),
    anchor_json TEXT NOT NULL,              -- structured Anchor JSON (see §4.2)
    body TEXT NOT NULL,                     -- verbatim UTF-8 text (never normalized/stripped of quotes)
    author_type TEXT NOT NULL CHECK(author_type IN ('user', 'agent')),
    author_id TEXT NOT NULL,
    author_model TEXT,
    decision_scope TEXT CHECK(decision_scope IS NULL OR decision_scope IN ('research', 'engineering')),
    decision_number INTEGER,                -- links to decisions.sqlite row number (D5)
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    published_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (doc_id, version_seq) REFERENCES doc_versions(doc_id, version_seq)
);

CREATE INDEX idx_annotations_doc_ver ON annotations(doc_id, version_seq, visibility, status);
CREATE INDEX idx_annotations_batch ON annotations(batch_id);

CREATE TABLE annotation_replies (
    reply_id INTEGER PRIMARY KEY AUTOINCREMENT,
    annotation_id TEXT NOT NULL REFERENCES annotations(id),
    body TEXT NOT NULL,                     -- verbatim UTF-8 text, always immutable
    author_type TEXT NOT NULL CHECK(author_type IN ('user', 'agent')),
    author_id TEXT NOT NULL,
    author_model TEXT,
    target_version_sha256 TEXT NOT NULL,    -- doc version checked at reply time (A9)
    created_at TEXT NOT NULL
);

CREATE INDEX idx_replies_ann ON annotation_replies(annotation_id, reply_id);

CREATE TABLE round_approvals (
    approval_id INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id TEXT NOT NULL REFERENCES discussion_rounds(round_id),
    summary TEXT NOT NULL,
    annotation_ids_json TEXT NOT NULL,      -- sorted JSON array of ANN-* IDs
    approved_by TEXT NOT NULL CHECK(approved_by IN ('user', 'agent-for-user')),
    authorization TEXT,                     -- required when approved_by='agent-for-user'
    created_at TEXT NOT NULL
);

CREATE TABLE reader_cursors (
    reader_id TEXT NOT NULL,                -- agent/session identity
    annotation_id TEXT NOT NULL REFERENCES annotations(id),
    acked_version INTEGER NOT NULL,         -- annotation.version at ack time
    acked_reply_id INTEGER NOT NULL DEFAULT 0, -- max reply_id seen at ack time
    acked_at TEXT NOT NULL,
    PRIMARY KEY (reader_id, annotation_id)
);

CREATE TABLE annotation_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,              -- 'round'|'doc'|'version'|'batch'|'annotation'|'reply'|'approval'
    entity_id TEXT NOT NULL,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    before TEXT,
    after TEXT
);
```

### 3.2 Mandatory SQLite Triggers

```sql
-- 1. Once an annotation is published, its body, anchor, doc/version binding, and kind are IMMUTABLE.
--    Draft annotations MAY be edited or deleted freely before batch publication.
CREATE TRIGGER annotations_published_immutable
BEFORE UPDATE OF id, doc_id, version_seq, version_sha256, kind, anchor_json, body, author_type, author_id, author_model, created_at
ON annotations
WHEN OLD.visibility = 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation text and anchor are immutable');
END;

-- 2. Published annotations cannot revert to draft and cannot be deleted.
CREATE TRIGGER annotations_no_unpublish
BEFORE UPDATE OF visibility ON annotations
WHEN OLD.visibility = 'published' AND NEW.visibility != 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation cannot revert to draft');
END;

CREATE TRIGGER annotations_no_delete_published
BEFORE DELETE ON annotations
WHEN OLD.visibility = 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation cannot be deleted');
END;

-- 3. Replies are strictly append-only (immutable once created).
CREATE TRIGGER replies_immutable
BEFORE UPDATE ON annotation_replies
BEGIN
    SELECT RAISE(ABORT, 'annotation replies are immutable');
END;

-- 4. Document versions are strictly immutable once recorded.
CREATE TRIGGER doc_versions_immutable
BEFORE UPDATE ON doc_versions
BEGIN
    SELECT RAISE(ABORT, 'doc_versions are immutable');
END;

-- 5. Status flow validation.
CREATE TRIGGER annotations_status_flow
BEFORE UPDATE OF status ON annotations
WHEN NOT (
    OLD.status = NEW.status
    OR (OLD.status = 'draft' AND NEW.status = 'open')
    OR (OLD.status IN ('open', 'needs_research', 'answered')
        AND NEW.status IN ('open', 'needs_research', 'answered', 'settled', 'dismissed'))
    OR (OLD.status IN ('settled', 'dismissed') AND NEW.status = 'open')
)
BEGIN
    SELECT RAISE(ABORT, 'illegal annotation status transition');
END;
```

### 3.3 Deterministic Export (`ops/annotations.jsonl`)

Mirror `expnote/research/decision_export.py` and `todo_export.py`:
- After every committed mutation to `annotations.sqlite`, write `<material_dir>/ops/annotations.jsonl` (only if bytes changed) and update `meta['export_sha256']`.
- Export includes **published** state and metadata (drafts may be excluded or explicitly tagged `visibility: "draft"` — **rule**: exclude transient `draft` batches/annotations from `ops/annotations.jsonl` so unpublished UI typing does not churn the vault export, and emit deterministic sorted records: rounds → docs → versions → published batches → published annotations → replies → approvals → events).
- If existing `ops/annotations.jsonl` has a SHA-256 different from `meta['export_sha256']`, refuse overwrite with `EXPORT_DIVERGED` unless `--force` is passed; `expnote doctor` reports it with exact repair command.
- Note on non-atomicity (verified invariant): SQLite commit precedes JSONL file write. If the file write fails, keep the committed SQLite state, emit a warning in the command envelope, and let `doctor` / `discuss export-store` repair it.

---

## 4. Versioning, Rewrite Archival & Anchor Contract

### 4.1 Rewrite & Snapshot Lifecycle (Decision D4)

Every tracked discussion document maintains an immutable version chain `v1 → v2 → ... → v(k)`.

1. **Snapshot storage**: Always call `workflow.persist_revision(project_id, raw_bytes)` to store byte-exact copies in `<project_state_dir>/revisions/<sha256>.md`. Never store only hashes without bytes.
2. **External edit detection (Decision D3)**:
   - Before opening annotations, publishing a review batch, or rewriting a document, compute the current on-disk `sha256`.
   - If the on-disk `sha256` differs from `discussion_docs.current_sha256`, automatically persist the new bytes as `v(k+1)` with `source="external_snapshot"`, preserving `v(k)` and its annotations untouched.
3. **Document rewrite (`publish-summary` / `publish-report` updating an existing `doc_id`)**:
   - Step 1: Acquire vault/project `flock` via `writeback.py`.
   - Step 2: Verify `v(k)` exists in `revisions/<old_sha>.md` (backfill if missing).
   - Step 3: If the caller supplied `--expected-version <sha>` and it does not match `current_sha256`, abort with `CONFLICT` (`exit_code=5`).
   - Step 4: Write new Markdown bytes atomically to disk via `writeback.py` and persist `new_sha` via `persist_revision()`.
   - Step 5: Insert `doc_versions(doc_id, k+1, new_sha, parent_sha256=old_sha, ...)` and update `discussion_docs.current_version_seq = k+1`, `current_sha256 = new_sha`.
   - Step 6: **Leave all annotations on `v(k)` bound strictly to `version_seq = k`**. Do NOT copy, delete, or re-anchor them onto `v(k+1)`.
   - Step 7: Any unpublished `draft` batch on `v(k)` remains on `v(k)` (never silently attached to `v(k+1)`).
4. **Viewing & Diffing**:
   - Opening a document defaults to `current_version_seq` (`v(k+1)`), which has **0 annotations** right after rewrite.
   - The document header displays:
     - Current version & structured Provenance (`v2 · gpt-6.1-sol · 2026-12-02 10:30`);
     - Direct link banner when previous versions have annotations: e.g., `查看上一版 v1（含 6 条原批注，2 条未闭环）`;
     - Version dropdown (`v1`, `v2`, ...) to open any archived version in read-only mode with its original annotations rendered in-place;
     - `对比版本 (Diff)` button opening git-diff-style comparison between any `from_version` and `to_version` (default `v(k-1) → v(k)`), computed via Python `difflib.unified_diff` + structured hunk/line pairs for Unified & Split views.

### 4.2 Anchor JSON Schema & Rendering Metadata (`render.py`)

Because annotations are always rendered against the exact `version_sha256` snapshot they were created on, anchoring is **exact and deterministic** on that snapshot:

```json
{
  "targetKind": "text | table_cell | formula | block",
  "sectionPath": ["2. Method", "2.1 Sampling plan"],
  "blockIndex": 14,
  "exact": "verbatim selected text or raw TeX",
  "prefix": "up to 40 chars before exact",
  "suffix": "up to 40 chars after exact",
  "startOffset": 18,
  "endOffset": 74,
  "table": { "tableIndex": 0, "row": 2, "col": 1 },
  "formula": { "mathIndex": 3, "display": true, "tex": "\\alpha^2 + \\beta = ..." }
}
```

**Mandatory `expnote/research/render.py` Additions**:
1. In `StashMath._swap` (`render.py:431`):
   Emit `data-tex="{html.escape(tex, quote=True)}"` and sequential `data-math-index="{idx}"` on every `<span class="math" data-display="0|1">`.
   - **Rule**: Frontend `annotator.js` MUST read `el.dataset.tex` when annotating a formula (NEVER `el.textContent`, because KaTeX produces duplicate HTML + MathML nodes).
2. Add an `AnnotateMetadata(Treeprocessor)` (enabled when rendering discussion documents and their archived revisions):
   - Walks top-level blocks (`p`, `li`, `blockquote`, `pre`, `h1`–`h6`, `table`) and assigns deterministic `data-block-idx="0,1,2,..."` and `data-section-path="..."` (JSON or `>`-joined heading stack).
   - For `<table>`, assigns `data-table-idx`, and on every `<th>`/`<td>` assigns `data-row` and `data-col`.
3. **`[[ANN-xxxx]]` Reference Rendering & Auto-Mapping (A4 / R1)**:
   - When rendering a discussion document, resolve `[[ANN-0001]]` tokens against `annotations.sqlite`:
     - Render an inline reference pill / expandable card showing the annotation's **verbatim `body`**, **verbatim `anchor.exact`**, current `status`, linked `Decision` badge (if any), and a click-through link directly to the archived document version (`#/p/<proj>/discuss-doc/<doc_id>?v=<version_seq>&ann=ANN-0001`).
   - Automatically compute the document's `annotationReferences` map (`[{annotationId, sectionPath, headingId, status}]`) on read/publish so Summary pages display an auto-generated **"批注 → 回答章节" (Annotation Index)** without manual table maintenance.

---

## 5. Reuse of Existing `DecisionStore` (Decision D5)

Methodology discussions directly feed `decisions.sqlite` (`expnote/research/decision_store.py`) without altering its immutability triggers or status state machine (`proposed → confirmed|rejected`, `confirmed → superseded`).

### 5.1 Integration Contract

1. **Promoting an Annotation / Conclusion to a Decision**:
   - Creates a row in `decisions.sqlite` (default `scope="research"`, optional `scope="engineering"`) with:
     - `layer = "methodology"` (overridable);
     - `targets = [doc_id, annotation_id]` (e.g. `["DOC-0003", "ANN-0004"]`);
     - `source = "gui"` (from Web UI) or `"cli"` (from Agent CLI).
   - **Web UI path**: User clicks **"转为 Decision"** on an annotation/thread → opens pre-filled Decision modal (title, decided, reason, scope, option to create as `confirmed` directly as `confirmed_by="user"` or `proposed`).
   - **CLI Agent path**: Agent runs `expnote discuss decide <ANN-id> ...` (or existing `expnote decision new` + `discuss link-decision`):
     - Without `--confirm`: creates a `proposed` decision (user can approve in Web UI or via `expnote decision set`).
     - With `--confirm --authorized-by "<user statement / quote>"`: reuses the exact existing `agent-for-user` confirmation rules from `expnote/research/writes.py`, recording `confirmed_by="agent-for-user"` and `authorization`.
2. **Back-linking**:
   - Sets `annotations.decision_scope` and `annotations.decision_number` on the linked annotation.
   - When the linked Decision is `confirmed`, optionally sets `annotations.status = 'settled'` (default `true` on `decide --confirm`, explicit in dry-run preview).
3. **Downstream Plan Handoff**:
   - Because decisions live in standard `decisions.sqlite`, creating a downstream `PLAN` (`expnote new plan` / `plan submit`) can immediately cite these `D-xxx` methodology decisions with zero translation layer.

---

## 6. CLI Specification (`expnote discuss ...`)

Mounted in `expnote/cli.py` alongside `plan`, `decision`, `exec`, `ev`, `res`, `deviation`, `todo`:
```python
app.add_typer(discuss_app, name="discuss", rich_help_panel="Research layer (vault)")
```

All commands accept `--project <id>` and `--json`. All mutating commands default to dry-run (exit code `4` when changes are pending) and require `--apply`.

### 6.1 Round & Document Management + Import / Export

| Command | Mutating? | Purpose & Key Flags |
|---|---|---|
| `expnote discuss round new <round_id> --title "..."` | Yes (`--apply`) | Create a new discussion round folder (`discussions/<round_id>/` + `reports/`) and DB record. |
| `expnote discuss round list [--status open\|settled\|archived]` | No | List rounds with doc counts, open annotation counts, unanswered agent questions, and linked decisions. |
| `expnote discuss round show <round_id>` | No | Show round details: reports, summary, approvals, open items, linked decisions. |
| `expnote discuss import --round <round_id> --source <path> [--kind report\|summary\|note] [--slug <name>] [--title "..."] [--model <m>] [--dispatcher <d>] [--role <r>]` | Yes (`--apply`) | Import an existing external Markdown file (or directory of `.md` files, mapping `reports/*.md` → `report` and top-level summary → `summary`) into the Research project. Copies bytes into `discussions/<round_id>/`, persists `v1` snapshots, records structured Provenance, never modifies source files. |
| `expnote discuss export --round <round_id> --dest <dir> [--include-annotations] [--include-revisions] [--force]` | Yes (`--apply`) | **One-click export** to an external directory. Exports clean plain Markdown (`summary.md`, `reports/*.md`); optionally writes `_annotations/<doc_id>_v<n>.md` (human-readable export) + `_annotations/annotations.jsonl` and `_revisions/`. Refuses overwriting unexpectedly modified external files unless `--force`. |
| `expnote discuss publish-report --round <round_id> --slug <name> --file <path\|-> --title "..." --model <m> --dispatcher <d> [--role <r>] [--doc-id <id>] [--expected-version <sha>] [--note "..."]` | Yes (`--apply`) | Flock-safe report publishing into `reports/`. New report auto-assigns monotonic `report_seq` (`01_<slug>.md`, `02_<slug>.md`...) and refuses duplicate slug/id overwrite (A8). Updating existing `--doc-id` requires `--expected-version` (optional if first write), auto-archives old version & its annotations (D4). |
| `expnote discuss publish-summary --round <round_id> --file <path\|-> --title "..." --model <m> --dispatcher <d> [--expected-version <sha>] [--note "..."]` | Yes (`--apply`) | Enforces single summary per round. On rewrite, auto-archives previous version + its annotations (D4), validates all `[[ANN-xxxx]]` references exist, returns auto-computed `annotation -> section` map. |
| `expnote discuss versions <doc_id>` | No | List immutable version history (`v1, v2, ...`) with `sha256`, provenance, timestamp, and per-version annotation counts. |
| `expnote discuss diff <doc_id> [--from <v_a>] [--to <v_b>]` | No | Output deterministic unified diff between two versions (defaults to `v(current-1)` vs `v(current)`). |

### 6.2 Agent Annotation & Feedback Consumption

| Command | Mutating? | Purpose & Key Flags |
|---|---|---|
| `expnote discuss inbox --reader <reader_id> [--round <id>] [--doc <id>] [--all] [--since <iso>] [--status <s,...>]` | **NO (Strictly Read-Only)** | Returns published annotations not yet `ack`-ed by `<reader_id>` (including annotations with new replies since `acked_reply_id`, newly answered `agent_question` items, and linked Decision summaries). **Never mutates cursors.** Output contains verbatim `body`, `anchor`, `doc_id`, `version_seq`, `version_sha256`, `replies`, `status`, `decision`. |
| `expnote discuss ack --reader <reader_id> --ids <ANN-1,ANN-2>` | Yes (`--apply`) | Explicitly advances `reader_cursors` for `<reader_id>` to each annotation's current `(version, max_reply_id)`. |
| `expnote discuss reply <ann_id> --expected-version <sha> --body-file <path\|-> [--status open\|needs_research\|answered\|dismissed] --model <m> [--author-id <id>]` | Yes (`--apply`) | Appends an immutable reply to `<ann_id>`. Verifies `--expected-version` matches the annotation's `version_sha256` (or current doc version when `--require-current` is set) and checks optimistic annotation version (A9). |
| `expnote discuss ask --doc <doc_id> --expected-version <sha> --body-file <path\|-> --anchor-exact "..." [--section "..."] [--target-kind text\|table_cell\|formula\|block] --model <m>` | Yes (`--apply`) | Posts a first-class `agent_question` (`visibility="published"`, `status="open"`) bound to the current document version; surfaces immediately in Web UI & `next`. |
| `expnote discuss status <ann_id> --set <open\|needs_research\|answered\|settled\|dismissed> [--expected-ann-version <n>]` | Yes (`--apply`) | Moves annotation status with optimistic version check. |
| `expnote discuss decide <ann_id> --title "..." --decided "..." [--reason "..."] [--scope research\|engineering] [--layer methodology] [--confirm --authorized-by "..."]` | Yes (`--apply`) | Creates & links a Decision in `decisions.sqlite` (D5). Without `--confirm`, creates `proposed`; with `--confirm`, requires `--authorized-by` (reusing existing `agent-for-user` rules). |
| `expnote discuss link-decision <ann_id> --decision <number> [--scope research\|engineering] [--settle]` | Yes (`--apply`) | Links an existing Decision in `decisions.sqlite` to `<ann_id>`. |
| `expnote discuss approve --round <round_id> --summary "..." --annotations <ANN-1,ANN-2> [--approved-by user\|agent-for-user] [--authorized-by "..."]` | Yes (`--apply`) | Records user approval of the agent's interpretation / research plan for the round (U7, A5). |
| `expnote discuss export-store [--force]` / `restore-store` | Yes (`--apply`) | Manually export or restore `annotations.sqlite` ↔ `ops/annotations.jsonl`. |

### 6.3 Integration with Existing Research Commands

- `expnote check`: Add checks for discussion rounds (`DISCUSS_MISSING_SUMMARY`, `DISCUSS_DUPLICATE_SUMMARY`, `DISCUSS_ORPHAN_FILE`, `DISCUSS_BROKEN_ANN_REF`, `DISCUSS_MISSING_REVISION`, `DISCUSS_EXPORT_DIVERGED`).
- `expnote doctor`: Verify `annotations.sqlite` ↔ `ops/annotations.jsonl` export health and snapshot integrity in `revisions/`.
- `expnote next`: Surface:
  - For `user`: unanswered `agent_question` annotations & unreviewed new summaries;
  - For `agent`: published `open` / `needs_research` annotations awaiting reply.
- `expnote guide research --json`: Document the `discuss` workflow and command contracts so agents discover it automatically.

---

## 7. Web API & Research Frontend Specification

### 7.1 HTTP API Routes (`expnote/research/web_routes.py`)

Base prefix: `/api/research/projects/{project_id}/discussions`.
All `POST`/`PATCH`/`DELETE` routes MUST call `service.authorize_write(request)` (`X-Expnote-Token` + loopback Host/Origin).

**Read Endpoints**:
- `GET .../discussions` — List rounds (with open annotation counts, draft counts, unanswered questions, latest summary version).
- `GET .../discussions/rounds/{round_id}` — Round detail: summary doc, reports list, approvals, linked decisions, aggregated open annotations & `agent_question` items.
- `GET .../discussions/docs/{doc_id}?version=<seq>` — Rendered document HTML (with `data-tex`, `data-block-idx`, `data-table-idx/row/col`, `[[ANN-xxxx]]` resolved), structured provenance, version list (`versions`), `previousVersionBanner` (`{versionSeq, sha256, annotationCount, openCount}`), auto-generated `annotationIndex` (`annotation -> section`), and annotations + replies bound to the requested `version` (default: `current_version_seq`; draft batch included only on `current_version_seq`).
- `GET .../discussions/docs/{doc_id}/diff?from=<seq_a>&to=<seq_b>` — Returns structured unified/split diff hunks + version metadata + per-version annotation counts.

**Write Endpoints (GUI-authenticated)**:
- `POST .../discussions/docs/{doc_id}/drafts` — Create a draft annotation (`visibility="draft"`, `status="draft"`) on current version (creates/reuses active draft `review_batch` for `(doc_id, current_version_seq)`). Fails with `CONFLICT` if `expectedSha256` != current version.
- `PATCH .../discussions/annotations/{ann_id}` — Edit `body` or `anchor` of a `draft` annotation (rejected by DB trigger if already `published`).
- `DELETE .../discussions/annotations/{ann_id}` — Delete a `draft` annotation (rejected by DB trigger if already `published`).
- `POST .../discussions/batches/{batch_id}/publish` — **"文档批注完成"**: Atomically transitions all draft annotations in `batch_id` from `(draft, draft)` → `(published, open)`, sets `published_at`, locks text via trigger, writes audit event, updates `ops/annotations.jsonl`.
- `POST .../discussions/annotations/{ann_id}/reply` — User posts follow-up reply (or answers an `agent_question`) on a published annotation; optionally updates status.
- `POST .../discussions/annotations/{ann_id}/status` — Update status (`open` / `needs_research` / `answered` / `settled` / `dismissed`) with `expectedVersion`.
- `POST .../discussions/annotations/{ann_id}/decide` — Create & confirm (or propose) a Decision in `decisions.sqlite` (`confirmed_by="user"`, `source="gui"`) and link it to `ann_id`.
- `POST .../discussions/rounds/{round_id}/approve` — Record a user round approval (`approved_by="user"`).

### 7.2 Research Web UI UX (`expnote/research/static/`)

1. **Top Navigation (`research.js:183`)**:
   Insert `Discussions` in `SECTIONS` right after `Overview`:
   `Overview | Discussions | Decisions | Evidence | TODOs | Search | Health`.
2. **Round View (`#/p/<project>/discuss/<round_id>`)**:
   - Header: Round title, status, quick copy of CLI import/export commands, linked Methodology Decisions list, Round Approvals timeline.
   - Top alert strip (if any): **Agent 待你回答的问题 (`agent_question`, `status=open`)** with direct jump to document anchor.
   - Main tabs/list: **Active Summary** (prominent) + **Reports (`reports/`)** with per-file model/dispatcher provenance badges & version badge.
3. **Document & Annotation View (`#/p/<project>/discuss-doc/<doc_id>[?v=<seq>&ann=<id>]`)**:
   - **Version & History Bar** (always visible at top):
     - Version selector (`v2 (当前)` / `v1 (历史只读)`), Provenance pill (`model · dispatcher · timestamp`).
     - When viewing a newly rewritten version (`v(k+1)`), show an explicit callout link whenever `v(k)` has annotations:
       **`已归档上一版 v1（含 N 条批注）→ [查看原文档与原批注]  [对比 v1 ↔ v2 Diff]`**.
     - When viewing an archived version (`v < current`), show a clear read-only archive banner (`正在浏览历史版本 v1 的只读快照及原批注 · [返回最新版 v2] · [与最新版对比]`).
   - **Draft Batch Bar** (visible on current version when ≥1 draft exists, mirroring t3code's review queue):
     - Shows `草稿中：N 条批注` + expandable preview list + primary button **`文档批注完成（发布给 Agent）`**.
   - **Selection & Target Capture (`annotator.js`) — T3 Code-Inspired Interaction Mechanics** (enabled on current version, referencing `reference/t3code` verified patterns):
     - **Unified Canonical Text Stream (`readDocumentText(root)`)**: Capture and Range restoration MUST share one canonical text-stream builder (`text + chunks[{node, start, end}]`), excluding hidden/`aria-hidden`/controls/`script`/`style`/`svg`/`user-select:none` nodes. Use real first/last selected text nodes (so triple-clicking a paragraph whose Range ends at offset 0 of the next block still captures cleanly).
     - **KaTeX Formulas as Atomic Units**: `render.py` emits `data-tex` & `data-math-index` on `.math[data-display]`, and `math.js` preserves `el.dataset.tex` before `katex.render()`. `readDocumentText(root)` reads `el.dataset.tex` as a single atomic chunk instead of traversing KaTeX's duplicate HTML+MathML children; if either selection endpoint enters a `.math` element, expand the Range to the entire `.math` wrapper. Hovering/clicking a `.math` element also offers a quick `"批注公式"` trigger (`targetKind="formula"`).
     - **Tables & Cross-Cell Selections**: `td`/`th`/`tr` emit stable boundaries; clicking a cell corner affordance (or selecting inside/across cells) captures `targetKind="table_cell"` with `tableIndex/row/col` when single-cell, or a unified cross-cell text selection without mutating table DOM. **NEVER call `range.surroundContents()`** (which breaks cross-element/table/code/math DOM).
     - **Selection Event State Machine & Floating Positioning**:
       - Track `pointerdown` / `pointerup` / `mouseup` / `selectionchange` / `scroll` / `resize` / `Esc` (not a naive `mouseup` handler): hide floating toolbar while dragging or scrolling, show immediately on double/triple-click without placing the button under the cursor, and **call `e.preventDefault()` on `pointerdown` of the floating `"批注"` button** so native selection is not lost before capture.
       - Compute anchor rects from actual Text fragment rects intersected with both viewport and scrollable overflow ancestors (horizontally scrollable tables/code blocks). Render the floating `"批注"` button and comment popover in a `position: fixed` container attached to `document.body`, measure actual dimensions, clamp inside viewport with 8px margin, and flip above if space below is insufficient.
     - **Non-Invasive Persistent Highlights via CSS Custom Highlight API (`CSS.highlights`)**:
       - Register distinct highlights without injecting `<span>` wrappers into the document DOM:
         - `::highlight(expnote-ann-active)`: keeps the active selected Range visibly highlighted even after focus moves into the comment textarea;
         - `::highlight(expnote-ann-draft)`: subtle persistent highlight for all saved drafts on the current version;
         - `::highlight(expnote-ann-published)`: clean highlight for published annotations (on current or archived version);
         - `::highlight(expnote-ann-pulse)`: transient scroll-and-pulse highlight when clicking an annotation card to jump to its source text (respects `prefers-reduced-motion`, falls back gracefully if `CSS.highlights` is unavailable).
     - **IME-Safe Keyboard Shortcuts & Clean Batch Semantics**:
       - Guard ALL shortcut handlers against IME composition (`e.isComposing || e.keyCode === 229`) for Chinese/CJK input!
       - Inside the annotation popover:
         - `Enter` (without Shift) → **Save draft** (`保存草稿`, adds item to draft list and returns user to reading flow);
         - `Shift+Enter` → insert newline;
         - `Cmd/Ctrl+Enter` → **Save draft** (NEVER silently submits the whole document batch!);
         - `Esc` → cancel current unsaved edit without touching previously saved drafts.
       - Draft list in sidebar/bar shows index, verbatim quote excerpt, comment text, Edit / Delete / Locate (scroll + pulse) actions, and an unmistakable primary CTA **`文档批注完成（发布 N 条批注）`** so saving one draft is never confused with completing the document review.
   - **Side Thread Drawer**:
     - Clicking any highlighted anchor (or annotation card) opens the right-hand thread panel (coexisting cleanly with `image-viewer.js` layout):
       - Verbatim anchor quote (rendered with KaTeX if formula);
       - Author/time badge + status selector + linked `D-xxx` Decision chip (or `"转为 Decision"` button);
       - Full chronological reply thread + reply composer (supports answering `agent_question` directly).
   - **Diff Modal / View (`diff-view.js`)**:
     - Select any `from` and `to` version; toggle **Unified** / **Side-by-Side (Split)**; color-coded additions/deletions; quick buttons to open either version's rendered view with its annotations.

---

## 8. Phased Implementation Plan & Verification Matrix

Each phase MUST be delivered with focused tests first (per `AGENTS.md`), passing both:
```bash
PYTHONPATH=. PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest -q
RUFF_CACHE_DIR=/tmp/expnote-ruff-cache ruff check .
```

### Phase 1 — Core Store, Versioning, Import/Export & Agent CLI
- **Deliverables**:
  - `expnote/research/annotation_store.py` (schema, triggers, optimistic locks, batch publish, cursors, events).
  - `expnote/research/annotation_export.py` (`ops/annotations.jsonl` deterministic export/restore + `EXPORT_DIVERGED`).
  - `expnote/research/storage_paths.py` & `newnote.py` (`discuss` folder support).
  - `expnote/research/discussions.py` (round/doc management, `import`, `export`, `publish-report`, `publish-summary`, defensive external snapshot, version diff, `inbox`/`ack`/`reply`/`ask`/`status`/`decide`/`link-decision`/`approve`, `[[ANN-xxxx]]` parser & auto annotation-to-section mapper).
  - `expnote/research/discuss_cli.py` + registration in `expnote/cli.py`.
  - Integration into `checks.py`, `doctor.py`, `todos.py` (`next`), and `guide`.
- **Required Tests (`tests/research/test_discussions.py`, `test_annotation_store.py`)**:
  1. Trigger enforcement: draft edit/delete succeeds; post-publish body/anchor edit & delete abort; reply edit aborts; illegal status transition aborts.
  2. Rewrite archival (D4): rewriting `v1 → v2` preserves `v1` bytes in `revisions/<sha>.md` and keeps `v1` annotations on `v1`; `v2` starts with 0 annotations; `discuss diff` returns expected unified diff.
  3. Concurrent report writes (A8): two `publish-report` calls allocate distinct `report_seq` without clobbering; duplicate `--doc-id` / stale `--expected-version` fails with `CONFLICT`.
  4. Single summary rule (R1): second summary creation is refused; rewriting existing summary updates version chain.
  5. Read-only `inbox` + explicit `ack` (A1/A2/A6): calling `inbox` twice returns identical items; `ack` advances only that `reader_id`; a new user reply re-surfaces the annotation in `inbox`; draft annotations NEVER appear in `inbox`.
  6. Verbatim round-trip (A4): straight/curly quotes, `$$...$$`, and `|` survive SQLite + JSONL export/restore + `--json` byte-for-byte.
  7. Decision reuse (D5): `discuss decide` creates `proposed` without `--confirm`, creates `confirmed` (`agent-for-user`) with `--confirm --authorized-by`, writes `decisions.sqlite` + `ops/decisions.jsonl`, and links back to the annotation.
  8. External `import` & one-click `export` (D1): importing a multi-file folder creates round + reports + summary + `v1` snapshots; exporting reproduces clean Markdown and optional annotation artifacts without touching unrelated files.
  9. Dry-run exit code `4` on all mutating CLI commands; `EXPORT_DIVERGED` detection and `--force` / `restore-store` recovery.

### Phase 2 — Web API, Rendering Metadata & Interactive Batch Annotation UI
- **Deliverables**:
  - `expnote/research/render.py` (`data-tex`, `data-math-index`, `AnnotateMetadata` block/table attributes, `[[ANN-xxxx]]` resolution).
  - `expnote/research/web_routes.py` (all `/discussions/...` endpoints + `authorize_write` checks).
  - `expnote/research/static/discussions.js`, `annotator.js`, `diff-view.js`, updates to `research.js`, `pages.js`, `ui.js`, `research.css`.
- **Required Tests (`tests/research/test_discuss_web.py` + Node DOM shim tests)**:
  1. Security: all GUI write endpoints reject missing/bad `X-Expnote-Token` and non-loopback `Host`/`Origin`.
  2. Render contract: paragraphs, tables (`<td>`/`<th>` with `data-row`/`data-col`), and `$...$`/`$$...$$` (`data-tex` intact) emit deterministic attributes; `[[ANN-xxxx]]` expands verbatim with link to archived version.
  3. End-to-end batch review flow: create 3 drafts (text, table cell, formula) → reload verifies persistence & `inbox` still empty → publish batch → all 3 turn `open` and appear in `inbox` → reply via CLI → visible in UI thread.
  4. Rewrite & diff UI flow: publish `v2` via CLI → `GET doc` returns clean `v2` (0 annotations) + `previousVersionBanner` pointing to `v1` (3 annotations) → `GET doc?version=1` returns `v1` + 3 annotations → `GET diff?from=1&to=2` returns structured hunks.
  5. GUI `"转为 Decision"` writes `decisions.sqlite` with `confirmed_by="user"`, `source="gui"`, links back to the annotation, and updates `ops/decisions.jsonl`.

### Phase 3 — Polish & Workflow Tightening (Optional Follow-Up)
- Keyboard shortcuts in `discussions.js` / `annotator.js` (matching `research.js` `KEYS` help modal).
- Summary auto-index widget ("批注 → 回答章节" jump table) & quick filters by batch/status/decision.
- Optional export templates for syncing straight into external Git research repos.
