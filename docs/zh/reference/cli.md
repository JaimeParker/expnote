(zh-reference-cli)=

# 命令参考

`expnote` 命令行的全部命令，按所属的能力层分组。`expnote methodology` 与
`expnote discuss` 是同一个 Typer 应用注册了两次：所有 `expnote discuss ...`
命令行仍然可用，但 `--help` 中只出现 `methodology`；JSON 信封的 `command`
字段给出你实际调用的组名。

下列选项普遍适用，不再逐条重复：

| 选项 | 适用层 | 含义 |
|---|---|---|
| `--project <id>` | 2、3、5、6 | 要操作的项目；省略时使用当前项目 |
| `--json` | 全部 | 打印 JSON 信封，而不是给人看的渲染结果 |
| `--apply` | 2、3、5、6 | 真正写入；不加时命令只做预览并以 `4` 退出 |
| `--agent <model>` | 2 | 执行动作的 agent，存为 `agent:<model>`；`$EXPNOTE_ACTOR` 为回退 |

第一层用 `--workspace`/`--workspace-dir` 而不是 `--project` 指定目标；第三层中只有
用户能做的动作（例如 `plan close` 与 `res review`）用
`--authorization "<用户原话>"`。

第二层里用户的动作必须且只能给出 `--quote "<用户逐字节原话>"`、
`--choice "<终端对话框 JSON>"` 或 `--choice-file FILE` 之一；三者都缺为
`USER_WORDS_REQUIRED`（退出码 `7`）。
详见 {doc}`JSON 信封 <json-envelope>` 与
{doc}`错误与退出码 <errors-and-exit-codes>`。

(zh-cli-layer-1)=

## 第一层 —— 运行登记与 benchmark

主题、运行、附件、分析文档、合集和 benchmark 都以 SQLite 为准。第一层的所有命令用
`--workspace <name>` 或 `--workspace-dir <path>` 指定工作区，而不是 `--project`。

| 命令 | 用途 |
|---|---|
| `expnote init` | 创建工作区库（`expnote.sqlite`、`events.jsonl`、`config.toml`） |
| `expnote validate` | 只读检查：计数、长期 `running` 的运行（`--stale-running-days`，默认 `2`）、缺失元数据 |
| `expnote workspace use <name>` / `list` | 切换或列出已登记的工作区 |
| `expnote topic add TITLE` / `list` / `update` / `delete` | 主题；`add` 接受 `--collection-id`（默认 `default`）、`--summary` 和 `--template ID`；`update` 接受 `--template ID` 或 `--clear-template` |
| `expnote topic set-schema` / `schema` / `history` | 主题的元数据 schema 及其历史 |
| `expnote run add` / `create` | 记录一次运行：`--run-id`、`--topic` 或 `--topic-id`、`--purpose`、`--relation`、`--result`、`--analysis` 或 `--analysis-file`、`--status`（默认 `running`）、`--meta key=value`、`--meta-json key=json`、`--from RUN_ID` |
| `expnote run list` / `status` / `show` / `query` / `stats` / `diff` | 读取运行 |
| `expnote run update` / `refresh` / `rename` / `delete` | 修改运行；`rename OLD NEW [--dry-run] [--no-update-links] [--json]` 会同时改写外键、正文中的字面编号和笔记，以及文档里的 `[[OLD]]` / `![[OLD]]` 链接（保留 `#章节`、`\|标签` 和嵌入的 `!`；结果里的 `link_updates`；`--dry-run` 只列出不写入；`--no-update-links` 只统计不改写；见 {doc}`../guides/doc-links`） |
| `expnote relation add` / `delete` | 运行之间的关系 |
| `expnote artifact add` / `list` / `delete` | 运行附件；`add` 接受 `--kind`、`--note`、`--hash`（记录本地文件的 SHA-256 和大小，不复制文件）、`--sha256 HEX` 和 `--meta-json OBJECT` |
| `expnote artifact verify RUN_ID [--artifact-id ID]` | 只读：每个附件为 `ok`、`missing`、`changed`、`no-hash`、`remote` 或 `unsupported` |
| `expnote run-template list` / `show ID` / `validate [PATH]` | 只读：列出可解析的模板（内置、用户、项目）、显示一个解析后的模板，或检查所有文件或单个文件的加载问题（有错误时退出码 1） |
| `expnote rig add` / `revise` / `list` / `show` / `history` / `diff` / `delete` | 带版本的试验台（setup）记录；每个版本不可变；`run add` 和 `run update` 接受 `--rig ID[@REV]` |
| `expnote run-media roots` / `add-root PATH` / `remove-root PATH` | 用户级目录：Web UI 只能从这些目录（及工作区目录）提供已登记的图片、视频和 PDF；审计事件写入配置目录的 `events.jsonl` |
| `expnote doc add` / `show` / `list` / `update` / `link` / `unlink` / `delete` | 分析文档；正文可用 `{{ chart:<id> }}` 引用 `doc-assets/<doc_id>/charts.*` 下的 Web 专用图表；`update --title` 会同时改写其他文档里的 `[[旧标题]]` 链接（结果里的 `link_updates`；`--no-update-links` 只统计不改写；见 {doc}`../guides/doc-links`） |
| `expnote doc links DOC_ID [--workspace WS] [--json]` | 只读：一篇文档里写的 `[[...]]` 链接（带行号、目标和 `ok`、`title`、`ambiguous`、`missing` 四种解析结果；有歧义的列出候选；plan、decision 等研究记录在唯一链接的研究项目认识它时为 `ok`，与页面一致）以及链接到它的在用文档，取自 `expnote.sqlite`（schema 8 的 `doc_links`，见 {doc}`../guides/doc-links`） |
| `expnote doc inbox [--workspace WS] [--project P] [--json]` | 只读：用户在本工作区 Runs 文档上尚未处理的批注（加 `--project` 时还包括该项目计划、证据、结果和分析文档上的批注），每条带地址、文档、版本、是否在等待 agent 以及正文；方法论轮次不在这里列出 |
| `expnote doc reply ANNOTATION_ID --body TEXT [--workspace WS] [--status answered\|open\|dismissed] [--agent NAME] [--product SLUG] [--apply] [--json]` | 以 agent 身份回复本工作区 Runs 文档上的用户批注（`author_type` 为 agent）；默认只预览（退出码 4，不写入）；`--apply` 把回复写入该工作区的 `annotations.sqlite` 并记录到 `events.jsonl`；链接的工作区、已删除文档的批注、或已关闭 Runs 文档批注开关时会被拒绝 |
| `expnote doc annotate DOC_ID --body TEXT --anchor-json J [--expected-sha S] [--kind comment\|agent_question] [--workspace WS] [--agent NAME] [--product SLUG] [--apply] [--json]` | 以 agent 身份在本工作区的 Runs 文档上开一条讨论串，它等待用户回应；默认只预览（退出码 4，打印 `sha256`）；`--apply` 写入该工作区的 `annotations.sqlite` 并记录审计 |
| `expnote collection add` / `list` / `show` / `update` / `delete`，`collection topic add` / `list` | 合集记录及其主题 |
| `expnote benchmark add` / `list` / `show` / `update` / `delete` / `link` / `unlink` / `matrix` | benchmark 矩阵 |
| `expnote benchmark task add` / `list` / `delete`，`benchmark algo add` / `list` / `delete` | benchmark 的两条轴 |
| `expnote markdown sync`，`markdown table add` / `remove` / `update` / `list` / `sections` / `add-topic` / `diff` / `sync` | 已有的 Markdown 投影；受管单元格只在 `##` 标题下 `expnote:collection-table` 标记内 |
| `expnote sync markdown` / `all` / `wandb-status` | 旧投影刷新与 W&B 状态刷新 |
| `expnote import rlgarden` | 通过 adapter 导入外部元数据 |

## agent 程序与讨论串

`--product <slug>`（默认 `$EXPNOTE_AGENT_PRODUCT`，否则自动识别：`CLAUDECODE=1` 为
`claude-code`，`GEMINI_CLI=1` 为 `gemini-cli`）在 `methodology reply`、`respond`、
`methodology doc annotate`、`doc annotate` 和 `doc reply` 上记录 agent 程序。在
`methodology inbox` 和 `doc inbox` 上，它只列出等待该程序或任意 agent 的讨论串
（`awaitingAgents`；消息里的 `@slug` 即点名）。已知程序名后加名字
（`claude-code-reviewer`）是该程序的另一个 agent，供同一产品的两个 agent 使用；消息点名
自己时会警告 `MENTIONS_ITSELF`。`methodology doc annotate --as agent` 也可用于方法论文档，
被点名的 agent 在 `methodology inbox` 的 `agentThreads` 里看到它。`doc inbox` 与收件箱条目带 `awaitingAgents` 和 `author`。

(zh-cli-layer-2)=

## 第二层 —— 方法论条目、文档与批注批

方法论库保存 Ruling、Decision、Question、Finding、Risk、来源引用、链接、工作约定、
术语、计划链接、批注批、文档和批注。每个写入都先在库的内存副本上预览，不加 `--apply`
时以 `4` 退出并给出 `"applied": false`。字段见 {doc}`JSON 信封 <json-envelope>`，
库的位置见 {doc}`存储布局 <storage-layout>`。

### 读取

| 命令 | 输出 |
|---|---|
| `methodology status` | 采用新模式的细节与各类条目计数，以及 `requestedPlans`（用户请求但尚无条目链接的计划） |
| `methodology queue` | 用户队列包含待审 Blueprint 提案、待批 Ruling 文本、开放和审阅中的 Decision（`{count, blueprintProposals, rulingTexts, openDecisions, reviewDecisions, items}`）；也出现在 `next --owner user` 中 |
| `methodology inbox [--since N] [--full]` | 一轮工作开始时等待你处理的事项（精简形状）：用户尚未被回答的提问（`asks`）、开放的批注批指示（每批带它的 `request` 或 `action`、用户写下的任何 `instruction`，以及结掉它的确切命令）、`uninstructed` 批注批、游标之后的用户回答、审阅项，以及用户的 Blueprint 评论（`blueprintComments`）；`--full` 给出每批与每个提问的完整字段 |
| `methodology decisions [--status --decided-by --doc --section --fields]` | Decision 的富卡片：状态、决定者、选定项、选项、迁移原话的效力、审阅标记、`willSupersede`、原话、来源、Finding、计划、raisedIn、dependsOn、supersedes、主题；`--doc`/`--section` 按引用的文档/章节筛选 |
| `methodology questions [--status --doc --section --fields]`、`risks [--status --fields]`、`agreements [--all --fields]` | 其余条目类别的富卡片（Finding 与来源、raisedIn、用户原话） |
| `revision <sha>` | 按哈希读取已发布版本的 `{sha, title, text, files}` |
| `template list`、`template show <kind>` | 模板目录（即 Web 界面的模板） |
| `note show <stem> [--include-body]` | 笔记的提纲、反向链接、历史、`sourceChanged` 与 `pendingPublication` |
| `methodology ruling list [--all]` | 生效中的 Ruling 及其待批文本 |
| `methodology glossary list [--topic --project-wide --all --format]` | 术语 |
| `methodology source list <id> [--all]` | 某个条目的来源及其最近一次检查状态（不在任何已登记外部根目录下的旧 `markdown` 来源带 `unrooted: true`） |
| `project mount list` | `file` 来源使用的已登记外部根目录（只读） |
| `methodology batch-actions list [--all]` | 发布对话框的选项（保留的 `category:read`、`category:dispatch`、`category:revise`、`category:note` 以及发布的 `request` 动作固定在代码里，对话框从不列出它们） |
| `methodology reply <address> --body-file F [--status answered\|settled] [--outcome KIND] [--outcome-doc DOC --outcome-version N \| --outcome-record ID \| --outcome-plan ID] [--outcome-section HEADING]` | 用 Markdown 与 LaTeX 回复一条已发布批注（只追加）；提问（`ask: true`，阅读时随手问的）默认记为 `answered` 并离开 `asks`；每次回复都记录一个 outcome（`ack`、`answered`、`revised`、`researched`、`needs_review`、`linked`；默认是 `answered`，结掉时默认是满足要求的类型）并指明目标；带 `--outcome needs_review` 且没有 `--status` 时记录为何做不了；在 workflow-v2 批注上，满足要求的回复把它标为 `answered`（已交付、未结掉），而 `--status settled` 结掉旧版批注（agent 写的批注为 `SETTLE_NEEDS_USER_BASIS`），`read` 批次的所有批注都结掉后该批关闭 |
| `methodology confirm-delivered <address> [--apply] --agent M` | 可选的整理操作：以 agent 身份结掉一条已经交付的批注（并非必须）；它必须处于 `answered`，并且在用户最后一句话之后有一个满足要求的 outcome（逐项交付、满足要求的回复或随手提问）；记录下来的 outcome 就是审计依据，不再写新回复；它以 `status_by` 为 agent 结掉，绝不当作已由用户解决；默认只预览 |
| `methodology review [--sync] [--json]` | 审阅中的方法论记录；`--sync` 查找并修复缺失的计划审阅标记（`LOOP.REVIEW_MARK_MISSING`），空修复也只预览并以 `4` 退出；`list`、`delegate`、`confirm` 和 `flag` 子命令是旧的审阅队列 |
| `methodology show <id> [--version --lines --record]` | 任意条目；采用新模式后旧编号和 `DOC-` 编号也能打开；文档的条目视图增加 `records`（在章节处引用它的 Decision/Question），主题/文档/批注增加 `raised`，批注增加 `replies` |
| `methodology trace <DSN> [--depth N]` | Decision 的原话、来源、支持与反对的 Finding、检验它的计划、依赖它的条目 |
| `methodology map [--topic --since-round --format json\|mermaid --with-sources --all]` | 由有效链接生成的思维导图；带 `--topic`/`--since-round` 时为归档的主题地图 |
| `methodology check [--apply]` | 结构与来源检查，出现 `FAIL` 时退出码 `1` |

### Ruling

```bash
# the agent proposes; the user's approval of that exact text puts it in force
expnote methodology ruling propose --set subject --title "…" --text-file ruling.md --topic <topic> --apply --agent <model>
expnote methodology ruling amend RUL-0001 --text-file ruling.md --reason "…" --apply --agent <model>
expnote methodology ruling retire RUL-0001 --reason "…" --apply --agent <model>
expnote methodology ruling withdraw RUL-0001 --apply --agent <model>
# the user's acts
expnote methodology ruling approve RUL-0001 --text-id 2 --quote "<the user's words>" --apply --agent <model>
expnote methodology ruling reject RUL-0001 --text-id 2 --quote "<the user's words>" --apply --agent <model>
```

`--set` 为 `subject`、`constraints`、`main-line`、`evaluation` 之一。每组生效条目的
软上限是 15 条（`METHOD.RULING_SOFT_LIMIT`，`WARN`）。

### Decision

```bash
expnote methodology decision new --title "…" --question "…" --option a="text" --option b="text" --apply --agent <model>
expnote methodology decision default DSN-0001 --option a --method-ref "…" --reasons "…" --apply --agent <model>
expnote methodology decision flag DSN-0001 --reason "…" --source FND-0002 --apply --agent <model>
expnote methodology decision keep DSN-0001 --reasons "…" --apply --agent <model>
expnote methodology decision change DSN-0001 --option b --reasons "…" --apply --agent <model>
expnote methodology decision option-add DSN-0001 --option c="text" --apply --agent <model>
# the user's acts
expnote methodology decision answer DSN-0001 --option b --quote "<the user's words>" --apply --agent <model>
expnote methodology decision reopen DSN-0001 --quote "<the user's words>" --apply --agent <model>
expnote methodology decision withdraw DSN-0001 --reason "…" --apply --agent <model>
```

`decision new` 至少需要两个选项（否则 `DECISION_OPTIONS`），除非给出
`--allow-single`。`decision answer` 接受 `DSN-` 编号，采用新模式之前也接受旧的
`DQ-` 编号。

### Methodology Blueprint

```bash
expnote methodology blueprint show [--version N] [--format markdown|json] [--json]
expnote methodology blueprint export-template [--proposal] [--out FILE] [--json]
expnote methodology blueprint propose FILE [--reason "…"] [--apply] --agent <model> [--json]
expnote methodology blueprint diff [--from V] [--to V] [--json]
expnote methodology blueprint approve --revision N (--quote "…" | --choice J | --choice-file F) [--apply] --agent <model>
expnote methodology blueprint reject --revision N (--quote "…" | --choice J | --choice-file F) [--apply] --agent <model>
expnote methodology decision new … [--step STEP_KEY]
expnote methodology question new … [--step STEP_KEY]
expnote methodology risk add … [--step STEP_KEY]
```

Blueprint 是项目有序的、经用户批准的步骤流水线，排在一个小的 phases × parts 网格里，
每一步指向支撑它的生效中 Ruling、Decision、Question 和 Risk。步骤状态（`settled`、
`settled_unconfirmed`、`only_in_document`、`open`、`under_review`、`in_conflict`、
`missing`、`postponed`）每次读取时计算、从不存储；已批准的版本是不可变快照，同一时间
最多有一个提案在等待用户。`show` 渲染当前已批准版本（或待批提案，或用 `--version N`
查看历史批准版本；`--json` 带每步可选的 `shortLabel`，并在 `flow` 下按 phase 列出从更早
phase 沿用的步骤及其状态；Markdown 形式与 Web UI 的 Flow 视图一致）。步骤在提案文件、模板和
diff 中有可选的单行 `short_label`（至多 40 个字符）。`export-template` 把当前版本的合法 YAML（`--proposal` 时为待批
提案）写到标准输出或 `--out FILE`，自动排除已撤回或其他终态记录以便原样提交给
`propose`，并报告被排除的记录（`omittedRecords` / `BLUEPRINT_TEMPLATE_OMITTED_RECORDS`）。
`propose` 校验 YAML 文件并打印简短的逐步语义 diff（加 `--json` 输出 JSON），不加
`--apply` 时以 `4` 退出；加 `--apply` 创建待批提案。`diff` 比较两个版本（`V` 是已批准
版本号、`current` 或 `proposal`；默认是上一个已批版本 -> 当前已批版本）。`approve` 与
`reject` 是用户动作，必须通过 `--revision N` 指定待批提案的确切编号（`proposal.seq`，
若已被新提案替换则以 `BLUEPRINT_NOT_PROPOSED` 拒绝），并带上用户自己的原话
（`USER_WORDS_REQUIRED`，退出码 `7`；使用 `--choice` 时，`act` 必须为
`approve_blueprint` 或 `reject_blueprint`，且对话框须点名该确切修订号）；批准会分配
下一个连续的已批准版本号，且从不修改其他记录。在 `decision new`、`question new`、
`risk add` 上加 `--step` 会记录一条不修改 Blueprint 的提示（`blueprint_step_hints`）：
该记录仍在未放置区，并在那一步上显示为 `newRecords`，直到之后的已批准提案把它放进去。

`methodology inbox` 在 `--since` 之后把用户对 Blueprint 步骤和记录的评论列在
`blueprintComments` 下（不会在 `answers` 中重复）。`methodology turn check` 把文字
过期的步骤、未放置的生效记录和待批提案报在 `blueprintWarnings` 里
（`BLUEPRINT_STEP_TEXT_STALE`、`BLUEPRINT_UNPLACED_RECORDS`、
`BLUEPRINT_PROPOSAL_WAITING`）；它们不阻塞，绝不会让 `turn check` 以 `1` 退出，
且没有 Blueprint 的项目一条也没有。
导出包里的 `METHODOLOGY.md` 把已批准的 Blueprint 渲染为第一节，排在 Rulings 之前；
所有 Blueprint 版本、评论和提示随 `records.jsonl` 一起导出并逐字节一致地恢复。

### Question、Finding、Risk、来源与链接

```bash
expnote methodology question new --text "…" --apply --agent <model>
expnote methodology question answer QST-0001 --answer "…" --finding FND-0001 --apply --agent <model>
expnote methodology question convert QST-0001 --to DSN --apply --agent <model>
expnote methodology question drop QST-0001 --quote "<the user's words>" --apply --agent <model>

expnote methodology finding add --plan PLAN-1 --statement "…" --grade toy --source '{"kind": "markdown", "target": "/abs/note.md"}' --supports DSN-0001 --apply --agent <model>
expnote methodology finding no-consequence FND-0001 --reason "…" --apply --agent <model>
expnote methodology finding retract FND-0001 --reason "…" --superseded-by FND-0002 --apply --agent <model>

expnote methodology risk add --statement "…" --fallback "…" --depends-on DSN-0001 --apply --agent <model>
expnote methodology risk set RSK-0001 --status open --note "…" --apply --agent <model>

expnote methodology source add FND-0001 --kind document --target DOC-0001 --version 2 --apply --agent <model>
expnote methodology source refresh 1 --apply --agent <model>
expnote methodology source add FND-0001 --file lab:notes/result.txt --title "…" --note "…" --apply --agent <model>
expnote methodology source add FND-0001 --uri https://example.org/page --title "…" --apply --agent <model>
expnote methodology source check 1 --apply --agent <model>
expnote methodology source remove 1 --reason "…" --apply --agent <model>

expnote methodology link add FND-0001 supports DSN-0001 --note "…" --apply --agent <model>
expnote methodology link remove FND-0001 supports DSN-0001 --reason "…" --apply --agent <model>
```

`--grade` 为 `real-training`、`toy`、`derivation`、`literature` 之一。
`question answer` 需要一条已记录的 `supports` 或 `contradicts` Finding
（`QUESTION_NEEDS_FINDING`）。关系类型为 `supports`、`contradicts`、`tests`、
`produced`、`supersedes`、`depends-on`、`raised-in`；链接从不删除，只标记为移除。
`--source` 的 JSON 结构见 {ref}`zh-cli-source-json`。

### 工作约定与术语

```bash
expnote methodology agreement propose --text "…" --apply --agent <model>
expnote methodology agreement add --text "…" --quote "<the user's words>" --apply --agent <model>
expnote methodology agreement approve WA-0001 --expected-text "…" --quote "<the user's words>" --apply --agent <model>
expnote methodology agreement retire WA-0001 --quote "<the user's words>" --apply --agent <model>
expnote methodology glossary agree TERM-0001 --expected-version 1 --quote "<the user's words>" --apply --agent <model>
expnote methodology glossary retire TERM-0001 --quote "<the user's words>" --apply --agent <model>
```

提议不生效；只有用户的同意才生效。停用一条提议中的术语等于拒绝它。

### 文档

文档正文保存在库中：`methodology doc new` / `doc publish` / `publish` 把正文存进
`annotations.sqlite`（`doc_texts`），不会在磁盘上创建 Markdown 文档文件。SQLite
存储、审计日志 `events.jsonl` 以及 `ops/annotations/` 这类派生备份会照常
更新；可读的 Markdown 文件只在明确运行 `doc export`、`methodology export` 或仅限
用户执行的 `promote` 时才会被写出。

```bash
expnote methodology doc template        # 主文档的提纲、每一节的写作说明，以及你的写作要求
expnote methodology doc new --from draft.md --slug warmup --title "…" --topic <topic> --apply --agent <model>
expnote methodology doc publish DOC-0001 --from draft-v2.md --amend|--new-version --note "…" --apply --agent <model>
expnote methodology doc show DOC-0001 [--version 2 --lines]
expnote methodology doc show DOC-0001 --annotations [--all-versions] --json
expnote methodology doc versions DOC-0001
expnote methodology doc diff DOC-0001 --from 1 --to 2
expnote methodology doc record DOC-0001 [--amend|--new-version] --apply
expnote methodology doc annotate DOC-0001 --body-file note.md --anchor-json '{"exact": "…", "sectionPath": ["…"]}' --expected-sha <sha256> --apply
expnote methodology doc edit DOC-0009 --from body.md --expected-sha256 <sha256> --amend|--new-version --note "…" --apply --agent <model>
expnote methodology doc supplement-add DOC-0001 --version 2 --supplement appendix.md --apply --agent <model>
expnote methodology doc supplement-move DOC-0003 --parent DOC-0001 [--release-number] --agent <model>
expnote methodology doc supplement-move DOC-0003 --parent DOC-0001 --agent <model> --apply --expected-plan-hash HASH
expnote methodology doc export DOC-0001 --dest /abs/path/out.md --apply --agent <model>
expnote methodology doc import-comments DOC-0001 --from commented.md --apply --agent <model>
expnote methodology doc write-revisions --apply --agent <model>
expnote methodology versions DOC-0001
expnote methodology diff DOC-0001 --from 1 --to 2
expnote methodology publish <tracked path> --from draft.md --apply --agent <model>
```

已有记录版本的文档在修改时要说明修改的性质：`--amend` 就地修正当前版本（小修正或更正：
版本号不变，它的批注、批次和补充材料都留在这个版本上，批注跟随修改移到原段落现在的位置），
`--new-version` 存为下一个版本（实质性改写）。两者都不给时，`doc publish`、
`publish <已跟踪路径>`、`doc edit`、`doc record`（正文已变时）、`ev publish`、
`res publish` 以及对已有批注的 Runs 文档执行的旧命令 `expnote doc update --body` 都会以
`VERSION_CHOICE_REQUIRED`（退出码 `2`）拒绝，补救说明里给出两条命令；两者同时给出是
`USAGE_BAD_OPTION`。首次发布两者都不需要。修正是该版本下一条只增不改的记录：`--json`
报告 `"version": {"seq": 3, "amendRev": 1}` 和 `"amended": true`，`doc versions` 在版本下
列出 `amends`（rev、sha256、作者、说明），试运行列出 `annotationsFollow`：每条批注的新行号，
以及 `quoteChange: {before, after}` 或 `passageRemoved: true`。`doc show --annotations`
给出每条批注的 `anchorRev`（它所基于的修订）和版本的 `amendRev`，基于较早修订的批注显示在
其段落现在的位置（`anchor.source`；`anchor.sourceAtAnchor` 是它当初所在的位置）。
`--amend` 与 `--supplement` 同时使用会被拒绝。在 Web UI 中，保存已有批注的文档时发送
`mode: "amend"` 或 `mode: "new-version"`；文档已有记录版本后，“记录此版本”也一样。
再次发布或记录当前文本时两个选项都不需要，也不会记录任何东西。这些载荷里的
`startOffset` / `endOffset` 按 Markdown 源文本的 Unicode 码点计数（只按 `\n` 分行），
不是字节或 UTF-16 单元。对没有记录版本的 Runs 文档执行 `expnote doc update --amend` 会以
`NOTHING_TO_AMEND`（退出码 `2`）拒绝；此时 `--new-version` 照常修改正文并报告
`"version": null`；在 `--json` 下拒绝使用标准错误信封。Runs 文档的正文在未记录的情况下
被改过时，`--amend` 从当前版本最新记录的文本修正该版本（未记录的文本会保留，并在修正的
说明中写明）。系统对已存页面元数据的写入会修正该页面：`ev label set` / `ev label commit`、
frontmatter 状态写入（计划、执行和结果的状态转换）以及结果审阅；`plan reopen` 生成新版本。

主题里只有主文档及其补充材料（`--supplement`），一轮可以有任意多份主文档；旧的 `--kind`
（`summary`、`report`、`note`）会被忽略，并给出警告 `DOC_KIND_RETIRED`。编号和路径由命令分配；`DOC-` 编号稳定不变。
`doc write-revisions` 为缺少 `revisions/<sha>.md` 的已存正文写出该文件（否则旧代码读取
时会出现 `DOC_TEXTS_MISSING`）。

`doc record` 登记一份 Overview 文档（plan、evidence、result 或 analysis 页面，可用
`DOC-` 编号、`note_uid` 或路径指定）并把当前正文记为一个版本；已记录的正文返回其版本
（`created: false`）。`doc annotate` 在 Overview 文档的当前正文上发布一条批注（发布即
保存：没有草稿，也没有批注批）；必须给出 `--body-file`，`--anchor-json` 是 JSON 对象
（`exact`、`sectionPath`；帮助里也列出 `targetKind`），`--expected-sha` 是
`doc show --annotations --json` 中的 `sha256`（过期值为 `CONFLICT`，退出码 `5`），
`--kind` 为 `comment` 或 `agent_question`，`--intent`（可省略）为 `question`（请回答）、
`revision`（请修改文档后回复）、`research`（请调研后回复结论）或 `comment`（反馈），`--as` 为 `user` 或 `agent`。两者都与方法论
条目分开，并且在已采用新模式的项目上仍可使用。`doc edit` 替换保存在 SQLite 中的
Overview 文档（PLAN、exec-plan、result 或 Analysis）的正文，逐字节保留其前置信息，并把
下一个版本记为 `source: edit`；`REF` 可为 `DOC-` 编号、`note_uid`、stem 或路径，解析
方式与 `doc show` 相同；`--from` 给出不含前置信息的正文；`--expected-sha256` 取自
`methodology doc show REF --json` 的 `sha256` 字段（过期值为 `CONFLICT`，退出码 `5`）；
必须给出 `--agent`；不加 `--apply` 时为预演（退出码 `4`，`"applied": false`）。它与 Web
编辑器遵守相同的编辑开关和锁定：`plan`（含 exec-plan）或 `result` 仅在 `draft` 时可编辑
（已提交、已批准或已关闭的计划、已冻结的 exec-plan 和已确认的 result 为 `DOC_LOCKED`），
`evidence` 默认关闭编辑（`EDIT_DISABLED`，用户可打开），`analysis` 除非 `frozen` 否则
可编辑，保存在文件中的文档会被锁定（`carrier_not_sqlite`）。`doc publish` 只修订讨论
文档：对 Overview 文档（`topic_id` 为空）会以 `USAGE_BAD_VALUE`（退出码 `2`）干净拒绝，
并指向 `methodology doc edit`（PLAN 或 Analysis）、`ev publish`（EV 或附录）或
`res publish`（RES）。`doc supplement-add` 把补充材料追加到指定的父版本（必须给出
`--version`）；`--supplement FILE`（可重复）把补充材料发布在父文档的编号之下
（`DOC-0001/S01`，自己不占 `DOC` 编号）并绑定到下一个槽位，`--supplements-manifest YAML` 接受 `supplements: [{title, file} | {doc,
version}, slot?]`，其中 `file` 路径相对清单文件。已有绑定绝不会被覆盖，至少需要一项
补充材料，且不会隐式扫描。

`doc supplement-move` 把一份已经单独发布的文档变成同一主题下另一份文档的补充材料：它绑定到
父文档当前版本的下一个槽位，id 从 `DOC-0003` 变为 `DOC-0001/S<nn>`（存储为
`DOC-0001-S<nn>`）。父文档已经引用了它（`{doc, version}` 条目）时，沿用原来的槽位。标题、版本、批注和附件不变，已存的引用随之更新，旧 id 仍然指向它。
试运行（退出码 `4`）列出新 id、槽位、每一列要改的行数、之后仍有效的旧 id、`doc` 计数器、
提到旧 id 的文本（这些文本不会改写）以及 `planHash`；`--apply` 必须同时给出
`--expected-plan-hash`，先在存储旁边写一份备份（`annotations.sqlite.ids-<hash>.bak`），
再在一个事务里完成修改，并给出恢复备份的步骤。默认不再使用这个编号，`project ids` 也不会
再给出它。`--release-number` 把编号还给下一份文档（仅当它是最后
给出的编号），此后旧 id 指向那份新文档。以下情况会拒绝（`DOC_SUPPLEMENT_INVALID`，退出码
`2`）：已经是某份主文档的补充材料；自己有补充材料；父文档就是它自己、本身是补充材料、或
属于另一个主题。

### 主题、轮次与一轮工作的收尾

```bash
expnote methodology topic new 20260101_warmup --title "…" --apply
expnote methodology topic list
expnote methodology topic show <topic>
expnote methodology round list
expnote methodology round open <topic> --mode documents --apply
expnote methodology round close <topic> --quote "<the user's words>" --apply --agent <model>
expnote methodology read --json
expnote methodology brief <topic> --body-file brief.md --apply --agent <model>
expnote methodology turn check --json
expnote methodology find "<words>"
expnote methodology signatures [--set "…"] --apply
expnote methodology root [--set /abs/path --move] [--clear] --apply
expnote methodology promote --round N [--doc DOC-0042] --apply
```

`promote` 复制已关闭一轮的主文档；有多份时必须用 `--doc` 指定要复制的。`promote --apply` 是用户的动作：它只在交互式终端或 Web UI 中运行。`round close`
之后会写出导出包；未设置目录为 `WARN EXPORT_DIR_UNSET`，写入失败为
`WARN EXPORT_FAILED`，两种情况轮次关闭都成立。

`methodology turn check` 把 Blueprint 的非阻塞警告放在 `blueprintWarnings` 中，与其
阻塞性的 `findings` 并列；它们绝不影响 `clean` 标志或退出码。

### 批注批与发布对话框

```bash
expnote methodology batch instruct BAT-0001 --action rewrite --instruction "…" --apply --agent <model>
expnote methodology batch deliver BAT-0001 --records DOC-0001 --note "…" --apply --agent <model>
expnote methodology batch deliver BAT-0001 --ack --note "read both comments" --apply --agent <model>
expnote methodology batch deliver BAT-0001 --outcome DOC-0042/ANN-1=revised --outcome-note DOC-0042/ANN-1="…" --apply --agent <model>
expnote methodology batch deliver BAT-0001 --outcomes-file outcomes.json --apply --agent <model>
expnote methodology reply DOC-0042/ANN-1 --body-file reply.md --outcome revised --outcome-doc DOC-0042 --outcome-version 2 --apply --agent <model>
expnote methodology reply DOC-0042/ANN-1 --body-file reply.md --status settled --apply --agent <model>
expnote methodology confirm-delivered DOC-0042/ANN-1 --apply --agent <model>
expnote methodology doc publish DOC-0002 --from draft-v3.md --for-batch BAT-0001 --apply --agent <model>
expnote methodology batch-actions set rewrite --label "Rewrite this version" --delivers version --needs-text --ordinal 1 --apply --agent <model>
```

逐项批注批（`request.perItem`）用每条批注一个 outcome 来交付：
`--outcome <addr>=<kind>`（可重复；kind 为 `ack`、`answered`、`revised`、
`researched`、`needs_review` 或 `linked`，空 kind 会自动推导）、
`--outcomes-file FILE`（JSON 列表，元素为 `{annotation, kind?, note?, target?}`
outcome）或 `--outcome-note <addr>=<text>` 覆盖单条 note。批量 ack 会被拒绝；
问题的 `answered` 需要它自己的 `--outcome-note` 或已有回复（绝不能用批量的
`--note`）。满足要求的 outcome 把批注标为 `answered`（已交付、未结掉；用户可以追问
或结掉，但不必操作），并把它移出 `followUps`；`needs_review` 让它继续留在
`followUps` 下，等用户决定。批注批进度（`batch_view.progress`）把 `delivered` 与
`userResolved`、`pendingUserConfirmation`（已交付、未结掉）对比计数。
`confirm-delivered` 是可选的：它依据已记录的 outcome 结掉一条已经 answered 的批注，
计入 `agentResolved`，而 `userResolved` 保持不变。

页面上按 **request** 发布：`POST …/batches/{id}/publish` 发送
`{expectedVersion, request: {rewrite, research, note}, counts: {send: 3, notes: 1}}`，
返回 `{batches: [...], settled: [...]}`。`send` 草稿（类别不是 `note` 的草稿）合成
**一批**已发布的批次，用保留的 `request:send` 动作作指示；它的 `batch_view.request` 是
`{rewrite, research, note}`（备注去掉首尾空白），`category` 为 `null`。它接受任何
交付方式 —— 版本（`doc publish --for-batch`）、新文档（`doc new --for-batch`）、
记录（`batch deliver --records`）或确认（`batch deliver --ack --note`），所以两个框
都不勾就是“只读一下”。`note` 草稿另成一批，作为用户的笔记在发布时即关闭（没有 send
草稿时只有这一批；此时 request 不能要求任何事：没有 send 草稿却勾 rewrite、
research 或留下 note 是 `USAGE_BAD_OPTION`，`422`）。计数过期会被拒绝（`BATCH_DRAFTS_CHANGED`；计数没变而只是正文被
改过时是 `CONFLICT`）。页面仍可用 `{action, shownActions}` 发布，旧页面也仍可用
`{expectedVersion, byCategory: true, counts: {"read": 2, "revise": 1}}`（每个出现的
类别各成一批）。

每个类别和 request 一样有固定动作，存在对话框从不列出的保留键下：`read` →
`category:read`（用 `batch deliver --ack` 确认）、`dispatch` →
`category:dispatch`（任意交付）、`revise` → `category:revise`（新版本）、`note` →
`category:note`（不等待；发布时即关闭）。改名或改变某个对话框选项交付什么，只影响用
那个选项发布的批次，永远不改变类别或 request 授权什么。可编辑选项保持默认：
`rewrite`（新版本）、`research`（新文档）、`free`（一句话，任何交付）、
`record-only`（不等待任何东西）；旧入口（`batch instruct`、`{action, shownActions}`
发布和 `batch-actions set`）把保留键（`category:*`、`request:send`）当作未知动作拒绝
（`BATCH_ACTION_UNKNOWN`）。用这些选项或 request 发布的批次，
`batch_view.category` 为 `null`（页面显示那个选项当时保存的标签）。

**提问（ask）** 是用户阅读时随手问的问题：`POST …/docs/{doc}/asks` 发送
`{expectedSha256, anchor, body}`（可选 `versionSeq`：同一段文本存过多次时，指定提问所
在的已存版本；不是该文本版本时是 `CONFLICT`），立即发布一条批注（`ask: true`，kind 为
`comment`，状态 `open`，没有批次），页面允许在哪个版本批注就能在哪个版本提问。
`methodology inbox` 把仍在等 agent 的提问列在 `asks` 下，`doc show DOC --annotations`
把所显示版本上的每个未归档提问都单独列出（无论状态；其他版本要 `--all-versions`），
`methodology reply` 回答它（默认 `--status answered`），于是它离开那个列表，直到用户
再回一句。

### 采用新模式与装入

```bash
expnote methodology adopt --quote "<the user's words>" --apply --agent <model>
expnote methodology load file.yaml --apply --agent <model>
```

`adopt` 是一次性的、项目级的切换：旧条目归档并变为只读。第二次运行会被拒绝
（`ALREADY_ADOPTED`）；提交前会在项目状态目录的 `backups/adopt-<UTC>/` 下写一份备份。
`load` 需要项目已采用新模式（否则 `NOT_ADOPTED`）；在已有一次装入的库上再次装入为
`LOAD_ALREADY_DONE`。

### 旧命令面

`read`、`ack`、`relay`、`respond`、`publish`、`rulings`、`consensus`、`signatures`、
`root`、`promote`、`brief`、`turn check`、`import`、`export-store`、`restore-store`、
`topic …`、`round …`、`summary …`、`diagram …`、`main …`、`roadmap …`、`review …`
以及 `decision add|rule|answer|reopen|withdraw` 来自旧模型。它们在尚未采用新模式的
项目上大多照旧可用，采用之后变为 `RETIRED_COMMAND`；见
{ref}`zh-cli-retired`。

(zh-cli-layer-3)=

## 第三层 —— 计划循环、决策、偏差与 TODO

按记录类别分，唯一事实来源如下：计划、执行计划、证据和结论是研究文件夹中手写的
本地 Markdown 文件（按路径读取与索引，Obsidian 可选）；方法文档与方法记录存放在
`annotations.sqlite` 中；执行决策存放在 `decisions.sqlite` 中，并带一份派生的
`ops/decisions.jsonl` 备份。这一层同样遵守 `--apply` / 退出码 `4` 的约定。

| 组 | 命令 |
|---|---|
| `expnote plan` | `list`、`next-id`、`show`、`bundle`、`submit`、`checklist`、`condition`、`advance`、`close`、`withdraw`、`reopen`、`adopt`（`adopt --no-update-links` 不改写其他笔记里指向草稿旧文件名的链接，只统计数量） |
| `expnote methodology plan` | `link <PLAN> --tests DSN-… --prediction "…"`（可重复 `--tests`；prediction 必填）记录计划检验什么；`request <PLAN> (--quote \| --choice) [--tests DSN-…] [--prediction "…"]` 记录用户的请求 |
| `expnote decision` | `list`、`show`、`new`、`set`、`export`、`restore`、`migrate-scopes` |
| `expnote exec` | `list`、`show`、`freeze`、`advance` |
| `expnote ev` | `list`、`publish`、`register`、`split`、`label show` / `label set` / `label commit`（没有适用标签时用 `label commit --not-applicable "<原因>"`） |
| `expnote res` | `list`、`publish`、`submit`、`review` |
| `expnote analysis` | `set-plan` |
| `expnote deviation` | `list`、`show`、`add`、`close` |
| `expnote todo` | `list`、`add`、`edit`、`done`、`drop`、`migrate`、`export`、`restore` |
| `expnote new` | `plan`、`exec`、`ev`、`res`、`analysis`、`decision`、`profile` |

```bash
expnote methodology plan link PLAN-1 --tests DSN-0001 --prediction "…" --apply --agent <model>
expnote methodology plan request PLAN-2 --quote "<the user's words>" --apply --agent <model>
expnote plan bundle PLAN-1 --json
expnote plan advance PLAN-1 --to running --apply
expnote plan revise PLAN-1 --from-file body.md --expected-sha256 <sha256> --reason "…" --agent <model> --apply
expnote plan versions PLAN-1 --diff 1 2
expnote plan close PLAN-1 --authorization "<the user's words>" --apply
expnote res submit RES-1 --deviation-impact none --apply
expnote res review RES-1 --verdict pass --authorization "<the user's words>" --apply
expnote new analysis --title "Summary" --results RES-1 --results RES-2 --plan PLAN-1 --apply
expnote analysis set-plan AN-0001 --plan PLAN-1 --apply
expnote todo add "…" --owner agent --apply
expnote todo done T-0001 --apply
```

`plan submit` 同时支持 split 与 standalone（managed）项目。`ev register --from-file`
接受 `{"<deliverable_id>": {"<declared file>": "<output path>"}}`（把每个已声明文件映射
到其输出路径）。`EV` 参数可以是计划名下的 id（`EV-<plan id>-<n>`，附录为 `…-A`）、
record id 或 stem。在 SQLite 承载的项目里，`ev publish` 和 `res publish` 把图片登记为
页面的附件（见{ref}`zh-attachments`），并复制到项目的 `images/`，从不写入 vault。`ev publish --expected-sha256` 对 EV 页面取自 `ev label show <EV> --json`
的 `publicationBaseSha256`，对其附录取自 `methodology doc show <stem> --json` 的
`sha256`；`res publish --expected-sha256` 取自 `methodology doc show <RES stem> --json`
的 `sha256`。

非豁免计划没有有效链接时，`plan submit` 和 `plan advance --to approved` 会被拒绝
（`LOOP.PLAN_UNLINKED`，退出码 `5`）。链接来自
`methodology plan link <plan> --tests DSN-… --prediction "…"`（agent 的预测）或
`methodology plan request <plan> --quote|--choice`（用户的请求）。Finding 是可选的，
没有 Finding 也能关闭计划。但计划产出的 Finding 只要还有未收束的，`plan close` 和
`plan advance --to closed` 都会被拒绝（`LOOP.FINDING_UNRESOLVED`）；`--force` 不能跳过
这道关。在 v14 迁移时已存在的计划
属于豁免计划（`PLAN_EXEMPT`）。

`plan revise` 为已批准计划的正文提出一个新版本（状态为 `approved`、`running`、`read-out`
或 `confirmed`；split 与 standalone 项目，页面保存在 SQLite 中）。`--from-file` 是不含前置
信息的正文，`--expected-sha256` 取自 `methodology doc show <PLAN> --json` 的 `sha256`。
在用户批准该提议的决策之前什么都不变：用户在计划页或决策页点**批准**，或者用
`decision set <DEC> --status confirmed --expected-revision <digest> --authorization
"<the user's words>"`。批准后页面上的正文才被替换。

`--expected-revision` 是用户读过的提议的摘要（submission digest），涵盖提议的正文、类型、理由、
被标记的改动、`--unaffected` 说明、交付物，以及影响清单及其理由。（它是 UTF-8 JSON
`{"plan": …, "proposal": …, "text": …}` 的 sha256，键已排序、无空格。）`plan revise` 会输出它（字段
`submission`，完整命令在 `approveCommand`），`plan versions` 也在 `pending` 下列出。不给出时
批准会被拒绝（`REVISION_NOT_NAMED`，退出码 `2`）；提议其后被替换时为 `CONFLICT`（退出码
`5`）：把新的提议给用户看，再问一次。只引用编号的授权（如 `per DEC-0001`）会被拒绝，单独的 `ok` 或
`yes` 也一样：请连同问题一起引用。

- expnote 会标记以下位置的任何改动：表格、代码行、提到规则或问题编号的段落，以及含有规则或表格的
  章节（标题为“问题”的章节不算，其中只有问题本身和表格会被标记）。其他位置只在改动本身包含或紧邻
  数字、比较或公式、判断用词（否定、数量、界限、判定）、注释或删除线，或改动了名称
  （`task-medium-v2`、缩写、行内代码）时才标记。
  未被标记的改动不需要任何选项；阶段、证据和结论保持不变。未被标记不等于措辞已经过判断。
- 计划已有冻结的阶段、证据或结论时，被标记的改动会被拒绝（`REVISION_IMPACT_REQUIRED`），直到用
  `--unaffected "<why>"` 说明为什么不影响下游，或用 `--impact <json>` 逐项写明每个阶段、
  证据页和结论如何处理。拒绝信息附带一份可作起点的清单（`error.details.suggestedImpact`，不加
  `--json` 时也会打印）：在其 `unaffected` 下为每个沿用的页面填写理由。证据页可用记录编号，
  也可用页面显示的编号（`EV-…`）。
  `--workflow <json>` 还可以同时修改交付物。
- 带 `--impact` 的修订获批后，计划处于 `running`；沿用的阶段保留原清单，已确认的结论回到
  `draft`，等待重新审阅。
- `--replace --decision <DEC>` 更新待批准的提议；`check` 以 `FLOW.REVISION_PENDING` 报告它，
  若其后计划又有变化则为 `FLOW.REVISION_STALE`。决策本身的文字不能改：它保留最初的理由，
  提议则显示新的理由。
- 计划页面的正文与已批准文本不一致时，`check` 以 `FLOW.PLAN_PAGE_DRIFT` 警告（没有
  `plan revise` 的旧版 expnote 可能造成这种情况）。不带 `--from-file`（或给出已批准的正文）运行
  `plan revise <PLAN>` 会恢复已批准的文本，不需要再次批准。页面的版本历史会记录由谁恢复以及原因。

`plan versions` 列出已批准的各个版本及其提出者和批准者；`--diff FROM TO` 比较两个版本。
阶段、证据和结论页面会标明自己是在哪个版本下完成的、其后各版本改了什么（例如“只改了措辞”），
以及证据标签是在哪个版本下提交的。

`plan advance` 在关卡未满足时以 `1` 退出并给出 `GATE_FAILED`，同时列出未满足项。
`res review --verdict pass` 会写入作者为 `system` 的审阅标记，并把相关 Decision 从
`decided` 移到 `review`；提交之后发生的失败不影响结论已确认的状态，只给出
`LOOP.REVIEW_MARK_MISSING` 警告。

`expnote new analysis --title "<TITLE>" --results RES-A [--results RES-B ...] [--plan PLAN]`
会创建草稿 `research-analysis` 笔记，除非指定 `--apply` 否则只预览。每个
选择的 Result 都必须存在且状态为 `confirmed`；笔记会链接这些 Result，并预填
plan/status 对照表。vault 项目放在 profile 的 `folders.analysis`（默认
`analyses`）；受管理的 SQLite-carried 项目存入 `annotations.sqlite`，并以
`@docs/<doc-id>.md` 的 Overview `analysis` 文档显示。

每个创建页面的 `new` 命令都会返回 `writing`：`template` 是模板里关于怎么写这一页的说明
（页面本身不包含它），`rules` 是用户为本项目写的写作要求（用户在 Web UI 里添加之前为空）。
`methodology inbox` 在 `writingRules` 下列出同样的内容，`project brief` 在
`methodology.writingRules` 下列出。

一份分析可以归属于一个计划：`--plan` 写入页面的 `plan` 链接，之后计划页面和 `plan bundle`
（`analyses` 部分）都会列出它。`results` 仍可列出其他计划的 Result。对已有页面，
`expnote analysis set-plan <ANALYSIS> --plan <PLAN>` 设置或更换所属计划，`--clear` 清除；
`<ANALYSIS>` 是文档 id（`AN-nnnn`）、stem 或路径。不带 `--apply` 时只预览（退出码 `4`）。
它只改 frontmatter，因此对存储在 SQLite 中的页面总是修正当前版本：版本号、正文和批注都不变。
归属于计划的分析保留 `AN-nnnn` id，不影响计划的状态、关卡、决策、TODO 或 `check --plan`；
它自身的问题显示在整个项目的 `check` 中。

(zh-cli-layer-4)=

## 第四层 —— Web UI 与内置示例

```bash
expnote web [--workspace <name>] [--host 127.0.0.1] [--port 8765] [--open|--no-open] [--detach] [--restart] [--no-research] [--demo]
expnote demo init   [--dir PATH] [--json]
expnote demo reset  [--dir PATH] [--json]
expnote demo remove [--dir PATH] [--json]
expnote demo open   [--dir PATH] [--host 127.0.0.1] [--port 8765] [--open|--no-open]
```

`expnote web` 在 `/` 提供运行登记界面，在 `/research/` 提供研究界面。`--demo` 会先
写出示例项目再提供界面。

`--detach` 在后台启动服务器，并按端口记住它的参数（写在
`<data home>/web-servers.json`）。`--restart` 会停掉该端口上的 expnote 服务器
（如果有），再用记住的 host、工作区和 `--no-research` 启动新的后台服务器；
显式给出的参数优先。

内置示例是一个合成的 TRPO 到 PPO 项目，包含一个本地 Markdown 研究文件夹、一个
运行工作区、一个决策备份和
一个方法论导出包。它写在数据目录（`<data home>/demos/trpo-to-ppo`）或 `--dir` 指定的
位置，并且只登记一个项目和一个工作区。

| 命令 | 效果 |
|---|---|
| `demo init` | 写出示例并登记；已存在完整示例时返回 `alreadyInitialized: true` |
| `demo reset` | 先 `remove`，再从包内资产重新 `init` |
| `demo remove` | 删除示例根目录、它的项目状态目录和数据目录下的工作区，再取消登记 |
| `demo open` | 必要时先 `init`，然后在其上提供 Web UI |

`demo` 只在示例自己的根目录和 expnote 的主目录内写入；它从不取用用户的任何项目，遇到
已在别处登记的同一项目编号会拒绝（`PROJECT_ID_TAKEN`）。

页面路由、hash 和用户卡片见 {doc}`Web UI：运行 <../guides/web-ui-runs>` 与
{doc}`Web UI：研究 <../guides/web-ui-research>`。

### 主题恢复

```bash
expnote theme reset [--json]
```

主题编辑器（设置 > 个人 > 外观，以及 设置 > 高级 / 关于 > 自定义 CSS）把状态保存在配置目录：`theme-config.json`（预设与浅色/深色配色）和
`custom.css`（你自己的 CSS，至多 64 KB）。`theme reset` 写入默认的 `cockpit` 预设、
不带任何配色，关闭并清空自定义 CSS，并在配置目录的 `events.jsonl` 追加一行
`theme.reset`。`--json` 输出 `{custom_css_enabled, had_custom_state, preset, reset}`。
主题让页面无法使用时，也可以用 `?safe_theme=1` 打开页面，或按 `Alt+Shift+T`。

(zh-cli-layer-5)=

## 第五层 —— 检查、指南与下一步

| 命令 | 用途 |
|---|---|
| `expnote check [--project --plan --level --code --compat vault-py --fields --no-refresh --json]` | 只读的结构、来源与循环检查；出现 `FAIL` 时退出码 `1`，`--compat vault-py` 隐藏旧工具从未打印的码 |
| `expnote doctor [--fix-list --probe-sync --cleanup --apply --no-refresh]` | 环境与卫生检查；`--apply` 删除过期的 `.expnote.*.tmp` 文件 |
| `expnote next [--owner agent\|user]` | 有序的下一步，并给出要执行的确切命令 |
| `expnote guide [agent\|research\|methodology]` | 内置指南文本；运行登记的配方是 `agent`；`methodology` 是方法论/讨论代理指南（采用边界、`respond`/`load` 模式、用户措辞契约、链接与来源规则） |
| `expnote search QUERY [--type --plan --status --linked-to --backlinks-of --images --all-vault --decision-scope --scope --ns --kind --workspace --no-expand --mode auto\|lexical\|semantic\|hybrid --fields --limit --cursor]` | 对笔记索引做 trigram 全文搜索；`--scope`/`--ns`/`--kind`/`--workspace` 同时搜索其他存储，`--mode` 加入可选的语义搜索（见下） |
| `expnote reindex [--full]` | 更新笔记索引，绝不改动 vault |
| `expnote index semantic build [--project --force --dry-run --provider --model --json]` | 把新增和变化的片段嵌入可选的语义索引 |
| `expnote index semantic stats [--project --json]` | 语义配置（绝不含密钥）与索引状态 |
| `expnote index semantic clear [--project --json]` | 删除语义索引、ANN 文件和查询缓存（都只是缓存） |
| `expnote index semantic eval --queries FILE.jsonl [--project --k --modes --query-instruction --details --json]` | 用你自己的查询衡量词法、语义、混合三种检索的 recall@k、MRR 与 hit@k |

### 语义搜索（可选）

语义搜索在 trigram 搜索之外，按含义查找笔记、记录、文档、运行等。它**默认关闭**，
需你主动开启；不增加核心依赖，开启前不会向任何地方发送内容：未开启时 `build`
会拒绝执行（`build --dry-run` 仍可预览将嵌入什么，且不发任何请求）。

配置是配置目录里的 `semantic.toml`，环境变量会覆盖它（先 `EXPNOTE_EMBEDDING_*`，
再通用的 `EMBEDDING_*`；命令行选项优先于两者）：

```toml
enabled = true                  # default false; EXPNOTE_EMBEDDING_ENABLED
provider = "openai_compat"      # openai_compat | qwen | openai | siliconflow |
                                # ollama | local | fastembed | sentence-transformers
model = "text-embedding-3-small"        # EXPNOTE_EMBEDDING_MODEL
base_url = "https://api.openai.com/v1"  # EXPNOTE_EMBEDDING_BASE_URL
api_key_env = "OPENAI_API_KEY"  # the NAME of the variable that holds the key
api_key_file = "semantic.key"   # default: <config home>/semantic.key (see below)
batch_size = 25
timeout_seconds = 30
max_chars = 8000                # text beyond this is not embedded
dimensions = 1024               # optional (Matryoshka truncation, see below)
query_instruction = "..."       # task of the query prefix; "" turns it off
chunk_chars = 2000              # longer sections are cut into windows
chunk_overlap = 200             # characters repeated between windows
ann = "auto"                    # auto | off (see "Large indexes")
ann_min_chunks = 20000          # chunks from which `auto` builds an ANN file
chunk_filter = true             # false: embed every chunk as written (see "Chunk filters")
min_chunk_chars = 40            # letters a filtered chunk must keep to be embedded
```

- `EXPNOTE_EMBEDDING_PROVIDER`（回退 `EMBEDDING_PROVIDER`）、`..._MODEL`、
  `..._BASE_URL`、`..._API_KEY`（各自回退到 `EMBEDDING_*`）会覆盖文件。**API 密钥**
  按此顺序取：`EXPNOTE_EMBEDDING_API_KEY`（或 `EMBEDDING_API_KEY`）、`api_key_env`
  指的变量（默认：`qwen` 用 `DASHSCOPE_API_KEY`、`openai` 用 `OPENAI_API_KEY`、
  `siliconflow` 用 `SILICONFLOW_API_KEY`），最后是**密钥文件**。密钥文件由 `api_key_file`
  （或 `EXPNOTE_EMBEDDING_API_KEY_FILE`）指定，默认是配置目录里的 `semantic.key`：只有一行，
  只写密钥本身，不要 `KEY=` 前缀，也不要引号。请让它只有你自己能读
  （`install -m 600 /dev/null ~/.config/expnote/semantic.key`，再粘贴密钥）；组或其他用户
  可读的文件会被拒绝，报 `CONFIG_INVALID`，补救办法是 `chmod 600 <路径>`，多于一行的文件
  同样被拒绝。默认文件不存在只表示没有密钥；你明确写出的 `api_key_file` 不存在则是错误。
  设置了环境变量密钥时不会读这个文件。`semantic.toml` 本身不接受密钥，密钥绝不会被打印、
  记日志、保存，也不会出现在错误或警告里（`stats` 只显示 `hasApiKey` 与 `apiKeySource`，
  即 `env` 或 `file`）。
- `openai_compat`（默认）、`openai`、`qwen`（DashScope 兼容模式）、`siliconflow` 和
  `ollama`（`http://127.0.0.1:11434/v1`，无需密钥）用标准库调用 `POST {base_url}/embeddings`。
  HTTP 429（限流）最多重试四次，等待 `Retry-After`，或 1、2、4、8 秒（最长 60 秒）。
  `base_url` 必须是带主机名、不含凭据的 `http://` 或 `https://`；不跟随重定向；响应上限
  20 MiB；密钥绝不会经明文 `http://` 发往非本机主机。
- `local`、`fastembed`、`sentence-transformers` 只在被选用时才导入对应的包；没有时命令以
  `SEMANTIC_UNAVAILABLE` 失败（`pip install 'expnote[semantic-local]'`）。
- 损坏的 `semantic.toml` 是 `CONFIG_INVALID`（退出码 `6`），且绝不会被改写。

**SiliconFlow。** `provider = "siliconflow"` 预设 `base_url =
"https://api.siliconflow.cn/v1"`、`model = "Qwen/Qwen3-Embedding-8B"`、
`batch_size = 16`（端点每次请求最多 32 条输入）、`timeout_seconds = 60`、
`max_chars = 4000`、`chunk_chars = 1200`、`chunk_overlap = 150`，密钥变量为
`SILICONFLOW_API_KEY`。默认用纯文本模型，因为它检索研究文本远好于 `Qwen/Qwen3-VL-Embedding-8B`（在一个真实项目的查询集上 hit@10 为 0.92 对 0.56）；要换模型就设置 `model`。该模型原生向量有 4096 个数，支持 Matryoshka 截断：`dimensions =
1024` 让端点只返回前 1024 个（若返回的向量比 `dimensions` 更长，expnote 也会自行截断并
重新归一化，所以即使提供方忽略这个参数，索引也保持一致）。1024 维只需要 4096 维四分之一
的磁盘和内存；不写 `dimensions` 则用完整向量。限流按账号等级计算（新账号：每分钟 1,000
次请求、40,000 个 token），所以大项目首次 `build` 的速度会受 429 重试节奏限制。

```toml
enabled = true
provider = "siliconflow"
dimensions = 1024
```

并把密钥单独放在 `~/.config/expnote/semantic.key`（权限 `600`）。

**查询指令。** Qwen3 嵌入模型训练时，查询形如 `Instruct: <任务>\nQuery: <查询>`，文档则不加
前缀。模型名同时含 `qwen3` 与 `embedding` 时（`siliconflow` 的默认模型就是），expnote 对查询
发送这种形式，并附一个针对笔记和实验记录的默认任务；`query_instruction = "你的任务"`
修改任务，`query_instruction = ""` 则只发送原始查询（其他模型除非你设置，否则不加前缀）。
它只影响查询，因此改动不会触发重新嵌入；`index semantic eval --query-instruction 任务`
可以在你的查询上对比不同设置。查询向量按提供方、模型、维度和实际发送文本的哈希缓存
（不保存文本），放在 `semantic.sqlite` 旁的 `semantic-queries.sqlite`（保留最近 500 条），
重复的查询不会再发请求。

**片段。** 一个片段是带标题的笔记或文档章节（`标题\n\n正文`）。长于 `chunk_chars`（默认
2000）的章节会在行尾和句尾处切成不超过该长度的窗口，每个窗口重复前一个窗口最多
`chunk_overlap` 个字符，并带上 `标题 — 小节名`；第一个之后的窗口的章节编号形如
`§n.m~2`、`~3`，命中仍指向整个章节。（`max_chars` 仍会截断实际发送的内容。）把文本限制在
512 个 token 的模型需要更小的 `chunk_chars`；`siliconflow` 预设用 1200 个字符，约合 400
个英文 token 或 800 个中文 token。

**片段过滤。** 词法搜索已经能精确找到 id、数字和路径，`hybrid` 又把两者融合，所以嵌入这一路
只保留文字的含义，不为其余内容付费。`chunk_filter = true`（默认；`false` 则原样嵌入每个片段）时：

- *数值表格与数据转储。* Markdown 表格的一行，若至少 60% 的单元格是数字、单位、`±`、`%`、
  破折号、`n/a` 或空，就会被去掉；表头行（以及还有数据行时的 `---` 分隔行）和表格周围的文字
  保留，所以片段仍然说明这张表测的是什么。连续四行及以上、其中一半记号是数字或 `key=数字`
  的内容（粘贴的指标转储）也会被去掉；带数字的普通句子绝不会。被这样裁剪过、剩下的字母少于
  `min_chunk_chars` 的片段不会嵌入（未被裁剪的短笔记总会嵌入）。
- *运行（run）。* 每个运行只生成一个紧凑片段，而不是每个字段一个：`status`、不超过 400 个字符的
  `purpose`、`relation`、`result`、`analysis` 文字，以及描述性的元数据（`algorithm: ppo`、
  `env: ToyReach-v1`、`seed: 3`、`tags`、`template`、`notes` 等）。元数据的键名若表示路径、文件、
  日志、命令、url、主机、容器、镜像、pid、ip、端口、commit、哈希、摘要或时间（如 `started_at`），
  或值是 URL、路径、命令、哈希、时间戳、IP 地址、`名字-<十六进制>` 形式的作业或容器名、超过
  120 个字符的嵌套 JSON、超过 48 个字符的单个记号，就会被去掉。超过 400 个字符的人工撰写字段
  （或元数据值）保留自己的片段，章节号也是它自己的，命中仍指向该运行。

片段文本变了，所以开启或关闭过滤后的第一次构建会重新嵌入被改动的片段，其余按哈希复用。
`index semantic build --dry-run` 在发送任何内容之前就能显示效果（见下）。

`index semantic build` 读取 vault 笔记和跨存储搜索索引，对每个片段计算哈希，只为新增或
变化的片段调用嵌入器；其余复用，消失的删除。提供方、模型或维度变了，或加了 `--force`，
就全部重新嵌入。失败的构建什么也不写。`--dry-run` 输出 `{total, toEmbed, reused, toPrune,
estimatedChars, provider, model, byNamespace, filtered}`：`byNamespace` 把每个命名空间映射到
`{chunks, chars, toEmbed, estimatedChars, filteredChunks, filteredChars}`（语料里有什么、将发送什么、
过滤器从中去掉了什么），`filtered` 是合计的 `{enabled, chunks, chars}`；文本输出按命名空间列出
同样的内容。实际运行输出 `{built, provider, model, dimensions,
embedded, reused, pruned, total, path}`。向量（单位长度 float32）存放在数据目录里
`xsearch.sqlite` 旁边的 `semantic.sqlite`：可重建的缓存，在项目状态之外，也不进备份。
`index semantic stats` 报告 `enabled`、`provider`、`model`、`baseUrl`、`hasApiKey`、
`apiKeySource`、各命名空间的片段数、`dimensions`、`builtAt`、`compatible`、`stale` 和
`vectorBackend`（当前使用哪种排序；人类可读输出里有一行 `backend:`）。实际运行还会输出 `ann`。

### 大型索引：先精确，再用 ANN 文件

一次查询就是与每个向量做点积。精确路径对每个索引文件只读取一次向量并留在内存里（Web UI
这样的长驻进程只付一次代价；每次 CLI 调用都要付一次）：有 numpy 时是一次矩阵乘法，没有则是
纯 Python 循环。在 4 核笔记本上（合成的聚类向量），10 万个 1024 维向量的精确搜索约 7 ms，
30 万个约 22 ms，但读取 30 万 x 1024 的向量要 3 秒和 1.2 GB 内存，之后才能回答第一次查询。

片段数达到 `ann_min_chunks`（默认 20000）后，`build` 还会用
[usearch](https://github.com/unum-cloud/usearch)（`pip install 'expnote[semantic-ann]'`）在
`semantic.sqlite` 旁写出 float16 的 HNSW 图 `semantic.<构建号>.ann`。它通过内存映射打开，
新进程几毫秒就能回答，内存只有一半（30 万 x 1024：打开 17 ms，每次查询 0.36 ms，recall@10
为 0.98 至 0.997）。`build` 只用变化的片段更新它（变化超过四分之一则整体重写），并在新的
`semantic.sqlite` 替换旧文件之前写好它，属于别的构建的图会被忽略；图构建失败只是警告
（`ANN_BUILD_FAILED`），由精确路径继续回答。它和 `semantic.sqlite` 一样是可重建的缓存：
`clear` 会删除它，备份从不包含它，缺失或损坏时下一次 `build` 会重建。限定在某个命名空间、
而该命名空间在最近邻中很少出现时，会在该命名空间内做精确排序。`ann = "off"` 保持精确路径；
没有 usearch 或 numpy 时一切照常，`stats` 会说明当前由哪个后端回答。

### 衡量检索质量

`index semantic eval --queries queries.jsonl` 对每条查询分别用词法、语义、混合三种模式运行
（`--modes` 可缩小范围；语义模式需要已构建的索引），并按模式输出 recall@k、MRR 与 hit@k
（`--k`，默认 10；`--details` 会加上每条查询中各期望项的名次）。文件每行是
`{"query": "...", "expected": ["RUL-0001", "note:Alpha Note"]}`；期望项按 `ref`、`ns:ref`
或 vault 路径匹配命中。输出是确定性的（`--json`），不写入任何东西，语义模式对每条查询只嵌入
一次（有缓存）。

`search --mode` 决定参与的检索腿：

| 模式 | 行为 |
|---|---|
| `lexical` | 只做 trigram 搜索；绝不读取 `semantic.toml`，也不调用嵌入器 |
| `semantic` | 只用语义腿；未开启、未构建或提供方失败都是 `SEMANTIC_UNAVAILABLE`（退出码 `6`，附补救办法） |
| `hybrid` | 词法腿与语义腿用倒数排名融合（`k = 60`）合并；语义搜索不可用时发出 `SEMANTIC_UNAVAILABLE` 警告并返回词法结果（退出码 `0`） |
| `auto`（默认） | 语义搜索已开启、且已按当前提供方与模型构建时用 `hybrid`，否则静默用 `lexical`；查询时提供方失败只是警告，`semantic.toml` 损坏是 `CONFIG_INVALID` 警告 |

`semantic`、`hybrid`（以及用到语义搜索的 `auto`）默认搜索所有存储，可用 `--scope` 缩小。
`--scope`、`--ns`、`--kind`、`--status`、`--workspace`、`--decision-scope` 与 vault 过滤选项
对语义命中和词法命中完全一样地生效，所有命中的字段也相同（`score`，以及列出 `vault`、
`xsearch`、`semantic` 的 `legs`）。`--images` 与 `--all-vault` 仍只做词法搜索。结果的
`data.mode` 是实际运行的模式（`lexical`、`semantic` 或 `hybrid`）。

`check` 只读地读取库的快照，从不迁移它。

### Landmarks 导出（单向）

| 命令 | 用途 |
|---|---|
| `expnote export landmarks --dest DIR [--project --pin ID --unpin ID --include-evidence --include-superseded --exported-at ISO --force --apply --json]` | 把项目的 landmarks 写成纯 Markdown（默认预览，退出码 `4`） |

`export landmarks` 只渲染、从不回读：SQLite 仍是事实来源。默认导出状态为
`approved`、`running`、`read-out`、`confirmed` 或 `closed` 的 PLAN、已确认的
RES、已落定的 `Methodology/METHODOLOGY.md`（生效的 Ruling、已决定的 Decision、
已回答的 Question、已同意的工作约定与术语、已记录的 Finding 和已批准的
Blueprint；不含草稿、提议、未回答的 Question 与 Risk）、已固定的 Analysis 文档与
Runs DOC，以及 `INDEX.md`。`--include-evidence` 加入 EV 笔记；
`--include-superseded` 加入草稿、被取代与已归档的 PLAN 以及全部 RES。

```text
<dest>/INDEX.md
<dest>/Plans/<ID>.md   Results/<ID>.md   Evidence/<ID>.md
<dest>/Methodology/METHODOLOGY.md
<dest>/Analysis/<ID>.md
<dest>/_assets/<sha12>-<name>
<dest>/.expnote-export/MANIFEST.json
```

- `--pin ID` / `--unpin ID`（可重复）把固定的 Analysis 文档与 Runs DOC id（id 重复时写
  `<workspace>:<id>`）存入项目库；只有 `--apply` 才会改动，预览显示生效的集合。
- 每个笔记带 `aliases`、`expnote_ns`、`expnote_ref`、`exported_at` 前置信息、相对
  Markdown 链接和所嵌入的图（只复制一份，按内容寻址放在 `_assets/`），且不含任何
  `localhost` URL。状态相同且 `--exported-at` 相同时，写出的字节完全相同。
- `MANIFEST.json` 记录 `projectId`、`exportedAt`，以及每个文件的 `rel`、`sha256`、
  `sourceNs`、`sourceRef` 与 `title`，可直接用于 Notion 导入；`--json` 结果带有同样的
  清单和每个文件的动作（`create`、`update`、`unchanged`、`diverged`）。
- 目标处的文件若在上次导出后被编辑过，会跳过并给出 `EXPORT_DIVERGED` 警告（列出路径），
  除非加 `--force`；expnote 没写过的文件绝不触碰或删除。
- `--dest` 可以是 Obsidian vault 里的专用子文件夹。若它是、包含或位于项目文件夹或图片
  文件夹内，或是 expnote 的 config / data 主目录、用户主目录、符号链接或文件，则拒绝
  （`EXPORT_DEST_REFUSED`，退出码 `2`）；其下任何符号链接也被拒绝
  （`EXPORT_PATH_UNSAFE`，退出码 `5`）。
- `--apply` 允许代理使用：它持有锁（`.expnote-export/.export.lock`），逐个原子写文件，
  并在 `events.jsonl` 记录 `export.landmarks` 事件。读取从不迁移或恢复库
  （有待恢复的提交时返回 `STORE_RECOVERY_PENDING`）。

### WebDAV 备份与机器切换

| 命令 | 用途 |
|---|---|
| `expnote backup remote set URL [--username U --prefix P --allow-insecure-http --timeout N --json]` | 把远端写入 `backup.toml`（权限 `0600`，绝不存密码） |
| `expnote backup remote show\|test [--json]` | 显示远端及密码来源；测试登录、读与写 |
| `expnote backup doctor\|status\|list [--json]` | 探测服务器；比较本机与远端；列出快照 |
| `expnote backup push [--no-assets --force --apply --json]` | 把本机状态发布为下一个修订（默认预览，退出码 `4`） |
| `expnote backup pull [--rev N --force --apply --json]` | 在本机还原某个修订（默认预览，退出码 `4`） |
| `expnote backup prune [--keep N --apply --json]` | 删除更旧的快照和无引用的图；默认保留 3 份，可在设置页修改（默认预览，退出码 `4`） |

同一时间只有一台机器在工作：做完 **push**，下一台机器 **pull**。远端
`manifest.json` 带一个用 `If-Match` 写入的修订号；本机最后同步的修订与远端不一致时
会被拒绝（`SYNC_REMOTE_CHANGED`，退出码 `5`）。只用 `https://` 地址：`http://` 除非
用 `--allow-insecure-http` 明确同意，否则一律拒绝（凭据将以明文传输，仅用于回环测试
服务器或可信局域网）。从不跟随重定向。

密码从不写入输出、日志、审计或备份包。它依次取自 `EXPNOTE_WEBDAV_PASSWORD`、
配置目录的 `webdav.key`（权限 `0600`，只由*设置 > 备份*写入，只用于对应的主机和账号）、
`~/.netrc`、可选的 `keyring` 包（服务 `expnote-webdav`，用户 `USER@host`）；
`backup remote show` 只说明来源（`env`、`file`、`netrc`、`keyring`、`none`）。`backup.toml`
只含 URL、用户名、前缀、`device_id`、超时和自动上传设置；文件损坏是 `CONFIG_INVALID`，绝不当作空配置。

使用坚果云时，先在网页的“账户信息 → 安全选项 → 第三方应用管理”里生成一个应用密码，
再建一个文件夹，用它的名字作前缀。账号和应用密码写在 `~/.netrc`（权限 `0600`）里，
这样它们不会出现在任何命令行中：

```text
machine dav.jianguoyun.com
login 账号
password 应用密码
```

```bash
expnote backup remote set https://dav.jianguoyun.com/dav/ --prefix expnote --timeout 300
expnote backup doctor
```

`push`、`pull`、`prune` 的 `--apply` 是用户的动作：只在交互终端里、并把对应词
（`push`、`pull`、`prune`）输回去才会执行，否则 `USER_ONLY`（退出码 `5`）。agent
只运行预演和只读命令。

运行中的 `expnote web` 可以自动上传，默认每天一次：由用户在*设置 > 备份*里开启，只对当时的
远端和账号有效（用 `backup remote set` 换成别的会将其关闭）。它等于不带 `--force` 的
`push`，没有改动时跳过，并且从不 `pull`。最近一次的结果在数据目录的 `backup-auto.json`。
无论手动还是自动，每次 `push` 之后都会删除最近 3 份（设置页的“保留快照数”）以外的快照；
删除失败时上传仍然有效，`PRUNE_FAILED` 会说明原因。

快照是严格白名单：每个项目的 `annotations.sqlite`、`decisions.sqlite`、
`todos.sqlite`（均为写锁下取得的一致 `Connection.backup()` 副本，已做完整性检查，
回滚日志模式）、`events.jsonl`、`profile.md`、`revisions/*.md`、`image-index.json` 和 `asset-index.json`；
每个关联工作区的 `expnote.sqlite`、旁路 `annotations.sqlite`、`config.toml` 与
`doc-assets/**`；项目放在状态目录里的文档（`ops/`、`templates/` 及
`template-sources.toml`、`proposals/`、`protocols/`、`evidence/`、`results/`、
`discussions/`，以及 profile 指定的文件夹），列在 `material-index.json` 中；以及可移植的 `projects-manifest.json`（不含主机路径）、
`document-capabilities.toml` 和全局 `events.jsonl`。图（`images/`）、页面附件（`revisions/assets/`）和这些文档按 SHA-256 只存一份，
所有修订共用；`--no-assets` 则不含它们，而 `pull` 会保留本机已有、
快照里没有的附件和文档。状态目录里的其他内容会在 `STATE_NOT_INCLUDED` 警告中列出。
备份不加密：管理服务器的人可以读到内容。绝不包含：派生索引、`*.bak`、
`*.pre-*.sqlite`、journal、`migration/`、`backups/`、`spill/`、`template-backups/`、`-wal`/`-shm`、
锁、`web-servers.json`、缓存、`backup-state.json`、`backup.toml`、
`external-roots.json`、`run-media.json` 与 `projects.toml`。

这些文件装在约 32 MB 一个的包里传输（`packs/<sha>.tar.gz`），因为不少服务限制调用次数
（坚果云免费账号每 30 分钟 600 次请求）。`manifest.json` 记录每个包里有什么，所以一次 push
只需列一次目录，并且只发送新内容；中途断开的 push 不会重发已传完的包。只要还有保留的快照
用到包里的任何一个文件，整个包就会留下，因此 `prune` 之后可能仍留有已无人使用的文件。
打包功能出现之前写成的远端，在 `blobs/` 下每个内容一个文件，仍然可以读取。服务器表示调用过于频繁时，
命令以 `WEBDAV_BUSY` 停止：等一会儿再运行即可。

`pull` 在改动任何东西之前会拒绝：有 Web 服务器（后台，或任何前台 `expnote web`，
它持有 `<data home>/.expnote-web.lock` 的共享锁）、写入者持锁或持有写事务
（`SYNC_SERVER_RUNNING`，`--force` 不能越过）、持有全部锁后再次检查时本机仍有从未
push 的改动（`SYNC_LOCAL_DIRTY`，可用 `--force`）、恢复目标本身是或位于符号链接之后
（`BACKUP_PATH_UNSAFE`）、
包或图的 SHA-256、任一 SQLite 完整性或外键检查失败，或有成员是链接、绝对路径、`..`
路径、不在白名单内（`BACKUP_CORRUPT`），或有库比当前 expnote 更新
（`BACKUP_SCHEMA_TOO_NEW`）。被替换的文件（连同 `-wal`/`-shm`）以及包里已不存在的文件（已删除的图、库、
`doc-assets`、修订）先移入数据目录的 `backups/pre-pull-<UTC>-<id>/`；其中的
`swap-journal.json` 在改动任何东西之前写入，因此失败或中断的替换都会回滚（下一次
`pull --apply` 会恢复崩溃的那次）。未绑定到本机的 vault 项目会继续出现在之后的每次 `push`。过期的派生索引会被清除并重建。零 vault
（`managed`）项目会自动登记到 `projects.toml`；挂载在 vault 的项目会还原到数据目录，
并列在 `rebindRequired` 中，附上 `expnote project register ...`（若已登记则是
`expnote project rebind ID --vault-root PATH`）命令，其图暂存在 `images-restored/`。
已脱离 vault 的项目，其文件与图一起备份，并会自动登记（快照用 `--no-assets` 生成时给出
`CONTENT_MISSING`）。放在 expnote 之外的讨论文件夹（`methodology root`）不在备份里：
没有它页面照常可用，`DISCUSS_ROOT_UNSET` 警告会给出设置它的命令。
数据目录里的 `backup-state.json` 记录最后同步的修订与指纹，从不进入备份。

(zh-cli-layer-6)=

## 第六层 —— 迁移、布局、存储与打包

```bash
expnote project init --project-dir PATH --images-dir PATH [--id ID] [--vault-root PATH] [--name NAME] --apply
expnote project init NAME [--id ID] --apply
expnote project carrier [--project ID] --to sqlite [--kind plan,ev,res,analysis] [--retire-files] [--expected-plan-hash HASH] [--apply]
expnote project carrier [--project ID] --restore [--backup PATH] --apply
expnote project ids ID [--compact-from DOC-nnnn] [--expected-plan-hash HASH] [--apply]
expnote project detach ID [--undo] [--allow-case-mismatch] [--expected-plan-hash HASH] [--apply]
expnote project verify-vault ID --from FOLDER [--any-folder]
expnote project register|list|show|use|rebind
expnote project migrate-layout|restore-layout|results-in-vault|storage|restore-storage
expnote migrate backup|profile|plan|apply --step N|verify|cleanup
expnote workspace pack ARCHIVE_PATH
expnote workspace unpack ARCHIVE_PATH [--replace] [--no-obsidian]
```

`project init` 把一个普通本地 Markdown 研究文件夹绑定为项目（不加 `--apply` 时是
试运行；Obsidian 可选，不需要 `.obsidian/` 目录）。`--vault-root PATH` 是可选的：
它的默认值是最近的带 `.obsidian/` 的祖先目录（如果存在），否则就是 `--project-dir`
本身。`migrate` 是
一次性的 vault 迁移：`backup`、`profile`、`plan`、`apply --step 1..10`、`verify`、
`cleanup`。`workspace pack` / `unpack` 把运行登记的工作区目录搬到另一台设备，并改写
本机路径配置。

(zh-attachments)=

### 附件

```bash
expnote attach add PAGE FILE... [--name NAME] [--role figure|script|data|other] [--agent MODEL] [--apply]
expnote attach list PAGE [--all] [--json]
expnote attach export PAGE [--name NAME] --to DIR
expnote attach remove PAGE NAME [--agent MODEL] [--apply]
expnote attach adopt ID [--expected-plan-hash HASH] [--apply]
expnote attach verify ID [--json]
```

页面的文件由 expnote 自己保存：页面里的图片，以及你添加的脚本或数据文件。`PAGE` 是方法论
文档或其 supplement，或者 expnote 保存的 plan、执行计划、evidence、result、analysis 页面
（以文件保存的页面没有附件：`ATTACHMENT_PAGE`）。单个文件最大 50 MB。

发布时自动登记图片：`ev publish`、`res publish`、`methodology doc new|publish`、supplement
和 `methodology doc edit --from` 会登记正文嵌入的每一张能找到的图片，查找位置是正文文件
旁边、项目的图片文件夹和索引。结果列在 `data.attachments`；找不到的图片会报告出来，但不
阻止发布。脚本和数据文件用 `attach add` 添加。Web UI 的页面上有“附件”列表。

发布时，只有放在正文文件旁边的文件，或用 `attach add` 指明的文件，才会替换页面已有的附件。
只在图片文件夹或 vault 里找到的、内容不同的文件不会替换任何东西：警告 `ATTACHMENT_KEPT`
会写出两个 SHA-256。同名且内容相同的文件算作一个文件；内容不同、正文又没有指明是哪一个时，
登记最先找到的（路径最短的），警告 `ATTACHMENT_AMBIGUOUS` 列出每个路径及其 SHA-256；如果
发布时必须在项目的图片之间选择，则停止（`IMAGE_AMBIGUOUS`）。页面的旧版本仍显示它发布时用的文件，`attach remove` 也保留这些字节。

一处嵌入显示的是为它的路径登记的附件；`b/x.png` 不会显示为 `a/x.png` 登记的文件。一个页面
有同名但内容不同的文件时，第二个以路径为名（`a/x.png`），结果列在 `data.nameCollisions`。

`add` 和 `remove` 不带 `--apply` 时是试运行（退出码 4）。`export` 不会覆盖
内容不同的文件（`TARGET_EXISTS`）。

在 Web UI 和导出里，嵌入的图片按以下顺序查找：

1. 所显示版本的页面附件；
2. evidence 登记或 result 提交时留下的图片；
3. 项目图片文件夹或 vault 里的文件。有内容不同的同名文件时显示第一个，图片的悬停
   提示列出每个路径及其 SHA-256。

已登记的修订，以及登记过的旧版本，先用登记时留下的图片，因为审阅的就是它。第 1、2 项存储的
字节缺失或损坏时，页面显示“附件损坏”标记，不会换成别的文件。

`attach adopt` 为在有附件功能之前发布的页面登记图片，以及页面链接到的本地文件。它按页面
渲染器的方式读取每个页面的每个版本，也读取冻结和提交过的修订以及计划的决策（这些文件归到所属
页面，带 `place`）。试运行（退出码 4）不写任何东西。执行前请先看 `data.summary` 的这些字段，
再看对应的列表：

| 字段 | 含义 |
|---|---|
| `unresolved`、`unresolvedInCurrentText` | **不会**保存的图片，带 `text`、`reason`（`no file`、`remote`、`ambiguous name`、`over the limit`、`removed`、`not a local file`）和 `versions`；`ambiguous name` 列出每个内容不同的文件的路径和 SHA-256 |
| `outsidePages`、`outsidePagesNotFound` | 不属于任何已保存页面的文本里的图片（引用的来源、批注、记录、TODO、没有归属的修订）：只列出 `location`，不登记 |
| `filePages` | 以文件保存、没有附件的页面 |
| `unread` | 无法读取的文本（`unreadTexts`、`unreadVersions`） |
| `maybeNotOriginal` | 旧版本用了今天的文件，或文件与记录的不同；`maybeNotOriginalVersions` 给出版本 |
| `nameCollisions` | 同一页面上代表不同文件的文件名 |
| `linkedFiles`、`linkedFilesNotFound` | 页面链接的本地文件（找到的登记为 `data`、`script` 或 `other`），以及只列出的远程文件 |
| `attach`、`files`、`bytes`、`alreadyAttached` | 将登记的和已登记的 |

`--apply --expected-plan-hash HASH` 先复制一份库（`annotations.sqlite.attach-<hash>.bak`）
再执行。页面正文、收据和原文件都不变，再次运行没有可做的事。

`attach verify` 重新计算附件（包括已替换或移除的）和已登记图片所需的每个存储文件的哈希，列出
`missing` 和 `corrupt` 的文件及其使用者；只要有一个就以 1 退出。`expnote backup push` 对同样
的文件给出警告（`ATTACHMENT_BYTES_MISSING`），因为快照里无法包含它们。

(zh-document-ids)=

(zh-cli-leave-vault)=

### 脱离 vault

`project detach ID` 把项目的文件从 Obsidian vault 移到 expnote 自己的存储
（`<data home>/research/content/<id>/`）。它要求项目是 `split` 布局，且页面保存在 SQLite。
vault 只被读取；id、键、收据和工作流状态都不变。

1. 让每个页面保存自己的图：`expnote attach adopt ID`（建议，不是必需）。
2. 停止 Web 服务并做一次备份。
3. 运行 `expnote project detach ID`，阅读 `data.summary`：要复制的文件；页面或记录用到的、
   位于项目文件夹之外的文件（`outsideFiles`，连同外部笔记嵌入的内容一起复制）；这些笔记里
   不会复制的链接；本来就没有目标的引用（`unresolved`）；符号链接和特殊文件（`notCopied`）；
   有多少 vault 笔记不再进入索引；登记项和存储里的绝对路径在前后的值；提到旧文件夹但保持
   不变的其他位置；`notes`；`blockers`。`caseMismatch` 列出名称与磁盘写法不同的已存路径
   （例如存的是 `Fig.png`，磁盘上是 `fig.png`）：副本里会找不到它们，所以应用被阻断；加上
   `--allow-case-mismatch` 后，文件会以两个名称各复制一份。
4. 用它给出的哈希执行 `--apply`。每个副本先通过 SHA-256 校验，项目才绑定过去。Web 服务运行时
   拒绝应用。中断之后，下一次试运行会显示 `resuming`，它的 `--apply` 完成剩下的步骤。
5. 运行 `expnote check`、`expnote doctor` 和 `expnote attach verify ID`，启动 Web 服务并打开几个页面。
6. 运行 `expnote project verify-vault ID --from <旧的项目文件夹>`。它对那里的每个文件和
   expnote 存储中同一路径的文件计算哈希，结果是 `held`、`differs` 或 `missing`；只有全部
   `held` 时退出码才是 0。空文件夹不列出。没有文件的
   文件夹、以及不在旧 vault 项目文件夹之内的文件夹会被拒绝；要比较别的文件夹（例如一份副本），
   用 `--any-folder`。退出码为 0 之后才能删除，而且只删除验证过的那个
   文件夹。

旧文件夹还在时，`project detach ID --undo`（先试运行，再用它的哈希 `--apply`）让项目重新绑定
旧文件夹。它不复制任何文件：`differentInVault` 列出旧文件夹缺少的文件（先把它们复制过去，
否则被阻断）和内容不同的文件。在 `detach` 之前做的 carrier 迁移备份，只有 `--undo` 之后才能恢复。文件夹
删除之后，需要先从你自己的副本恢复它，否则就保持脱离状态。以后写在 vault 里的笔记不属于这个
项目；要引用它，用带 `vaultRoot` 的 `obsidian` 来源。

从备份恢复的存储（`detach` 之前的备份，或另一台机器的备份）仍使用当时的路径；`backup pull` 会给出
`DETACH_REPAIR_NEEDED`，再运行 `project detach ID` 即可查看并修复。备份里有已脱离的项目之后，
旧版 expnote 会拒绝这个远端（`BACKUP_SCHEMA_TOO_NEW`）。

### 文档 id

| 页面 | id |
|---|---|
| 方法论主文档 | `DOC-nnnn` |
| 主文档的补充材料 | `<主文档>/S<nn>`（存储为 `<主文档>-S<nn>`） |
| 计划、执行、结果 | frontmatter 里的 id：`PLAN-001`、`PLAN-001-S1`、`RES-PLAN-001` |
| evidence 页面及其附录 | `EV-<plan id>-<n>`、`EV-<plan id>-<n>-A`（之后是 `-A2`……） |
| 没有计划的 evidence | `EV-nnnn` |
| 分析及其它项目页面 | `AN-nnnn` |
| 批注过的 Runs 文档 | `RDOC-nnnn` |

旧版本给每个页面都分配 `DOC-` 编号。`project ids` 在一个项目里替换这些编号。试运行
（退出码 4）不做任何改动。它先给出摘要（`data.summary`）：每类页面改名的数量、移动的
方法论文档、每个现在或以后会被另一个文档占用的 id（原来指什么、之后指什么、哪些文本提到
它），以及阻断项和问题的数量。应用之前先读这一段。随后列出每个旧 id 和新 id、冲突或不能
直接使用的 id、计数器的前后值、提到旧 id 的文本以及 `planHash`。
`--apply --expected-plan-hash HASH` 先复制存储（`annotations.sqlite.ids-<hash>.bak`），
再在一个事务里完成替换；只要有引用会丢失就回滚。

文本不会改写。查找范围是已注册文档的当前文本，以及批注、记录、决定和 TODO。没有查找的
内容由试运行列出（`data.notScanned`）：页面的旧版本、历史记录、工作流状态和收据、未注册的
Markdown 文件、运行记录和 Runs 文档。

不给下限时，方法论文档的编号不变。`--compact-from DOC-0108`（或 `108`）把编号大于该下限
的方法论文档依次前移，填入下限及其后的空闲编号。编号不大于下限的文档不移动，下限以下的
空闲编号保持空缺。如果某个方法论文档正好占用下限编号，它保留该编号，从下一个编号开始填。
无论是否给出下限，下一个新文档都使用最大方法论文档编号加一。`doc supplement-move` 保留的
编号不会再给任何文档。

只要没有别的文档占用同一个编号，旧 id 在命令、链接、批注地址和页面地址里仍然有效；占用
该编号的文档始终优先。landmark 固定项会跟随它的文档。
收据、工作流状态、事件和页面的旧版本保留写入时的 id。要撤销，先停止 Web 服务，再用
这份副本替换 `annotations.sqlite`（并删除它的 `-wal` 和 `-shm` 文件）。

文档开关。哪些文档可以在 Web UI 里批注、哪些可以编辑，由用户设置：对 `plan`、
`evidence`、`result`、`analysis` 和 `runs_doc` 各有 `annotate` 与 `edit` 两个开关
（方法论文档不可开关）。内置默认允许全部批注，允许编辑 `plan`、`result`、`analysis`
和 `runs_doc`；各层按由近到远覆盖：项目（`annotations.sqlite` 的 meta），再是用户的全局
文件（配置目录下的 `document-capabilities.toml`）。已锁定的文档无论开关如何都保持锁定：
已过 `draft` 的计划或结果、`frozen` 文档、历史版本、保存在文件中的文档、关联（只读）工作区。

```bash
expnote project doc-caps show [--project ID] [--json]
expnote project doc-caps set --kind KIND [--annotate on|off|inherit] [--edit on|off|inherit] [--scope project|global] [--project ID] [--apply]
```

`show` 列出每类文档的取值、来自哪一层以及锁定情况。`set` 在 `--apply` 之前是试运行
（退出码 4），应用是用户本人的操作：需要交互式终端并回敲文档类型；脚本或 agent 调用
会得到 `USER_ONLY`（退出码 5）。每次修改都写入 `events.jsonl`。Web UI 的“设置 > 项目 > 文档”（本项目）和“设置 > 个人 > 默认设置”（所有项目）
有同样的开关，通过 `PUT /api/research/document-capabilities` 和
`PUT /api/research/projects/{project}/document-capabilities` 写入。

项目采用方法论新模式之后，计划、证据、结果和分析文档上的批注依然可用：它们不会进入
任何轮次、批、ruling、decision、settle 或导出，只出现在 `inbox`（`documentAnnotations`）
和 `doc inbox` 中。Runs 文档上的批注保存在该工作区自己的 `annotations.sqlite`，不会改动
`expnote.sqlite`。

外部来源根目录与 `file` / `uri` 来源。`file` 来源引用某个*外部根目录*下的文件：该目录由
用户登记在配置目录的 `external-roots.json` 中（与 `run-media.json` 是两个文件）。`uri`
来源引用一个链接，从不联网获取。

```bash
expnote project mount list [--json]
expnote project mount add ROOT_ID PATH [--label TEXT] [--apply] [--json]
expnote project mount remove ROOT_ID [--apply] [--json]
```

`list` 只读，agent 可用。`add` 和 `remove` 是用户本人的操作：在 `--apply` 之前是试运行
（退出码 4），应用需要交互式终端并回敲根目录 id；脚本或 agent 调用会得到 `USER_ONLY`
（退出码 5）。每次修改都写入 `events.jsonl`。根目录 id 形如
`[A-Za-z0-9][A-Za-z0-9._-]{0,63}`。目录必须存在、路径至少两级、不能是符号链接，也不能是
主目录（或其上级），不能位于 expnote 配置或数据目录之内或包含它们。`external-roots.json`
不存在时视为空；损坏时报 `CONFIG_INVALID`（退出码 6），且绝不会被改写。

登记来源用 `--file <root-id>:<relpath>`（相对路径必须留在根目录内：不允许 `..`、绝对路径、
NUL 字节，路径上也不能有符号链接；登记时记录文件的 sha256），或用 `--uri URI`（只允许
`https`、`http`、`notion`、`obsidian`、`zotero` 协议；必须给 `--title`；从不联网获取，
因此状态始终是 `unchecked`），可附 `--title`、`--note`、`--location`，uri 还可附
`--provider`。`finding add` 也有 `--file` 选项。`source check REF`（以及 `check`）把文件
与现场字节比较：`ok`、`changed`，或 `missing`（文件或其根目录已不在，或路径现在经过了符号
链接）。Web UI 在来源查看器中打开 `file` 来源（最大 2 MiB 的 UTF-8 文本；超过返回
`SOURCE_FILE_TOO_LARGE`，HTTP 413；二进制为 `SOURCE_NOT_TEXT`），`uri` 来源只对允许的
协议生成链接，并带 `rel="noopener noreferrer"`。已有的 `markdown` 与 `obsidian` 来源照常
可用。

`project init NAME`（不带 `--project-dir`）创建一个不依赖 vault 的独立项目：它的
计划、证据、结果和分析文档都存放在 `annotations.sqlite`（SQLite 载体）里，不会是 vault
中的文件。expnote 状态目录下只有内部状态文件：`profile.md`、工作流的修订快照
（`revisions/`）和暂存的发布提案（`proposals/`）。`project carrier --to sqlite` 把一个
vault 项目的总览文档搬进这个库：试运行（退出码 4）打印计划和它的 `planHash`；
`--apply` 是用户自己的操作（交互终端并输入项目 id），保留文档 id、版本和批注，把库、
注册表和源文件备份到项目的 `backups/` 下，并让原文件留在原处，直到执行
`--retire-files --apply`。`--restore --apply` 用备份撤销这次迁移：改动前会先校验备份的
清单、各库校验和与注册表副本；原文件以复制方式放回（归档在还原完成后才删除），所以被
中断的还原或退役可以再次运行。若库已不再承载备份里的文档（例如之后还原了更早的备份），
`--retire-files` 会拒绝。经 `project migrate-layout` 转换的项目可以迁移（完成的布局备份
不会阻止它）；布局或存储迁移被中断的项目则要先还原才能迁移。应用时计划会在写锁下
重新计算，所以 `--expected-plan-hash` 必须仍然匹配：试运行之后只要有笔记被编辑、
已登记文档出了新版本、存在未完成的日志、冲突副本或 `check` 出现 FAIL，应用就会被拒绝。
支持 vault 和 split 布局；split 项目的工作流状态（`decisions.sqlite`）、已存的修订
和各个根目录在迁移、退役与还原中都保持不变。`--restore` 把库和注册表恢复到备份时的
状态（当时不存在的库会再次被删除），之后保存在其中的工作会被丢弃。`--retire-files`
要求项目已迁移，可以续做被中断的退役，对已还原的备份会被拒绝。

混合载体策略：`--kind` 只迁移列出的类型。只要还有符合条件的类型留在 Markdown 里，
项目的载体就保持 `file`；已经搬走的文档立即从 SQLite 提供（也写入 SQLite），其余仍是
文件。之后对剩下的类型再执行一次 `project carrier --to sqlite` 即可完成迁移，并把载体
切换为 `sqlite`。独立项目的 `storage` 对证据和结果报告 `sqlite`，计划、证据、结果和
执行方案的工作流命令与 split 项目一致。

方法论库的存储与备份：

```bash
expnote methodology export-dir [--set DIR] [--clear] --apply
expnote methodology export [--dest DIR --exported-at TS] --apply
expnote methodology export --topic <round> --dest DIR [--include-annotations --include-revisions --force] --apply
expnote methodology restore-export DIR --apply
expnote methodology export-store --apply
expnote methodology restore-store [--from DIR|FILE] --apply
```

不带 `--topic` 的 `export` 写出完整导出包；`--topic` 配 `--dest` 是旧的轮次导出。
`export-store` 在 `annotations/` 下为每篇文档、每个 topic 和项目各写一个 JSONL
文件；它的 `--json` 数据是 `sha256`（对各文件哈希的摘要）、`files`（文件数）和
`dryRun`。`restore-store` 在自己的目录缺文件时以 `EXPORT_INCOMPLETE` 拒绝；带
`--replace` 时把会丢掉的文档列在 `droppedDocs` 里。`export-store` 与 `restore-store` 只携带旧的讨论表，恢复时给出
`WARN STORE_RESTORE_PARTIAL`；完整备份是导出包配 `restore-export`。见
{doc}`备份与恢复 <../guides/backup-and-restore>` 与
{doc}`升级与回滚 <../guides/upgrade-and-rollback>`。

(zh-cli-retired)=

## 采用新模式后退役的命令

在已采用新模式的项目上，旧的写命令、`respond` 键和页面端点分别以
`RETIRED_COMMAND`（退出码 `2`，`details {retired, useInstead}`）、
`USAGE_RETIRED_KEY`（退出码 `2`）和 `RETIRED_ENDPOINT`（HTTP `422`）拒绝执行。
读命令改为读取归档，并在 `data` 中加上 `"archived": true`。

| 退役命令 | 改用 |
|---|---|
| `decision add`、`ruling add` | `methodology decision new`、`methodology ruling propose` |
| `decision rule` | `methodology ruling propose` |
| `ruling supersede` | `methodology ruling propose --supersedes` |
| `ruling reword` | `methodology ruling amend` |
| 带 `DQ-` 编号的 `decision answer`、`decision reopen`、`decision withdraw` | 同一命令改用 `DSN-` 编号并给出用户的 `--quote`/`--choice` |
| `relay` | 用户原话随动作一起给出（`--quote`/`--choice`），或写在 `answers:` 中 |
| `ack` | `methodology inbox` |
| `review list`、`review delegate`、`review confirm`、`review flag` | 方法论页面；需要标记时用 `methodology decision flag` |
| `main create`、`main edit`、`main assign`、`main unassign`、`main reorder`、`main apply` | `methodology decisions`；主决策已归档 |
| `roadmap apply` | `methodology link`；roadmap 已归档 |

退役的 `respond` 键：`rulings`、`decisions`、`relayed`、`settle`、`ack`、`map`、
`roadmap`、`replies`、`questions`、`round.basis`、`glossary.basis`。退役的页面端点：
`map-comment`、`map-rule`、`decision-answer`、`ask-back`、`main-statement`、
`review-delegation`、`review-flag`、`confirm-all`、`confirmations`、`approve`、
`decide`、`comments-approval`、`handled`、`topic-handled`、`attribute`。回复没有退役：
批注的回复框和 `methodology reply` 都会写入它。

在已采用新模式的项目上，写操作命中归档行时返回 `ARCHIVED`（退出码 `5`），而不是
原始的 SQLite 错误；页面回复框或 `methodology reply` 回复归档批注也一样。
