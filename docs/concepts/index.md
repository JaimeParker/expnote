(en-concepts-index)=

# Concepts

These pages describe how expnote is put together: which store a fact belongs
to, how records move between states, and where the line between the user and
the agent runs. Read them in this order if the tool is new to you; each one
stands alone if you are here for a specific question.

| Page | Answers |
| --- | --- |
| {doc}`records-and-stores` | Which of the three stores holds what, and which one is authoritative for a given fact? |
| {doc}`run-registry` | How do collections, topics, runs, analysis documents and benchmark matrices fit together? |
| {doc}`research-loop` | How does a plan become an execution, evidence, a result and a finding, and what gates each step? |
| {doc}`methodology-records` | What are Rulings, Decisions, Questions, Findings, Risks, agreements and terms, and how are they linked? |
| {doc}`documents-and-rounds` | Where does a document's text live, what is a version, and how do annotation batches and rounds work? |
| {doc}`authorship` | What may an agent write, what needs the user's own words, and how is that enforced? |
| {doc}`state-machines` | The state of every record kind, and the command that moves it. |

## The one-page summary

- **Records are SQLite.** The run registry, the methodology store and the
  decision store are databases; the Web UI and the CLI read and write the same
  rows.
- **Notes are Markdown.** Plans, exec plans, evidence pages and results are
  authored files in a plain local research folder (`vault` — the historical
  CLI/config term for that plain local Markdown root, which *can optionally* be
  an Obsidian vault; no `.obsidian/` directory is required. See
  {doc}`Glossary <../reference/glossary>` for the layout terminology).
  expnote validates and indexes them; it does not quietly rewrite them.
- **Everything is linked.** A run belongs to a topic; a plan tests a Decision;
  evidence cites runs; a result cites evidence; a finding cites a source. The
  links are the data, not decoration: `methodology trace` and the mind map are
  generated from them.
- **Writes preview.** Every mutating command is a dry run until `--apply` and
  exits 4 with the pending change.
- **Authorship is explicit.** Agent acts name the agent; user acts carry the
  user's own words. Refusals are errors, not warnings.

## Where to read next

- New to the tool: {doc}`../start/quickstart` and {doc}`../start/mental-model`.
- Hands-on: {doc}`../tutorials/index`.
- Command by command: {doc}`../reference/cli`.

```{toctree}
:hidden:

records-and-stores
run-registry
research-loop
methodology-records
documents-and-rounds
authorship
state-machines
```
