(en-concept-annotations)=

# Annotations
Annotations keep a user's words attached to exactly what they read in a
Methodology document. Use them when a paragraph, heading or phrase needs
feedback that should survive a rewrite.

You meet annotations while reviewing a discussion document or an Overview
page for a Plan, Evidence, Result or Analysis. A published annotation remains
anchored to its document version, so later drafts do not silently move or erase
the user's comment.

## Addresses

A document annotation uses `DOC-0042/ANN-1`. A topic-level annotation, with no
document, uses `topic:<topic-id>/ANN-3`, for example
`topic:20260105_trpo-to-ppo/ANN-3`. The local number belongs to that address
scope. The legacy bare `ANN-` key remains resolvable.

## Your side in the Web UI

Open a document version in the Methodology reader, select the text you mean,
write a comment and choose a category. The category tells expnote what kind
of response you are asking for:

- `read`: you want the agent to read and acknowledge the point;
- `dispatch`: you want the agent to do the described work;
- `revise`: you want a new version of the same document;
- `note`: you are keeping a note that requires no delivery.

Then publish the selected annotations. The publish dialog collects the
**request/intent** for the batch. `comment` asks for a response, `question`
asks for an answer, `revision` asks for a changed draft, and `research` asks
for investigation that may produce a document or records. The user can choose
no work with the `note` category.

Publishing creates a `BAT-` batch and a delivery instruction. The text and
version anchor stay immutable; changing the document requires a new version,
not an edit of the old annotation.

## Categories, intents and outcomes

The three fields answer different questions.

| Field | Set by | When | Allowed values |
| --- | --- | --- | --- |
| Category | the user | On each draft annotation | `read`, `dispatch`, `revise`, `note` |
| Intent/request | the user in the publish dialog | When annotations become a batch | `comment`, `question`, `revision`, `research`, or `free`/`record-only` where offered |
| Outcome | the agent | After reading or fulfilling the item | `ack`, `answered`, `revised`, `researched`, `needs_review`, `linked` |

Category is the fixed meaning of the item. Intent tells the agent how the
batch should be handled. Outcome records what actually happened. `needs_review`
means the agent could not complete the item and needs your attention;
`linked` alone never fulfills a question or research request.

## Agent delivery workflow

After you publish, the agent consumes the work through the Methodology inbox.
The following commands carry the response back while preserving the audit trail.

The agent:

1. reads open work in `expnote methodology inbox`;
2. delivers work with `expnote methodology batch deliver BAT-... --apply`;
3. replies with a body file and an outcome:
   `expnote methodology reply DOC-0042/ANN-1 --body-file reply.md --outcome revised --outcome-doc DOC-0042 --outcome-version 2 --agent agent:<model> --apply`;
4. confirms an already delivered answer with
   `expnote methodology confirm-delivered DOC-0042/ANN-1 --agent agent:<model> --apply`.

Workflow-v2 replies mark an annotation `answered` pending confirmation.
`confirm-delivered` settles it as the agent's delivery confirmation, not as the
user's answer.

## The sample annotation chain

In the `ppo` sample, round 1 on topic `20260105_trpo-to-ppo` contains
`DOC-0001` v1. The user selects text and publishes two annotations in
`BAT-0001`:

- “Both arms should sit in one plan, not two.”
- “State the KL target before the run.”

The batch instruction is a rewrite: "Put both arms in one pre-registered plan
and state the KL target before the run." The agent reads the batch, writes
`DOC-0001` v2 and records delivery. The two annotations become settled: the
first leads to RUL-0001, “One plan per comparison,” and the second leads to
RUL-0002, “State the KL target first.” The agent reply and ruling proposals are
linked back to the original batch. You then approve the two Ruling texts, and
both are in force in the sample.

## Supplements

One document version can point to additional reports or named document
versions:

```bash
expnote methodology doc supplement-add DOC-0042 --version 2 \
  --supplement report.md --agent <model> --apply
```

Use `--supplements-manifest` for several declared supplements. No scan is
implicit, and a parent version is bound without overwriting earlier bindings.

## Overview documents

Plan, Evidence, Result and Analysis Overview pages are registered as documents.
Their annotations are publish-on-save and do not use Methodology annotation
delivery batches. The current Overview body version is recorded with
`methodology doc record` or `methodology doc annotate`.

## Batch state

The code distinguishes draft and published annotations, then tracks batch
instructions and delivery:

- An annotation is `draft` until you publish it. It can still be edited or
  deleted. A published annotation is immutable and moves to `open`.
- `open` means the published item is waiting for handling.
- `needs_research` marks an item that needs further investigation.
- `answered` means an agent fulfilment was recorded. In a workflow-v2 reply,
  it is awaiting delivery confirmation.
- `settled` means delivered and confirmed. The sample annotations settled
  after the agent delivered DOC-0001 v2.
- `dismissed` means the item was set aside with an agent or user basis.
- A batch itself starts `draft` and becomes `published` when the user's
  comments are published. Its instruction starts `uninstructed` with no request
  yet (the agent cannot deliver it until the user instruction is recorded),
  then is `open` while it waits for the agent, and becomes `delivered` when the
  agent delivers the work (`closedAt` is set). A `notes` instruction closes
  without agent work. In the sample `BAT-0001` is `delivered`.
- `uninstructed` is also shown for a published batch with no recorded
  instruction, as in the bullet above.

The topic view shows the batch and its state. The agent also sees it in
`methodology inbox`.
