(zh-reference-storage)=

# 存储布局

expnote 在研究文件夹之外保留两个根目录：一个**配置 home** 记录有哪些工作区和
项目，一个**数据 home** 保存所有 SQLite 库、索引、备份和审计文件。两者都可以用
环境变量改换位置；见 {doc}`env-vars`。

## 两个 home

```text
~/.config/expnote/
  config.toml                工作区登记：active_workspace、workspace.<name>.dir
  projects.toml              项目登记：active_project、projects.<id>.*
  run-templates/<id>.json    你自己的运行模板（所有工作区；项目目录里的同名文件优先）
  run-media.json             工作区之外、Web UI 可提供媒体文件的目录
  events.jsonl               用户级设置的审计事件（`run-media.root.add` 等）

~/.local/share/expnote/
  workspaces/<name>/         一个 run 登记库工作区
  research/index/<index_id>/ 可重建的笔记索引（trigram 全文）
  research/<vault_key>/      vault 的写锁
  research/spill/            大导出包的临时空间
  research/projects/<id>/    一个项目的状态：文档、方法论、决策、profile 和资源
  demos/trpo-to-ppo/         内置示例：标记与 methodology-bundle 副本
```

`$XDG_CONFIG_HOME` 和 `$XDG_DATA_HOME` 改换这两个根目录，expnote 会追加自己的
目录名。`$EXPNOTE_CONFIG_HOME` 和 `$EXPNOTE_DATA_HOME` 优先于它们。

### `projects.toml`

每个项目一张表，以项目编号为键。每项记录：

| 键 | 含义 |
|---|---|
| `vault_root` | 已注册的根目录：对 `vault`/`split` 项目，是一个存放 Markdown 文件与插图的普通本地文件夹；对 `managed` 项目，就是这个状态目录本身（见 {doc}`../start/faq`）；`vault_root_alternates` 保存曾经的路径，例如更换挂载点之后 |
| `project_dir` | 该根目录内的项目文件夹；对 `managed` 项目来说它就是同一个状态目录 |
| `images_dir` | 插图目录 |
| `profile_note` | profile 笔记：项目的全部约定 |
| `workspaces` | 与本项目关联的 run 登记库工作区 |
| `layout` | `vault`、`split` 或 `managed` |
| `carrier` | `file`（手写的总览文档在磁盘上）或 `sqlite`（`managed` 项目：文档在 `annotations.sqlite` 里） |
| `results_in_vault`、`evidence_in_vault` | `split` 项目里各类材料的存放位置 |
| `discussions_dir` | 外部的讨论根目录，为空表示默认位置 |
| `quiet_window_seconds` | 回写的静默窗口 |

导出包的导出目录**不**在这里：`methodology export-dir` 把它保存在库自身的元数据
中，这样登记文件永远不会给出一个与库不一致的路径。

## 一个 run 登记库工作区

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
`collection.update`、`collection.delete`（载荷键 `collection_id`），以及每次迁移
一条的 `schema.migrate`（`from`、`to`、`backup`）。MOC 改名为合集之前写入的
行保留旧名字 `moc.add` / `moc.update` / `moc.delete` 和 `moc_id`；日志从不改写。
见 {doc}`../guides/collection-rename`。

`expnote init` 创建这个目录；`expnote workspace use <name>` 把它设为默认；
`expnote workspace pack` 与 `unpack` 把它搬到另一台设备，并改写 `config.toml`
中的本机路径。

## 一个项目的状态目录

```text
~/.local/share/expnote/research/projects/<id>/
  annotations.sqlite             方法论与文档库
  annotations.sqlite.v<N>.bak    每个自动 schema 步骤一份备份，不覆盖已有文件
  .annotations.sqlite.txbak      两库提交失败时可回滚到的库镜像
  .two_store_pending.json        两库提交标记，正常提交后删除
  .two_store.lock                两库提交期间持有的锁
  decisions.sqlite               工作流与计划循环决策
  events.jsonl                   只追加的审计日志
  journal/                       回写用的前像日志
  revisions/<sha256>.md          文档资源，按内容寻址
  revisions/assets/<sha256>      页面附件和登记时的图片，按内容寻址
  backups/adopt-<UTC>/           `methodology adopt` 提交前写下的备份
  profile.md                     （managed 项目）profile 笔记
  images/                        （managed 项目）插图
  evidence/                      （managed 项目）已注册的证据文件
  ops/decisions.jsonl            （managed 项目）expnote 写出的决策备份
  ops/annotations/               （managed 项目）讨论备份
```

项目编号是唯一的键；目录名把 `/` 换成 `_`。`annotations.sqlite` 是以下内容的
事实来源：Ruling、Decision、Question、Finding、Risk、来源、链接、协作约定、
术语、计划链接、批次、文档、文档正文和用户原话。`decisions.sqlite` 保存计划循环
和严格工作流的决策。存在 SQLite 里的文档在 JSON 输出中的路径形如
`@docs/<文档 id>.md`，例如 `@docs/EV-PLAN-001-1.md`；页面和人读输出只显示 id。
在独立的 `managed` 项目里，状态目录里只有 profile、插图、证据文件、备份、两个 SQLite
库以及它们的 WAL/锁文件；没有 vault 文件夹。

文档正文是一行记录，不是一个文件。`revisions/<sha256>.md` 是按哈希命名的副本，
由 `doc write-revisions` 为旧代码路径写出；它是派生数据，而 `doc export` 才是
在人类要求的位置写出文档的命令。

SQLite 承载的项目把插图放在状态目录的 `images/` 里。`ev publish` 和 `res publish`
会把只存在于 vault 的图片复制进来，从不写 vault。页面自己的文件是附件：表 `doc_attachments`
保存名字、SHA-256、角色和使用该文件的页面版本，字节存为 `revisions/assets/<sha256>`，
多个页面共用时也只存一份（用 `expnote attach verify` 检查）。已登记的 evidence 页面在登记时的图片也存在那里。所以图片文件
移动或消失后页面仍然完整。命令和查找顺序见{ref}`zh-attachments`。

## 导出包

`methodology export-dir --set DIR` 把导出包指向一个位于研究文件夹、项目和
expnote 自己的目录之外的目录。`methodology export` 写出它，并整体替换上一份
内容：

```text
DIR/
  MANIFEST.json                               schema 版本、导出时间、计数、每个文件的 sha256
  METHODOLOGY.md                              可读记录：Ruling、Decision、Question、
                                              Risk、协作约定、术语、计划
  records.jsonl                               方法论库的每一行，一行一个对象，
                                              按 (表, 主键) 排序
  topics/<topic>/<NN>_<slug>.md               每份文档的当前版本
  topics/<topic>/versions/<NN>_<slug>.v<k>.md 每一个版本
  topics/<topic>/annotations.jsonl            该 topic 的批注、回复与批次
  archive/archive.jsonl                       采用新模式之前形态的旧表
```

`.expnote-export.lock` 位于导出包旁边，不属于导出包；`.git` 目录不计入清单，
所以导出包本身可以是一个 Git 检出根目录。expnote 从不运行 git——由用户提交并
推送。

导出包在一轮结束之后写出，或由 `methodology export --apply` 写出。
`methodology restore-export` 先校验清单与每个校验和，并要求目标库为空。

## vault、split 与 managed 布局

项目在 `expnote project init` 时选择三种布局之一。

**`managed`**（独立）。不带 `--project-dir` 的 `expnote project init NAME` 不会
在 expnote 自己的数据 home 之外创建文件夹。项目完全住在
`research/projects/<id>/` 下（`layout: managed`、`carrier: sqlite`）：
`profile.md` 和 `images/` 是普通文件，`evidence/` 和 `ops/` 导出就在它们旁边，
而总览与讨论文档是 `annotations.sqlite` 里的行。

**`vault`**（指向文件夹的项目的默认布局）。所有手写的文件都在研究文件夹内的
项目文件夹里。下面的安排（`Research/`、`Attachments/`）只是一个示意例子；
expnote 跟随项目 profile（{doc}`../start/faq`）：

```text
<研究文件夹>/              已注册的本地 Markdown 根目录（vault_root）
  Attachments/<project>/   插图（示意安排）
  Research/<project>/      （示意安排）
    profile.md             profile 笔记（必需）
    plans/                 计划
    ops/                   执行计划、证据附录、日志、偏差登记
    ops/decisions.jsonl    expnote 写出的决策备份
    ops/annotations/       讨论备份（默认根目录）
    evidence/              证据页面
    results/               每个计划一份最终结论
    discussions/<topic>/   讨论 topic 文件夹（默认根目录）
```

**`split`**。手写材料留在研究文件夹内，体积大的产物移到研究文件夹之外。
`project_dir` 仍在研究文件夹内，`material_dir` 变为外部根目录，而
`results_in_vault` / `evidence_in_vault` 分别决定每一类材料的位置：

| 类别 | `vault` 布局 | `split` 布局 |
|---|---|---|
| plans | `<project>/plans/` | `<project>/plans/` |
| evidence | `<project>/evidence/` | `material/evidence/`，或 `evidence_in_vault` 时留在研究文件夹 |
| appendices | `<project>/evidence/_appendices/` | `material/evidence/_appendices/` |
| results | `<project>/results/` | `material/results/`，或 `results_in_vault` 时留在研究文件夹 |
| discussions | `<project>/discussions/` | `material/discussions/`，或外部根目录 |

笔记的键是它相对于 `material_dir` 的路径；`split` 项目不拥有的研究文件夹内的
笔记以 `@vault/<path>` 引用（沿用 `vault` 前缀来指研究文件夹），而位于外部讨论
根目录下的笔记以 `@discuss/<path>` 引用。`expnote project migrate-layout`、
`results-in-vault`、`storage` 和 `restore-storage` 在布局之间迁移，并保留一份
经过校验的备份。

执行 `expnote project detach` 之后，`split` 项目的研究文件夹是
`<data home>/research/content/<id>/`，其下的路径与 vault 中相同，所以每个 `@vault/<path>`
键仍然有效。`projects.toml` 的 `former_vault_roots` 记录它离开的 vault，项目状态目录中的
`detach.json` 保存 `--undo` 需要的内容。见 {ref}`脱离 vault <zh-cli-leave-vault>`。

## `_expnote/` —— 有效文件与冻结文件

讨论根目录在 `_expnote/` 下保存生成的文件。它们是导出结果，从不是事实来源；
较早版本写进 topic 文件夹的那些文件会被 expnote 删除。

| 文件 | 状态 |
|---|---|
| `FEEDBACK.md` | 有效：每个 topic 一节 |
| `GLOSSARY.md` | 有效，出现术语之后写出 |
| `annotations/` | 有效，仅在讨论根目录位于 vault 之外时写出（见下） |
| 图表导出 | 有效 |
| `ROADMAP.md` | 采用新模式后冻结 |
| `CONSENSUS.md` | 采用新模式后冻结 |
| `DECISIONS.md` | 采用新模式后冻结 |
| `main-decisions.jsonl` | 采用新模式后冻结 |

「冻结」意味着文件保留采用新模式那一刻的文本，不再重新生成；新建 topic 或记录
永远不会改写它。采用新模式之前，同样这些文件由库重新生成；而无论哪种情况，导出
包中的 `METHODOLOGY.md` 都是当前的记录。

## 讨论备份

`annotations/`（外部 root 时为 `<discussions root>/_expnote/annotations/`，否则为
`ops/annotations/`）以 JSONL 保存讨论表，每行一条记录：

```text
annotations/
  docs/<DOC-ID>.jsonl        每篇文档一个：它的版本、批注、回复、已读、处理结果、
                             批次与事件
  topics/<topic>.jsonl       属于某个 topic、但不属于单篇文档的内容：轮次、brief、
                             decision、术语、图
  project.jsonl              项目级记录：路线图、主要决定、计数器
```

每条记录只在一个文件里，所以一次写只改动它涉及的文档和 topic 的文件。文件名就是
id。无法在所有系统上作为文件名的 id（含分隔符或 `..`、Windows 保留名、两个只有
大小写不同的 id）会让导出停止（`EXPORT_UNSAFE_ID`）。

## 内置示例

```text
~/.local/share/expnote/demos/trpo-to-ppo/
  .expnote-demo.json         标记：id、name、version、layout、complete、root、
                             projectDir、workspace、workspaceDir、initializedAt
  methodology-bundle/        初始化时恢复进项目库的导出包
```

示例是一个独立的（`layout: managed`、`carrier: sqlite`）项目 `ppo`，没有
`vault/` 文件夹。`expnote demo init` 写下上面的标记和 bundle 副本，并把项目状态
放在 `~/.local/share/expnote/research/projects/ppo/`：

```text
~/.local/share/expnote/research/projects/ppo/
  profile.md                 示例 profile（`images.dir: images`）
  images/trpo-vs-ppo.svg     合成插图
  evidence/curve.json        注册为证据的合成交付物
  annotations.sqlite         DOC-0001..DOC-0009、方法记录、批注
  decisions.sqlite           PPO-DEC-0001..0004 与工作流状态
  events.jsonl               审计日志
  ops/decisions.jsonl        决策备份
  ops/annotations/           讨论备份
  revisions/                 派生的按哈希命名修订副本
```

它的 run 登记库工作区是 `~/.local/share/expnote/workspaces/ppo-runs/`（六次 run、
`t2p-analysis` 文档及其 CSV 图表资源）。示例项目编号和工作区在 `projects.toml`
和 `config.toml` 中登记。`demo remove` 会删掉示例根目录、项目状态目录和那个
工作区，然后取消登记——除此之外什么都不删。
