# 升级说明：文档链接与反向链接

分析文档现在可以用 `[[...]]` 链接指向同一工作区里的其他内容，每篇文档也会显示
**哪些文档链接到了它**。这些链接存放在工作区自己的 SQLite 文件
`expnote.sqlite` 里，因此不需要研究项目、vault 或 Markdown 投影。本页说明：能写什么、
数据库存什么、已有工作区第一次打开时会发生什么（schema 7 变为 8），以及怎样查询。

## 能写什么

在文档正文里（`doc add --body`、`doc update --body`、Web UI 编辑器）：

| 你写 | 指向 |
| --- | --- |
| `[[doc_id]]` | 按 id 指向一篇文档 |
| `[[文档标题]]`、`[[Document title]]` | 标题与之相同的那一篇在用文档（不区分大小写） |
| `[[run_id]]` | 一条 run |
| `[[benchmark_id]]` | 一个 benchmark |
| `[[collection_id]]` | 一个合集 |
| `[[target#章节]]`、`[[target\|标签]]`、`[[target#章节\|标签]]` | 同一个目标，并保留章节与标签 |

代码行内与围栏代码块里的链接只是文字，不算链接；`![[figure.png]]` 这类附件也不算。
在 Markdown 表格里，竖线要写成 `\|`。

先按 id 匹配，没有 id 匹配时才按标题匹配。每条链接存成四种结果之一：

| `resolution` | 含义 | 在 Web UI 里显示为 |
| --- | --- | --- |
| `ok` | 在用 doc、run、benchmark 或 collection 的 id | 链接 |
| `title` | 没有 id 匹配，且恰有一篇在用文档标题相同 | 链接 |
| `ambiguous` | 多篇在用文档标题相同，或同一个 id 属于多种对象 | 不是链接：一个带标记的词，提示候选数量；expnote 从不替你挑一个 |
| `missing` | 本工作区里没有 | 纯文本 |

链接**可以先写后建**：在目标文档存在之前写下 `[[后续工作]]`，文档创建后它会自动解析。
目标被改名、软删除或恢复时同理：指向它的链接在同一个事务里跟着变化。软删除的文档
不再作为反向链接的来源。

带工作区前缀的链接（`[[w2:abcd1234]]`），或指向 plan、decision 等研究记录的链接，
不会作为工作区链接存储：在这里它保持 `missing`，由研究层在读取或搜索
（`expnote search`、`expnote links`）时解析。指向当前所看工作区的 `[[ws:id]]` 在页面上
同样会渲染成链接。

## 在哪里看到

- **Web UI**（`/`，有没有研究项目都行）：文档页会渲染上述链接，并在 *关联运行记录* 下方
  给出 **链接** 卡片，列出文档内的链接和 *被引用*（反向链接），并标出行号。
  `GET /api/docs/<doc_id>` 以 `links` 与 `backlinks` 返回同样的数据，
  `PATCH /api/docs/<doc_id>` 的响应也一样。
- **命令行**：`expnote doc links DOC_ID [--workspace WS] [--json]` 直接从 `expnote.sqlite`
  打印这两份列表。
- **搜索**：研究层的跨库搜索索引直接从 `doc_links` 取工作区文档的链接，所以
  `expnote links` 与 `expnote backlinks` 和页面一致。

## 已有工作区会发生什么

数据库在**任何**命令或 web 服务第一次打开 schema 7 工作区时自行迁移，包括
`run list`、`expnote web` 这类只读命令。依次发生：

1. 在改动任何内容之前，先用 SQLite 备份接口把数据库复制到 `expnote.sqlite` **旁边**，
   命名为 `expnote.pre-v8-<UTC yyyymmddTHHMMSSZ>.sqlite`（先以临时名写好再移入位，
   所以存在的备份一定是完整的）。每次迁移只做一次，也绝不覆盖已有文件。
2. 一个事务里新增表 `doc_links`、三个索引和视图 `v_active_doc_links`，用所有在用文档
   回填，并把 `meta.schema_version` 设为 8。已有内容既不修改也不删除；这一步失败时
   不留下任何痕迹。
3. 向工作区的 `events.jsonl` 追加一条审计事件 `schema.migrate`
   （`from: 7`，`to: 8`，`backup: <路径>`）。

再次打开 schema 8 的工作区什么也不改：没有第二份备份，也没有第二条事件。全新工作区
直接建在 schema 8，没有备份也没有事件。schema 6 的工作区一次打开会走完两步，只有一份
`expnote.pre-collection-<UTC>.sqlite` 备份（{doc}`collection-rename`）。

文件不可写时，读取依然可用：文档的链接直接从正文即时解析，直到一次可写的打开把它升级。

**研究层的只读读取从不升级。** `expnote project brief`、`search`、`read`、`links`
等读取路径以只读方式打开所有链接的工作区，对 schema 7 文件一个字节都不改
（不备份、不写事件、不写入）；这时文档从正文读取，而不是从 `doc_links`。
要升级它，用任意普通命令（例如 `expnote run list`）打开一次那个工作区即可。

## 不要用旧版 expnote 打开已迁移的工作区

本版之前的代码遇到 schema 8 的数据库会拒绝，并提示 *"has schema version 8, newer than
the 7 this expnote understands. Upgrade expnote."*，什么也不做。这个拒绝是有意的：
它防止旧版本写入文档却不维护它们的链接。新代码对它不认识的更高 schema 同样拒绝
（schema 9 的文件连研究层的只读读取也会被拒绝）。如果必须退回：

1. 停止 `expnote web` 和所有其他访问该工作区的 expnote 进程；
2. 把 `expnote.sqlite`（及其 `-wal`、`-shm`）移到一边；
3. 把 `expnote.pre-v8-<时间戳>.sqlite` 复制成 `expnote.sqlite`；
4. 启动旧版本。

迁移之后写入的内容会随这份复制一起丢失；`events.jsonl` 保留审计记录。之后本版本再次
打开时会重新迁移（并生成新的备份）。

## 查询链接

这些表就是普通的 SQLite，可以直接提自己的问题（以只读方式打开文件）：

```sql
-- 所有无法跳转的链接
SELECT s.id, s.title, l.raw, l.resolution
FROM v_active_doc_links l JOIN docs s ON s.id = l.src_doc_id
WHERE l.resolution IN ('missing', 'ambiguous')
ORDER BY s.id, l.line_no, l.position;

-- 谁链接到某篇文档（它的反向链接）
SELECT s.id, s.title, l.line_no, l.raw
FROM v_active_doc_links l JOIN docs s ON s.id = l.src_doc_id
WHERE l.target_kind = 'doc' AND l.target_id = 'two-arms' AND s.id != 'two-arms';

-- 引用了某条 run 的文档
SELECT DISTINCT src_doc_id FROM v_active_doc_links
WHERE target_kind = 'run' AND target_id = 'wandb123';
```

`doc_links` 每条链接一行：`src_doc_id`（包含它的文档）、`raw`（方括号之间的文字）、
`target_raw`、`section`、`label`、`line_no` 与 `position`（阅读顺序）、`target_kind`
（`doc`、`run`、`benchmark` 或 `collection`；未解析时为空）、`target_id` 和
`resolution`。`v_active_doc_links` 是去掉已软删除文档的链接后的同一张表。

这张表由 expnote 自己的写操作维护（`doc add`、`doc update`、`doc delete`、`run add`、
`run delete`、`run rename`、`collection add` / `delete`、`benchmark add` / `delete`，
以及 Web UI 的编辑）。用原始 SQL 改动的行不会被跟踪；下一次对该文档执行 `doc update`
会重建它的链接。

## 另见

- 模型：{doc}`../concepts/run-registry`。
- 全部参数：{doc}`../reference/cli`。
- 存储与审计文件：{doc}`../reference/storage-layout`。
- 上一次一次性迁移（合集改名）：{doc}`collection-rename`。
- run 工作区的备份：{doc}`backup-and-restore`。
