# 备份与恢复

一个 expnote 项目的状态分四类存放，没有任何一个文件能覆盖全部。本指南把备份从
完整到部分排序，逐一说明各自携带什么，以及每种丢失之后该跑哪条命令。

| 状态 | 在哪 | 由谁覆盖 |
| --- | --- | --- |
| methodology 记录、文档正文、批注、批次、用户的话 | 项目状态目录里的 `annotations.sqlite` | 导出包（完整） |
| execution decision 及其事件日志 | `decisions.sqlite` + `ops/decisions.jsonl` | `decision export` / `decision restore` |
| run 登记表：合集、topic、run、文档、benchmark | run 工作区（`expnote.sqlite`） | `workspace pack` / `workspace unpack` |
| 你编写的 Markdown：plan、exec plan、evidence、result、TODO | vault 或研究项目目录 | 你自己的同步或 Git |

审计文件 `events.jsonl` 就在库旁边；备份状态目录时一起带走。

## 1. 导出包 —— 完整的 methodology 备份

导出包是唯一携带 methodology 库全部内容的备份。目录设置一次，放在 vault 之外：

```bash
expnote methodology export-dir --set /backups/example-methodology --apply
expnote methodology export-dir                          # 显示当前目录
expnote methodology export --apply                      # 写导出包
expnote methodology export --dest /backups/other --apply   # 一次性指定目录
```

`export-dir` 存在库里，不在项目登记表里。目录必须在 vault、项目目录以及 expnote
自己的 config 与 data 目录之外；否则报 `USAGE_PATH_INSIDE_VAULT`（退出 2）。
没有目录时，`export` 报 `EXPORT_DIR_UNSET`（退出 5），并提示你传 `--dest` 或设置
一个。

导出包每次整体重写，所以它镜像库的当前状态，而不是累积版本：

```text
MANIFEST.json                       模式版本、导出时间、计数、每个文件的 sha256
METHODOLOGY.md                      Ruling、Decision、Question、Risk、约定、术语、plan
records.jsonl                       新模型的每一行，一行一个 JSON 对象
topics/<topic>/01_slug.md           每个 topic 的文档
topics/<topic>/versions/01_slug.v2.md
topics/<topic>/annotations.jsonl    该 topic 的批注、回复和批次
archive/archive.jsonl               旧表，格式与 export-store 相同
```

每个文件先写成同目录的 `.tmp`，fsync 后重命名；上次导出在 `topics/` 下、这次不再
写出的文件会被删除。expnote 从不运行 git：目录的提交或复制由你来做。

**关闭轮次也会写它。** 设置过 `export-dir` 之后，关闭轮次在关闭提交后写导出包，
并报告写了哪些文件。没有目录时关闭仍然成立，但会警告 `EXPORT_DIR_UNSET`；
导出包写不出来时警告 `EXPORT_FAILED`，关闭照样成立。之后可以再用
`methodology export --apply` 补写。

**恢复。** `restore-export` 要求目标库是空的：

```bash
expnote methodology restore-export /backups/example-methodology --json         # 预演
expnote methodology restore-export /backups/example-methodology --apply
```

它在碰 SQLite 之前先校验 `MANIFEST.json` 和每个校验和（`MANIFEST_INVALID`、
`BUNDLE_INCOMPLETE`、`CHECKSUM_MISMATCH`），拒绝有行的库（`STORE_NOT_EMPTY`；
任何库被打开时写入的 `meta` 行不算），在内存里搭出库并跑
`PRAGMA integrity_check` 与 `PRAGMA foreign_key_check`，然后在独占锁下把行写进
目标文件——不换文件。导出、恢复到空库、再导出，得到的字节相同，这是证明备份真实
可用的最便宜办法。

## 2. `export-store` / `restore-store` —— 部分 JSONL 备份

```bash
expnote methodology export-store --json              # 预演：看看会写出什么
expnote methodology export-store --apply             # 更新 ops/annotations/
expnote methodology restore-store --from ops/annotations --apply
```

`export-store` 写一个确定性的 `ops/annotations/` 目录（外部 root 时是
`<discussions root>/_expnote/annotations/`）：每篇文档、每个 topic 和项目各一个
JSONL 文件（{doc}`布局 <../reference/storage-layout>`）。每次写操作都会让它保持最新。

`restore-store` 读这个目录。`--from` 接受这种结构的目录或单个 JSONL 文件；不给
`--from` 时，如果只有单个 `annotations.jsonl`（没有目录）就读它，两者都在则拒绝。恢复项目自己的目录时，如果 expnote 写过的文件有缺失，会被拒绝
（`EXPORT_INCOMPLETE`）；每个 `--replace` 结果都列出 `droppedDocs`，即库里有而恢复
内容里没有的文档，请在预演时查看。

只有单文件 `annotations.jsonl` 的项目，在第一次写时得到这个目录。之后单文件若未被
改过就删除（副本放进状态目录的 `journal/`）；改过的则保留并一直报告，直到你删掉它
或传 `--force`。

这个形式**只**携带旧的讨论表：
轮次、批注、回复、brief、术语、topic map 及其事件日志。它**不**携带 methodology
记录、用户的话、批次指示、plan 链接与豁免、文档正文、文档补充材料（哪些文档挂在哪个版本上）、
`discussion_rounds.close_words` 或 `glossary_terms.words_id`。

- `restore-store` 在预演和落地时都会打印警告 `STORE_RESTORE_PARTIAL`，所以恢复
  出来的库明显是不完整的。
- 一旦库里有了 methodology 记录，`restore-store --replace` 会被
  `RESTORE_NEEDS_BUNDLE`（退出 5）拒绝：replace 只对旧模型写出的库安全。
- 恢复出来的、没有指示的已发布批次保持为历史：不会再有人被要求重新交付。
- 如果 `annotations/` 里的文件被手工改过，或里面有 expnote 没写过的文件（隐藏
  文件除外），下一次写会警告 `EXPORT_FAILED` / `DISCUSS_EXPORT_DIVERGED`，列出这些
  文件，并且整个导出一个字节也不写；用
  `expnote methodology export-store --apply --force` 修复，它先把每个文件复制到
  `journal/`，再覆盖或删除。

需要一份可 diff 的旧表按行日志时用它，不要把它当作唯一的备份。

## 3. execution decision —— `decision export` / `decision restore`

每次提交的写操作都会重写项目目录里的 `ops/decisions.jsonl`（decision 加事件日志，
确定性输出，字节没变就不写）。

```bash
expnote decision export --apply               # 通常自动进行；会打印 “no changes needed”
expnote decision restore --from ops/decisions.jsonl --apply
expnote decision restore --from ops/decisions.jsonl --apply --replace   # 库非空时
```

手工改过文件会让工具报 `EXPORT_DIVERGED` 并放着不动，直到
`decision export --force`。这样重建的库保留原有 id，所以 plan 和 evidence 里的链接
仍然有效。拆分项目把工程 decision 单独导出
（`ops/engineering-decisions.jsonl`，用 `--scope engineering` 选中）。

methodology 库**不**在这个文件里：Ruling、Decision、Question、Finding、Risk 存在
`annotations.sqlite` 里，走导出包。

## 4. run 工作区 —— `workspace pack` / `workspace unpack`

run 无法从 Markdown 重建；SQLite 工作区就是记录本身。

```bash
expnote workspace pack /backups/ppo-runs.tar.gz --workspace ppo-runs
expnote workspace unpack /backups/ppo-runs.tar.gz --workspace ppo-runs --apply
expnote workspace unpack /backups/ppo-runs.tar.gz --workspace ppo-runs \
  --workspace-dir /data/ppo-runs --no-obsidian --apply
```

- 归档里有 `expnote-pack.json`（格式、模式版本、工作区名、原始路径、创建时间）
  和 `state/` 下的状态目录。数据库以一致的快照（SQLite 在线备份）放入，因此
  `expnote web` 运行时也可以安全打包；`-wal`/`-shm` 文件、`*.pre-*.sqlite`
  迁移前备份和 `*.bak` 文件不会进入归档。状态目录里的符号链接、特殊文件或硬链接
  （任何有多个名字的文件，哪怕另一个名字在状态目录之外）会让打包中止，因为 `unpack`
  会拒绝这样的归档；读不了的子目录同样会中止，所以打包结果不会悄悄残缺。目标必须是
  文件名，不能是目录。
- `unpack` 必须给 `--workspace` 或 `--workspace-dir`，目标非空且没有 `--replace`
  时拒绝，并会重写本地路径配置。
- `--no-obsidian` 为纯 Web 工作区去掉 Obsidian 投影配置，不能与 `--obsidian-root`、
  `--notes-dir`、`--docs-dir`、`--index-path` 同时使用。
- 归档里缺少 `state/config.toml`、或没有 `expnote-pack.json` 的，在解压任何东西
  之前就被拒绝。
- 文档图表资源（`doc-assets/<doc_id>/`）在工作区目录里，因此随归档一起走。
- MOC 改名为合集之后第一次打开工作区，会在 `expnote.sqlite` 旁留下
  `expnote.pre-collection-<stamp>.sqlite`；`pack` 不会带上它（想保留回滚点，就让它
  留在工作区旁边，{doc}`collection-rename`）。

## 5. `adopt` 的备份

`methodology adopt` 在自己的事务开始之前先写一份备份，放在项目状态目录里：

```text
backups/adopt-<UTC>/
  annotations.sqlite
  decisions.sqlite
  revisions/
  events.jsonl
  manifest.json          每个文件的 sha256 与每张表的行数
```

因为它写在事务之前，它就是 adopt 开始时的状态。被拒绝的 adopt 不留备份；
失败的 adopt 会把两个库都回滚，并保留那一次尝试的备份。项目必须回到旧模型时，
这份副本加上 {doc}`upgrade-and-rollback` 里的库级回滚就是退路。

## 6. 不是备份的命令

下面这些命令写记录或改状态，不能恢复任何东西；前两个还会访问网络：

- `expnote sync wandb-status --apply` 把带 `metadata.wandb_url` 的 run 和 W&B 对比，
  把建议状态写回；每次改动追加一条 `run.update` 审计事件。
- `expnote import rlgarden <config.json> --workspace NAME --apply` 从 rl-garden 的
  resolved config 创建或更新一条 run。
- `expnote reindex` 重建派生的笔记索引；索引不是源状态，不值得备份。
- `_expnote/` 下的生成文件（`ROADMAP.md`、`CONSENSUS.md`、`DECISIONS.md`、
  `GLOSSARY.md`、`FEEDBACK.md`、`DIAGRAMS.md`）是库的导出。恢复它们什么都证明不了；
  恢复库，它们会重写。adopt 之后前四个保持 adopt 时的内容不再变化。

## 一套能扛过糟糕一周的例程

1. **每个项目一次：** `export-dir --set <vault 之外的路径> --apply`。
2. **每次关闭轮次后：** 不用做，关闭会写导出包。其他时候每天、或者在一次大的
   重构之前跑 `methodology export --apply`。
3. **每周：** `decision export`、`workspace pack`，并用你自己的同步或 Git 复制 vault。
4. **每月演练：** 用 `restore-export --apply` 把导出包恢复到一个临时项目，再导出一次
   比较字节。没恢复过的备份只是希望，不是备份。

```bash
mkdir -p /tmp/drill/project /tmp/drill/images
mkdir -p /tmp/drill-config /tmp/drill-data
export EXPNOTE_CONFIG_HOME=/tmp/drill-config
export EXPNOTE_DATA_HOME=/tmp/drill-data
expnote project init --project-dir /tmp/drill/project --vault-root /tmp/drill \
  --images-dir /tmp/drill/images --apply --json
expnote methodology restore-export /backups/example-methodology --apply --json
```

上面给演练设置了它自己的 `EXPNOTE_CONFIG_HOME` 和 `EXPNOTE_DATA_HOME`，
这样演练碰不到真实项目。项目与图片在同一个普通本地根目录（`/tmp/drill`，
用 `--vault-root` 传入）之下；不会创建也不需要任何 `.obsidian/`。（如果图片
文件夹改放在项目文件夹里，`--vault-root` 可以省略。）

## 按症状恢复

| 丢了什么 | 跑什么 |
| --- | --- |
| 一篇文档正文或一条批注被删了 | 把导出包恢复到临时库，`doc export` 那个版本，重新 publish |
| methodology 库整个没了 | `restore-export <bundle> --apply` 到空状态目录 |
| 只有旧模型的讨论数据坏了 | `restore-store --from <annotations 目录或 file.jsonl> --apply`，接受 `STORE_RESTORE_PARTIAL` |
| execution decision 丢了或被改了 | `decision restore --from ops/decisions.jsonl --apply` |
| run 工作区丢了 | `workspace unpack <archive> --workspace <name> --replace` |
| 一次错误的 `adopt` | 恢复 `backups/adopt-<UTC>/`，见 {doc}`upgrade-and-rollback` |
| vault 本身 | 你的同步客户端或 Git；expnote 不替你写 vault |
| 已脱离 vault 的项目（`project detach`）的文件 | `backup pull`；`backup push` 会带上它们，除非使用 `--no-assets` |

## 参见

- 库文件与路径：{doc}`../reference/storage-layout`。
- 迁移、备份与手工回滚：{doc}`upgrade-and-rollback`。
- 实际场景里的 `EXPORT_FAILED`、`CHECKSUM_MISMATCH`、`EXPORT_DIR_UNSET`：
  {doc}`troubleshooting`。
