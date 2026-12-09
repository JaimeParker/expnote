:orphan:

expnote 中文文档
================

.. container:: expnote-hero

   .. raw:: html

      <p class="expnote-hero__eyebrow">本地优先的实验与科研方法记录工具</p>

   .. container:: expnote-hero__lead

      一个本地优先的工具箱，覆盖一次实验背后的完整链路：用 SQLite 记录实验与
      benchmark，保存做出这些决定的科研方法记录，并让 AI agent 通过 JSON 协议
      操作同一份数据。

   .. container:: expnote-hero__actions

      .. button-ref:: start/quickstart
         :ref-type: doc
         :color: primary
         :class: expnote-cta

         快速上手

      .. button-ref:: start/live-demo
         :ref-type: doc
         :color: primary
         :outline:
         :class: expnote-cta

         在线演示

      .. button-ref:: concepts/index
         :ref-type: doc
         :color: primary
         :outline:
         :class: expnote-cta

         核心概念

      .. container:: expnote-hero__lang

         Read this page in `English <../index.html>`_

为什么选择 expnote
------------------

.. container:: expnote-section-lead

   为人机协作的实证科研而设计：无需 MCP 的轻量命令行、覆盖实验记录分析与科研
   方法的全流程标准化，以及比终端和纯聊天界面更清晰直观的本地 Web UI。

.. grid:: 1 1 3 3
   :gutter: 3
   :class-container: expnote-advantage-grid

   .. grid-item-card:: :bdg-primary:`无 MCP` 像 bash 一样轻量，极省 token
      :link: guides/agent-protocol
      :link-type: doc
      :shadow: none

      无需部署 MCP 服务，也没有远端通信开销，更不会在每轮上下文里塞进庞大的
      工具 schema。Agent 像用 ``bash`` 或 ``git`` 一样直接调用
      ``expnote ... --json``，就能读全与用户一致的决策、讨论文档、计划和实验
      记录，本地直连、极省 token。

   .. grid-item-card:: :bdg-primary:`标准化` 科研与实验记录分析全流程规范
      :link: concepts/index
      :link-type: doc
      :shadow: none

      同时把两层实证工作沉淀为统一规范：实验记录与分析层固定 ``Purpose``、
      ``Relation``、``Result``、``Metadata``、``Analysis``、版本化 CSV 曲线与
      benchmark 矩阵；科研方法层以 ``RUL`` / ``DSN`` / ``QST`` / ``FND`` /
      ``RSK`` 与带闸门的 ``PLAN → EXEC → EV → RES → Finding`` 闭环推进每一步。

   .. grid-item-card:: :bdg-primary:`更清晰` 比终端或聊天式 GUI 更好操作
      :link: start/live-demo
      :link-type: doc
      :shadow: none

      不再在长终端输出或线性聊天记录里翻找“定过什么、还缺什么”。本地 Web UI
      把待决事项、按小节锚定的讨论批注、计划证据链、实验曲线与 benchmark 缺口
      清晰呈现，人类审阅、批注和拍板一眼明了。

expnote 能做什么
----------------

.. container:: expnote-section-lead

   两层各自独立。实验登记本身就能单独用；科研与方法记录这一层在你需要时补上
   完整的可追溯链路。

.. figure:: ../_static/img/architecture.svg
   :alt: expnote 的两层结构总览：独立的、使用 SQLite 的实验登记库，包含 workspace、MOC、run、doc 与 benchmark；可选的科研与方法记录层，其中方法记录（RUL、DSN、QST、FND、RSK）存放在 SQLite 中，而科研循环笔记（PLAN、EXEC、EV、RES）是普通的本地 Markdown 文件；一个进程同时提供 / 上的 Run Registry、/research/ 上的 Research UI 和 expnote --json 的 agent 协议。
   :width: 100%

   实验登记可以单独使用；科研层通过带类型的链接挂到它上面，同一个进程提供两个
   Web 应用和一条 JSON 命令行。

.. grid:: 1 2 3 3
   :gutter: 3
   :class-container: expnote-capability-grid

   .. grid-item-card:: :bdg-primary:`SQLite` 实验登记与 benchmark
      :link: concepts/run-registry
      :link-type: doc
      :shadow: none

      run、topic、MOC 都存在 SQLite 里，``Purpose``、``Relation``、``Result``、
      ``Metadata``、``Analysis`` 都是正式字段。跨 run 的分析文档用版本化的 CSV
      数据画图；benchmark 以任务为行、算法为列，每个格子链接一次 run，空着的
      格子就是还没做的对照。

   .. grid-item-card:: :bdg-primary:`记录` 方法记录与讨论
      :link: concepts/methodology-records
      :link-type: doc
      :shadow: none

      Ruling（``RUL-``）、Decision（``DSN-``）、Question（``QST-``）、Finding
      （``FND-``）、Risk（``RSK-``）和协作约定由带类型的链接连起来。文档正文按版本
      存在 SQLite 中，批注发布时带上用户选择的处理方式，思维导图和 ``trace``
      由活链接现算生成。

   .. grid-item-card:: :bdg-primary:`闸门` 从计划到结论的科研闭环
      :link: concepts/research-loop
      :link-type: doc
      :shadow: none

      ``PLAN → EXEC 冻结 → EV → RES → Finding → 结题``。审批前必须记录这份计划
      要检验什么；冻结会存下规则摘要的哈希；用户给证据打标签并审阅结论；只要
      产出的 Finding 还没落实，结题就会被拒绝。

   .. grid-item-card:: :bdg-primary:`本地` 两个本地 Web UI
      :link: guides/web-ui-runs
      :link-type: doc
      :shadow: none

      一个服务，两个应用：``/`` 是 run 与 benchmark，``/research/`` 是科研与方法
      记录。每个页面都是同一份数据的一个视图，科研一侧见
      :doc:`guides/web-ui-research`。

   .. grid-item-card:: :bdg-primary:`JSON` 人机协作协议
      :link: guides/agent-protocol
      :link-type: doc
      :shadow: none

      ``--json`` 信封、默认只预演（退出码 4），以及一条明确的边界：agent 用
      ``--agent <model>`` 写入，属于用户的动作必须带上用户本人的话（``--quote``、
      ``--choice``）。``methodology inbox`` 和 ``next --owner`` 说明双方各自欠什么。

   .. grid-item-card:: :bdg-primary:`可搬迁` 备份、迁移与可搬迁
      :link: guides/backup-and-restore
      :link-type: doc
      :shadow: none

      带校验和的完整导出包、用 ``workspace pack`` / ``unpack`` 搬迁 run 工作区、
      自动的 schema 迁移（并留下 ``*.vN.bak`` 副本），以及始终是纯 Markdown 的
      vault —— Obsidian 是可选，不是前提。

在线体验 TRPO 到 PPO 真实 Web UI
-----------------------------------

.. container:: expnote-section-lead

   下面是两个 Web 应用的真实界面，运行在内置示例的静态快照上——不需要
   服务器，数据是合成的，只读。用场景按钮在方法记录队列、PLAN-001、
   证据图、Plotly 图表和 benchmark 矩阵之间跳转；全尺寸版本和导览见
   :doc:`start/live-demo` 页面。

.. raw:: html

   <div class="expnote-demo-stage" data-base="../_static/demo-app" data-height="600">
     <div class="expnote-demo-toolbar">
       <div class="expnote-demo-pills" role="group" aria-label="演示场景">
         <button type="button" data-app="research" data-hash="#/p/ppo">研究总览</button>
         <button type="button" data-app="research" data-hash="#/p/ppo/methodology">方法记录与决策</button>
         <button type="button" data-app="research" data-hash="#/p/ppo/methodology/topic/20260119_clip-vs-kl">讨论</button>
         <button type="button" data-app="research" data-hash="#/p/ppo/plan/PLAN-001">计划（PLAN-001）</button>
         <button type="button" data-app="research" data-hash="#/p/ppo/ev">证据与结论</button>
         <button type="button" data-app="runs" data-hash="#/doc/t2p-analysis">Run 与 Plotly 图表</button>
         <button type="button" data-app="runs" data-hash="#/benchmark/trpo-vs-ppo">Benchmark 矩阵</button>
       </div>
       <div class="expnote-demo-actions">
         <span class="expnote-demo-badge">只读预览 · <code>expnote web --demo</code></span>
         <a class="expnote-demo-open" href="../_static/demo-app/research/index.html#/p/ppo" target="_blank" rel="noopener">全屏打开 ↗</a>
       </div>
     </div>
     <iframe class="expnote-demo-frame" title="在线 expnote Web UI 演示：TRPO 到 PPO 示例" loading="lazy" src="../_static/demo-app/research/index.html#/p/ppo"></iframe>
   </div>

如何开始
--------

.. container:: expnote-section-lead

   装好 expnote，生成内置示例，再打开两个 Web UI。示例里的所有数字都是合成的。

.. tab-set::

   .. tab-item:: 安装

      .. code-block:: bash

         git clone https://github.com/JaimeParker/expnote
         cd expnote
         python -m venv .venv && . .venv/bin/activate
         python -m pip install -e ".[research]"

   .. tab-item:: 运行示例

      .. code-block:: bash

         expnote demo init      # 内置的 TRPO → PPO 示例，数据全部是合成的
         expnote web --demo     # / 是 run，/research/ 是科研

   .. tab-item:: 预期输出

      .. code-block:: text

         sample ready: <data home>/expnote/demos/trpo-to-ppo
         project: ppo  workspace: ppo-runs
         next: expnote check --project ppo ; expnote web --demo

按你手上的事情选一条路：

.. grid:: 1 1 3 3
   :gutter: 3
   :class-container: expnote-path-grid

   .. grid-item-card:: :bdg-info:`路径 1` 记录训练与 benchmark
      :link: tutorials/experiments
      :link-type: doc
      :shadow: none

      登记两次 run，查询结果，把它们链进一个 benchmark 矩阵，然后在 Web UI 里
      看。实验登记本身完全独立：不需要 vault，也不需要科研项目。先读
      :doc:`start/install`，再走这篇教程。

   .. grid-item-card:: :bdg-info:`路径 2` 跑完整的科研闭环
      :link: start/quickstart
      :link-type: doc
      :shadow: none

      内置示例里有一份已结题的计划、一份已确认的结论、若干 Finding，以及一个
      还有三项在等你处理的方法记录库。``expnote demo init`` 加 ``expnote
      web --demo`` 大约一分钟，:doc:`tutorials/research` 带你走完整个闭环。

   .. grid-item-card:: :bdg-info:`路径 3` 和 AI agent 协作
      :link: guides/agent-protocol
      :link-type: doc
      :shadow: none

      把同一份数据交给 agent：到处都有 ``--json``，默认只预演，再加上署名规则，
      保证属于用户的决定始终是用户自己的。为什么命令要 ``--quote``，见
      :doc:`concepts/authorship`。

.. toctree::
   :maxdepth: 2
   :caption: 快速开始
   :hidden:

   start/install
   start/quickstart
   start/live-demo
   start/mental-model
   start/faq

.. toctree::
   :maxdepth: 2
   :caption: 核心概念
   :hidden:

   concepts/index

.. toctree::
   :maxdepth: 2
   :caption: 实战教程
   :hidden:

   tutorials/index

.. toctree::
   :maxdepth: 2
   :caption: 操作指南
   :hidden:

   guides/index

.. toctree::
   :maxdepth: 2
   :caption: 参考与模板
   :hidden:

   reference/index
   templates/training-record-example
   templates/plan-exec-evidence-result
