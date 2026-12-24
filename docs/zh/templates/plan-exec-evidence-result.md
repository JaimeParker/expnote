# plan、exec、evidence、result

一个 plan 走过的四类研究笔记，写成可以直接复制进项目 `templates/` 目录的 schema-3
模板。实测数字属于 evidence；plan 承载问题（`Q1`、…）和判定规则（`R1`、…），其余
页面只引用这些编号。

| 笔记 | 类型 | 放在哪（profile 的 `folders`） | 谁写 |
| --- | --- | --- | --- |
| Plan | `plan` | `plans/` | 用户，与 agent 一起 |
| Exec plan | `exec-plan` | `ops/` | agent |
| Evidence 及附录 | `evidence`、`evidence-appendix` | `evidence/`、`ops/` | agent 写，包括标签 |
| Result | `result` | `results/` | agent 写，用户审阅（同时确认标签） |

`expnote new plan|exec|ev|res` 按项目 profile 填这些模板
（`templates.files.<kind>`），缺失时回落到内置骨架。profile 的
`templates.doc_markers` 之间的说明文字不会进生成的笔记，所以模板可以自我解释。模板的
`aliases` 和 `record_id` 不会复制到新笔记。
占位符：`{{id}}`、`{{title}}`、`{{date}}`、`{{plan}}`、`{{plan_id}}`、`{{stage}}`、
`{{ev}}`、`{{appendix}}`，以及来自 profile 标题设置的 `{{rules_heading}}`、
`{{label_heading}}`、`{{observation_heading}}`。profile 标题前的节号会被忽略：
`## 3. {{rules_heading}}` 仍是规则一节；两种都有时先取不带节号的标题，
`check` 会报告这样的页面，`exec freeze` 和模板校验会拒绝。标题词之后只应再跟标点
（`## 3. {{rules_heading}}：计算细节`）。

## Plan

```markdown
---
schema: 3
type: plan
id: "{{id}}"
title: "{{title}}"
status: draft
created: "{{date}}"
owner: ""
---
# {{id}}: {{title}}

## 1. Question

一句话：我们想学到什么？

## 2. Scope

要跑什么：任务、数据、预算。

## 3. What to test

- **Q1**：方法 A 的分数是否高于基线？

## 4. Read-out rules

在任何数据存在之前写好。阈值和每种判定的用语只写在这里。

### 4.1 Rules

| Rule | Question | Quantity and where it is read | Condition | Verdict wording |
|---|---|---|---|---|
| R1 | Q1 | final score, endpoint table | difference ≥ 2.0 | above / not above / inconclusive |

### 4.2 Figure labels

| Label column | Figure | Values | Used for |
|---|---|---|---|
| Trend | 1 | rising, flat, falling | Q1 |

## 5. Alternatives and prior evidence

还考虑过什么，哪条 decision 或 finding 把它排除了。
```

在 plan 被批准之前保持 `status: draft`；批准后把 decision id 记进
`approved_decision`，关闭时记入 `closed_decision` 和 `result`。

## Exec plan

每个阶段一份 exec plan（`PLAN-001-S1`）。它承载命令、服务器和**规则摘要**：plan 的
每条规则怎样计算，不写自己的阈值。`exec freeze` 会把这一节的哈希存进 `rules_sha256`，
之后再改就需要登记一条 deviation。

```markdown
---
schema: 3
type: exec-plan
id: "{{plan_id}}-{{stage}}"
plan: "[[{{plan}}]]"
stage: "{{stage}}"
status: draft
created: "{{date}}"
servers: []
expnote_topic: ""
rules_decision: ""
approved_by: ""
new_rules: false
rules_sha256: ""
frozen_on: ""
---
# Execution plan: {{plan}} {{stage}}

Plan: [[{{plan}}]]。

## 1. Setup

这个阶段跑什么：每个 run、它的设置和种子。

## 2. Materials and commands

脚本、环境、参数、输出路径。

## Rules summary (needs confirmation)

规则、阈值和判定以 plan 第 4 节为准；这一节只固定每条规则怎样计算。

| Rule | Data source | Window and aggregation | Script |
|---|---|---|---|
| R1 | eval/score | 最后 5 次评估取平均，再对种子取平均 | endpoint.py |

## 3. Risks and resources

可能让这个阶段失效的风险，以及每个风险的退路。
```

`approved_by` 记录谁批准了规则（`user`，或者在没引入新的判断规则时是 agent：
`exec freeze --self-approve --no-new-rules`）；
`new_rules: true` 表示这个阶段引入了需要 decision 的新规则。

## Evidence 页

四个区块，顺序固定。端点表和标签表是两件不同的事：前者是数字，后者是图看起来怎样。
标签列就是 plan 第 4.2 节声明的那些列。

```markdown
---
schema: 3
type: evidence
created: "{{date}}"
plan: "[[{{plan}}]]"
exec_plan: "[[exec--{{plan_id}} {{title}}]]"
question: "Q1"
status: rendered
figures: ["figure-name.svg"]
runs: ["run0001"]
appendix: "[[{{appendix}}]]"
labelled_by: ""
labelled_on: ""
label_authorization: ""
---
# {{ev}}

回答：plan [[{{plan}}]] 的 Q1（规则 R1）。

数字、run 身份与来源见附录 [[{{appendix}}]]。

## Figures

![[figure-name.svg]]

## Endpoint table

| Run | Final metric | Secondary metric |
|---|---|---|
| A |  |  |
| B |  |  |

## Figure labels

| Run | Trend |
|---|---|
| A |  |
| B |  |

## Observation
```

`status` 从 `rendered` 走到 `labelled`；没有适用的标签时是 `label-na`。标签和
**Observation**（写看到什么，不写判定）由 agent 填写并提交；`label_authorization`
保存用户的原话，或把打标签交给 agent 的已确认 decision。用户在审阅 result 时确认标签，
也可以自己在页面上填。最短的顺序是把两者和页面一起发布：

```bash
expnote ev publish <EV> --from-file page.md --expected-sha256 <SHA> --apply
expnote ev register <EV> --exec <EXEC> --from-file outputs.json --apply
expnote ev label commit <EV> --authorization <DECISION_ID> --apply
```

提交之前，`check` 会报告 `EV.OBSERVATION_BEFORE_LABEL`。result 被退回后，对改过的页面
再执行这三条命令，然后 `res submit`。

没有适用的标签时（例如审计），把标签表留空或删去，并记录原因；这样的页面也可以没有
`figures`：

```bash
expnote ev label commit <EV> --not-applicable "<原因>" --authorization <DECISION_ID> --apply
```

## Evidence 附录

与 evidence 页成对的笔记，承载数字和来源，让用户读的那页保持简短。它的表格与
evidence 页逐行对应。

```markdown
---
schema: 3
type: evidence-appendix
created: "{{date}}"
parent: "[[{{ev}}]]"
plan: "[[{{plan}}]]"
runs: ["run0001"]
expnote_snapshot: ""
generated_by: "agent:{{model}}"
---
# {{appendix}}

Evidence 页：[[{{ev}}]]。

## Run identity

| Run | Method | Seed | Notes |
|---|---|---|---|
| run0001 | A | 1 |  |

## Tables

完整表格：图所依据的每一行、每一列。

## Checks

核对过什么：各 run 共用任务和种子集合，图按 profile 前缀复制进了 images 目录，
没有静默重跑。
```

## Result

每个 plan（每个循环）只有一条最终 result。它引用证据，点名 deviation，给出每条规则的
判定，然后解读。它陈述发现，不写后续计划。

```markdown
---
schema: 3
type: result
id: "{{id}}"
plan: "[[{{plan}}]]"
status: draft
evidence: ["[[{{ev}}]]"]
decisions: []
reviewed_by: ""
created: "{{date}}"
deviation_impact: none
submitted_on: ""
reviewed_on: ""
review_authorization: ""
---
# RES-{{plan_id}} {{title}}

## 1. Summary

- **Q1**：一两句话的答案（R1）。

## 2. Execution and deviations

相对冻结规则的每条 deviation，以及它是否影响判定。

## 3. Verdicts by rule

| Rule | Condition | Observed | Verdict | Evidence |
|---|---|---|---|---|
| R1 | difference ≥ 2.0 |  |  |  |

引用条件原文，并使用 plan 里的判定用语，不要重新松散地表述。

## 4. Interpretation

这些判定对每个问题意味着什么。自己的推断要标明。

## 5. Exploratory analysis

注意到了但没预注册的东西。明确说明这是探索性的。

## 6. Scope and limits

这个结果不覆盖什么：任务、种子、预算、墙钟成本。
```

`deviation_impact` 是 `none | weak | moderate | affects`。agent 提交
（`res submit`，它会记录并让 plan 满足 gate 后进入 `read-out`）；用户读过之后通过
（`confirmed`）或带备注退回。通过即同时确认它所依据的证据标签；提交记录里保存每个
evidence 页被审阅的版本。退回会在笔记末尾追加 `## Review remarks` 一节并把
它放回 `draft`。

profile 的 `names.res` 可以使用 `{id}`（`RES-PLAN-001`，`plan reopen` 之后是
`RES-PLAN-001-cycle2`），这样两个循环的页面不会重名。

## 这四类笔记怎么互相链接

- plan 点名批准它的 decision，关闭后点名它的 result。
- exec plan 链接它的 plan 和冻结规则的 decision。
- evidence 页链接 plan、exec plan 和附录；附录反向链接并列出 run。
- result 链接 plan，以及它依据的每个 evidence 页。

同一个循环的 methodology 一侧——plan 测什么、它的结果产出了哪些 Finding、确认的结果
会写哪些 review mark——见 {doc}`../guides/agent-protocol`。

## 提交前的检查清单

- 每个问题只有一句，规则在任何数据之前就写好了。
- evidence 页里的每个数字在附录里也有，逐行对应。
- 标签已提交，并引用用户的原话或委托打标签的 decision；或者页面已标为不适用并写明原因。
- result 对每个规则编号给出判定，每条 deviation 都列出并标明影响。
- `expnote check` 在这些笔记上没有 `FAIL`。

## 参见

- 生命周期与 gate：{doc}`../concepts/state-machines`。
- evidence 与 result 页面：{doc}`../guides/web-ui-research`。
- 与它们配套的 run 记录：{doc}`training-record-example`。
