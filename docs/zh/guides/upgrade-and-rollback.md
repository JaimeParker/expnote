# 升级与回滚

methodology 库（`annotations.sqlite`）带一个模式版本。当前代码读写 **v14**；
更早的版本写 v12 和 v13。迁移是自动且增量的；回到旧代码则需要手工操作，并且有
真实的丢失窗口。本页同时讲这两件事，以及 adopt（`methodology adopt`）与它们的
关系。

## 各版本是什么

| 版本 | 增加了什么 |
| --- | --- |
| v12 | 旧的“研究讨论”模型：topic、轮次、批注、批次、brief |
| v13 | methodology 记录、链接、用户的话、批次、文档正文、归档表、约束触发器 |
| v14 | `plan_links`、`plan_exemptions`（从相邻的 decision 库播种）、重建四个投影触发器 |

步骤是刻意做成增量的：旧代码仍能读新库，但旧代码对 adopt 已归档行的写会被拒绝
（`ARCHIVED`），而不是抛一个原始的 SQLite 错误。

## 迁移是自动的

第一条为写而打开库、或调用 `prepare_store` 的命令会在项目写锁下就地迁移。实际上
包括：

- 每个 `methodology`（以及 `discuss`）命令，读命令也算，`check` 除外；
- Research Web UI 的 `GET …/discussions/docs/{id}` 以及 draft/publish 的 `POST`，
  还有任何页面写操作。

一次迁移会写：

- 库本身；
- 旁边的 `annotations.sqlite.v12.bak` 和/或 `annotations.sqlite.v13.bak`，每步一份，
  用 SQLite 备份 API，**如果该版本已有备份就不覆盖**；
- 每步一条 `STORE_MIGRATED` 警告，所以一个 v12 库被打开一次会打印两条；
- `events.jsonl` 里一行审计（`discuss migrate`）；
- 更新 `<discussion root>/_expnote/annotations/`。

它从不写 decision 库，也从不写 vault。迁移不会把 decision 库的 `workflow` 表搬到
别处；它只读它。

### 只预演、不迁移的命令

下面这些命令按库现在的样子读，在内存里完成工作，所以在还没决定升级的库上是安全的：

```bash
expnote check
expnote methodology check
expnote plan list
expnote doctor
```

methodology 页面的读接口（`GET …/methodology`、`…/methodology/records`、
`…/methodology/trace`、`…/methodology/map`）也在内存里预演，而不迁移。
页面写操作会迁移。

### `plan_exemptions`

v13 → v14 这一步把豁免集合冻结下来：相邻 decision 库 `workflow` 表里的每个 id 变成
一行 `plan_exemptions`，plan 批准和关闭查的就是这个集合。在里面的 plan 保留
methodology 之前的 workflow，用 `plan link` / `plan request` 会被 `PLAN_EXEMPT`
拒绝。

如果 decision 库里没有可豁免的 workflow id，迁移会警告 `LOOP.EXEMPTION_EMPTY`
—— 只警告一次，不会每条命令都重复。它意味着没有 plan 被豁免，对新项目是正常的，
在老项目上值得看一眼。

在库被搬到 v14 之前，plan 批准和关闭直接读 decision 库的 `workflow` 作为豁免集合，
什么都不写。

### 按顺序升级一个真实项目

```bash
# 1. 停掉 Web 服务器和这个项目上所有 expnote 进程
expnote methodology status --project example --json      # 退出 0；预期出现 STORE_MIGRATED
# 2. 读信封：schema_version 是 14，plan_exemptions 是你预期的数量
expnote check --project example --json
expnote methodology check --project example --json
# 3. 重新启动服务器
expnote web
```

`status` 给出 adopt 详情和计数；同一个信封里的 `schema_version` 与
`plan_exemptions` 用来确认迁移落地了。

文档版本缺少已存正文的库会警告 `STORE_MIGRATION_INCOMPLETE`；
`methodology doc write-revisions --apply` 写出缺失的 `revisions/<sha>.md`。
`check` 把同样的版本报成 FAIL `DOC.TEXT_MISSING`，而 adopt 会因此停下并报
`DOC_TEXTS_MISSING`（退出 5），直到写出这些正文。

## adopt 是另一个开关

迁移改模式，`methodology adopt` 改**模型**：把旧 ruling、`DQ-` decision、topic map、
roadmap 和 main decision 归档成只读。

```bash
expnote methodology adopt --quote "adopt this project into the new model" --apply
expnote methodology status --json
```

- 这是用户的操作；没有用户的话就是 `USER_WORDS_REQUIRED`（退出 7）。
- 它先写备份（`backups/adopt-<UTC>/`，见 {doc}`backup-and-restore`），然后跨两个库
  执行一个事务。
- 再跑一次是 `ALREADY_ADOPTED`（退出 5），什么都不写；错误里带第一次运行的计数。
- 有文档版本没有已存正文时会停下：`DOC_TEXTS_MISSING`；先跑
  `methodology doc write-revisions --apply`。
- adopt 之后，旧的写命令返回 `RETIRED_COMMAND`（退出 2，带 `useInstead`），旧的
  `respond` 键是 `USAGE_RETIRED_KEY`（2），旧页面接口返回 `RETIRED_ENDPOINT`（422），
  `restore-store --replace` 是 `RESTORE_NEEDS_BUNDLE`（5）。
- 生成的 `ROADMAP.md`、`CONSENSUS.md`、`DECISIONS.md` 和 `main-decisions.jsonl`
  保持 adopt 时的内容；新记录改为进导出包。

### adopt 之后装载记录

`methodology load FILE.yaml` 从一个文件批量建记录：Ruling（永远是提案）、带 standing
的已决定 Decision、Question、Risk、约定、术语和链接。

```bash
expnote methodology load recut.yaml --agent model-name --json     # 预演，退出 4
expnote methodology load recut.yaml --agent model-name --apply
```

- adopt 之前是 `NOT_ADOPTED`（退出 5）：`supersedes`、`replaces`、`basis` 和
  `words.migrated` 指向归档行。
- 同一个文件再跑一次是无操作，返回同样的 id，`created` 全为 0；在一个已经装载过的库
  上换另一个文件是 `LOAD_ALREADY_DONE`（5），除非加 `--allow-second-load`。
- 整个文件在写第一行之前就校验完；一项不合格就什么都不写。
- 中断的双库提交读不到自己的 decision 库时，会留下 `RECOVERY_UNPROVEN`（5）：
  从 `adopt` 的备份恢复 decision 库，然后再打开项目。

## 回滚到旧代码

没有 restore-backup 命令。流程是手工的，而且必须严格照做：

```bash
# 1. 停掉：Web 服务器，以及这个项目上还在跑的所有 expnote 命令
# 2. 把当前库连同 sidecar 挪开
mv <state-dir>/annotations.sqlite      <state-dir>/annotations.sqlite.v14-aside
mv <state-dir>/annotations.sqlite-wal  <state-dir>/annotations.sqlite.v14-aside-wal
mv <state-dir>/annotations.sqlite-shm  <state-dir>/annotations.sqlite.v14-aside-shm
# 3. 放回上一步的备份（.v13.bak 撤销 v13 到 v14，
#    .v12.bak 撤销第一步，只有要回到 v12 时才需要）
cp <state-dir>/annotations.sqlite.v13.bak <state-dir>/annotations.sqlite
# 4. 用旧代码重新同步 JSONL 导出
expnote discuss export-store --apply --force
```

第 4 步为什么重要：磁盘上的导出是新代码写的，要和恢复出来的库重新一致。写单个
`annotations.jsonl` 的代码会创建该文件，`annotations/` 目录保持原样。再次运行新
代码时，未改过的单文件会被删除；若目录和库不一致，会报
`DISCUSS_EXPORT_DIVERGED`：删掉目录，或运行 `export-store --apply --force`。

**会丢什么。** 备份之后写的一切：页面操作、methodology 记录、plan 链接、review
mark，以及备份之后发布的文档版本。decision 库、vault 和 `events.jsonl` 保留新代码
的改动，所以回滚后的项目可能出现某些 plan decision 指向已经不存在的 methodology
链接。

**文档版本。** 在文档正文改制之后发布的版本，正文只存在 SQLite（`doc_texts`）里。
旧代码从 `revisions/<sha>.md` 读版本，所以要在**回滚之前**跑：

```bash
expnote methodology doc write-revisions --apply
```

否则旧代码读不到这些版本；之后再用新代码跑这条命令能补上，但回滚窗口里会显示
缺失正文。

### 回滚检查清单

1. 先用新代码取一份新的导出包（`methodology export --apply`）—— `.vN.bak` 比你
   上一轮的工作旧，导出包不旧。
2. `doc write-revisions --apply`。
3. 停掉所有进程，包括 Web 服务器。
4. 挪开库和它的 `-wal`/`-shm`，恢复你需要的 `.bak`。
5. 用旧代码跑 `discuss export-store --apply --force`。
6. `expnote check` 和 `expnote methodology status`：旧库第一次被写打开时会再次出现
   `STORE_MIGRATED`，这是预期行为。
7. 告诉用户丢了什么，以及如果做过 adopt，`.bak` 单独不够：adopt 在**两个**库里都
   归档了行，完整退回还需要 `backups/adopt-<UTC>/`。

## 参见

- 每种备份携带什么：{doc}`backup-and-restore`。
- 实际场景里的 `STORE_MIGRATED`、`ALREADY_ADOPTED`、`LOAD_ALREADY_DONE`：
  {doc}`troubleshooting`。
- adopt 的命令面：{doc}`agent-protocol`。
- run 登记库自己的一次性迁移（MOC 改名为合集）：{doc}`collection-rename`。
