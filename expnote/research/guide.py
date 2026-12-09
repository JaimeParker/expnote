"""`guide research`: the agent workflow of the research layer (design section 6.6)."""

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
        "Full agent guide: docs/guides/discussion-agent-guide.md.",
        "Topic → Round (terminal | documents) → Document; a documents round has "
        "exactly one summary (revise it with doc publish --from: a new version); "
        "a terminal round has none.",
        "Documents loop: discuss read --json → discuss doc new|publish --from "
        "<scratch file> --apply → discuss respond <file> --apply (with cursor and "
        "ack: upto).",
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
        "--agent <model> --apply, or respond round: {close: true, quote: ...}.",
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
        "discuss ruling supersede OLD --by NEW --authorized-by '<their words>'.",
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
        "Web UI draft → publish; drafts block writes rather than disappear. "
        "Open feedback carries forward across versions; read never acknowledges "
        "it. SQLite holds documents and feedback; the root's "
        "_expnote/FEEDBACK.md is the generated readable export (generated files "
        "live only in the discussions root's _expnote/, never in a topic folder).",
        "Writes preview with exit 4 until --apply.",
    ],
    "principles": [
        "Markdown notes in the vault are the truth for plans, evidence and results; "
        "decisions are records in a SQLite store outside the vault (text never "
        "changes: supersede instead) with a JSONL backup export in the vault, and "
        "manual TODOs likewise (todos.sqlite, export ops/todos.jsonl); the "
        "index is rebuildable and lives outside the vault",
        "Every command takes --project ID (default: the active project) and --json",
        "--json prints one envelope: ok, schemaVersion, command, data, warnings, meta",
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
        "The GUI supports discussion draft annotations and batch publishing, "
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
            "external import/export and published feedback; read never acknowledges, "
            "ack is explicit; mutations require --apply",
        ),
        _step("expnote next --json", "what is actionable now, with exact commands"),
        _step(
            "expnote plan bundle <PLAN_ID> --json",
            "one call: plan, gates, decisions, exec-plans, evidence, results, "
            "related notes, runs, open items, findings; --max-bytes spills big "
            "bundles to a file and returns meta.spillFile and meta.nextCursor",
        ),
        _step("expnote check --json", "FAIL must be 0 before handing work over"),
        _step(
            "expnote search <QUERY> --json",
            "full-text (3+ characters) or substring (shorter) search with "
            "--type/--plan/--status/--linked-to/--backlinks-of/--images",
        ),
        _step("expnote todo list --json", "derived and manual TODOs, user items first"),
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
    ],
    "lifecycle": {
        "plan": "draft > approved > running > read-out > confirmed > closed "
        "(superseded and withdrawn are terminal)",
        "exec-plan": "draft > frozen > running > done | aborted",
        "evidence": "rendered > labelled | label-na",
        "result": "draft > first-read > confirmed | superseded | withdrawn "
        "(the user returns a first-read result to draft)",
        "decision": "proposed > confirmed > superseded, or proposed > rejected",
        "gates": "plan bundle shows, per next transition, the unmet gate codes",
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
                "expnote discuss doc new --topic <T> --kind report --slug <S> "
                "--title <TITLE> --from <FILE> --agent <MODEL> --apply",
                "A new document from a scratch file with an author block; the text "
                "is stored, no file is written.",
            ),
            _step(
                "expnote discuss respond <file|-> --apply",
                "YAML replies, questions, relayed quotes, rulings and round closure; "
                "replied items are acknowledged together.",
            ),
            _step(
                "expnote discuss ack --upto <cursor> --apply",
                "Acknowledge processed items that needed no reply.",
            ),
            _step(
                "expnote discuss turn check",
                "Before handing the turn back: exit 0 when the page shows this "
                "turn (documents published, brief written, answers followed up).",
            ),
            _step(
                "expnote discuss respond - --apply",
                "Terminal alternative after read (and optional find): stdin YAML "
                "with replies, relayed words and ack: upto; close only with "
                "round: {close: true, basis: 'relayed[0]'}.",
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
                "expnote discuss summary scaffold --write <NN_summary.md>",
                "Paper-style outline with the round's reports under Materials; "
                "summary check reports missing or out-of-order sections.",
            ),
        ],
        "first time (set up a vault project)": [
            _step(
                "expnote project init --project-dir <PROJECT_FOLDER_IN_VAULT> "
                "--images-dir <FIGURES_FOLDER_IN_VAULT>",
                "dry-run: shows the profile note it would create (or reuses the "
                "one in the folder), the registry entry and the next commands; the "
                "vault root is the nearest folder with .obsidian/ (--vault-root "
                "overrides); --id/--name default to the folder",
            ),
            _step(
                "expnote project init --project-dir <PROJECT_FOLDER_IN_VAULT> "
                "--images-dir <FIGURES_FOLDER_IN_VAULT> --apply",
                "creates the profile note if missing, registers the project and "
                "makes it active when none is; running it again changes nothing",
            ),
            _step(
                "expnote check --project <ID> --json", "FAIL 0 means the vault is sound"
            ),
            _step("expnote web", "the localhost GUI"),
        ],
        "versioned split plan": [
            _step(
                "expnote plan submit <PLAN> --decision <DECISION> "
                "--workflow <JSON> --apply",
                "submit questions, files, review criteria and any impact with the PLAN",
            ),
            _step(
                "expnote plan checklist <PLAN> --from-file <JSON> --apply",
                "after the user's approval, freeze and map the execution stages",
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
                "record EV, appendices and delivered files under the frozen execution",
            ),
            _step(
                "expnote exec advance <EXEC> --to done --apply",
                "verify the runs and evidence",
            ),
            _step(
                "expnote res submit <RES> --deviation-impact <IMPACT> --apply",
                "after execution and EV reviews, submit RES and advance to read-out",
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
                "active result, every evidence page labelled), otherwise the unmet "
                "gates come back as warnings and `plan advance <PLAN_ID> --to "
                "read-out` is yours to run once they pass",
                available=True,
            ),
            _step(
                "the user reviews the result in the GUI",
                "pass (confirmed) or return with remarks (back to draft: revise per "
                "the Review remarks section, then `res submit` again); never "
                "confirm it through a decision",
            ),
            _step(
                "expnote plan advance <PLAN_ID> --to confirmed --apply",
                "after the review passed; then --to closed --decision <DECISION_ID>",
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
        "plan-reopen-unmarked",
    ],
    "exitCodes": EXIT_CODES,
    "availability": "every writing command is a dry-run until --apply (exit 4 "
    "means nothing was written); confirmations by CLI need --authorization with "
    "the user's own words (exit 7 without it); exit 5 means the note changed, was "
    "edited a moment ago or is held open: re-read and retry",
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
    lines += ["", "Exit codes:"]
    lines += [f"- {code}: {meaning}" for code, meaning in EXIT_CODES.items()]
    lines += ["", RESEARCH_GUIDE["availability"]]
    return "\n".join(lines)
