# 故障排查

四条命令能告诉你哪里出错，各自读一层。按这个顺序跑；前两条从不写。

| 命令 | 层次 | 会写 | 看什么 |
| --- | --- | --- | --- |
| `expnote validate` | run 登记表工作区 | 不会 | 计数、长期 `running` 的 run、缺必需 metadata、投影冲突 |
| `expnote check` | 研究笔记（vault 或项目目录） | 不会 | `FAIL` / `WARN` / `INFO` 的 finding 及代码 |
| `expnote methodology check` | methodology 库 | 只有 `--apply` 会 | 结构、来源和循环检查；有 FAIL 时退出 1 |
| `expnote doctor` | 环境与卫生 | 只有 `--apply` 会 | `OK` / `INFO` / `WARN` / `FAIL` 标记及 remediation |

## 先读信封

几乎每个拒绝都已经告诉你该怎么做。加 `--json` 时 error 对象带 `code`、`message`、
`remediation` 和 `details`：

```bash
expnote methodology plan link PLAN-001 --tests DSN-0001 --agent model-name --json
```

不加 `--json` 时打印同样的文字。可操作的细节通常在 `details` 里：堵住关闭的
Finding、adopt 将要归档的表、过期页面正在看的记录。

退出码能缩小范围：

| 退出 | 这样理解 | 先查什么 |
| --- | --- | --- |
| 2 | 用法错误，或规则拒绝了这次请求 | 你敲的参数；`--help` |
| 3 | 未找到 | id，以及项目是不是你以为的那个 |
| 4 | 预演，什么都没写 | 预演出现这个是对的——加 `--apply` |
| 5 | gate、过期的库、已归档行、冲突 | remediation 那一行点名了命令 |
| 6 | 环境问题 | `expnote doctor`、vault 路径、已安装的 extra |
| 7 | 缺用户原话或原话不匹配 | 你在转述只有用户能做的操作 |

## `expnote validate`

run 登记表自己的检查。`ok: false` 意味着有长期 `running` 的 run
（`--stale-running-days`，默认 2，`0` 关闭）、有 run 缺必需 metadata
（topic 用 `expnote topic set-schema` 声明），或者有投影冲突。

```bash
expnote validate --workspace ppo-runs --json
expnote validate --workspace ppo-runs --stale-running-days 7 --json
```

长期 `running` 不是工具能自己修的错误：`status` 是手工维护的。知道结果之后就更新它：

```bash
expnote run update t2p-trpo-s1 --workspace ppo-runs --status finished \
  --result "Synthetic final mean return" --json
```

缺 metadata 是声明问题，不是值丢了：topic 声明必需的键，`run add` 或
`run update --meta` 提供它们。

## `expnote check`

对研究笔记做内容检查：frontmatter、链接、生命周期 gate、工作区引用，以及在有
methodology 记录的项目上的 `METHOD.*` 和 `LOOP.*` 代码。它把库当作只读快照，
并且除非加 `--no-refresh`，会刷新笔记索引。

```bash
expnote check --project example --json
expnote check --project example --level FAIL --code LOOP.NO_FINDING --json
expnote check --project example --plan PLAN-001 --json
expnote check --project example --compat vault-py --json   # 隐藏新代码
```

退出 1 意味着至少有一个 `FAIL`。只有警告时退出 0。要读很多 finding 时用 `--fields`
缩减打印的键。

`DEC.NOT_CONFIRMED` 是一种 `FAIL` finding，不是命令错误：某个 plan 引用了未确认的
decision。在 Decisions 页确认它，或按用户的话记录这次确认。

## `expnote methodology check`

methodology 库的结构与来源检查：Finding 没有来源（`METHOD.FINDING_NO_SOURCE`）、
文档版本没有已存正文（`DOC.TEXT_MISSING`）、plan 链接指向不存在的 plan
（`METHOD.PLAN_DANGLING`）、methodology plan 没有 `tests` 链接
（`LOOP.PLAN_UNTESTED`）、缺 review mark（`LOOP.REVIEW_MARK_MISSING`），以及警告
`METHOD.DECISION_NO_FINDING`、`METHOD.QUESTION_STALE`、`METHOD.RISK_NO_LINK`、
`METHOD.ORPHAN`、`METHOD.RULING_SOFT_LIMIT`、`LOOP.REVIEW_OPEN`、
`LOOP.USER_PLAN_REMINDER`、`LOOP.PLAN_UNLINKED`、`LOOP.EXEMPTION_EMPTY`、
`SOURCE.CHANGED`、`SOURCE.MISSING`、`SOURCE.UNREADABLE`，还有
`INFO SOURCE.NEWER_VERSION`。

```bash
expnote methodology check --json
expnote methodology check --apply --agent model-name     # 同时记录每个来源的状态
```

不加 `--apply` 是只读的。加上之后会记录每个来源的状态（目标不是普通文件记
`missing`，读不了记 `unchecked`），这需要 agent 名字。

## `expnote doctor`

只看环境与卫生，从不看内容。它报告同步冲突文件、topic 目录里遗留的 `_expnote/`
导出（`DISCUSS_TOPIC_EXPORT_LEFTOVER`）、崩溃写入留下的 `.expnote.*.tmp`、
读不了的路径，以及已安装的可选依赖。

```bash
expnote doctor --project example --json
expnote doctor --project example --fix-list --json
expnote doctor --project example --cleanup --probe-sync --apply   # 写同步探测文件，然后删掉
```

`--apply` 删除过期的临时文件。`--probe-sync` 往项目目录写一个点开头的文件和一个
普通文件来测试同步客户端，`--cleanup --probe-sync --apply` 把探测文件删掉。

## 实际会撞到的拒绝

### `LOOP.PLAN_UNLINKED`（退出 5）

一个非豁免 plan 在 `plan submit` / `plan advance --to approved` / 关闭时没有
methodology 链接记录。记录它测什么，或者记录用户请求了它：

```bash
expnote methodology plan link PLAN-001 --tests DSN-0001 --prediction "…" \
  --agent model-name --apply
expnote methodology plan request PLAN-002 --quote "<the words the user typed>" \
  --agent model-name --apply
```

这两条命令报 `PLAN_EXEMPT` 是相反的情况：这个 plan 在 schema-14 迁移时被豁免，
保留旧 workflow。

### `LOOP.NO_FINDING`（退出 5）

plan 有活跃的 `tests` 链接，但没有来自它结果分析的 Finding。记一条，引用 result
笔记或关联的分析：

```bash
expnote methodology finding add --plan PLAN-001 --statement "…" --grade toy \
  --source "{\"kind\": \"plan-material\", \"planPart\": \"result\", \"target\": \"RES-PLAN-001\"}" \
  --supports DSN-0001 --agent model-name --apply
```

如果这次 run 对方法什么都没说明，就记一条 Finding 并把它标成
`finding no-consequence --reason`。

### `LOOP.FINDING_UNRESOLVED`（退出 5）

产出的 Finding 没连到任何东西。把它连到方法上（`supports`、`contradicts`、
`link add`，或者一个 `raised-in` 的 Decision/Question/Risk），或者标为无影响——
`details.findings` 会点名堵住关闭的那些。`--force` 解不开这道门。

### `LOOP.REVIEW_MARK_MISSING`（退出 5，或在检查里是 FAIL）

`res review --verdict pass` 在结果提交之后写 review mark，两步之间崩溃就会缺。
这样修：

```bash
expnote methodology review --sync --json          # 预演：即使列表为空也退出 4
expnote methodology review --sync --apply --agent model-name
```

`plan close` 和 `plan advance --to closed` 在关门之前跑同样的修补。

### `USER_WORDS_REQUIRED`（退出 7）

你调用了一个用户操作却没给用户的话。回答 Decision、批准或驳回 Ruling 文字、
同意或废止术语与约定、丢弃 Question、关闭轮次和 `adopt` 都需要 `--quote`、
`--choice`、`--choice-file` 三者之一。不要自己编这句话：去问用户、展示一个对话框，
或者让他在页面上点。

### `CHOICE_MISMATCH` / `CHOICE_TEXT_MISMATCH`（退出 7）

你传的对话框和操作不匹配。`CHOICE_MISMATCH` 表示选中的标签不在 `shown` 里，或者
该选项的 `act` 与命令执行的操作不同。`CHOICE_TEXT_MISMATCH` 表示对话框从未点名那条
记录（用 id，或用它至少 12 个字符的文字），或者你要操作的待批文字没有完整出现。
把 id 展示出来，让 `label`、`description`、`act` 与对话框当时显示的完全一致，然后
重试。

### `PAGE_STALE`（HTTP 409，命令里退出 5）

页面操作带的是页面当时显示的内容——轮次号、术语版本、对话框的选项集合——而库在那
之后变了。什么都没写。重新载入页面再做一遍；不要重发同一个请求体。CLI 的等价做法
是指明版本：`ruling approve --text-id`、`glossary agree --expected-version`、
`agreement approve --expected-text`、`todo edit --expected-version`。

### `ENV_MISSING_DEPENDENCY`（退出 6）

某个可选 extra 没装。研究层的 YAML 相关工作需要 PyYAML：

```bash
python -m pip install "expnote[research]"
```

画图另需 `wandb` 和 `tensorboard`；Web UI 的 W&B 与 TensorBoard 面板会各自报告原因
（`tensorboard_not_installed`），而不是让页面失败。`numpy` 只在 `.npz` 图表来源时
需要。

### `VAULT_UNAVAILABLE`（退出 6）

项目已注册的本地 Markdown 根目录读不到——目录被移动、磁盘没挂载、或者换了机器。
（历史术语是 `vault`：`--vault-root`、`vaultRoot`；Obsidian 可选，不需要
`.obsidian/` 目录。）错误会列出它试过的每个路径以及 rebind 命令：

```bash
expnote project show example --json
expnote project rebind example --vault-root /new/path/to/vault
```

### `RealHomeUnderTest`

这是一个 `RuntimeError`，不是研究层错误，所以没有信封代码。测试代码（或任何 import
了测试 helper 的东西，或带着 `EXPNOTE_TEST_MODE=1` 的 shell）把 config 或 data 的
home 解析到了临时目录之外。把两者都指向临时目录：

```bash
export EXPNOTE_TEST_MODE=1
export EXPNOTE_CONFIG_HOME=/tmp/expnote-drill/config
export EXPNOTE_DATA_HOME=/tmp/expnote-drill/data
```

在真实机器上设置 `EXPNOTE_TEST_MODE=1` 会让真实命令按设计失败。离开演练环境时记得
unset。

## 其他常见情况

- **第一条命令就出现 `STORE_MIGRATED`** 是警告不是失败：库就地迁移了，并写出了
  `.vN.bak`。见 {doc}`upgrade-and-rollback`。
- **关闭轮次之后出现 `EXPORT_DIR_UNSET`** 表示关闭成立但没写导出包。设置一次目录：
  `methodology export-dir --set DIR --apply`。
- **`STORE_RESTORE_PARTIAL`** 是 `restore-store` 的预期警告：JSONL 形式从不携带
  methodology 记录或文档正文。用导出包。
- **`RESTORE_NEEDS_BUNDLE`** 表示 `restore-store --replace` 遇到了含 methodology
  记录的库；改为把导出包恢复进一个空库。
- **`ARCHIVED`** 表示项目已 adopt，而你写了被归档冻结的行。记一条新的 methodology
  记录，或恢复 adopt 的备份。
- **批次的 `HISTORICAL` 状态**（`BATCH_HISTORICAL`、`已发布于选项对话框之前`）表示
  这一批发布在发布对话框存在之前：它什么都不要求，也没有东西可交付。
- **run 页的图表面板是空的** 而 `validate` 干净：问题在图表依赖、`wandb_url` 或
  `tensorboard_dir` 路径上，不在记录本身。见 {doc}`web-ui-runs`。

## 参见

- 全部错误码：{doc}`../reference/errors-and-exit-codes`。
- 环境变量：{doc}`../reference/env-vars`。
- 这些 gate 的 agent 一侧：{doc}`agent-protocol`。
