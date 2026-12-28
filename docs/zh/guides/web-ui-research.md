# Research Web UI

`expnote web` 用一个进程提供两个应用：`/` 上的 Run Registry
（{doc}`web-ui-runs`）和 `/research/` 上的 Research Web UI。Research 页面读的是
已登记到 expnote 的研究项目：plan、exec plan、evidence、result、execution
decision、TODO，以及用户真正动手的 methodology 页面。

```bash
expnote web                      # http://127.0.0.1:8765/research/
expnote web --demo               # 内置的合成示例
```

Web UI 提供三种可选语言模式——**English**（英文）、**简体中文**和
**中英混杂 · Mixed**——可通过工具栏中的语言切换器选择，Run Registry（`/`）与
Research Web UI（`/research/`）通用。当前模式优先由 URL 参数
`?lang=en|zh|mixed` 决定；没有该参数时在两个应用间共享记忆，默认是
**中英混杂 · Mixed**，保留最初的中英混杂文案。切换语言会原地更新已打开的页面，
不会重新加载，也不会丢失打开的表单与草稿；标准术语与标识（如 `PLAN`、`EV`、
`RES`、`SQLite`、`Plotly`）在每种模式下都不翻译。写操作由页面先做预览，
点下去才落地；对应的 CLI 命令见 {doc}`agent-protocol`。

## `#/` —— 项目索引

每个已登记项目一个面板：名称、健康状态一行（失败检查数、警告数、索引年龄）、
按状态分的 plan 计数、*Waiting on you*、agent 队列大小、最近的 run 以及环境
warning。读不到的项目会显示错误码和 remediation，而不是计数。一个项目都没登记时，
页面直接印出登记项目或打开内置示例的命令。

## `#/p/<project>` —— 项目总览

总览是状态板。头部是项目名、一句健康结论（链接到 *Health*）、plan / decision /
TODO 的计数。

- **Waiting on you** —— 等待你批准的 execution decision（`<PROJECT>-DEC-0001`，
  也就是 plan 的决定），加上属于你的 TODO。每行 decision 都链到它的卡片。可以在这里
  手工加一条 TODO。
- **Plans** —— 每个 plan 一行：id、标题、状态、result 状态、evidence 数、
  decision 数；已关闭和被取代的 plan 折叠起来。
- **Methodology** —— 与 methodology 页队列相同的三个计数，每个都链到该页。
- **Decisions by plan** —— 每个 plan 一条泳道，按日期排它的 decision：显示所有未关闭的
  plan 和最近关闭或被取代的三个，其余点击「显示全部」展开。
- **Latest decisions** —— 最新的 execution decision，按天分组。
- **Recent runs** —— 关联工作区里的 run。
- **Agent queue** —— 属于 agent 的 TODO，按种类分组；环境 warning 折进同一个面板。

总览除 TODO 勾选、decision 链接和 **Storage** 控件之外是只读的。Storage 会先预览、
再应用 evidence 或 result 在项目本地 Markdown 文件夹与 split 研究存储之间的移动。

### 两个队列不是同一个队列

这个区别很重要，因为两个页面都在说“等待”：

| 页面 | 统计的是什么 |
| --- | --- |
| 项目总览的 *Waiting on you* | agent 为一个 plan 提出的 **execution** decision（`…-DEC-…`），以及属于用户的 TODO |
| methodology 页的 *Your queue* | 恰好三类：**待批 Ruling 文字**、**待你决定的 Decision**（`DSN-…`）、**待重看的 Decision** |

execution decision 在它自己的卡片上批准（`a` 批准、`r` 驳回，都先给预览）。
methodology 的 Decision 在 methodology 页或它的记录页回答，绝不在总览上回答。

## `#/p/<project>/methodology` —— methodology 页

只有用户能做的事，都在这里做。头部第一个链接打开 **Blueprint** 页
（`#/p/<project>/methodology/blueprint`，见下）；生成的 **Link map** 从那里
进入。自上而下：

```{figure} /_static/img/ui-methodology.svg
:alt: methodology 页的示意：三项待处理队列、RUL-0001 与 RUL-0002 已生效而 RUL-0003 等待批准或驳回的 Ruling、DSN-0002 待回答与 DSN-0001 待重看的 Decision、生成的 mind map，以及审阅完成对话框。
:width: 100%

示例项目 `ppo` 的 methodology 页：队列、有一条提案在等你的 Ruling、Decision 分组、
现算生成的 mind map，以及审阅完成对话框。
```

1. **Your queue（待你处理）** —— 计数加一行一条，每行链到那条记录：等待批准的
   Ruling 文字、轮到用户的 open Decision、待重看的 Decision。空的时候显示
   `没有等你做的事。`
2. **Rulings**，分四组：*subject*、*constraints*、*main-line*、*evaluation*。
   每张卡显示生效中的文字。有待批提案时多出一块“proposed: new text”，带原因、
   所属 topic 和 **批准 / 驳回** 按钮；这个操作会指明页面当时显示的文字 id，所以
   期间文字变了就会被拒绝，页面重新载入。生效 Ruling 超过 15 条时页面印一条软上限
   提示。
3. **Decisions**，分四组：*待你决定*（每个选项一个按钮，可以顺带写一句可选的话）、
   *待重看*（keep、change、reopen）、*已决定*（按 topic 分组、折叠，可 reopen）、
   *agent 按已公布方法决定*（显示方法引用，可 reopen）。项目首页只统计这三类。
4. **Questions**（open 的，连同回答它的 Finding）和 **Risks**（带 fallback 和
   它依赖的 Decision）。
5. **你请求的、还没有记录关联的 plan**：只读，预测明确标为 agent 的，不是你的。
6. **Topics**（整幅宽）和生成的 mind map 入口。
7. **页脚**（折叠）：*working agreements* 和 *glossary*，提案状态时给同意 / 驳回，
   已同意时给 retire；细化项目级术语的条目会显示它细化了什么。见
   {doc}`../concepts/glossary-terms`。
8. **Archive**（折叠）：旧 ruling、`DQ-` decision、topic map 和 roadmap 节点，
   可按旧 id 搜索。只读；项目 adopt 之后才显示。

项目还在旧模型上时，头部有一枚 `尚未 adopt` 标记，旧写接口在那时会被拒绝
（{doc}`upgrade-and-rollback`）。

## `#/p/<project>/methodology/blueprint` —— Methodology Blueprint

**Blueprint** 页是项目方法的主要全景视图（methodology 页头部的第一个链接）；见
{doc}`../concepts/blueprint`。
它把方法显示为 phases × parts 网格中的有序步骤流水线，每一步指向支撑它的
Ruling、Decision、Question 和 Risk。步骤状态总是由这些记录实时计算，从不存储；
批准或驳回一个版本也从不修改任何记录。生成的 **Link map** 仍可从 Blueprint 的
次级 **Link map** 按钮进入（`#/p/<project>/methodology/map`）。

自上而下四个部分：

1. **Where we are** —— 网格上方生成的 **Version to build first** 一行统计 `now` 步骤中
   已定 / 总数（`scope: later` 的步骤属于延后，从不计入），下面用两种视图显示同一批
   步骤，由 **Flow | Table** 开关切换（默认 Flow，选择会记在浏览器里）。每个步骤占一行：
   状态符号（`●` 已定、`◐` 未确认、`◇` 仅在文档中、`○` 开放、`↻` 审阅中、`≠` 冲突、
   `✕` 缺失、`◷` 延后），然后是它的**短标签**（没有时用截短的标题；行内 `$…$` 公式会
   渲染）。需要关注的步骤用较重的字体，步骤上有开放风险时带一个小 `!`。悬停或聚焦步骤
   （触屏上点按）会显示卡片：完整标题、摘要、状态文字、记录 id 和它适用的其他 phase；
   点击则在流水线提纲中打开恰好这一步（展开并滚动到位）。适用于多个 phase 的步骤会在
   每个 phase 中出现，以 `→` 标为沿用，并显示其真实状态。*Flow* 把 phase 画成由箭头相连
   的列，表头写明“已定 n/m”，有步骤的 part 各列一次，最后是“沿用”组；步骤多的 phase
   更宽或分两列，窄屏上各 phase 上下堆叠。*Table* 是 parts × phases 网格：空格保持空白，
   只含 `later` 步骤的 part 没有行（表下用一行淡色文字点出这些 part）。`later` 步骤放在
   一个紧凑的条带里。页面上唯一的 **Hide later steps** 开关就在这里，条带和流水线中
   的 later 步骤都随它折叠。
2. **流水线提纲** —— 按顺序列出各 phase 及其步骤（标题、摘要、状态符号、关联记录、
   开放风险标记、文字可能过期的提示）。步骤上开放或审阅中的 Decision 可以在它的
   卡片上直接回答。**Needs attention** 位于该部分顶部，列出状态为 `open`、
   `in_conflict` 或 `missing` 的步骤。点击步骤行的任意位置（链接、标签和按钮除外）即可
   展开或收起；行首的 `▸` 按钮在键盘上起同样作用。行上的 **Comment** 胶囊显示该步骤已有
   的评论数（有未发送文字时显示琥珀色的 **Draft**），点击后展开步骤并把光标放进评论框。
3. **What changed** —— 待批提案（同一时间只有一份）及其原因和逐步 diff，带
   **Approve** / **Reject** 按钮；用户自己的点击会记录其原话，批准后的版本成为不可变
   快照。已批准的版本可按版本号查看（当前版本就是页面本身，所以没有 *View* 按钮），并能比较任意两个版本的差异。
4. **All records sorted** —— 每条生效中的 Ruling、Decision、Question、Risk 恰好出现
   一次。该部分默认折叠，每组带计数；*Not placed* 非空时始终展开。分组：*Not placed*、
   *Defines a step now*、*Later stage*、*Parked*、*Principle*、*Overtaken*、*Closed*。
   每一行都链到对应的记录，并写出它支撑的步骤名。

还没有 Blueprint 时，页面显示 agent 用来提议一份的命令。步骤或记录行可以接受用户的
评论；它们会在 `methodology inbox` 的 `blueprintComments` 下到达 agent。提案不会
自行批准：用户在本页审阅、可选地编辑，然后批准或驳回。步骤的 **Edit this step** 表单
（短标签、在 phase 内的位置、摘要等文字字段）作用于待批提案；没有待批提案时，则从已批准
版本开始一份新提案。像 Research Web UI 的其他写
操作一样，期间版本已变的页面会被 `PAGE_STALE`（HTTP 409）拒绝并重新载入。

## `#/p/<project>/m/<id>` —— 记录页

任何 id 都能打开：`RUL-`、`DSN-`、`QST-`、`FND-`、`RSK-`、`WA-`、`TERM-`、
`BAT-` 批次、`DOC-` 文档，以及在已 adopt 的项目上的旧 id（`PRJ-DEC-0103`、
`DQ-0025`、`MD-0001`、`map:<topic>:N4`、`roadmap:R1`，还有短形式 `#103`、`N4`、
`D103`）。页面显示：

- 记录正文（Decision 的问题和选项，被选中的那个有标记）；
- **你的话** —— 库里按用户原话保存的内容，逐字，连同它来自哪个对话框；
- **Migrated standing** —— 旧模型已决定的记录，按迁移文字显示，绝不显示成用户写的
  句子；
- **Links**（出和入，带关系和注释）和 **Sources**（种类、标题、锚点，以及
  `changed` / `not found` 状态）；
- Decision 的 **Trace**：支持与反对它的 Finding、测试或产出它的 plan、依赖它的记录、
  它取代了什么；
- 旧 id 的 **Archive** 和 **Successors**：只读行和接替它的记录（或
  `已归档，无接替。`）；
- **History**：每条事件的动作、执行者和时间。

短 id 有歧义时（`N4` 出现在两个 topic 里）会返回 `AMBIGUOUS` 和候选，而不是乱猜。

## `#/p/<project>/methodology/map` —— 生成的 mind map

这是生成的链接地图，从 Blueprint 页的次级 **Link map** 按钮进入
（`#/p/<project>/methodology/map`），并带有返回 Blueprint 的链接。什么都不存：
每次加载都从活跃链接生成。节点按种类分区（*Rulings*、*Decisions*、
*Questions*、*Risks*、*Plans*、*Findings*），区内按集合或 topic 分组。边是两条
节点之间的活跃链接。可选把每个节点的来源显示为叶子；孤点（没有任何边的节点）
单独列出而不画出。已 adopt 的项目上，旧的 topic map 和 roadmap 出现在归档区，
只读。

## `#/p/<project>/methodology/topic/<topic>` —— topic 页

面板按阅读顺序：

- **Latest from the agent** —— 最新 brief，排在最上面，附上次 brief 之后发布的文档
  和需要你处理的 decision。
- **Rounds** —— 每轮一张卡，`#3` 和它的模式；开放轮带 *close this round* 控件：
  可选的说明、可选的一句话（按你的话记录），然后关闭。该轮里还开着的 decision
  仍然开着，并作为 carried 报告出来。
- **Documents** —— 这个 topic 的每篇文档，带种类和编号。
- **Raised here** —— 在本 topic 提出的 Ruling、Decision、Question、Risk 和 Finding
  （标了“无影响”的 Finding 会说明并给出原因）。
- **批注批次** —— 每批一行，以及它对 agent 的要求（`已交给 agent：rewrite`、
  `已交付：DOC-0004 v2`、`你的笔记`、`已发布，尚无指示`）。
- **旧模型面板**（已 adopt 的项目只读）：未定的 `DQ-`、decision 问题、旧 ruling。
- **Find in topic**、topic 的 **Glossary**（同意 / 编辑后同意 / 驳回；已同意的术语
  折叠起来可 retire），以及该 topic 存的 **Algorithm Flow** 图。

当前模型里已经移除、不要去找的：Confirm Queue、“已代你确认”面板、Current Rulings、
Carried-Forward feedback、*标为已处理*、轮次批准和 topic 评论表单。

## `#/p/<project>/methodology/doc/<DOC>` —— 文档页

版本选择器列出每个已存版本，diff 视图比较其中两个。就地修改过的版本显示
`· 已修改 N 次`。出新版本时，批注留在它们被写下的那个版本上 —— 那是历史，不会往前
带。修改某个版本时，批注仍留在该版本上（见
[修改文档](#修改文档修改此版本或另存为新版本)）。

**保存批注即对 agent 可见；审阅完成才交给它处理。** 字段与交付规则见
{doc}`../concepts/annotations`。**保存**（`POST …/docs/{id}/annotations`）发布一条
不属于任何批次的批注：agent 可以读和回复，但不会为它修改文档，文档的新版本也会被
拒绝（`DRAFTS_PENDING`）。在有回复或发送之前，可以编辑或删除它（`PATCH` /
`DELETE …/annotations/{id}`）。**审阅完成（发送 N 条批注）**随后列出尚未发送的
批注、两个勾选框 —— **rewrite**（agent 给这篇文档一个新版本）和 **research**
（agent 在这个 topic 里写一份新文档）—— 以及给 agent 的**备注（note）**，并向
`POST …/docs/{id}/review` 发送
`{versionSeq, request: {rewrite, research, note}, counts: {send: 3, notes: 0},
selection: [{id, expectedVersion, body?, intent?, category?}]}`。旧版本 expnote
遗留的草稿以同样方式列出和发送：

- 勾选且类别不是 `note` 的批注合成**一批**已发布的批次，用这个 request
  作指示。这一批接受任何交付方式，所以 agent 可以用 `doc publish --for-batch`
  （rewrite）、`doc new --for-batch`（research）、`batch deliver --records` 或
  `batch deliver --ack` 结掉它 —— 两个框都不勾就是“只读一下”；
- 勾选的旧 `note` 草稿另成一批，作为**你的笔记**保存并即时关闭（现在保存的
  笔记保存时即落定，不再列出）；
- 只有笔记时，只创建笔记那一批，对话框的 request 控件也会隐藏：没有东西可发给
  agent 时，勾 rewrite 或 research、或留下 note 都会被拒绝（`USAGE_BAD_OPTION`，
  `422`）。

每条批注的**类别**表示这一条要求 agent 做什么（在有回复或发送之前可以修改）：

| 类别 | 要求 | 归入 |
| --- | --- | --- |
| `read`（默认） | 读它；agent 用 `batch deliver --ack` 确认 | send 批次 |
| `dispatch` | 把批注正文描述的事做掉 | send 批次 |
| `revise` | 这篇文档的一个新版本 | send 批次 |
| `note` | 什么都不要求：作为你的笔记保存，发布时即关闭 | 自己的一批 |

发布 request 和类别一样是保留的内部键（`request:send`），固定在代码里，也从不出现在
发布对话框里：改名、禁用某个对话框选项，或让它必须填写文字，只影响用那个选项发布的
批次，永远不改变某个 request 或类别授权什么。库里已有的、键为 `read` 或 `dispatch`
的用户选项仍服务于它自己的批次，旧载荷（`{action, shownActions}`、
`{byCategory: true, counts}`）也仍按原来的方式发布。

每个草稿都带自己的类别（`POST …/drafts` 的 `category`，草稿阶段
`PATCH …/annotations/{id}` 的 `{category, expectedVersion}`；发布之后不再变）。
计数与草稿不再一致时拒绝（`BATCH_DRAFTS_CHANGED`，`409`），你重新加载页面再发布。
计数没变、只是正文被改过时，返回的是版本冲突。发布的响应是
`{batches: [...], settled: [...]}`，request 那一批带着它
（`request: {rewrite, research, note}`；`category` 仍是 `null`）。这次点击按你的话
记录：`Publish 3 annotations: rewrite + research; note: …`。

取消或 Esc 关闭对话框且不发布。发布之后，每一批先显示 `已交给 agent：read` 或
`已交给 agent：rewrite + research`，然后显示 `已交付：DOC-0004 v2` 并链到那个版本；
笔记批次显示 `你的笔记`（`read` 批次被确认之后也显示 `你的笔记`）。在对话框存在之前
发布的批次显示为历史。

**随手提问（Ask now）。** 选中文字直接提问，不必发布任何东西：页面向
`…/docs/{id}/asks` 发送 `{expectedSha256, anchor, body}`（页面知道版本时还带
`versionSeq`，同一段文本存过多次时提问仍留在提问的那个版本上），把这条批注**立即发布**，
带 `ask: true` —— 没有草稿、没有批次，状态 `open`。agent 下一次 `methodology
inbox` 会在 `asks` 里看到它，用 `methodology reply` 回答（记为 answered，并从那个
列表移出），你在讨论串里再回一句它又会回到列表；把它结掉就关闭了。页面允许你在哪个
版本上批注，就可以在哪个版本上提问，旧版本也可以。它从不属于任何批次：
`doc show --annotations` 把所显示版本上的提问单独列在 `asks` 里（无论是否已回答），
`methodology inbox` 只列还在等 agent 的那些。

agent 在回复框里回答一条批注（Markdown 与 LaTeX 会被渲染），或在命令行用
`methodology reply DOC-0042/ANN-1 --body-file F` 记录一个 `--outcome`，或用
`--status settled` 结掉一条旧版批注——`read` 批次的所有批注都被结掉（或
dismissed）时该批关闭。在 workflow-v2 批注上，满足要求的回复会让它保持
`answered`：读之前显示为未读，读过之后就没有任何事在等你。你可以追问或结掉它；
`methodology confirm-delivered` 让 agent 来结掉它。
类别对应的动作固定在代码里；发布对话框的选项是数据（`methodology batch-actions
set`，按用户的话），服务于旧的发布路径：选项可以改名、禁用，或设成必须填写文字。
按类别功能出现之前发布的批次 `category` 为 `null`，页面因此显示那个选项当时保存的
标签。

每条批注是一段带头像的对话；在这一页还可以对已有批注的文字直接回复、在一处高亮的多条批注之间选择、编辑或删除自己尚无回复的批注。Overview 和 Runs 页面相同，只是没有批次。头像在**设置 → 个人 → 头像**里设置（整个页面见 {doc}`settings`）。见 {doc}`../concepts/annotations`。

### 文档里的图表

```` ```mermaid ```` 代码块在所有 Markdown 视图里都渲染成图表卡片——methodology 文档、
Plan、Evidence、Result、Analysis、笔记，不再只限于 Runs。卡片始终与正文栏等宽，控件条在画布上方，
高度随图的形状（160 px 到窗口的 60%）；图居中适配，不会放大超过原始尺寸。拖动平移；**Ctrl/⌘ + 滚轮**（或触控板捏合）缩放——
单纯滚轮仍然滚动页面，第一次会给出一行提示。卡片上的 `−`/`+`/`适中` 与双击用于缩放和复位；
**展开**在查看器里打开图表，滚轮直接缩放（Esc 或点击背景关闭）；`⋯` 里是**源码**与**复制源码**。
画布获得焦点后：`+`/`−` 缩放，`0` 适应窗口，方向键平移。触屏上图表处于适应状态时页面照常滚动，
双指捏合缩放。Mermaid 解析不了的图显示“无法渲染图表：…”，并附源码和复制按钮。

代码块自己的文字仍保留在页面里（只是视觉上裁掉），所以图表附近的批注位置不受影响；
图表本身不能被批注。

## 关闭轮次与导出包

关闭轮次是用户的操作。topic 页把你写的那句话按你的话存下来，然后若已设置目录
（`methodology export-dir --set DIR`）就写导出包。页面报告写了哪些文件；没设目录时
关闭仍然成立并报告 `EXPORT_DIR_UNSET`，导出包写失败则报告 `EXPORT_FAILED`，
同样不撤销这次关闭。

## 过期卡片与超时

每次页面写操作都会带上页面当时显示的内容。日常会遇到两种拒绝：

- **`PAGE_STALE`（HTTP 409）** —— 卡片在页面加载之后变了（轮次号动了、对话框选项
  变了、术语被改写了）。什么都没写；页面重新载入，让你再看一遍。
- **`TIMEOUT`** —— 写操作超过 30 秒。页面无法知道这次操作是否被记录；它保留当前
  状态，并让你先重载再操作。

请求还在进行的卡片，再点也不会发第二次，所以连点批准按钮不会批准两次。

## 键盘快捷键

按 `?` 显示列表。在输入框里打字时按键不起作用。

| 按键 | 动作 |
| --- | --- |
| `/` | 聚焦搜索框 |
| `j` `k` | 列表中的下一项 / 上一项 |
| `Enter` | 把选中项作为页面打开 |
| `Esc` | 关闭预览或帮助，或离开搜索框 |
| `[` `]` | plan 的上一个 / 下一个标签页 |
| `a` `r` | 批准 / 驳回选中的 proposed decision（先给预览） |
| `?` | 显示或隐藏快捷键帮助 |

## 修改文档：修改此版本，或另存为新版本

在 Plan、Evidence、Result、Analysis 页面和 Runs 文档（`#/doc/<id>`，
{doc}`web-ui-runs`）上，**编辑**会在表单里打开正文。文档一旦有了记录版本，表单就有
两种保存方式：

- **修改此版本**（默认）就地修正当前版本：用于错别字、写错的数字等小修正。版本号不
  变，该版本的原文仍保留。
- **另存为新版本**写入下一个版本：用于实质性改写。批注留在它们被写下的那个版本上。

还没有记录版本的文档只有一个**保存**。记录在表单之外改过的正文时，版本栏提供同样的
两个选择（尚无任何版本时是**记录此版本**）。

点**修改此版本**之后，批注会跟着修改走到原段落现在的位置。例如一条批注落在
`200 步收敛` 上：

| | v3 的正文 | 批注卡片 |
|---|---|---|
| 修改前 | 策略在 200 步收敛。 | 高亮“200 步收敛” |
| 修改后 | 策略在 2000 步收敛。 | 高亮新文字，并显示“200 步收敛 → 2000 步收敛” |

如果整段都被删掉，卡片仍然保留，并标记**原段落已删除**。

## 项目的其他部分

- **Plans**（`#/p/<p>/plan/<id>`）—— 生命周期轨道、下一步及其未满足的 gate，以及
  一个标签栏：*Decisions*、*Evidence*、*Results*、*Analyses*（归属于该计划的分析页面）、*Exec*、*Runs*、*Related*、
  *Issues*（未完成项、deviation、检查 finding）。标签栏里的 *Waiting on you*
  列出这个 plan 属于你的未完成项。
- **Evidence**（`#/p/<p>/ev`）—— 每篇 evidence 页一行，以计划命名（`EV-<plan id>-<n>`），带图缩略图、标签状态和
  附录。点图打开查看器（缩放、拖动，`←`/`→` 换裁剪），在那里看图，
  也可以自己填标签（通常由 agent 填写）。
- **Results** —— 从 plan 的 *Results* 标签或笔记页进入：读，然后 *Pass review*
  或 *Return for revision*（退回必须写备注）。
- **Decisions**（`#/p/<p>/decisions`）—— 所有 execution decision，可筛选；工程类
  decision 有自己的页面。在卡片上批准和驳回。
- **TODOs**（`#/p/<p>/todos`）—— 派生项和手工项，按所有者分开；可添加、勾选、丢弃。
- **Search** 和 **Health** —— 搜索页；健康页列出与 `expnote check` 相同的 finding
  （默认失败和警告），旁边是 `doctor` 的标记和 remediation。

## 参见

- 同一个循环的命令侧：{doc}`agent-protocol`。
- 作为模型的 methodology 记录：{doc}`../concepts/methodology-records`。
- run、文档和图表：{doc}`web-ui-runs`。
- 每个设置及其适用范围：{doc}`settings`。
