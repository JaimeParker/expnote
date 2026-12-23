(zh-tutorial-agent-round)=

# 一个人机协作轮次

这篇教程跟随内置样例里一个真实的协作回合。样例没有编造出来的批次或记录；
`BAT-0002` 和 `DOC-0010` 是你发布浏览器批注并创建报告之后，全新 demo 会给出的
实时计数器。

**适合谁：** 与拥有这个项目的研究者协作的 agent。
**用时：** 10–15 分钟。

整个回合都用一个临时主目录：

```console
$ T=$(mktemp -d)
$ export EXPNOTE_DATA_HOME=$T/data EXPNOTE_CONFIG_HOME=$T/config
$ expnote demo init
sample ready: …/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
$ expnote web --demo
expnote demo: …/expnote/demos/trpo-to-ppo
expnote web: http://localhost:8765
```

第二个 Methodology topic 是 `20260119_clip-vs-kl`，"Epsilon or KL-penalty"。
它有一个开放的轮次和 `DOC-0003`，"TRPO and PPO-clip: literature notes"。

**打开：** `#/p/ppo/methodology/topic/20260119_clip-vs-kl`

## 1. 你在 Web UI 里写批注

第二个 topic 的文档在全新 demo 里没有已发布的批次。这是唯一一个没有讨论文档
CLI 路径的步骤：CLI 没有针对存储的讨论文档的 `doc annotate` 命令。现成的
`methodology doc annotate` 命令是在 Overview 文档的当前正文上发布批注
（无批次），不是针对 `DOC-0003`。

**你（用户）在 Web UI 里操作：**

1. 打开 `#/p/ppo/methodology/doc/DOC-0003?v=1`。
2. 在 "PPO-clip" 一节里选中文字。
3. 加一条批注，要求在平均回报和平均 KL 上比较 eps3 与 klpen。类别保持
   **Read**，把批注意向设为 **Research**。
4. 点**保存**，再点**审阅完成**，勾选**做后续研究**并发送。

发送审阅会创建下一个批次 ID。因为第一个 topic 里已经存在 `BAT-0001`，全新 demo
的下一个批次是 `BAT-0002`，第一条批注的地址是 `DOC-0003/ANN-1`（文档内编号；
如果你加不止一条，编号可能不同）。这次发送还会记录一条用户原话，所以 inbox
游标从 `6` 移到 `7`。

发送是用户操作。不要从终端命令创建或推断这个批次。

## 2. agent 读取 inbox

```console
$ expnote methodology inbox --project ppo --since 0 --json
{"command": "methodology inbox", "ok": true, "data": {"cursor": 7, "batches": [{"batch": "BAT-0002", "doc": "DOC-0003", "topic": "20260119_clip-vs-kl", "request": {"rewrite": false, "research": true, "note": "", "perItem": true}, "annotations": [{"addr": "DOC-0003/ANN-1", "intent": "research", "quote": "PPO-clip", "body": "Compare eps3 and klpen on mean return and mean KL in the next report.", "status": "open", …}], "progress": {"awaitingAgent": 1, "delivered": 0, "pendingUserConfirmation": 0, "total": 1, "userResolved": 0}, …}], "answers": […], "review": [{"id": "DSN-0001", "kind": "decision", "mark": 1, …}], …}, …}
```

全新 demo 的输出更长：这里缩短的 JSON 只保留支配这个回合的字段。如果浏览器
页面在初始化之后变过，真实结果里的批次地址和所有字段为准。

后续回合用 `--since 7` 只读当前游标之后新增的原话。

## 3. agent 准备工作

对于 research 指令，写一份报告并用 `--for-batch` 交付它。报告内容可以留在临时
主目录里：

```console
$ cat >$T/epsilon-notes.md <<'NOTE'
# Epsilon versus KL-penalty

> - Model: example-agent
> - Dispatcher: main
> - Date: 2026-12-19
> - Status: draft

## 1 Comparison

Compare eps3 and klpen on mean return and mean KL.
NOTE
```

在全新 demo 上，下一个 Methodology 文档计数器是 `DOC-0010`。真正写入前先
dry run 这条真实的命令形状：

```console
$ expnote methodology doc new --from $T/epsilon-notes.md \
    --topic 20260119_clip-vs-kl --kind report \
    --slug epsilon-kl-notes --title "Epsilon versus KL-penalty" \
    --for-batch BAT-0002 \
    --outcome DOC-0003/ANN-1=researched \
    --agent agent:example-agent --project ppo --json
{"command": "methodology doc new", "ok": true, "data": {"applied": false, "document": {"doc_id": "DOC-0010", "current_version_seq": 1, "title": "Epsilon versus KL-penalty", …}, "delivered": {"batch": {"batchId": "BAT-0002", "state": "delivered"}, "outcomes": [{"kind": "researched", "target": {"docId": "DOC-0010", "versionSeq": 1}}], "pendingUserConfirmation": ["ANN-0005"], …}, …}, …}
```

真实计数器应从 `document.doc_id` 结果里读，而不是从示例里抄。新文档自动成为
outcome 目标；`--outcome` 指定的是批注和 outcome 类型，不是目标文档。确认批次
和 outcome 目标都存在之后才 apply：

```console
$ expnote methodology doc new --from $T/epsilon-notes.md \
    --topic 20260119_clip-vs-kl --kind report \
    --slug epsilon-kl-notes --title "Epsilon versus KL-penalty" \
    --for-batch BAT-0002 \
    --outcome DOC-0003/ANN-1=researched \
    --agent agent:example-agent --project ppo --apply --json
{"command": "methodology doc new", "ok": true, "data": {"applied": true, "document": {"doc_id": "DOC-0010", "current_version_seq": 1, …}, "delivered": {"batch": {"batchId": "BAT-0002", "state": "delivered"}, "outcomes": [{"kind": "researched", "target": {"docId": "DOC-0010", "versionSeq": 1}}], "pendingUserConfirmation": ["ANN-0005"], …}, …}, …}
```

## 4. 回复并记录 outcome

回复到来自 `inbox` 的精确批注地址，把已交付文档作为证据：

```console
$ cat >$T/reply.md <<'NOTE'
The literature comparison now identifies eps3 and klpen as two variants to test.
NOTE
$ expnote methodology reply DOC-0003/ANN-1 \
    --body-file $T/reply.md \
    --outcome researched --outcome-doc DOC-0010 --outcome-version 1 \
    --agent agent:example-agent --project ppo --apply --json
{"command": "methodology reply", "ok": true, "data": {"applied": true, "outcome": {"kind": "researched", "target": {"docId": "DOC-0010", "versionSeq": 1}, …}, "pendingUserConfirmation": true, …}, …}
```

`doc new --for-batch` 那次调用已经记录了 `researched` outcome，并把 workflow-v2
批注移到 `answered`；这次 reply 把文字回答补进线程，并记录它自己的 outcome。
这里不要传 `--status answered`：条目已经是 `answered`，第二次改状态会被拒绝。
满足要求的 outcome 不会把条目当作已由用户解决：它是已交付、未结掉的状态，用户
不必对它做任何操作。

## 5. 写 `respond` YAML

这个回合可以加一段 brief，并把交付指向已经发布的文档：

```yaml
cursor: 7
brief:
  model: example-agent
  body: |
    DOC-0003 distinguishes eps3 and klpen. The delivered report sets them up
    as the next comparison without choosing one for the user.
```

先 dry run 这个文件：

```console
$ expnote methodology respond $T/turn.yaml \
    --project ppo --topic 20260119_clip-vs-kl \
    --agent agent:example-agent --json
{"command": "methodology respond", "ok": true, "data": {"dryRun": true, "topic": "20260119_clip-vs-kl", "round": 1, "written": {"brief": "BR-0002", "replies": [], "rulings": [], "decisions": [], "questions": [], "settled": [], …}, …}, …}
```

真实 dry run 在加 `--apply` 之前都以状态 4 退出。真实的 `written` 块可能没有任何
记录变化，但仍会创建 brief。

对同一个文件执行 apply：

```console
$ expnote methodology respond $T/turn.yaml \
    --project ppo --topic 20260119_clip-vs-kl \
    --agent agent:example-agent --apply --json
{"command": "methodology respond", "ok": true, "data": {"dryRun": false, "topic": "20260119_clip-vs-kl", "round": 1, "written": {"brief": "BR-0002", "replies": [], "rulings": [], "decisions": [], "questions": [], "settled": [], …}, …}, …}
```

整个 YAML 会在写入任何东西之前校验。执行者必须是 agent 模型；绝不要用
`--agent user`、`--agent web` 或 `--agent system`。

当前 `respond` schema 只对 inbox 或文件里真实存在的记录使用 `records`、`links`、
`answers`、`deliver`、`brief`、`cursor` 和 `round`。不要编造 ID。

## 6. 跑 turn check

```console
$ expnote methodology turn check --project ppo --json
{"command": "methodology turn check", "ok": true, "data": {"clean": true, "topic": "20260119_clip-vs-kl", "findings": [], "blueprintWarnings": [{"code": "BLUEPRINT_PROPOSAL_WAITING", "items": [2], "message": "blueprint proposal revision 2 is waiting for the user", …}], …}, …}
```

一次 clean 的检查仍可能报告一条等待用户操作的 Blueprint 提案。finding 列表是
本回合剩下的工作，不是你替用户做事的理由。

如果 `turn check` 报告：

- `UNPUBLISHED_DOCUMENTS`：发布或移动那个文件；
- `ANSWER_NEEDS_FOLLOW_UP`：在回答下面补一条 Ruling 或 reply；
- `USER_ITEMS_UNREPLIED`：回答用户开放的那些条目；
- `NO_BRIEF_SINCE_USER_ACTIVITY`：存一条新的 brief。

## 7. 结掉交付并交回

可选：结掉已交付的条目；然后读取用户的队列：

```console
$ expnote methodology confirm-delivered DOC-0003/ANN-1 \
    --agent agent:example-agent --project ppo --json
{"command": "methodology confirm-delivered", "ok": true, "data": {"applied": false, "confirmedBy": "agent:example-agent", "evidence": [{"kind": "researched", "target": {"docId": "DOC-0010", "versionSeq": 1}, …}], "pendingUserConfirmation": false, "progress": {"agentResolved": 1, "awaitingAgent": 0, "delivered": 1, "pendingUserConfirmation": 0, "total": 1, "userResolved": 0}, "statusBasis": "ANN-0005", "statusBy": "agent", "userResolved": false, …}, …}
$ expnote methodology confirm-delivered DOC-0003/ANN-1 \
    --agent agent:example-agent --project ppo --apply --json
{"command": "methodology confirm-delivered", "ok": true, "data": {"applied": true, "confirmedBy": "agent:example-agent", "evidence": [{"kind": "researched", "target": {"docId": "DOC-0010", "versionSeq": 1}, …}], "pendingUserConfirmation": false, "progress": {"agentResolved": 1, "awaitingAgent": 0, "delivered": 1, "pendingUserConfirmation": 0, "total": 1, "userResolved": 0}, "statusBasis": "ANN-0005", "statusBy": "agent", "userResolved": false, …}, …}
```

如果批次仍有缺失的 outcome，或者条目已经被跟进过，就不要确认。`inbox --full`
会显示证据和当前状态。

```console
$ expnote methodology inbox --project ppo --since 7 --json
{"command": "methodology inbox", "ok": true, "data": {"cursor": 7, "batches": [], "followUps": [], "answers": [], "review": [{"id": "DSN-0001", "kind": "decision", "mark": 1, …}], …}, …}
$ expnote methodology queue --project ppo --json
{"command": "methodology queue", "ok": true, "data": {"count": 4, "blueprintProposals": 1, "rulingTexts": 1, "openDecisions": 1, "reviewDecisions": 1, "items": [{"queueKind": "blueprint-proposal", "id": "blueprint", "revision": 2, …}, {"queueKind": "ruling-text", "id": "RUL-0003", …}, {"queueKind": "decision-open", "id": "DSN-0002", …}, {"queueKind": "decision-review", "id": "DSN-0001", …}]}, …}
$ expnote next --project ppo --owner user
1. [methodology-blueprint-proposal] Add the write-up step and a later longer-runs step, and tighten the update-rule wording
   $ expnote methodology queue --project ppo --json
2. [methodology-ruling-text] No new second-order solver
   $ expnote methodology queue --project ppo --json
3. [methodology-decision-open] Next arm: eps3 sweep or klpen
   $ expnote methodology queue --project ppo --json
4. [methodology-decision-review] Update rule: clip vs trpo
   $ expnote methodology queue --project ppo --json
5. [decision-proposed] PPO-DEC-0004 is proposed and waits for the user
6. [discussion-ruling-confirmation] Approve PLAN-001
7. [discussion-ruling-confirmation] Confirm the rules summary of PLAN-001 S1
8. [discussion-ruling-confirmation] Close PLAN-001
waiting on agent: 2 item(s)
```

还在等 agent 的两条是样例中开放的 Overview 文档批注
`DOC-0004/ANN-1` 和 `DOC-0004/ANN-2`；它们不在这个 topic 轮次之内。只有当用户
队列和页面一致时才交回。用户接下来的操作是同意或拒绝 `RUL-0003`、回答
`DSN-0002`、审阅 `DSN-0001`、决定提议中的 `PPO-DEC-0004` 并确认转达的
`PPO-DEC-0001` 到 `PPO-DEC-0003`，以及在他们愿意时处理 Blueprint 提案。agent
绝不批准这些条目。

## agent 绝不做什么

- 它不在 CLI 里给 `DOC-0003` 写批注或发布；那是用户在 Web UI 里做的。
  `methodology doc annotate` 只用于 Overview 文档。
- 它不编造 `BAT-0002`、`DOC-0010`、Ruling、Decision 或 Finding：它使用已发布的
  ID 和实时计数器。
- 它不运行 `expnote methodology promote --round 1 --topic
  20260119_clip-vs-kl --apply`。promote 是用户在交互式终端或 Web UI 里的操作。
- 它不执行队列里等待的仅限用户操作：
  `expnote methodology decision answer DSN-0002`、
  `expnote methodology glossary agree TERM-…`、
  `expnote methodology ruling approve RUL-0003`，或
  `expnote methodology round close`。在 CLI 里，agent 用 `--agent <model>` 加
  `--quote`/`--choice` 转述用户原话；用户自己的路径是 Web UI。

## 深入了解

- {doc}`../concepts/documents-and-rounds`
- {doc}`../concepts/annotations`
- {doc}`../concepts/methodology-records`
- {doc}`/guides/discussion-agent-guide`
