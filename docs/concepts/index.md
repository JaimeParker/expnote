(en-concepts-index)=

# How it works

These pages describe the cross-cutting pieces behind both expnote functions:
where a fact lives, who may write it, and how records change state.

In one paragraph: expnote has **two functions** — the **Run Registry**
(function 1, recording runs, analysis documents and benchmark matrices) and the
**Research SOP** (function 2, managing the Blueprint, discussion rounds,
methodology records, gated plans, evidence, results and analysis). Records in
both are kept in local SQLite stores; the research-loop notes you author
(`PLAN`, `exec`, `EV`, `RES`) are plain Markdown files in a local research
folder. Everything is linked: a run belongs to a topic, a plan tests a Decision,
evidence cites runs, a result cites evidence, and findings feed back into the
methodology. Mutating commands preview by default and need `--apply`, and
authorship is explicit: agent acts name the agent, user acts carry the user's
own words.

| Page | Answers |
| --- | --- |
| {doc}`records-and-stores` | Which store holds which fact, the two ID spaces, disk layout, and what is authored, generated or exported? |
| {doc}`authorship` | What may an agent write, what needs the user's own words, and how is that enforced? |
| {doc}`state-machines` | The state of every record kind, and the command that moves it. |

The function-specific concepts live with their hubs:

- Function 1: {doc}`run-registry` under {doc}`../runs/index`.
- Function 2: {doc}`research-loop`, {doc}`documents-and-rounds`,
  {doc}`methodology-records`, {doc}`blueprint`, {doc}`glossary-terms`,
  {doc}`annotations` and {doc}`evidence-result-analysis` under
  {doc}`../sop/index`.

## Where to read next

- New to the tool: {doc}`../start/mental-model` then
  {doc}`../start/quickstart`.
- Hands-on: {doc}`../tutorials/index`.
- Command by command: {doc}`../reference/cli`.
