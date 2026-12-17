expnote
=========

.. container:: expnote-hero

   .. raw:: html

      <p class="expnote-hero__eyebrow">Local-first research &amp; experiment toolkit</p>

   .. container:: expnote-hero__lead

      One local-first toolkit for the loop behind an experiment: record runs and
      benchmarks in SQLite, keep the methodology that decided them, and let your
      agent work the same records through a JSON protocol.

   .. container:: expnote-hero__actions

      .. button-ref:: start/quickstart
         :ref-type: doc
         :color: primary
         :class: expnote-cta

         Quickstart

      .. button-ref:: start/live-demo
         :ref-type: doc
         :color: primary
         :outline:
         :class: expnote-cta

         Live Demo

      .. button-ref:: concepts/index
         :ref-type: doc
         :color: primary
         :outline:
         :class: expnote-cta

         Concepts

      .. container:: expnote-hero__lang

         Read this page in `简体中文 <zh/index.html>`_

Why expnote
-----------

.. container:: expnote-section-lead

   Built for human–agent empirical research: a bash-light CLI with no MCP
   overhead, standardized records from experiment runs to methodology, and a
   visual local Web UI that keeps the whole workflow clear.

.. grid:: 1 1 3 3
   :gutter: 3
   :class-container: expnote-advantage-grid

   .. grid-item-card:: :bdg-primary:`No MCP` Lightweight CLI like bash — saves tokens
      :link: guides/agent-protocol
      :link-type: doc
      :shadow: none

      No MCP server, no remote service, and no bloated tool-schema payload in
      every turn. Agents call ``expnote ... --json`` straight from the shell
      like ``bash`` or ``git`` and read the exact same decisions, documents,
      plans and runs as the user — local, fast and token-light.

   .. grid-item-card:: :bdg-primary:`Standardized` End-to-end research, run & analysis workflow
      :link: concepts/index
      :link-type: doc
      :shadow: none

      Standardizes both layers of empirical work: experiment recording and
      analysis (``Purpose``, ``Relation``, ``Result``, ``Metadata``,
      ``Analysis``, versioned CSV charts and benchmark matrices) plus the
      research loop (``RUL`` / ``DSN`` / ``QST`` / ``FND`` / ``RSK`` and gated
      ``PLAN → EXEC → EV → RES → Finding``).

   .. grid-item-card:: :bdg-primary:`Visual UI` Clearer to operate than terminal or chat GUIs
      :link: start/live-demo
      :link-type: doc
      :shadow: none

      Stop hunting through long terminal logs or linear chat threads to piece
      together what was decided and what comes next. The local Web UI lays out
      pending decisions, section-anchored comments, linked plans, curves and
      benchmark gaps in one structured workspace.

What expnote can do
-------------------

.. container:: expnote-section-lead

   Two layers that stay independent. The experiment registry works on its own;
   the research and methodology layer adds the paper trail when you want it.

.. figure:: _static/img/architecture.svg
   :alt: Two-layer expnote overview: a standalone experiment registry in SQLite with workspace, collection, runs, docs and benchmarks; an optional research and methodology layer in which methodology records (RUL, DSN, QST, FND, RSK) live in SQLite while research-loop notes (PLAN, EXEC, EV, RES) are plain local Markdown files; one process serving the Run Registry at /, the Research UI at /research/ and the expnote --json agent protocol.
   :width: 100%

   The registry stands alone; the research layer links to it through typed
   links, and one process serves both web apps plus the JSON command line.

.. grid:: 1 2 3 3
   :gutter: 3
   :class-container: expnote-capability-grid

   .. grid-item-card:: :bdg-primary:`SQLite` Experiment registry and benchmarks
      :link: concepts/run-registry
      :link-type: doc
      :shadow: none

      Runs, topics and collections in SQLite, with ``Purpose``, ``Relation``, ``Result``,
      ``Metadata`` and ``Analysis`` as first-class fields. Cross-run analysis
      documents draw their charts from versioned CSV series, and a benchmark
      matrix keeps tasks as rows, algorithms as columns, and every cell linked
      to one run — including the cells still empty.

   .. grid-item-card:: :bdg-primary:`Records` Methodology records and discussions
      :link: concepts/methodology-records
      :link-type: doc
      :shadow: none

      Rulings (``RUL-``), Decisions (``DSN-``), Questions (``QST-``), Findings
      (``FND-``), Risks (``RSK-``) and working agreements joined by typed links.
      Document text is versioned in SQLite, annotation batches carry the user's
      publish instruction, and the mind map and ``trace`` are generated from the
      live links.

   .. grid-item-card:: :bdg-primary:`Gated` Plan-to-finding research loop
      :link: concepts/research-loop
      :link-type: doc
      :shadow: none

      ``PLAN → EXEC freeze → EV → RES → Finding → close``. Approval needs a
      recorded link to what the plan tests; freezing stores a rules hash; the
      user labels the evidence and reviews the readout; closing refuses while a
      produced Finding is unresolved.

   .. grid-item-card:: :bdg-primary:`Local` Two local Web UIs
      :link: guides/web-ui-runs
      :link-type: doc
      :shadow: none

      One server, two applications: runs and benchmarks at ``/``, research and
      methodology at ``/research/``. Every page is a view over the same records —
      see :doc:`guides/web-ui-research` for the research side.

   .. grid-item-card:: :bdg-primary:`JSON` Human–agent protocol
      :link: guides/agent-protocol
      :link-type: doc
      :shadow: none

      ``--json`` envelopes, dry runs that exit 4, and an explicit boundary: an
      agent writes with ``--agent <model>``, the user's acts carry their own words
      (``--quote``, ``--choice``). ``methodology inbox`` and ``next --owner`` say what
      each side owes the other.

   .. grid-item-card:: :bdg-primary:`Portable` Backup, migration and portability
      :link: guides/backup-and-restore
      :link-type: doc
      :shadow: none

      Complete export bundles with checksums, ``workspace pack`` / ``unpack`` for a
      run registry, automatic schema migration with a ``*.vN.bak`` copy, and a
      vault that stays plain Markdown — Obsidian optional, never required.

Explore the live TRPO to PPO Web UI
-----------------------------------

.. container:: expnote-section-lead

   The two web apps below are the real UIs running on a static snapshot of
   the built-in sample — no server, synthetic data, read-only. Use the pills
   to jump between the methodology queue, PLAN-001, the evidence figure,
   the Plotly charts and the benchmark matrix; the
   :doc:`start/live-demo` page has the full-size version and a guided tour.

.. raw:: html

   <div class="expnote-demo-stage" data-base="_static/demo-app" data-height="600">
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
         <a class="expnote-demo-open" href="_static/demo-app/research/index.html#/p/ppo" target="_blank" rel="noopener">Open fullscreen ↗</a>
       </div>
     </div>
     <iframe class="expnote-demo-frame" title="Live expnote Web UI demo: the TRPO to PPO sample" loading="lazy" src="_static/demo-app/research/index.html#/p/ppo"></iframe>
   </div>

How to start
------------

.. container:: expnote-section-lead

   Install expnote, materialize the built-in sample, and open both web apps. Every
   number in the sample is synthetic.

.. tab-set::

   .. tab-item:: Install

      .. code-block:: bash

         git clone https://github.com/JaimeParker/expnote
         cd expnote
         python -m venv .venv && . .venv/bin/activate
         python -m pip install -e ".[research]"

   .. tab-item:: Run the sample

      .. code-block:: bash

         expnote demo init      # the built-in TRPO → PPO sample, all data synthetic
         expnote web --demo     # runs at /, research at /research/

   .. tab-item:: Expected output

      .. code-block:: text

         sample ready: <data home>/expnote/demos/trpo-to-ppo
         project: ppo  workspace: ppo-runs
         next: expnote check --project ppo ; expnote web --demo

Pick the path that matches what you are doing:

.. grid:: 1 1 3 3
   :gutter: 3
   :class-container: expnote-path-grid

   .. grid-item-card:: :bdg-info:`Path 1` Track runs and benchmarks
      :link: tutorials/experiments
      :link-type: doc
      :shadow: none

      Record two runs, query them, link them into a benchmark matrix, and browse
      the result. The run registry needs nothing else: no vault, no research
      project. Start with :doc:`start/install`, then this tutorial.

   .. grid-item-card:: :bdg-info:`Path 2` Run the full research loop
      :link: start/quickstart
      :link-type: doc
      :shadow: none

      The built-in sample ships a closed plan, a confirmed result, findings, and
      a methodology store with three items waiting for you. ``expnote demo init``
      and ``expnote web --demo`` take about a minute; :doc:`tutorials/research`
      walks the whole loop.

   .. grid-item-card:: :bdg-info:`Path 3` Collaborate with an agent
      :link: guides/agent-protocol
      :link-type: doc
      :shadow: none

      Hand an agent the same store: ``--json`` everywhere, dry runs by default,
      and the authorship rules that keep the user's decisions theirs. See
      :doc:`concepts/authorship` for why a command asks for ``--quote``.

.. toctree::
   :maxdepth: 2
   :caption: Getting started
   :hidden:

   start/install
   start/quickstart
   start/live-demo
   start/mental-model
   start/faq

.. toctree::
   :maxdepth: 2
   :caption: Concepts
   :hidden:

   concepts/index

.. toctree::
   :maxdepth: 2
   :caption: Tutorials
   :hidden:

   tutorials/index

.. toctree::
   :maxdepth: 2
   :caption: Guides
   :hidden:

   guides/index

.. toctree::
   :maxdepth: 2
   :caption: Reference
   :hidden:

   reference/index
   guides/discussion-agent-guide
   agent-quickstart
   research-vault

.. toctree::
   :maxdepth: 2
   :caption: Templates
   :hidden:

   templates/training-record-example
   templates/plan-exec-evidence-result
