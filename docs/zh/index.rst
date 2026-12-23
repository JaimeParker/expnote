:orphan:

expnote 中文文档
================

.. container:: expnote-hero

   .. raw:: html

      <p class="expnote-hero__eyebrow">本地优先的科研与实验工具箱</p>

   .. container:: expnote-hero__lead

      一个本地优先的工具箱，干两件事：把每一次实验和训练 run 记进可查询的登记库，
      并管理科研方法本身——Blueprint、讨论、Plan、执行、Evidence、Result、Analysis
      ——每一步都留下可审计的痕迹。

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

      .. button-ref:: start/mental-model
         :ref-type: doc
         :color: primary
         :outline:
         :class: expnote-cta

         总览

      .. container:: expnote-hero__lang

         Read this page in `English <../index.html>`_

为什么选择 expnote
------------------

.. container:: expnote-section-lead

   为人机协作的实证科研而设计：像 bash 一样轻量的命令行，没有 MCP 的额外开销；
   从实验 run 到科研方法的标准化记录；以及一个清晰的本地 Web UI，让整个流程一目了然。

.. grid:: 1 1 3 3
   :gutter: 3
   :class-container: expnote-advantage-grid

   .. grid-item-card:: :bdg-primary:`无 MCP` 像 bash 一样轻量，极省 token
      :link: guides/agent-protocol
      :link-type: doc
      :shadow: none

      没有 MCP 服务、没有远端服务，也不会在每一轮里塞进庞大的工具 schema。Agent
      像用 ``bash`` 或 ``git`` 一样直接调用 ``expnote ... --json``，读到与用户一致
      的决策、文档、计划和 run——本地直连、快速、极省 token。

   .. grid-item-card:: :bdg-primary:`两大功能` 一个工具，既记日志也管方法
      :link: start/mental-model
      :link-type: doc
      :shadow: none

      实验日志记录你跑了什么、怎么对比，带类型化字段、CSV 曲线和 benchmark 矩阵。
      科研 SOP 再加上 Blueprint、讨论轮次、决策、带闸门的计划和证据，说明方法
      *为什么* 改变。

   .. grid-item-card:: :bdg-primary:`可视化 UI` 比终端或聊天式 GUI 更好操作
      :link: start/live-demo
      :link-type: doc
      :shadow: none

      不必再翻长终端日志或线性聊天记录，去拼凑定过什么、接下来做什么。本地 Web UI
      把待决事项、按小节锚定的批注、关联的计划、曲线和 benchmark 缺口摆进同一个
      结构化工作区。

两大功能
--------

.. container:: expnote-section-lead

   expnote 干两件事，而且各自独立都可用。实验日志单独就能用；科研 SOP 在它周围
   补上计划和决策的痕迹。

.. grid:: 1 1 2 2
   :gutter: 3
   :class-container: expnote-path-grid

   .. grid-item-card:: :bdg-primary:`功能一` 实验与训练日志
      :link: runs/index
      :link-type: doc
      :shadow: none

      **它是做什么的。** 可查询地记录你训练或评估的每一次 run。每条 run 在 SQLite
      里保存 ``Purpose``、``Relation``、``Result``、``Analysis`` 和带类型的
      ``Metadata``。把 run 归进合集里的一个 topic，写带 CSV 曲线的跨 run **分析
      文档**，并在任务 × 算法的 **benchmark 矩阵** 里比较各组。

      **什么时候用。** 只要你想记住试过什么、得分如何、怎么对比——哪怕根本没有
      科研项目。Run 登记库单独就能用。

      **从这里开始：** :doc:`runs/index` → :doc:`tutorials/experiments` 从零记录
      一项小型训练研究，或者 :doc:`concepts/run-registry` 看对象模型。

   .. grid-item-card:: :bdg-primary:`功能二` 科研 SOP
      :link: sop/index
      :link-type: doc
      :shadow: none

      **它是做什么的。** 把科研方法本身作为一条可追溯的路径来管理：保存整项研究的
      一份 **Blueprint**，在讨论轮次里讨论开放问题，把它们变成 Decision 和
      Ruling，再让每份预先注册的 **Plan** 依次经过执行、Evidence、经确认的
      **Result**、Finding，以及可选的汇总 **Analysis**，最后回流到方法论。

      **什么时候用。** 当一项研究需要被记住的问题、决策、批准和证据，而不只是
      一串 run 日志。内置示例里有一个已关闭的第一轮闭环、一份带待批提议的
      Blueprint，以及三个待批的术语。

      **从这里开始：** :doc:`sop/index` → :doc:`concepts/research-loop` 看闭环，
      或者 :doc:`tutorials/research` 读一个走完的轮次。

.. admonition:: 两大功能如何衔接

   Run 登记库单独可用，科研 SOP 在它周围补上决策痕迹。两者的连接就是一条明确的
   命令：计划里的执行步骤用 ``expnote exec advance EXEC --to running --run RUN_ID``
   绑定已存在的登记库 run。Evidence 只能引用绑定到该执行步骤的 run；SOP 从不创建
   或启动 run。科研项目按名字关联一个工作区，run 记录留在原处。

   图、谁做什么（用户还是 agent）以及两个 Web 应用见 :doc:`start/mental-model`。

在线体验 TRPO 到 PPO 真实 Web UI
-----------------------------------

.. container:: expnote-section-lead

   下面两个 Web 应用是真实的 UI，运行在内置示例的静态快照上——不需要服务器，
   数据是合成的，只读。用场景按钮在方法记录队列、Blueprint、PLAN-001、证据图、
   Plotly 图表和 benchmark 矩阵之间跳转；全尺寸版本和导览见
   :doc:`start/live-demo` 页面。

.. raw:: html

   <div class="expnote-demo-stage" data-base="../_static/demo-app" data-height="600">
     <div class="expnote-demo-toolbar">
       <div class="expnote-demo-pills" role="group" aria-label="演示场景">
         <button type="button" data-app="research" data-hash="#/p/ppo">研究总览</button>
         <button type="button" data-app="research" data-hash="#/p/ppo/methodology">方法记录与决策</button>
         <button type="button" data-app="research" data-hash="#/p/ppo/methodology/blueprint">Blueprint</button>
         <button type="button" data-app="research" data-hash="#/p/ppo/methodology/topic/20260119_clip-vs-kl">讨论</button>
         <button type="button" data-app="research" data-hash="#/p/ppo/plan/PLAN-001">计划（PLAN-001）</button>
         <button type="button" data-app="research" data-hash="#/p/ppo/ev">证据与结果</button>
         <button type="button" data-app="runs" data-hash="#/doc/t2p-analysis">Run 与 Plotly 图表</button>
         <button type="button" data-app="runs" data-hash="#/benchmark/trpo-vs-ppo">Benchmark 矩阵</button>
       </div>
       <div class="expnote-demo-actions">
         <span class="expnote-demo-badge">只读预览 · <code>expnote web --demo</code></span>
         <a class="expnote-demo-open" href="../_static/demo-app/research/index.html?lang=zh#/p/ppo" target="_blank" rel="noopener">全屏打开 ↗</a>
       </div>
     </div>
     <iframe class="expnote-demo-frame" title="在线 expnote Web UI 演示：TRPO 到 PPO 示例" loading="lazy" src="../_static/demo-app/research/index.html?lang=zh#/p/ppo"></iframe>
   </div>

如何开始
--------

.. container:: expnote-section-lead

   装好 expnote，生成内置示例，再打开两个 Web 应用。示例里的每个数字都是合成的。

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

.. toctree::
   :maxdepth: 2
   :caption: 快速开始
   :hidden:

   start/install
   start/mental-model
   start/quickstart
   start/live-demo
   start/faq
   tutorials/index

.. toctree::
   :maxdepth: 2
   :caption: 实验与训练日志
   :hidden:

   runs/index
   concepts/run-registry
   tutorials/experiments
   guides/web-ui-runs
   guides/run-templates
   guides/run-templates-extending

.. toctree::
   :maxdepth: 2
   :caption: 科研 SOP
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
   :caption: 工作原理
   :hidden:

   concepts/index
   concepts/authorship
   concepts/records-and-stores
   concepts/state-machines

.. toctree::
   :maxdepth: 2
   :caption: 操作指南
   :hidden:

   guides/index

.. toctree::
   :maxdepth: 2
   :caption: 参考
   :hidden:

   reference/index

.. toctree::
   :maxdepth: 2
   :caption: 模板
   :hidden:

   templates/training-record-example
   templates/plan-exec-evidence-result
