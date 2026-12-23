expnote
=========

.. container:: expnote-hero

   .. raw:: html

      <p class="expnote-hero__eyebrow">Local-first research &amp; experiment toolkit</p>

   .. container:: expnote-hero__lead

      One local-first toolkit for two jobs: record every experiment and
      training run in a queryable registry, and manage the research method
      itself — Blueprint, discussion, Plan, execution, Evidence, Result,
      Analysis — with a paper trail.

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

      .. button-ref:: start/mental-model
         :ref-type: doc
         :color: primary
         :outline:
         :class: expnote-cta

         Overview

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

   .. grid-item-card:: :bdg-primary:`Two functions` One tool for the log and the method
      :link: start/mental-model
      :link-type: doc
      :shadow: none

      The experiment log records what you ran and how it compared, with types,
      CSV-backed charts and benchmark matrices. The research SOP adds the
      Blueprint, discussion rounds, decisions, gated plans and evidence that
      explain *why* the method changed.

   .. grid-item-card:: :bdg-primary:`Visual UI` Clearer to operate than terminal or chat GUIs
      :link: start/live-demo
      :link-type: doc
      :shadow: none

      Stop hunting through long terminal logs or linear chat threads to piece
      together what was decided and what comes next. The local Web UI lays out
      pending decisions, section-anchored comments, linked plans, curves and
      benchmark gaps in one structured workspace.

The two functions
-----------------

.. container:: expnote-section-lead

   expnote does two jobs that stay useful independently. The experiment log
   works on its own; the research SOP adds the planning and decision trail
   around it.

.. grid:: 1 1 2 2
   :gutter: 3
   :class-container: expnote-path-grid

   .. grid-item-card:: :bdg-primary:`Function 1` Experiment &amp; training logs
      :link: runs/index
      :link-type: doc
      :shadow: none

      **What it is for.** A queryable record of every run you train or
      evaluate. Each run keeps a ``Purpose``, ``Relation``, ``Result``,
      ``Analysis`` and typed ``Metadata`` in SQLite. Group runs into a topic
      inside a collection, write cross-run **analysis documents** with
      CSV-backed charts, and compare arms in a task × algorithm **benchmark
      matrix**.

      **When to use it.** Any time you want to remember what you tried, what
      it scored, and how it compared — even with no research project at all.
      The Run Registry works on its own.

      **Start here:** :doc:`runs/index` → :doc:`tutorials/experiments` to
      record a small training study from scratch, or
      :doc:`concepts/run-registry` for the object model.

   .. grid-item-card:: :bdg-primary:`Function 2` Research SOP
      :link: sop/index
      :link-type: doc
      :shadow: none

      **What it is for.** Managing the research method itself as a paper
      trail: keep a **Blueprint** of the whole study, discuss open questions
      in rounds, turn them into Decisions and Rulings, and gate each
      pre-registered **Plan** through execution, Evidence, a confirmed
      **Result**, findings, and an optional summary **Analysis** that feeds
      back into the methodology.

      **When to use it.** When a study needs remembered questions, decisions,
      approvals and evidence rather than just a log of runs. The built-in
      sample has a closed first loop, a Blueprint with a waiting proposal,
      and three proposed glossary terms.

      **Start here:** :doc:`sop/index` → :doc:`concepts/research-loop` for the
      loop, or :doc:`tutorials/research` to read a finished cycle.

.. admonition:: How the two functions connect

   The Run Registry works on its own, and the Research SOP adds the decision
   trail around it. The connection is one explicit command: a planned
   execution step binds existing registry runs with
   ``expnote exec advance EXEC --to running --run RUN_ID``. Evidence may only
   cite runs bound to its execution; the SOP never creates or launches runs.
   A research project links a workspace by name, and the run records stay
   where they are.

   See :doc:`start/mental-model` for the diagram, who acts (user vs agent),
   and the two Web apps.

Explore the live TRPO to PPO Web UI
-----------------------------------

.. container:: expnote-section-lead

   The two web apps below are the real UIs running on a static snapshot of
   the built-in sample — no server, synthetic data, read-only. Use the pills
   to jump between the methodology queue, the Blueprint, PLAN-001, the
   evidence figure, the Plotly charts and the benchmark matrix; the
   :doc:`start/live-demo` page has the full-size version and a guided tour.

.. raw:: html

   <div class="expnote-demo-stage" data-base="_static/demo-app" data-height="600">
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

.. toctree::
   :maxdepth: 2
   :caption: Getting started
   :hidden:

   start/install
   start/mental-model
   start/quickstart
   start/live-demo
   start/faq
   tutorials/index

.. toctree::
   :maxdepth: 2
   :caption: Experiment & training logs
   :hidden:

   runs/index
   concepts/run-registry
   tutorials/experiments
   guides/web-ui-runs
   guides/run-templates
   guides/run-templates-extending

.. toctree::
   :maxdepth: 2
   :caption: Research SOP
   :hidden:

   sop/index
   concepts/research-loop
   concepts/blueprint
   concepts/documents-and-rounds
   concepts/methodology-records
   concepts/glossary-terms
   concepts/annotations
   concepts/evidence-result-analysis
   tutorials/research
   tutorials/research-next-cycle
   tutorials/agent-round
   guides/web-ui-research
   guides/settings

.. toctree::
   :maxdepth: 2
   :caption: How it works
   :hidden:

   concepts/index
   concepts/authorship
   concepts/records-and-stores
   concepts/state-machines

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
