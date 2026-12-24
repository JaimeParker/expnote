(zh-tutorial-research)=

# 读一个已经结束的研究循环

这篇导览按循环顺序阅读内置的 TRPO-to-PPO 样例。已经结束的第一轮循环在
`PLAN-001` 下；它不是一串用来重放的命令。

**适合谁：** 拥有或正在审阅一个研究项目的研究者。
**用时：** 15 分钟。

下面提到的页面和 CLI 路径都是只读的，除非页面明确写着**你（用户）来操作**。

## 准备样例

每次跑 CLI 都用一个全新的临时主目录：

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

`expnote web --demo` 使用默认端口 8765，并打印 `http://localhost:8765`；
Research UI 位于 `http://localhost:8765/research/`。走下面这些站点时保持浏览器
打开。下面的每个 Web UI 路由都是该 Research UI 上的 hash 路由。

循环在到达计划之前还有一个独立的问题与方法论阶段。状态、闸门以及各站标题里
使用的步骤名称见 {doc}`../concepts/research-loop`。

## 第 0 站 · 循环第 0 步：读 Blueprint

**打开：** `#/p/ppo/methodology/blueprint`

```console
$ expnote methodology blueprint show --project ppo --json
{"command": "methodology blueprint show", "ok": true, "data": {"current": {"seq": 1, "status": "approved", "version": 1}, "attention": ["next-arm"], "allRecords": {"counts": {"now": 6, "later": 1, "principle": 1}}, "proposal": {"revision": 2, "proposedBy": "agent:demo-agent", "reason": "Add the write-up step and a later longer-runs step, and tighten the update-rule wording"}, …}, …}
```

已批准的 v1 映射了研究的各个阶段，并链接到它现行的 Ruling、Decision、Question
和 Risk。修订 2 是一个正在等待的提案：它增加一个 write-up 步骤和一个更晚的
longer-runs 步骤，并收紧更新规则的措辞（见第 9 站）。注意 Blueprint 描述进展
但不存储步骤状态：UI 从所链接的记录实时计算这些状态。

Blueprint 模型见 {doc}`../concepts/blueprint`。

## 第 1 站 · 循环第 1 步：读问题和 topic

**打开：** `#/p/ppo/methodology/topic/20260105_trpo-to-ppo`

```console
$ expnote methodology topic list --project ppo --json
{"command": "methodology topic list", "ok": true, "data": {"items": [{"topic_id": "20260105_trpo-to-ppo", "title": "TRPO to PPO", "status": "open", "doc_count": 2, "docs": [{"doc_id": "DOC-0001", "title": "Update rule: TRPO or PPO-clip", "current_version_seq": 2}, {"doc_id": "DOC-0002", "title": "Round summary: update rule", "current_version_seq": 1}], …}, {"topic_id": "20260119_clip-vs-kl", "title": "Epsilon or KL-penalty", "status": "open", "doc_count": 1, …}], …}, …}
```

这是第一个 Methodology 讨论 topic。`20260105_trpo-to-ppo` 是一个带日期的对话
容器，不是 Run Registry 的 topic。它的第 1 轮已经关闭；`DOC-0001` v2 和
`DOC-0002` 属于它。`QST-0001` 在 `DOC-0001` 里提出，由 `FND-0001` 回答。第二个
topic 带着开放的轮次和 `DOC-0003`。

见 {doc}`../concepts/documents-and-rounds` 和
{doc}`../concepts/blueprint`。

## 第 2 站 · 循环第 2 步：读文档改写和它的批注

**打开：** `#/p/ppo/methodology/doc/DOC-0001?v=2`（使用版本选择器，或用
`?v=1` 看第一版及其批注）

```console
$ expnote methodology doc versions DOC-0001 --project ppo --json
{"command": "methodology doc versions", "ok": true, "data": {"items": [{"version_seq": 1, "annotation_count": 2, "change_note": "", …}, {"version_seq": 2, "annotation_count": 0, "change_note": "Both arms in one plan; KL target stated.", …}], …}, …}
$ expnote methodology doc show DOC-0001 --version 1 --annotations --project ppo --json
{"command": "methodology doc show", "ok": true, "data": {"doc_id": "DOC-0001", "versionSeq": 1, "annotations": [{"address": "DOC-0001/ANN-1", "body": "Both arms should sit in one plan, not two.", "status": "settled", "batchId": "BAT-0001"}, {"address": "DOC-0001/ANN-2", "body": "State the KL target before the run.", "status": "settled", "batchId": "BAT-0001"}], "batches": [{"batchId": "BAT-0001", "state": "delivered", "delivered": {"doc": "DOC-0001", "versionSeq": 2}, …}], …}, …}
$ expnote methodology show RUL-0001 --project ppo --json
{"command": "methodology show", "ok": true, "data": {"record": {"id": "RUL-0001", "kind": "ruling", "title": "One plan per comparison", "state": "in-force", "text": "Each method comparison is one pre-registered plan with both arms in it.", …}, …}, …}
$ expnote methodology show RUL-0002 --project ppo --json
{"command": "methodology show", "ok": true, "data": {"record": {"id": "RUL-0002", "kind": "ruling", "title": "State the KL target first", "state": "in-force", "text": "The KL target is written in the plan before the run.", …}, …}, …}
```

`DOC-0001` 记录了关于更新规则的问题。`BAT-0001` 带了两条用户批注之后，v1 变成
了 v2：
"Both arms should sit in one plan, not two." 成为 `RUL-0001`，
"State the KL target before the run." 成为 `RUL-0002`。两条 Ruling 都已批准并
生效。

注意精确的锚点和来源版本会保留作审计材料：这样一次改写就能一直系在引起它的
原话上，而不是变成一份匿名的摘要。

## 第 3 站 · 循环第 2 步：读第一个 Decision

**打开：** `#/p/ppo/m/DSN-0001`

```console
$ expnote methodology decisions --project ppo --json
{"command": "methodology decisions", "ok": true, "data": {"decisions": [{"id": "DSN-0001", "title": "Update rule: clip vs trpo", "question": "Which update rule does the first comparison test?", "chosen": {"label": "clip", "text": "A clipped surrogate with a trust-region target"}, "status": "review", "options": [{"label": "clip", …}, {"label": "trpo", …}], "plans": [{"id": "PLAN-001", …}], "reviewMarks": [{"mark": 1, …}], …}, {"id": "DSN-0002", "title": "Next arm: eps3 sweep or klpen", "chosen": null, "status": "open", "options": [{"label": "eps3", …}, {"label": "klpen", …}], "plans": [{"id": "PLAN-002", …}], …}], …}, …}
```

`DSN-0001` 问第一次比较检验哪种更新规则。用户选了 clipped surrogate；TRPO 仍是
另一个臂和比较基准。用户的回答连同原话一起存储（"Use the clipped surrogate for
the first comparison, with TRPO as the other arm."）。已确认的 Result 把
`DSN-0001` 推入 review（第 9 站）。

见 {doc}`../concepts/methodology-records`。

## 第 4 站 · 循环第 3 步：读已批准的 Plan 和检验链接

**打开：** `#/p/ppo/plan/PLAN-001`

```console
$ expnote decision show PPO-DEC-0001 --project ppo --json
{"command": "decision show", "ok": true, "data": {"decision": {"id": "PPO-DEC-0001", "title": "Approve PLAN-001", "layer": "research", "status": "confirmed", "confirmedBy": "agent-for-user", "confirmedOn": "2026-12-09", "authorization": "Approve PLAN-001 and run the baseline as written.", "plans": ["PLAN-001"], …}, …}, …}
$ expnote plan show PLAN-001 --project ppo --json
{"command": "plan show", "ok": true, "data": {"plan": {"id": "PLAN-001", "title": "TRPO vs PPO-clip baseline", "status": "closed", "result": "RES-PLAN-001", "approvedDecision": "PPO-DEC-0001", "closedDecision": "PPO-DEC-0003", "strictWorkflow": true, "workflow": {"approval": 1, "deliverables": {"comparison": {"review": "user", "files": ["curve"], "criteria": "Final mean return and mean KL on the toy task"}}, "checklist": {"PLAN-001-S1": {"status": "done", "deliverables": ["comparison"]}}, …}, …}, "gates": {"current": "closed", "known": true, "currentUnmet": []}, …}, …}
$ expnote methodology trace DSN-0001 --project ppo --json
{"command": "methodology trace", "ok": true, "data": {"decision": {"id": "DSN-0001", "status": "review", …}, "plans": [{"id": "PLAN-001", "prediction": "PPO-clip final mean return is within the seed spread of TRPO while its mean KL stays below the trust-region target.", "produced": ["FND-0001", "FND-0002"], …}], "findings": [{"id": "FND-0001", …}, {"id": "FND-0002", …}], …}, …}
```

`PLAN-001` 是一份检验 `DSN-0001` 的预注册：trace 显示记录下来的预测以及该计划
产出的两条 Finding。计划在运行前就写明了两个臂、合成任务、seed、读数和
"not worse" 判定。

这份计划加入了严格工作流（strict workflow）：提交时带着一份工作流契约，包含
一个 `comparison` 交付物（`review: user`，文件 `curve`，标准是最终平均回报和
平均 KL），并由已确认的研究决策 `PPO-DEC-0001` 批准（`confirmedBy:
agent-for-user`，合成授权语为 "Approve PLAN-001 and run the baseline as
written."）。后来 `PPO-DEC-0003` 关闭了它。

批准链接很重要：Plan 不能越过批准闸门，除非它检验一个现役的 Methodology
Decision 或 Question，或者记录了一条用户直接请求。

## 第 5 站 · 循环第 4 步：读已冻结的执行阶段和绑定的 Run

**打开：** `#/p/ppo/plan/PLAN-001`

```console
$ expnote exec show PLAN-001-S1 --project ppo --json
{"command": "exec show", "ok": true, "data": {"exec": {"id": "PLAN-001-S1", "plan": "PLAN-001", "stage": "S1", "status": "done", "frozen": true, "frozenOn": "2026-12-09", "rulesDecision": "PPO-DEC-0002", "rulesSha256Computed": "9042cbe1fae074f4b93943180982c50a5e9292521c76711faf4f330fda94217d", "rulesSha256Stored": "9042cbe1fae074f4b93943180982c50a5e9292521c76711faf4f330fda94217d", "rulesShaMatches": true, "runBinding": {"approval": 1, "planRevision": "4c9d0b841343815f9e8d6e06d23fa7f318915e09b1238763715625b5a08c8157", "execRevision": "b254aed8a4285161b236ffc77bb6dff8bfd294e52af9e0aa4a62c6966f04e8df", "runs": {"t2p-ppo-s1": "ppo-runs", "t2p-ppo-s2": "ppo-runs", "t2p-trpo-s1": "ppo-runs", "t2p-trpo-s2": "ppo-runs"}}, …}, …}, …}
```

`PLAN-001-S1` 依据已确认的工程决策 `PPO-DEC-0002` 冻结（`confirmedBy:
agent-for-user`，授权语 "Confirm the rules summary for the first stage; freeze
it."）。存储的规则哈希与计算出的规则哈希一致，`runBinding` 把四个 run id 都
映射到工作区 `ppo-runs`。exec 笔记本身就是
`#/p/ppo/note/exec--PLAN-001 Two-arm comparison`。要改规则就必须走偏差并重新
冻结；冻结正是把事先计划的方法与事后改写区分开的东西。

也打开四个 Run Registry 页面：

- `#/run/t2p-trpo-s1`
- `#/run/t2p-trpo-s2`
- `#/run/t2p-ppo-s1`
- `#/run/t2p-ppo-s2`

```console
$ expnote run show t2p-trpo-s1 --workspace ppo-runs --json
{"id": "t2p-trpo-s1", "status": "finished", "purpose": "TRPO arm, seed 1", "metadata": {"arm": "trpo", "seed": "1", "synthetic": "true"}, …}
$ expnote run show t2p-ppo-s1 --workspace ppo-runs --json
{"id": "t2p-ppo-s1", "status": "finished", "purpose": "PPO arm, seed 1", "metadata": {"arm": "ppo", "seed": "1", "synthetic": "true"}, …}
```

该阶段给每个臂绑定了两个 seed。在 Run Registry 里，这四条 run 属于工作区
`ppo-runs` 的 `Default` 合集和 `Two-arm baseline` topic；`run show` 的结果显示
`status: finished` 和 `metadata.synthetic: true`。绑定的 Run 属于该阶段；
`exec advance` 不会创建或启动它。

## 第 6 站 · 循环第 5 步：读 Evidence

**打开：** `#/p/ppo/ev/EV--PLAN-001 Two-arm comparison`

```console
$ expnote ev list --project ppo --json
{"command": "ev list", "ok": true, "data": {"ev": [{"id": "EV-PLAN-001-1", "stem": "EV--PLAN-001 Two-arm comparison", "recordId": "record-a1091d879286502fa9e2c6bfbb08e27d", "status": "labelled", "labelState": "filled", "labelledBy": "agent-for-user", "labelAuthorization": "These are my labels for the two arms; commit them.", "plan": "PLAN-001", "execPlan": "exec--PLAN-001 Two-arm comparison", "figures": ["trpo-vs-ppo.svg"], "runs": ["t2p-trpo-s1", "t2p-trpo-s2", "t2p-ppo-s1", "t2p-ppo-s2"], "path": "@docs/DOC-0006.md", "appendix": {"stem": "appendix--EV--PLAN-001 Two-arm comparison", "path": "@docs/DOC-0007.md"}, …}], …}, …}
$ expnote methodology doc show "EV--PLAN-001 Two-arm comparison" --project ppo --json
{"command": "methodology doc show", "ok": true, "data": {"doc_id": "DOC-0006", "file_key": "@docs/DOC-0006.md", "sha256": "36e4185aff4c39f80c1de5413efa3d1b73445f0e75a5a829be2cad1f5beef166", "text": "1: ---\n2: schema: 3\n…", "versionSeq": 2}, …}
```

Evidence 页面包含端点表和 `trpo-vs-ppo.svg`。`EV--PLAN-001` 引用了四条绑定的
Run，并且在观察记录写下之前就已渲染。它的 id 是 `EV-PLAN-001-1`，
附录是 `EV-PLAN-001-1-A`，逐行镜像
端点表。它是从 `comparison` 交付物文件 `evidence/curve.json` 登记出来的，agent
替用户给它做了标注（`labelledBy: agent-for-user`）：TRPO 是参考臂，PPO-clip 在 seed
波动范围内不差于它。

Evidence 还不是 Result：它的任务是呈现带标签的观察；用户在审阅 Result 时确认这些标签。

见 {doc}`../concepts/evidence-result-analysis`。

## 第 7 站 · 循环第 5 步：读 Result

**打开：** `#/p/ppo/note/RES--PLAN-001 Two-arm readout`

```console
$ expnote res list --project ppo --json
{"command": "res list", "ok": true, "data": {"results": [{"id": "RES-PLAN-001", "stem": "RES--PLAN-001 Two-arm readout", "plan": "PLAN-001", "status": "confirmed", "statusRaw": "confirmed", "deviationImpact": "none", "evidence": ["EV--PLAN-001 Two-arm comparison"], "path": "@docs/DOC-0008.md", …}], …}, …}
$ expnote methodology doc show "RES-PLAN-001" --project ppo --json
{"command": "methodology doc show", "ok": true, "data": {"doc_id": "DOC-0008", "file_key": "@docs/DOC-0008.md", "sha256": "e118edce9b52c219803d9e45a070e62ba833b122e7e5cc48ff24c9b7f98c0851", "text": "1: ---\n2: schema: 3\n…", "versionSeq": 2}, …}
```

`RES-PLAN-001` 确认了预先为合成玩具任务注册的 not-worse 判定：PPO-clip 的平均
回报落在 TRPO 的 seed 波动范围内，平均 KL 保持在目标以下。它由 SQLite 承载的
文档是 `DOC-0008`（`@docs/DOC-0008.md`）。用户审阅并确认了它：笔记页显示
`reviewed_by: agent-for-user`、`reviewed_on: 2026-12-09`、状态 `confirmed`、
`deviation_impact: none`，以及
`review_authorization: "Pass the two-arm readout; the pre-registered verdicts hold."`

Result 是 Plan 的判定。它本身不是 Evidence，也不是跨计划的 research Analysis。

## 第 8 站 · 循环第 6 步：读 Finding

**打开：** `#/p/ppo/m/FND-0001` 和 `#/p/ppo/m/FND-0002`

```console
$ expnote methodology show FND-0001 --project ppo --json
{"command": "methodology show", "ok": true, "data": {"record": {"id": "FND-0001", "kind": "finding", "grade": "toy", "statement": "On the toy task the clipped arm matches the TRPO arm's return inside the seed spread.", "status": "recorded", "noConsequence": null, …}, …}, …}
$ expnote methodology show FND-0002 --project ppo --json
{"command": "methodology show", "ok": true, "data": {"record": {"id": "FND-0002", "kind": "finding", "grade": "toy", "statement": "Seed variance alone explains the gap between the two arms.", "status": "recorded", "noConsequence": "It bounds the interpretation but changes no method choice.", …}, …}, …}
```

`FND-0001` 支持 `QST-0001` 的答案和 clip 选择。`FND-0002` 记录了 seed 方差的
解释，并明确对方法无后果（no-consequence）。

注意 Finding 补上了 Result 留下的解读空缺；它们不替代 Result，也不悄悄改变
Decision。第二个 topic 的文献笔记产出 `FND-0003` 和 `FND-0004`，它们支持
`QST-0002`、`RSK-0001` 以及提议中的 `RUL-0003`。

## 第 9 站 · 循环第 7 步：读等待下一轮的反馈

**打开：** `#/p/ppo/methodology`

已确认的 Result 把 `DSN-0001` 推入 review。另一个 `DSN-0002` 是开放的：
"Which arm does the next comparison run?"

```console
$ expnote methodology decisions --project ppo --json
{"command": "methodology decisions", "ok": true, "data": {"decisions": [{"id": "DSN-0001", "status": "review", …}, {"id": "DSN-0002", "status": "open", "options": [{"label": "eps3", …}, {"label": "klpen", …}], "plans": [{"id": "PLAN-002", …}], …}], …}, …}
```

打开剩下的站点：

- `DSN-0002`：`#/p/ppo/m/DSN-0002`
- `PLAN-002`：`#/p/ppo/plan/PLAN-002`
- `PPO-DEC-0004`，为 `PLAN-002` 提议：
  `#/p/ppo/decision/PPO-DEC-0004`
- Blueprint v2 提案：`#/p/ppo/methodology/blueprint`

```console
$ expnote plan show PLAN-002 --project ppo --json
{"command": "plan show", "ok": true, "data": {"plan": {"id": "PLAN-002", "title": "Clip epsilon ablation", "status": "draft", …}, "gates": {"current": "draft", …}, …}, …}
$ expnote decision list --project ppo --json
{"command": "decision list", "ok": true, "data": {"decisions": [{"id": "PPO-DEC-0001", "title": "Approve PLAN-001", "status": "confirmed", "confirmedBy": "agent-for-user", "plans": ["PLAN-001"], …}, {"id": "PPO-DEC-0002", "title": "Confirm the rules summary of PLAN-001 S1", "status": "confirmed", "confirmedBy": "agent-for-user", "plans": ["PLAN-001"], …}, {"id": "PPO-DEC-0003", "title": "Close PLAN-001", "status": "confirmed", "confirmedBy": "agent-for-user", "plans": ["PLAN-001"], …}, {"id": "PPO-DEC-0004", "title": "Choose the next arm for PLAN-002", "status": "proposed", "plans": ["PLAN-002"], …}], …}, …}
```

`PLAN-002`（"Clip epsilon ablation"）是一份检验 `DSN-0002` 的草稿。
工作流决策 `PPO-DEC-0004`（"Choose the next arm for PLAN-002"）仍在提议中；
`PPO-DEC-0001` 到 `PPO-DEC-0003` 分别是 `PLAN-001` 已确认的批准、规则冻结和
关闭。Blueprint 的提议修订 2 就在旁边等着：它增加一个 write-up 步骤和一个更晚的
longer-runs 步骤，并收紧更新规则的措辞。

注意反馈不是隐含的新设计：已确认的 Result 把旧的 Decision 标为待 review，草稿
Plan 点出下一次检验，Blueprint 提案则解释改动后的整体工作计划。

## 第 10 站 · 循环第 2 步：读 Glossary 提案

**打开：** `#/p/ppo/methodology/topic/20260119_clip-vs-kl`（Glossary 面板；
Methodology 索引 `#/p/ppo/methodology` 也会显示项目级术语）

```console
$ expnote methodology glossary list --project ppo --project-wide --json
{"command": "methodology glossary list", "ok": true, "data": {"items": [{"id": "TERM-0001", "term": "trust-region target", "level": "project", "status": "proposed", "topic": null, …}, {"id": "TERM-0002", "term": "clip range", "level": "topic", "status": "proposed", "topic": "20260119_clip-vs-kl", …}, {"id": "TERM-0003", "term": "KL-penalty variant", "level": "topic", "status": "proposed", "topic": "20260119_clip-vs-kl", …}], "topic": null, …}, …}
```

三个术语都还是提案，不是已定词汇。一个是项目级的；两个是第二个 Methodology
topic 专属的。

**你（用户）来操作：** 打开 Glossary 面板读一条提议中的术语。选择 **Agree**
让术语生效，或者按你打算采用的释义选择 **Reject** 或 **Edit and agree**。
术语由 agent 提议；只有你的操作能改变它的状态。见
{doc}`../concepts/glossary-terms`。

## 等你处理的事项

- Blueprint 修订 2，提议一个 write-up 步骤和一个更晚的 longer-runs 步骤：
  `#/p/ppo/methodology/blueprint`
- `DSN-0001`，在已确认 Result 之后处于 review：
  `#/p/ppo/m/DSN-0001`
- `DSN-0002`，开放，选项 `eps3` 和 `klpen`：
  `#/p/ppo/m/DSN-0002`
- `PPO-DEC-0004`，为 `PLAN-002` 提议：
  `#/p/ppo/decision/PPO-DEC-0004`
- `QST-0002`，开放：
  `#/p/ppo/m/QST-0002`
- `RUL-0003`，提议："No new second-order solver"：
  `#/p/ppo/m/RUL-0003`
- `WA-0001`，提议："Run the two-arm comparison before widening to a third
  arm."：`#/p/ppo/m/WA-0001`
- `TERM-0001..3`，都还是 Glossary 里的提案
- `PPO-DEC-0001` 到 `PPO-DEC-0003` 由 agent 记录的确认，它们仍会出现在
  `expnote next --project ppo --owner user` 里

这些等待事项守住了署名的边界：agent 准备候选和后果，而你批准、回答或同意。

## 下一步

- 继续完成还没做完的研究：
  {doc}`research-next-cycle`。
- 跑一次人机协作回合：{doc}`agent-round`。
