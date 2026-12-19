(en-concept-glossary-terms)=

# Methodology Glossary
The Methodology Glossary holds `TERM-` records: named meanings that the agent
and the user agree to use. It is useful when a short phrase could otherwise
mean different things in a question, a Plan or a later Result.

You meet it during Methodology discussion, when the agent proposes a definition
and asks you to agree. A term stays proposed until you confirm it, and it can
be retired when the project no longer uses that meaning.

## Scope and lifecycle

A term can belong to the whole project or to a specific discussion topic.
Project terms provide the shared vocabulary; topic terms refine or qualify it
for that conversation. Terms can use `refines` and `refinedBy` relationships
when a topic-specific meaning narrows or replaces a project term.

The lifecycle is **proposed → agreed → retired**. The agent proposes a term;
the user agrees to the exact displayed definition. Retirement uses the user's
own words for an agreed term.

```bash
expnote methodology glossary list --project ppo
expnote methodology glossary list --project ppo --topic 20260105_trpo-to-ppo
expnote methodology glossary agree TERM-0001 --expected-version 1 \
  --agent <model> --quote "Agreed" --apply
expnote methodology glossary retire TERM-0001 --agent <model> --quote "Retire this term" --apply
```

Agreeing and retiring are **your** acts. You do them on the Web page; the CLI
form is for an agent relaying your words, so it names the agent and quotes
you verbatim (see {doc}`authorship`).

:::{note}
`methodology glossary agree` handles **project** terms only. For a topic term
(in the sample, `TERM-0002` and `TERM-0003` belong to topic
`20260119_clip-vs-kl`) it refuses with `USAGE_BAD_OPTION`. You agree a topic
term on the topic page, or the agent records it, with your words as the basis,
in the glossary part of its `methodology respond` reply.
:::

`glossary list --format markdown` renders `GLOSSARY.md`. Round exports include
the live glossary in the bundle and render it in `METHODOLOGY.md`.

## Web location

Open `#/p/ppo/methodology`. The index shows project terms and the topic view
shows project terms plus terms scoped to that topic. Proposed terms remain
visible until the user agrees or rejects them.

The built-in sample contains `TERM-0001`, `TERM-0002` and `TERM-0003`; inspect
them with `expnote methodology glossary list --project ppo --all`.
In the sample, TERM-0001 “trust-region target” is project-wide:
it is useful across the whole `ppo` study. TERM-0002 “clip range” and
TERM-0003 “KL-penalty variant” belong to the later `20260119_clip-vs-kl`
topic; they describe the epsilon and penalty variant used for that follow-up
discussion rather than every project decision.

This is not the list of expnote documentation terms. That separate list is
{doc}`/reference/glossary`.
