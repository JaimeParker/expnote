(zh-mental-model)=

# 心智模型

expnote 是三个存储，加同一套命令行上的两个界面。一旦你知道某个事实属于哪个
存储，“这个该在哪里改”就自然有答案了。

## 三个存储

| 存储 | 存什么 | 在哪里 | 用什么操作 |
| --- | --- | --- | --- |
| **run 登记库** | topic、run、artifact、relation、分析文档、benchmark 矩阵、合集 | 工作区里的 `expnote.sqlite`（`~/.local/share/expnote/workspaces/<name>/`） | `expnote run`、`expnote doc`、`expnote benchmark`、`expnote web` |
| **本地 Markdown 研究文件夹（`vault`）** | 手写的 Markdown：profile、计划、执行计划、证据页、结论、偏差 | 你选定的普通本地文件夹（一个普通的 `.md` 文件夹；Obsidian 可选，不需要 `.obsidian/`） | `expnote plan`、`expnote exec`、`expnote ev`、`expnote res`、`expnote check` |
| **方法记录库** | Ruling、Decision、Question、Finding、Risk、协作约定、术语、来源引用、链接、文档、批注批次、轮次 | expnote 数据目录下按项目分放的 `annotations.sqlite`（外加 `decisions.sqlite`） | `expnote methodology`、`/research/` 里的方法记录页 |

两个存储旁边还有审计日志 `events.jsonl`：只追加，用来读，不用来改。

run 登记库和方法记录库是 SQLite 数据库，里面的记录以 SQLite 为准。研究文件夹不一样：
你写的笔记以那些 Markdown 文件为准，工具只读它们，并且只写它自己负责的部分。
方法记录库里的文档正文**不是**文件——文档到底存在哪里、什么时候才会出现文件，见
{doc}`../concepts/documents-and-rounds`。

## 登记库可以完全独立使用

run 登记库不需要其它任何东西。不用 vault、不用科研项目、不用方法记录库、不用
Obsidian：

```bash
expnote init --workspace my-runs
expnote collection add --workspace my-runs --collection-id main --title "Main"
expnote topic add "Batch warmup" --workspace my-runs --collection-id main
expnote run add --workspace my-runs --collection-id main --topic "Batch warmup" \
  --run-id run00001 --purpose "Baseline batch size" --status running
expnote web --workspace my-runs
```

这就是完整的“装好就能用”的闭环：run、topic、benchmark 矩阵，以及一个读
`expnote.sqlite` 的 Web UI。很多项目就停在这里，这是一种受支持的用法，而不是
被砍掉功能的版本。

以后再加科研项目也不会搬动任何登记库数据：项目通过名字关联工作区
（`expnote project init --workspace my-runs`），run 记录留在原处。

## Obsidian 是可选的

研究文件夹（`vault`）就是一个普通本地 Markdown 文件夹。expnote 读它们的 front matter，按项目的
profile 笔记检查结构，并建立索引。它不需要 Obsidian、不需要插件、也不需要某个
特定应用：

- 任何编辑器都行。一个普通的 `.md` 文件夹就行。
- 不需要 `.obsidian/` 目录：`project init` 接受任何普通本地目录，加不加
  `--vault-root` 都可以。
- expnote 从不修改 `.obsidian/` 及其设置，除了项目 profile 之外也不要求特定的目录
  结构。它只会在可选的 vault 发现（`project init`）时检查 `.obsidian/` 是否存在，
  以确定 vault 根目录；旧版迁移备份会包含 `.obsidian/` 的只读副本。

expnote 没有通用的外部渠道导入器。你可以在 Web UI 里原生审阅，或者直接在终端里
把反馈或决定告诉 agent，由 agent 用支持该动作的命令通过 `--quote` / `--choice`
把你的原话逐字记录下来；`methodology doc import-comments` 只从一份 Markdown 副本
中导入明确的 `by user:` 片段。方法记录讨论和文档直接存在 SQLite
（`annotations.sqlite`）里，而手写的科研循环笔记（`PLAN-*`、`exec--*`、`EV--*`、
`RES--*`）以普通 Markdown 文件保存在本地项目目录，expnote 按路径读取和索引——
对选择使用 Obsidian 或 Obsidian MCP 的用户同样方便，也没有脆弱的双向同步：每项
事实的唯一来源要么是它的 SQLite 记录，要么是它的 Markdown 文件，二者只居其一。

喜欢 Obsidian 的记笔记体验（双链、关系图、移动端随手记）就用它。expnote 的
保证不依赖它。

## 两种 Decision，以及为什么两种都要有

这是最容易混淆的地方，内置示例正好把两者都摆出来了：

| | 方法 Decision（`DSN-`） | 计划执行 Decision（`<PROJECT>-DEC-`） |
| --- | --- | --- |
| 回答什么 | *方法本身是什么*：用哪种更新规则、哪个指标、哪个基线 | *这一步能不能执行*：批准计划、冻结规则、给计划结题 |
| 存在哪里 | 方法记录库（SQLite） | 决策库（`decisions.sqlite`），并在研究文件夹中带一份派生的 `ops/decisions.jsonl` 备份；前缀来自项目 profile |
| 示例里是 | `DSN-0001`“第一次对照检验哪种更新规则？”（选了 `clip`，现在在 review） | `PPO-DEC-0001` 批准 `PLAN-001`，`PPO-DEC-0002` 冻结 `S1` 的规则，`PPO-DEC-0003` 给它结题，`PPO-DEC-0004` 提出下一组实验 |
| 怎么关联到计划 | `methodology plan link PLAN-001 --tests DSN-0001` | 计划自己的 front matter：`approved_decision: PPO-DEC-0001` |
| 怎么读 | `expnote methodology decisions`、方法记录页 | `expnote decision list --project <project>` |
| 谁定 | 用户，用他自己的话 | 用户，作为这一步的授权记录 |

一句话版本：`DSN-` 记录你决定了方法是什么，好让后来的 Finding 能支持或反驳它；
`<PROJECT>-DEC-` 记录某一步执行被授权，好让计划的历史能说明是谁允许这次运行的。
一份计划通常两者都有：`PLAN-001` 检验 `DSN-0001`，由 `PPO-DEC-0001` 批准。

## 谁做什么

expnote 是为“一个人和一个 agent 一起干活”设计的，而且这个分工是被强制执行的，
不是靠约定。

**Agent** 读状态（`methodology inbox`、`expnote next`），记录发现
（`finding add`），提出建议（`ruling propose`、`agreement propose`、术语、
`risk add`、`question new`），起草文档和交付物，并把计划链接到它检验的东西上。

**用户** 拍板：回答 Decision、批准或驳回 Ruling 的确切文本、同意或废止协作约定
与术语、放弃 Question、结束一轮、批准并给计划结题、切换到新模型、把一轮提升进
研究文件夹、选择一批批注该怎么处理。

机制是署名：

- agent 的动作要署名：`--agent <model>`，或者 `EXPNOTE_ACTOR=agent:<model>`。
  `user`、`web`、`system` 是保留名，冒用会被当作用法错误
  （`USAGE_BAD_ACTOR`）。
- 用户的动作要带上用户的原话，形式只能是 `--quote`、`--choice`、
  `--choice-file` 之一。没有就拒绝（`USER_WORDS_REQUIRED`，退出码 7），而不是
  替你猜。
- 动作一旦写入就生效。没有“稍后再确认”的队列要同步。

完整的协议，包括 Web UI 上点一下到底记录了什么，见 {doc}`../concepts/authorship`。

## 两个视图

同一个服务在两个路径上应答：

- `/` —— run 登记库：run、benchmark、分析文档。
- `/research/` —— 科研项目：计划、证据、结论，以及带有待办队列的方法记录页。

两者都是存储之上的视图。页面上看到的，命令都能打出来；命令写进去的，下次打开
页面就能看到。如果页面写入超时或被拒绝，刷新一下：页面会明确告诉你，它无法确定
这次操作是否已经记录。

## 接下来

- {doc}`../concepts/records-and-stores` —— 同样三个存储，但讲的是设计取舍，以及
  什么该放进哪一个。
- {doc}`../concepts/authorship` —— 人机协议的细节。
- {doc}`../concepts/research-loop` —— 计划、执行、证据、结论之间怎么连。
