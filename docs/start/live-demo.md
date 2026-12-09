(live-demo)=

# Live demo: the TRPO to PPO sample in your browser

This page embeds the real expnote Web UIs — the Research UI and the Runs
UI with Plotly charts and the benchmark matrix — running entirely on a
static snapshot of the built-in sample project. The sample is the same
one you get locally with `expnote demo init`: a synthetic TRPO versus
PPO-clip study with a closed plan, a confirmed result, findings, four
runs, an analysis document and a methodology store with work waiting for
you. No server is involved, every number is synthetic, and the snapshot
is read-only: buttons that would write show a short message instead of
changing anything.

```{raw} html
<div class="expnote-demo-stage expnote-demo-stage--large" data-base="../_static/demo-app" data-height="740" data-lang="en">
  <div class="expnote-demo-toolbar">
    <div class="expnote-demo-pills" role="group" aria-label="Demo scenes">
      <button type="button" data-app="research" data-hash="#/p/ppo">Research Overview</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/methodology">Methodology &amp; Decisions</button>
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
   KL-penalty arm next?), and ruling `RUL-0003` is proposed but not yet
   in force. Then open **Discussions** for the topic behind them: an
   open round with its literature document (`DOC-0003`) and the brief
   that frames the next comparison.
2. **The PLAN-001 to EV to RES chain.** Open **Plans (PLAN-001)**: a
   closed, pre-registered two-arm comparison. Open
   **Evidence & Results** and click the evidence item to see the
   labelled endpoint table, the `trpo-vs-ppo.svg` figure and its
   appendix, then follow the confirmed result readout (`RES-PLAN-001`)
   it feeds.
3. **Four runs and Plotly curves.** **Runs & Plotly Charts** opens the
   `t2p-analysis` document: the return and mean-KL charts are real
   Plotly figures drawn from the sample's CSV series. Use the sidebar
   to browse the four runs (`t2p-trpo-s1` … `t2p-ppo-s2`, two seeds per
   arm) with their Purpose, Relation, Result and Analysis fields.
4. **The benchmark matrix.** **Benchmark Matrix** shows `trpo-vs-ppo`:
   one task, two algorithms, and the cells linked to the runs above —
   including the open **Adaptive-KL** cell, which is exactly the arm
   `DSN-0002` is waiting on.

## Run it locally for the full experience

The online preview is read-only. Locally, the same sample is fully
writable — approve the pending ruling, answer the open decision, label
evidence, reseed a run:

```console
$ expnote demo init
$ expnote web --demo
```

Then open `http://localhost:8765` for runs and benchmarks, and
`http://localhost:8765/research/` for the methodology and plans. To
walk the whole research loop step by step, continue with
{doc}`../tutorials/research`; for the two UIs in detail, see
{doc}`../guides/web-ui-runs` and {doc}`../guides/web-ui-research`.
