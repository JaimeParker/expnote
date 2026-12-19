(zh-concept-annotations)=

# 批注

批注把用户的话牢牢挂在他们在一份方法论文档里读到的东西上。当一段话、一个标题或
一个短语需要能经受改写的反馈时，就用它。

你在审阅讨论文档，或 Plan、Evidence、Result、Analysis 的总览页面时遇到批注。
已发布的批注一直锚定在它的文档版本上，所以后来的草稿不会悄悄移走或抹掉用户的
评论。

## 地址

文档批注用 `DOC-0042/ANN-1`。没有文档的 topic 级批注用 `topic:<topic-id>/ANN-3`，
例如 `topic:20260105_trpo-to-ppo/ANN-3`。局部编号属于该地址的作用域。旧的裸
`ANN-` 键仍然可以解析。

## 你在 Web UI 这一侧

在方法论阅读器里打开一个文档版本，选中你要说的文本，写一条评论并选择类别。
类别告诉 expnote 你要的是哪种回应：

- `read`：你要 agent 读一读并确认这个点；
- `dispatch`：你要 agent 去做描述的那件事；
- `revise`：你要同一份文档的新版本；
- `note`：你自己留个笔记，不需要交付。

然后发布选中的批注。发布对话框收集这批批注的**请求/意图**。`comment` 要求
回应，`question` 要求回答，`revision` 要求改一份草稿，`research` 要求做可能
产出文档或记录的研究。用户可以用 `note` 类别选择不做任何工作。

发布时会创建一个 `BAT-` 批次和一条交付指令。文本和版本锚点保持不可变；要改
文档就得发新版本，而不是去改旧批注。

## 类别、意图与结果

三个字段回答不同的问题。

| 字段 | 谁设置 | 什么时候 | 允许的值 |
| --- | --- | --- | --- |
| 类别（Category） | 用户 | 每起草一条批注时 | `read`、`dispatch`、`revise`、`note` |
| 意图/请求（Intent/request） | 用户在发布对话框里 | 批注成为一个批次时 | `comment`、`question`、`revision`、`research`，或在提供时使用 `free`/`record-only` |
| 结果（Outcome） | agent | 读完或满足该条目之后 | `ack`、`answered`、`revised`、`researched`、`needs_review`、`linked` |

类别是该条目固定的意义。意图告诉 agent 这个批次该怎么处理。结果记录实际上发生了
什么。`needs_review` 表示 agent 没法完成该条目，需要你的关注；单独的 `linked`
永远不算满足一个 question 或 research 请求。

## Agent 交付流程

你发布之后，agent 通过方法论 inbox 消费这些工作。下面的命令在保留审计痕迹的
同时把回应带回来。

Agent 会：

1. 用 `expnote methodology inbox` 读取打开的工作；
2. 用 `expnote methodology batch deliver BAT-... --apply` 交付工作；
3. 用一个正文文件和结果来回复：
   `expnote methodology reply DOC-0042/ANN-1 --body-file reply.md --outcome revised --outcome-doc DOC-0042 --outcome-version 2 --agent agent:<model> --apply`；
4. 用 `expnote methodology confirm-delivered DOC-0042/ANN-1 --agent agent:<model> --apply`
   确认一条已经交付的回答。

workflow-v2 的回复会把一条批注标为 `answered`，等待确认。`confirm-delivered`
把它作为 agent 的交付确认来落定，而不是作为用户的回答。

## 示例里的批注链

在 `ppo` 示例里，topic `20260105_trpo-to-ppo` 上的第 1 轮包含 `DOC-0001` v1。
用户选中文本，在 `BAT-0001` 里发布了两条批注：

- “Both arms should sit in one plan, not two.”
- “State the KL target before the run.”

该批次的指令是一次改写：“Put both arms in one pre-registered plan and state the KL
target before the run.” agent 读取批次、写出 `DOC-0001` v2 并记录交付。两条批注
就此落定：第一条引出 RUL-0001“One plan per comparison”，第二条引出 RUL-0002
“State the KL target first”。agent 的回复和 ruling 提议都链接回原来的批次。
随后你批准两条 Ruling 文本，它们在示例里都生效了。

## 补充材料

同一个文档版本可以指向额外的报告，或指名其它文档版本：

```bash
expnote methodology doc supplement-add DOC-0042 --version 2 \
  --supplement report.md --agent <model> --apply
```

需要声明多份补充材料时用 `--supplements-manifest`。不会隐式扫描，父版本在绑定
时也不会覆盖先前的绑定。

## 总览文档

Plan、Evidence、Result 和 Analysis 的总览页面都注册为文档。它们的批注是保存即
发布，不使用方法论批注交付批次。当前总览正文的版本用 `methodology doc record`
或 `methodology doc annotate` 记录。

## 批次状态

代码会区分草稿批注和已发布批注，然后跟踪批次指令与交付：

- 批注在发布之前是 `draft`。它仍可编辑或删除。已发布的批注不可变，并变为
  `open`。
- `open` 表示已发布的条目正在等待处理。
- `needs_research` 标出需要进一步调查的条目。
- `answered` 表示已记录一次 agent 的满足。在 workflow-v2 的回复里，它等待交付
  确认。
- `settled` 表示已交付并确认。示例里的批注在 agent 交付 DOC-0001 v2 之后落定。
- `dismissed` 表示该条目带着 agent 或用户的依据被搁置。
- 批次本身从 `draft` 开始，在用户的评论发布时变为 `published`。它的指令在还没有
  请求时从 `uninstructed` 开始（在记录用户指令之前 agent 无法交付它），等待 agent
  时为 `open`，agent 交付工作后变为 `delivered`（设置 `closedAt`）。`notes` 指令
  不需要 agent 工作就会关闭。示例里 `BAT-0001` 是 `delivered`。
- 已发布但没有记录指令的批次也会显示为 `uninstructed`，正如上一条所述。

topic 视图显示批次及其状态。agent 也能在 `methodology inbox` 里看到它。
