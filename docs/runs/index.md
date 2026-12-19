(en-runs-index)=

# Experiment & training logs

Function 1 of expnote is the **Run Registry**: a queryable SQLite record of
what you ran, what it scored and how it compared. Use it whenever you want a
log of experiments or training runs — with or without a research project. The
registry works on its own: no vault, no methodology store, no research project.

## Object map

```text
workspace (one expnote.sqlite)
├── collection
│   ├── topic
│   │   └── run          (purpose, relation, result, analysis, metadata, status)
│   │       ├── artifact
│   │       └── relation
│   └── analysis doc     (cites several runs of this collection, with charts)
└── benchmark            (workspace-level: task rows × algorithm columns,
                          at most one finished/failed run per cell)
```

A run belongs to exactly one topic, and a topic to exactly one collection.
Analysis documents carry CSV/NPZ-backed charts; a benchmark's empty cell means
"not run yet". The full relationships, cardinality table and the five run
fields are in {doc}`../concepts/run-registry`.

The research SOP connects here at execution: its execution step binds existing
runs with `expnote exec advance EXEC --to running --run RUN_ID`; it never
creates or launches them.

## Start here

- Build a small study from scratch, then compare it with the sample:
  {doc}`../tutorials/experiments`.
- Understand the objects and their relationships:
  {doc}`../concepts/run-registry`.
- Browse the pages at `/`: {doc}`../guides/web-ui-runs`.
- Choose a template for a topic: {doc}`../guides/run-templates`; write your
  own: {doc}`../guides/run-templates-extending`.
