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
write a comment, choose a category and click **Save**. The annotation is
visible to every agent at once. An agent may reply in its thread to discuss it,
but does not revise the document for it yet. The category tells expnote what
kind of response you are asking for:

- `read`: you want the agent to read and acknowledge the point;
- `dispatch`: you want the agent to do the described work;
- `revise`: you want a new version of the same document;
- `note`: you are keeping a record that asks nothing; it settles on save.

While you wrote it, nobody has replied and you have not sent it, you can
**Edit** or **Delete** an annotation. Only the final text is kept. On Overview
and Runs documents this lasts until the first reply.

When you have finished reviewing, click **Review complete**. The dialog lists
the annotations not yet sent; tick the ones to send and say whether the agent
should rewrite the document, do follow-up research, or only read them, with an
optional note. Unticked annotations stay as they are. **Ask now** is separate:
it asks for an answer at once, without a review.

Sending creates a `BAT-` batch and a delivery instruction. From then on the
text and version anchor stay immutable; changing the document requires a new
version, not an edit of the old annotation. While annotations are waiting for
**Review complete**, a new version of the document is refused
(`DRAFTS_PENDING`).

## Categories, intents and outcomes

The three fields answer different questions.

| Field | Set by | When | Allowed values |
| --- | --- | --- | --- |
| Category | the user | On each saved annotation | `read`, `dispatch`, `revise`, `note` |
| Intent/request | the user in the composer and the Review complete dialog | When annotations become a batch | `comment`, `question`, `revision`, `research`, or `free`/`record-only` where offered |
| Outcome | the agent | After reading or fulfilling the item | `ack`, `answered`, `revised`, `researched`, `needs_review`, `linked` |

Category is the fixed meaning of the item. Intent tells the agent how the
batch should be handled. Outcome records what actually happened. `needs_review`
means the agent could not complete the item and needs your decision;
`linked` alone never fulfills a question or research request.

## Agent delivery workflow

After Review complete, the agent consumes the work through the Methodology inbox.
The following commands carry the response back while preserving the audit trail.

The agent:

1. reads open work in `expnote methodology inbox` (annotations not yet sent are
   listed under `reviewInProgress`: it may reply to them, and that reply is not
   a delivery);
2. delivers work with `expnote methodology batch deliver BAT-... --apply`;
3. replies with a body file and an outcome:
   `expnote methodology reply DOC-0042/ANN-1 --body-file reply.md --outcome revised --outcome-doc DOC-0042 --outcome-version 2 --agent agent:<model> --apply`;
4. optionally, settles an already delivered answer with
   `expnote methodology confirm-delivered DOC-0042/ANN-1 --agent agent:<model> --apply`.

Workflow-v2 replies mark an annotation `answered`. Once you have read the reply,
nothing waits for you: until then it shows as unread, and you may follow up
(which sends it back to the agent) or settle it, but you do not have to. The
page asks for your decision only when the agent could not do an item
(`needs_review`) or asked you a question you have not answered.
`confirm-delivered` settles a delivered item as the agent's act, not as the
user's answer.

## The sample annotation chain

In the `ppo` sample, round 1 on topic `20260105_trpo-to-ppo` contains
`DOC-0001` v1. The user saves two annotations on selected text and sends them
as `BAT-0001`:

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

One document version can point to supplements or named document
versions:

```bash
expnote methodology doc supplement-add DOC-0042 --version 2 \
  --supplement reading.md --agent <model> --apply
```

Use `--supplements-manifest` for several declared supplements. No scan is
implicit, and a parent version is bound without overwriting earlier bindings.
A supplement published this way takes no `DOC-` number: it is `DOC-0042/S01`.
A document that already has a number of its own becomes a supplement with
`expnote methodology doc supplement-move DOC-0044 --parent DOC-0042`; the old
number keeps leading to it.

## Overview documents

Plan, Evidence, Result and Analysis Overview pages are registered as documents.
Their annotations are publish-on-save and do not use Methodology annotation
delivery batches. The current Overview body version is recorded with
`methodology doc record` or `methodology doc annotate`. In the Web UI there
are two ways to send one, on Overview and Runs documents alike:

- **Ask now**: a question; the agent answers in the thread.
- **Save note**, with a note type: **Feedback**, **Revision** (the agent revises
  the document, then replies), **Research** (it looks into it, then replies with
  the findings) or **Note only** (kept for the record; nothing is asked of the
  agent).

There is no **Review complete** step: except for **Note only**, a note is in the
agent's inbox as soon as you save it. Until someone replies you can still edit
it, change its type or delete it.

When the body gets a new version, annotations that are still unresolved stay on
the current page of an Overview or Runs document, under **Earlier versions**,
with the version they were written on. The group is folded until you open it. You
can reply to them or set their status there; **View in vN** opens the text they
were written on.

A comment that holds for every document ("state the conclusion first") can become
a writing rule of the project: **More → Make this a rule** on one of your
annotations of a project document. Reword it and save. A project starts with no
rules, and only you add them; edit or remove them, or write a new one, in
**Settings → Templates**. Agents get them when they create a page (`new`), start a
methodology document (`doc template`), read the inbox or read the project brief. They are separate from the working
agreements (`WA-nnnn`) on the Methodology page, which say how you and the agents
work together.

## Several agents in one thread

You and several reviewer agents can continue the same thread, like comments in a
shared document. Each message has an `author` with the agent program
(`product`), its display name and the model; for older replies the program is
guessed from the model name and marked `productInferred`.

Write `@codex` or `@claude-code` in a message to ask those agents. Without a
mention, every agent already in the thread owes an answer, or any agent when
there is none (`awaitingAgents`). Each agent keeps its own turn, so one reply
does not end the others'. An agent filters its inbox with `--product`.

Two agents of the same program each need a name: the second runs with
`--product claude-code-reviewer` and is mentioned as `@claude-code-reviewer`.
The page shows it as "Claude Code (reviewer)".

An agent can also open a thread itself, on a methodology, Overview or Runs
document. It waits for you and is unread until you open it; when it mentions
another agent, it is also in that agent's inbox. Reviewer replies are
discussion: they do not change the document or settle anything.

## Threads in the Web UI

Methodology, Overview and Runs documents show each annotation as a conversation.
Every message has a round avatar, the author (the agent program, or **You**),
the model and the time. An agent shows its product's logo; a product guessed
from the model name says so in the avatar's tooltip, and an unknown product gets
a generic mark. **Waiting for** names who owes the next answer
(`awaitingAgents`). Typing `@` in the composer or a reply box offers the
products in the thread, then the known ones.

- **Same text, same thread.** Selecting text that overlaps an existing thread on
  the shown version opens the composer as **Reply in ANN-n** (the most recently
  active thread; you can pick another). Tick **Start a separate thread** for a
  new annotation.
- **Several threads on one highlight.** Clicking it lists them; choose one.
- **Edit and Delete** act in place on your own unanswered, unsent annotation.
  Delete asks first.
- **Reading an agent's thread.** A thread an agent opened is unread until you see
  it or reply.
- **Avatars.** In **Settings → Personal → Avatars** you can upload your own picture and
  replace a product's logo (PNG, JPEG or WebP, up to 512 KB). They are kept for
  this user in `user.sqlite` in the expnote data directory, not in a project.
  Removing an override brings the bundled logo back.

## Batch state

The code tracks each annotation, then batch instructions and delivery:

- A saved annotation is published and `open`, with no batch until you send it.
  A record-only note is `settled` on save. `draft` annotations are left from
  older versions of expnote; they can still be edited, deleted or sent.
- `open` means the published item is not yet closed.
- `needs_research` marks an item that needs further investigation.
- `answered` means an agent fulfilment was recorded: delivered, not settled.
  Nobody owes a next move.
- `settled` means closed. The sample annotations settled
  after the agent delivered DOC-0001 v2.
- `dismissed` means the item was set aside with an agent or user basis.
- A batch becomes `published` when the user's annotations are sent with
  Review complete. Its instruction starts `uninstructed` with no request
  yet (the agent cannot deliver it until the user instruction is recorded),
  then is `open` while it waits for the agent, and becomes `delivered` when the
  agent delivers the work (`closedAt` is set). A `notes` instruction closes
  without agent work. In the sample `BAT-0001` is `delivered`.
- `uninstructed` is also shown for a published batch with no recorded
  instruction, as in the bullet above.

The topic view shows the batch and its state. The agent also sees it in
`methodology inbox`.
