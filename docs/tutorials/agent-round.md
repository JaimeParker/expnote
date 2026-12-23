(en-tutorial-agent-round)=

# One Human-Agent round

This tutorial follows one real collaboration turn in the built-in sample. The
sample has no invented batch or record; `BAT-0002` and `DOC-0010` are the live
counters a fresh demo gives after you publish the browser annotation and
create the report.

**Audience:** an agent working with the researcher who owns the project.
**Time:** 10–15 minutes.

Use one temporary home and keep it through the turn:

```console
$ T=$(mktemp -d)
$ export EXPNOTE_DATA_HOME=$T/data EXPNOTE_CONFIG_HOME=$T/config
$ expnote demo init
sample ready: …/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
$ expnote web --demo
expnote demo: …/expnote/demos/trpo-to-ppo
expnote web: http://localhost:8765
```

The second Methodology topic is
`20260119_clip-vs-kl`, "Epsilon or KL-penalty". It has an open round and
`DOC-0003`, "TRPO and PPO-clip: literature notes".

**Open:** `#/p/ppo/methodology/topic/20260119_clip-vs-kl`

## 1. You annotate in the Web UI

The second topic's document has no published batch in a fresh demo. This is
the one step that does not have a discussion-document CLI path: the CLI has no
`doc annotate` command for a stored discussion document. The available
`methodology doc annotate` command publishes an annotation on an Overview
document's current body (no batch), not on
`DOC-0003`.

**You act in the Web UI:**

1. Open `#/p/ppo/methodology/doc/DOC-0003?v=1`.
2. Select text in the "PPO-clip" section.
3. Add an annotation that asks to compare eps3 and klpen on mean return and
   mean KL. Keep the category **Read** and set the annotation intent to
   **Research**.
4. Click **Save**, then **Review complete**, tick **Do follow-up research** and
   send.

Sending the review creates the next batch ID. Because `BAT-0001` already
exists in the first topic, a fresh demo's next batch is `BAT-0002`, and the
first annotation's address is `DOC-0003/ANN-1` (document-scoped; it can differ
if you add more than one item). Sending also records a user word, so the
inbox cursor moves from `6` to `7`.

Sending the review is the user's action. Do not create or infer the batch from a
terminal command.

## 2. The agent reads the inbox

```console
$ expnote methodology inbox --project ppo --since 0 --json
{"command": "methodology inbox", "ok": true, "data": {"cursor": 7, "batches": [{"batch": "BAT-0002", "doc": "DOC-0003", "topic": "20260119_clip-vs-kl", "request": {"rewrite": false, "research": true, "note": "", "perItem": true}, "annotations": [{"addr": "DOC-0003/ANN-1", "intent": "research", "quote": "PPO-clip", "body": "Compare eps3 and klpen on mean return and mean KL in the next report.", "status": "open", …}], "progress": {"awaitingAgent": 1, "delivered": 0, "pendingUserConfirmation": 0, "total": 1, "userResolved": 0}, …}], "answers": […], "review": [{"id": "DSN-0001", "kind": "decision", "mark": 1, …}], …}, …}
```

Fresh demo output is longer: this shortened JSON keeps the fields that govern
the turn. The batch address and all fields in the real result take precedence
if the browser page has changed since initialization.

Use `--since 7` on later turns to read only words added after the current
cursor.

## 3. The agent prepares the work

For a research instruction, write a report and deliver it with `--for-batch`.
The report content can stay in the temporary home:

```console
$ cat >$T/epsilon-notes.md <<'NOTE'
# Epsilon versus KL-penalty

> - Model: example-agent
> - Dispatcher: main
> - Date: 2026-12-19
> - Status: draft

## 1 Comparison

Compare eps3 and klpen on mean return and mean KL.
NOTE
```

On a fresh demo, the next Methodology document counter is `DOC-0010`.
Dry-run this real command shape before writing:

```console
$ expnote methodology doc new --from $T/epsilon-notes.md \
    --topic 20260119_clip-vs-kl --kind report \
    --slug epsilon-kl-notes --title "Epsilon versus KL-penalty" \
    --for-batch BAT-0002 \
    --outcome DOC-0003/ANN-1=researched \
    --agent agent:example-agent --project ppo --json
{"command": "methodology doc new", "ok": true, "data": {"applied": false, "document": {"doc_id": "DOC-0010", "current_version_seq": 1, "title": "Epsilon versus KL-penalty", …}, "delivered": {"batch": {"batchId": "BAT-0002", "state": "delivered"}, "outcomes": [{"kind": "researched", "target": {"docId": "DOC-0010", "versionSeq": 1}}], "pendingUserConfirmation": ["ANN-0005"], …}, …}, …}
```

The real counter should be read from the `document.doc_id` result, not from
the example. The new document is the outcome target automatically;
`--outcome` names the annotation and the outcome kind, not the target
document. Apply only after the batch and outcome target are present:

```console
$ expnote methodology doc new --from $T/epsilon-notes.md \
    --topic 20260119_clip-vs-kl --kind report \
    --slug epsilon-kl-notes --title "Epsilon versus KL-penalty" \
    --for-batch BAT-0002 \
    --outcome DOC-0003/ANN-1=researched \
    --agent agent:example-agent --project ppo --apply --json
{"command": "methodology doc new", "ok": true, "data": {"applied": true, "document": {"doc_id": "DOC-0010", "current_version_seq": 1, …}, "delivered": {"batch": {"batchId": "BAT-0002", "state": "delivered"}, "outcomes": [{"kind": "researched", "target": {"docId": "DOC-0010", "versionSeq": 1}}], "pendingUserConfirmation": ["ANN-0005"], …}, …}, …}
```

## 4. Reply and record the outcome

Reply to the exact annotation address from `inbox`, with the delivered
document as evidence:

```console
$ cat >$T/reply.md <<'NOTE'
The literature comparison now identifies eps3 and klpen as two variants to test.
NOTE
$ expnote methodology reply DOC-0003/ANN-1 \
    --body-file $T/reply.md \
    --outcome researched --outcome-doc DOC-0010 --outcome-version 1 \
    --agent agent:example-agent --project ppo --apply --json
{"command": "methodology reply", "ok": true, "data": {"applied": true, "outcome": {"kind": "researched", "target": {"docId": "DOC-0010", "versionSeq": 1}, …}, "pendingUserConfirmation": true, …}, …}
```

The `doc new --for-batch` call already recorded the `researched` outcome and
moved the workflow-v2 annotation to `answered`; the reply adds the written
answer to the thread and records its own outcome. Do not pass
`--status answered` here: the item is already `answered`, and a second status
change is refused. The fulfilling outcome does not settle the item as the
user's resolution: it is delivered and unsettled, and the user does not have to
act on it.

## 5. Write the `respond` YAML

The turn can add a brief and point delivery at the document already published:

```yaml
cursor: 7
brief:
  model: example-agent
  body: |
    DOC-0003 distinguishes eps3 and klpen. The delivered report sets them up
    as the next comparison without choosing one for the user.
```

Dry-run the file first:

```console
$ expnote methodology respond $T/turn.yaml \
    --project ppo --topic 20260119_clip-vs-kl \
    --agent agent:example-agent --json
{"command": "methodology respond", "ok": true, "data": {"dryRun": true, "topic": "20260119_clip-vs-kl", "round": 1, "written": {"brief": "BR-0002", "replies": [], "rulings": [], "decisions": [], "questions": [], "settled": [], …}, …}, …}
```

Real dry-runs exit with status 4 until `--apply`. The real `written` block can
show no record changes while still creating the brief.

Apply the same file:

```console
$ expnote methodology respond $T/turn.yaml \
    --project ppo --topic 20260119_clip-vs-kl \
    --agent agent:example-agent --apply --json
{"command": "methodology respond", "ok": true, "data": {"dryRun": false, "topic": "20260119_clip-vs-kl", "round": 1, "written": {"brief": "BR-0002", "replies": [], "rulings": [], "decisions": [], "questions": [], "settled": [], …}, …}, …}
```

The whole YAML is validated before anything is written. The actor must be an
agent model; never use `--agent user`, `--agent web`, or `--agent system`.

The current `respond` schema uses `records`, `links`, `answers`, `deliver`,
`brief`, `cursor` and `round` only for real records in the inbox or file. Do
not invent IDs.

## 6. Run the turn check

```console
$ expnote methodology turn check --project ppo --json
{"command": "methodology turn check", "ok": true, "data": {"clean": true, "topic": "20260119_clip-vs-kl", "findings": [], "blueprintWarnings": [{"code": "BLUEPRINT_PROPOSAL_WAITING", "items": [2], "message": "blueprint proposal revision 2 is waiting for the user", …}], …}, …}
```

A clean check can still report a Blueprint proposal as a waiting user action.
The finding list is the work left for this turn, not an excuse to act for the
user.

If `turn check` reports:

- `UNPUBLISHED_DOCUMENTS`, publish or move the file;
- `ANSWER_NEEDS_FOLLOW_UP`, provide a Ruling or reply under the answer;
- `USER_ITEMS_UNREPLIED`, answer the user's open items;
- `NO_BRIEF_SINCE_USER_ACTIVITY`, store a new brief.

## 7. Settle the delivery and hand back

Optionally, settle the delivered item; then read the user's queue:

```console
$ expnote methodology confirm-delivered DOC-0003/ANN-1 \
    --agent agent:example-agent --project ppo --json
{"command": "methodology confirm-delivered", "ok": true, "data": {"applied": false, "confirmedBy": "agent:example-agent", "evidence": [{"kind": "researched", "target": {"docId": "DOC-0010", "versionSeq": 1}, …}], "pendingUserConfirmation": false, "progress": {"agentResolved": 1, "awaitingAgent": 0, "delivered": 1, "pendingUserConfirmation": 0, "total": 1, "userResolved": 0}, "statusBasis": "ANN-0005", "statusBy": "agent", "userResolved": false, …}, …}
$ expnote methodology confirm-delivered DOC-0003/ANN-1 \
    --agent agent:example-agent --project ppo --apply --json
{"command": "methodology confirm-delivered", "ok": true, "data": {"applied": true, "confirmedBy": "agent:example-agent", "evidence": [{"kind": "researched", "target": {"docId": "DOC-0010", "versionSeq": 1}, …}], "pendingUserConfirmation": false, "progress": {"agentResolved": 1, "awaitingAgent": 0, "delivered": 1, "pendingUserConfirmation": 0, "total": 1, "userResolved": 0}, "statusBasis": "ANN-0005", "statusBy": "agent", "userResolved": false, …}, …}
```

Do not confirm if the batch still has a missing outcome or the item has been
followed up. `inbox --full` shows the evidence and current status.

```console
$ expnote methodology inbox --project ppo --since 7 --json
{"command": "methodology inbox", "ok": true, "data": {"cursor": 7, "batches": [], "followUps": [], "answers": [], "review": [{"id": "DSN-0001", "kind": "decision", "mark": 1, …}], …}, …}
$ expnote methodology queue --project ppo --json
{"command": "methodology queue", "ok": true, "data": {"count": 4, "blueprintProposals": 1, "rulingTexts": 1, "openDecisions": 1, "reviewDecisions": 1, "items": [{"queueKind": "blueprint-proposal", "id": "blueprint", "revision": 2, …}, {"queueKind": "ruling-text", "id": "RUL-0003", …}, {"queueKind": "decision-open", "id": "DSN-0002", …}, {"queueKind": "decision-review", "id": "DSN-0001", …}]}, …}
$ expnote next --project ppo --owner user
1. [methodology-blueprint-proposal] Add the write-up step and a later longer-runs step, and tighten the update-rule wording
   $ expnote methodology queue --project ppo --json
2. [methodology-ruling-text] No new second-order solver
   $ expnote methodology queue --project ppo --json
3. [methodology-decision-open] Next arm: eps3 sweep or klpen
   $ expnote methodology queue --project ppo --json
4. [methodology-decision-review] Update rule: clip vs trpo
   $ expnote methodology queue --project ppo --json
5. [decision-proposed] PPO-DEC-0004 is proposed and waits for the user
6. [discussion-ruling-confirmation] Approve PLAN-001
7. [discussion-ruling-confirmation] Confirm the rules summary of PLAN-001 S1
8. [discussion-ruling-confirmation] Close PLAN-001
waiting on agent: 2 item(s)
```

The two items waiting on the agent are the sample's open Overview-document
annotations `DOC-0004/ANN-1` and `DOC-0004/ANN-2`; they are outside this topic
round. Hand back only when the user's queue and the page agree. The user's next
acts are to agree or reject `RUL-0003`, answer `DSN-0002`, review `DSN-0001`,
decide the proposed `PPO-DEC-0004` and confirm the relayed `PPO-DEC-0001` to
`PPO-DEC-0003`, and act on the Blueprint proposal if they choose. The agent
never approves those items.

## What the agent never does

- It does not annotate or publish `DOC-0003` in the CLI; the user does that in
  the Web UI. `methodology doc annotate` is for Overview documents only.
- It does not invent `BAT-0002`, `DOC-0010`, Rulings, Decisions or Findings:
  it consumes published IDs and the live counter.
- It does not run `expnote methodology promote --round 1 --topic
  20260119_clip-vs-kl --apply`. Promotion is the user's interactive terminal or
  Web UI act.
- It does not perform the user-only acts waiting in the queue:
  `expnote methodology decision answer DSN-0002`,
  `expnote methodology glossary agree TERM-…`,
  `expnote methodology ruling approve RUL-0003`, or
  `expnote methodology round close`. In the CLI an agent relays the user's
  words with `--agent <model>` and `--quote`/`--choice`; the user's own route
  is the Web UI.

## Where to read more

- {doc}`/concepts/documents-and-rounds`
- {doc}`/concepts/annotations`
- {doc}`/concepts/methodology-records`
- {doc}`/guides/discussion-agent-guide`
