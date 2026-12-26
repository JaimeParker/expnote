# agent 协议

运行 expnote 的模型与它服务的人之间的契约。这里写的每一条都能从命令行观察到；
长篇参考是 `docs/guides/discussion-agent-guide.md`，它也记录了 adopt 之前的
（`discuss`）模型和每个 `respond` 键。

## 谁能做什么

| 操作 | 谁 | 怎么做的 |
| --- | --- | --- |
| 提出 Ruling、同意术语、提出工作约定 | agent | `ruling propose`、`glossary` / `agreement propose` |
| 记录 Decision、Question、Finding、Risk、来源、链接 | agent | `decision new`、`question new`、`finding add`、`risk add`、`source add`、`link add` |
| 记录 plan 测什么，或记录用户请求了这个 plan | agent | `plan link`、`plan request` |
| 交付一批批注或一篇文档 | agent | `doc new --for-batch`、`doc publish --for-batch`、`batch deliver` |
| 回答 Decision、批准或驳回 Ruling 文字、同意或废止术语与约定、丢弃 Question、关闭轮次、adopt 项目 | **只有用户** | 在页面上，或由 agent 逐字转述用户的话 |
| 把已关闭的轮次提升进 vault | **只有用户** | 在交互终端里 `methodology promote --apply`，或页面上的 *Promote to vault* |

agent 从不 promote，从不按自己的判断替用户确认，也绝不把沉默当成同意。

## 信封、`--json` 与 `--apply`

- 要解析输出就加 `--json`。所有命令返回同一个信封：`ok`、`command`
  （你实际调用的组，`methodology …` 或 `discuss …`）、`data`、`warnings`、
  `error` 和 `meta`。见 {doc}`../reference/json-envelope`。
- **每个写操作都先预演。** 不加 `--apply` 时命令在库的副本上运行，打印同样的
  `data` 并带 `"applied": false`，以 **4** 退出，什么都没写。加 `--apply` 才提交、
  往 `events.jsonl` 追加审计事件、刷新生成的文件，并以 0 退出。
- 请求本身有问题时会以 **2** 直接退出，不会先跑一次预演。
- `meta.ingested` 已经移除；磁盘上被改过的文件不会再被当作反馈读回来。`read` 和
  `turn check` 只会警告 `DISCUSS_EXTERNAL_EDIT`。

## 退出码

| 码 | 含义 |
| --- | --- |
| 0 | 成功 |
| 1 | 有 finding（`check` 发现了 FAIL） |
| 2 | 用法错误，或规则拒绝了这次请求 |
| 3 | 未找到 |
| 4 | 预演，有待写改动 |
| 5 | 冲突或被拒绝（gate、过期的库、已归档的行） |
| 6 | 环境问题（vault 不可达、缺依赖） |
| 7 | 缺用户原话，或原话不匹配 |

完整代码列表见 {doc}`../reference/errors-and-exit-codes`。被拒绝的写操作会给出代码
和 `remediation`；照着做，不要盲目重试。

## 表明你是谁

agent 的操作要指明 agent：

```bash
expnote methodology decision new --title "Update rule" --question "Which update rule?" \
  --option clip="A clipped surrogate" --option trpo="A KL-constrained step" \
  --agent model-name --apply --json
EXPNOTE_ACTOR=agent:model-name expnote methodology link add ... --apply
```

`--agent` 优先于环境变量。存下来的作者是 `agent:<model>`。`user`、`web`、`system`
以及形近的名字（全角字母、零宽字符、前后带 `.`、`_`、`-`）都会被拒绝，报
`USAGE_BAD_ACTOR`（退出 2）。把用户的话交给只有 agent 能做的操作，报
`USAGE_AGENT_ACT`。

## 用户的话

用户操作要且只要下面三个参数中的一个：

```bash
expnote methodology decision answer DSN-0001 --option clip \
  --quote "Use the clipped surrogate, with TRPO as the other arm." --apply --json
expnote methodology ruling approve RUL-0001 --text-id 4 \
  --choice-file /tmp/choice.json --apply --json
```

- `--quote` 是用户敲的那句话：逐字、用用户的语言、不补全、不翻译、不缩写、
  不改写。自由文本答案即使刚好等于某个选项，也仍然是 quote。值里有 `$` 或反引号
  时用单引号包起来。
- `--choice` / `--choice-file` 是你确实展示过的对话框，JSON 形式：
  `{"question": …, "description": …, "shown": [{"label": …, "description": …,
  "act": …}, …], "selected": …}`。`act` 视操作而定，是 `approve`、`reject`、
  `approve_blueprint`、`reject_blueprint`、`answer`、`agree`、`retire`、
  `drop`、`reopen`、`close`、`request`、`adopt` 或 `set`。
- 三个都没给，报 `USER_WORDS_REQUIRED`，退出 **7**。
- `selected` 必须是 `shown` 里展示过的选项，且代表这个操作：否则
  `CHOICE_MISMATCH`（7）。操作针对的记录必须在对话框里被点名——用 id 或用它的
  文字——而被操作的那段文字（Ruling 的待批文字、术语的定义）必须完整出现：否则
  `CHOICE_TEXT_MISMATCH`（7）。回答一个取代了用户已决定 Decision 的 Decision，
  而你的话没有点名那个 id，报 `SUPERSEDE_NOT_SHOWN`（7）。
- 三个里给两个是 `USAGE_BAD_OPTION`。

你绝不把自己的措辞放进 `--quote`，绝不把用户的自由句子改造成选项，也绝不把自己
执行的操作呈现成用户的点击：转述时审计事件记的是 `agent-for-user`。

## 一个回合，按顺序

```bash
expnote methodology inbox --json          # 等待的事：批次、回答、待重看项
expnote methodology status --json         # adopt 详情与计数
expnote methodology doc new  --topic TOPIC --kind report --slug SLUG \
  --title "TITLE" --from /tmp/report.md --for-batch BAT-0007 --agent model-name --apply
expnote methodology respond /tmp/round.yaml --apply --json
expnote methodology turn check --json     # 页面已是最新时退出 0
```

1. **`inbox`**（只读）是精简形状：`asks`（用户阅读时提的问题）、每个开放批次
   在要求什么（`request` 或 `action`）、它的批注 `{addr, section, lines, quote,
   body}`，以及那条带 `--project`、`--agent` 和 `--apply` 的 `close` 命令；还有
   没有指示的批次、游标之后用户的回答，以及待重看的记录。`--full` 给出每个批次和
   问题的全部字段。`reviewInProgress` 是用户已保存但尚未发送的批注：可以回复讨论，
   进入批次之前不要为它们修改文档。`agentThreads` 是其他 agent 在方法论文档上开的、
   正等你回应的讨论串：回复即可，没有要交付的东西。
2. **按要求交付。** 批次文档的新版本用 `doc publish DOC --from FILE --for-batch BAT`，
   该 topic 的新文档用 `doc new … --for-batch BAT`，`free` 指示要求记录时用
   `batch deliver BAT --records DSN-0012 --note "…"`，只要求阅读的批次用
   `batch deliver BAT --ack --note "…"`（发布 request 也可被其中任意一种关闭）。
   交错了种类是 `BATCH_DELIVERY_MISMATCH`；没有指示的批次是
   `BATCH_UNINSTRUCTED`。`record-only` 永远不等你。问题（ask）用
   `methodology reply <addr> --body-file F --agent M --apply` 回答。
3. **`respond`** 在一个事务里应用一个 YAML 文件，先在副本上整体校验：一项不合格
   就什么都不写。
4. **`turn check`** 报告页面还缺什么，交回之前先修好。

### `respond` 文件

```yaml
records:
  - decision:
      title: "Update rule"
      question: "Which update rule does the first comparison test?"
      options:
        - {label: clip, text: "A clipped surrogate with a trust-region target"}
        - {label: trpo, text: "A KL-constrained trust-region step"}
      recommend: clip
  - finding:
      statement: "The clipped arm stays inside the trust-region target on the toy task."
      grade: toy
      sources:
        - {kind: plan-material, planPart: analysis, target: "ppo-runs:t2p-analysis"}
      supports: DSN-0001
links:
  - [FND-0001, supports, DSN-0001]
answers:
  - {decision: DSN-0001, option: clip, quote: "Use the clipped surrogate for the first comparison."}
deliver:
  - {batch: BAT-0007, doc: DOC-0004, version: 2, note: "rewrote section 2"}
  - {batch: BAT-0008, ack: true, note: "read both comments"}
brief:
  model: model-name
  body: |
    The update-rule decision is recorded. One question waits on you.
```

- `answers` 按操作带上用户的话（`quote` 或 `choice`），规则同上。
- 条目可以带 `key: <name>`；后面的条目、链接和 answers 用 `@<name>` 指向它。
- **adopt 之后**旧键 `rulings`、`decisions`、`relayed`、`settle`、`ack`、`map`、
  `roadmap`、`replies`、`questions` 和 `round.basis` 会被拒绝，报
  `USAGE_RETIRED_KEY`（2）：Ruling 和 Decision 放进 `records`，用户操作放进
  `answers`，对评论的回复变成一篇新文档版本。
- 同一个键写两次、或同一个拼写用了两种类型的 YAML 文件会被整体拒绝
  （`USAGE_DUPLICATE_KEY`）；目录、FIFO 或设备文件是 `USAGE_NOT_A_FILE`；
  不是 UTF-8 的字节是 `USAGE_NOT_UTF8`。
- YAML 双引号字符串里反斜杠是转义，所以 LaTeX 写在单引号或块标量里。

### 结束回合

交回之前，页面必须已经显示你这一回合发现的东西：

- 发布你写好的每篇文档；
- 把本回合的结果放进 `brief`（最多 2000 字符：发现了什么，用户该看什么）；
- 对用户以问题形式回答的每个 decision 作出回复，或者 reopen 它；
- 跑 `turn check` 并修掉它报告的问题——`UNPUBLISHED_DOCUMENTS`、
  `ANSWER_NEEDS_FOLLOW_UP`、`USER_ITEMS_UNREPLIED`、`NO_BRIEF_SINCE_USER_ACTIVITY`。

## plan 循环

只有记录了它测什么、或记录了用户请求了它，plan 才能被批准：

```bash
expnote methodology plan link PLAN-001 --tests DSN-0001 \
  --prediction "PPO-clip stays within the seed spread of TRPO." --agent model-name --apply
expnote methodology plan request PLAN-002 --quote "try the epsilon sweep next" \
  --agent model-name --apply
```

- 没有这条记录时，`expnote plan submit` 和 `plan advance --to approved` 拒绝执行：
  `LOOP.PLAN_UNLINKED`（退出 5），remediation 指向 `plan link` 或 `plan request`。
  这两个命令在 `expnote methodology` 下，不在 `expnote plan` 下。
- schema-14 迁移时被豁免的 plan 保留旧 workflow，两个命令都拒绝（`PLAN_EXEMPT`）。
- `plan request` 记录用户的请求；对用户请求的 plan，tests 和 prediction 可选，
  你给了就以你的名义记录。

已批准的 plan 不能原地编辑。提出一个新版本，由用户批准；在此之前已批准的正文继续有效：

```bash
expnote plan revise PLAN-001 --from-file body.md --expected-sha256 <sha256> \
  --reason "the seed count was wrong" --agent model-name --apply
```

如果工作开始后的改动被标记（规则、表格、数字、比较或规则章节），加上
`--unaffected "<why>"` 或 `--impact <json>`（{ref}`zh-state-machines`）。把输出的 diff
给用户看；用户同意后，用他们的原话运行输出的 `approveCommand`：它写明用户读过的正文，
该正文被替换后命令会失败。

结果分析被确认时（`expnote res review --verdict pass --apply`），expnote 在受测
记录上写 review mark，并把已决定的 Decision 移到 *待重看*。如果进程在两步之间
中断，会留下 `LOOP.REVIEW_MARK_MISSING`（两个 check 里都是 FAIL），这样修：

```bash
expnote methodology review --sync --apply --agent model-name
```

记录 plan 发现了什么，来源必须引用 plan 的 result 笔记或关联的分析
（否则 `FINDING_NEEDS_PLAN_SOURCE`）：

```bash
expnote methodology finding add --plan PLAN-001 \
  --statement "PPO-clip matches TRPO within the seed spread on the toy task." \
  --grade toy \
  --source "{\"kind\": \"plan-material\", \"planPart\": \"analysis\", \"target\": \"ppo-runs:t2p-analysis\"}" \
  --supports DSN-0001 --agent model-name --apply
```

关闭 plan 有三道门：

| 代码 | 门 |
| --- | --- |
| `LOOP.PLAN_UNLINKED` | 非豁免 plan 没有链接记录 |
| `LOOP.NO_FINDING` | plan 有 `tests` 链接，但没有来自其结果的 Finding |
| `LOOP.FINDING_UNRESOLVED` | 产出的 Finding 既没连到方法上，也没标为无影响 |

`--force` 跳过生命周期门，但绝不跳过这一道。用 `supports`/`contradicts` 把 Finding
连上，或用 `raised-in` 指向 Decision/Question/Risk，或在这次 run 对方法什么都没说明时
用 `finding no-consequence --reason` 标出来。用户请求但没有 tests 的 plan 可以不写
Finding 就关闭，只会得到 WARN 提醒 `LOOP.USER_PLAN_REMINDER`。被拒绝的关闭可能已经
写了 review mark，错误会在 `details.reviewMarksWritten` 里说明。

## 读状态、找工作

```bash
expnote methodology status --json            # 计数、adopt 详情
expnote methodology inbox --json             # 回合开始时等待的事
expnote methodology decisions --json         # 还有 questions、risks、agreements、ruling list
expnote methodology show DSN-0001 --record   # 一条记录，含旧 id
expnote methodology trace DSN-0001 --depth 2 # 用户的话、来源、Finding、plan、依赖者
expnote methodology map --format json        # 由活跃链接生成的节点和边
expnote methodology check --json             # 结构与来源检查，FAIL 时退出 1
expnote next --owner user --json             # 用户必须做的事
expnote next --owner agent --json            # 你自己的队列，带命令
```

methodology 记录只通过命令读，绝不用 grep 找文件：文档正文存在 SQLite 里，只有
明确的 `doc export`、`methodology export` 或仅限用户执行的 `promote` 才会写出
可读文件（{doc}`../start/faq`）。

## 文档

```bash
expnote methodology doc new --topic TOPIC --kind report --slug SLUG \
  --title "TITLE" --from /tmp/report.md --agent model-name --apply
expnote methodology doc publish DOC-0012 --from /tmp/report-v2.md --agent model-name --apply
expnote methodology doc show DOC-0012 --version 2 --lines 1:40
expnote methodology doc export DOC-0012 --dest /tmp/out --apply
```

`doc export` 会写出一篇文档的文件（可读文件也会经由 `methodology export` 或仅限
用户执行的 `promote` 出现）；如果那个文件在 expnote 上次写出之后被改过，
它会拒绝（`EXPORT_DIVERGED`），除非加 `--force`。降级回旧代码之后，
`doc write-revisions --apply` 会为缺少文件的已存正文写出 `revisions/<sha>.md`，
旧代码需要这些文件。

## 参见

- 记录种类与链接：{doc}`../concepts/methodology-records`。
- 全部参数：{doc}`../reference/cli`。
- 同一条循环在浏览器一侧的说明：{doc}`web-ui-research`。
