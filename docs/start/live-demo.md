(live-demo)=

# Live demo: the TRPO to PPO sample in your browser

This page embeds the real expnote Web UIs — the Research UI and the Runs
UI with Plotly charts and the benchmark matrix — running entirely on a
static snapshot of the built-in sample project. The sample is the same
one you get locally with `expnote demo init`: a standalone, SQLite-carried
research project `ppo` with a synthetic TRPO versus PPO-clip study (closed
`PLAN-001`, frozen and bound stage `PLAN-001-S1`, labelled evidence, confirmed
result, findings, and a draft `PLAN-002`), six runs across two topics (four toy
runs plus two robotics evaluation runs), an analysis document, a two-task ×
three-algorithm benchmark matrix, and a methodology store with three proposed
glossary terms, a proposed working agreement, and a Blueprint whose approved
v1 has a waiting v2 proposal. No server is involved, every number
is synthetic, and the snapshot is read-only: buttons that would write show a
short message instead of changing anything.

```{raw} html
<div class="expnote-demo-stage expnote-demo-stage--large" data-base="../_static/demo-app" data-height="740" data-lang="en">
  <div class="expnote-demo-toolbar">
    <div class="expnote-demo-pills" role="group" aria-label="Demo scenes">
      <button type="button" data-app="research" data-hash="#/p/ppo">Research Overview</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/methodology">Methodology &amp; Decisions</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/methodology/blueprint">Blueprint</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/methodology/topic/20260119_clip-vs-kl">Discussions</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/plan/PLAN-001">Plans (PLAN-001)</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/ev">Evidence &amp; Results</button>
      <button type="button" data-app="runs" data-hash="#/doc/t2p-analysis">Runs &amp; Plotly Charts</button>
      <button type="button" data-app="runs" data-hash="#/benchmark/trpo-vs-ppo">Benchmark Matrix</button>
    </div>
    <div class="expnote-demo-actions">
      <span class="expnote-demo-badge">Read-only · <code>expnote web --demo</code></span>
      <a class="expnote-demo-open" href="../_static/demo-app/research/index.html?lang=en#/p/ppo" target="_blank" rel="noopener">Open fullscreen ↗</a>
    </div>
  </div>
  <iframe class="expnote-demo-frame" title="Live expnote Web UI demo: the TRPO to PPO sample" loading="lazy" src="../_static/demo-app/research/index.html?lang=en#/p/ppo"></iframe>
</div>
```

## A three-minute tour

1. **Methodology and pending decisions.** Open
   **Methodology & Decisions**: the queue at the top is work waiting for
   the user — `DSN-0002` is still open (epsilon sweep or the adaptive
   KL-penalty arm next?), `QST-0002` is open, ruling `RUL-0003` is proposed but
   not yet in force, `WA-0001` is proposed, and the Blueprint has a waiting
   proposal. The project Overview also shows the proposed workflow decision
   `PPO-DEC-0004` for `PLAN-002`. The footer shows the three proposed glossary terms
   (`TERM-0001` … `TERM-0003`). Then open **Blueprint** to compare approved v1
   with the waiting v2 proposal (it adds a write-up step and a later
   longer-runs step, and tightens the update-rule wording), and **Discussions**
   for the topics behind them: the closed `20260105_trpo-to-ppo` round with
   `DOC-0001`/`DOC-0002` and `QST-0001`, and the open *Epsilon or KL-penalty*
   topic with its literature notes (`DOC-0003`).
2. **The PLAN-001 to EV to RES chain.** Open **Plans (PLAN-001)**: a
   closed, pre-registered two-arm comparison, approved by `PPO-DEC-0001` and
   closed by `PPO-DEC-0003`. Its Exec tab links `PLAN-001-S1`, frozen under
   `PPO-DEC-0002` (`expnote exec show PLAN-001-S1` lists the four bound runs);
   the plan's runs are the four toy runs in workspace `ppo-runs`. Open
   **Evidence & Results** and click the evidence item (`DOC-0006`, appendix
   `DOC-0007`) to see the user's labelled endpoint table, the `trpo-vs-ppo.svg`
   figure and its appendix, then follow the user-reviewed, confirmed result
   readout (`RES-PLAN-001`, `DOC-0008`) it feeds.
3. **Six runs and Plotly curves.** **Runs & Plotly Charts** opens the
   `t2p-analysis` document: the return and mean-KL charts are real
   Plotly figures drawn from the sample's CSV series and link the four toy
   runs (`t2p-trpo-s1`, `t2p-trpo-s2`, `t2p-ppo-s1`, `t2p-ppo-s2`). Use the
   sidebar to browse the six runs in two topics: those four with their
   Purpose, Relation, Result and Analysis fields, and the robotics topic
   *Arm policy evaluation (robotics)* with `rt-eval-a`/`rt-eval-b`, the
   `robotics-policy-eval` template, rig revisions 1 and 2, and success `k/n`.
4. **The benchmark matrix.** **Benchmark Matrix** shows `trpo-vs-ppo`:
   two tasks (*Toy locomotion*, *Adaptive-KL*) × three algorithms (TRPO,
   PPO-clip, Adaptive-KL). Only the *Toy locomotion* cells for TRPO and
   PPO-clip are linked; the other four are open, including the
   **Adaptive-KL** column that the KL-penalty option of `DSN-0002` would fill.

## Run it locally for the full experience

The online preview is read-only. Locally, the same sample is fully
writable — approve the pending ruling and Blueprint proposal, answer the open
decision, decide `PPO-DEC-0004`, label evidence, reseed a run:

```console
$ expnote demo init
$ expnote web --demo
```

Then open `http://localhost:8765` for runs and benchmarks, and
`http://localhost:8765/research/` for the methodology and plans. To
walk the whole research loop step by step, continue with
{doc}`../tutorials/research`; for the two UIs in detail, see
{doc}`../guides/web-ui-runs` and {doc}`../guides/web-ui-research`.
