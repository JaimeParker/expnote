(zh-tutorial-migrate-from-obsidian)=

# 从 Obsidian 迁移

这是一条**可选路径，只给已经有 Obsidian 笔记或旧版 expnote vault 的人**
（手写的计划、证据页、结论、偏差表，也许还有一个旧的 discussion 文件夹）。
全新项目不需要走它：请从标准的 Research 教程（{doc}`research`）开始，它在
任何普通本地文件夹上就能工作，不需要 Obsidian 应用，也不需要 `.obsidian/`
文件夹。

这里常有三种不同的工作容易混为一谈，本页把它们分开：

- **原样使用已有的 Obsidian 笔记** —— 如果你的笔记已经符合当前 schema，把那个
  普通本地 Markdown 文件夹当作项目绑定即可（第 0 步）。`--vault-root` 标出的
  文件夹可以顺带是 Obsidian vault，但不一定是。
- **旧版 expnote schema 迁移（`expnote migrate`）** —— 第 1–5 步的机械流水线，
  是给旧版 expnote 已管理材料走的旧版兼容路径，把它们带到当前 schema。
- **导入已有的 discussion 文件夹（`methodology import`）** —— 第 7 步，给还
  躺在文件夹里、没进库的旧 discussion topic。它不依赖 Obsidian。

你自己写的正文，在 expnote 管理区块之外不会被改写，仍属于你。

**适合谁：** 已有 Obsidian vault、旧版 expnote 项目或 pre-adoption discussion
项目的用户。全新项目请改用 {doc}`research`。
**用时：** 跑完整个序列 5–10 分钟；审阅 profile note 的时间由你决定。

```{warning}
先在副本上跑一遍，或者信任备份这一步。`migrate backup` 会把迁移可能触及的所有
内容打成 `tar.gz`，并对它做一次恢复测试。机械式的 `expnote migrate` 流水线是给
匹配的 expnote 材料走的旧版兼容路径，而“要有已测试备份”这道门是专门由
`migrate apply` 强制执行的（没有已测试备份就报 `MIGRATION_NO_BACKUP`）——
但仍然要先备份，再让任何步骤写入。
```

## 第 0 步 —— 绑定 vault 文件夹

一个项目就是研究根目录里的一个文件夹加一份 profile note。这里
`--vault-root` 指的是普通本地 Markdown 根目录，它可以顺带是 Obsidian vault。
如果 expnote 还不认识这个文件夹：

```bash
expnote project init --project-dir "<vault>/Research/<project>" \
  --id <id> --name "<project name>" --workspace <workspace> --apply
```

`project init` 默认只是预览，要写入必须加 `--apply`。它可以复用项目文件夹里
现有的有效 profile note（或用 `--profile-note` 显式传入的）。`--images-dir`
在有 profile 时从 profile 推断；推断不出来时，`--images-dir` 是必填项。当项目
文件夹与图片文件夹是共享普通本地根目录下的兄弟目录时，传
`--vault-root <root>`，例如
`--vault-root <root> --project-dir <root>/project --images-dir <root>/images`。
`--profile-note` 也会按文件夹和 profile 给默认值；布局不同时显式传入。

如果 profile note 已经存在、想原样绑定它，改用
`expnote project register --vault-root … --project-dir … --images-dir …
--profile-note …`。`project register` 拿现有 profile 直接写注册信息——它
**没有 `--apply` 选项**（也没有 dry run）。之后 `expnote project list` 会显示
绑定结果。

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

执行它。备份里是迁移可能触及的所有文件 —— 项目文件夹、旧版投影文件夹、
`.obsidian/`（如果存在）、模板文件夹，以及项目之外链接进这些笔记的 note ——
外加一份清单和一次恢复测试，证明每个文件都能按相同哈希读回。验证迁移之前一直
保留它；{doc}`../guides/backup-and-restore` 说明各部分覆盖什么。

## 第 2 步 —— 写出 profile note

profile note 就是项目的配置：frontmatter 定义编号、文件夹、命名、metadata 规则和
决策编号前缀。`migrate profile` 写出的是内置 profile note，并被钉死在该内置
profile 的项目 ID 上（当前构建里是 `mockid`）：用别的 id 注册项目时它会以
`PROFILE_ID_MISMATCH` 拒绝。它会替换脚手架生成的通用 profile；只有加
`--replace` 时才会替换已经手改过的 profile。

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

如果你的旧 discussion topic 在某个文件夹里而不是在库中，可以一次导入一个文件夹。
先预览——不加 `--apply` 时导入只是 dry run 计划（退出码 4），什么都不写——
再给同一条命令加 `--apply` 执行；执行是无损且原子化的。`--topic` 设置目标
topic ID：不存在就新建，已存在就导入到那个 topic（省略时用源文件夹名）。每份
文档文件必须命名为 `NN_slug.md`（或 `NN-M_slug.md`），或者有一条完整的
`--map` 条目（`seq`、`kind`、`round`）覆盖它。文件夹如果已经直接位于
discussions root 之下、且文件夹名就是 topic id，会就地采纳；来自别处的文件夹
会被拷进 discussions root 下的对应 topic。导入只处理普通 Markdown 文件夹，
不依赖 Obsidian：

```bash
expnote methodology import ~/discussions/<topic-folder> --topic <topic id>
expnote methodology import ~/discussions/<topic-folder> --topic <topic id> --apply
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
