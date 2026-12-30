"""`guide research`: the agent workflow of the research layer."""

from __future__ import annotations

EXIT_CODES = {
    "0": "ok",
    "1": "findings or a failed gate (check with FAIL, plan advance gate)",
    "2": "usage error",
    "3": "not found, ambiguous or project not registered",
    "4": "dry-run, nothing written (add --apply)",
    "5": "conflict (changed file, recently modified, file busy)",
    "6": "environment (vault unavailable, missing dependency, index locked)",
    "7": "refused as user-only",
}


def _step(run: str, note: str = "", available: bool = True) -> dict:
    return {"run": run, "note": note, "available": available}


RESEARCH_GUIDE = {
    "topic": "research",
    "discussionRules": [
        "Methodology / Discussion → Decision → Plan → Exec → Evidence → Result.",
        "Full adopted methodology guide: `expnote guide methodology --json` "
            "(post-adoption: methodology inbox/read, no discuss ack / round.basis).",
        "Topic → Round (terminal | documents) → main document → its supplements. "
        "A round has any number of main documents: what the user reads. Revise one "
        "as a new version; never add a second document that answers the comments on "
        "the first. What supports it (a literature reading, a check, a derivation) "
        "is its supplement.",
        "Documents loop (adopted): methodology inbox/read --json → methodology "
        "doc new|publish --from <scratch file> --apply → methodology respond "
        "<file> --apply; reading never acknowledges (no ack/round.basis; see "
        "`expnote guide methodology --json`).",
        "Terminal loop: discuss read --json → discuss respond <file> --apply.",
        "A turn ends on the page: publish, respond with a brief (brief: {model, "
        "body}) and the decisions, then discuss turn check (exit 1 lists "
        "unpublished documents, answers without follow-up, unreplied user items, "
        "no brief since the user acted). Reply under a decision with replies: "
        "[{to: DQ-n}]; reopen one answered with a question with discuss decision "
        "reopen DQ-n --reason ... --reply ... --apply; reply to many items with "
        "to: [ids] or round:N-M.",
        "Only the user closes a round: in the Web UI, or relay the user's words: "
        "discuss round close --quote '<their words>' (or --choice '<dialog JSON>') "
        "--apply, or respond round: {close: true, quote: ...}.",
        "Questions the user must decide: ask in the terminal when the user can "
        "answer now (then record it: respond.decisions with answer.quote); register "
        "them (respond.decisions) when the answer needs material not read yet.",
        "Rulings carry a category (constraint, definition, direction, "
        "rejected-route, process) and a level (topic or project); relayed ones "
        "take effect at once. Review by exception: pass adds (--adds, YAML adds:) "
        "only when your wording adds something beyond the user's quoted words; "
        "only such items enter the user's review queue (discuss review list).",
        "Confirm for the user (discuss review confirm <targets> --authorized-by "
        "'<their words>' --apply) only on the user's explicit instruction, citing "
        "their words; anything you are not sure about stays for the user. "
        "discuss review flag <target> --adds puts an item in the queue. "
        "Delegated confirmation (discuss review delegate --on|--off "
        "--authorized-by '<their words>') is switched only by the user; while "
        "on, items with adds are confirmed for the user instead of queued. "
        "Pass adds exactly as with it off.",
        "Fix your own wording in place with discuss ruling reword (unreviewed "
        "rulings only, --why required); retire a ruling a later one restates with "
        "discuss ruling supersede OLD --by NEW --reason '<WHY>' --authorized-by "
        "'<their words>'.",
        "Rulings are methodology decisions: discussion pages only, never in "
        "decision list or the project pages. Group them into main decisions "
        "(discuss main create|apply, one statement per matter, in a roadmap "
        "lane); the statement is your summary, never the user's words.",
        "Sub-agents run discuss read (read-only) and never ack; "
        "the main reader acknowledges only processed feedback.",
        "Documents live in the store, not in files: write the text to a scratch "
        "file, then doc new (a new document) or doc publish DOC (a new version); "
        "publish <path> --append adds a correction note, respond.replies answers. "
        "A file on disk is read only when you name it: doc export writes one, doc "
        "import-comments takes the user's by user: comments from one.",
        "Record terminal user words verbatim with discuss relay --quote ... "
        "--apply or respond.relayed; they await the user's review only with adds.",
        "Agents cannot settle/dismiss without a user-origin basis; rulings "
        "without basis are proposed. Never invent user authorization.",
        "Use discuss find, discuss rulings and discuss show for prior answers "
        "and version-bound source lines; discuss import is atomic and "
        "discuss export preserves file names for round trips.",
        "Web UI save → agents see it (discuss by reply) → Review complete "
        "hands it over; annotations not yet handed over block new versions. "
        "Open feedback carries forward across versions; read never acknowledges "
        "it. SQLite holds documents and feedback; the root's "
        "_expnote/FEEDBACK.md is the generated readable export (generated files "
        "live only in the discussions root's _expnote/, never in a topic folder).",
        "Annotation addresses: an annotation is named DOC-0042/ANN-1 (its "
        "document's scope) or topic:<topic_id>/ANN-3 (topic scope); ANN-1 "
        "is its per-document/topic local number, and ANN-0171 is the "
        "legacy internal id, which still resolves everywhere. Every ANN "
        "argument (status, reply, ack, review confirm|flag, show) accepts "
        "the full address; a short ANN-1 needs the --doc DOC-... context "
        "(ADDRESS_NEEDS_SCOPE, exit 3, otherwise). --json annotation "
        "objects append address, label, scope, localNo, legacyId.",
        "Overview documents (plan, evidence, result, analysis) are "
        "annotated in the Web UI or with `methodology doc annotate <ref> "
        "--body-file F --anchor-json {...} --expected-sha <sha> --apply` "
        "(publish-on-save: no drafts, no batches, no agent delivery; the "
        "current body version is recorded when the annotation is created); "
        "`methodology doc record <ref> --apply` records the current body "
        "version explicitly; agents read Overview annotations with "
        "`methodology doc show <ref> --annotations`. Their `intent` says "
        "what to do: question -> `reply`; revision -> `doc edit` (re-read "
        "the sha first), then `reply` saying what changed; research -> look "
        "into it, then `reply` with the findings; comment (feedback) -> take "
        "it into account and `reply`. `category: note` is the user's own "
        "record: nothing is asked. `decide` is refused "
        "on Overview annotations. `methodology promote --apply` remains "
        "the user's act.",
        "Threads are shared by the user and several agents: name your program "
        "with --product (default $EXPNOTE_AGENT_PRODUCT, else detected) on "
        "reply, respond, annotate and inbox; `awaitingAgents` (@slug "
        "mentions) says whose turn it is; a second agent of one program takes a "
        "name, --product claude-code-reviewer. Reviewers reply in the thread and "
        "revise only when a batch or a revision request asks. Runs documents: "
        "`expnote doc annotate` opens a thread, `doc reply` answers one.",
        "Writes preview with exit 4 until --apply.",
    ],
    "principles": [
        "Plain local Markdown notes in the project folder are the truth for "
        "plans, evidence and results (Obsidian is optional: the folder can be "
        "an Obsidian vault or any plain local folder); "
        "decisions are records in a SQLite store outside the vault (text never "
        "changes: supersede instead) with a JSONL backup export in the vault, and "
        "manual TODOs likewise (todos.sqlite, export ops/todos.jsonl); the "
        "index is rebuildable and lives outside the vault",
        "Every command takes --project ID (default: the active project) and --json",
        "--json prints one envelope: success {ok: true, schemaVersion, "
            "command, data, warnings, meta}; error {ok: false, "
            "schemaVersion, command, error: {code, message, "
                "remediation, retryable, details}, warnings: []}. "
            "Exit codes: see exitCodes (dry-run/preview 4, no-op 0, Click "
                "parse errors exit 2 outside the envelope). "
                "Immediate setup commands project register/use/rebind "
                    "take effect at once (no --apply).",
        "Reads refresh the index first (--no-refresh skips it); they never write "
        "the vault",
        "Agents edit prose bodies and agent-owned frontmatter keys with their own "
        "file tools; CLI-only keys (status gates, hashes, confirmations) go "
        "through commands",
        "With separated decisions, choose --scope research or --scope engineering "
        "when creating a decision. Research reads default to research decisions. "
        "For engineering use decision list --scope engineering or "
        "plan bundle / search --decision-scope engineering.",
        "Never invent a user decision: confirmations need the user's own words "
        "(--authorization) or a click in the GUI",
        "Methodology promotion is user-only (PROMOTE_USER_ONLY, exit 7) and a "
        "supersede whose successor is not shown is refused "
        "(SUPERSEDE_NOT_SHOWN, exit 7); see `expnote guide methodology --json`.",
        "The GUI supports discussion annotations and Review complete, "
        "thread replies, Decision promotion and round approvals; "
        "also approve/reject a decision, close a plan, adopt a "
        "draft as a plan, save EV labels, add/tick/edit/drop a TODO, close a "
        "deviation (a TODO write goes through the TODO store like the CLI: "
        "never hand-edit the old TODO file or ops/todos.jsonl)",
    ],
    "essentialCommands": [
        _step(
            "expnote discuss --help",
            "methodology rounds, immutable versions, "
            "external import/export and published feedback; read never acknowledges; "
            "adopted post-adoption flow is `expnote guide methodology --json` "
            "(no ack/round.basis); mutations require --apply",
        ),
        _step(
            "expnote next --json",
            "what is actionable now, with exact commands; data: {owner, "
                "steps: [{order, kind, ref, plan, message, "
                "action, command}], waiting: {owner, count, items}} "
                    "(switch sides with --owner user)",
        ),
        _step(
            "expnote plan bundle <PLAN_ID> --json",
            "one call: plan, gates, decisions, exec-plans, evidence, results, "
            "analyses, related notes, runs, open items, findings; --max-bytes spills "
            "big bundles to a file and returns meta.spillFile and meta.nextCursor",
        ),
        _step(
            "expnote check --json",
            "FAIL must be 0 before handing work over; --level/--code/--fields "
                "only filter output (exit stays 1 while any FAIL "
                "remains); reindex first with `expnote reindex --json`, "
                    "environment problems via `expnote doctor --json`",
        ),
        _step(
            "expnote search <QUERY> --json",
            "full-text (3+ characters) or substring (shorter) search with "
            "--type/--plan/--status/--linked-to/--backlinks-of/--images",
        ),
        _step(
            "expnote todo list --json",
            "derived and manual TODOs, user items first; filter with --kind (incl. "
                "plan-needs-checklist), --plan, --owner, --source derived|manual|all",
        ),
        _step(
            "expnote methodology status --json",
            "methodology counts, adoption, warnings and requestedPlans "
            "(user-requested plans no record links yet)",
        ),
        _step(
            "expnote methodology queue --json",
            "the user's methodology queue: pending ruling texts, open decisions "
            "and decisions under review (also in `expnote next --owner user`)",
        ),
        _step(
            "expnote methodology decisions --json",
            "rich decision cards (willSupersede, words, sources, findings, "
            "plans, raisedIn, dependsOn, supersedes, topic); --doc <DOC_ID> "
            "and --section <TEXT> filter by citing document/section",
        ),
        _step(
            "expnote methodology questions --json",
            "question cards with findings and sources; --doc/--section filter "
            "by citing document/section",
        ),
        _step(
            "expnote methodology risks --json",
            "risk items with raisedIn and sources",
        ),
        _step(
            "expnote methodology agreements --json",
            "working agreements with the user's words behind each",
        ),
        _step(
            "expnote methodology inbox --json",
            "methodology inbox: pending discussion items for the agent, and "
            "`writingRules`, the user's rules for every document you write or "
            "revise. Only the user adds one: when a comment holds for documents "
            "in general, say in your reply that it can become a rule",
        ),
        _step(
            "expnote methodology doc show <DOC-ID|NOTE-UID|path> "
            "--annotations --json",
            "the annotated-document payload; each annotation appends "
            "address, label, scope, localNo, legacyId (DOC-0042/ANN-1; "
            "legacy ANN-0171 still resolves). Also the agent read path "
            "for Overview annotations",
        ),
        _step(
            "expnote methodology doc record <NOTE-UID> --apply",
            "register an Overview document and record its current body "
            "version (dry-run default, exit 4; idempotent); then "
            "`methodology doc annotate <ref> --body-file F --anchor-json "
            "{...} --expected-sha <sha> --apply` publishes an annotation "
            "on it (publish-on-save; decide is refused there)",
        ),
        _step(
            "expnote methodology trace <DSN-ID> --json",
            "a decision's chain: words, sources, findings, plans, dependents",
        ),
        _step(
            "expnote methodology map --json",
            "the generated mind map of records and links",
        ),
        _step(
            "expnote methodology topic show --json",
            "a topic with its documents, rounds, open decisions and raised "
            "(the records raised in it)",
        ),
        _step(
            "expnote methodology show <DOC-ID> --record --json",
            "a document's record view including records (the section-anchored "
            "decisions/questions citing it); show <ANN-ID> adds replies",
        ),
        _step(
            "expnote revision <SHA> --json",
            "a published revision's {sha, title, text, files} by hash",
        ),
        _step(
            "expnote note show <STEM> --json",
            "a note's outline, backlinks, history, sourceChanged and "
            "pendingPublication; --include-body adds the body",
        ),
        _step(
            "expnote template list --json",
            "the template catalog; template show <kind> shows one template",
        ),
        _step(
            "expnote todo edit <ID> --owner user --apply",
            "a TODO that waits on the user must be owned by the user, and its "
            "text must start with the action the user must take; hand an "
            "agent-owned TODO over this way (`todo add --owner user|agent` sets "
            "it at creation and is required for agents) once your prerequisite "
            "work is done; `--text` rewords it; manual TODOs live in a SQLite "
            "store (never hand-edit the old TODO file or the ops/todos.jsonl "
            "export)",
        ),
        _step(
            "expnote todo done <ID> --apply",
            "also `todo drop <ID> --reason <WHY>` for a TODO nobody will do "
            "(final); --expected-version N refuses a stale row; a project that "
            "still keeps TODOs in the old file refuses writes (TODO_NOT_MIGRATED) "
            "until `expnote todo migrate --apply`",
        ),
        _step(
            "expnote ev label show <EV> --json",
            "<EV>: EV-<plan id>-<n> (appendix ...-A), the record id or the stem; "
            "read-only label loop start (sha256 + publicationBaseSha256 CAS bases): "
            "`ev label set --expected-sha256 <sha256>` > re-read "
            "show > `ev label commit --expected-sha256 <sha256>`; you fill and commit "
            "the labels, each write with --authorization (the user's words, or the "
            "confirmed decision that delegates labels), and the user confirms them "
            "when reviewing the result; the user may also fill them in the GUI. "
            "Labels and observation may be published with the page: `ev publish` > "
            "`ev register` > `ev label commit` (after a returned result again, then "
            "`res submit`). No label applies: `ev label commit <EV> "
            "--not-applicable <REASON> --authorization <DECISION_ID>` (label-na)",
        ),
        _step(
            "expnote ev publish <EV> --from-file <UTF-8 Markdown> --apply",
            "images become attachments of the page (data.attachments; "
            "data.unresolvedImages lists those not found; an attached figure is "
            "replaced only by a file next to the text, else warning ATTACHMENT_KEPT), "
            "never vault files, when "
            "documents live in SQLite; split-layout publish of type "
            "evidence/evidence-appendix (res publish: type result); pass "
            "--expected-sha256 <publicationBaseSha256>; a concurrent edit "
            "returns pending: true + nextAction (note show, merge, re-read "
            "currentSha256, re-publish) -- never overwrites",
        ),
        _step(
            "expnote attach add <PAGE> <FILE>... --agent <MODEL> --apply",
            "keep the script or data behind a figure with its page (any stored page: "
            "a document, plan, exec, EV, result or analysis; 50 MB per file); the "
            "same name replaces, older page versions keep the old file; "
            "`attach list|export|remove`; `attach verify <PROJECT>` checks the stored "
            "files",
        ),
        _step(
            "expnote decision migrate-scopes --from-file <JSON> --apply",
            "manifest JSON: {decisions: {<DECISION_ID>: {scope: research|engineering, "
            "version: <int>}}, archive?: {path, sha256}}; every current decision "
            "id must be accounted for",
        ),
        _step(
            "expnote plan condition <PLAN> --deliverable <ID> --reason <WHY> "
            "--evidence <EV> --triggered --apply",
            "record a conditional deliverable outcome (--not-triggered is the "
            "default); --evidence cites reviewed EV separately from its deliverables",
        ),
        _step(
            "expnote reindex --json",
            "refresh the research index (never touches the vault); --full rebuilds",
        ),
        _step(
            "expnote doctor --json",
            "environment/hygiene checks only (never content); exit 1 on FAIL; "
            "--fix-list lists affected paths, --apply removes stale temp files",
        ),
    ],
    "lifecycle": {
        "plan": "draft > approved > running > read-out > confirmed > closed "
        "(superseded and withdrawn are terminal)",
        "exec-plan": "draft > frozen > running > done | aborted",
        "evidence": "rendered > labelled | label-na",
        "result": "draft > first-read > confirmed | superseded | withdrawn "
        "(the user returns a first-read result to draft)",
        "decision": "proposed > confirmed > superseded, or proposed > rejected",
        "gates": "plan bundle shows, per next transition, the unmet gate "
            "codes; approval needs the methodology link + "
            "prediction and a confirmed decision, running needs "
                "the frozen checklist, read-out needs "
            "completed stages and evidence reviews (an unreviewed "
                "user-review deliverable blocks with "
                "FLOW.EVIDENCE_REVIEW; remediate via `ev label show` + "
                    "`ev label commit`), confirmed needs a first-read "
            "RES, close needs a confirmed RES; Findings are optional, "
                "but one the plan produced must be resolved "
                "(a refused applied close reports "
                "error.details.reviewMarksWritten). Strict split "
                    "sequence: plan submit (with --workflow) > user "
                "approves > plan checklist > plan running > exec "
                    "freeze/run > ev register (+ ev label commit) > "
                    "exec done > res submit > user review "
                        "(pass|return) > plan confirmed > plan close.",
    },
    "idSchemes": {
        "plan": "from the profile (ids.plan_regex)",
        "decision": "<id_prefix>-<4 digit number>; legacy numbers also read as #N",
        "run": "from the profile (runs.id_regex), linked as [[run id]]",
    },
    "workflows": {
        "methodology discussion before Plan": [
            _step(
                'expnote discuss topic new 20261207_warmup-method --title "Warmup '
                'methodology" --apply',
                "Create a topic; the id is YYYYMMDD_<slug> with a real date; "
                "topic list/show inspect it.",
            ),
            _step(
                "expnote discuss read --json", "Read pending feedback and save cursor."
            ),
            _step(
                "expnote discuss doc new --topic <T> --slug <S> "
                "--title <TITLE> --from <FILE> --agent <MODEL> --apply",
                "A new main document from a scratch file with an author block; the "
                "text is stored in annotations.sqlite (doc_texts), and no Markdown "
                "document file is created on disk.",
            ),
            _step(
                "expnote discuss respond <file|-> --apply",
                "YAML replies, questions, relayed quotes, rulings and round closure; "
                "replied items are acknowledged together.",
            ),
            _step(
                "expnote methodology inbox --project <ID> --json",
                "Adopted workflow (post-adoption): inbox/read never acknowledges "
                "processed items -- there is no ack/round.basis step; follow "
                "`expnote guide methodology --json`.",
            ),
            _step(
                "expnote discuss turn check",
                "Before handing the turn back: exit 0 when the page shows this "
                "turn (documents published, brief written, answers followed up).",
            ),
            _step(
                "expnote discuss respond - --apply",
                "Terminal alternative after read (and optional find): stdin YAML "
                "with replies and relayed words; close only with round: "
                "{close: true, quote: '<USER_WORDS>'} (adopted workflow has no "
                "round.basis/ack; see `expnote guide methodology --json`).",
            ),
            _step(
                'expnote discuss relay --quote "<USER_WORDS>" --apply',
                "Record terminal words verbatim (in effect; --adds queues them for "
                "the user's review).",
            ),
            _step(
                "expnote discuss review list --json",
                "Items that need the user's review; review confirm <targets> "
                "--authorized-by '<USER_WORDS>' --apply only on the user's "
                "explicit instruction; review flag <target> --adds <TEXT>.",
            ),
            _step('expnote discuss find "<TERMS>" --json', "Search prior answers."),
            _step(
                "expnote discuss rulings --json", "Read current methodology rulings."
            ),
            _step(
                "expnote discuss map --since-round N --format json|mermaid",
                "Read map changes; use respond.map to update nodes and edges. "
                "The root's generated _expnote/ROADMAP.md holds each topic's map; "
                "CONSENSUS.md holds the rulings.",
            ),
            _step(
                "expnote discuss show <DOC-ID> --version 1 --lines 1:20",
                "Inspect immutable source with line numbers.",
            ),
            _step(
                "expnote discuss doc publish <DOC-ID> --from <NEW-FILE> --agent "
                "<MODEL> --apply",
                "A new version; doc export DOC --apply writes a document's file.",
            ),
            _step(
                "expnote discuss round open --mode documents --apply",
                "Optional opening (--note); round close --quote '<USER_WORDS>' "
                "--apply closes on the user's words.",
            ),
            _step(
                "expnote discuss import ./external-notes --topic imported --apply",
                "Preview first: atomic import preserves names and by user: passages.",
            ),
            _step(
                "expnote discuss export --topic 20261207_warmup-method --dest "
                "./external-export "
                "--include-annotations --include-revisions --apply",
                "Round-trip topic files with optional feedback and snapshots.",
            ),
            _step(
                "expnote discuss decision list --json",
                "Open decisions by round; add/answer/withdraw/rule manage them.",
            ),
            _step(
                "expnote discuss consensus",
                "The consensus record (rulings in force by category, history).",
            ),
            _step(
                "expnote discuss roadmap",
                "Subject lanes with dated steps; roadmap apply <file> edits it.",
            ),
            _step(
                "expnote discuss doc template",
                "How to write a main document: its outline, the notes on each "
                "section and the user's writing rules.",
            ),
        ],
        "first time (set up a plain local research folder)": [
            _step(
                "expnote project init --project-dir <PROJECT_DIR> "
                "--images-dir <FIGURES_DIR>",
                "dry-run: shows the profile note it would create (or reuses the "
                "one in the folder), the registry entry and the next commands; "
                "--project-dir can be the root itself or a directory under an "
                "explicitly selected --vault-root (an optional local Markdown "
                "root: a plain folder works, no .obsidian/ required -- the "
                "nearest .obsidian/ ancestor is used automatically when one "
                "exists, otherwise --project-dir itself); --images-dir is the "
                "figures folder, inside the project dir or under a shared "
                "--vault-root; --layout is 'vault' (authored notes in the "
                "project's local Markdown folder; Obsidian optional) or 'split' "
                "(drafts in a shared folder, reviewed copies published to the "
                "project folder); --id/--name default to the folder",
            ),
            _step(
                "expnote project init --project-dir <PROJECT_DIR> "
                "--images-dir <FIGURES_DIR> --apply",
                "creates the profile note if missing, registers the project and "
                "makes it active when none is; running it again changes nothing",
            ),
            _step(
                "expnote check --project <ID> --json", "FAIL 0 means the vault is sound"
            ),
            _step("expnote web", "the localhost GUI"),
        ],
        "leave the Obsidian vault (split project, pages in SQLite)": [
            _step(
                "expnote project detach <ID>",
                "dry-run: files to copy into expnote's storage, files outside the "
                "project folder that pages use, references without a file, registry "
                "and stored paths before and after, blockers; report it to the user, "
                "who decides on --apply --expected-plan-hash (web server stopped)",
            ),
            _step(
                "expnote project verify-vault <ID> --from <FOLDER>",
                "read-only: exit 0 only when expnote holds every file of the folder; "
                "only then may the user delete it",
            ),
            _step(
                "expnote project detach <ID> --undo",
                "dry-run: bind the project to the old folder again while it exists",
            ),
        ],
        "versioned split plan": [
            _step(
                "expnote plan submit <PLAN> --decision <DECISION> "
                "--workflow <JSON> --apply",
                "submit with the PLAN; --workflow JSON: {deliverables: [{id, question, "
                "files: [...], criteria, review: user|agent, "
                    "condition?}], impact?, reopen?} "
                "(at least one unconditional deliverable); review: user = the "
                "labels (or label-na) must be committed before the result is "
                "submitted, and the user confirms them with the result; review: "
                "agent = no label check at all",
            ),
            _step(
                "expnote plan checklist <PLAN> --from-file <JSON> --apply",
                "after the user's approval, freeze/map stages; --from-file JSON: "
                "{<EXEC_ID>: {stage: <name>, deliverables: [<deliverable id>...]}}",
            ),
            _step(
                "expnote plan advance <PLAN> --to running --apply",
                "check the frozen stages",
            ),
            _step(
                "expnote exec advance <EXEC> --to running --run <RUN_ID> --apply",
                "bind the linked run to the approved execution and PLAN",
            ),
            _step(
                "expnote ev register <EV> --exec <EXEC> --from-file <JSON> --apply",
                "record EV/appendices/files under the frozen "
                    "execution; --from-file JSON: "
                '{"<deliverable_id>": {"<declared file>": "<output path>"}} '
                "(result id stays the plan id; "
                "additive evidenceId is the EV record id)",
            ),
            _step(
                "expnote exec advance <EXEC> --to done --apply",
                "verify the runs and evidence",
            ),
            _step(
                "expnote res submit <RES> --deviation-impact <IMPACT> --apply",
                "after execution and EV reviews, submit RES and advance to read-out",
            ),
            _step(
                "expnote plan revise <PLAN> --from-file <FILE> --expected-sha256 "
                '<SHA256> --reason "<WHY>" --agent <MODEL> --apply',
                "change the text of an approved PLAN at any point before it is "
                "closed; in force only when the user approves the decision it "
                "creates (`approveCommand` in the output names the text they read). A "
                'flagged change (rule, table, number, ...) needs --unaffected "<WHY>" '
                "or --impact <JSON> once stages, evidence or a result exist; "
                "`expnote plan versions <PLAN>` lists the approved versions",
            ),
        ],
        "start a plan": [
            _step(
                'expnote new plan --id <PLAN_ID> --title "<TITLE>" --apply',
                "then write the body",
                available=True,
            ),
            _step(
                "expnote plan adopt <NOTE> --id <PLAN_ID> --apply",
                "alternative: start from your own draft note; completes its "
                "frontmatter, moves it to the plans folder under the plan name, "
                "follows the links and never edits the body (dry-run first; "
                "`expnote plan next-id` gives a free id)",
                available=True,
            ),
            _step(
                'expnote decision new --title "<TITLE>" --layer <LAYER> '
                '--decided "<WHAT>" --reason "<WHY>" --plans <PLAN_ID> '
                '--targets "[[<PLAN_NOTE>]]" --apply',
                "records a proposed decision; add --status confirmed "
                '--authorization "<USER_WORDS>" when the user already said yes in '
                "chat",
                available=True,
            ),
            _step(
                "expnote decision set <DECISION_ID> --status confirmed "
                '--authorization "<USER_WORDS>" --apply',
                "only after the user approved; or the user clicks in the GUI",
                available=True,
            ),
            _step(
                "expnote plan advance <PLAN_ID> --to approved "
                "--decision <DECISION_ID> --apply",
                "",
                available=True,
            ),
        ],
        "approved plan to running": [
            _step(
                "expnote next --json",
                "an approved plan always has an agent step: `plan-needs-exec` "
                "(write the exec-plan; engineering preparation never waits), "
                "`exec-awaiting-freeze` (freeze it yourself with `exec freeze "
                "<EXEC_ID> --self-approve --no-new-rules --apply` if it adds no "
                "judgement rules, otherwise propose the rules decision: new "
                "judgement rules need the user, and formal runs wait for them), "
                "`plan-prep-while-rules-pending`, then the existing steps (freeze "
                "once the user confirmed), then `plan-ready-to-run` (start runs, "
                "advance to running)",
                available=True,
            ),
        ],
        "reopen a closed plan": [
            _step(
                "expnote decision new --title <TITLE> --layer <LAYER> --decided "
                "<WHAT> --reason <WHY> --plans <PLAN_ID> --apply",
                "the user confirms a decision that concerns the plan first",
                available=True,
            ),
            _step(
                "expnote plan reopen <PLAN_ID> --decision <DECISION_ID> --apply",
                "dry-run first; a closed/confirmed plan goes back to approved, "
                "`earlier_cycle` lists the members of the finished cycle; the new "
                "cycle needs its own exec-plan and ONE new final result "
                "(`new res` ids it RES-<PLAN_ID>-cycleN) that links "
                "the earlier one(s), and passing its review then supersedes them",
                available=True,
            ),
            _step(
                "expnote plan reopen <PLAN_ID> --decision <APPROVED_DECISION> "
                "--mark-existing",
                "for a plan reopened by hand; the dry-run prints the earlier/current "
                "split (undated members need --earlier <stem>)",
                available=True,
            ),
        ],
        "run a stage": [
            _step(
                "expnote new exec --plan <PLAN_ID> --stage <STAGE> "
                "--title <TITLE> --apply",
                "write the rules section",
                available=True,
            ),
            _step(
                "expnote exec freeze <EXEC_ID> --rules-decision <DECISION_ID> --apply",
                "stores the rules hash; editing the rules afterwards needs a "
                "registered deviation",
                available=True,
            ),
            _step(
                "expnote plan advance <PLAN_ID> --to running --apply",
                "",
                available=True,
            ),
            _step(
                "register runs with the workspace commands (run add / run update)",
                "servers never write the vault",
            ),
            _step(
                "copy figures into the images directory (project show -> absImagesDir)",
                "use the profile's required prefix and a vault-unique name",
            ),
            _step(
                "expnote new ev --plan <PLAN_ID> --exec <EXEC_ID> "
                "--title <TITLE> --apply",
                "creates the evidence page and its appendix",
                available=True,
            ),
            _step("expnote check --plan <PLAN_ID> --json", "FAIL must be 0"),
        ],
        "close a plan": [
            _step(
                "expnote new res --plan <PLAN_ID> --title <TITLE> --apply",
                "creates the final result as a draft; fill it in (id RES-<PLAN_ID>, or "
                "RES-<PLAN_ID>-cycleN in a reopened plan's Nth cycle)",
                available=True,
            ),
            _step(
                "expnote res submit <RES_ID> "
                "--deviation-impact <none|weak|moderate|affects> --apply",
                "draft -> first-read with your proposed deviation impact; a running "
                "plan moves to read-out in the same write when its gates pass (one "
                "active result, every evidence page labelled or label-na), "
                "otherwise the unmet "
                "gates come back as warnings and `plan advance <PLAN_ID> --to "
                "read-out` is yours to run once they pass",
                available=True,
            ),
            _step(
                "the user reviews the result in the GUI",
                "pass (confirmed; also confirms the evidence labels it relies on) "
                "or return with remarks (back to draft: revise per "
                "the Review remarks section, then `res submit` again); CLI path "
                "`res review --verdict pass|return --authorization <USER_WORDS>` is "
                "the same verdicts, user-only -- never confirm via a decision",
            ),
            _step(
                "expnote plan advance <PLAN_ID> --to confirmed --apply",
                "after the review passed (a confirmed RES gates the close, and so "
                "does an unresolved Finding; Findings are optional; refused applied "
                "close: error.details.reviewMarksWritten); "
                "then --to closed --decision <DECISION_ID>",
                available=True,
            ),
            _step(
                'expnote plan close <PLAN_ID> --reason "<WHY>" '
                '--authorization "<USER_WORDS>" --apply',
                "the user's shortcut: records a confirmed decision and closes the "
                "plan; add --force when the final result is missing or unconfirmed "
                "(check keeps a WARN)",
                available=True,
            ),
        ],
        "write an analysis": [
            _step(
                'expnote new analysis --title "<TITLE>" --results <RES_ID> '
                "[--plan <PLAN_ID>] --apply",
                "only when the user wants one: a synthesis of confirmed results, "
                "also of several plans (repeat --results); --plan makes it belong "
                "to one plan, whose page then lists it. Read `writing` in the answer "
                "before you write: the template's notes and the user's writing "
                "rules (every `new` command gives them)",
                available=True,
            ),
            _step(
                "expnote analysis set-plan <ANALYSIS_ID> --plan <PLAN_ID> --apply",
                "sets or replaces the plan of an existing analysis, --clear removes "
                "it; an amendment (version number, text and annotations stay) that "
                "never affects the plan's status or gates",
                available=True,
            ),
        ],
    },
    "derivedTodoKinds": [
        "decision-proposed",
        "ev-unlabelled",
        "plan-awaiting-approval",
        "exec-rules-unconfirmed",
        "res-awaiting-review",
        "res-returned",
        "res-draft",
        "decision-confirmed-not-applied",
        "deviation-open",
        "plan-gate-blocked",
        "legacy-no-final-res",
        "final-res-pending",
        "decision-review-due",
        "sync-conflict-file",
        "stale-running-runs",
        "ev-unmapped",
        "plan-draft-unadopted",
        "plan-needs-exec",
        "exec-awaiting-freeze",
        "plan-prep-while-rules-pending",
        "plan-ready-to-run",
        "plan-needs-checklist",
        "plan-reopen-unmarked",
        "methodology-ruling-text",
        "methodology-decision-open",
        "methodology-decision-review",
        "methodology-batch",
        "methodology-ask",
        "discussion",
        "discussion-decision",
        "discussion-ruling-proposed",
        "discussion-ruling-confirmation",
    ],
    "jsonEnvelope": {
        "success": "{ok: true, schemaVersion, command, data, warnings, meta}",
        "error": "{ok: false, schemaVersion, command, error: {code, message, "
            "remediation, retryable, details}, warnings: []}",
        "notes": "preview/dry-run exit 4; no-op exit 0; Click "
            "parse errors exit 2 outside the "
            "envelope; project register/use/rebind are immediate (no --apply)",
    },
    "exitCodes": EXIT_CODES,
    "availability": "every writing command is a dry-run until --apply (exit 4 "
    "means nothing was written; a no-op preview/applied change exits 0); "
    "confirmations by CLI need --authorization with the user's own words "
    "(exit 7 without it); exit 5 means the note changed, was edited a moment "
    "ago or is held open: re-read and retry. JSON envelope: success "
    "{ok: true, schemaVersion, command, data, warnings, meta}; error "
    "{ok: false, schemaVersion, command, error: {code, message, remediation, "
    "retryable, details}, warnings: []}; Click parse errors exit 2 outside "
    "the envelope. Immediate setup commands (project register/use/rebind) "
    "take effect at once, without --apply.",
}


def render_research_guide() -> str:
    lines = ["expnote research guide", "", "Principles:"]
    lines += [f"- {item}" for item in RESEARCH_GUIDE["principles"]]
    lines += ["", "Discussion rules:"]
    lines += [f"- {item}" for item in RESEARCH_GUIDE["discussionRules"]]
    lines += ["", "Essential commands:"]
    for step in RESEARCH_GUIDE["essentialCommands"]:
        lines.append(f"- {step['run']}  # {step['note']}")
    lines += ["", "Lifecycle:"]
    lines += [f"- {k}: {v}" for k, v in RESEARCH_GUIDE["lifecycle"].items()]
    lines += ["", "Id schemes:"]
    lines += [f"- {k}: {v}" for k, v in RESEARCH_GUIDE["idSchemes"].items()]
    for name, steps in RESEARCH_GUIDE["workflows"].items():
        lines += ["", f"Workflow: {name}"]
        for number, step in enumerate(steps, start=1):
            tag = "" if step["available"] else " [not implemented yet]"
            note = f"  # {step['note']}" if step["note"] else ""
            lines.append(f"{number}. {step['run']}{note}{tag}")
    lines += [
        "",
        "Derived TODO kinds: " + ", ".join(RESEARCH_GUIDE["derivedTodoKinds"]),
    ]
    lines += ["", "JSON envelope:"]
    lines += [f"- {k}: {v}" for k, v in RESEARCH_GUIDE["jsonEnvelope"].items()]
    lines += ["", "Exit codes:"]
    lines += [f"- {code}: {meaning}" for code, meaning in EXIT_CODES.items()]
    lines += ["", RESEARCH_GUIDE["availability"]]
    return "\n".join(lines)
