(zh-reference-storage)=

# 存储布局

expnote 在研究文件夹之外保留两个根目录：**配置目录**记录有哪些工作区和项目，
**数据目录**保存所有 SQLite 库、索引、备份和审计文件。两者都可以用环境变量改换位置；
见 {doc}`环境变量 <env-vars>`。

## 两个主目录

```text
~/.config/expnote/
  config.toml                工作区登记：active_workspace、workspace.<name>.dir
  projects.toml              项目登记：active_project、projects.<id>.*
  run-templates/<id>.json    你自己的运行模板（所有工作区；项目目录里的同名文件优先）
  run-media.json             工作区之外、Web UI 可提供媒体文件的目录
  events.jsonl               用户级设置的审计事件（`run-media.root.add` 等）

~/.local/share/expnote/
  workspaces/<name>/         一个运行登记工作区
  research/index/<vault_id>/ 可重建的笔记索引（trigram 全文）
  research/<vault_key>/      vault 的写锁
  research/spill/            大导出包的临时空间
  research/projects/<id>/    一个项目的方法论与决策状态
  demos/trpo-to-ppo/         内置示例
```

`$XDG_CONFIG_HOME` 和 `$XDG_DATA_HOME` 改换这两个根目录，expnote 会追加自己的目录名。
`$EXPNOTE_CONFIG_HOME` 和 `$EXPNOTE_DATA_HOME` 优先于它们。

### `projects.toml`

每个项目一张表，以项目编号为键。每项记录：

| 键 | 含义 |
|---|---|
| `vault_root` | 已注册的本地 Markdown 根目录：一个存放 Markdown 文件与插图的普通文件夹（Obsidian 可选；不需要 `.obsidian/`）（`vault_root_alternates` 保存曾经的路径，例如更换挂载点之后） |
| `project_dir` | 该研究文件夹内的项目目录 |
| `images_dir` | 插图目录 |
| `profile_note` | profile 笔记：项目的全部约定 |
| `workspaces` | 与本项目关联的运行登记工作区 |
| `layout` | `vault` 或 `split` |
| `results_in_vault`、`evidence_in_vault` | `split` 项目里各类材料的存放位置 |
| `discussions_dir` | 外部的讨论目录，为空表示默认位置 |
| `quiet_window_seconds` | 回写的静默窗口 |

导出包目录**不**在这里：`methodology export-dir` 把它保存在库自身的元数据中，这样
登记文件永远不会给出一个与库不一致的路径。

## 一个运行登记工作区

```text
~/.local/share/expnote/workspaces/<name>/
  expnote.sqlite             主题、运行、关系、附件、试验台（rig）、文档、合集、benchmark
  events.jsonl               只追加的审计日志
  config.toml                工作区设置（obsidian_root、projection、目录）
  cache/
  doc-assets/<doc_id>/charts.*  {{ chart:<id> }} 背后的 Web 专用图表数据
  run-templates/<id>.json    仅此工作区使用的运行模板（优先级最高）
```

对合集层的写操作会向工作区的 `events.jsonl` 追加这些审计事件：`collection.add`、
`collection.update`、`collection.delete`（载荷键 `collection_id`），以及每次迁移一条的
`schema.migrate`（`from`、`to`、`backup`）。MOC 改名为合集之前写入的行保留旧名字
`moc.add` / `moc.update` / `moc.delete` 和 `moc_id`；日志从不改写。见
{doc}`../guides/collection-rename`。

`expnote init` 创建这个目录；`expnote workspace use <name>` 把它设为默认；
`expnote workspace pack` 与 `unpack` 把它搬到另一台设备，并改写 `config.toml`
中的本机路径。

## 一个项目的状态目录

```text
~/.local/share/expnote/research/projects/<id>/
  annotations.sqlite             方法论（讨论）库
  annotations.sqlite.v<N>.bak    每个自动 schema 步骤一份备份，不覆盖已有文件
  .annotations.sqlite.txbak      两库提交失败时用于回滚的库镜像
  .two_store_pending.json        两库提交标记，正常提交后删除
  .two_store.lock                两库提交期间持有的锁
  decisions.sqlite               决策库（命令行这一侧只读）
  events.jsonl                   只追加的审计日志
  journal/                       回写用的前像日志
  revisions/<sha256>.md          文档正文，按内容寻址
  backups/adopt-<UTC>/           `methodology adopt` 提交前写下的备份
  .expnote-demo.json             仅当该目录属于内置示例时存在
```

项目编号是唯一的键；目录名把 `/` 换成 `_`。`annotations.sqlite` 是 Ruling、
Decision、Question、Finding、Risk、来源、链接、工作约定、术语、计划链接、批注批、
文档、文档正文和用户原话的唯一来源。`decisions.sqlite` 保存较早的逐条决策记录，
读取它只是为了得到计划的豁免集。

文档正文是一行记录，不是一个文件。`revisions/<sha256>.md` 是按哈希命名的副本，由
`doc write-revisions` 为旧代码路径写出；它是派生数据，而把文档写到人指定的位置是
`doc export` 的职责。

## 导出包

`methodology export-dir --set DIR` 把导出包指向一个位于研究文件夹、项目和 expnote 自己的
目录之外的目录。`methodology export` 写出它，并整体替换上一份内容：

```text
DIR/
  MANIFEST.json                               schema 版本、导出时间、计数、每个文件的 sha256
  METHODOLOGY.md                              可读记录：Ruling、Decision、Question、
                                              Risk、工作约定、术语、计划
  records.jsonl                               方法论库的每一行，一行一个对象，
                                              按 (表, 主键) 排序
  topics/<topic>/<NN>_<slug>.md               每份文档的当前版本
  topics/<topic>/versions/<NN>_<slug>.v<k>.md 每一个版本
  topics/<topic>/annotations.jsonl            该主题的批注、回复与批注批
  archive/archive.jsonl                       采用新模式之前形态的旧表
```

`.expnote-export.lock` 位于导出包旁边，不属于导出包；`.git` 目录不计入清单，因此
导出包本身可以是一个 Git 检出目录。expnote 从不执行 git——由用户提交并推送。

导出包在轮次关闭之后写出，或由 `methodology export --apply` 写出。
`methodology restore-export` 先校验清单与每个校验和，并要求目标库为空。

## vault 布局与 split 布局

项目在 `expnote project init` 时选择两种布局之一。

**`vault`**（默认）。所有编写出来的文件都在研究文件夹内的项目目录内。下面的
安排（`Research/`、`Attachments/`）只是一个示意例子；expnote 跟随项目 profile，
并不以固定文件夹名为准，其中也不包含 `.obsidian/` 目录：

```text
<研究文件夹>/           已注册的本地 Markdown 根目录（vault_root）
  Attachments/<project>/   插图（示意安排）
  Research/<project>/      （示意安排）
    profile.md                      profile 笔记（必需）
    plans/                          计划
    ops/                            执行计划、证据附录、日志、偏差登记
    ops/decisions.jsonl             expnote 写出的决策备份
    ops/annotations.jsonl           讨论备份（默认目录）
    evidence/                       证据页面
    results/                        每个计划一份最终结论
    discussions/<topic>/            讨论主题目录（默认位置）
```

**`split`**。编写的材料仍留在研究文件夹内，体积大的产物移到研究文件夹之外。`project_dir`
仍在研究文件夹内，`material_dir` 变为外部根目录，`results_in_vault` 与
`evidence_in_vault` 分别决定两类材料的位置：

| 类别 | `vault` 布局 | `split` 布局 |
|---|---|---|
| plans | `<project>/plans/` | `<project>/plans/` |
| evidence | `<project>/evidence/` | `material/evidence/`，或 `evidence_in_vault` 时留在研究文件夹 |
| appendices | `<project>/evidence/_appendices/` | `material/evidence/_appendices/` |
| results | `<project>/results/` | `material/results/`，或 `results_in_vault` 时留在研究文件夹 |
| discussions | `<project>/discussions/` | `material/discussions/`，或外部目录 |

笔记的键是它相对于 `material_dir` 的路径；`split` 项目不拥有的研究文件夹内笔记以
`@vault/<path>` 引用（这是沿用 `vault` 前缀来指研究文件夹），外部讨论目录下的笔记以 `@discuss/<path>` 引用。
`expnote project migrate-layout`、`results-in-vault`、`storage` 和
`restore-storage` 在布局之间迁移，并保留一份经过校验的备份。

## `_expnote/` —— 有效文件与冻结文件

讨论目录在 `_expnote/` 下保存生成的文件。它们是导出结果，从不是唯一来源；较早版本写进
主题目录的那些文件会被 expnote 删除。

| 文件 | 状态 |
|---|---|
| `FEEDBACK.md` | 有效：每个主题一节 |
| `GLOSSARY.md` | 有效，出现术语之后写出 |
| `annotations.jsonl` | 有效，仅在讨论目录位于 vault 外时写出 |
| 图表导出 | 有效 |
| `ROADMAP.md` | 采用新模式后冻结 |
| `CONSENSUS.md` | 采用新模式后冻结 |
| `DECISIONS.md` | 采用新模式后冻结 |
| `main-decisions.jsonl` | 采用新模式后冻结 |

「冻结」意味着文件保留采用新模式当时的内容，不再重新生成；新建主题或条目永远不会改写
它。采用新模式之前，同样这些文件由库重新生成；而无论哪种情况，导出包中的
`METHODOLOGY.md` 都是当前的记录。

## 内置示例

```text
~/.local/share/expnote/demos/trpo-to-ppo/
  .expnote-demo.json         标记：id、version、complete、root、workspace
  vault/                     内置示例自带的本地 Markdown 研究文件夹，含其项目目录
  images/                    合成的插图
  methodology-bundle/        初始化时恢复进项目库的导出包
```

`demo init` 还会在 `projects.toml` 中登记一个项目，并在 `workspaces/<name>/` 下登记
一个工作区。`demo remove` 删除示例根目录、项目状态目录和那个工作区，然后取消登记——
除此之外什么都不删。
