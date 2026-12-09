用 Research 开展科研
====================

这篇教程用两条简短的合成损失曲线，走完记录方法论、定义比较、执行计划、审阅结论，
并用结论支持的 Finding 收束整个循环的流程。用 CLI 记录 agent 的条目，用 Research
Web UI 完成只有用户才能做的步骤。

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
和结论 Markdown 笔记。关联的工作区用 SQLite 保存训练记录。expnote 还在 vault 外
保存两个库：决策库（导出到 ``ops/decisions.jsonl``）以及与之相邻的方法论库。
方法论库保存 Ruling、Decision、Question、Finding 和 Risk，也保存讨论主题、轮次，
以及每个文档版本的正文。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start project
   :end-before: # end project

在同一个 shell 中启动后台 Web UI，打开
``http://localhost:8765/research/`` 并选择 **Warmup study**。
如果 8765 已被占用，可以用 ``--port`` 指定另一个端口，并修改浏览器地址。

.. code-block:: bash

   expnote web --workspace warmup-runs --detach --no-open

记录方法论
----------

expnote 用相互链接的条目记录方法论。命令组是 ``expnote methodology``；
``expnote discuss`` 是同一组命令以旧名称注册的别名，所有 ``expnote discuss ...``
命令行仍然可用。JSON 信封中的 ``command`` 字段给出你实际调用的组名。

每个条目都有带类型前缀的编号：

.. list-table::
   :header-rows: 1

   * - 条目
     - 编号
     - 含义与修改者
   * - Ruling
     - ``RUL-``
     - 项目级共识，分四组（subject、constraints、main-line、evaluation）。
       agent 只能新增、修订或废止；只有用户批准该确切文本后才生效。
   * - Decision
     - ``DSN-``
     - 一个设计点：问题、选项、选定项和理由。由用户的回答决定。次要设计点
       可由 agent 按已发布的方法决定（``decision default``），单列显示，用户可重开。
   * - Question
     - ``QST-``
     - 待解决的问题。任何人都可以提出；由 Finding 回答，或由用户转为 Decision、
       放弃。
   * - Finding
     - ``FND-``
     - 一条陈述，带等级（real-training、toy、derivation、literature）和至少一个来源。
       由 agent 记录；与方法无关时用理由标为 no consequence。
   * - Risk
     - ``RSK-``
     - 已知风险及其兜底方案。风险成真时，其依赖的 Decision 进入 review。
   * - 工作约定
     - ``WA-``
     - 项目的协作约定。agent 只能提议（未生效）；由用户同意，或用户直接添加。
   * - 术语
     - ``TERM-``
     - 术语及其定义。agent 只能提议（未生效）；由用户在主题页面同意。
   * - 计划链接
     - --
     - 计划检验什么（Decision 或 Question）以及 agent 的预测；来源为
       ``methodology`` （``plan link``）或 ``user-request`` （``plan request``）。
   * - 批注批、文档、批注
     - ``BAT-`` ``DOC-`` ``ANN-``
     - 用户发布的一批批注携带其在发布对话框中选择的指示；文档是保存的版本；
       批注是针对某个版本的一条意见。

条目通过带类型的链接相连（``supports``、``contradicts``、``tests``、``produced``、
``supersedes``、``depends-on``、``raised-in``）。链接从不删除，只标记为移除；
生成的思维导图和 ``trace`` 都由有效链接推导。

agent 与用户使用不同的选项。agent 的动作在 ``--agent <model>`` （或
``EXPNOTE_ACTOR=agent:<model>``）中声明模型；``user``、``web`` 和 ``system``
会被拒绝。只有用户能做的动作必须且只能给出 ``--quote '<用户原话>'``、
``--choice '<终端对话框 JSON>'`` 或 ``--choice-file FILE`` 之一；都没有则为
``USER_WORDS_REQUIRED`` （退出码 7）。``--quote`` 是用户逐字节的原话；
``--choice`` 是你确实展示过的对话框，包含选项、选择结果以及每个选项代表的动作。
所有写入默认预览（退出码 4），需要 ``--apply`` 才提交。动作立即生效：没有等待之后
确认的队列；项目采用新模式后 ``relay`` 和 ``ack`` 退役（``methodology inbox``
取代 ``ack``）。

**文档不是文件。** 文档的正文和每个版本都保存在方法论库中。``doc new`` 和
``doc publish`` 只保存正文，不写文件。写文件的命令是 ``doc export``。磁盘上被改动
的文件既不会成为新版本，也不会成为用户反馈：``read`` 和 ``turn check`` 只会给出
``DISCUSS_EXTERNAL_EDIT`` 警告，旧的 ``EXTERNAL_EDIT_PENDING`` 错误已不存在。
用户的 ``by user:`` 批注只有在你为其运行 ``doc import-comments`` 时才会导入。

主题组织轮次和文档：轮次为 ``terminal`` 或 ``documents``；文档轮次至多有一份
summary（也可以没有）和任意数量的报告。批注、回复和 brief 分别属于其所在的轮次和
版本。

下面这段先创建主题、报告、由用户回答的 Decision、Question、提议中的 Ruling、
提议中的工作约定和 Risk，并用用户原话关闭轮次。其中的引语都是教程中明确标注的
用户原话占位符。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start discussion
   :end-before: # end discussion

命令输出给出后续步骤使用的编号：报告为 ``DOC-0001``，判读 Decision 为
``DSN-0001``，Question 为 ``QST-0001``，``RUL-0001`` 仍为 ``proposed``，
``WA-0001`` 仍未生效，``RSK-0001`` 处于开放状态。``doc export`` 写出
``discussions/20261207_warmup-method/reports/01_readout.md``；在此之前没有任何
命令写过这个文件。``methodology status`` 统计已生效的条目和等待用户处理的条目；
由于先设置了 ``export-dir``，关闭轮次的命令同时写出了导出包。

文档轮次的完整流程如下：

.. code-block:: bash

   expnote methodology read --json
   expnote methodology doc new --from /tmp/report.md --kind report --slug waves \
     --title "Wave schedule" --agent example-agent --apply
   expnote methodology doc publish DOC-0002 --from /tmp/waves-v2.md --agent example-agent --apply
   expnote methodology respond round.yaml --agent example-agent --apply
   expnote methodology turn check

``doc new`` 自己分配下一个编号和路径；把正文写到任意位置的临时文件，用 ``--from``
交给它（常规 UTF-8 文件，``-`` 表示标准输入）。``publish <路径> --apply`` 仍可保存
写在主题目录中、已使用最终文件名的文件，同样不写任何文件。已发布文档的新版本用
``doc publish DOC --from FILE``；绝不要原地修改已跟踪文件并指望库会发现变化。
``doc show DOC --version N --lines 1:20`` 打印已保存的版本。没有打开的轮次时，
第一条 ``doc new`` 或 ``respond`` 会开启轮次，``doc new`` 会把它切换为文档轮次
（``ROUND_MODE_SWITCHED``）。

回复用的 YAML 记录本轮所做的工作。采用新模式后，旧键（``relayed``、``rulings``、
``decisions``、``replies``、``questions``、``settle``、``ack``、``map``、
``roadmap`` 和 ``round.basis``）会被拒绝并返回 ``USAGE_RETIRED_KEY``；
方法论键为 ``records``、``links``、``answers`` 和 ``deliver``：

.. code-block:: yaml

   cursor: 4
   answers:
     - decision: DSN-0002
       option: peak
       quote: "use the peak"
   records:
     - finding:
         statement: "The second arm kept the lower peak."
         grade: toy
         sources:
           - {kind: plan-material, planPart: result, target: RES-PLAN-001}
         supports: QST-0001
   links:
     - [PLAN-001, produced, FND-0001]
   brief:
     model: example-agent
     body: |
       判读结果已记录，Finding 回答了该 Question。还有一个 Decision 待处理：
       判读规则。

``answers`` 记录用户的动作及其原话，``records`` 记录你的条目，``links`` 记录条目
之间的带类型链接，``deliver`` 交付回答批注批指示的文档或条目。``replies[].to``
可以是 ``ANN-`` 条目、采用新模式前的 ``DQ-`` 决定、``round:N`` 或 ``round:N-M`` 范围，
或同一文件中转述的用户原话（采用新模式后 ``replies`` 本身会被拒绝）；旧的 ``DQ-`` 编号
在采用新模式后已归档，``decision reopen`` 接受 ``DSN-`` 并要求用户原话。``brief`` 是页面最先展示的内容；一轮工作在
页面上结束，因此先发布、再带 ``brief`` 回复，然后运行 ``turn check`` （只读；有发现
时退出码为 1）并修正它报告的问题。

在 Research UI 中审阅
~~~~~~~~~~~~~~~~~~~~~

用户在项目的 **Methodology（方法论）** 页面工作（``#/p/warmup/methodology``）。
只有三类事项计入用户的队列：待批准的 Ruling 文本、开放的 Decision、审阅中的
Decision。页面自上而下为：

- **Rulings**，每组一块，显示生效中的文本。待批文本显示 “proposed: new text”、
  理由和所属主题，并提供 **Approve** 与 **Reject** 按钮；生效超过 15 条时给出警告。
- **Decisions**：等待你决定（每个选项一个按钮，可加一句说明）、审阅中
  （keep、change、reopen）、已决定（按主题分组并折叠，可 reopen）、
  agent 按方法决定（显示所依据的已发布方法，可 reopen）。
- 开放的 **Questions**、**Risks**，以及用户要求但尚无任何条目链接的计划
  （只读；预测标注为 agent 的判断）。
- 生成的 **思维导图**、主题表，以及折叠的页脚：工作约定与术语表
  （**Agree**、**Edit and agree**、**Reject**；已同意的可停用），项目采用新模式后
  还有可按旧编号搜索的归档区。

项目主页只显示等待用户处理的计数。页面上每个动作都会保存页面当时展示的内容；
载入后已变化的卡片会以过期（``PAGE_STALE``）被拒绝，页面要求重新载入；每个页面
写入 30 秒后放弃（``TIMEOUT``），并说明该动作可能已记录也可能未记录。

每个条目有自己的页面 ``#/p/warmup/m/<id>``——任何编号都可用，包括归档的旧模型
编号。页面显示条目字段、用户原话、来源（种类、标题、锚点，以及目标是否已改变或
丢失）、支持与反对它的 Finding、检验它的计划及其预测，以及依赖它的条目。

主题页面位于方法论页面之下。主题页显示最新 brief、轮次、文档、“Raised here”
（提议的 Ruling、Decision、Question、Risk、带 no consequence 说明的 Finding）、
带用户所选指示的批注批、术语表，以及算法流程图。已移除的面板不再存在：没有
Confirm Queue、没有 “Confirmed for you”、没有 Current Rulings、没有
Carried-Forward 反馈、没有 “Mark as handled”，也没有轮次批准。Ask back 和
Undecided 面板只针对旧的 ``DQ-`` 决定存在，项目采用新模式后其端点返回
``RETIRED_ENDPOINT``。

在文档页，批注停留在写入时的版本上，版本选择器和差异比较针对已保存的版本。
发布一批批注会打开发布对话框，选项来自 ``methodology batch-actions list``：
*rewrite* （新版本）、*research* （新文档）、*free* （用户自己的一句话，以版本、文档
或条目交付）和 *record-only* （作为用户笔记保存，不等待任何交付）。所选选项和输入
的文字都是用户的话。没有指示的批注批会以 ``uninstructed`` 列给 agent，由你询问
用户并用 ``batch instruct`` 记录。发布时返回 409 表示批注批或对话框选项已变化；
关闭对话框并重新载入。

关闭轮次是用户的动作，需要其原话：``round close`` 必须且只能给出 ``--quote``、
``--choice`` 或 ``--choice-file`` 之一（``--agent`` 声明转述者），页面提供可选说明
和可选的一句话。在 ``respond`` 中等价于 ``round: {close: true, quote: ...}``；
没有 ``quote`` 或 ``choice`` 时以 ``USER_WORDS_REQUIRED`` 被拒绝（采用新模式后退出码
为 7），旧的 ``round.basis`` 键则为 ``USAGE_RETIRED_KEY``。随后关闭会写出导出包并
报告写入的文件；若未设置目录或写入失败，则给出 ``EXPORT_DIR_UNSET`` 或
``EXPORT_FAILED``，但关闭本身仍然有效。

查找已有答案并核对来源：

.. code-block:: bash

   expnote methodology find 'peak loss' --topic 20261207_warmup-method --json
   expnote methodology ruling list
   expnote methodology show DSN-0001
   expnote methodology trace DSN-0001
   expnote methodology map --format json
   expnote methodology doc show DOC-0001 --version 1 --lines 1:20

``ruling list`` 读取新模型。旧的 ``rulings`` 命令仍可使用，项目采用新模式后读取
归档（其数据带 ``"archived": true``）。不带主题的 ``map`` 由有效链接生成
（``{nodes, edges, orphans}``）；``map --topic`` 读取主题的旧主线图，采用新模式后
为归档内容。

导入、导出与备份
~~~~~~~~~~~~~~~~~

.. code-block:: bash

   expnote methodology import ./existing-topic --topic 20261201_topic --json
   expnote methodology import ./existing-topic --topic 20261201_topic --apply
   expnote methodology export --topic 20261201_topic --dest ./discussion-export \
     --include-annotations --include-revisions --apply

导入先规划并校验整个目录，再原子提交；保留文件名和字节内容，分配轮次，
将 ``by user:`` 段落导入为用户反馈。可用 ``--map mapping.yaml`` 显式指定归属，
无编号前缀的文件也需要映射。``_expnote/`` 不参与文档导入。
``export --topic`` 是旧的轮次导出，保留相对文件名以便往返；可选参数加入批注记录
和版本快照。

不带 ``--topic`` 时，同一条命令写出**导出包**，也就是完整备份：

.. code-block:: bash

   expnote methodology export-dir --set /abs/methodology-bundle --apply
   expnote methodology export --apply
   expnote methodology restore-export /abs/methodology-bundle --apply

``export-dir`` 把导出包目录保存在方法论库中（不是 ``projects.toml``），并拒绝
vault、项目目录或 expnote 自身目录内的路径（``USAGE_PATH_INSIDE_VAULT``）。
导出包包含 ``MANIFEST.json`` （schema 版本、时间、计数以及每个文件的 sha256）、
``METHODOLOGY.md``、``records.jsonl``、每个文档及其版本的 Markdown 文件、每个主题
的 ``annotations.jsonl``，以及 ``archive/archive.jsonl``。每次写入整体覆盖；提交和
推送由你完成，expnote 从不调用 ``git``。``restore-export`` 先校验清单和每个校验和，
并要求目标库为空。

``export-store`` 和 ``restore-store`` 仍然管理 JSONL 的
``ops/annotations.jsonl`` 备份，但该文件**只是部分备份**：它只包含旧的讨论表，
不含方法论条目、用户原话、批注批指示、计划链接或文档正文。``restore-store`` 会以
``STORE_RESTORE_PARTIAL`` 警告说明这一点；一旦库中已有方法论条目，
``restore-store --replace`` 会以 ``RESTORE_NEEDS_BUNDLE`` 被拒绝——完整备份请用
导出包和 ``restore-export``。写入默认预览，退出码为 4；加 ``--apply`` 才提交。

自动生成的 ``_expnote/FEEDBACK.md`` 仍包含反馈原文、来源摘录、回复和状态，
请勿手改。其他生成文件（``ROADMAP.md``、``CONSENSUS.md``、``DECISIONS.md`` 和
``main-decisions.jsonl``）保留采用新模式时的内容，不再更新；新条目写到导出包中的
``METHODOLOGY.md``。

采用新模式
~~~~~~~~~~~

早于本模型的项目继续使用旧模型，直到用户一次性、按项目切换到新模型：

.. code-block:: bash

   expnote methodology adopt --quote 'the user sentence, verbatim' \
     --agent example-agent --apply
   expnote methodology load ./records.yaml --agent example-agent --apply
   expnote methodology status

``adopt`` 是用户的动作，需要其原话；它把旧的 Ruling、用户的 ``DQ-`` 决定、主题图、
路线图和主决定归档为只读记录，在项目状态目录的 ``backups/adopt-<UTC>/`` 写入备份
（两个库、修订文件、审计文件和一份含 sha256 与行数的清单），然后退役旧的写命令
（``RETIRED_COMMAND``，退出码 2）和旧的页面写入（``RETIRED_ENDPOINT``）。
不会删除任何数据。再次运行会以 ``ALREADY_ADOPTED`` 被拒绝，并给出首次运行时的计数。
执行前请先停止该项目的 Web 服务器。

采用新模式后，``load`` 从一个 YAML 文件批量加入条目（Ruling 作为提议、已决定的
Decision 及其依据、Question、Risk、工作约定、术语和链接），且只在已采用的项目上
运行（否则为 ``NOT_ADOPTED``）；同一文件再次运行不写入任何内容，已有载入的库再用
另一个文件会得到 ``LOAD_ALREADY_DONE``。

结构迁移是自动的，与采用新模式彼此独立。当前版本的结构为 v14（上一版本为 v12），
每条打开该库的 ``methodology`` 或 ``discuss`` 命令（包括读取命令）都会在运行前于
项目写锁下迁移它；``methodology check`` 和 ``expnote check`` 不迁移。每一步（先
v12 到 v13，再 v13 到 v14）写出一份 ``annotations.sqlite.v12.bak`` /
``.v13.bak`` （同一版本已有的备份不会被覆盖），每步给出一条 ``STORE_MIGRATED``
警告，并写入审计行。回滚时，停止 Web 服务器和该项目的所有 expnote 进程，把
``annotations.sqlite`` 及其 ``-wal``、``-shm`` 移开，把
``annotations.sqlite.v13.bak`` （第一步则用 ``.v12.bak``）复制回来，再运行旧代码的
``expnote discuss export-store --apply --force``。备份之后写入的内容会丢失；决策库、
vault 和审计文件保留新代码的改动。

真实项目的建议顺序是：先停止服务器，运行
``expnote methodology status --project <项目> --json`` （退出码 0），确认输出中
有 ``STORE_MIGRATED`` 警告（每步一条）且库文件旁已生成
``annotations.sqlite.v12.bak`` / ``.v13.bak`` （没有命令打印库内部 schema 版本号），
然后重新启动服务器。

提出并审批计划
--------------

在计划里写清研究问题、两个实验组和判定标准。``new plan`` 先预览写入，
退出码 4 表示命令等待应用。第二条命令实际写入。随后填充笔记正文，保留自动生成
的 frontmatter。

非豁免计划在获批前必须先有链接，记录它检验什么以及 agent 的预测，因此这段用
``methodology plan link`` 把 ``PLAN-001`` 链接到 ``QST-0001``。缺少链接时审批会以
``LOOP.PLAN_UNLINKED`` （退出码 5）失败，其修复提示给出 ``plan link`` 和
``plan request``。用户要求的计划改用
``methodology plan request PLAN --quote "<用户的要求>" --agent MODEL --apply`` 记录（tests 和预测可选）；
结构迁移时已存在的计划属于豁免计划，沿用旧的 workflow。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start plan
   :end-before: # end plan

审批记录是 ``WARMUP-DEC-0001``。在 Research 的 **Waiting on you** 中打开它，阅读
计划，点击 **Approve** 并确认预览。在命令行上，同一步骤只允许用户执行，并且需要
用户原话：``expnote decision set WARMUP-DEC-0001 --status confirmed
--authorization "<用户原话>" --apply``。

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

标签表属于用户。在 Research 中打开 **Peak loss**，查看图，在 **Value** 列分别为
**No warmup** 和 **Linear warmup** 填入 ``1.20`` 和 ``0.67``，点击
**Save and mark labelled** 并确认预览；证据状态变为 ``labelled``。脚本用
``ev label set`` 和 ``ev label commit`` 完成同样的操作，这些命令只允许用户执行，
并通过 ``--authorization`` 接收其原话。如果界面提示文件刚被修改，按提示等待后重试。

提交结论并结项
--------------

按预先确定的标准写结论，引用证据并写清适用范围。提交后结论进入
``first-read``。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start result
   :end-before: # end result

通过审阅是用户的动作，可以在 Research 的结论页面完成，也可以在命令行用
``res review --verdict pass --authorization ...`` 完成。通过时会在计划所检验的条目
上写入审阅标记（作者为 ``system``），并把已链接的 Decision 从 ``decided`` 移到
``review``。如果进程在确认结论与写入标记之间中断，``expnote check`` 和
``methodology check`` 会报告 FAIL ``LOOP.REVIEW_MARK_MISSING``，用
``methodology review --sync --apply`` 修复；``plan close`` 在关闭检查前也会执行同样
的修复。

Finding 收束整个循环。``finding add --plan PLAN-001`` 一步记录 Finding 及其
``produced`` 链接；来源必须引用计划已确认的结论或其分析之一（这里是
``planPart: result`` 与 ``RES-PLAN-001``）。随后每个 Finding 要么链接到方法论
（``--supports``/``--contradicts`` 某个 Decision、Ruling、Question 或 Risk），要么
用 ``finding no-consequence`` 加理由标为无后果。``FND-0001`` 支持 ``QST-0001``，
该 Question 由此回答。``FND-0002`` 不改变任何决定，因此用 “no consequence” 说明
将其收束。

.. literalinclude:: ../../examples/research.sh
   :language: bash
   :start-after: # start close
   :end-before: # end close

``plan close`` 和 ``plan advance --to closed`` 执行方法论关闭检查：带有效 ``tests``
链接的计划至少需要一个已记录的 Finding（``LOOP.NO_FINDING``）；每个带有效
``produced`` 链接的 Finding 必须仍然引用该计划的结论或关联分析
（``FINDING_NEEDS_PLAN_SOURCE``），并且已链接到方法论或标为无后果
（``LOOP.FINDING_UNRESOLVED``，其详情列出这些 Finding）。``--force`` 跳过的是
生命周期检查，不跳过这一项；被拒绝的关闭可能已经写入审阅标记（错误在
``details.reviewMarksWritten`` 中说明）。用 ``plan request`` 链接且没有 tests 的
计划可以不带 Finding 关闭，并给出提醒 ``LOOP.USER_PLAN_REMINDER``。

随后 ``methodology export --apply`` 重写导出包。``expnote methodology check`` 读取
条目及其来源，遇到 FAIL 时退出码为 1（``METHOD.FINDING_NO_SOURCE``、
``DOC.TEXT_MISSING``、``METHOD.PLAN_DANGLING``、``LOOP.PLAN_UNTESTED``、
``LOOP.REVIEW_MARK_MISSING``）；它的 WARN 行——``METHOD.ORPHAN``、
``METHOD.DECISION_NO_FINDING``、``METHOD.RISK_NO_LINK``、``METHOD.QUESTION_STALE``、
已批准计划缺少链接时的 ``LOOP.PLAN_UNLINKED``、``LOOP.REVIEW_OPEN``、
``METHOD.RULING_SOFT_LIMIT``、``SOURCE.CHANGED`` 等——只是提示，不会让命令失败。
``expnote check`` 打印同样的 ``LOOP.*`` 和 ``METHOD.*`` 代码（``--json`` 在
``newCodes`` 下列出它们；``--compat vault-py`` 可屏蔽），同样只在有 FAIL 时失败。本教程中它报告零项失败；
诸如未链接的 ``DSN-0001`` 之类的 WARN 行是小型示例的正常现象。

计划状态为 ``closed``。完成后，用 ``kill PID`` 停止后台 Web UI。PID 使用启动命令
打印的进程号。

项目配置、偏差记录和备份见 :doc:`/research-vault` （英文）。
agent 可用的 CLI 流程见 :doc:`/guides/discussion-agent-guide` （英文）；vault 层可运行
``expnote guide research``，但其讨论部分早于本模型，方法论命令请以 agent 指南为准。

用 ``expnote methodology map --format json|mermaid`` 查看生成的思维导图；它每次读取
都从有效链接重新生成，不保存内容。采用新模式后，``_expnote/ROADMAP.md`` 与
``_expnote/CONSENSUS.md`` 不再保存该图（它们是冻结的归档），
``_expnote/FEEDBACK.md`` 仍保存反馈，导出包中的 ``METHODOLOGY.md`` 呈现这些条目。
