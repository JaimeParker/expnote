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
`RES`、`MOC`、`SQLite`、`Plotly`）在每种模式下都不翻译。写操作由页面先做预览，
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
- **Decisions by plan** —— 每个 plan 一条泳道，按日期排它的 decision。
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

只有用户能做的事，都在这里做。自上而下：

```{figure} /_static/img/ui-methodology.svg
:alt: methodology 页的示意：三项待处理队列、RUL-0001 与 RUL-0002 已生效而 RUL-0003 等待批准或驳回的 Ruling、DSN-0002 待回答与 DSN-0001 待重看的 Decision、生成的 mind map，以及批注发布对话框。
:width: 100%

示例项目 `ppo` 的 methodology 页：队列、有一条提案在等你的 Ruling、Decision 分组、
现算生成的 mind map，以及发布对话框。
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
   已同意时给 retire；细化项目级术语的条目会显示它细化了什么。
8. **Archive**（折叠）：旧 ruling、`DQ-` decision、topic map 和 roadmap 节点，
   可按旧 id 搜索。只读；项目 adopt 之后才显示。

项目还在旧模型上时，头部有一枚 `尚未 adopt` 标记，旧写接口在那时会被拒绝
（{doc}`upgrade-and-rollback`）。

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

什么都不存：每次加载都从活跃链接生成。节点按种类分区（*Rulings*、*Decisions*、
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

版本选择器列出每个已存版本，diff 视图比较其中两个。批注留在它们被写下的那个版本上
—— 那是历史，不会往前带。

**发布批注会打开一个对话框。** 页面收集你的草稿，然后 “publish N annotations”
问你希望 agent 做什么；选项来自 `methodology batch-actions`（最初的四个）：

| 选项 | 要求 |
| --- | --- |
| `rewrite` | 这篇文档的一个新版本 |
| `research` | 该 topic 的一篇新文档 |
| `free` | 你自己的一句话指示，交付形式可以是版本、文档或记录 |
| `record-only` | 什么都不等：这一批就当作你的笔记保存 |

必须选一项；`free` 还要在对话框里写下那句指示。取消或 Esc 关闭对话框且不发布。
发布之后，这一批先显示 `已交给 agent：rewrite`，然后显示 `已交付：DOC-0004 v2`
并链到那个版本；`record-only` 显示 `你的笔记`。在对话框存在之前发布的批次显示为
历史。

选项集合本身是数据（`methodology batch-actions set`，按用户的话）：可以改名、
禁用，或设成必须填写文字。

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

## 项目的其他部分

- **Plans**（`#/p/<p>/plan/<id>`）—— 生命周期轨道、下一步及其未满足的 gate，以及
  一个标签栏：*Decisions*、*Evidence*、*Results*、*Exec*、*Runs*、*Related*、
  *Issues*（未完成项、deviation、检查 finding）。标签栏里的 *Waiting on you*
  列出这个 plan 属于你的未完成项。
- **Evidence**（`#/p/<p>/ev`）—— 每篇 evidence 页一行，带图缩略图、标签状态和
  附录。点图打开查看器（缩放、拖动，`←`/`→` 换裁剪），在那里打标签。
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
