(zh-install)=

# 安装 expnote

expnote 是一个本地优先（local-first）的工具箱：一个命令行工具，把实验记录、科研
方法记录及其文档都存进 SQLite；外加一个在本机 `127.0.0.1` 上提供同一份存储的
Web UI。没有东西跑在服务器上，也没有任何东西被发送到别处。

## 环境要求

- Python 3.11 或更高版本。
- 一个终端。下面的示例使用 Bash 风格的 shell。
- SQLite，Python 自带：不需要安装数据库服务，也不需要手工跑迁移。

不需要 Node.js，也没有构建步骤：Web UI 就是 CLI 直接提供的普通静态文件。

## 从代码仓库安装

```bash
git clone https://github.com/JaimeParker/expnote
cd expnote
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[research]"
```

`-e`（editable）会把仓库保持链接，所以 `git pull` 就是升级，`expnote` 命令
永远跑你手上的代码。`research` extra 会装上 PyYAML，科研层要用它读取：vault
front matter、`methodology respond`、`methodology load` 以及内置示例。

### extras

| extra | 装上什么 | 用来做什么 |
| --- | --- | --- |
| *（不装）* | Typer、FastAPI、uvicorn、Markdown、Plotly | run 登记库、Web UI、所有 run 与 benchmark 命令 |
| `research` | PyYAML | 科研层和内置示例：计划、证据、结论、方法记录 YAML 以及 `expnote demo init` |
| `charts` | matplotlib、numpy | 可选的图表辅助：`.npz` 序列数据源，以及用 matplotlib 的 Python 图表脚本；教程里的 CSV 图表不需要任何绘图库 |
| `semantic-local` | fastembed | `expnote index semantic` 可选用的本地向量嵌入 |
| `semantic-ann` | numpy、usearch | 大型语义索引可选用的 ANN 文件 |
| `dev` | pytest、pyyaml、ruff | 测试套件和 linter |

只装 run 登记库（`python -m pip install -e .`）是受支持的用法：有 run、有
benchmark、有 Web UI，只是没有科研层。

哪篇教程需要哪个 extra：每篇教程（以及 `expnote demo init`、quickstart 和
live demo）都需要 `research`。`tutorials/experiments` 只需要 `research`：它的
CSV 序列图画图用的是标准库，不是 `charts`。当你添加 `.npz` 图表数据源，或用
matplotlib/numpy 画图的 Python 图表脚本时，才装 `charts`。没有教程需要
`semantic-local`、`semantic-ann` 或 `dev`；它们用于语义搜索和开发 expnote 本身。

## 检查安装

```bash
expnote --help
expnote demo init
```

`expnote --help` 会列出各个命令组。`expnote demo init` 会写入内置的 TRPO→PPO
示例，把它注册成项目 `ppo`、工作区 `ppo-runs`，并打印写出来的内容。两条命令
都返回 0。

`expnote demo remove` 会把示例及其注册信息删掉，所以这个自检不会留下东西。

:::{note}
没有装 `research` extra 时，示例在写入任何东西之前就会停下：
`ENV_MISSING_DEPENDENCY`、退出码 6，并给出一行修复命令 `pip install
"expnote[research]"`。
:::

## expnote 把文件放在哪里

| 路径 | 内容 |
| --- | --- |
| `~/.config/expnote/config.toml` | 工作区登记表：已知工作区以及当前活跃的那个 |
| `~/.config/expnote/projects.toml` | 科研项目：项目 id、vault 根目录、项目目录、关联的工作区 |
| `~/.local/share/expnote/workspaces/<name>/` | 一个工作区：`expnote.sqlite`（run 登记库）、`events.jsonl`（审计日志）、`analyses/`、`notes/`、`doc-assets/` |
| `~/.local/share/expnote/research/projects/<project>/` | 该项目的方法记录库（`annotations.sqlite`）、决策库（`decisions.sqlite`）和 `events.jsonl` |
| `~/.local/share/expnote/research/index/<vault-id>/` | 从 vault 建起来的笔记索引；可以删，会重建 |
| 你自己选的普通本地 Markdown 研究文件夹（仅 Research 需要） | 你手写的 Markdown 笔记：计划、证据、结论、导出的文档——从不放 SQLite 库。Obsidian 可选；见 {doc}`faq` |

先说两个 expnote home：config home（`EXPNOTE_CONFIG_HOME`，放工作区与项目
登记表）和 data home（`EXPNOTE_DATA_HOME`，放 SQLite 库、工作区和示例）。
只有使用 Research 时，你才另外为自己写的笔记选一个普通本地 Markdown 研究
文件夹（即 `--vault-root` 文件夹）；Obsidian 可选，不要求有 `.obsidian/`——
关于 Obsidian、普通文件夹与导入器的完整回答见 {doc}`faq`。除非你明确要求
导出副本（`methodology export --dest DIR`、`methodology doc export`、
`workspace pack`），expnote 不会写到这些 home 和这个文件夹之外。

## 搬动这两个 home

每个 home 对应一个环境变量，expnote 会在它后面追加 `expnote/`，所以把变量指向
你想要的**父目录**：

```bash
export EXPNOTE_CONFIG_HOME=/tmp/expnote-check/config
export EXPNOTE_DATA_HOME=/tmp/expnote-check/data
expnote init --workspace scratch
```

`XDG_CONFIG_HOME` 和 `XDG_DATA_HOME` 会被当作后备。脚本里请优先用显式变量：
只设 XDG 变量的脚本会和桌面其它东西共用一个 home，一次手滑就会写进去。

## 升级与卸载

- **升级：** 在仓库里 `git pull`。schema 会在第一条打开旧库的命令里自动迁移，
  并在库旁边留下一个 `*.vN.bak` 副本。
- **先备份：** 工作区用 `workspace pack`，项目的记录和文档用
  `methodology export`。
- **卸载：** `python -m pip uninstall expnote`，然后删掉两个 home、示例
  （`expnote demo remove`）以及你自己建的普通本地研究文件夹。

## 排错

| 现象 | 原因与处理 |
| --- | --- |
| `expnote: command not found` | 虚拟环境没激活；执行 `. .venv/bin/activate` |
| `ENV_MISSING_DEPENDENCY`，退出码 6 | 缺 PyYAML：`pip install "expnote[research]"` |
| `SQLITE_BUSY`，退出码 6 | 另一个 expnote 进程持有写锁，例如 Web UI；关掉它或等一会儿 |
| `expnote demo init` 报 `PROJECT_ID_TAKEN` | 已经有 id 为 `ppo` 的项目注册在别的目录；`expnote project list` 能看到它 |

## 接下来

- {doc}`quickstart` —— 十分钟，用内置示例走完两个 Web UI。
- {doc}`mental-model` —— 两大功能以及它们如何衔接。
- {doc}`../concepts/records-and-stores` —— 同样的布局，但讲的是设计取舍，
  而不是一张路径表。
