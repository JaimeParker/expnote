(en-tutorial-agent-round)=

# One Human–Agent round

This tutorial is one complete collaboration turn at expnote's methodology
workbench, from "your turn" to "your turn". It is written for the agent, and for
the researcher who wants to know exactly what the agent does with a click.

**Audience:** agents that run methodology turns; researchers who work with them.
**Time:** 10–15 minutes.

The rule that shapes everything: **a turn ends on the page.** The user reads the
Web UI, not a terminal transcript. So every turn publishes its documents, records
what it found in a brief, and checks that the page is current before handing
back.

The setting is the sample's second topic, *Epsilon or KL-penalty*: one open round,
`DOC-0003` (the literature notes), `DSN-0002` (*which arm does the next
comparison run?*), and `RUL-0003` waiting for the user's approval. Start it once:

```console
$ expnote demo init
sample ready: <data home>/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
```

## Step 1 — Read the inbox

`inbox` is read-only and tells you what waits at the start of the turn: open batch
instructions, `uninstructed` batches, the user's words recorded since `--since`,
and the records under review.

```bash
expnote methodology inbox --project ppo --since 4 --json
```

On the sample this returns one answer and one review item, with `cursor` `5`:

| Field | What it holds |
|---|---|
| `answers` | the user's acts after the cursor, each with its `quote` or `choice`, `wordsId`, and the `acts` it settled |
| `batches` | published batches whose instruction is open, with their annotations and the option the user chose |
| `uninstructed` | batches published without an instruction; ask the user, then record it |
| `review` | records marked for review, for example `DSN-0001` pushed back by the confirmed `RES-PLAN-001` |
| `cursor` | the highest `wordsId` delivered; pass it as `--since` next turn |

An `uninstructed` batch is not an instruction. Ask the user which option they
meant, then record their answer with `methodology batch instruct BAT-…
--action rewrite|research|free|record-only` and their own words in `--quote` or
`--choice`. Never pick the option yourself.

## Step 2 — Deliver what the batch asked for

```{note}
The sample has no open batch yet, so this step continues the story: it assumes
you annotated `DOC-0003` and published that batch with the *research* option, and
that your project assigned the batch `BAT-0002` and the new document `DOC-0004`.
```

`methodology batch-actions list` shows the dialog's options. A `research`
instruction ("write the next document") is delivered with `doc new --for-batch`; a
`rewrite` instruction with `doc publish --for-batch` on the batch's own document.

Write the text to a scratch file first. The store keeps the text; no file appears
in the topic folder until someone runs `doc export`. Every document starts with an
author block:

```bash
cat > /tmp/epsilon-sketch.md <<'NOTE'
# Epsilon sweep: plan sketch

> - Model: example-agent
> - Dispatcher: main
> - Date: 2026-12-10
> - Status: draft

## 1 Question

Does one clip range hold the trust-region target across both seeds?
NOTE

expnote methodology doc new --from /tmp/epsilon-sketch.md --kind report \
  --slug epsilon-sketch --title "Epsilon sweep: plan sketch" \
  --for-batch BAT-0002 --agent example-agent --apply
```

The command assigns the next number and path itself (`DOC-0004`,
`reports/02_epsilon-sketch.md` in this topic) and infers the topic because exactly
one topic has an open round. Do not name a path or a number: a document is a
stored text with a version history, not a file you place.

## Step 3 — Write the turn's `respond` file

One YAML file carries the whole turn: the user's acts you transcribe, your new
records, the links between them, the deliveries, and the brief. In this turn you
answered `DSN-0002` in the terminal, so the file records the answer under
`answers`; the document was published for the batch, so `deliver` names it.
Nothing is written unless the whole file validates.

```yaml
cursor: 5
answers:
  - decision: DSN-0002
    option: eps3
    quote: "Run the epsilon sweep next; three ranges is enough."
records:
  - question:
      text: "Does one clip range hold the trust-region target across both seeds?"
      raised_in: DOC-0003
  - risk:
      statement: "Three clip ranges may all cross the trust-region target on the second seed."
      fallback: "Fall back to the KL-penalty variant."
      depends_on: DSN-0002
links:
  - [QST-0003, depends-on, DSN-0002]
deliver:
  - batch: BAT-0002
    doc: DOC-0004
    note: "Epsilon sweep plan sketch, written from the literature notes."
brief:
  model: example-agent
  body: |
    The literature notes are in and the arm question is answered: the sweep runs
    next. The sketch raises the seed question and the fallback risk. Next: link
    PLAN-002 to DSN-0002 with a prediction, then run the two arms.
```

What each key is for:

| Key | Content |
|---|---|
| `answers` | the user's acts with `quote` or `choice`, verbatim. An act the user did on the page arrives through `inbox`; do not record it again here |
| `records` | your records, one kind per item: `question`, `risk`, `finding`, `ruling`, `decision`, `source`, `no_consequence`, `flag`, `default`. A record may carry `key:`, and later items name it `@key` |
| `links` | `[SRC, REL, DST]` between records, using the relations the store allows (`supports`, `contradicts`, `tests`, `produced`, `supersedes`, `depends-on`, `raised-in`) |
| `deliver` | `{batch, doc, note}` for a published document, or `{batch, records, note}` for records that answer a `free` instruction |
| `brief` | what you found this turn, at most 2000 characters; the page shows it first |

The user's words are the one thing you never invent. A `quote` is the sentence
they typed, byte for byte, in their language: not completed, not translated, not
tidied into an option label. If you cannot quote them, the act waits.

## Step 4 — Dry run, then apply

Every write previews by default. Exit status `4` means "valid, nothing written
yet":

```console
$ expnote methodology respond /tmp/turn.yaml --project ppo --agent example-agent
{
  "dryRun": true,
  ...
  "written": { "answers": [{"outcome": "decided", ...}], "records": [...], "links": [...] }
}
$ echo $?
4
```

Read `written`: it names every record the file would create, in order. If a link
is refused, the error names the pair of kinds the relation does not join, and
nothing is written. Then apply the same file:

```bash
expnote methodology respond /tmp/turn.yaml --project ppo --agent example-agent --apply
```

`--agent` is how the store knows the actor; `user`, `web`, and `system` are
refused, so a record can never claim to be the user. With `--apply` the answer
settles at once (there is no later confirmation step), `QST-0003` and `RSK-0002`
exist, `BAT-0002` is delivered and closed, and the brief becomes the topic's
latest.

## Step 5 — Check the turn

```console
$ expnote methodology turn check --project ppo
<topic>: the page is up to date
```

`turn check` is read-only and exits `1` with findings. Each finding names the
repair:

- `UNPUBLISHED_DOCUMENTS` — a file in the topic folder looks like a document but
  is not tracked; publish it or move it out.
- `ANSWER_NEEDS_FOLLOW_UP` — the user answered a Decision and neither a Ruling
  came from the answer nor a reply sits under the Decision.
- `USER_ITEMS_UNREPLIED` — the user's items in the open round still wait for you.
- `NO_BRIEF_SINCE_USER_ACTIVITY` — the user acted after your last brief.

Fix what it reports and run it again. A turn is not finished while the check has
findings.

## Step 6 — Hand back

```console
$ expnote next --project ppo --owner user
1. [plan-awaiting-approval] draft plan PLAN-002 waits for a decision: PPO-DEC-0004
2. [decision-proposed] PPO-DEC-0004 is proposed and waits for the user
3. [discussion-ruling-confirmation] Approve PLAN-001
...
waiting on agent: 0 item(s)
```

`next --owner user` lists the user's queue in order, each item naming the record
that needs them. It reads the plans and the decision log; the methodology records
are the methodology page's queue instead, so `RUL-0003` and `DSN-0002` wait for the
user at `#/p/ppo/methodology`, not in this list. Run `expnote next --project ppo`
without `--owner` to see what still waits on you. The hand-back is done when the
user's queues and the page agree: documents published, brief stored, decisions
open, and `turn check` clean.

## What the agent never does

| Never | Why |
|---|---|
| Approve a Ruling, answer a Decision, agree a term, or close a round on your own judgement | these are the user's acts; record them only with the user's words |
| Run `methodology promote --apply` | promoting a round into the vault is the user's act, and only from an interactive terminal or the Web UI |
| Pick an option for an `uninstructed` batch | ask the user, then `batch instruct` |
| Edit a tracked document file and expect the store to notice | the store keeps the text; a new version comes from `doc publish DOC --from FILE` |
| Take "no reply" as consent | silence settles nothing |

## Where to read more

- {doc}`../guides/discussion-agent-guide` — the complete command reference for this
  workflow, including batches, rulings, and the export bundle.
- {doc}`../guides/agent-protocol` — the same rules as an operating protocol.
- {doc}`../concepts/documents-and-rounds` — documents, versions, batches, and
  annotations.
- {doc}`../concepts/methodology-records` — the record kinds and the link rules.
- {doc}`research` — the same loop from the researcher's side.
