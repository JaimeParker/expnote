(en-documents-and-rounds)=

# Discussion topics and rounds

A **Methodology topic** is a dated conversation container for Methodology
rounds and documents. It is useful when a discussion needs a stable place and
a sequence of versions. You meet it before a Plan, when the question is still
being discussed.

Its id has the form `YYYYMMDD_slug`, for example
`20260105_trpo-to-ppo`. A topic is **not** a research question. A question is a
separate `QST-` record.

```text
Methodology topic                 Run Registry topic
20260105_trpo-to-ppo             260703-StackCube-SAC
conversation + rounds + documents groups of Run records
discussion method, not a run       experimental grouping, not a conversation
```

The two kinds are separate. See {doc}`/concepts/run-registry` for the Run
Registry.

## Create topics and open or close rounds

Use the canonical `expnote methodology ...` commands:

```bash
expnote methodology topic new 20260105_trpo-to-ppo \
  --title "TRPO to PPO" --apply
expnote methodology round open --project ppo \
  --topic 20260105_trpo-to-ppo --mode documents \
  --note "Baseline comparison"
expnote methodology round close --project ppo \
  --topic 20260105_trpo-to-ppo --agent <model> \
  --quote "Close this round" --apply
expnote methodology round list --project ppo
```

A topic is created with `topic new`. Opening a round establishes the current
packet; without `--round`, a document enters the open round. Closing a round
requires the user's words and commits the close. The next round is opened
explicitly.

The `--mode` option describes how the round is conducted:

- `documents` is a round where the agent and user publish or revise
  Methodology documents and annotations.
- `terminal` is a question-and-answer round handled in the terminal.

Both rounds in the sample use `documents` mode: topic `20260105_trpo-to-ppo`
has its closed round 1 with `DOC-0001` and `DOC-0002`, and topic
`20260119_clip-vs-kl` ("Epsilon or KL-penalty") has an open round with
`DOC-0003`.

## Documents and versions

Documents give the discussion a readable, reviewable artifact. A topic holds two
things:

- a **main document** is what you read and annotate: a finding, a design, the
  state of the method. A round can have any number of them.
- a **supplement** supports one main document: a literature reading, a check, a
  derivation. It is published with `--supplement FILE`, is listed under its main
  document and is addressed through it (`DOC-0042/S01`).

A main document has a `DOC-` number, slug, title, topic and round.
Publishing stores the document body and an immutable version in the
Methodology SQLite store. Publishing v2 leaves v1 readable and citable.

```bash
expnote methodology doc new --project ppo --agent analyst-model \
  --from notes/update-rule.md --slug update-rule \
  --title "Update rule" --topic 20260105_trpo-to-ppo --apply
expnote methodology doc publish DOC-0001 --project ppo --agent analyst-model \
  --from notes/update-rule-v2.md --note "Rewrite for both arms" --apply
expnote methodology doc show DOC-0001 --version 2 --lines
expnote methodology doc versions DOC-0001
expnote methodology doc diff DOC-0001 --from 1 --to 2
```

Editing a Markdown file on disk does not publish a new version. Export and
promotion are separate file-producing acts.

## Export bundle

`expnote methodology export --apply` writes the whole bundle to the configured
export directory. `expnote methodology export --topic R --dest DIR --apply`
uses the topic/destination form for selected scope. The bundle contains
`METHODOLOGY.md`, `records.jsonl`, documents, versions, annotations and
checksums.

Promotion is different: `expnote methodology promote --apply` copies the main
documents of a closed round (the ones you choose when it has several) into the research folder. It is a **user-only** act in the interactive
terminal or Web UI. An agent must not run or work around it.

## Annotations

Annotations keep a user's feedback anchored to a specific document version:
highlighted text, an anchor and the user's note remain attached to what they
read. Publishing annotations creates batches for the agent. See
{doc}`/concepts/annotations` for addresses, categories, outcomes and delivery.
