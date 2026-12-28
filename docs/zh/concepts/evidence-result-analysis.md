(zh-evidence-result-analysis)=

# Evidence、Result 与 Analysis：各自是做什么的

Evidence、Result 和研究 Analysis 是三种用途不同的读解产物。执行阶段之后用
Evidence，为一个 Plan 循环写一份 Result，只有当多个已确认的 Result 需要共同
解释时才考虑 Analysis。

通常由 agent 渲染或起草这些对象，但其中任何一种你也可以自己写。必须由你这一侧
通过的闸门是：你审阅 Result（同时确认它所依据的 Evidence 标签），以及决定是否需要一份 Analysis。

下面的比较区分每种产物的范围、作者以及必须由用户完成的动作。

| | Evidence（EV） | Result（RES） | 研究 Analysis |
| --- | --- | --- | --- |
| 范围 | 一个 EXEC 阶段 | 一个 Plan 循环 | 跨多个已确认的 Result |
| 谁来写 | agent 渲染并注册它 | agent 写并提交它 | 只有用户决定后 agent 才起草 |
| 必须的用户动作 | 没有单独的动作：随 Result 一起确认标签（也可以自己填） | **审阅并确认或退回** | **决定要不要写一份** |
| 状态 | `rendered` → `labelled` 或 `label-na` | `draft` → `first-read` → `confirmed` | 总览文档状态 |
| 创建它的命令 | `expnote new ev --plan PLAN --exec EXEC --title "..." --apply` | `expnote new res --plan PLAN --title "..." --apply` | `expnote new analysis --title "..." --results RES-A --results RES-B [--plan PLAN] [--apply]` |
| 它喂给什么 | 给一个阶段提供打过标签的观察 | Plan 的判定和被检验的 Decision | 方法论改动和下一轮 |

## Evidence

EV 是观察：由一个 EXEC 阶段绑定的 Run 渲染出的图表、表格和其它输出。Evidence
不是判定。标签由 agent 填写并提交，引用你的原话或委托打标签的已确认 decision；没有适用
标签的页面标为 `label-na` 并写明原因。

evidence 页面属于它的 Plan，并以 Plan 命名：`EV-<plan id>-<n>`，按页面入库的顺序
从 1 编号；附录是 `EV-<plan id>-<n>-A`。命令和页面都显示这个 id，所有 EV 参数除了
record id 和 stem 之外也接受它。它也是这一页的文档 id
（`docId`）和批注地址的开头，例如 `EV-PLAN-001-1/ANN-2`。旧版本写入的项目在这些地方
仍是 `DOC-` 编号，直到用 `expnote project ids` 替换。以文件保存的 evidence 没有这个 id，仍用 stem。

页面的图片是它的附件，由 expnote 和页面一起保存；生成图片的脚本或数据用
`expnote attach add` 添加。登记时按附件和 SHA-256 记录每张图片，所以移动或删除原图片文件
不影响登记，而附件变化会让登记过期。

示例里，`EV--PLAN-001 Two-arm comparison` 是 `EV-PLAN-001-1`，附录为
`EV-PLAN-001-1-A`。它包含四次绑定 run
（`t2p-trpo-s1`、`t2p-trpo-s2`、`t2p-ppo-s1`、`t2p-ppo-s2`）和
`trpo-vs-ppo.svg`。agent 替用户给它打了标签（`labelledBy: agent-for-user`；
`recordId: record-a1091d879286502fa9e2c6bfbb08e27d`）：TRPO 是对照组，PPO-clip
在 seed 波动范围内不逊于它。

## Result

RES 是 Plan 针对其预测的判定。它记录 Plan 量了什么、预注册的决策怎么读、偏差、
局限以及由此产生的状态。每个 Plan 循环只有一份 Result；重开的循环会得到
`-cycleN` 形式的 id。在 Plan 可以结题之前，用户要审阅并确认它。

示例的 `RES-PLAN-001` 判定：PPO-clip 的最终
平均 return 在 seed 波动范围内与 TRPO 相当，同时平均 KL 低于信赖域目标。用户在
Result 页面审阅并确认了它（`reviewed_by: agent-for-user`、`reviewed_on: 2026-12-09`、
`review_authorization: "Pass the two-arm readout; the pre-registered verdicts hold."`）；
它不是画出那四条曲线的自动产物。

## Analysis

Analysis 是跨多个已确认 Result 的可选综合。它问的是跨循环或跨研究变了什么，
以及这个结论如何改变方法论。用户决定是否需要这项综合；只有在用户选择要继续之后，
agent 才创建这份总览文档。

该命令会拒绝未确认的 Result。不带 `--apply` 时只预演（退出码 4）；`--apply`
把总览文档写进 `annotations.sqlite`，编号沿用项目的文档计数器。

```console
$ expnote new analysis --title "Clip vs trust region so far" \
    --results RES-PLAN-001 --project ppo --json
{"command": "new analysis", "ok": true, "data": {"applied": false, "created": [{"path": "@docs/Analysis--Clip vs trust region so far.md", …}], "dryRun": true, "leftoverPlaceholders": [], "results": ["RES-PLAN-001"], "title": "Clip vs trust region so far", "writing": {"template": "**How to write this page** …", "rules": []}}, …}
```

在全新的示例上加 `--apply` 会把同一份 Analysis 写成 `DOC-0010`
（`@docs/DOC-0010.md`），带一张 Results 表链接到 `RES-PLAN-001`（`confirmed`）、
`PLAN-001`，以及综合、方法论后果和开放问题这几个待写章节。

Analysis 可以像 Evidence 和 Result 一样归属于一个 Plan：创建时加 `--plan`，或之后用
`expnote analysis set-plan` 设置。计划页面会在“分析”下列出它，分析页面会显示所属计划。
它引用的 Result 仍可来自其他 Plan，而且它不影响计划的状态或关卡。

{doc}`../tutorials/research-next-cycle` 会在 `RES-PLAN-001` 和第二个 Plan 已确认的
`RES-PLAN-002` 之上写出跨 Result 的 Analysis：它要回答后续证据是否改变下一组实验，
或改变对信赖域的解释。

## 三种叫做 Analysis 的东西

```text
Run 字段 Analysis        每条 Run 的叙述性评论，在 run 行上
Run 登记库分析文档        collection 级，跨多个 Run 的 Markdown/引用
研究 Analysis             项目级，跨多个已确认 Result 的综合
```

Run 字段不是 Result。Run 登记库的分析文档可以引用多条 Run 记录，但它不证明一个
Plan 的判定。见 {doc}`run-registry`。

## Finding 既不是 EV，也不是 RES 或 Analysis

Finding 是一条有来源的陈述或解释，链接到 Decision、Ruling、Question 或 Risk。
它可以来自 EV、来自 RES，或来自综合的 Analysis，但它是一条单独的方法论记录。
每个 Plan 产出的 Finding 都必须在该 Plan 结题前处置完毕。
