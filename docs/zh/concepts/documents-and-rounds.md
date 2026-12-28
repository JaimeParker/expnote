(zh-documents-and-rounds)=

# 讨论 topic 与轮次

**方法论 topic**（Methodology topic）是一个带日期的对话容器，用来装方法论轮次和
文档。当讨论需要一个固定的地方和一系列版本时，它就有用。你在 Plan 之前、问题还在
讨论时就遇到它。

它的 id 形如 `YYYYMMDD_slug`，例如 `20260105_trpo-to-ppo`。topic **不是**研究
问题。问题是一条单独的 `QST-` 记录。

```text
方法论 topic                      Run 登记库的 topic
20260105_trpo-to-ppo             260703-StackCube-SAC
会话 + 轮次 + 文档               成组的 Run 记录
讨论方法，不是一次 run            实验分组，不是一场对话
```

这两种是分开的。Run 登记库见 {doc}`run-registry`。

## 创建 topic，开启或关闭轮次

用标准的 `expnote methodology ...` 命令：

```bash
expnote methodology topic new 20260105_trpo-to-ppo \
  --title "TRPO to PPO" --apply
expnote methodology round open --project ppo \
  --topic 20260105_trpo-to-ppo --mode documents \
  --note "Baseline comparison"
expnote methodology round close --project ppo \
  --topic 20260105_trpo-to-ppo --agent <model> \
  --quote "Close this round" --apply
expnote methodology round list --project ppo
```

topic 用 `topic new` 创建。开启一轮会建立当前的工作包；不带 `--round` 时，文档会
进入当前打开的那一轮。结束一轮需要用户的话，并提交这个结束。下一轮要显式开启。

`--mode` 选项说明这一轮怎么进行：

- `documents` 是 agent 和用户发布或修订方法论文档、做批注的一轮。
- `terminal` 是在终端里进行的问答式轮次。

示例里的两个轮次都用 `documents` 模式：topic `20260105_trpo-to-ppo` 有已关闭的
第 1 轮，含 `DOC-0001` 和 `DOC-0002`；topic `20260119_clip-vs-kl`
（“Epsilon or KL-penalty”）有一个打开的轮次，含 `DOC-0003`。

## 文档与版本

文档给讨论一个可读、可审阅的产物。一个 topic 里只有两种内容：

- **主文档**是你阅读和批注的内容：一个结论、一份设计、方法目前的状态。一轮可以有
  任意多份主文档。
- **补充材料**支撑某一份主文档：文献精读、核查、推导。它用 `--supplement FILE`
  发布，列在主文档之下，并通过主文档引用（`DOC-0042/S01`）。

主文档有一个 `DOC-` 编号、slug、标题、topic 和轮次。发布会把文档正文
和一个不可变的版本存进方法记录库。发布 v2 之后 v1 仍然可读、可引用。

```bash
expnote methodology doc new --project ppo --agent analyst-model \
  --from notes/update-rule.md --slug update-rule \
  --title "Update rule" --topic 20260105_trpo-to-ppo --apply
expnote methodology doc publish DOC-0001 --project ppo --agent analyst-model \
  --from notes/update-rule-v2.md --note "Rewrite for both arms" --apply
expnote methodology doc show DOC-0001 --version 2 --lines
expnote methodology doc versions DOC-0001
expnote methodology doc diff DOC-0001 --from 1 --to 2
```

在磁盘上编辑 Markdown 文件不会发布新版本。导出和提升是分开的、会写文件的动作。

## 导出包

`expnote methodology export --apply` 把整个包写到配置好的导出目录。
`expnote methodology export --topic R --dest DIR --apply` 是选择范围的形式。包里
包含 `METHODOLOGY.md`、`records.jsonl`、文档、版本、批注和校验和。

提升是另一回事：`expnote methodology promote --apply` 把已关闭一轮的主文档（有多份时由你选定）复制进研究
文件夹。这是交互式终端或 Web UI 里的**仅限用户**动作。agent 绝不能运行它，也
不能绕过它。

## 批注

批注把用户的反馈锚定到某个具体的文档版本：高亮的文本、锚点和用户的笔记都留在
用户读到的那个东西上。发布批注会为 agent 创建批次。地址、类别、结果和交付见
{doc}`annotations`。
