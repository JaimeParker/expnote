用 Research 开展科研
====================

这篇教程用两条简短的合成损失曲线，走完定义比较、记录决策、整理证据和审阅
结论的流程。用 CLI 提交草案，用 Research Web UI 完成审批和审阅。

建立研究项目
------------

使用 Python 3.11 或更新版本和 Bash。在检出的
`expnote 仓库 <https://github.com/JaimeParker/expnote>`_ 中，创建虚拟环境并安装
Research 和绘图依赖。

.. code-block:: bash

   python -m venv .venv
   . .venv/bin/activate
   python -m pip install -e '.[research,charts]'

后续 CLI 命令在同一个 shell 中运行。vault 保存你编写的计划、执行计划、证据
和结论 Markdown 笔记。关联的工作区用 SQLite 保存训练记录。Research 的决策
数据库和索引位于 vault 外，并把决策备份导出到 ``ops/decisions.jsonl``。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start project
   :end-before: # end project

在同一个 shell 中启动后台 Web UI，打开
``http://localhost:8765/research/`` 并选择 **Warmup study**。
如果 8765 已被占用，可以用 ``--port`` 指定另一个端口，并修改浏览器地址。

.. code-block:: bash

   expnote web --workspace warmup-runs --detach --no-open

方法论讨论与批注反馈
--------------------

提出 Plan 前，先走通 **方法论 / Discussion → Decision → Plan → Exec →
Evidence → Result**。层级为 **Topic → Round（terminal | documents）→ Document**：
每轮至多一份 summary，也可以完全没有。反馈和阅读游标保存在 vault 外的 SQLite，
Markdown 本身仍可独立阅读。

创建并查看主题：

.. code-block:: bash

   expnote discuss topic new 20261207_warmup-method --title 'Warmup methodology' --apply
   expnote discuss topic list --json
   expnote discuss topic show 20261207_warmup-method --json
   expnote discuss round open --topic 20261207_warmup-method --mode documents --apply

可以省略显式开启轮次：首次 publish、respond 或 relay 会按需开启。
无法唯一推断主题时，用 ``--topic`` 指定。新文档使用编号文件名，并包含作者信息块
（Model、Dispatcher、Date、Status，也接受“模型、派发者、日期、状态”）。
``reports/NN_name.md`` 为报告，顶层文件为 summary；用 ``--as-note`` 发布普通笔记。
``publish`` 从文件读取标题和作者信息。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start discussion
   :end-before: # end discussion

文档轮次采用四条命令，最后检查页面是否已是最新：

.. code-block:: bash

   expnote discuss read --json
   expnote discuss publish reports/07_analysis.md 08_summary.md --apply
   expnote discuss respond response.yaml --apply
   expnote discuss ack --upto 42 --apply
   expnote discuss turn check

把 42 换成 ``read`` 返回的实际 ``cursor``。``read`` 不确认已读，但会把磁盘上的
直接修改采集为用户反馈。子 agent 只运行只读的 ``discuss read``，**绝不 ack**；
主 reader 只确认已经处理的内容。``respond`` 会同时确认其中已回复的反馈。
绝不原地修改已经跟踪的文件：先写独立的新文件，再执行
``expnote discuss publish TRACKED-PATH --from replacement.md --apply``。
旧版本的未解决反馈会继续展示，并保留原来的锚点。

一份 YAML 可以合并回复、问题、用户原话和裁定：

.. code-block:: yaml

   round: {mode: documents, close: true}
   replies:
     - to: ANN-0001
       status: answered
       refs: ["08 §2", "reports/07_analysis.md §1"]
       body: "推导见 07 §1。"
   questions:
     - at: "08 §2"
       exact: "the condition"
       body: "这里指哪个条件？"
   relayed:
     - quote: "使用峰值损失。"
       about: topic
   rulings:
     - title: 判读规则
       decided: 使用峰值损失。
       reason: 用户选择了这个标准。
       basis: relayed[0]
   brief:
     model: example-model
     body: |
       报告 07 比较了两个标准，08 做了总结；判读规则已记录。
   ack: upto

一轮工作在页面上结束：用户看的是 Web UI，而不是终端。``brief`` 保存本轮的发现
（至多 2000 字符，写入后不再修改；最新一条显示在 Topic 页面最上方）；也可单独运行
``expnote discuss brief --body-file brief.md --model M --apply``。
``replies[].to`` 还接受 id 列表、决定 ``DQ-0003``（回复挂在该决定下）以及
``round:2`` 或 ``round:2-4``（这些轮次中尚无回复的全部用户反馈）。
把问题当作回答写入的决定，用 ``expnote discuss decision reopen DQ-0003 --reason
'...' --reply '...' --apply`` 重新打开；原回答作为用户原话保留在该决定的讨论串中。
``expnote discuss turn check``（只读，有发现时退出码为 1）报告主题目录中未发布的
文档、既无裁定也无回复的回答、尚无回复的用户反馈，以及用户最近一次操作之后还没有
brief；``read`` 和 ``respond`` 以 warning 形式给出相同的发现。

``relayed`` 只能填写用户实际说过的原话，也可单独运行
``expnote discuss relay --quote '用户原话' --apply``，等待用户确认或纠正。
没有 ``basis`` 的裁定保持 proposed；agent 将反馈标为 settled 或 dismissed 时，
必须提供来源为用户的 ``basis``。不得虚构用户授权。

终端轮次不需要文档：先 ``read --json``，按需执行 ``discuss find '关键词'``，
再用 ``discuss respond - --apply`` 从标准输入提交 YAML：

.. code-block:: yaml

   round: {mode: terminal, close: true}
   ack: upto

按需加入回复或转述。也可显式执行
``expnote discuss round close --topic 20261207_warmup-method --apply`` 关闭轮次。

在 Discussions 中审阅
~~~~~~~~~~~~~~~~~~~~~

打开 Web UI 的 Topic 页面。最上方的 **Latest from the agent（agent 最新进展）**
展示最新的 brief、此前以来发布的文档，以及现在需要用户处理的事项；较早的 brief
折叠显示，等待 agent 的事项标为 agent 的工作，绝不计入用户的待办数。
**Undecided（待你决定）** 每个未决决定占一行：编号、一行摘要（没有摘要时为问题的第一行）
和指向所属文档章节的链接。点开链接即进入该文档，决定卡片位于对应章节标题之后（链接未指明
章节或找不到该标题时位于文档开头，并有说明）：问题、选项和自由回答都在卡片里，结合文档上下文
直接回答。未关联文档的决定，其完整卡片折叠在该行下方。对某个决定点 **Ask back（反问）**，文字会作为提问而
不是回答提交：决定保持未决、等待 agent，agent 的回复显示在该决定的讨论串中。
**Glossary（术语表）** 显示项目级术语和本主题术语：agent 提议的术语排在前面，每条可
**Agree（同意）**、**Edit and agree（修改后同意，用你的措辞）** 或 **Reject（拒绝）**；
已同意的术语折叠在表格中，每条可 **Retire（停用）**。
在反馈页，**Mark as handled（标记为已处理）**（针对用户自己的一条反馈，或某一轮中仍
等待 agent 的全部反馈）把用户认为已经处理的事项移出所有等待计数；**Reopen（重新打开）**
可撤销。**Confirm Queue（确认队列）** 用于确认或纠正 agent
转述的原话及代用户记录的裁定（**Confirm all** 一次确认整个队列）。
**Confirmed for you by the agent（agent 代你确认）** 面板含本项目的代为确认开关，默认关闭：
开启后，agent 记录的带 ``adds`` 说明的条目按这一常设许可由 agent 代用户确认，不进入队列，
而是按时间倒序列在该面板中（附用户原话和说明），每条可 **Reject（拒绝，效果与在队列中拒绝相同）**、
**Flag for my review（放回队列）** 或 **Confirm（确认）**。开启时已在队列中的条目保持不变。
**Current Rulings（当前裁定）** 展示有效的方法论决策。
**Carried-Forward Open Feedback（延续的未解决反馈）** 保留旧文档、旧版本的待处理内容。
**Rounds Timeline（轮次时间线）** 展示模式、文档及带来源引用的回复。
通过 **Find Box（搜索框）** 查找之前的讨论；主题评论和批准无需绑定文档。
文档页支持批注草稿、批量发布、来源锚点、版本历史和差异查看；草稿发布后才交付 agent。

查找已有答案并核对来源：

.. code-block:: bash

   expnote discuss find 'peak loss' --topic 20261207_warmup-method --json
   expnote discuss rulings --topic 20261207_warmup-method --json
   expnote discuss show DOC-ID --version 1 --lines 1:20

导入与导出
~~~~~~~~~~

.. code-block:: bash

   expnote discuss import ./existing-topic --topic imported --json
   expnote discuss import ./existing-topic --topic imported --apply
   expnote discuss export --topic imported --dest ./discussion-export \
     --include-annotations --include-revisions --apply

导入先规划并校验整个目录，再原子提交；保留文件名和字节内容，分配轮次，
将 ``by user:`` 段落导入为用户反馈。可用 ``--map mapping.yaml`` 显式指定归属，
无编号前缀的文件也需要映射。``_expnote/`` 不参与文档导入。
导出保留相对文件名，支持往返还原；可选择包含批注记录及版本快照。
自动生成的 ``_expnote/FEEDBACK.md`` 包含反馈原文、来源摘录、回复和状态，
请勿手改这份投影。``export-store`` 和 ``restore-store`` 管理独立的
``ops/annotations.jsonl`` 备份。写入默认预览，退出码为 4；加 ``--apply`` 才提交。

提出并审批计划
--------------

在计划里写清研究问题、两个实验组和判定标准。``new plan`` 先预览写入，
退出码 4 表示命令等待应用。第二条命令实际写入。随后填充笔记正文，保留自动生成
的 frontmatter。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start plan
   :end-before: # end plan

在 Research 的 **Waiting on you** 中打开 **Approve the warmup study**。
阅读计划，点击 **Approve** 并确认预览。在新项目里，这条决策编号为
``WARMUP-DEC-0001``。

冻结执行计划
------------

执行计划写明要运行的步骤和判定规则。本例沿用获批计划中的标准，因此使用
``--self-approve --no-new-rules``。如果实际研究增加了判定标准，请由用户
确认新规则，再通过 ``--rules-decision`` 冻结执行计划。示例在修改临时 vault
后使用 ``--no-quiet``，方便连续执行。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start execution
   :end-before: # end execution

登记训练并整理证据
------------------

在关联的 SQLite 工作区为每个实验组登记一条 run。用 Python 把合成数值绘制
成 PNG，保存在 vault 中。证据笔记展示图和两个峰值，附录记录 run ID、原始
数值和检查结果。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start runs
   :end-before: # end runs

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start evidence
   :end-before: # end evidence

在 Research 中打开 **Peak loss**。查看图，在 **Value** 列分别为 **No warmup**
和 **Linear warmup** 填入 ``1.20`` 和 ``0.67``。点击 **Save and mark labelled**
并确认预览。证据状态变为 ``labelled``。如果界面提示文件刚被修改，按提示等待后重试。

提交结论并结项
--------------

按预先确定的标准写结论，引用证据并写清适用范围。提交后结论进入
``first-read``。满足阶段检查时，计划进入 ``read-out``。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start result
   :end-before: # end result

从 **Waiting on you** 打开结论，核对引用的证据。点击 **Pass review** 并确认
预览，结论状态变为 ``confirmed``。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start close
   :end-before: # end close

在 Research 中打开计划，用 **Close plan** 填写结项理由，核对预览并确认。
再次运行 ``expnote check``。项目应报告零项失败，计划状态为 ``closed``。
完成后，用 ``kill PID`` 停止后台 Web UI。PID 使用启动命令打印的进程号。

项目配置、偏差记录和备份见 :doc:`/research-vault` （英文）。
给 agent 的 CLI 流程可用 ``expnote guide research`` 查看。

使用 ``expnote discuss map --since-round N --format json|mermaid`` 查看图谱变更。
通过 ``respond.map`` 添加节点、关联证据并更新自身状态。
讨论根目录下生成的 ``_expnote/ROADMAP.md`` 包含各主题的图谱，``_expnote/CONSENSUS.md`` 包含当前裁决，``_expnote/GLOSSARY.md`` 包含已同意的术语（先项目级，再按主题）及尚未同意的提议；主题 Web UI 提供主线图和每轮变更摘要。
