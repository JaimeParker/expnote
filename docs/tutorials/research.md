(en-tutorial-research)=

# Run a research project

Research in expnote is one loop with a paper trail at every step: you record the
**methodology**, a **plan** tests one decision, you **freeze** the execution
rules, the **runs** produce **evidence**, the evidence supports a **result**, the
result produces **findings**, and the findings go back into the **methodology**.
Nothing is asked of your memory: every step is a record the next step cites.

**Audience:** the researcher who owns the project. Your agent writes most
records; you approve, answer, and label.
**Time:** 15 minutes on the built-in sample.

```{note}
Three practical facts before you start:

1. Your authored research-loop notes (`PLAN`, `exec`, `EV`, `RES`) live as
   plain Markdown files in any local folder you choose. Edit them in any
   editor; Obsidian is purely optional, and no `.obsidian/` folder is needed
   (the folder may optionally be an Obsidian vault).
2. Methodology documents and records live in SQLite (`annotations.sqlite`).
3. This walkthrough uses the Research Web UI and the CLI with zero
   `.obsidian/` setup.
```

```{tip}
Want to look before you run anything? The {doc}`../start/live-demo` page embeds
the sample's real Web UIs — methodology, plans, evidence, runs, Plotly charts
and the benchmark matrix — as a read-only in-browser preview.
```

## The loop at a glance

```{figure} ../_static/img/plan-loop.svg
:alt: The plan-to-finding loop: methodology, the "what it tests" gate, PLAN, EXEC freeze, runs and evidence, RES, Finding, and the close gate that returns to the methodology.
:width: 100%

Each step cites the record before it, and the two gates are the steps expnote
refuses to let you skip.
```

```text
Methodology → Plan → Exec freeze → Runs + Evidence → Result → Finding → Methodology
     ↑                                                                    |
     └──────────────────────── findings change the method ────────────────┘
```

| Step | You | Your agent |
|---|---|---|
| Methodology | approve or reject a Ruling's exact text; answer a Decision | propose Rulings, Decisions, Questions, Risks, agreements, terms |
| Plan | approve the plan for this comparison | submit the plan, link it to what it tests, state the prediction |
| Exec freeze | read the rules summary once, then freeze it | write the execution plan and its rules hash |
| Runs and evidence | label the endpoint table after reading the figure | register the runs, render the evidence page and its appendix |
| Result | pass or return the readout | write the readout around the pre-registered verdicts |
| Finding | — | record each Finding with a grade and sources, link it or mark it of no consequence |

### Two kinds of Decision

These are easy to confuse, and they are different records with different jobs.

| | Methodology Decision | Plan approval |
|---|---|---|
| Example | `DSN-0001`, `DSN-0002` | `PPO-DEC-0001` … `PPO-DEC-0004` |
| Asks | one design point: which update rule, which arm next | may this plan and this stage proceed? |
| Lives in | the methodology store | the project's decision log (`ops/decisions.jsonl`) |
| You act by | answering one of its options on the methodology page | approving or rejecting it in **Waiting on you** |
| Changes | what the project will do | what the project may start |

For the difference in practice, see {doc}`../concepts/methodology-records` and
{doc}`../concepts/state-machines`.

## Start the sample

```console
$ expnote demo init
sample ready: <data home>/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo

$ expnote web --demo
expnote demo: <data home>/expnote/demos/trpo-to-ppo
expnote web: http://localhost:8765
```

The sample is a complete study of TRPO versus PPO-clip with ten minutes of work
left for you. Open `http://localhost:8765/research/#/p/ppo` and keep that tab
open; the sections below say what to look at and what to click.

## Walk one finished loop

### The methodology round

The topic **TRPO to PPO** (`#/p/ppo/methodology/topic/20260105_trpo-to-ppo`)
holds one closed round and two documents. `DOC-0001` *Update rule: TRPO or
PPO-clip* exists twice: version 1 is what the agent published, version 2 is the
rewrite after you published the annotation batch `BAT-0001`. Your two remarks on
version 1 — *"Both arms should sit in one plan, not two."* and *"State the KL
target before the run."* — became `RUL-0001` and `RUL-0002`, both in force. Open
the document page `#/p/ppo/methodology/doc/DOC-0001` and use the version
selector and the diff: the annotation stays on the version it was written on, and
the rewrite carries the change note *"Both arms in one plan; KL target stated."*

The round also raised `DSN-0001` (which update rule the first comparison tests).
You answered it with the clipped surrogate, and `QST-0001` asks whether that
clipped objective stays inside the trust region.

### The plan and its frozen stage

`PLAN-001` *TRPO vs PPO-clip baseline* is approved, run, read out, and closed.
Two things make it usable as evidence:

- It was approved by `PPO-DEC-0001` — a plan-approval decision, not a
  methodology Decision.
- Its stage `PLAN-001-S1` was frozen by `PPO-DEC-0002` after you read the
  **Rules summary** (two arms, two seeds, one budget, the KL target of 0.015,
  and the rule that a broken run is a deviation). The rules hash in the
  execution plan's frontmatter is what makes "we did not change the rules
  afterwards" checkable.

### Evidence

`EV--PLAN-001 Two-arm comparison` shows the figure `trpo-vs-ppo.svg` and the
endpoint table. Its appendix mirrors the table row for row and lists the four
registered runs with their arm, seed, and `synthetic` flag. You labelled the
figure — TRPO as the reference arm, PPO-clip as *not worse within seed spread* —
and the evidence moved to `labelled` only then; the observation was written
after your labels, never before. The numbers (3.75 and 3.72 mean return, 0.007
and 0.012 mean KL) are synthetic.

### Result, findings, and the loop back

`RES-PLAN-001` was confirmed by your review, which is also what pushed
`DSN-0001` into **under review**: the result it produced is worth re-examining
against the decision it tested. Two Findings close the loop:

- `FND-0001` supports `QST-0001` and is what answers it: on the toy task the
  clipped arm matches the TRPO arm's return inside the seed spread. The answer
  adds that the mean KL stays below the trust-region target. It also supports
  `DSN-0001` and `RUL-0001`.
- `FND-0002` states that seed variance alone explains the gap between the two
  arms, and supports `RUL-0002`.

With both Findings resolved, `PLAN-001` closed. The next plan, `PLAN-002` *Clip
epsilon ablation*, is still a draft, and the methodology holds the open question
`QST-0002`, the open risk `RSK-0001`, the proposed Ruling `RUL-0003`, and the
proposed working agreement `WA-0001`.

## The three items waiting for you

Everything the sample leaves open is on one page: `#/p/ppo/methodology`. Its
header counts your queue in three lines — *Ruling 待批文字*, *待你决定的 Decision*,
*待重看的 Decision* — and the panels below hold the items. Top to bottom:

1. **Rulings · 裁定 → Constraints · 约束 → `RUL-0003`** is *proposed*, with its
   text, the reason, and the topic it came from. Read the text and select **批准**
   (approve) or **驳回** (reject). Until you do, the rule is not in force — an
   agent can only propose.
2. **Decisions · 决定 → 待你决定 → `DSN-0002`** asks *which arm does the next
   comparison run?*: `eps3`, an epsilon sweep over three clip ranges
   (recommended), or `klpen`, the adaptive KL-penalty variant. The buttons read
   **选 eps3** and **选 klpen**, with a box for an optional sentence. Your click
   and your words are stored together.
3. **Decisions · 决定 → 待重看 → `DSN-0001`** was pushed back by the confirmed
   result. Select **维持** (keep), **改选 → 改为 trpo** (change to another option),
   or **重开** (reopen it as an open Decision). A review that ends without your
   act stays open and keeps showing here.

One more item sits outside the methodology page, on the project home
`#/p/ppo`: **Waiting on you → Decisions to approve** lists `PPO-DEC-0004`,
*Choose the next arm for PLAN-002*. Open it, read the reason, add an optional
**Note**, and select **Approve**; the preview then has **Apply**. This is the
plan-approval decision that gates the next stage; while it is still `proposed`, a
plan step that cites it is refused with the gate `DEC.NOT_CONFIRMED`, so
`PLAN-002` cannot move. Approving it clears that gate; which arm to run is
`DSN-0002`, above.

```{tip}
Every page act stores what the page showed. If a card changed since the page
loaded, the write is refused as stale (`PAGE_STALE`) and you are asked to
reload. Nothing is applied twice on your behalf.
```

## Read the project from the terminal

You do not need the terminal to review, but it is the fastest way to see what
waits and whether the records are consistent.

```console
$ expnote methodology status --project ppo
Adoption: not adopted
Rulings: inForce=2, proposed=1, pendingTexts=1
Decisions: open=1, decided=0, review=1, agentDefault=0
Questions: open=1
Risks: open=1
Batches: open=0, uninstructed=0

$ expnote next --project ppo --owner user
1. [plan-awaiting-approval] draft plan PLAN-002 waits for a decision: PPO-DEC-0004
2. [decision-proposed] PPO-DEC-0004 is proposed and waits for the user
...
waiting on agent: 0 item(s)
```

`next --owner user` lists your queue in order, each item naming the record that
needs you. The sample also lists three `discussion-ruling-confirmation` entries
for the `PPO-DEC-0001` … `PPO-DEC-0003` it already records as approved: its seed
data carries no page confirmations, so `next` still offers them. They change
nothing, and on a project you built yourself they disappear as soon as you
confirm each decision where it is shown. Use `expnote next --project ppo` without
`--owner` to see the agent's queue instead.

Two checks answer different questions:

```console
$ expnote methodology check --project ppo
methodology check: clean

$ expnote check --project ppo
INFO LINK.ORPHAN_IMAGES Attachments/trpo: images dir holds 1 files, 0 unreferenced inside the project
WARN DEC.NO_OPTIONS #1: no 'Options' section listing considered options
WARN DEC.NO_OPTIONS #3: no 'Options' section listing considered options
INFO DEC.NO_OPTIONS #2: no 'Options' section listing considered options
FAIL 0  WARN 0  INFO 1
```

`methodology check` reads the methodology records and their sources; `clean`
means no FAIL line. `expnote check` reads the vault notes and the decision log as
well. It exits 0 here: the `DEC.NO_OPTIONS` lines only say the sample's decision
export has no *Options* section, and a WARN never fails either command. When a
check does fail it names the record and the repair, for example the FAIL
`LOOP.REVIEW_MARK_MISSING` that `expnote methodology review --sync --apply`
repairs. The full code list is in {doc}`../reference/errors-and-exit-codes`.

To follow one record instead of the whole project:

```bash
expnote methodology show DSN-0001 --project ppo
expnote methodology trace DSN-0001 --project ppo
expnote methodology ruling list --project ppo
```

`show` prints the record's fields, the user's words, its sources and links;
`trace` walks from the Decision through its plans, Findings, and dependents;
`ruling list` groups Rulings by set and shows each pending text separately.

## What comes next

The sample stops at a clean boundary: one loop closed, one plan draft, one
decision open. To continue it you would answer `DSN-0002`, have your agent link
`PLAN-002` to it with a prediction, run the two arms, and repeat the evidence →
result → finding path. The agent commands for that turn are in
{doc}`agent-round`.

When you stop for the day, the complete backup of the methodology store is the
export bundle; {doc}`../guides/backup-and-restore` covers it, and
{doc}`../guides/upgrade-and-rollback` covers moving an older project forward.

## Where to read more

- {doc}`../concepts/research-loop` — the loop as a set of states and gates.
- {doc}`../concepts/methodology-records` — every record kind, its prefix, and who
  may change it.
- {doc}`../concepts/authorship` — why the user's words are stored verbatim.
- {doc}`../guides/web-ui-research` — every page and control in the research UI.
- {doc}`../templates/plan-exec-evidence-result` — a plan, its stage, its evidence,
  and its result as templates.
