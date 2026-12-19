(zh-faq)=

# 常见问题

## 必须用 Obsidian 吗？

不需要。研究文件夹（`vault`）就是一个带 YAML front matter 的普通本地 Markdown
文件夹，任何编辑器都行。`expnote project init` 接受任何普通本地目录，加不加
`--vault-root` 都可以；expnote 不要求 Obsidian 插件，也不要求 `.obsidian/`
目录。expnote 从不修改 `.obsidian/` 或其设置；它只在可选的 vault 发现
（`project init`）时检查该目录是否存在，以确定 vault 根目录；旧版迁移备份会包含
它的一份只读副本。如果你喜欢 Obsidian 的记笔记体验（双链、关系图、移动端随手
记），就用它；expnote 的保证不依赖它。

没有通用的外部渠道导入器，也没有脆弱的双向同步：

- **方法论讨论和文档直接存在 SQLite 里**（`annotations.sqlite`，存储文档正文）。
  在 Web UI 里原生审阅，或者直接在终端里把你的反馈或决定告诉 agent，由 agent
  在支持的命令上用 `--quote` / `--choice` 把你本人的原话逐字记下来。
  `methodology doc import-comments` 只从一份 Markdown 副本中导入明确的
  `by user:` 片段。
- **手写的科研循环笔记**（`PLAN-*`、`exec--*`、`EV--*`、`RES--*`）以普通
  Markdown 文件保存在本地项目目录里。expnote 按路径读取和索引它们——对选择使用
  Obsidian 或 Obsidian MCP 的用户同样方便。
- **每项事实只有一个事实来源**：要么是它的 SQLite 行，要么是它的 Markdown
  文件，从不两者兼有。在磁盘上改文件不会产生新文档版本或反馈条目；发布也不会
  创建文档文件，除非你明确导出它（`doc export`、`methodology export`）或运行
  仅限用户执行的 `methodology promote`。

## 我只想记录 run，不建科研项目，可以吗？

可以，而且这是受支持的用法，不是残缺版本。`expnote init --workspace my-runs`
加上 `run`、`benchmark`、`web` 就是完整的 run 登记库和 runs/benchmarks UI。这条
路径上没有任何一步会去读 vault 或方法记录库。

## 必须用 Web UI 吗？

不必。每个页面都是同一份存储上的视图，每个写入都有对应命令：`expnote web` 方便
浏览，也方便那些点一下更省事的动作（回答 Decision、选择一批批注该怎么处理），但
`expnote run query`、`methodology show`、`methodology decision answer` 等等在终端
里做的是同一件事。

## 我的数据在哪里？

在两个 expnote home 和你自己的 vault 文件夹里：

| 内容 | 路径 |
| --- | --- |
| 工作区登记表、项目登记表 | `~/.config/expnote/config.toml`、`~/.config/expnote/projects.toml` |
| run 登记库及其审计日志 | `~/.local/share/expnote/workspaces/<name>/` |
| 方法记录库、决策库、审计日志 | `~/.local/share/expnote/research/projects/<project>/` |
| 你手写的笔记 | 你选定的 vault 文件夹 |

`EXPNOTE_CONFIG_HOME` 和 `EXPNOTE_DATA_HOME` 可以搬动前两组。备份的方法见
{doc}`../guides/backup-and-restore`。

## 什么都没写进去，为什么？

因为 expnote 默认只预演。不带 `--apply` 的命令是一次 dry run：它打印 JSON 信封，
里面有 `"applied": false`，退出码 4。加 `--apply` 才会真正写入。

## 退出码是什么意思？

| 码 | 含义 |
| --- | --- |
| 0 | 成功（包括“检查没有发现失败项”） |
| 1 | 检查发现了 FAIL |
| 2 | 用法错误：选项不对、actor 不合法、输入文件格式错 |
| 3 | 找不到：未知 id、项目或文件 |
| 4 | 预演，有待写入的改动 |
| 5 | 冲突或拒绝：闸门未通过、页面已过期、记录已归档 |
| 6 | 环境问题：缺依赖、数据库被锁、路径不对 |
| 7 | 缺少用户原话，或原话与动作不匹配 |

信封里的 `error.code` 会给出具体是哪种情况（`LOOP.PLAN_UNLINKED`、
`USER_WORDS_REQUIRED`、`PAGE_STALE`……）。逐条说明见
{doc}`../reference/errors-and-exit-codes`。

## 为什么命令要 `--quote`？

因为有些动作只属于用户，expnote 不允许 agent 替用户编造意图。回答 Decision、批准
Ruling 文本、同意术语、放弃 Question、结束一轮、采用模型，都要带上用户的原话：
`--quote '<用户的原话>'`、`--choice '<对话框 JSON>'` 或 `--choice-file FILE`。三者
一个都没有，命令会被拒绝（`USER_WORDS_REQUIRED`，退出码 7），并且什么都不写。

## agent 怎么证明自己是谁？

每次写入用 `--agent <model>`，或者整个会话设 `EXPNOTE_ACTOR=agent:<model>`。
`user`、`web`、`system` 是保留名，冒用会报 `USAGE_BAD_ACTOR`；命令行上不带
`agent:` 的裸模型名也会被接受并规范化。见 {doc}`../concepts/authorship`。

## 有两个文档命令，该用哪个？

它们属于不同的存储：

- `expnote doc add` / `expnote doc update` —— run 登记库里的**分析文档**：跨 run
  的总结，带图表，在 `/` 浏览。
- `expnote methodology doc new` / `doc publish` —— 项目方法记录库里的**方法文档**：
  带编号的 `DOC-` 版本，有轮次和批注批次，在 `/research/` 浏览。

实验日志式的 README 一般用前者；需要用户批注的科研总结用后者。

## 发布文档会写文件吗？

不会。发布（`methodology doc new` / `doc publish` / `publish`）把文档正文存进
SQLite（`annotations.sqlite`，即 `doc_texts`），不会在磁盘上创建 Markdown 文档
文件；SQLite 存储、审计日志 `events.jsonl` 以及 `ops/annotations.jsonl` 这类
派生备份会照常更新，可读的 Markdown 文件只在明确导出或仅限用户执行的 `promote`
时才会写出。明确导出写到哪里取决于命令：`doc export DOC` 默认写到被跟踪的文档
路径（可以在本地研究文件夹内，或用 `--dest` 写到受保护根目录之外）；
`methodology export` 把独立的导出包写到受保护根目录之外；仅限用户执行的
`promote` 把已结束的轮次复制进研究文件夹。你在磁盘上改文件，不会变成新版本，
也不会变成反馈。

## 反馈和科研循环笔记存在哪里？

完整的普通文件夹、Obsidian 与无导入器说明见上面**必须用 Obsidian 吗？**：方法论
讨论和文档存在 SQLite（`annotations.sqlite`）里，而手写的科研循环笔记
（`PLAN-*`、`exec--*`、`EV--*`、`RES--*`）是本地项目文件夹里的普通 Markdown
文件，按路径索引。没有通用的外部渠道导入器；反馈通过 Web UI 到达，或由 agent
记录你本人的原话。

## `expnote discuss` 还能用吗？

能。`expnote methodology` 和 `expnote discuss` 是同一个命令组注册了两次，所有老的
`expnote discuss ...` 命令都还能解析，JSON 里的 `command` 字段会写出你实际用的
拼写。新工作请用 `methodology`。

## expnote 会连网或调用 git 吗？

不会。expnote 从不运行 `git`，自身也不发起任何网络请求。唯一的例外需要你主动
触发：`expnote sync wandb-status` 会去取 metadata 里带 `wandb_url` 的 run 的
状态，而且只有你运行它的时候才会。

## 多台机器能共用一个项目吗？

存储是本地、单写者的：同一时刻只有一个进程，靠锁保证——`SQLITE_BUSY`（退出码 6）
就表示别人正持有。跨机器搬迁要显式做：

- run 工作区用 `expnote workspace pack ARCHIVE` 和
  `expnote workspace unpack ARCHIVE`，解包时会重写本地路径。
- `methodology export --apply` 写出完整导出包（清单、校验和、记录、文档、批注、
  归档）；`methodology restore-export DIR --apply` 把它恢复进一个空的记录库。
- vault 就是普通文件夹，你已经在用的同步或版本控制都能用于它。expnote 不会替你
  做这件事。

## 升级时会发生什么？

schema 会就地自动迁移，在项目写锁下进行，由第一条打开旧库的命令触发。它会在库
旁边写一份 `annotations.sqlite.vN.bak` 副本，每迁移一步发出一条
`STORE_MIGRATED` 警告，并加一条审计。`methodology check` 这类只读命令只预演，
不迁移。老笔记和老 id 继续可用；老的讨论模型也继续可用，直到你运行
`methodology adopt`。

## 怎么删除东西？

- run、topic、artifact：`expnote run delete` 打上一个删除时间戳。记录会从列表、
  查询、benchmark 和投影输出里消失，行本身留着，供审计。
- 方法记录：`finding retract`、`decision withdraw`、`ruling retire` 或
  `question drop`。链接从不删除，只标记为已移除，所以历史一直读得懂。
- 文档：版本是不可变的。要改就发新版本，不要改旧版本。
- 整个示例或工作区：`expnote demo remove`，或者删掉工作区目录后重新
  `expnote init`。

## 会有数据发到外面吗？

不会。expnote 是本地优先的：存储在你自己 home 目录下的 SQLite 文件里，Web UI
默认只绑定 `127.0.0.1`，vault 是你自己的文件夹。没有上传，也不收集遥测。

## 在哪里报问题或提需求？

仓库在 <https://github.com/JaimeParker/expnote>；提 issue 时带上你运行的命令、
退出码，能附上 `--json` 信封就更好。信封之所以保持稳定，就是为了让一次报告可以
一次性贴完。
