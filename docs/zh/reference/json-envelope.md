(zh-reference-json-envelope)=

# JSON 信封

加了 `--json` 的命令在标准输出上只打印一个 JSON 对象，不打印其他内容；诊断信息走
标准错误。键按字母序输出，文本为 UTF-8（`ensure_ascii` 关闭），因此确定性命令两次
运行给出逐字节相同的输出。

(zh-cli-envelope-success)=

## 成功

```json
{
  "ok": true,
  "schemaVersion": 1,
  "command": "methodology decisions",
  "data": {},
  "warnings": [],
  "meta": {}
}
```

| 字段 | 类型 | 含义 |
|---|---|---|
| `ok` | 布尔 | 成功信封为 `true`，失败信封为 `false` |
| `schemaVersion` | 整数 | 信封格式版本；当前为 `1` |
| `command` | 字符串 | 实际调用的命令，含组名（`methodology …` 或 `discuss …`） |
| `data` | 对象 | 命令自身的负载 |
| `warnings` | 数组 | 非致命提示；警告从不改变退出码 |
| `meta` | 对象 | 分页（`nextCursor`）、项目、导出目录等上下文 |

一条警告是至少含 `code` 与 `message` 的对象，可以附加 `where`、`size`、`limit`、
`ok` 等上下文。

```json
{
  "ok": true,
  "schemaVersion": 1,
  "command": "methodology source refresh",
  "data": {"applied": true, "refreshed": []},
  "warnings": [{"code": "SOURCE.CHANGED", "message": "the target changed since it was cited"}],
  "meta": {"project": "<project>"}
}
```

(zh-cli-envelope-failure)=

## 失败

```json
{
  "ok": false,
  "schemaVersion": 1,
  "command": "methodology decision answer",
  "error": {
    "code": "USER_WORDS_REQUIRED",
    "message": "only the user answers a Decision; relay the user's words",
    "remediation": "pass --quote \"<用户原话>\" or --choice \"<dialog JSON>\"",
    "retryable": false,
    "details": {}
  },
  "warnings": []
}
```

失败信封用 `error` 取代 `data` 与 `meta`。只有 `ENV_WRITE_LOCKED`、`SQLITE_BUSY`
这类瞬时状况的 `retryable` 才是 `true`；`details` 携带机器可读的上下文
（`RETIRED_COMMAND` 为 `{retired, useInstead}`）。

进程退出码跟随 `error`；见 {doc}`错误与退出码 <errors-and-exit-codes>`。

(zh-cli-envelope-dry-run)=

## 试运行约定

每个会写入的研究命令在不加 `--apply` 时都是试运行。

| `--apply` | `data.applied` | 退出码 | 实际发生了什么 |
|---|---|---|---|
| 未给出 | `false` | `4` | 动作在库的内存副本上运行，没有写入任何内容 |
| 给出 | `true` | `0` | 改动已提交，并追加一行审计 |

退出码 `4` 的含义是「改动合法且待提交」，不是出错。并非所有试运行都以 `4` 退出：
预览发现无事可做的命令——例如所有正文都已保存时的 `doc write-revisions`——以 `0`
退出并给出 `applied: false`。所以脚本应当同时判断 `ok` 与 `data.applied`，而不是
只看退出码。

试运行仍可携带来自预览的警告（`discuss` 的试运行把它们放在 `warnings` 中，不会放进
`data` 里）。

(zh-cli-respond-yaml)=

## `respond` YAML

`expnote methodology respond FILE --apply --agent <model>` 应用一个 YAML 文件。
顶层键只能是：

`brief`、`round`、`replies`、`questions`、`relayed`、`rulings`、`decisions`、
`settle`、`ack`、`cursor`、`map`、`roadmap`、`glossary`、`records`、`links`、
`answers`、`deliver`。

其他任何键都是 `USAGE_BAD_OPTION`，并指出这个未知键。

### 条目（agent 的动作）

`records` 是列表；每一项只声明一种类别，可选 `key`（由字母、数字、`_` 和 `-`
组成的名字），后续项可以用 `@<name>` 引用它。

| 类别 | 字段 |
|---|---|
| `decision` | `title`、`question`、`options: [{label, text, description?}]`；可选 `recommend`、`depends_on`、`raised_in`、`supersedes`、`allow_single` |
| `question` | `text`；可选 `raised_in` |
| `finding` | `statement`、`grade`、`sources: [{kind, target, …}]`；可选 `supports`、`contradicts`、`raised_in` |
| `source` | `rec`、`kind`、`target`；可选 `planPart`、`version`、`anchor`、`title`、`citation`、`library`、`vaultRoot`、`note` |
| `no_consequence` | `id`、`reason` |
| `risk` | `statement`、`fallback`；可选 `depends_on` |
| `ruling` | 以下之一：`propose {set, title, text, reason?, supersedes?}`、`amend {id, text, reason}`、`retire {id, reason}` |
| `flag` | `id`、`reason`；可选 `source` |
| `default` | `id`、`option`、`method_ref`、`reasons` |

字段类型不对时是 `USAGE_BAD_OPTION`，并指出该字段。

### 链接

`links` 是列表，每项为 `[SRC, REL, DST]` 或 `{src, rel, dst, note?}`。
`rel` 为 `supports`、`contradicts`、`tests`、`produced`、`supersedes`、
`depends-on`、`raised-in` 之一。

### 回答（用户的动作）

`answers` 是列表；每一项只声明一种动作，至少给出 `option`、`reasons`、`text_id`、
`approve`/`reject`、`expected_text`、`expected_version` 中的一个，并且恰好给出
`quote` 或 `choice` 之一。

| 动作 | 字段 |
|---|---|
| `decision` | `decision`、`option`，可选 `reasons` |
| `ruling` | `ruling`、`text_id`，以及 `approve: true` 或 `reject: true` |
| `agreement` | `agreement`、`approve: true`、`expected_text` |
| `glossary` | `glossary`、`agree: true`、`expected_version` |

### 交付

`deliver` 是列表，每项为以下之一：

```yaml
deliver:
  - {batch: BAT-0001, doc: DOC-0002, version: 3, note: "…"}
  - {batch: BAT-0001, records: [FND-0004], note: "…"}
  - {batch: BAT-0007, ack: true, note: "read both comments"}
```

`ack: true` 确认一个只要求阅读的指示（`read`，或一个发布 request：任何交付类别都会
关闭 request，而 `ack` 是那只说明「已读」的一种）；它必须带 `note` 一句话，与
`records` 或 `doc` 同用会被拒绝。

### 轮次与游标

`round` 接受 `mode`、`note`、`close`，以及 `quote` 或 `choice`。`close: true` 却没有
用户原话时为 `USER_WORDS_REQUIRED`（采用新模式后退出码 `7`，之前为 `5`）。
`cursor: N` 与 `ack: upto` 一起使用。

### 退役的键

在已采用新模式的项目上，下列键只要出现就会被拒绝，返回 `USAGE_RETIRED_KEY`
（退出码 `2`，`details {retired, useInstead}`）——`rulings: []` 和 `rulings: null`
同样算作旧的命令面：

`rulings`、`decisions`、`relayed`、`settle`、`ack`、`map`、`roadmap`、`replies`、
`questions`、`round.basis`、`glossary.basis`。

(zh-cli-choice-json)=

## `--choice` 对话框 JSON

`--choice`（以及 `--choice-file`）携带终端对话框展示了什么、用户选了什么。

```json
{
  "question": "证据应当与哪种 warmup 比较？",
  "description": "对话框展示了两个选项；用户选了第二个。",
  "selected": [{"label": "线性 5k 步"}],
  "shown": [
    {"label": "恒定 1k 步", "act": "constant"},
    {"label": "线性 5k 步", "description": "五千步", "act": "linear"}
  ],
  "said_at": "2026-01-01T09:00:00+00:00"
}
```

| 键 | 必填 | 含义 |
|---|---|---|
| `question` | 是 | 对话框的问题，按展示原样 |
| `selected` | 是 | 一个选项或选项列表：标签，或 `{label, description?, act?}` |
| `description` | 否 | 对话框在问题旁边自带的说明文字 |
| `shown` | 建议给出 | 对话框展示过的全部选项，各自带上它代表的 `act` |
| `said_at` | 否 | 用户说话的时间 |

库会拿选择结果与展示内容核对：对话框没有展示过的选项，或者命令并不执行的动作，都是
`CHOICE_MISMATCH`（退出码 `7`）；`ruling approve` 的选项中没有逐字包含待批文本时为
`CHOICE_TEXT_MISMATCH`（退出码 `7`）。页面点击的结构相同，`selected` 是按钮名，
`shown` 是卡片上的条目。

(zh-cli-source-json)=

## `--source` JSON

`methodology finding add --source` 与 `source` 条目类别接受一个对象，含 `kind` 与
`target`，再加上该类别需要的键。`kind` 为：

| `kind` | `target` | 其他键 |
|---|---|---|
| `plan-material` | 计划或笔记编号；分析文档用 `<workspace>:<doc id>` | `planPart`（`plan`、`evidence`、`result`、`analysis`）——必需 |
| `document` | `DOC-` 编号 | `version`——被引用的版本 |
| `markdown` | 绝对的 `.md` 路径 | `anchor` |
| `zotero` | 8 位 Zotero 条目键 | `title`、`citation`（必需）、`library`（`""` 或 `group:<id>`） |
| `obsidian` | vault 相对路径 | `vaultRoot`、`anchor` |

任何类别都可选 `note`。

```yaml
source:
  - kind: plan-material
    target: PLAN-1
    planPart: result
    anchor: "§3"
  - kind: zotero
    target: ABCD1234
    title: "An item title"
    citation: "Author, Year"
    library: "group:12345"
```

非 Zotero 的目标由 expnote 自己读取标题与 sha256，所以给其他类别写 `title` 和
`citation` 会被拒绝（`SOURCE_OWNER`、`SOURCE_MISSING`、`SOURCE_UNREADABLE`）。
`zotero` 目标从不读取。
