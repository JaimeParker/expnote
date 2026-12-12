(zh-documents-and-rounds)=

# 文档与轮次

方法文档是 agent 写长文、用户在上面做批注的地方。它不是文件：发布
（`methodology doc new` / `doc publish` / `publish`）把文档正文存进项目的记录库
（`annotations.sqlite`，即 `doc_texts`），按版本保存，不会在磁盘上创建 Markdown
文档文件；可读文件只在明确运行 `doc export`、`methodology export` 或仅限用户
执行的 `promote` 时才会出现。

## 文档

文档有编号（`DOC-0001`）、种类（`summary`、`report` 或 `note`）、slug、标题、
所属话题、所属轮次，以及作者区块。它的版本不可变：`v1` 是 agent 最初写的，`v2` 是
一次改写，两者都一直可读、可引用。

```bash
expnote methodology doc new --project ppo --agent analyst-model \
  --from notes/update-rule.md --kind summary --slug update-rule \
  --title "Update rule" --topic 20260105_trpo-to-ppo --apply

expnote methodology doc publish DOC-0001 --project ppo --agent analyst-model \
  --from notes/update-rule-v2.md --note "Rewrite for both arms" --apply
```

| 命令 | 作用 |
| --- | --- |
| `doc new` | 存入一份新文档（分配编号和路径） |
| `doc publish` | 为已有文档存入一个新版本 |
| `doc show DOC --version N --lines` | 带行号读某个版本 |
| `versions DOC`、`diff DOC --from 1 --to 2` | 列出各版本、比较两个版本 |
| `doc export DOC --dest DIR` | **唯一**会写出文档文件的命令 |
| `doc import-comments DOC --from FILE` | 把文件里用户写的 `by user:` 评论变成反馈 |
| `doc write-revisions` | 为缺少副本的已存文本写出 `revisions/<sha>.md` |

**不会**发生的事：发布把正文存进 `annotations.sqlite`（`doc_texts`），不会在
磁盘上创建 Markdown 文档文件（SQLite 存储、审计日志 `events.jsonl` 以及
`ops/annotations.jsonl` 这类派生备份会照常更新）；你在磁盘上改文件，也不会变成新版本或反馈。
如果磁盘上的文件和 expnote 上次写的不一致，`doc read` 和 `turn check` 会报
`DISCUSS_EXTERNAL_EDIT`。

## 批注与批次

用户读文档时划出一句话并写一条笔记，每条这样的笔记就是一条批注（`ANN-`），锚定在
它被写下时的那个版本上——批注是历史，不是会跟着正文漂移的覆盖层。

批注的标准名称是它的**地址**：文档上的写作 `DOC-0042/ANN-1`，没有文档时写作
`topic:<topic_id>/ANN-3`（话题作用域）。这个数字是每个作用域内的局部计数；裸的旧编号
（`ANN-0171`）是内部键，仍然可以解析。概览页面（计划、证据、结果、分析）遵循同样规则：
它们注册为文档，当前正文版本只在写入时记录——在页面上创建批注（`methodology doc annotate`，
保存即发布）或显式运行 `methodology doc record`——读取时永不记录。agent 用
`methodology doc show <ref> --annotations` 读取其批注；这些批注上禁止 `decide`。

每条批注带一个**类别**，说明它要求 agent 做什么：`read`（默认，读它）、
`dispatch`（正文就是交给 agent 做的活）、`revise`（改这份文档），或 `note`
（只给用户自己的笔记）。发布之后类别不再改变。

用户发布批注时，页面按类别汇总并**逐类发布**：每个出现的类别各成一批，套用该类
别对应的选项：

| 类别 | 选项 key | 要求 agent 交付什么 |
| --- | --- | --- |
| `read` | `category:read` | 读完用 `batch deliver BAT --ack --note` 确认 |
| `dispatch` | `category:dispatch` | 把批注里的事做掉：版本、新文档或记录 |
| `revise` | `category:revise` | 同一份文档的新版本 |
| `note` | `category:note` | 什么都不用做：留下我的批注，不要交付 |

类别动作键是保留的、固定在代码里；发布对话框的选项是另一份数据，只服务于用它们
指示的批次。

- 选中的选项，连同用户的原话，成为这个批次的**指令**（`BAT-0001`）。
  `research` 和 `free` 仍可用 `batch instruct` 用到未带指令的批次上。
- 选项是项目自己的数据：`methodology batch-actions list` 打印它们，`batch-actions
  set`（用户动作）改标签、顺序，或某个选项是否需要输入文本；只要还有批次在用某个
  选项，改动该选项会被拒绝（`BATCH_ACTION_IN_USE`）。
- 在这个对话框出现之前发布的批次属于历史（`BATCH_HISTORICAL`）：它什么都不要求。
- 发布时没带指令的批次会列成 `uninstructed`；agent 去问用户，然后用 `batch
  instruct BAT-0001 --action rewrite --instruction "…"` 记录下来。在此之前交付会被
  拒绝（`BATCH_UNINSTRUCTED`）。

```bash
expnote methodology inbox --project ppo            # 待处理指令、uninstructed 批次
expnote methodology batch instruct BAT-0002 --project ppo --agent analyst-model \
  --action rewrite --quote "Rewrite it for both arms." --apply
expnote methodology batch deliver BAT-0002 --project ppo --agent analyst-model \
  --records DOC-0001 --note "Rewritten in v2." --apply
```

## 轮次

一轮（round）把某个话题上两次用户检查点之间做的工作归在一起。

```bash
expnote methodology round open --project ppo --topic 20260105_trpo-to-ppo \
  --note "Baseline comparison"
expnote methodology round list --project ppo
expnote methodology round close --project ppo --agent analyst-model \
  --quote "Close this round; both arms go into one plan." --apply
```

- 开一轮会记下它的模式和备注；不带 `--round` 创建的文档会落进当前打开的那一轮。
- 结束一轮**必须带上用户原话**（没有就退出码 7：adopt 之后错误码是
  `USER_WORDS_REQUIRED`）。这次结束会以用户的原话存下来，连同是谁、在什么时候说的。
- 结束提交之后，expnote 才写导出包。如果导出目录没设置或写失败，结束这件事依然
  有效，你只会收到 `EXPORT_DIR_UNSET` 或 `EXPORT_FAILED` 警告——导出失败永远不会
  撤销一个决定。
- `methodology summary` 用来生成并检查这一轮的总结笔记。

## 导出包

`methodology export-dir --set DIR --apply` 选定一个**在研究文件夹之外**的目录（也不能
落在 expnote 自己的目录里；这些路径会被 `USAGE_PATH_PROTECTED` 拒绝，加 `--force`
也不行）。每次结束一轮之后以及按需导出时，包会写到那里：

```text
DIR/
├── MANIFEST.json                       # schema 版本、计数、每个文件的 sha256
├── METHODOLOGY.md                      # 记录库的可读渲染
├── records.jsonl
├── topics/<topic>/<NN>_<slug>.md       # 导出的文档
├── topics/<topic>/versions/<NN>_<slug>.v<k>.md
├── topics/<topic>/annotations.jsonl
└── archive/archive.jsonl
```

- `methodology export --apply` 写出完整包；`export --topic R --dest DIR` 是更早的
  形式，只导出某一轮的文档。
- `methodology restore-export DIR --apply` 先核对清单和每个校验和，然后把包载入
  一个**空的**记录库（库里已有记录时是 `RESTORE_NEEDS_BUNDLE`）。
- expnote 从不提交任何东西。导出包写出来是为了让*你*去提交、去 diff、或者拷去备份。

`METHODOLOGY.md` 按固定顺序渲染记录：Ruling、按状态分组的 Decision（open、
under review、用户已定、迁移而来的、agent-default、superseded、withdrawn）、
Question、Risk、协作约定、术语，最后是带链接的计划。记录下面引用的原文就是记录库
保存的用户原话。

## 把一轮提升进研究文件夹

`methodology promote` 把已结束那一轮的总结和记录作为普通笔记复制进研究文件夹。这是
**用户**的动作：在交互式终端或 Web UI 里执行，永远不由 agent 代跑，agent 也不能
绕过它。想让那一轮进研究文件夹就自己跑；只需要导出包的话，`export` 就够了，而且不需要
用户动作。

## 接下来

- {doc}`methodology-records` —— 文档从哪些记录里长出来，又链接回哪些记录。
- {doc}`authorship` —— 为什么发布对话框里的选择是用户的动作。
- {doc}`../guides/web-ui-research` —— 文档页、批注流程和方法记录页。
