# Agent protocol

The contract between the model that runs expnote and the person it works for.
Everything here is observable from the command line; the long-form reference is
`docs/guides/discussion-agent-guide.md`, which also documents the pre-adoption
(`discuss`) model and every `respond` key.

## Who may do what

| Act | Who | How |
| --- | --- | --- |
| Propose a Ruling, agree a term, propose a working agreement | agent | `ruling propose`, `glossary` / `agreement propose` |
| Record a Decision, Question, Finding, Risk, source, link | agent | `decision new`, `question new`, `finding add`, `risk add`, `source add`, `link add` |
| Record what a plan tests, or that the user asked for it | agent | `plan link`, `plan request` |
| Deliver a batch of annotations or a document | agent | `doc new --for-batch`, `doc publish --for-batch`, `batch deliver` |
| Answer a Decision, approve or reject a Ruling text, agree or retire a term or agreement, drop a Question, close a round, adopt a project | **user only** | on a page, or the agent relays their words verbatim |
| Promote a closed round into the vault | **user only** | `methodology promote --apply` in an interactive terminal, or *Promote to vault* on the page |

An agent never promotes, never confirms for the user on its own judgement, and
never turns silence into consent.

## The envelope, `--json` and `--apply`

- Add `--json` when you parse output. Every command answers the same envelope:
  `ok`, `command` (the group you invoked, `methodology …` or `discuss …`),
  `data`, `warnings`, `error` and `meta`. See {doc}`../reference/json-envelope`.
- **Every write previews.** Without `--apply` the command runs on a copy of the
  store, prints the same `data` with `"applied": false` and exits **4**. Nothing
  is written. With `--apply` it commits, appends the audit event to
  `events.jsonl`, refreshes the generated files and exits 0.
- A write that finds a problem in the request itself exits **2** without a dry
  run.
- `meta.ingested` is gone; a file edited on disk is not read back as feedback.
  `read` and `turn check` only warn `DISCUSS_EXTERNAL_EDIT`.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | ok |
| 1 | findings (`check` found a FAIL) |
| 2 | usage, or a request the rules refuse |
| 3 | not found |
| 4 | dry run with pending changes |
| 5 | conflict or refused (gates, stale stores, archived rows) |
| 6 | environment (vault unreachable, missing dependency) |
| 7 | the user's words are missing or do not match |

The full list of codes is in {doc}`../reference/errors-and-exit-codes`. A refused
write names the code and a `remediation`; follow it instead of retrying blindly.

## Naming yourself

An agent act names the agent:

```bash
expnote methodology decision new --title "Update rule" --question "Which update rule?" \
  --option clip="A clipped surrogate" --option trpo="A KL-constrained step" \
  --agent model-name --apply --json
EXPNOTE_ACTOR=agent:model-name expnote methodology link add ... --apply
```

`--agent` wins over the environment. The stored author is `agent:<model>`. The
names `user`, `web` and `system` and look-alikes (full-width letters, zero-width
characters, surrounding `.`, `_`, `-`) are refused with `USAGE_BAD_ACTOR`
(exit 2). A user act given to an agent-only command is `USAGE_AGENT_ACT`.

## The user's words

A user act takes **exactly one** of three flags:

```bash
expnote methodology decision answer DSN-0001 --option clip \
  --quote "Use the clipped surrogate, with TRPO as the other arm." --apply --json
expnote methodology ruling approve RUL-0001 --text-id 4 \
  --choice-file /tmp/choice.json --apply --json
```

- `--quote` is the sentence the user typed: verbatim, in their language, not
  completed, translated, shortened or paraphrased. A free-text answer is a quote
  even when it happens to match an option. Use single quotes around the value when
  it contains `$` or backticks.
- `--choice` / `--choice-file` is a dialog you actually showed, as JSON:
  `{"question": …, "description": …, "shown": [{"label": …, "description": …,
  "act": …}, …], "selected": …}`. `act` is `approve`, `reject`,
  `approve_blueprint`, `reject_blueprint`, `answer`, `agree`, `retire`, `drop`,
  `reopen`, `close`, `request`, `adopt` or `set`, depending on the act.
- None of the three is `USER_WORDS_REQUIRED`, exit **7**.
- `selected` must be an option the dialog showed, standing for this act:
  otherwise `CHOICE_MISMATCH` (7). The record the act is about must be named in
  the dialog — by id or by its text — and the acted-on text (a Ruling's pending
  text, a term's definition) must appear whole: otherwise `CHOICE_TEXT_MISMATCH`
  (7). Answering a Decision that supersedes a user-decided one whose id your
  words do not name is `SUPERSEDE_NOT_SHOWN` (7).
- Two of the three flags is `USAGE_BAD_OPTION`.

You never put your own wording in `--quote`, never reshape a free sentence into a
choice, and never present an act you performed as the user's click: the audit
line records `agent-for-user` when you relay.

## A turn, in order

```bash
expnote methodology inbox --json          # what waits: batches, answers, review items
expnote methodology status --json         # adoption details and counts
expnote methodology doc new  --topic TOPIC --kind report --slug SLUG \
  --title "TITLE" --from /tmp/report.md --for-batch BAT-0007 --agent model-name --apply
expnote methodology respond /tmp/round.yaml --apply --json
expnote methodology turn check --json     # exit 0 when the page is current
```

1. **`inbox`** (read only) is the slim shape: `asks` (the user's questions asked
   while reading), each open batch with what it asks (`request` or `action`), its
   annotations as `{addr, section, lines, quote, body}`, and the exact `close`
   command with `--project`, `--agent` and `--apply`, uninstructed batches, the
   user's answers since your cursor, and records under review. `--full` gives
   every field of each batch and ask. `reviewInProgress` holds annotations the
   user saved but has not sent: reply to discuss them, do not revise for them
   until they arrive in a batch. `agentThreads` holds threads other agents opened
   on methodology documents that wait for you: reply, nothing to deliver.
2. **Deliver what was asked.** `doc publish DOC --from FILE --for-batch BAT` for a
   new version of the batch's document, `doc new … --for-batch BAT` for a new
   document of its topic, `batch deliver BAT --records DSN-0012 --note "…"` for
   `free` instructions that ask for records, `batch deliver BAT --ack --note "…"`
   for a batch that asks you to read it (a publish request also closes on any of
   these). A delivery of the wrong kind is `BATCH_DELIVERY_MISMATCH`; a batch
   with no instruction is `BATCH_UNINSTRUCTED`. `record-only` never waits for
   you. An ask is answered with `methodology reply <addr> --body-file F --agent
   M --apply`.
3. **`respond`** applies one YAML file in one transaction, validated whole on a
   copy first: one bad item means nothing is written.
4. **`turn check`** reports what the page still lacks; fix it before handing back.

### The `respond` file

```yaml
records:
  - decision:
      title: "Update rule"
      question: "Which update rule does the first comparison test?"
      options:
        - {label: clip, text: "A clipped surrogate with a trust-region target"}
        - {label: trpo, text: "A KL-constrained trust-region step"}
      recommend: clip
  - finding:
      statement: "The clipped arm stays inside the trust-region target on the toy task."
      grade: toy
      sources:
        - {kind: plan-material, planPart: analysis, target: "ppo-runs:t2p-analysis"}
      supports: DSN-0001
links:
  - [FND-0001, supports, DSN-0001]
answers:
  - {decision: DSN-0001, option: clip, quote: "Use the clipped surrogate for the first comparison."}
deliver:
  - {batch: BAT-0007, doc: DOC-0004, version: 2, note: "rewrote section 2"}
  - {batch: BAT-0008, ack: true, note: "read both comments"}
brief:
  model: model-name
  body: |
    The update-rule decision is recorded. One question waits on you.
```

- `answers` carries the user's words per act (`quote` or `choice`), exactly as
  above.
- An item may carry `key: <name>`; later items, links and answers name it
  `@<name>`.
- **After adoption** the old keys `rulings`, `decisions`, `relayed`, `settle`,
  `ack`, `map`, `roadmap`, `replies`, `questions` and `round.basis` are refused
  with `USAGE_RETIRED_KEY` (2): a Ruling or a Decision belongs in `records`, the
  user's acts in `answers`, and a reply to a comment becomes a new document
  version.
- A YAML file that gives one key twice, or one spelling as two types, is refused
  as a whole (`USAGE_DUPLICATE_KEY`); a directory, FIFO or device is
  `USAGE_NOT_A_FILE`; bytes that are not UTF-8 are `USAGE_NOT_UTF8`.
- In double-quoted YAML strings a backslash is an escape, so write LaTeX in single
  quotes or in a block scalar.

### Ending the turn

Before you hand back, the page must already show what you found:

- publish every document you wrote;
- put the turn's result in `brief` (at most 2000 characters: what you found, what
  the user should look at);
- reply under every decision the user answered with a question, or reopen it;
- run `turn check` and fix what it reports — `UNPUBLISHED_DOCUMENTS`,
  `ANSWER_NEEDS_FOLLOW_UP`, `USER_ITEMS_UNREPLIED`, `NO_BRIEF_SINCE_USER_ACTIVITY`.

## The plan loop

A plan is approved only after it records what it tests, or that the user asked
for it:

```bash
expnote methodology plan link PLAN-001 --tests DSN-0001 \
  --prediction "PPO-clip stays within the seed spread of TRPO." --agent model-name --apply
expnote methodology plan request PLAN-002 --quote "try the epsilon sweep next" \
  --agent model-name --apply
```

- `expnote plan submit` and `plan advance --to approved` refuse without that
  record: `LOOP.PLAN_UNLINKED` (exit 5), remediation `plan link` or `plan
  request`. These commands live under `expnote methodology`, not `expnote plan`.
- A plan exempted at the schema-14 migration keeps its old workflow and refuses
  both (`PLAN_EXEMPT`).
- `plan request` records the user's request; tests and prediction are optional for
  a user-requested plan and are recorded under your name when you give them.

An approved plan is never edited in place. Propose a new version and let the user
approve it; until then the approved text stays in force:

```bash
expnote plan revise PLAN-001 --from-file body.md --expected-sha256 <sha256> \
  --reason "the seed count was wrong" --agent model-name --apply
```

If expnote flags the change (a rule, table, number, comparison, name or rule section) after
work has started, add `--unaffected "<why>"` or `--impact <json>`
({ref}`en-state-machines`). Show the user the printed diff. When they agree, run the
printed `approveCommand` with their words: it names the text they read, and fails if
that text was replaced.

When the result analysis is confirmed (`expnote res review --verdict pass
--apply`), expnote writes review marks on the tested records and moves decided
Decisions to *under review*. A crash between the two steps leaves
`LOOP.REVIEW_MARK_MISSING` (FAIL in both checks): repair it with

```bash
expnote methodology review --sync --apply --agent model-name
```

Record what the plan found with a source that cites the plan's result note or a
linked analysis (`FINDING_NEEDS_PLAN_SOURCE` otherwise):

```bash
expnote methodology finding add --plan PLAN-001 \
  --statement "PPO-clip matches TRPO within the seed spread on the toy task." \
  --grade toy \
  --source "{\"kind\": \"plan-material\", \"planPart\": \"analysis\", \"target\": \"ppo-runs:t2p-analysis\"}" \
  --supports DSN-0001 --agent model-name --apply
```

Closing a plan then has three gates:

| Code | Gate |
| --- | --- |
| `LOOP.PLAN_UNLINKED` | a non-exempt plan with no link record |
| `LOOP.NO_FINDING` | a plan with a `tests` link and no Finding from its result |
| `LOOP.FINDING_UNRESOLVED` | a produced Finding not linked to the method and not marked no-consequence |

`--force` skips the lifecycle gates, never this one. Link the Finding with
`supports`/`contradicts`, or a `raised-in` Decision/Question/Risk, or mark it
`finding no-consequence --reason` when the run taught nothing about the method. A
user-requested plan without tests may close without a Finding and only gets the
WARN reminder `LOOP.USER_PLAN_REMINDER`. A refused close may already have written
review marks; the error says so in `details.reviewMarksWritten`.

## Reading state, finding work

```bash
expnote methodology status --json            # counts, adoption details
expnote methodology inbox --json             # start of a turn
expnote methodology decisions --json         # also questions, risks, agreements, ruling list
expnote methodology show DSN-0001 --record   # one record, old ids included
expnote methodology trace DSN-0001 --depth 2 # words, sources, Findings, plans, dependents
expnote methodology map --format json        # nodes and edges from the live links
expnote methodology check --json             # structure and source checks, exit 1 on FAIL
expnote next --owner user --json             # what the user must do
expnote next --owner agent --json            # your own queue, with commands
```

Read methodology records with commands, never by grepping files: document texts
live in SQLite, and only explicit `doc export`, `methodology export` or
user-only `promote` write a readable file ({doc}`/start/faq`).

## Documents

```bash
expnote methodology doc new --topic TOPIC --kind report --slug SLUG \
  --title "TITLE" --from /tmp/report.md --agent model-name --apply
expnote methodology doc publish DOC-0012 --from /tmp/report-v2.md --agent model-name --apply
expnote methodology doc show DOC-0012 --version 2 --lines 1:40
expnote methodology doc export DOC-0012 --dest /tmp/out --apply
```

`doc export` writes a single document file (readable files also appear via
`methodology export` or user-only `promote`), and it refuses a
file changed there since expnote wrote it (`EXPORT_DIVERGED`) unless `--force`.
After a downgrade, `doc write-revisions --apply` writes `revisions/<sha>.md` for
stored texts that lack one, which older code needs.

## See also

- Record kinds and links: {doc}`../concepts/methodology-records`.
- Every flag: {doc}`../reference/cli`.
- The same loop described for the person at the browser: {doc}`web-ui-research`.
