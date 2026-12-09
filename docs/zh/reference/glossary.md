(zh-reference-glossary)=

# 术语

本文档体系以固定含义使用的编号与术语。容易混淆的两个词，条目会说明它们的区别。

## 位置

**项目（Project）**
: 一个 vault 目录，通过 `projects.toml` 绑定到一个 expnote 项目编号。它有 profile
  笔记，通常还有一个关联的运行登记工作区。`--project <id>` 用于选定它。

**工作区（Workspace）**
: 一个运行登记库：数据目录下的一个 `expnote.sqlite`、一个 `events.jsonl`、一个
  `config.toml`。它保存主题、运行、附件、分析文档、MOC 和 benchmark。
  `--workspace <name>` 用于选定它。工作区不是项目；一个项目可以关联一个工作区。

**MOC**
: 运行登记中的目录（map-of-content）记录，是第一层组织单位，主题归属于某个 MOC。
  `expnote moc`。

**vault 布局**
: 所有编写出来的文件都位于 Obsidian vault 的项目目录内的项目布局。这是默认布局。

**split 布局**
: vault 只保留编写的材料（计划、profile 笔记），体积大的产物（证据、附录、结论）
  放在 vault 之外的项目布局。哪一类放在哪里按项目设置。

**讨论目录（discussions root）**
: 保存项目讨论主题目录的目录。默认是 `<project>/discussions/`；项目可以用
  `methodology root --set` 指向别处。所有讨论路径都经过它。

**`_expnote/`**
: 讨论目录下生成的文件：`FEEDBACK.md` 与 `GLOSSARY.md` 保持有效，而 `ROADMAP.md`、
  `CONSENSUS.md`、`DECISIONS.md` 与 `main-decisions.jsonl` 在采用新模式时冻结。

**导出包（export bundle）**
: `methodology export` 写出的完整、带校验和的备份：`MANIFEST.json`、
  `METHODOLOGY.md`、`records.jsonl`、每个主题的文档与批注，以及
  `archive/archive.jsonl`。它由 `methodology restore-export` 恢复，也是回滚所依赖的
  备份。与 **JSONL 备份**（`export-store`/`restore-store`）不同，后者只携带旧的讨论表。

## vault 中的笔记

**计划（Plan）**
: 用户编写的、驱动一次实验的方法论笔记。批准之前它需要链接到某个 Decision 或
  Question，并由 Finding 收束。

**豁免计划（Exempt plan）**
: 在库迁移到 schema v14 时已存在的计划。它免于链接要求与关闭关卡，因此继承下来的
  计划无需补齐条目就能继续工作。

**执行计划（exec-plan）**
: 计划中某一阶段被冻结的描述：步骤与规则哈希。`expnote exec`。

**证据页面（Evidence page）**
: 一条有计划的证据记录，带插图和标签，填写计划声明的模板。

**结论（Result，RES）**
: 每个计划一份最终读判。它按 `draft` → `first-read` → `confirmed` 推进，只有用户能
  审阅它。

**偏差（Deviation）**
: 一条记录在案的、对已批准计划的偏离及其处置。`expnote deviation`。

**TODO**
: 项目 TODO 库中的手工或派生任务。`expnote todo`。

## 方法论条目

编号带类别前缀。`methodology show <id>` 接受其中任何一种，采用新模式后也包括旧编号。

**方法论 Decision（`DSN-`）**
: 方法论的一个设计点：问题、两个或更多选项、选定项和理由。状态为 `open`、`decided`、
  `review`、`withdrawn`、`superseded`。由用户的回答决定；次要设计点可由 agent 按已
  发布的方法决定（`decision default`），单列为 agent 默认决定，用户可重开。

**执行决策（`<PROJ>-DEC-`）**
: 旧决策库中的决策，使用项目自己的决策前缀（例如 `<PROJ>-DEC-0004`）；工程范围的决策用
  `ED-`。这些是「怎么跑」的决策，不是方法论设计点。两者是不同库中的不同记录：`DSN-`
  是方法论 Decision，`<PROJ>-DEC-` 是执行决策。采用新模式后，`DQ-…` 编号是已归档的
  Decision，`DSN-` 编号是当前生效的那个。

**Ruling（`RUL-`）**
: 项目级共识，分四组：`subject`、`constraints`、`main-line`、`evaluation`。agent
  只能提议、修订或废止；只有用户批准该确切文本后，文本才生效。每组生效的软上限是
  15 条。

**Question（`QST-`）**
: 待解决的问题，由 Finding 回答。任何人都可以提出；它由已记录的 Finding 回答、转为
  Decision，或由用户放弃。

**Finding（`FND-`）**
: 一条带等级（`real-training`、`toy`、`derivation`、`literature`）和至少一个来源的
  陈述。Finding 可以用理由标为 *no consequence*，也可以撤回。它是收束计划循环的东西。

**Risk（`RSK-`）**
: 已知风险及其兜底方案。风险成真时，挂在它上面的 Decision 进入 review。

**工作约定（Working Agreement，`WA-`）**
: 用户与 agent 的协作方式。agent 的提议不生效；只有用户的同意才生效。

**术语（Glossary Term，`TERM-`）**
: 一个词及其定义，可带别名。由 agent 提议，由用户同意、改写或拒绝。

**来源引用（Source reference）**
: Finding、Decision、Question 或 Risk 引用的只读指针。类别为 `plan-material`
  （计划、证据、结论或分析）、`document`（某个版本，可带锚点）、`markdown`（绝对的
  `.md` 路径）、`zotero`（条目键，从不读取）和 `obsidian`（vault 相对路径）。
  来源只会被标记移除，从不被改写。

**链接（Link）**
: 条目之间带类型的边：`supports`、`contradicts`、`tests`、`produced`、
  `supersedes`、`depends-on`、`raised-in`。链接从不删除，只标记为移除；思维导图和
  `trace` 都由有效链接推导出来。

**批注批（Batch，`BAT-`）**
: 用户发布的一批批注，携带其在发布对话框中选择的指示：`rewrite`、`research`、
  `free` 或 `record-only`。没有指示就发布的批注批是 `uninstructed`，由 agent 询问
  指示。

**文档（Document，`DOC-`）**
: 有编号、版本不可变的已保存文档。它的正文是 SQLite 中的一行；发布不写文件，只有
  `doc export` 会把文档写到文件里。

**批注（Annotation，`ANN-`）**
: 针对某个文档版本的一条意见，由用户或 agent 写下，带回复串。批注留在它写下的那个
  版本上。

**归档条目（Archive record）**
: 采用新模式之前的条目（旧 Ruling、`DQ-` Decision、主题地图、roadmap、主决策），
  采用之后保持只读。读命令会显示它并给出 `"archived": true`；写入它为 `ARCHIVED`。

## 动作与 actor

**Agent**
: 名为 `agent:<model>` 的 actor，由 `--agent` 或 `EXPNOTE_ACTOR` 给出。保留名
  `user`、`web` 和 `system` 会被拒绝，因此 agent 的动作永远不会被误认为用户的。

**用户原话（User words）**
: 用户说了什么、点了什么，与原动作一起保存：`quote`（逐字节的原话）、`choice`
  （终端对话框：问题、选择、展示过的内容）或 `page` 点击（页面展示的按钮与卡片）。
  用户的动作立即生效，没有等待之后确认的队列。

**采用新模式（Adoption）**
: 一次性的、项目级的切换（`methodology adopt`）：旧条目归档，旧的写命令和 `respond`
  键变为拒绝执行，方法论条目成为唯一权威。

**试运行（Dry run）**
: 每个会写入的研究命令的默认行为：动作在内存副本上运行，`data.applied` 为 `false`，
  退出码为 `4`。`--apply` 才真正写入。

**信封（Envelope）**
: `--json` 打印的那一个 JSON 对象。见 {doc}`JSON 信封 <json-envelope>`。

**思维导图（Mind map）**
: 由有效方法论链接生成的节点与边视图（`methodology map`，以及方法论页面上的地图）。
  它不是归档的主题地图。

**追溯（Trace）**
: 围绕一个 Decision 的链条：它的原话与来源、支持与反对的 Finding、检验它的计划、
  依赖它的条目、它接替的条目，以及它被提出的地方。

**检查等级（Check level）**
: `expnote check` 与 `methodology check` 打印的 `FAIL`、`WARN` 或 `INFO`。只有
  `FAIL` 会改变退出码，变为 `1`。
