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
| `expnote run update` / `refresh` / `rename` / `delete` | 修改运行；`rename` 会同时改写外键、正文中的字面编号和笔记 |
| `expnote relation add` / `delete` | 运行之间的关系 |
| `expnote artifact add` / `list` / `delete` | 运行附件；`add` 接受 `--kind`、`--note`、`--hash`（记录本地文件的 SHA-256 和大小，不复制文件）、`--sha256 HEX` 和 `--meta-json OBJECT` |
| `expnote artifact verify RUN_ID [--artifact-id ID]` | 只读：每个附件为 `ok`、`missing`、`changed`、`no-hash`、`remote` 或 `unsupported` |
| `expnote run-template list` / `show ID` / `validate [PATH]` | 只读：列出可解析的模板（内置、用户、项目）、显示一个解析后的模板，或检查所有文件或单个文件的加载问题（有错误时退出码 1） |
| `expnote rig add` / `revise` / `list` / `show` / `history` / `diff` / `delete` | 带版本的试验台（setup）记录；每个版本不可变；`run add` 和 `run update` 接受 `--rig ID[@REV]` |
| `expnote run-media roots` / `add-root PATH` / `remove-root PATH` | 用户级目录：Web UI 只能从这些目录（及工作区目录）提供已登记的图片、视频和 PDF；审计事件写入配置目录的 `events.jsonl` |
| `expnote doc add` / `show` / `list` / `update` / `link` / `unlink` / `delete` | 分析文档；正文可用 `{{ chart:<id> }}` 引用 `doc-assets/<doc_id>/charts.*` 下的 Web 专用图表 |
| `expnote collection add` / `list` / `show` / `update` / `delete`，`collection topic add` / `list` | 合集记录及其主题 |
| `expnote benchmark add` / `list` / `show` / `update` / `delete` / `link` / `unlink` / `matrix` | benchmark 矩阵 |
| `expnote benchmark task add` / `list` / `delete`，`benchmark algo add` / `list` / `delete` | benchmark 的两条轴 |
| `expnote markdown sync`，`markdown table add` / `remove` / `update` / `list` / `sections` / `add-topic` / `diff` / `sync` | 已有的 Markdown 投影；受管单元格只在 `##` 标题下 `expnote:collection-table` 标记内 |
| `expnote sync markdown` / `all` / `wandb-status` | 旧投影刷新与 W&B 状态刷新 |
| `expnote import rlgarden` | 通过 adapter 导入外部元数据 |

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
| `methodology inbox [--since N] [--full]` | 一轮工作开始时等待你处理的事项（精简形状）：用户尚未被回答的提问（`asks`）、开放的批注批指示（每批带 `request` 和结掉它的确切命令）、`uninstructed` 批注批、游标之后的用户回答、审阅项，以及用户的 Blueprint 评论（`blueprintComments`）；`--full` 给出每批与每个提问的完整字段 |
| `methodology decisions [--status --decided-by --doc --section --fields]` | Decision 的富卡片：状态、决定者、选定项、选项、迁移原话的效力、审阅标记、`willSupersede`、原话、来源、Finding、计划、raisedIn、dependsOn、supersedes、主题；`--doc`/`--section` 按引用的文档/章节筛选 |
| `methodology questions [--status --doc --section --fields]`、`risks [--status --fields]`、`agreements [--all --fields]` | 其余条目类别的富卡片（Finding 与来源、raisedIn、用户原话） |
| `revision <sha>` | 按哈希读取已发布版本的 `{sha, title, text, files}` |
| `template list`、`template show <kind>` | 模板目录（即 Web 界面的模板） |
| `note show <stem> [--include-body]` | 笔记的提纲、反向链接、历史、`sourceChanged` 与 `pendingPublication` |
| `methodology ruling list [--all]` | 生效中的 Ruling 及其待批文本 |
| `methodology glossary list [--topic --project-wide --all --format]` | 术语 |
| `methodology source list <id> [--all]` | 某个条目的来源及其最近一次检查状态 |
| `methodology batch-actions list [--all]` | 发布对话框的选项（按类别发布使用保留的 `category:read`、`category:dispatch`、`category:revise`、`category:note`，对话框从不列出它们） |
| `methodology reply <address> --body-file F [--status answered\|settled]` | 用 Markdown 与 LaTeX 回复一条已发布批注（只追加）；提问（`ask: true`，阅读时随手问的）默认记为 `answered` 并离开 `asks`；`--status settled` 同时把它结掉，`read` 批次的所有批注结掉后该批关闭 |
| `methodology show <id> [--version --lines --record]` | 任意条目；采用新模式后旧编号和 `DOC-` 编号也能打开；文档的条目视图增加 `records`（在章节处引用它的 Decision/Question），主题/文档/批注增加 `raised`，批注增加 `replies` |
| `methodology trace <DSN> [--depth N]` | Decision 的原话、来源、支持与反对的 Finding、检验它的计划、依赖它的条目 |
| `methodology map [--topic --since-round --format json\|mermaid --with-sources --all]` | 由有效链接生成的思维导图；带 `--topic`/`--since-round` 时为归档的主题地图 |
| `methodology check [--apply]` | 结构与来源检查，出现 `FAIL` 时退出码 `1` |

### Ruling

```bash
# agent 只能提议；只有用户批准该确切文本后才生效
expnote methodology ruling propose --set subject --title "…" --text-file ruling.md --topic <topic> --apply --agent <model>
expnote methodology ruling amend RUL-0001 --text-file ruling.md --reason "…" --apply --agent <model>
expnote methodology ruling retire RUL-0001 --reason "…" --apply --agent <model>
expnote methodology ruling withdraw RUL-0001 --apply --agent <model>
# 用户的动作
expnote methodology ruling approve RUL-0001 --text-id 2 --quote "<用户原话>" --apply --agent <model>
expnote methodology ruling reject RUL-0001 --text-id 2 --quote "<用户原话>" --apply --agent <model>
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
# 用户的动作
expnote methodology decision answer DSN-0001 --option b --quote "<用户原话>" --apply --agent <model>
expnote methodology decision reopen DSN-0001 --quote "<用户原话>" --apply --agent <model>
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
expnote methodology question drop QST-0001 --quote "<用户原话>" --apply --agent <model>

expnote methodology finding add --plan PLAN-1 --statement "…" --grade toy --source '{"kind": "markdown", "target": "/abs/note.md"}' --supports DSN-0001 --apply --agent <model>
expnote methodology finding no-consequence FND-0001 --reason "…" --apply --agent <model>
expnote methodology finding retract FND-0001 --reason "…" --superseded-by FND-0002 --apply --agent <model>

expnote methodology risk add --statement "…" --fallback "…" --depends-on DSN-0001 --apply --agent <model>
expnote methodology risk set RSK-0001 --status open --note "…" --apply --agent <model>

expnote methodology source add FND-0001 --kind document --target DOC-0001 --version 2 --apply --agent <model>
expnote methodology source refresh 1 --apply --agent <model>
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
expnote methodology agreement add --text "…" --quote "<用户原话>" --apply --agent <model>
expnote methodology agreement approve WA-0001 --expected-text "…" --quote "<用户原话>" --apply --agent <model>
expnote methodology agreement retire WA-0001 --quote "<用户原话>" --apply --agent <model>
expnote methodology glossary agree TERM-0001 --expected-version 1 --quote "<用户原话>" --apply --agent <model>
expnote methodology glossary retire TERM-0001 --quote "<用户原话>" --apply --agent <model>
```

提议不生效；只有用户的同意才生效。停用一条提议中的术语等于拒绝它。

### 文档

文档正文保存在库中：`methodology doc new` / `doc publish` / `publish` 把正文存进
`annotations.sqlite`（`doc_texts`），不会在磁盘上创建 Markdown 文档文件。SQLite
存储、审计日志 `events.jsonl` 以及 `ops/annotations.jsonl` 这类派生备份会照常
更新；可读的 Markdown 文件只在明确运行 `doc export`、`methodology export` 或仅限
用户执行的 `promote` 时才会被写出。

```bash
expnote methodology doc new --from draft.md --kind report --slug warmup --title "…" --topic <topic> --apply --agent <model>
expnote methodology doc publish DOC-0001 --from draft-v2.md --note "…" --apply --agent <model>
expnote methodology doc show DOC-0001 [--version 2 --lines]
expnote methodology doc show DOC-0001 --annotations [--all-versions] --json
expnote methodology doc versions DOC-0001
expnote methodology doc diff DOC-0001 --from 1 --to 2
expnote methodology doc export DOC-0001 --dest /abs/path/out.md --apply --agent <model>
expnote methodology doc import-comments DOC-0001 --from commented.md --apply --agent <model>
expnote methodology doc write-revisions --apply --agent <model>
expnote methodology versions DOC-0001
expnote methodology diff DOC-0001 --from 1 --to 2
expnote methodology publish <tracked path> --from draft.md --apply --agent <model>
```

`--kind` 为 `summary`、`report` 或 `note`。编号和路径由命令分配；`DOC-` 编号稳定不变。
`doc write-revisions` 为缺少 `revisions/<sha>.md` 的已存正文写出该文件（否则旧代码读取
时会出现 `DOC_TEXTS_MISSING`）。

### 主题、轮次与一轮工作的收尾

```bash
expnote methodology topic new 20260101_warmup --title "…" --apply
expnote methodology topic list
expnote methodology topic show <topic>
expnote methodology round list
expnote methodology round open <topic> --mode documents --apply
expnote methodology round close <topic> --quote "<用户原话>" --apply --agent <model>
expnote methodology read --json
expnote methodology brief <topic> --body-file brief.md --apply --agent <model>
expnote methodology turn check --json
expnote methodology find "<words>"
expnote methodology signatures [--set "…"] --apply
expnote methodology root [--set /abs/path --move] [--clear] --apply
expnote methodology promote --round N --apply
```

`promote --apply` 是用户的动作：它只在交互式终端或 Web UI 中运行。`round close`
之后会写出导出包；未设置目录为 `WARN EXPORT_DIR_UNSET`，写入失败为
`WARN EXPORT_FAILED`，两种情况轮次关闭都成立。

`methodology turn check` 把 Blueprint 的非阻塞警告放在 `blueprintWarnings` 中，与其
阻塞性的 `findings` 并列；它们绝不影响 `clean` 标志或退出码。

### 批注批与发布对话框

```bash
expnote methodology batch instruct BAT-0001 --action rewrite --instruction "…" --apply --agent <model>
expnote methodology batch deliver BAT-0001 --records DOC-0001 --note "…" --apply --agent <model>
expnote methodology batch deliver BAT-0001 --ack --note "两条都读了" --apply --agent <model>
expnote methodology reply DOC-0042/ANN-1 --body-file reply.md --status settled --apply --agent <model>
expnote methodology doc publish DOC-0002 --from draft-v3.md --for-batch BAT-0001 --apply --agent <model>
expnote methodology batch-actions set rewrite --label "重写这一版" --delivers version --needs-text --ordinal 1 --apply --agent <model>
```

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
expnote methodology adopt --quote "<用户原话>" --apply --agent <model>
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
| `expnote plan` | `list`、`next-id`、`show`、`bundle`、`submit`、`checklist`、`condition`、`advance`、`close`、`withdraw`、`reopen`、`adopt` |
| `expnote decision` | `list`、`show`、`new`、`set`、`export`、`restore`、`migrate-scopes` |
| `expnote exec` | `list`、`show`、`freeze`、`advance` |
| `expnote ev` | `list`、`publish`、`register`、`split`、`label show` / `label set` / `label commit` |
| `expnote res` | `list`、`publish`、`submit`、`review` |
| `expnote deviation` | `list`、`show`、`add`、`close` |
| `expnote todo` | `list`、`add`、`edit`、`done`、`drop`、`migrate`、`export`、`restore` |
| `expnote new` | `plan`、`exec`、`ev`、`res`、`decision`、`profile` |

```bash
expnote plan bundle PLAN-1 --json
expnote plan advance PLAN-1 --to running --apply
expnote plan close PLAN-1 --authorization "<用户原话>" --apply
expnote res submit RES-1 --deviation-impact none --apply
expnote res review RES-1 --verdict pass --authorization "<用户原话>" --apply
expnote todo add "…" --owner agent --apply
expnote todo done T-0001 --apply
```

非豁免计划没有有效链接时，`plan submit` 和 `plan advance --to approved` 会被拒绝
（`LOOP.PLAN_UNLINKED`，退出码 `5`）。链接来自
`methodology plan link <plan> --tests DSN-… --prediction "…"`（agent 的预测）或
`methodology plan request <plan> --quote|--choice`（用户的请求）。只要还有未收束的
Finding，`plan close` 和 `plan advance --to closed` 都会被拒绝（`LOOP.NO_FINDING`、
`LOOP.FINDING_UNRESOLVED`）；`--force` 不能跳过这道关。在 v14 迁移时已存在的计划
属于豁免计划（`PLAN_EXEMPT`）。

`plan advance` 在关卡未满足时以 `1` 退出并给出 `GATE_FAILED`，同时列出未满足项。
`res review --verdict pass` 会写入作者为 `system` 的审阅标记，并把相关 Decision 从
`decided` 移到 `review`；提交之后发生的失败不影响结论已确认的状态，只给出
`LOOP.REVIEW_MARK_MISSING` 警告。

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

设置 > 主题把状态保存在配置目录：`theme-config.json`（预设与浅色/深色配色）和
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
| `expnote search QUERY [--type --plan --status --linked-to --backlinks-of --images --all-vault --decision-scope --fields --limit --cursor]` | 对笔记索引做 trigram 全文搜索 |
| `expnote reindex [--full]` | 更新笔记索引，绝不改动 vault |

`check` 只读地读取库的快照，从不迁移它。

(zh-cli-layer-6)=

## 第六层 —— 迁移、布局、存储与打包

```bash
expnote project init --project-dir PATH --images-dir PATH [--id ID] [--vault-root PATH] [--name NAME] --apply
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

方法论库的存储与备份：

```bash
expnote methodology export-dir [--set DIR] [--clear] --apply
expnote methodology export [--dest DIR --exported-at TS] --apply
expnote methodology export --topic <round> --dest DIR [--include-annotations --include-revisions --force] --apply
expnote methodology restore-export DIR --apply
expnote methodology export-store --apply
expnote methodology restore-store FILE --apply
```

不带 `--topic` 的 `export` 写出完整导出包；`--topic` 配 `--dest` 是旧的轮次导出。
`export-store` 与 `restore-store` 只携带旧的讨论表，恢复时给出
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
