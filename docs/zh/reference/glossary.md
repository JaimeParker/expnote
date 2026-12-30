(zh-reference-glossary)=

# 术语

本文档体系以固定含义使用的编号与术语。容易混淆的两个词，条目会说明它们的区别。

## 位置

**项目（Project）**
: 一个普通本地文件夹，通过 `projects.toml` 绑定到一个 expnote 项目编号。它有
  profile 笔记，通常还有一个关联的 run 登记库工作区。`--project <id>` 用于选定
  它。见下文**研究文件夹（`vault`）**。

**研究文件夹（`vault`）**
: 一个存放普通 Markdown 文件和插图的普通本地文件夹，可用任何文本或 Markdown
  编辑器编辑。历史上的 CLI/配置术语 `vault`（`--vault-root`、`--layout vault`、
  `vaultRoot`）指的是这个普通本地 Markdown 根目录；关于该文件夹和 Obsidian
  的细节见 {doc}`../start/faq`。

**工作区（Workspace）**
: 一个 run 登记库：数据 home 下的一个 `expnote.sqlite`、一个 `events.jsonl`、
  一个 `config.toml`。它保存 topic、run、artifact、分析文档、collection 和
  benchmark。`--workspace <name>` 用于选定它。工作区不是项目；一个项目可以关联
  一个工作区。

**合集（Collection）**
: run 登记库中一组有名字的 topic。它是组织的第一层，topic 归属于某个 collection。
  `expnote collection`。

**Topic**
: 两个不同的东西共用这个名字。**Runs 的 topic** 把 run 归进一个 Run 登记库
  collection（{doc}`../concepts/run-registry`）。**方法论 topic**（讨论 topic）
  是科研项目里一个带日期 `YYYYMMDD_<slug>` 的容器，用来装轮次、文档和批注
  （{doc}`../concepts/documents-and-rounds`）。两者从不共用 id 或表。

**运行模板（Run template）**
: 一个 JSON 文件，告诉 Run 登记库某个 topic 的 run 使用哪些带类型字段、区块、
  列表列和状态。`topic add --template ID`；默认是 `ml-rl`。`expnote run-template`；
  见 {doc}`../guides/run-templates`。

**Rig**
: 一条带版本、不可变的设置记录（平台、传感器、固件、标定），run 以 id 加修订号
  引用它。`expnote rig`。

**`vault` 布局**
: 默认的项目放置方式：手写的科研循环笔记（`PLAN`、`exec`、`EV`、`RES`）位于
  研究文件夹内的项目目录下。

**`split` 布局**
: 一种项目放置方式：草稿放在一个共享文件夹里，而 `expnote` 把审阅后的副本发布
  进项目目录；体积大的证据和结果也可以按各类放置开关放在那个外部材料目录中。

**讨论根目录（Discussions root）**
: 保存一个项目讨论 topic 文件夹的目录。默认是 `<project>/discussions/`；项目可以
  用 `methodology root --set` 指向别处。所有讨论路径都经过它。

**`_expnote/`**
: 讨论根目录下生成的文件：`FEEDBACK.md` 和 `GLOSSARY.md` 保持有效，而
  `ROADMAP.md`、`CONSENSUS.md`、`DECISIONS.md` 和 `main-decisions.jsonl` 在
  adopt 时冻结。

**导出包（Export bundle）**
: `methodology export` 写出的完整、带校验和的备份：`MANIFEST.json`、
  `METHODOLOGY.md`、`records.jsonl`、每个 topic 的文档和批注，以及
  `archive/archive.jsonl`。它由 `methodology restore-export` 恢复，也是回滚依赖的
  备份。它与 **JSONL 备份**（`export-store`/`restore-store`：`annotations/` 目录，每篇文档一个文件）不同，后者只携带旧
  讨论表。

## 研究文件夹中的笔记

**计划（Plan）**
: 用户编写的、驱动一次实验的方法论笔记。批准之前它需要链接到一条 Decision 或
  Question。它可以产出 Finding，但不是必须。

**豁免计划（Exempt plan）**
: 在库迁移到 schema v14 时已存在的计划。它免于链接要求和结题闸门，所以继承下来
  的计划无需补齐记录就能继续工作。

**执行计划（exec-plan）**
: 计划中某一阶段被冻结的描述：它的步骤和规则哈希。`expnote exec`。

**证据页面（Evidence page）**
: 一条有计划的证据记录，带插图和标签，填写计划声明的模板。

**结果（Result，RES）**
: 每份计划一份最终读判。它按 `draft` → `first-read` → `confirmed` 推进；只有
  用户能审阅它。

**偏差（Deviation）**
: 一条记录在案的、对已批准计划的偏离及其处置。`expnote deviation`。

**TODO**
: 项目 TODO 库中的手工或派生任务。`expnote todo`。

## 方法论记录

编号带类别前缀。`methodology show <id>` 接受其中任何一种，采用新模式的项目上也
包括旧编号。

**方法论 Decision（`DSN-`）**
: 方法论的一个设计点：一个问题、两个或更多选项、选中的选项和理由。它的状态为
  `open`、`decided`、`review`、`withdrawn`、`superseded`。由用户的回答决定；
  agent 可以按已发布方法决定一个次要的点（`decision default`），它会单独列为
  agent 默认决定，并且可以重开。

**执行决策（`<PROJ>-DEC-`）**
: `decisions.sqlite` 里的计划循环决策（用于授权计划步骤的决策日志），使用项目
  自己的决策前缀（例如 `<PROJ>-DEC-0004`）；工程范围的决策用 `ED-`。这些是
  *怎么跑* 的决策，不是方法论设计点。两者是不同库里的不同记录：`DSN-` 是
  `annotations.sqlite` 里的方法论 Decision，`<PROJ>-DEC-` 是计划循环的执行决策。
  采用新模式后，`DQ-…` 编号是已归档的 Decision，`DSN-` 编号是当前使用的那个。

**Ruling（`RUL-`）**
: 项目级共识，分四组：`subject`、`constraints`、`main-line`、`evaluation`。
  agent 只能提议、修订或废止；只有用户批准那段确切的文本后，文本才生效。每组
  生效的软上限是 15 条。

**Question（`QST-`）**
: 一个由 Finding 回答的开放问题。任何人都可以提出；它可以由已记录的 Finding
  回答、转成一条 Decision，或由用户放弃。

**Finding（`FND-`）**
: 一条带等级（`real-training`、`toy`、`derivation`、`literature`）和至少一个
  来源的陈述。Finding 可以用理由标为 *no consequence*，也可以撤回。
  Finding 是可选的，没有它也能关闭计划。

**Risk（`RSK-`）**
: 一个已知风险及其兜底方案。风险成真时，挂在它上面的 Decision 进入 review。

**协作约定（Working Agreement，`WA-`）**
: 用户和 agent 之间如何协作。agent 的提议不生效；只有用户的同意才生效。

**术语（Glossary Term，`TERM-`）**
: 一条方法论记录：一个术语及其定义，可带别名（项目级或 topic 级）。由 agent
  提议，由用户用 `methodology glossary list|agree|retire` 同意、改写或驳回。
  它不是这份文档术语表；见 {doc}`../concepts/glossary-terms`。

**来源引用（Source reference）**
: Finding、Decision、Question 或 Risk 引用的只读指针。种类有 `plan-material`
  （计划、证据、结果或分析）、`document`（某个版本，可带锚点）、`markdown`
  （一个绝对 `.md` 路径）、`zotero`（一个条目 key，从不读取）和 `obsidian`
  （研究文件夹相对路径的笔记；与 `markdown` 并列的一个可选来源类别，仅在
  该文件夹恰好是 Obsidian vault 时使用）。来源只会被移除，从不被改写。

**链接（Link）**
: 记录之间带类型的边：`supports`、`contradicts`、`tests`、`produced`、
  `supersedes`、`depends-on`、`raised-in`。链接从不删除，只标记为已移除；
  思维导图和 `trace` 都由有效链接生成。

**批次（Batch，`BAT-`）**
: 一批已发布的批注，携带用户在发布对话框中选择的指令：`rewrite`、`research`、
  `free` 或 `record-only`。没有指令就发布的批次是 `uninstructed`，由 agent 询问
  指令。

**文档（Document，`DOC-`）**
: 一份已保存的文档，带编号、不可变的版本。它的正文是 SQLite 里的一行；发布不会
  在磁盘上创建 Markdown 文档文件，只有明确运行 `doc export` 才会写出可读文件。
  只有方法论文档使用 `DOC-` 编号，其它页面的 id 见 {ref}`zh-document-ids`。

**轮次（Round）**
: 方法论 topic 内一个编号的讨论工作包（`<topic>#<n>`），把两个用户检查点之间的
  文档、批注和批次归在一起。用 `expnote methodology round open|close` 开启或
  结束它；它不是 Question（`QST-`）。见 {doc}`../concepts/documents-and-rounds`。

**Blueprint**
: 一个科研项目整份方法的地图：按阶段和部分排列的有序步骤。已批准的版本不可变；
  编辑会创建一份只有用户能批准的提议。步骤状态由关联的 Ruling、Decision、
  Question 和 Risk 计算，从不存储。`expnote methodology blueprint`；见
  {doc}`../concepts/blueprint`。

**Analysis**
: 三个不同的东西：（1）Run 登记库行上的逐 run `Analysis` 字段；（2）Run 登记库
  的**分析文档**（collection 级、带图表的总结）；（3）科研 SOP 里跨多个 Result
  写的研究汇总 **Analysis** 总览文档。见
  {doc}`../concepts/evidence-result-analysis`。

**发布（Publish）**
: `methodology doc new` / `doc publish` / `publish` 把文档正文存进
  `annotations.sqlite`（`doc_texts`），不会在磁盘上创建 Markdown 文档文件；
  关于派生备份和明确的导出命令见 {doc}`../start/faq`。

**批注（Annotation，`ANN-`）**
: 对某个文档版本的一条评论，由用户或 agent 写下，带一串回复。出新版本时，批注留在
  它被写下的那个版本上；就地修改该版本（amend）时，批注仍在页面上，并移到原段落现在
  的位置。

**批注地址（Annotation address）**
: 批注的标准名称：文档作用域的批注写作 `DOC-0042/ANN-1`，归属 topic 的批注写作
  `topic:<topic_id>/ANN-3`（没有文档：轮次、地图、决策问题或 topic 目标）。斜杠
  后面的数字是每个作用域内的**局部编号**；短的 `ANN-1` 只在上下文作用域内解析
  （`--doc DOC-0042`），否则报 `ADDRESS_NEEDS_SCOPE`（退出码 3）。裸的**旧编号**
  `ANN-0171` 是内部主键（不变），仍然处处可以解析；`--json` 的批注对象会追加
  `address`、`label`、`scope`、`localNo`、`legacyId`。

**总览文档（Overview document）**
: 计划、证据、结果或分析页面，在首次批注或记录时以自己的 id
  （`PLAN-001`、`EV-PLAN-001-1`）注册为文档。它的
  版本只在写入时记录（`doc record`；创建批注时会记录当前正文；保存即发布，没有
  草稿或批次）。agent 用 `methodology doc annotate` 给它加批注，用
  `methodology doc show <ref> --annotations` 读取其批注；在其批注上拒绝 `decide`。

**归档记录（Archive record）**
: 采用新模式之前的记录（旧 Ruling、`DQ-` Decision、topic 地图、路线图、主决策），
  在 adopt 之后保持只读。读取命令会显示它并带上 `"archived": true`；写入它会报
  `ARCHIVED`。

## 动作与 actor

**Agent**
: 名为 `agent:<model>` 的 actor，由 `--agent` 或 `EXPNOTE_ACTOR` 给出。保留名
  `user`、`web` 和 `system` 会被拒绝，所以 agent 的动作永远不会被误认为用户的。

**用户原话（User words）**
: 用户说了什么或点了什么，与动作一起保存：`quote`（逐字的那句话）、`choice`
  （终端对话框：问题、选择、展示过的内容）或 `page` 点击（页面展示的按钮和卡片）。
  用户动作立即生效；没有等待之后确认的队列。

**采用新模式（Adoption）**
: 一次性的、项目级的切换（`methodology adopt`）：归档旧记录，让旧的写命令和
  `respond` 键变成拒绝，并使方法论记录成为权威。

**预演（Dry run）**
: 每个会写入的研究命令的默认行为：动作在内存副本上运行，`data.applied` 为
  `false`，退出码为 `4`。`--apply` 才真正写入。

**信封（Envelope）**
: `--json` 打印的那一个 JSON 对象。见 {doc}`JSON 信封 <json-envelope>`。

**思维导图（Mind map）**
: 由有效方法论链接生成的节点与边视图（`methodology map`，以及方法论页面上的
  地图）。它不是归档的 topic 地图。

**追溯（Trace）**
: 围绕一条 Decision 的链条：它的话和来源、支持与反对它的 Finding、检验它的
  计划、依赖它的记录、它取代的记录，以及它被提出的地方。

**检查等级（Check level）**
: `expnote check` 和 `methodology check` 打印的 `FAIL`、`WARN` 或 `INFO`。只有
  `FAIL` 会把退出码改为 `1`。
