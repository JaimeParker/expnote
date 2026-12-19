(en-methodology-records)=

# Methodology records

The methodology store is the part of expnote that remembers *why* the work looks
the way it does: the principles in force, the design points that were settled,
the open questions, what was found, what could go wrong, and the words the user
said when they decided.

Everything in it is a **record**: a row with a kind, an id, a state, and typed
links to other records. Records are read with `expnote methodology` and on the
project's methodology page.

## The kinds

The following table separates the core record kinds and shows who may set their
meaning. RUL and DSN carry the most durable methodology choices.

| Kind | Prefix | What it is | Who may change it |
| --- | --- | --- | --- |
| Ruling | {bdg-primary}`RUL-` | a project-wide principle in one of four sets: subject, constraints, main line, evaluation | an agent proposes; only the user's approval puts a text **in force** |
| Decision | {bdg-primary}`DSN-` | one design point: question, options, chosen option, reasons | the user answers; an agent may decide a minor point by a published method |
| Question | {bdg-info}`QST-` | an open problem that Findings answer | anyone raises; the user drops; answered from Findings or converted to a Decision |
| Finding | {bdg-success}`FND-` | a statement, a grade, and at least one source | an agent records it |
| Risk | {bdg-warning}`RSK-` | a known risk with its fallback | an agent |
| Working agreement | {bdg-secondary}`WA-` | how this project works ("run the two-arm comparison before widening") | an agent proposes; the user agrees |
| Glossary term | {bdg-secondary}`TERM-` | a shared definition | an agent proposes; the user agrees |

These kinds arise at different parts of the loop: QST records come from steps
1–2, discussion yields RUL and DSN plus TERM and QST updates, Risks and
Findings are linked to Plans and Results, and the next round reopens, changes
or supersedes them. The Glossary feature is covered at
{doc}`/concepts/glossary-terms`; it is separate from the documentation term
list.

Sources and links are records too, in the sense that they are rows you can cite
and audit; they are covered below.

## Rulings

A Ruling is the heaviest record: it is the project's consensus, and it changes
only through the user.

- Each Ruling belongs to a set (`subject`, `constraints`, `main-line`,
  `evaluation`) and carries a **text**. A proposed text is not in force: it is a
  pending proposal the user can approve or reject.
- Amending a Ruling creates a new text; retiring one needs a reason. Both are
  agent proposals until the user approves the exact text they were shown —
  `ruling approve RUL-0003 --text-id 3 --agent <model> --quote "…" --apply`
  (or `--choice` containing the text verbatim), or you get
  `CHOICE_TEXT_MISMATCH`.
- There is a soft limit of 15 in force (`METHOD.RULING_SOFT_LIMIT` is a warning,
  not a refusal): a short set of principles stays useful, a long one becomes a
  second rulebook nobody reads.

```bash
expnote methodology ruling list --project ppo --all
expnote methodology ruling propose --project ppo --agent analyst-model \
  --set constraints --title "No new second-order solver" \
  --topic 20260119_clip-vs-kl --text-file ruling.md --apply
```

## Decisions

A Decision is one design point, and it has the shape of a question with options:

```text
DSN-0001  Which update rule does the first comparison test?
  clip   A clipped surrogate with a trust-region target     (chosen)
  trpo   A KL-constrained trust region step
```

- At least two options (`--allow-single` for the rare exception).
- The user's answer is stored with the words they used:
  `decision answer DSN-0001 --option clip --project ppo --agent <model> --quote
  "Use the clipped surrogate for the first comparison, with TRPO as the other
  arm." --apply`. In the Web UI you choose on the page; a CLI relay names the
  agent and carries your words. The choice must name an option the dialog
  showed, or the store refuses (`CHOICE_MISMATCH`).
- An agent may close a *minor* point with `decision default --option … --method-ref
  … --reasons …`. Such Decisions are listed apart, as `agent-default`, and the
  user can reopen any of them.
- When a plan that tests a Decision is confirmed, the Decision moves to
  `review`. `decision keep` closes the review; `decision change` decides again;
  `decision flag` asks for a review and needs a Finding when the user decided it.
- `decision withdraw` (user) and `superseded` (another Decision replaced it) are
  final states; nothing is deleted.

## Questions, Findings, Risks

**Questions** keep the things nobody has settled yet. They are raised from a
document, a topic or a Decision (`--raised-in`), answered from a recorded
Finding (`question answer QST-0001 --answer "…" --finding FND-0001 --project ppo
--agent <model> --apply`), or converted into a Decision (`question convert
QST-0002 --to DSN-0003 --project ppo --agent <model> --apply`, which supersedes
the Question).

**Findings** are what the work produced. Each has a statement, a grade and at
least one source:

| Grade | Means |
| --- | --- |
| `real-training` | from real training runs, with the runs cited |
| `toy` | from a toy or synthetic setting |
| `derivation` | argued, not measured |
| `literature` | taken from published work |

A Finding that the work produced but that changes nothing can be marked
`finding no-consequence FND-0002 --reason "…" --project ppo --agent <model> --apply`
— an explicit statement beats silence. A wrong Finding is `finding retract
--reason "…"`; it stays readable, and links to it are refused afterwards
(`FINDING_RETRACTED`).

**Risks** carry a known failure and its fallback, and may hang on Decisions
(`--depends-on`). When a Risk is `realized`, every Decision it depends on goes
under review: the design points you chose under that assumption need a second
look.

## Sources

A source is a pointer, never a copy:

| Kind | Target |
| --- | --- |
| `plan-material` | a plan and one of its parts: `plan`, `evidence`, `result`, `analysis` |
| `document` | a methodology document, with a version and optionally an anchor |
| `markdown` | an absolute `.md` path (read for its title and sha256) |
| `zotero` | a Zotero item key, with the title and citation given by hand |
| `obsidian` | a vault-relative note path |

`source refresh` re-reads the target; `methodology check` reports
`SOURCE.CHANGED`, `SOURCE.MISSING` and `SOURCE.NEWER_VERSION`. A Finding must keep
at least one source (`FINDING_NEEDS_SOURCE` is a refusal, not a warning).

## Links

Seven relations, and they are the substance of the store:

| Relation | From → to |
| --- | --- |
| `supports`, `contradicts` | a Finding → a Decision, Ruling, Question or Risk |
| `tests` | a plan → a Decision or Question |
| `produced` | a plan → a Finding |
| `supersedes` | a record → the record it replaced |
| `depends-on` | a Risk or Decision → what it hangs on |
| `raised-in` | a record → the place it came up |

Links are never deleted, only marked removed, so `trace` can always show the
history. A link that makes no sense between those kinds is refused
(`LINK_RULE_VIOLATED`), as is a self-link.

## Reading the store

```bash
expnote methodology status --project ppo       # adoption state and counts
expnote methodology decisions --project ppo    # open, decided and under review
expnote methodology questions --project ppo --status all
expnote methodology risks --project ppo
expnote methodology ruling list --project ppo --all
expnote methodology trace DSN-0001 --project ppo
expnote methodology map --project ppo --format mermaid
expnote methodology check --project ppo
```

- `trace` follows one record outward: its words, sources, Findings for and
  against, the plans that test it, and everything that depends on it.
- `map` is generated from live links — nodes carry their group and source count,
  and orphans are listed rather than hidden. It is never stored, so it cannot go
  stale.
- `check` looks for structural problems with severities: `FAIL` sets exit 1,
  `WARN` and `INFO` do not. `--apply` also records each source's state.

## The archive

After `methodology adopt`, the old model's records — the old rulings, `DQ-`
decisions, topic maps, roadmaps and main decisions — become read-only archive
records. They still answer `show` (`"archived": true` in the JSON) and still
appear in the page's folded archive, but no command can change them. See
{doc}`../guides/upgrade-and-rollback`.

## Next

- {doc}`authorship` — how an agent's proposal differs from the user's approval.
- {doc}`state-machines` — every state above, in one table.
- {doc}`../guides/discussion-agent-guide` — the command surface for agents, in
  full.
