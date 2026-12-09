:orphan:

expnote 中文文档
================

.. container:: expnote-home-intro

   一个本地优先的工具箱，覆盖一次实验背后的完整链路：用 SQLite 记录实验与
   benchmark，保存做出这些决定的科研方法记录，并让 AI agent 通过 JSON 协议
   操作同一份数据。

   `English <../index.html>`_

.. grid:: 1 2 3 3
   :gutter: 3

   .. grid-item-card:: 实验登记与 benchmark
      :link: concepts/run-registry
      :link-type: doc
      :shadow: none

      run、topic、MOC 都存在 SQLite 里，``Purpose``、``Relation``、``Result``、
      ``Metadata``、``Analysis`` 都是正式字段。跨 run 的分析文档用版本化的 CSV
      数据画图；benchmark 以任务为行、算法为列，每个格子链接一次 run，空着的
      格子就是还没做的对照。

   .. grid-item-card:: 方法记录与讨论
      :link: concepts/methodology-records
      :link-type: doc
      :shadow: none

      Ruling（``RUL-``）、Decision（``DSN-``）、Question（``QST-``）、Finding
      （``FND-``）、Risk（``RSK-``）和协作约定由带类型的链接连起来。文档正文按版本
      存在 SQLite 中，批注发布时带上用户选择的处理方式，思维导图和 ``trace``
      由活链接现算生成。

   .. grid-item-card:: 从计划到结论的科研闭环
      :link: concepts/research-loop
      :link-type: doc
      :shadow: none

      ``PLAN → EXEC 冻结 → EV → RES → Finding → 结题``。审批前必须记录这份计划
      要检验什么；冻结会存下规则摘要的哈希；用户给证据打标签并审阅结论；只要
      产出的 Finding 还没落实，结题就会被拒绝。

   .. grid-item-card:: 两个本地 Web UI
      :link: guides/web-ui-runs
      :link-type: doc
      :shadow: none

      一个服务，两个应用：``/`` 是 run 与 benchmark，``/research/`` 是科研与方法
      记录。每个页面都是同一份数据的一个视图，科研一侧见
      :doc:`guides/web-ui-research`。

   .. grid-item-card:: 人机协作协议
      :link: guides/agent-protocol
      :link-type: doc
      :shadow: none

      ``--json`` 信封、默认只预演（退出码 4），以及一条明确的边界：agent 用
      ``--agent <model>`` 写入，属于用户的动作必须带上用户本人的话（``--quote``、
      ``--choice``）。``methodology inbox`` 和 ``next --owner`` 说明双方各自欠什么。

   .. grid-item-card:: 备份、迁移与可搬迁
      :link: guides/backup-and-restore
      :link-type: doc
      :shadow: none

      带校验和的完整导出包、用 ``workspace pack`` / ``unpack`` 搬迁 run 工作区、
      自动的 schema 迁移（并留下 ``*.vN.bak`` 副本），以及始终是纯 Markdown 的
      vault —— Obsidian 是可选，不是前提。

如何开始
--------

.. code-block:: bash

   git clone https://github.com/JaimeParker/expnote
   cd expnote
   python -m venv .venv && . .venv/bin/activate
   python -m pip install -e ".[research]"
   expnote demo init      # 内置的 TRPO → PPO 示例，数据全部是合成的
   expnote web --demo     # / 是 run，/research/ 是科研

按你手上的事情选一条路：

.. grid:: 1 1 3 3
   :gutter: 3

   .. grid-item-card:: 1. 记录训练与 benchmark
      :link: tutorials/experiments
      :link-type: doc
      :shadow: none

      登记两次 run，查询结果，把它们链进一个 benchmark 矩阵，然后在 Web UI 里
      看。实验登记本身完全独立：不需要 vault，也不需要科研项目。先读
      :doc:`start/install`，再走这篇教程。

   .. grid-item-card:: 2. 跑完整的科研闭环
      :link: start/quickstart
      :link-type: doc
      :shadow: none

      内置示例里有一份已结题的计划、一份已确认的结论、若干 Finding，以及一个
      还有三项在等你处理的方法记录库。``expnote demo init`` 加 ``expnote
      web --demo`` 大约一分钟，:doc:`tutorials/research` 带你走完整个闭环。

   .. grid-item-card:: 3. 和 AI agent 协作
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
