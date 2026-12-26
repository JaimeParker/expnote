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
目标被软删除或恢复时同理：指向它的链接在同一个事务里跟着变化。软删除的文档
不再作为反向链接的来源。目标被**改名**时，链接不会被丢下：见下一节。

带工作区前缀的链接（`[[w2:abcd1234]]`），或指向 plan、decision 等研究记录的链接，
在 `doc_links` 里**存储**时仍是 `missing`（研究记录没有工作区的 `target_kind`），
但读取时由渲染页面的同一个解析器给出答案：链接卡片、`GET /api/docs/<doc_id>`、
编辑器的响应和 `expnote doc links` 只要页面把它显示成链接，就显示为 `ok`
（`target_kind` 如 `plan`、`decision`，并带页面的 `href`）；研究层的跨库搜索
（`expnote links`、`expnote backlinks`）也按同样方式归档。这不需要重建：此前写入的行
在下一次读取时就会得到答案。指向当前所看工作区的 `[[ws:id]]` 在页面上同样会渲染成链接。
只有恰好一个已登记的研究项目链接了该工作区时才会用到研究项目；没有（或有多个）时，
这类链接保持 `missing`。

## 改名后链接继续有效

重命名链接可能指向的东西时，expnote 会改写原来解析到它的链接，做法与 Obsidian 重命名
笔记一致。只有目标文本会变：`#章节`、`|标签`（表格单元格里的 `\|`）、嵌入的 `!` 以及
正文里的其他每个字节都保持原样。

| 你做的操作 | 改变的内容 | 跟着变的链接 |
| --- | --- | --- |
| `expnote run rename OLD NEW` | 运行 id | 在用文档里的 `[[OLD]]`、`[[OLD#章节\|标签]]`、`![[OLD]]` 变为 `[[NEW...]]` |
| `expnote doc update ID --title NEW`，或在 Web UI 里保存新标题 | 文档标题 | 按旧标题写的链接变为 `[[NEW]]`；按 id 写的链接不动 |
| `expnote plan adopt`（研究项目） | 草稿的文件名 | 库内笔记里的链接随之改写（此前已有）；关联工作区的文档只做报告，见下 |

规则：

- 只改写**确实解析到该对象**的链接。文本相同但有歧义（两篇文档标题相同）、指向别种
  对象、或写在代码段/围栏里的链接保持不变。只改大小写的标题（`Beta` 改成 `beta`）
  不会改写任何东西，因为旧文本仍能解析。
- 新文本本身必须恰好解析到该对象。如果新标题已被另一篇文档使用，或含保留字符
  （`# ^ [ ] |`），就不使用它：链接改用文档的 id（`[[two-arms]]`）。新文本仍然不能唯一
  的链接保持原样，并列在 `unresolved` 里。
- 同一条命令正在写的文档，不在它作者的头上改写：`doc update` 同时传新正文和标题时，
  正文就是传入的内容。软删除的文档保持原样。
- 改写与改名在同一个事务里完成，所以链接、`doc_links` 表、反向链接和跨库搜索索引
  （`expnote links`、`expnote backlinks`，在下一次读取时根据变化后的文件重建）事后一致。
  被改写的文档会得到新的 `updated_at`、`events.jsonl` 里一条 `doc.update` 事件（带
  `link_rewrite`，写明原因、旧名称、新名称和链接数），在 Web UI 里如果该文档已有批注，
  还会在批注历史里记一个新版本。

结果里带 `link_updates`（`--json`；文本模式打印一行摘要，如 `Updated 3 links in 2
documents.`）：

```json
{"cause": "run.rename", "from": "run-old", "to": "run-new", "enabled": true,
 "links": 3, "documents": 2,
 "details": [{"doc_id": "src", "title": "Source", "line": 4,
              "from": "[[run-old#Part|x]]", "to": "[[run-new#Part|x]]"}],
 "unresolved": [], "outside": []}
```

- `run rename --dry-run` 只列出会做的改写，不写入任何东西。
- `--no-update-links`（`run rename` 和 `doc update` 上；`PATCH /api/docs/<id>` 与
  `PUT .../body` 的 JSON 里是 `"updateLinks": false`）只改名、不改写；结果里 `"enabled": false`，
  并带 `left`（现在指向空处的链接数），命令也会给出警告。
- Web UI 在修改了标题的保存之后，会在 *Edit* 旁显示 `已更新 M 篇文档中的 N 条链接。`

**工作区之外的笔记和文档**不会在这里被改写。库里的笔记只由研究项目自己的写入层写入，
另一个存储里的文档由它自己的命令写入，所以这些链接只在 `outside`（以及一条警告）里
报告：每条写明笔记或文档和链接，读自项目跨库搜索索引最后一次构建的内容（先运行
`expnote links` 可得到最新列表；没有链接该工作区的项目则没有）。请自行修改它们。
对 `plan adopt`，报告在结果的 `workspaceLinks` 和警告 `ADOPT_WORKSPACE_LINKS` 里；
`plan adopt --no-update-links` 同样不改写其他笔记的链接，只把数量记为 `linksLeft`。

其他改动不影响链接的解析结果，所以不会改写任何东西：文档、基准、集合的 id 不能修改，
基准、集合、主题的标题也不是链接名。

## 嵌入与裸 ID

- 单独一行的 `![[目标]]` 会把目标的正文放进带标记的块里，并带回到来源的链接：可以是
  同一工作区的另一篇文档，在有研究项目时也可以是研究文档或笔记。`![[目标#章节]]`
  只嵌入该章节。嵌入只有一层（被嵌入的正文里再出现的嵌入只是普通链接），超过大小上限时
  截断并给出 *Continue reading* 链接；目标缺失、有歧义、不是文本（运行、基准、集合）
  或没有该章节时，退回普通链接。句子中间的 `![[目标]]` 就是普通链接。
- 运行链接与其他目标一样渲染（`wl typed run`，带 `data-ref` 和 `data-status`），并保留
  `data-run-link`。
- **裸记录 ID**，如 `DSN-0033`、`RSK-0002`、`PLAN-001`、`DOC-0007`，只要恰好指向一条在用
  记录，写不写 `[[ ]]` 都是链接。代码、已有链接、URL 和数学公式里的不处理，未知或有歧义的
  ID 保持文本。`expnote links` 与 `expnote backlinks` 会列出笔记、研究文档和工作区文档中的
  这类提及（类型 `bare`），所以页面上的链接与反向链接一致。

## 图片说明（caption）

单独一行的图片可以带说明，显示在图片下方，不算正文。有这几种写法：

| 写法 | 说明文字 |
| --- | --- |
| `![[loss.png\|前 100 次更新的 loss]]` | 竖线后的文字 |
| `![[loss.png\|前 100 次更新的 loss\|600]]` | 同上，并把图片宽度设为 600 像素 |
| `![前 100 次更新的 loss](loss.png)` | 方括号里的文字 |
| 图片，**紧接着的下一行**写文字 | 这段文字，是否用 *斜体* 都可以 |

在表格之外，竖线直接写 `|`。说明里可以有加粗、链接和公式。空一行表示图片结束，之后的
文字是正文。只写数字（`![[loss.png|600]]`）只表示宽度；方括号里只是文件名或默认文字
（`image.png`、`image`）时不算说明。一段里有多张图片时，各自取自己下方的文字。`![[...]]`
图片用于研究文档；工作区文档用 `![...](assets/loss.png)` 显示自己的附件。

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
