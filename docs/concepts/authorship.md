(en-authorship)=

# Authorship

expnote is used by a person and an agent on the same records. The rule that
makes that safe is simple: **every act says who did it, and some acts belong to
the user alone.**

## The two actors

| | Agent | User |
| --- | --- | --- |
| Identifies as | `--agent <model>`, or `EXPNOTE_ACTOR=agent:<model>` | the user's own words: `--quote`, `--choice`, `--choice-file` |
| May | read everything, record Findings, propose Rulings, agreements and terms, add Risks, raise Questions, link plans, deliver documents, write evidence and results | everything an agent may do, plus decide |
| May not | answer a Decision for the user, approve a Ruling text, agree a term, drop a Question, close a round, close a plan, adopt, promote | — |

`user`, `web` and `system` are reserved names for the audit log. Claiming one as
an agent is refused with `USAGE_BAD_ACTOR` (exit 2), including look-alikes, so a
model cannot quietly promote itself.

## Why the user's words are required

A dry run is cheap; a wrongly attributed decision is not. expnote refuses to
infer intent, so every user act takes the words verbatim in exactly one form:

```bash
# one sentence the user said
expnote methodology decision answer DSN-0002 --option eps3 --project ppo \
  --agent analyst-model --quote "Go with the epsilon sweep for the next comparison." --apply

# the terminal dialog the user answered, as JSON
expnote methodology decision answer DSN-0002 --option eps3 --project ppo \
  --agent analyst-model \
  --choice '{"question": "Next arm?", "selected": ["eps3"], "shown": [{"label": "eps3", "act": "answer"}, {"label": "klpen", "act": "answer"}]}' --apply

# the same JSON in a file, for anything long
expnote methodology decision answer DSN-0002 --option eps3 --project ppo \
  --agent analyst-model --choice-file choice.json --apply
```

Nothing is inferred, and nothing is left for later:

| Refusal | Means |
| --- | --- |
| `USER_WORDS_REQUIRED` (7) | no `--quote`, `--choice` or `--choice-file` was given |
| `CHOICE_MISMATCH` (7) | `selected` is not one of the options the dialog showed |
| `CHOICE_TEXT_MISMATCH` (7) | the approved text is not the pending text verbatim |
| `SUPERSEDE_NOT_SHOWN` (7) | the answer supersedes a user-decided record the words do not name |
| `USAGE_AGENT_ACT` (2) | user words were given to an act only an agent performs |

There is no confirmation queue. An act settles when it is written; the store
never holds "probably intended" state.

## What the Web UI records

A click is also the user's words. When the user answers a Decision on the
methodology page, the page sends what it showed — the question, the options, and
the option chosen — and the store records it as the user's act with `shown`
alongside. If the record changed since the page loaded, the act is refused with
`PAGE_STALE` (HTTP 409) and nothing is written: reload and look again.

Page writes that carry no `shown` at all are refused with `PAGE_SHOWN_REQUIRED`.
Every page write times out after 30 seconds (`TIMEOUT`), and the page then says
it cannot know whether the act was recorded rather than pretending.

## Who waits on whom

Two commands exist so each side knows where it stands at the start of a turn:

```bash
expnote methodology inbox --project ppo --json        # what the user gave back
expnote next --project ppo --json                     # the agent's ordered steps
expnote next --project ppo --owner user --json        # the user's steps
```

`inbox` lists the user's answers since the cursor, open batch instructions,
`uninstructed` batches (published with no instruction, so the agent must ask),
and the records under review. It is read-only: reading the inbox does not settle
anything.

## The audit trail

Every write appends a line to `events.jsonl` next to the store, naming the actor
and what changed. `--json` output shows the same fact in the envelope:

```json
{"ok": true, "command": "methodology finding add", "data": {"finding": {"recordedBy": "agent:analyst-model", "…": "…"}}}
```

Two consequences worth relying on:

- A record's history answers "who wrote this?" without trusting the prose of a
  commit message.
- A true no-op — loading the same YAML file twice, for example — writes no audit
  line, so the log stays a record of changes rather than of attempts.

## The boundary in practice

| Situation | Who acts |
| --- | --- |
| the user says "use the clipped surrogate" | agent transcribes with `--quote`; the store decides the Decision |
| the user is at the methodology page | the user's click records `shown` and the words, no agent needed |
| the agent thinks a minor parameter needs a value | `decision default` with a published method reference; listed apart and reopenable |
| the agent found something | `finding add`, with the source cited |
| the agent thinks the project needs a principle | `ruling propose`; nothing is in force until the user approves that text |
| the user wants a round wrapped up | `round close` with their words; the export bundle follows |
| the user wants a closed round in the vault | `methodology promote` — a user act, run by the user in a terminal or the Web UI, never by an agent |

## Next

- {doc}`methodology-records` — what each act acts on.
- {doc}`../guides/agent-protocol` — the protocol as an agent should follow it,
  turn by turn.
- {doc}`../guides/discussion-agent-guide` — the full command reference for the
  methodology group.
