"""`expnote guide methodology`: the built-in agent guide for the methodology
and discussion commands (the same command surface as `expnote discuss`).

The guide is data plus a plain rendering, in the style of `guide.py`
(`expnote guide research`). It is deliberately self-contained: an agent
that can run only `expnote guide methodology [--json]` can learn the
adoption boundary, the `respond` and `load` file schemas, the user-words
contract, the link and source rules, and the one-command annotated
document workflow from it alone.
"""

from __future__ import annotations

from expnote.research.annotation_store import LINK_RULES
from expnote.research.envelope import CommandResult, run_command
from expnote.research.methodology_adopt import (
    RETIRED_COMMANDS,
    RETIRED_RESPOND_KEYS,
)

RESPOND_EXAMPLE_ADOPTED = """\
records:
  - decision:
      title: "Calibration cadence"
      question: "How often are the widgets calibrated?"
      options:
        - {label: a, text: "Calibrate daily"}
        - {label: b, text: "Calibrate weekly"}
      recommend: a
      doc: DOC-0001
      section: "1. Setup"
      doc_version: 1
    key: cadence
  - finding:
      statement: "Daily calibration drifts least on the bench."
      grade: toy
      sources:
        - {kind: document, target: DOC-0001, version: 1}
      supports: "@cadence"
links:
  - {src: "@cadence", rel: depends-on, dst: RUL-0001}
answers:
  - decision: DSN-0001
    option: a
    quote: "Daily."
deliver:
  - batch: BAT-0001
    records: ["@cadence"]
    note: "Done."
brief:
  model: model-x
  body: "One short paragraph on what this turn found."
cursor: 3
"""

RESPOND_EXAMPLE_LEGACY = """\
# Legacy (unadopted projects only): these top-level keys are retired once
# a project is adopted (exit 2, USAGE_RETIRED_KEY). Use records, links,
# answers and deliver instead -- see expnote guide methodology.
replies:
  - {to: ANN-0001, body: "Placeholder reply."}
relayed:
  - {quote: "The user's words, verbatim."}
rulings:
  - {title: "Placeholder ruling", decided: "Placeholder text."}
decisions:
  - {question: "Placeholder question?"}
round: {close: true, quote: "Close it."}
"""

LOAD_EXAMPLE = """\
rulings:
  - key: r1
    set: subject
    title: "Placeholder ruling"
    text: "Placeholder ruling text."
decisions:
  - key: d1
    title: "Placeholder decision"
    question: "Which cadence?"
    options:
      - {label: a, text: "Calibrate daily"}
      - {label: b, text: "Calibrate weekly"}
questions:
  - key: q1
    text: "Is the bench level?"
risks:
  - key: k1
    statement: "Placeholder risk."
    fallback: "Placeholder fallback."
agreements:
  - text: "Placeholder working agreement."
glossary:
  - term: "widget"
    definition: "The unit under calibration."
links:
  - {src: "@d1", rel: depends-on, dst: "@r1"}
"""

SOURCE_KINDS = [
    {
        "kind": "plan-material",
        "target": "a plan, evidence, result or analysis page id",
        "required": ["kind", "target", "plan_part"],
        "forbidden": ["version", "version_seq", "title", "citation", "library"],
        "notes": "plan_part is one of plan, evidence, result, analysis; "
        "expnote reads the target itself.",
    },
    {
        "kind": "document",
        "target": "a document id (DOC-...)",
        "required": ["kind", "target", "version_seq"],
        "forbidden": ["plan_part", "planPart", "title", "citation", "library"],
        "notes": "version (or version_seq) cites one version; anchor is an "
        "optional section anchor.",
    },
    {
        "kind": "markdown",
        "target": "an absolute path to a .md file",
        "required": ["kind", "target"],
        "forbidden": [
            "plan_part",
            "planPart",
            "version",
            "version_seq",
            "title",
            "citation",
            "library",
        ],
        "notes": "expnote reads the file for its title and sha256.",
    },
    {
        "kind": "zotero",
        "target": "an 8-character Zotero item key (capitals or digits)",
        "required": ["kind", "target", "title", "citation"],
        "optional": ["library"],
        "forbidden": ["plan_part", "planPart", "version", "version_seq"],
        "notes": "library is '' (personal) or group:<id>; Zotero is never contacted.",
    },
    {
        "kind": "obsidian",
        "target": "a vault-relative path to a .md note",
        "required": ["kind", "target"],
        "forbidden": [
            "plan_part",
            "planPart",
            "version",
            "version_seq",
            "title",
            "citation",
            "library",
        ],
        "notes": "vault_root (alias vaultRoot) overrides the project's "
        "vault; the note must lie inside it.",
    },
    {
        "kind": "file",
        "target": "<root-id>:<relpath> under a registered external root",
        "required": ["kind", "target"],
        "optional": ["title", "anchor", "location", "note"],
        "forbidden": [
            "plan_part",
            "planPart",
            "version",
            "version_seq",
            "citation",
            "library",
            "provider",
        ],
        "notes": "root-id is registered by the user with `expnote project mount add`; "
        "expnote hashes the file via its root.",
    },
    {
        "kind": "uri",
        "target": "an absolute URI (https, http, notion, obsidian or zotero)",
        "required": ["kind", "target", "title"],
        "optional": ["anchor", "location", "provider", "note"],
        "forbidden": [
            "plan_part",
            "planPart",
            "version",
            "version_seq",
            "citation",
            "library",
        ],
        "notes": "validated only and never fetched; check_state stays unchecked.",
    },
]

LINK_RULE_MATRIX = [
    {"rel": rel, "src": src, "dst": dst} for rel, src, dst in LINK_RULES
]

EXIT_CODES = {
    "0": "ok",
    "2": "usage error (including RETIRED_COMMAND and USAGE_RETIRED_KEY)",
    "3": "not found",
    "4": "dry run, nothing written (add --apply)",
    "5": "conflict (including PROMOTE_USER_ONLY: promote is the user's act)",
    "7": "refused as user-only (USER_WORDS_REQUIRED, SUPERSEDE_NOT_SHOWN, "
    "CHOICE_MISMATCH, CHOICE_TEXT_MISMATCH)",
}

METHODOLOGY_GUIDE = {
    "topic": "methodology",
    "adoption": {
        "check": "expnote methodology status [--json] shows whether the "
        "project is adopted and what the archive holds; "
        "`expnote methodology adopt` performs the adoption itself, on the "
        "user's words only (see userAuthorization).",
        "boundary": "An adopted project has retired the old model: the "
        "commands in retiredCommands and the respond keys in "
        "retiredRespondKeys answer RETIRED_COMMAND / USAGE_RETIRED_KEY "
        "(exit 2). The same commands keep working on a project that is "
        "not adopted. The guide's adopted examples use only the current "
        "surface; the legacy example shows the retired one.",
        "retiredCommands": dict(sorted(RETIRED_COMMANDS.items())),
        "retiredRespondKeys": dict(sorted(RETIRED_RESPOND_KEYS.items())),
        "promote": "`methodology promote --apply` is the user's act "
        "(interactive terminal or Web UI only, exit 5 "
        "PROMOTE_USER_ONLY otherwise); agents never run it or work "
        "around that check.",
    },
    "respondSchema": {
        "input": "One YAML file: pass `-` for stdin or a UTF-8 file path. "
        "Writes preview by default (exit 4); add --apply.",
        "topLevelKeys": [
            "records",
            "links",
            "answers",
            "deliver",
            "brief",
            "cursor",
            "round",
            "glossary",
        ],
        "records": "A list of {<kind>: {...}, key?: <name>} items, applied "
        "in file order. Kinds and fields (required, then optional): "
        "decision {title, question, options} + {recommend, depends_on, "
        "raised_in, supersedes, allow_single, doc, section, "
        "doc_version}; question {text} + {raised_in, doc, section, "
        "doc_version}; finding {statement, grade, sources} + {supports, "
        "contradicts, raised_in}; source {rec, kind, target} + the "
        "source fields of sourceKinds; risk {statement, fallback} + "
        "{depends_on}; ruling {propose: {set, title, text} (+ reason, "
        "supersedes)} or {amend: {id, text, reason}} or {retire: {id, "
        "reason}}; flag {id, reason} + {source}; default {id, option, "
        "method_ref, reasons}; no_consequence {id, reason}.",
        "recordOptions": "A decision's options are [{label, text}] with "
        "an optional description per option; at least two options "
        "unless allow_single is true.",
        "docCitation": "doc (a DOC- id), section (a heading anchor such "
        "as '1. Setup') and doc_version (an integer) cite a document "
        "version as a decision's or question's source.",
        "refs": "Give a records item `key: <name>` and refer to the "
        "record it makes later in the same file as `@<name>` (letters, "
        "digits, _ and -; each name once).",
        "links": "[{src, rel, dst}] (+ optional note), or [SRC, REL, "
        "DST] triples; src and dst are record ids or @names and the "
        "link must satisfy the linkRules matrix.",
        "answers": "The user's acts, each with exactly one of quote or "
        "choice: {decision: <id>, option, reasons?, quote|choice}, "
        "{ruling: <id>, text_id, approve: true|reject: true, "
        "quote|choice}, {agreement: <id>, approve: true, "
        "expected_text, quote|choice}, {glossary: <id>, agree: true, "
        "expected_version, quote|choice}.",
        "deliver": "[{batch, doc, version, note?}] delivers a document "
        "version for a batch instruction; [{batch, records, note}] "
        "delivers records (ids or @names) for a free instruction. "
        "Equivalent commands: `doc publish --for-batch`, `doc new "
        "--for-batch`, `batch deliver`. An acknowledgement of a read "
        "batch is its own command (`batch deliver BAT --ack --note`). "
        "A per-item batch (`perItem: true` in its request) cannot be "
        "delivered from respond: deliver it with the CLI's `--outcome "
        "<addr>=<kind>` (or --outcomes-file), one outcome per annotation. "
        "A fulfilling outcome leaves the annotation `answered`: delivered, "
        "not settled. Nobody has to act; the user may follow up or settle "
        "it, and `confirm-delivered` is optional housekeeping.",
        "briefCursorRoundGlossary": "brief: {model, body} stores the "
        "turn's brief (body at most 2000 characters) and ends the turn; "
        "cursor: <n> is the topic-activity cursor acked with the turn "
        "(copy it from `read`); round: {close: true, quote|choice} "
        "closes the round on the user's words; glossary entries are "
        "proposed terms (see `methodology glossary list`).",
        "exampleAdopted": "respondExampleAdopted",
        "exampleLegacy": "respondExampleLegacy",
    },
    "loadSchema": {
        "input": "`methodology load <file> [--apply] [--agent <model>]`: "
        "one YAML file (UTF-8), adopted projects only; dry run by "
        "default (exit 4).",
        "sections": "Seven sections, each a list (omitted means empty): "
        "rulings {key, set, title, text} (+ reason, supersedes, "
        "sources); decisions {key, title, question, options} (+ "
        "recommend, chosen, decided_by, words, method_ref, reasons, "
        "provenance, supersedes, depends_on, sources); questions {key, "
        "text} (+ supersedes, depends_on, sources); risks {key, "
        "statement, fallback} (+ supersedes, depends_on, sources); "
        "agreements {text} (+ key, status, note, words, replaces); "
        "glossary {term, definition} (+ key, aliases, basis, words); "
        "links {src, rel, dst} (+ note). Rulings, decisions, questions "
        "and risks must carry a key.",
        "refs": "Inside one file, a reference is a section key "
        "(`@d1` or bare `d1`) or an existing record id. All sections "
        "share one key namespace; a key used twice is refused.",
        "semantics": "Rulings load as proposals; a decided decision "
        "carries its standing (decided_by user with words, or "
        "agent-default with method_ref); sources are the sourceKinds "
        "matrix.",
        "replayFingerprint": "The file's full sha256 is its replay "
        "fingerprint: loading the same file again creates nothing and "
        "returns the same ids. A different file on a store that "
        "already holds a load is refused (LOAD_ALREADY_DONE) unless "
        "--allow-second-load is given, which creates its records again.",
        "example": "loadExample",
    },
    "annotatedWorkflow": {
        "steps": [
            "1. `expnote methodology inbox --json` -- what waits, in the "
            "slim shape: `asks` (the user's questions asked while "
            "reading), open batch instructions (each with its `request` "
            "or its `action`, any `instruction` the user wrote, its "
            "annotations as {addr, section, lines, quote, body} and the "
            "exact command that closes it -- `--agent M --apply` "
            "included, so it runs as printed), "
            "uninstructed batches, the user's answers since the cursor "
            "(cursorKind user-words); in text mode as well as `--json` "
            "each answer names the record it acts on, the selected "
            "option and the user's typed sentence (quote). `--full` "
            "gives every field of each batch and ask.",
            "2. `expnote methodology doc show DOC --annotations --json` "
            "-- the one-command annotated document: numbered text, raw "
            "markdown, parsed anchors with resolved line bounds and "
            "replies, carriedOpen, pendingDrafts metadata (never draft "
            "bodies), every referenced batch, and citing records. "
            "--all-versions also returns settled annotations of older "
            "versions. `methodology show DOC --annotations` is the "
            "same; `doc versions` and `doc diff` mirror the root "
            "commands.",
            "3. Answer on the user's instructions: `doc publish DOC "
            "--for-batch BAT --from <file> --agent M --apply` (or `doc "
            "new --for-batch`), `batch deliver BAT --records ... --agent "
            "M --apply`, `batch deliver BAT --ack --note '...' --agent M "
            "--apply` for a read batch (a request batch also closes on any "
            "delivery), or a `deliver:` entry in respond ({batch, doc, "
            "version, note}, {batch, records, note} or {batch, ack: "
            "true, note}). A `request` batch takes any of the four, "
            "`--note` included. An ask is answered with `methodology "
            "reply <addr> --body-file F --agent M --apply` (an ask defaults "
            "to answered). A per-item batch (`perItem`) is delivered with "
            "one outcome per annotation (`--outcome <addr>=<kind>`, kinds "
            "ack/answered/revised/researched/needs_review/linked, or "
            "--outcomes-file): a bulk ack over it is refused, a "
            "question's `answered` needs its own --outcome-note (or an "
            "existing reply), and a fulfilling outcome marks its item "
            "`answered` (delivered, not settled), out of `followUps`. A "
            "`needs_review` outcome leaves its annotation open under "
            "`followUps`; a user's follow-up on an answered item requeues "
            "it there too. `batch_view.progress` counts `delivered` vs "
            "`userResolved` (plus `pendingUserConfirmation`: delivered, "
            "not settled). An item "
            "already delivered by an incremental `reply` needs no second "
            "outcome when the batch is later delivered.",
            "Discuss now, revise on the signal: `inbox` lists under "
            "`reviewInProgress` the annotations the user saved but has not "
            "sent with Review complete. You may read them and `reply` to "
            "discuss; do not revise the document for them until they arrive "
            "in a batch. Such a reply delivers nothing (no outcome, no "
            "status change; --status/--outcome are REVIEW_NOT_COMPLETE), "
            "and a new version of the document is DRAFTS_PENDING meanwhile.",
            "4. `expnote methodology read --json` (cursorKind "
            "topic-activity) carries the remaining per-topic items; "
            "ack only what you processed.",
        ],
    },
    "annotationCategories": {
        "values": "Every annotation carries a category: read (the "
        "default: read it), dispatch (its body is work for the agent), "
        "revise (revise the document it is on), note (the user's own "
        "note; nothing is asked). It is set when the user writes the "
        "annotation and can change only until it has a reply or is sent "
        "(ANNOTATION_CATEGORY_UNKNOWN for another name).",
        "publishing": "Saving an annotation publishes it at once "
        "(the page's annotations route); it has no batch until Review "
        "complete sends it through the review route with {versionSeq, "
        "request: {rewrite, research, note}, counts: {send: n, notes: m}, "
        "selection: [{id, expectedVersion}]}. The selected annotations "
        "(every category but `note`, legacy drafts included) form ONE "
        "published batch instructed with the reserved `request:send` action: "
        "`batch_view.request` carries {rewrite, research, note} (category "
        "stays null) and any delivery closes it (doc publish --for-batch, "
        "doc new --for-batch, batch deliver --records, batch deliver --ack "
        "--note). A note is settled on save. A request that asks (rewrite, "
        "research or a non-empty note) with nothing to send is refused "
        "(USAGE_BAD_OPTION, 422). The answer is {batches: [...], settled: "
        "[...]}, and the click is the user's words (kind='page'). Counts that "
        "differ from the selection are BATCH_DRAFTS_CHANGED, a changed or "
        "already sent item BATCH_SELECTION_CHANGED (exit 5). The older "
        "POST .../batches/{id}/publish payloads still publish legacy draft "
        "batches.",
        "asking": "read -> `batch deliver BAT --ack --note '...'` (or a "
        "`reply --status settled` on every annotation: the batch closes "
        "when all its annotations are settled); dispatch -> a version, a "
        "new document or records; revise -> a new version of the batch's "
        "document; note -> nothing, it was settled on save. A request "
        "batch asks what its boxes said and accepts any delivery kind. "
        "Newer selected batches carry `request.perItem: true` and each "
        "annotation an `intent` (comment, question, revision, research): "
        "deliver those per annotation (`--outcome <addr>=<kind>`, one per "
        "annotation, on `batch deliver` and on `doc publish|new "
        "--for-batch`). `ack` fulfils a comment, `answered` a question "
        "(its text must be that question's own: an individual "
        "--outcome-note or an existing reply, never the bulk `--ack "
        "--note` or a derived default -- OUTCOME_ANSWER_REQUIRED), "
        "`revised` (naming the new version) a revision and `researched` "
        "(naming its report/record/plan) research; a bare `linked` "
        "fulfils only a comment -- it is not an answer to a question nor "
        "a research result. Agent delivery and user resolution are "
        "separate: a fulfilling outcome marks the annotation `answered` "
        "(delivered, not settled) and takes it out of `followUps`; the "
        "user does not have to confirm it. Batch progress counts "
        "`delivered` vs `userResolved`/`pendingUserConfirmation` "
        "(delivered, not settled). What "
        "cannot be done is recorded `needs_review` with the reason: the "
        "batch closes, the annotation stays open and reappears in "
        "`inbox` under `followUps`, as does an answered item the user "
        "follows up on (it requeues). A bulk delivery over a per-item "
        "batch is refused (BATCH_PER_ITEM_REQUIRED); older batches "
        "deliver as before, settle on delivery and record no outcomes.",
        "reply": "`methodology reply DOC-0042/ANN-1 --body-file F "
        "[--status answered|settled] --agent M --apply` answers one "
        "published annotation with Markdown (and LaTeX); the reply is "
        "append-only and the page renders it (bodyHtml). Settling is the "
        "agent's act on a user-origin annotation (its basis); an "
        "agent-written annotation is answered, not settled "
        "(SETTLE_NEEDS_USER_BASIS). Every reply records an outcome "
        "(`outcome` in the result; `--outcome <kind>` with `--outcome-doc "
        "DOC --outcome-version N|--outcome-record ID|--outcome-plan ID` "
        "names its target): fulfilling a revision/research annotation "
        "needs its version/report -- a `revised` target must be a newer "
        "version of the annotated document itself, and targets must "
        "exist (OUTCOME_TARGET_MISMATCH otherwise) -- and "
        "`--outcome needs_review` without --status records why it cannot "
        "be done. On a workflow-v2 annotation (explicit intent or "
        "per-item batch) a fulfilling reply is incremental progress: it "
        "marks the annotation `answered`, delivered and not settled "
        "(`pendingUserConfirmation` in the result), and a "
        "later batch delivery closes the batch without duplicating that "
        "evidence. Legacy annotations settle on `--status settled` as "
        "before. Previews by default (exit 4).",
        "confirmDelivered": "`expnote methodology confirm-delivered "
        "DOC-0042/ANN-1 --agent M --apply` is optional housekeeping: it "
        "settles an answered user "
        "annotation, including Ask Now, using delivery evidence recorded "
        "since the user's last follow-up. This records the agent as the "
        "confirmer and increments agentResolved for per-item batches while "
        "leaving userResolved unchanged. Omit --apply to preview."
    },
    "asks": {
        "what": "An ask is a question the user asks while reading: the page "
        "posts to the document's `asks` endpoint with {expectedSha256, "
        "anchor, body} (optionally `versionSeq`, the stored version asked "
        "on, which pins the ask when the same text is stored twice; a "
        "number that is not that text's version is CONFLICT) and the "
        "annotation is published at once (ask: true, "
        "kind comment, "
        "status open, no batch, author_type user) on any version the page "
        "can annotate, an older one included. Nothing waits for Review "
        "complete, and `anchor.source` carries its lines.",
        "payload": "Every annotation payload carries `ask` (true for a "
        "question asked while reading), and a reply to one defaults to "
        "answered.",
        "inbox": "`methodology inbox` lists the open ones under `asks`, "
        "each {addr, doc, version, section, lines, quote, body, replies} "
        "with replies as [{by: user|agent, at, body}]. An ask is listed "
        "while it awaits the agent: your reply takes it out until the user "
        "replies again, and the user settles or reopens it on the page. "
        "`--full` adds the stored row (id, status, category, anchor, raw "
        "replies).",
        "docShow": "`doc show DOC --annotations` lists them apart under "
        "`asks`: every non-archived ask on the shown version, whatever its "
        "status, and another version's only with `--all-versions`; an ask "
        "is excluded from `annotations`, `carriedOpen` and every batch's "
        "annotation list. A request to rewrite carries `asks: {count, "
        "show}` in the inbox when the user asked on that version, the "
        "count being exactly the asks `show` lists: the asks are not part "
        "of the batch, but the passages they quote are the unclear ones, "
        "so read them before rewriting.",
        "reply": "Answer with `methodology reply <addr> --body-file F "
        "[--status answered|settled] --agent M --apply`; an ask defaults to "
        "answered. `expnote todo list` and `expnote next --owner agent` "
        "list every open ask (kind methodology-ask) with that reply "
        "command.",
    },
    "decisions": {
        "reading": "When a user answers a DSN (a Decision) in the Web "
        "UI, their chosen option is `chosen` on `decisions`, `show` "
        "and `trace`, and any typed text is `answerText` (as well as "
        "`answers[].quote` / `answers[].words.quote` on `show` and "
        "`words[].quote` on `decisions`/`trace`).",
        "reasons": "`reasons` is the agent's note, never the user's "
        "words, and is always empty (`\"\"`) for Web-UI answers -- an "
        "empty `reasons` NEVER means the user typed nothing; read "
        "`answerText` / `words[].quote` for the user's typed sentence.",
    },
    "annotationAddresses": {
        "address": "The canonical user/agent-facing name of an annotation "
        "is its address: DOC-0042/ANN-1 for a document-scoped annotation, "
        "topic:<topic_id>/ANN-3 for a topic-scoped one (no document: a "
        "round, map, decision-question or topic target). ANN-1 is the "
        "per-scope local number; ANN-0171 is the legacy internal id and "
        "still resolves everywhere it resolved before.",
        "shortForm": "A bare ANN-1 names a local number and resolves only "
        "inside a context scope: pass --doc DOC-0042 (or --doc "
        "topic:<topic_id>) to the command. Without a context it is "
        "ADDRESS_NEEDS_SCOPE (exit 3, details.candidates names the full "
        "addresses). Every ANN argument accepts an address, resolved "
        "once to the internal id: status, reply, link-decision, decide, "
        "ack, review confirm|flag (targets), respond fields (to, "
        "settle[].id, ack, relayed, basis) and methodology show.",
        "jsonFields": "Annotation objects in --json (doc show "
        "--annotations, show, status/reply/decide results) append "
        "address, label, scope ({kind, id}), localNo and "
        "legacyId, in that fixed order. `label` is the short ANN-1 "
        "inside its own document/topic, the full address elsewhere; "
        "`id` stays the internal legacy id.",
        "overview": "Overview documents (plan, evidence, result, analysis) "
        "are annotated in the Web UI or with `methodology doc annotate "
        "<ref> --body-file F --anchor-json {...} --expected-sha <sha> "
        "[--kind comment|agent_question] "
        "[--intent question|revision|research|comment] "
        "[--as user|agent --model ...] "
        "--apply` (publish-on-save: no drafts, no batches, no agent "
        "delivery; creating one records the current body version when "
        "needed). Several agents share one thread: pass --product <slug> "
        "(default $EXPNOTE_AGENT_PRODUCT, else detected) with --model; "
        "`awaitingAgents` says whose turn it is (@slug mentions, else every "
        "agent in the thread, else any: *), and `inbox --product` lists only "
        "yours. As a reviewer reply in the thread and do not revise unless a "
        "batch or a revision request asks. `doc annotate --as agent` opens a "
        "thread, also on a methodology document (the agent it @mentions finds "
        "it in `inbox` under `agentThreads`); a reply there, or on a "
        "not-sent annotation, records no outcome. Two agents of one product "
        "need a name each: --product claude-code-reviewer, mentioned as "
        "@claude-code-reviewer. "
        "`methodology doc record <ref> --apply` registers the "
        "document (the plan's id, EV-<plan id>-<n>, RES-<plan id> or a "
        "path) and records its current body version explicitly (dry-run "
        "default, exit 4; idempotent). A DOC- number that `expnote project ids` "
        "replaced still names its page until another document has the number. "
        "Its dry run starts with the ids that change their meaning, and a "
        "methodology document moves only with `--compact-from DOC-nnnn`. "
        "Agents read Overview annotations with `methodology doc show "
        "<ref> --annotations`. `decide` is refused on Overview "
        "annotations; reply/status work as for methodology annotations. "
        "An annotation carries what the user wants as `intent` (also in the "
        "inbox `documentAnnotations`): question (`ask: true`) -> answer "
        "with `reply`; revision -> revise with `doc edit` (re-read the sha "
        "first; `ev publish`/`res publish` for EV, appendix and RES "
        "bodies), then `reply` saying what changed; research -> look into it "
        "without changing the document, then `reply` with the findings (or "
        "where they are); comment (feedback) -> take it into account, then "
        "`reply`. A plain reply to any of them marks it answered. `category: "
        "note` is the user's record-only note: it is in no inbox and asks "
        "nothing. "
        "Reading never records a version.",
        "attachments": "Images that a published text embeds (`doc new`, `doc "
        "publish`, supplements, `doc edit --from`) are attached to the document when "
        "they are found next to the text file, in the images folder or in the index; "
        "the warning IMAGE_UNRESOLVED names the others. An attached figure is replaced "
        "only by a file next to the text or by `attach add` (else the warning "
        "ATTACHMENT_KEPT). Attach a script or data file "
        "with `expnote attach add <ref> <FILE> --agent <MODEL> --apply`. A page shows "
        "its attachment first, then the figure kept at registration, then the indexed "
        "file; an older version shows the files it was published with.",
    },
    "userAuthorization": {
        "principle": "Only the user performs the user's acts. The agent "
        "transcribes the user's own words; it never invents them.",
        "quote": "--quote '<sentence>' stores the user's sentence "
        "verbatim.",
        "choice": "--choice '<dialog JSON>' (or --choice-file <UTF-8 "
        "file>) stores a terminal dialog: {question, selected, "
        "description?, shown?, said_at?}; selected and shown options "
        "are a label or {label, description?, act?} (or a list). Each "
        "shown option of a dialog the user acts on carries act, the "
        "act it stands for; the picked option must stand for the act "
        "performed.",
        "exactlyOne": "A user act takes exactly one of --quote, "
        "--choice or --choice-file.",
        "agent": "Writes name the acting agent with --agent <model> "
        "or agent:<model>, else $EXPNOTE_ACTOR when it is "
        "agent:<model>. $EXPNOTE_READER names the default reader for "
        "read/ack.",
        "reservedIdentities": "user, web and system are reserved: as "
        "an agent name, bare or behind agent: prefixes (any case, "
        "zero-width characters or edge punctuation ignored), they are "
        "refused (USAGE_BAD_ACTOR).",
        "refusals": {
            "SUPERSEDE_NOT_SHOWN": "exit 7: a choice answering a "
            "Decision did not show the record it supersedes.",
            "CHOICE_MISMATCH": "exit 7: the picked option is not a "
            "shown option carrying the act performed.",
            "CHOICE_TEXT_MISMATCH": "exit 7: the dialog does not show "
            "whole the text the act approves, or does not name the "
            "record it acts on.",
            "PROMOTE_USER_ONLY": "exit 5: promote --apply needs the "
            "user's interactive terminal (or the Web UI).",
            "RETIRED_COMMAND": "exit 2: the command is retired on an "
            "adopted project; the error names its replacement.",
            "USAGE_RETIRED_KEY": "exit 2: a retired respond key on an "
            "adopted project; the error names its replacement.",
        },
    },
    "linkRules": {
        "matrix": LINK_RULE_MATRIX,
        "notes": "A link outside the matrix is LINK_RULE_VIOLATED "
        "(exit 2); the error lists the allowed pairs for that rel. "
        "Rels: supports, contradicts, tests, produced, supersedes, "
        "depends-on, raised-in.",
    },
    "sourceKinds": {
        "kinds": SOURCE_KINDS,
        "owners": "Only findings, decisions, questions and risks "
        "cite sources.",
        "jsonAliases": "In JSON source specs (for example "
        "`finding add --source '<json>'`, repeatable, at least one "
        "required) both spellings work: version_seq or version, "
        "plan_part or planPart, vault_root or vaultRoot. The aliases "
        "are the same fields, not additional fields.",
        "findingAdd": "`finding add --source '<json>'` takes the same "
        "kind/target/field matrix; a finding needs at least one "
        "source.",
        "decisionFlag": "`decision flag --source <id>` prompts the "
        "review with a Finding (or a plan); for a Decision the user "
        "decided, only a non-retracted Finding counts "
        "(REVIEW_NEEDS_FINDING otherwise) -- stricter than the "
        "plan-material prompt an agent-default decision accepts.",
    },
    "blueprint": {
        "commands": [
            "blueprint show [--version N] [--format markdown|json] [--json] "
            "-- the current approved Blueprint (or the waiting proposal until "
            "one is approved), or the exact text of a historical approved "
            "version; every step state (settled, not confirmed, open, under "
            "review, in conflict, only in a document, missing, postponed) is "
            "computed, never stored.",
            "blueprint export-template [--proposal] [--out FILE] [--json] -- "
            "a valid YAML proposal file ready to edit and pass unchanged to "
            "propose (the waiting proposal with --proposal, else the current "
            "approved version, else an empty starter); withdrawn or otherwise "
            "terminal records are left out and reported (omittedRecords / "
            "BLUEPRINT_TEMPLATE_OMITTED_RECORDS).",
            "blueprint propose FILE [--reason TEXT] --agent MODEL [--apply] "
            "[--json] -- validate a YAML/JSON proposal file (unknown or "
            "terminal records, duplicate step keys, later steps without a "
            "valid extends, a record both on a step and in a record group, "
            "bad also_phases or document versions are refused) and print a "
            "short step-by-step diff against the current approved version "
            "(pass --json for JSON output). Previews without --apply (exit 4, "
            "applied false, nothing written); with --apply stores a waiting "
            "proposal, replacing any earlier waiting proposal (which stays in "
            "history).",
            "blueprint diff [--from V] [--to V] [--json] -- step-by-step "
            "changes (added, removed, moved, reworded, state_changed, "
            "records_changed) between versions; V is an approved version "
            "number, current, proposal or baseline; default is previous "
            "approved -> current approved (or baseline -> proposal).",
            "blueprint approve --revision N --agent MODEL (--quote Q | "
            "--choice J | --choice-file F) [--apply] [--json] -- the user "
            "approves the exact waiting proposal identified by --revision N "
            "(proposal.seq); if another proposal has replaced it, the "
            "act is refused (BLUEPRINT_NOT_PROPOSED). With --choice, the "
            "selected option's act must be approve_blueprint (never approve) "
            "and the dialog must name that exact revision; missing user words "
            "is USER_WORDS_REQUIRED (exit 7); previews without --apply "
            "(exit 4). Approving never mutates any Ruling, Decision, "
            "Question or Risk.",
            "blueprint reject --revision N --agent MODEL (--quote Q | "
            "--choice J | --choice-file F) [--apply] [--json] -- the user "
            "rejects the exact waiting proposal identified by --revision N "
            "(proposal.seq; refused if replaced); with --choice, the "
            "selected option's act must be reject_blueprint (never reject) "
            "and the dialog must name that exact revision; it stays in "
            "history and the approved version holds; previews without "
            "--apply (exit 4).",
        ],
        "stepHints": "Optional --step STEP_KEY on `decision new`, `question "
        "new` and `risk add` records a hint that the new record belongs on "
        "that Blueprint step (blueprint_step_hints). It never mutates the "
        "approved Blueprint: the hint appears as a new record on that step "
        "and in `blueprint show --json`.",
        "inboxAndTurn": "`methodology inbox` includes `blueprintComments` "
        "after its words cursor (`--since`) and prints them in text mode; "
        "`methodology turn check` attaches non-blocking `blueprintWarnings` "
        "(BLUEPRINT_STEP_TEXT_STALE, BLUEPRINT_UNPLACED_RECORDS, "
        "BLUEPRINT_PROPOSAL_WAITING) that never change `clean` or the 0/1 "
        "exit code; a project with no Blueprint gets none.",
        "proposalFile": "A proposal YAML/JSON file has `reason`, `phases` "
        "[{key, title}], `parts` [{key, title}], `steps` [{key, phase, part, "
        "title, summary, formula?, scope: now|later, extends?, records: "
        "[{id, role: settles|constrains|open|risk, note?}], document?: "
        "{doc_id, version, section}, disagreement?, not_needed_because?, "
        "also_phases?}], `record_groups` [{id, group: "
        "parked|principle|overtaken, short_title, reason}] and optional "
        "`record_titles` [{id, short_title}]; `blueprint export-template` "
        "prints a ready-to-edit file.",
    },
    "documentAuthoring": {
        "authorBlock": "A document's text starts with an author "
        "block; model, dispatcher, date and status are required "
        "(publish refuses without them unless --allow-no-author-block):",
        "authorBlockExample": "> - Model: model-x\n"
        "> - Dispatcher: main\n> - Date: 2026-12-09\n> - Status: draft",
        "briefLimit": "A brief body is at most 2000 characters.",
        "outline": "`doc template` gives the outline of a main document, the "
        "notes on each section and the user's writing rules; read it before "
        "you write. The user edits it (Settings → Templates). It is a "
        "default: a document that does something else may have another "
        "outline.",
        "storage": "Documents live in the store, not in files: write "
        "the text to a scratch file, then `doc new` or `doc publish "
        "DOC --from <file>`. `doc export` writes one version to a "
        "file; `doc import-comments` reads the user's `by user:` "
        "comments back.",
        "supplements": "A topic holds main documents (what the user reads) and "
        "their supplements (what supports one: a literature reading, a check, a "
        "derivation, a sub-agent's findings). A supplement is a file a turn "
        "explicitly declares -- never one found by scanning a folder or a "
        "temporary directory: publish it with "
        "`doc new|publish --supplement FILE` (repeatable) or "
        "`--supplements-manifest YAML` (`supplements: [{title, file} | "
        "{doc: DOC-..., version: N}, slot?]`; files resolve relative to "
        "the manifest). Each declared UTF-8 Markdown file is published "
        "as a document (full versions and annotations of its own) "
        "under its parent's number, DOC-0012/S01, and takes no DOC "
        "number; it is bound to a slot S01, S02, ... of the parent "
        "version and is not flattened into the parent text. "
        "The parent and all supplements publish in one transaction: any "
        "failure rolls everything back. `doc publish` inherits the "
        "previous version's supplements and pinned sub-versions; "
        "`slot: S01` with a file revises that owned slot (a new version "
        "of it), with `doc:`/`version:` it switches the pin. "
        "`doc supplement-add DOC --version N --supplement FILE` appends "
        "to one named (possibly old) version without overwriting any "
        "existing binding. `doc supplement-move DOC --parent PARENT` makes "
        "a document published on its own a supplement of PARENT: it gets the "
        "id PARENT/S<nn>, the old number keeps leading to it (dry run with "
        "a planHash first).",
        "supplementLinks": "Use `[[S01]]`, `[[S01#3.2]]` or `[[S01|label]]` "
        "in the parent. Bound slots take precedence over same-named notes. "
        "Web links use the pinned child DOC and version. "
        "Use DOC-0012/S01/ANN-1 for an annotation on the pinned version.",
        "supplementShow": "`doc show DOC --annotations` carries "
        "`supplements` and `supplementParents` metadata (slot, address, "
        "pinned DOC/version, title, owned) and lists them in human "
        "output; bodies are read on demand with `doc show DOC/S01` "
        "(the slot alias resolves the pinned child; `--version` there "
        "names the parent version).",
        "exportRoundTrip": "`methodology export --dest <dir> --apply` "
        "writes the bundle (MANIFEST.json, METHODOLOGY.md, records, "
        "documents and annotations, archive) outside the vault; "
        "`methodology restore-export <dir> --apply` verifies the "
        "manifest and every checksum, builds the store beside the "
        "target and swaps it in (the target store must be empty). "
        "`export-dir` shows or sets the bundle's default directory.",
    },
    "respondExampleAdopted": RESPOND_EXAMPLE_ADOPTED,
    "respondExampleLegacy": RESPOND_EXAMPLE_LEGACY,
    "loadExample": LOAD_EXAMPLE,
    "exitCodes": EXIT_CODES,
}


def render_methodology_guide() -> str:
    """The guide as plain text (the `--json` form is the data itself)."""
    guide = METHODOLOGY_GUIDE
    lines = ["expnote methodology guide", ""]
    lines.append("Adoption:")
    lines.append(f"- Check: {guide['adoption']['check']}")
    lines.append(f"- Boundary: {guide['adoption']['boundary']}")
    lines.append(f"- {guide['adoption']['promote']}")
    lines.append("")
    lines.append("respond schema (stdin `-` or a UTF-8 file):")
    schema = guide["respondSchema"]
    for key in (
        "topLevelKeys",
        "records",
        "recordOptions",
        "docCitation",
        "refs",
        "links",
        "answers",
        "deliver",
        "briefCursorRoundGlossary",
    ):
        lines.append(f"- {key}: {schema[key]}")
    lines.append("")
    lines.append("Adopted respond example:")
    lines.append(guide["respondExampleAdopted"].rstrip())
    lines.append("Legacy respond example (retired once adopted):")
    lines.append(guide["respondExampleLegacy"].rstrip())
    lines.append("")
    lines.append("load schema:")
    load = guide["loadSchema"]
    for key in ("input", "sections", "refs", "semantics", "replayFingerprint"):
        lines.append(f"- {key}: {load[key]}")
    lines.append("")
    lines.append("Load example:")
    lines.append(guide["loadExample"].rstrip())
    lines.append("")
    lines.append("Annotated document workflow:")
    lines += [f"- {step}" for step in guide["annotatedWorkflow"]["steps"]]
    lines.append("")
    lines.append("Annotation categories:")
    categories = guide["annotationCategories"]
    for key in ("values", "publishing", "asking", "reply"):
        lines.append(f"- {key}: {categories[key]}")
    lines.append("")
    lines.append("Asks (a question asked while reading):")
    asks = guide["asks"]
    for key in ("what", "payload", "inbox", "docShow", "reply"):
        lines.append(f"- {key}: {asks[key]}")
    lines.append("")
    lines.append("Decisions (reading a user's answer):")
    decisions = guide["decisions"]
    for key in ("reading", "reasons"):
        lines.append(f"- {key}: {decisions[key]}")
    lines.append("")
    lines.append("Annotation addresses:")
    addresses = guide["annotationAddresses"]
    for key in ("address", "shortForm", "jsonFields", "overview"):
        lines.append(f"- {key}: {addresses[key]}")
    lines.append("")
    lines.append("User authorization:")
    auth = guide["userAuthorization"]
    for key in ("principle", "quote", "choice", "exactlyOne", "agent",
                "reservedIdentities"):
        lines.append(f"- {key}: {auth[key]}")
    for code, meaning in auth["refusals"].items():
        lines.append(f"- {code}: {meaning}")
    lines.append("")
    lines.append("Link rules (rel: src -> dst):")
    for rule in guide["linkRules"]["matrix"]:
        lines.append(f"- {rule['rel']}: {rule['src']} -> {rule['dst']}")
    lines.append("")
    lines.append("Source kinds:")
    for entry in guide["sourceKinds"]["kinds"]:
        lines.append(
            f"- {entry['kind']}: target {entry['target']}; required "
            f"{entry['required']}; forbidden {entry['forbidden']}; "
            f"{entry['notes']}"
        )
    lines.append(f"- JSON aliases: {guide['sourceKinds']['jsonAliases']}")
    lines.append(f"- finding add: {guide['sourceKinds']['findingAdd']}")
    lines.append(f"- decision flag: {guide['sourceKinds']['decisionFlag']}")
    lines.append("")
    lines.append("Methodology Blueprint:")
    bp_guide = guide["blueprint"]
    for command in bp_guide["commands"]:
        lines.append(f"- {command}")
    lines.append(f"- step hints: {bp_guide['stepHints']}")
    lines.append(f"- inbox and turn check: {bp_guide['inboxAndTurn']}")
    lines.append(f"- proposal file: {bp_guide['proposalFile']}")
    lines.append("")
    lines.append("Document authoring:")
    doc = guide["documentAuthoring"]
    lines.append(f"- {doc['authorBlock']}")
    lines.append(doc["authorBlockExample"])
    lines.append(f"- Brief limit: {doc['briefLimit']}")
    lines.append(f"- Storage: {doc['storage']}")
    lines.append(f"- Supplements: {doc['supplements']}")
    lines.append(f"- Supplement show: {doc['supplementShow']}")
    lines.append(f"- Export round-trip: {doc['exportRoundTrip']}")
    lines.append("")
    lines.append("Exit codes:")
    lines += [f"- {code}: {meaning}" for code, meaning in EXIT_CODES.items()]
    return "\n".join(lines)


def methodology_guide_data() -> dict:
    """The guide data, with the retired tables read live."""
    return METHODOLOGY_GUIDE


def guide_methodology(json_output: bool = False) -> None:
    """Print the methodology guide (text, or the JSON envelope)."""
    run_command(
        "guide methodology",
        json_output,
        lambda: CommandResult(METHODOLOGY_GUIDE),
        lambda data: render_methodology_guide(),
    )
