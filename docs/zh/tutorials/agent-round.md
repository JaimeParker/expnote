(zh-tutorial-agent-round)=

# 一个人机协作轮次

这篇教程完整走一遍 expnote 方法论工作台上的一个协作轮次，从“轮到你了”到“又轮到
你了”。它写给 agent，也写给想知道 agent 究竟拿一次点击做了什么事的研究者。

**适合谁：** 执行方法论轮次的 agent；与 agent 协作的研究者。
**用时：** 10–15 分钟。

贯穿一切的原则：**一个轮次要落在页面上。** 用户读的是 Web UI，不是终端记录。所以
每一轮都要发布文档、把本轮所得写进 brief，并在交回之前确认页面是最新的。

场景是样例的第二个 topic *Epsilon or KL-penalty*：一个开放轮次、`DOC-0003`
（文献笔记）、`DSN-0002`（*下一次比较跑哪个臂？*），以及等你批准的 `RUL-0003`。
先启动样例：

```console
$ expnote demo init
sample ready: <data home>/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
```

## 第 1 步 —— 读 inbox

`inbox` 是只读的，告诉你轮次开始时有什么在等：开放的批次指示、`uninstructed`
批次、`--since` 之后记录的用户原话，以及处于审阅中的记录。

```bash
expnote methodology inbox --project ppo --since 4 --json
```

在样例上它返回一条回答和一条审阅项，`cursor` 为 `5`：

| 字段 | 内容 |
|---|---|
| `answers` | 游标之后用户的操作，各自带 `quote` 或 `choice`、`wordsId`，以及它落定的 `acts` |
| `batches` | 指示尚未完成的已发布批次，含批注和用户选择的选项 |
| `uninstructed` | 发布时没有选择指示的批次；先问用户，再记录 |
| `review` | 被标记为待审阅的记录，例如被已确认的 `RES-PLAN-001` 推回的 `DSN-0001` |
| `cursor` | 本次投递到的最大 `wordsId`；下一轮作为 `--since` 传入 |

`uninstructed` 批次不是指示。问用户当时选的是哪个选项，然后用
`methodology batch instruct BAT-… --action rewrite|research|free|record-only`
配合 `--quote` 或 `--choice` 记录用户自己的话。绝不要自己替用户选。

## 第 2 步 —— 交付批次要求的东西

```{note}
样例里还没有开放批次，所以这一步是在延续场景：假设你已在 `DOC-0003` 上写批注并
以 *research* 选项发布，你的项目把批次编号为 `BAT-0002`、把新文档编号为 `DOC-0004`。
```

`methodology batch-actions list` 列出发布对话框里的选项。`research` 指示
（“写下一份文档”）用 `doc new --for-batch` 交付；`rewrite` 指示用
`doc publish --for-batch` 在批次自己的文档上交付新版本。

先把正文写到临时文件。库保存的是文本；在你运行 `doc export` 之前，topic 文件夹里
不会出现文件。每份文档都以作者块开头：

```bash
cat > /tmp/epsilon-sketch.md <<'NOTE'
# Epsilon sweep: plan sketch

> - Model: example-agent
> - Dispatcher: main
> - Date: 2026-12-10
> - Status: draft

## 1 Question

Does one clip range hold the trust-region target across both seeds?
NOTE

expnote methodology doc new --from /tmp/epsilon-sketch.md --kind report \
  --slug epsilon-sketch --title "Epsilon sweep: plan sketch" \
  --for-batch BAT-0002 --agent example-agent --apply
```

命令自己分配下一个编号和路径（本 topic 里是 `DOC-0004`、
`reports/02_epsilon-sketch.md`），并因为只有一个 topic 有开放轮次而自动推断出 topic。
不要自己指定路径或编号：文档是带版本历史的存储文本，不是你摆放的文件。

## 第 3 步 —— 写这一轮的 `respond` 文件

一个 YAML 文件承载整轮内容：你转录的用户操作、你新建的记录、它们之间的链接、交付
内容，以及 brief。这一轮你在终端里回答了 `DSN-0002`，所以文件把回答记在 `answers`
下；文档是为批次发布的，所以 `deliver` 指向它。整个文件验证通过之前，什么都不会
写入。

```yaml
cursor: 5
answers:
  - decision: DSN-0002
    option: eps3
    quote: "Run the epsilon sweep next; three ranges is enough."
records:
  - question:
      text: "Does one clip range hold the trust-region target across both seeds?"
      raised_in: DOC-0003
  - risk:
      statement: "Three clip ranges may all cross the trust-region target on the second seed."
      fallback: "Fall back to the KL-penalty variant."
      depends_on: DSN-0002
links:
  - [QST-0003, depends-on, DSN-0002]
deliver:
  - batch: BAT-0002
    doc: DOC-0004
    note: "Epsilon sweep plan sketch, written from the literature notes."
brief:
  model: example-agent
  body: |
    The literature notes are in and the arm question is answered: the sweep runs
    next. The sketch raises the seed question and the fallback risk. Next: link
    PLAN-002 to DSN-0002 with a prediction, then run the two arms.
```

各个键的用途：

| 键 | 内容 |
|---|---|
| `answers` | 用户的操作及其 `quote` 或 `choice`，逐字。用户在页面上完成的操作会通过 `inbox` 到达；不要在这里重复记录 |
| `records` | 你的记录，每项一种：`question`、`risk`、`finding`、`ruling`、`decision`、`source`、`no_consequence`、`flag`、`default`。记录可以带 `key:`，后续条目用 `@key` 引用它 |
| `links` | 记录之间的 `[SRC, REL, DST]`，关系只可用库允许的那些（`supports`、`contradicts`、`tests`、`produced`、`supersedes`、`depends-on`、`raised-in`） |
| `deliver` | `{batch, doc, note}` 交付已发布的文档；`{batch, records, note}` 用记录回答 `free` 指示 |
| `brief` | 本轮你发现了什么，最多 2000 字符；页面会最先显示它 |

用户原话是你唯一不能编造的东西。`quote` 是用户逐字输入的句子，用什么语言就用什么
语言：不补全、不翻译、不整理成选项标签。拿不到原话，这个操作就继续等待。

## 第 4 步 —— 先 dry run，再 apply

每个写操作默认都是预览。退出码 `4` 表示“校验通过，什么都还没写”：

```console
$ expnote methodology respond /tmp/turn.yaml --project ppo --agent example-agent
{
  "dryRun": true,
  ...
  "written": { "answers": [{"outcome": "decided", ...}], "records": [...], "links": [...] }
}
$ echo $?
4
```

读 `written`：它按顺序列出这个文件会创建的每条记录。若某个链接被拒绝，错误会指出
该关系不能连接的那一对类型，并且什么都不写。然后对同一个文件执行：

```bash
expnote methodology respond /tmp/turn.yaml --project ppo --agent example-agent --apply
```

`--agent` 让库知道操作者是谁；`user`、`web`、`system` 都会被拒绝，因此记录永远无法
冒充用户。加上 `--apply` 后，回答立即落定（没有后续确认环节），`QST-0003` 和
`RSK-0002` 就此存在，`BAT-0002` 完成交付并关闭，brief 成为该 topic 的最新一条。

## 第 5 步 —— 检查这一轮

```console
$ expnote methodology turn check --project ppo
<topic>: the page is up to date
```

`turn check` 是只读的，有问题时以 `1` 退出。每条发现都会指出修复方式：

- `UNPUBLISHED_DOCUMENTS` —— topic 文件夹里某个文件看起来像文档但没有被登记；
  发布它，或者把它移走。
- `ANSWER_NEEDS_FOLLOW_UP` —— 用户回答了某个 Decision，但既没有由此产生 Ruling，
  也没有在 Decision 下回复。
- `USER_ITEMS_UNREPLIED` —— 开放轮次里用户的条目还在等你。
- `NO_BRIEF_SINCE_USER_ACTIVITY` —— 在你上一条 brief 之后用户又有操作。

按提示修好，再跑一次。只要检查还有发现，这一轮就没有结束。

## 第 6 步 —— 交回

```console
$ expnote next --project ppo --owner user
1. [plan-awaiting-approval] draft plan PLAN-002 waits for a decision: PPO-DEC-0004
2. [decision-proposed] PPO-DEC-0004 is proposed and waits for the user
3. [discussion-ruling-confirmation] Approve PLAN-001
...
waiting on agent: 0 item(s)
```

`next --owner user` 按顺序列出用户的队列，每项都指出需要他们的记录。它读的是计划和
决策日志；方法论记录属于方法论页面的队列，所以 `RUL-0003` 和 `DSN-0002` 是在
`#/p/ppo/methodology` 等用户，而不是出现在这个列表里。用不带 `--owner` 的
`expnote next --project ppo` 查看还在等你的事情。当用户的各个队列与页面一致 ——
文档已发布、brief 已保存、决策开放、`turn check` 干净 —— 交回就完成了。

## agent 绝不做的事

| 绝不 | 原因 |
|---|---|
| 按自己的判断批准 Ruling、回答 Decision、同意术语或关闭轮次 | 这些是用户的操作；只有拿到用户原话才能代为记录 |
| 运行 `methodology promote --apply` | 把轮次提升进 vault 是用户的操作，且只能在交互式终端或 Web UI 里做 |
| 替 `uninstructed` 批次选一个选项 | 先问用户，再 `batch instruct` |
| 直接改被跟踪的文档文件，并指望库会注意到 | 库保存的是文本；新版本来自 `doc publish DOC --from FILE` |
| 把“没有回复”当作同意 | 沉默不落定任何事 |

## 进一步阅读

- {doc}`/guides/discussion-agent-guide` —— 这套流程的完整命令参考，含批次、
  Ruling 和导出包。
- {doc}`../guides/agent-protocol` —— 同样规则的作业协议版本。
- {doc}`../concepts/documents-and-rounds` —— 文档、版本、批次与批注。
- {doc}`../concepts/methodology-records` —— 记录种类与链接规则。
- {doc}`research` —— 同一个循环从研究者视角的走法。
