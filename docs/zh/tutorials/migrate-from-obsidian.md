(zh-tutorial-migrate-from-obsidian)=

# 从 Obsidian 迁移

这篇教程面向你已有的 vault：手写的计划、证据页、结论、偏差表，也许还有一个旧的
discussion 文件夹。expnote 能读取这些材料，把它们带到当前 schema；如果你愿意，
还能把记录迁入方法论模型。vault 里 expnote 管理区块之外的文字不会被改写，你的
正文仍属于你。

**适合谁：** 已有 Obsidian vault 或 pre-adoption discussion 项目的用户。
**用时：** 跑完整个序列 5–10 分钟；审阅 profile note 的时间由你决定。

```{warning}
先在副本上跑一遍，或者信任备份这一步。`migrate backup` 会把迁移可能触及的所有
内容打成 `tar.gz`，并先对它做一次恢复测试，之后其他步骤才被允许写入。
```

## 第 0 步 —— 绑定 vault 文件夹

一个项目就是 vault 里的一个文件夹加一份 profile note。如果 expnote 还不认识这个
文件夹：

```bash
expnote project init --project-dir "<vault>/Research/<project>" \
  --id <id> --name "<project name>" --workspace <workspace> --apply
```

`--vault-root`、`--images-dir`、`--profile-note` 会按文件夹和 profile 推断默认值；
布局不同时显式传入。如果 profile note 已经存在，改用
`expnote project register --vault-root … --project-dir … --images-dir …
--profile-note …` 绑定它。两个命令不加 `--apply` 都只是 dry run；之后
`expnote project list` 会显示绑定结果。

## 第 1 步 —— 备份

```console
$ expnote migrate backup --project <id> --out ~/backups/<id>
backup dir  /home/you/backups/<id>
members     3 files (2960 bytes), 0 empty dirs
projection  (none)
outside     (none)
dry-run: nothing written. To apply:
  expnote migrate backup --project <id> --out /home/you/backups/<id> --apply
```

执行它。备份里是迁移可能触及的所有 vault 文件 —— 项目文件夹、旧版投影文件夹、
`.obsidian/`、模板文件夹，以及项目之外链接进这些笔记的 note —— 外加一份清单和一次
恢复测试，证明每个文件都能按相同哈希读回。验证迁移之前一直保留它；
{doc}`../guides/backup-and-restore` 说明各部分覆盖什么。

## 第 2 步 —— 写出 profile note

profile note 就是项目的配置：frontmatter 定义编号、文件夹、命名、metadata 规则和
决策编号前缀。expnote 只读它，从不改写它。

```bash
expnote migrate profile --project <id> --apply
```

继续之前先审阅它写出的 note。这是你的文件：把 id 正则、偏差表和文件夹名改成你实际
的工作方式。如果那里已有手改过的 profile，命令不加 `--replace` 会拒绝；先读它，
再决定。

不要为了省时间跳过这一步。后面的步骤会从 profile 读取常量，提前执行会失败：

```console
$ expnote migrate plan --project <id>
PROFILE_NOT_MIGRATION_READY: the profile note does not carry the legacy.* and forbidden.* constants the migration reads (is it still the generic scaffold?)
  try: expnote migrate profile --apply, then review the note
```

## 第 3 步 —— 规划机械步骤

```bash
expnote migrate plan --project <id>
```

`plan` 算出每一处机械改动，并写出审阅表。它不往 vault 写任何东西，所以可以反复运行。
读这份计划：哪些笔记会补上 frontmatter、哪些名字会改、哪些链接会重写、哪些笔记它
不会碰。

## 第 4 步 —— 一步一步执行

每个 `migrate apply` 不加 `--apply` 都是 dry run，每一步也都是幂等的。步骤既有编号
也有名字：

```bash
expnote migrate apply --step 1 --project <id>          # 预览
expnote migrate apply --step 1 --project <id> --apply  # 写入
```

| 步骤 | 名字 | 作用 |
|---|---|---|
| 1–2 | `schema`、`decisions` | frontmatter 升级到 schema 3，决策编号与链接 |
| 3–4 | `hub`、`view` | 项目 hub 及其索引视图 |
| 5–6 | `types`、`exec` | 笔记类型、执行计划及其阶段 |
| 7–8 | `runlinks`、`projection` | run 链接、旧版投影 |
| 9–10 | `rename`、`templates` | 文件名与笔记模板 |

`--step all` 一次跑完整个序列。`--no-quiet` 跳过文件编辑后的静默窗口；只有在你离开
编辑器时使用，因为它会假设没有别人在写。

## 第 5 步 —— 验证

```console
$ expnote migrate verify --project <id>
```

`verify` 打印机器可校验门槛的逐项通过/失败表。有些行在等你的判断（例如某个计划的
最终结论）；`--strict` 也把它们算作失败，因此一次干净的 `--strict` 运行意味着没有
任何事留待人决定。修好失败项，重跑该步，再验证一次。

`expnote check --project <id>` 是另一半：它读每一份笔记，用稳定的代码报告结构问题。
WARN 行是建议；FAIL 行表示某份笔记解析不了，或某个链接解析不到。

可选的清理会删掉迁移留下的旧版投影文件夹、预览文件和空的点目录：

```bash
expnote migrate cleanup --project <id> --apply
```

## 第 6 步 —— 迁移到 split 布局（可选）

vault 布局的项目把证据、结论和 ops 笔记放在计划旁边。**split 布局**把你自己写的
笔记留在 vault，把机械性材料移进项目自己的 research 目录。

```bash
expnote project migrate-layout <id>
```

dry run 会以 JSON 打印计划并以 `4` 退出：`moves`（源、目标、笔记 id、sha256）、
`rewrite`（链接会变的笔记）、`states`（每条笔记及其状态）、`conflicts`，以及
`planHash`。审阅之后，按这个确切的计划执行：

```bash
expnote project migrate-layout <id> --expect <planHash> --apply
```

`--expect` 让执行在你读过的预览与写入之间发生任何变化时以 `MIGRATION_CHANGED`
拒绝。`--manifest` 可提供一份 JSON，列出要保留的文件夹和重写链接用的 base URL。
如果移动被中断，`expnote project restore-layout <id> --apply` 会恢复已验证的备份。
之后 `expnote project storage <id>` 显示证据（`--ev`）和结论（`--res`）的位置，也能
把其中之一移回 vault。

## 第 7 步 —— 采纳方法论模型（可选）

早于方法论模型的项目保持原样就能继续用：旧的 discussion 记录和 `DQ-` 决策照旧可读写。
采纳是**用户**做的一次性、项目级切换，切到 Ruling、Decision、Question、Finding 和
Risk。先停掉 Web 服务。

```bash
expnote methodology adopt --project <id> \
  --quote "<你的原话：把这个项目切到方法论模型>" \
  --agent <your model>
```

dry run 列出 topic、将要归档的行，以及任何没有存储文本的文档版本。再读一遍，然后加
`--apply`。它会在项目状态目录下写一份备份（`backups/adopt-<UTC>/`），把旧记录归档为
只读，并停用旧的写命令。什么都不会被删除，第二次运行会以 `ALREADY_ADOPTED` 拒绝。

采纳之后，用一个 YAML 文件加入第一批改写后的记录。Ruling 载入时永远是 **proposed**
状态：只有你能让它生效。

```bash
expnote methodology load ./records.yaml --project <id> --agent <your model>      # 预览，退出码 4
expnote methodology load ./records.yaml --project <id> --agent <your model> --apply
```

同一个文件载入两次，第二次什么都不写；在已经有一次载入的库上换另一个文件会被拒绝
（`LOAD_ALREADY_DONE`），除非你显式加 `--allow-second-load`。文件格式见
{doc}`/guides/discussion-agent-guide`。

如果你的旧 discussion topic 在某个文件夹里而不是在库中，可以一次导入一个文件夹；
导入是无损的，并且以原子方式应用：

```bash
expnote methodology import ~/discussions/<topic-folder> --topic <existing topic id> --apply
```

## 回滚

- schema 3 之前：恢复第 1 步的 `tar.gz`。
- split 布局迁移之后：`expnote project restore-layout <id> --apply`。
- 采纳之后：`backups/adopt-<UTC>/` 里有两个库、修订文件和审计文件。恢复前先停掉服务
  和所有 expnote 进程。
- schema 迁移在推进时，会在库旁边保留 `.v12.bak` / `.v13.bak`。

{doc}`../guides/upgrade-and-rollback` 是权威流程，包括回退会丢失什么、会保留什么。
{doc}`../guides/troubleshooting` 按代码列出上面的报错及处理办法，
{doc}`../reference/storage-layout` 显示每个库和备份的位置。

## 进一步阅读

- {doc}`research` —— 这些材料现在要进入的循环。
- {doc}`../guides/backup-and-restore` —— 方法论库的导出包备份。
- {doc}`../reference/cli` —— 本文用到的每条命令和选项。
- {doc}`../concepts/state-machines` —— 迁移之后的计划与记录状态。
