(en-mental-model)=

# Mental model

expnote is three stores and two views of one command line. Once you know which
store a fact belongs to, every question about "where do I change this?" answers
itself.

## The three stores

| Store | What it holds | Where it lives | Reached with |
| --- | --- | --- | --- |
| **Run registry** | topics, runs, artifacts, relations, analysis documents, benchmark matrices, collections | `expnote.sqlite` in a workspace (`~/.local/share/expnote/workspaces/<name>/`) | `expnote run`, `expnote doc`, `expnote benchmark`, `expnote web` |
| **Research folder (`vault`)** | authored Markdown: profile, plans, exec plans, evidence pages, results, deviations | the plain local folder you chose (a normal folder of `.md` files; Obsidian optional, no `.obsidian/` required) | `expnote plan`, `expnote exec`, `expnote ev`, `expnote res`, `expnote check` |
| **Methodology store** | Rulings, Decisions, Questions, Findings, Risks, agreements, terms, source references, links, documents, annotation batches, rounds | `annotations.sqlite` (plus `decisions.sqlite`) in the expnote data home, per project | `expnote methodology`, the methodology page in `/research/` |

Two audit logs mirror writes: `events.jsonl` next to each store. They are
append-only and meant to be read, not edited.

The run registry and the methodology store are SQLite databases, and SQLite is
the source of truth for what is in them. The research folder is different: the Markdown
files are the source of truth for the notes you author, and the tool reads them
and writes only the parts it owns. A document body in the methodology store is
*not* a file — {doc}`../concepts/documents-and-rounds` explains where documents
live and when a file appears.

## The registry stands on its own

The run registry needs nothing else. No vault, no research project, no
methodology, no Obsidian:

```bash
expnote init --workspace my-runs
expnote collection add --workspace my-runs --collection-id main --title "Main"
expnote topic add "Batch warmup" --workspace my-runs --collection-id main
expnote run add --workspace my-runs --collection-id main --topic "Batch warmup" \
  --run-id run00001 --purpose "Baseline batch size" --status running
expnote web --workspace my-runs
```

That is the whole install-and-use loop: runs, a topic, a benchmark matrix and a
Web UI over `expnote.sqlite`. Plenty of projects stop there, and that is a
supported setup rather than a reduced one.

Adding a research project later does not move any registry data: a project links
to workspaces by name (`expnote project init --workspace my-runs`), and the run
records stay where they are.

## Obsidian is optional

The research folder (`vault`) is a plain local folder of Markdown files. expnote reads their front
matter, checks their structure against the project's profile note, and builds an
index of them. It does not need Obsidian, a plugin, or a specific app:

- Any editor works. A plain folder of `.md` files works.
- No `.obsidian/` folder is required: `project init` accepts any plain local
  directory, with or without `--vault-root`.
- expnote never modifies `.obsidian/` or its settings, and never requires a
  specific folder layout beyond the project profile. It only checks whether
  `.obsidian/` exists, to find the vault root during optional vault discovery
  (`project init`), and a legacy migration backup includes a read-only copy of
  it.

There is no generic external-channel importer. Review natively in the Web UI,
or simply tell the agent your feedback or decision in the terminal so the
agent records your exact words via `--quote` / `--choice` on supported
commands; `methodology doc import-comments` only imports explicit `by user:`
passages from a Markdown copy. Methodology discussions and documents live
directly in SQLite (`annotations.sqlite`), while the authored research-loop
notes (`PLAN-*`, `exec--*`, `EV--*`, `RES--*`) are saved as ordinary Markdown
files in the local project directory and expnote reads and indexes them by
path — convenient for Obsidian or Obsidian MCP users who choose them, with no
fragile two-way sync: each fact's single source of truth is its SQLite row or
its Markdown file, never both.

Use Obsidian if you like the note-taking side (links, graph, mobile capture).
expnote's guarantees do not depend on it.

## Two kinds of decision, and why both exist

This is the distinction that confuses people most, and the sample shows it:

| | Methodology Decision (`DSN-`) | Plan-execution Decision (`<PROJECT>-DEC-`) |
| --- | --- | --- |
| Answers | *what the method is*: which update rule, which metric, which baseline | *may this step of running happen*: approve the plan, freeze these rules, close the plan |
| Stored in | the methodology store (SQLite) | the decision store (`decisions.sqlite`), with a derived `ops/decisions.jsonl` backup in the research folder; the prefix comes from the project profile |
| In the sample | `DSN-0001` "which update rule does the first comparison test?" (answered `clip`, now under review) | `PPO-DEC-0001` approves `PLAN-001`, `PPO-DEC-0002` freezes the `S1` rules, `PPO-DEC-0003` closes it, `PPO-DEC-0004` proposes the next arm |
| Linked to a plan by | `methodology plan link PLAN --tests DSN-0001` | the plan's own front matter: `approved_decision: PPO-DEC-0001` |
| Read with | `expnote methodology decisions`, the methodology page | `expnote decision list --project <project>` |
| Who settles it | the user, in their own words | the user, recorded as the authorization for that step |

The short version: `DSN-` records what you decided the method is, so that later
Findings can support or contradict it; `<PROJECT>-DEC-` records that a specific
execution step was authorized, so the plan's history can show who allowed the
run. A plan usually has both: `PLAN-001` tests `DSN-0001` and was approved by
`PPO-DEC-0001`.

## Who does what

expnote is built for a person working with an agent, and the split is enforced
rather than advisory.

**The agent** reads the state (`methodology inbox`, `expnote next`), records what
it found (`finding add`), proposes (`ruling propose`, `agreement propose`,
`glossary` terms, `risk add`, `question new`), drafts documents and deliverables,
and links plans to what they test.

**The user** settles: answering a Decision, approving or rejecting the exact
text of a Ruling, agreeing or retiring an agreement or a term, dropping a
Question, closing a round, approving and closing a plan, adopting the new
model, promoting a round into the research folder, and choosing what an annotation batch
means.

The mechanism is authorship:

- An agent act names the agent: `--agent <model>`, or `EXPNOTE_ACTOR=agent:<model>`.
  The names `user`, `web` and `system` are reserved; claiming one is a usage
  error (`USAGE_BAD_ACTOR`).
- A user act carries the user's words, verbatim: exactly one of `--quote`,
  `--choice` or `--choice-file`. Without them the command is refused
  (`USER_WORDS_REQUIRED`, exit code 7) instead of guessing.
- An act settles at once. There is no "confirm it later" queue to keep in sync.

{doc}`../concepts/authorship` has the full protocol, including what the Web UI
records when the user clicks.

## Two views

The same server answers on two paths:

- `/` — the run registry: runs, benchmarks, analysis documents.
- `/research/` — projects: plans, evidence, results, and the methodology page
  with the queue of what waits for the user.

Both are views over the stores. Anything a page shows, a command prints; anything
a command writes, the next page load shows. If a page write times out or is
refused, reload: the page tells you it cannot know whether the act was recorded.

## Next

- {doc}`../concepts/records-and-stores` — the same three stores as a design
  decision, with what belongs in each.
- {doc}`../concepts/authorship` — the human/agent protocol in detail.
- {doc}`../concepts/research-loop` — how a plan, an execution, evidence and a
  result connect.
