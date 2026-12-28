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

在方法论阅读器里打开一个文档版本，选中你要说的文本，写一条评论，选择类别，点
**保存**。批注立刻对所有 agent 可见。agent 可以在批注的会话里回复讨论，但暂时
不会为它修改文档。类别告诉 expnote 你要的是哪种回应：

- `read`：你要 agent 读一读并确认这个点；
- `dispatch`：你要 agent 去做描述的那件事；
- `revise`：你要同一份文档的新版本；
- `note`：只作记录，不要求任何事；保存时即落定。

批注是你写的、还没有人回复、也还没有发送时，你可以**编辑**或**删除**它。只保留
最终文本。总览文档和 Runs 文档上，这一点持续到第一条回复为止。

审阅完毕后点击**审阅完成**。对话框列出尚未发送的批注；勾选要发送的，并说明要
agent 重写文档、做后续研究，还是只读一读，可以附一句话。未勾选的批注原样保留。
**立即提问**是另一回事：它不经过审阅，直接要求回答。

发送会创建一个 `BAT-` 批次和一条交付指令。此后文本和版本锚点保持不可变；要改
文档就得发新版本，而不是去改旧批注。在批注等待**审阅完成**期间，文档的新版本
会被拒绝（`DRAFTS_PENDING`）。

## 类别、意图与结果

三个字段回答不同的问题。

| 字段 | 谁设置 | 什么时候 | 允许的值 |
| --- | --- | --- | --- |
| 类别（Category） | 用户 | 每保存一条批注时 | `read`、`dispatch`、`revise`、`note` |
| 意图/请求（Intent/request） | 用户在编辑框和审阅完成对话框里 | 批注成为一个批次时 | `comment`、`question`、`revision`、`research`，或在提供时使用 `free`/`record-only` |
| 结果（Outcome） | agent | 读完或满足该条目之后 | `ack`、`answered`、`revised`、`researched`、`needs_review`、`linked` |

类别是该条目固定的意义。意图告诉 agent 这个批次该怎么处理。结果记录实际上发生了
什么。`needs_review` 表示 agent 没法完成该条目，需要你决定；单独的 `linked`
永远不算满足一个 question 或 research 请求。

## Agent 交付流程

审阅完成之后，agent 通过方法论 inbox 消费这些工作。下面的命令在保留审计痕迹的
同时把回应带回来。

Agent 会：

1. 用 `expnote methodology inbox` 读取打开的工作（尚未发送的批注列在
   `reviewInProgress` 下：可以回复，但回复不算交付）；
2. 用 `expnote methodology batch deliver BAT-... --apply` 交付工作；
3. 用一个正文文件和结果来回复：
   `expnote methodology reply DOC-0042/ANN-1 --body-file reply.md --outcome revised --outcome-doc DOC-0042 --outcome-version 2 --agent agent:<model> --apply`；
4. 可选：用 `expnote methodology confirm-delivered DOC-0042/ANN-1 --agent agent:<model> --apply`
   结掉一条已经交付的回答。

workflow-v2 的回复会把一条批注标为 `answered`。回复读过之后就没有任何事在等你：
读之前它显示为未读；你可以追问（会交回给 agent）或结掉它，但不必操作。只有当
agent 做不了某个条目（`needs_review`），或者它向你提了一个你还没回答的问题时，页面
才要你决定。`confirm-delivered` 是以 agent 的身份结掉一条已交付的条目，不算用户的
回答。

## 示例里的批注链

在 `ppo` 示例里，topic `20260105_trpo-to-ppo` 上的第 1 轮包含 `DOC-0001` v1。
用户在选中的文本上保存了两条批注，并作为 `BAT-0001` 发送：

- “Both arms should sit in one plan, not two.”
- “State the KL target before the run.”

该批次的指令是一次改写：“Put both arms in one pre-registered plan and state the KL
target before the run.” agent 读取批次、写出 `DOC-0001` v2 并记录交付。两条批注
就此落定：第一条引出 RUL-0001“One plan per comparison”，第二条引出 RUL-0002
“State the KL target first”。agent 的回复和 ruling 提议都链接回原来的批次。
随后你批准两条 Ruling 文本，它们在示例里都生效了。

## 补充材料

同一个文档版本可以带补充材料，或指名其它文档版本：

```bash
expnote methodology doc supplement-add DOC-0042 --version 2 \
  --supplement reading.md --agent <model> --apply
```

需要声明多份补充材料时用 `--supplements-manifest`。不会隐式扫描，父版本在绑定
时也不会覆盖先前的绑定。这样发布的补充材料不占用 `DOC-` 编号，它的 id 是
`DOC-0042/S01`。已经有自己编号的文档用
`expnote methodology doc supplement-move DOC-0044 --parent DOC-0042` 变成补充材料，
旧编号仍然指向它。

## 总览文档

Plan、Evidence、Result 和 Analysis 的总览页面都注册为文档。它们的批注是保存即
发布，不使用方法论批注交付批次。当前总览正文的版本用 `methodology doc record`
或 `methodology doc annotate` 记录。在网页界面里，Overview 和 Runs 文档的批注有两种发送方式：

- **立即提问**：提一个问题，agent 在线程里回答。
- **保存笔记**，并选择笔记类型：**反馈**、**修改**（agent 修改文档后回复）、**调研**（agent 调研后回复结论）或**仅记录**（只作记录，不要求 agent 处理）。

这里没有「审阅完成」这一步：除**仅记录**外，笔记一保存就进入 agent 的收件箱。在有人回复之前，你仍可以编辑、改类型或删除它。

正文出了新版本后，仍未解决的批注会留在总览文档或 Runs 文档当前页的
**更早版本的批注** 分组里，并标出它们写在哪个版本上。这一组默认折叠，点击展开。可以在那里回复或修改状态；
**在 vN 中查看** 打开当时的正文。

如果一条意见对所有文档都适用（例如「先写结论」），可以把它变成本项目的写作要求：在项目
文档里你自己的批注上点 **更多 → 设为以后的写作要求**，改写后保存。项目默认没有任何写作
要求，只有你能添加；在 **设置 → 模板** 里可以编辑、删除或直接新写一条。agent 新建页面
（`new`）、开始写方法论文档（`doc template`）、读收件箱或读项目简报时会收到它们。写作要求与 Methodology 页面上的工作约定
（`WA-nnnn`）是分开的，后者说的是你和 agent 怎样协作。

## 一条讨论串里的多个 agent

你和多个审阅 agent 可以在同一条讨论串里接着讨论，像共享文档里的评论一样。每条
消息带一个 `author`：agent 程序（`product`）、显示名和模型；旧回复的程序按模型名
推测，并标为 `productInferred`。

在消息里写 `@codex` 或 `@claude-code` 就是向这些 agent 提问。不点名时，串里发过言的
每个 agent 都要回应；串里还没有 agent 时任何 agent 都可以（`awaitingAgents`）。每个
agent 各自记自己的轮次，一个回复不会结束别人的轮次。agent 用 `--product` 过滤自己的
收件箱。

同一个程序的两个 agent 要各有名字：第二个用 `--product claude-code-reviewer` 运行，
点名时写 `@claude-code-reviewer`，页面上显示为 “Claude Code (reviewer)”。

agent 也可以在方法论、总览或 Runs 文档上自己开一条讨论串。它等待你回应，打开之前算
未读；点名了另一个 agent 时，也会出现在那个 agent 的收件箱里。审阅 agent 的回复只是讨论：不会修改文档，也不会结掉任何条目。

## Web UI 里的讨论串

Methodology、Overview 和 Runs 文档把每条批注显示为一段对话。每条消息带圆形头像、作者（agent 程序，或**你**）、模型和时间。agent 显示其产品的 logo；由模型名推断出的产品会在头像提示里说明，未知产品用通用标记。**等待**一行列出该由谁回复（`awaitingAgents`）。在批注框或回复框里输入 `@`，会先提示串内已有的产品，再提示其他已知产品。

- **同一段文字，同一条串。** 所选文字与当前版本上已有批注重叠时，批注框默认为**回复 ANN-n**（最近活跃的那条，可改选）。勾选**另开一条批注**则新建批注。
- **一处高亮有多条串。** 点击后列出它们，选择其一。
- **编辑与删除**直接在卡片上进行，仅限你自己、尚无回复且未发送的批注。删除前会先确认。
- **阅读 agent 的串。** agent 发起的串在你看到或回复之前标为未读。
- **头像。** 在**设置 → 个人 → 头像**里可以上传自己的头像，也可以替换某个产品的 logo（PNG、JPEG 或 WebP，最大 512 KB）。它们按用户保存在 expnote 数据目录的 `user.sqlite` 里，不属于任何项目。移除替换后恢复内置 logo。

## 批次状态

代码先跟踪每条批注，再跟踪批次指令与交付：

- 保存的批注即为已发布、`open`，发送之前不属于任何批次。仅记录的笔记保存时即为
  `settled`。`draft` 批注是旧版本 expnote 遗留的，仍可编辑、删除或发送。
- `open` 表示已发布的条目尚未关闭。
- `needs_research` 标出需要进一步调查的条目。
- `answered` 表示已记录一次 agent 的满足：已交付、未结掉。没有人欠下一步。
- `settled` 表示已结掉。示例里的批注在 agent 交付 DOC-0001 v2 之后落定。
- `dismissed` 表示该条目带着 agent 或用户的依据被搁置。
- 用户用审阅完成发送批注时，批次变为 `published`。它的指令在还没有
  请求时从 `uninstructed` 开始（在记录用户指令之前 agent 无法交付它），等待 agent
  时为 `open`，agent 交付工作后变为 `delivered`（设置 `closedAt`）。`notes` 指令
  不需要 agent 工作就会关闭。示例里 `BAT-0001` 是 `delivered`。
- 已发布但没有记录指令的批次也会显示为 `uninstructed`，正如上一条所述。

topic 视图显示批次及其状态。agent 也能在 `methodology inbox` 里看到它。
