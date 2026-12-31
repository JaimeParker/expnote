(zh-reference-errors)=

# 错误与退出码

错误带有稳定的 `code`、给人看的 `message`、`remediation`，以及可选的 `details`。
在 `--json` 模式下它以失败信封的 `error` 对象出现；在终端上打印为
`CODE: message` 加一行 `try:`。

## 退出码

| 退出码 | 名称 | 含义 |
|---|---|---|
| `0` | ok | 命令成功；什么都不会改变的试运行同样以 `0` 退出 |
| `1` | findings | 命令已运行并报告了问题：`check` 出现 `FAIL`、`plan advance` 撞到 `GATE_FAILED`、迁移关卡未通过 |
| `2` | usage | 选项格式错误、未知或退役的键、actor 名字不合法、目标不是普通文件、值的类型不对 |
| `3` | not found | 条目、地址、项目、计划或来源目标不存在 |
| `4` | dry run | 改动合法且待提交；没有写入任何内容（`data.applied` 为 `false`） |
| `5` | conflict | 库、页面或用户原话与这个动作相矛盾；没有写入任何内容 |
| `6` | environment | 缺少依赖、vault 读不了、库被占用、写锁被持有 |
| `7` | user words | 用户的动作没有给出用户原话，或原话与展示过的内容不符 |

退出码 `4` 不是失败，而是 {ref}`zh-cli-envelope-dry-run` 描述的试运行约定。

## HTTP 状态

页面的动作复用同一批错误码。状态先按错误码选取，再按退出码选取：

| 退出码 | HTTP 状态 |
|---|---|
| `2` | `422` |
| `3` | `404` |
| `5` | `409` |
| `6` | `503` |
| 其他 | `400` |

下列错误码自带状态，与退出码无关：

| 错误码 | 状态 |
|---|---|
| `USER_ONLY` | `403` |
| `FORBIDDEN_ORIGIN`、`FORBIDDEN_TOKEN` | `403` |
| `IMAGE_TOO_LARGE` | `413` |
| `AVATAR_TOO_LARGE` | `413` |
| `AVATAR_BAD_TYPE` | `415` |
| `IMAGE_UNSUPPORTED_TYPE` | `415` |
| `ADDRESS_NOT_FOUND`、`GATE_FAILED` | `422` |
| `PAGE_STALE`、`BATCH_ACTIONS_CHANGED`、`MERGE_PENDING` | `409` |
| `AMBIGUOUS*` | `409` |
| `RETIRED_ENDPOINT`、`PAGE_SHOWN_REQUIRED`、`SOURCE_TOO_LARGE`、`USAGE_BAD_VALUE` | `422` |
| `TIMEOUT` | 无状态——页面在 30 秒后放弃，并说明这个动作可能已经记录、也可能没有 |

## 用户原话与动作

| 错误码 | 触发条件 | 退出码 / HTTP |
|---|---|---|
| `USER_WORDS_REQUIRED` | 用户的动作没有 `--quote`/`--choice`，包括 `adopt`、`plan request` 和 `round close` | `7` / `400` |
| `CHOICE_MISMATCH` | 选择结果不是对话框展示过的选项，或者它代表的动作与命令不符 | `7` / `400` |
| `CHOICE_TEXT_MISMATCH` | `ruling approve --choice` 中没有逐字包含待批文本；`plan request` 或 `load` 的选择文本指向别的计划编号 | `7` / `400` |
| `SUPERSEDE_NOT_SHOWN` | 回答一个接替了用户已决定的 Decision，而用户原话中没有提到那个编号 | `7` / `400` |
| `USAGE_BAD_ACTOR` | `--agent`/`EXPNOTE_ACTOR` 格式不对，或使用了保留名（`user`、`web`、`system` 及其形似写法） | `2` / `422` |
| `USAGE_AGENT_ACT` | 把用户原话交给了只有 agent 才做的动作 | `2` / `422` |
| `USER_ONLY` | 保留给用户的动作 | `7` / `403` |

## 条目、链接与来源

| 错误码 | 触发条件 | 退出码 |
|---|---|---|
| `ADDRESS_NOT_FOUND` | 没有这个编号的条目 | `3` |
| `DECISION_OPTIONS` | 少于两个选项且未给出 `--allow-single` | `2` |
| `LINK_RULE_VIOLATED` | 自链接，或该类条目之间不允许这种关系 | `2` |
| `LINK_EXISTS` | 该链接已经有效 | `5` |
| `FINDING_RETRACTED` | 链接指向已撤回的 Finding | `5` |
| `NOT_A_PLAN_FINDING` | 对计划并未产出的 Finding 执行 `no-consequence` | `5` |
| `CONSTRAINT_VIOLATED` | 库的触发器拒绝了该行 | `5` |
| `MERGE_PENDING` | Ruling 的废止文本属于一次待处理的合并 | `5` |
| `SOURCE_EXISTS` | 该条目已经引用了这个来源 | `5` |
| `FINDING_NEEDS_SOURCE` | 试图移除 Finding 的最后一个来源 | `2` |
| `QUESTION_NEEDS_FINDING` | 回答 Question 时没有已记录的 Finding | `2` |
| `REVIEW_NEEDS_FINDING` | 给用户已决定的 Decision 打标记时没有已记录的 Finding | `2` |
| `SOURCE_OWNER` | 给不引用来源的条目类别加来源 | `2` |
| `SOURCE_MISSING` | 目标不存在 | `3` / `404` |
| `SOURCE_UNREADABLE` | 目标存在但读不了 | `3` / `404` |
| `SOURCE_NOT_SERVED` | 页面请求的笔记不是已登记的 markdown 来源 | — / `404` |
| `SOURCE_TOO_LARGE` | 页面查看器拒绝超过 2 MiB 的目标（`details {size, limit}`） | `2` / `422` |
| `SOURCE_NOT_A_FILE` | 把符号链接、FIFO 或目录当作来源目标 | `2` |
| `USAGE_BAD_REF` | 地址不是条目引用 | `2` |
| `USAGE_UNKNOWN_KEY` | 条目正文中出现未知键 | `2` |
| `USAGE_BAD_TEXT` | `load` 或 `respond` 中必需的文本为空 | `2` |
| `USAGE_NOT_A_DIRECTORY` | 目录选项指向一个文件 | `2` |
| `ARCHIVED` | 在已采用新模式的项目上写入命中归档行 | `5` |

## 批注批与发布对话框

除注明者外，退出码为 `5`。

| 错误码 | 触发条件 |
|---|---|
| `BATCH_NOT_PUBLISHED` | 批注批仍是草稿 |
| `BATCH_INSTRUCTED` | 批注批已经有指示 |
| `BATCH_HISTORICAL` | 批注批在对话框出现之前发布，不要求任何东西 |
| `BATCH_UNINSTRUCTED` | 用户尚未选择就执行 `batch deliver` |
| `BATCH_CLOSED` | 批注批已关闭 |
| `BATCH_DELIVERY_MISMATCH` | 交付的类别或作者不符合指示 |
| `BATCH_ACTION_IN_USE` | 修改一个已被用过的指示所依赖的选项 |
| `BATCH_ACTIONS_CHANGED` | 页面加载之后对话框的选项变了（页面上为 `409`） |
| `BATCH_ACTION_UNKNOWN` | 退出码 `2`：没有这个动作键 |
| `BATCH_ACTION_REQUIRED` | 退出码 `2`：没有选择动作 |
| `BATCH_INSTRUCTION_REQUIRED` | 退出码 `2`：所选动作需要文本 |
| `BATCH_SHOWN_REQUIRED` | 退出码 `2`：POST 中没有 `shownActions` |
| `BATCH_DRAFTS_CHANGED` | 发布时的计数与草稿批不符（草稿被增删或改了类别） |
| `BATCH_REQUEST_REQUIRED` | 退出码 `2`：发布里的 `request` 不是 `{rewrite, research, note}` 对象（完全没有 `request` 时走旧的 `action` 方式） |
| `USAGE_BAD_VALUE` | 退出码 `2` / `422`：带 `request` 或 `byCategory` 的发布没有 `counts` 对象（页面总会发一个） |
| `USAGE_BAD_OPTION` | 退出码 `2` / `422`：request 里出现 `rewrite`、`research`、`note` 之外的键，标志不是布尔值，或没有任何 send 批注却要求（`rewrite`、`research` 或 note） |
| `NOTHING_TO_AMEND` | 退出码 `2`：对没有记录版本的 Runs 文档执行 `expnote doc update --amend`（没有可修正的记录版本）；去掉 `--amend` |
| `VERSION_CHOICE_REQUIRED` | 退出码 `2` / `422`：修改已有记录版本的文档时既没有给 `--amend`（就地修正当前版本）也没有给 `--new-version`（Web UI 中为 `mode`）；补救说明给出两条命令 |
| `ANNOTATION_CATEGORY_UNKNOWN` | 退出码 `2`：类别不是 `read`、`dispatch`、`revise` 或 `note` |
| `SETTLE_NEEDS_USER_BASIS` | 退出码 `2`：回复要结掉一条 agent 写的批注（agent 以用户的批注为依据结掉） |
| `AGENT_THREAD_NO_OUTCOME` | 退出码 `5`：在 agent 开的讨论串里回复时指定了交付结果（这只是讨论） |

## 页面动作

| 错误码 | 触发条件 | 退出码 / HTTP |
|---|---|---|
| `PAGE_SHOWN_REQUIRED` | POST 中没有 `shown` 或 `shownActions` | `2` / `422` |
| `PAGE_STALE` | 页面展示的内容与库中现状不符，或轮次编号不符；不写入任何内容 | `5` / `409` |
| `MERGE_PENDING` | 这张卡片属于一次待处理的合并 | `5` / `409` |
| `RETIRED_ENDPOINT` | 在已采用新模式的项目上该端点已退役（`details {retired, useInstead}`） | `2` / `422` |
| `USAGE_BAD_VALUE` | `aliasesText` 与 `aliases` 不一致 | `2` / `422` |
| `FORBIDDEN_ORIGIN`、`FORBIDDEN_TOKEN` | 请求来自其他来源，或缺少页面 token | `7` / `403` |
| `ATTACHMENT_TOO_LARGE`、`ATTACHMENT_PAGE`、`ATTACHMENT_BYTES_MISSING` | `attach`：文件超过 50 MB；页面不由 expnote 保存；本机的字节缺失或损坏（`expnote attach verify` 列出这些文件；用 `expnote backup pull` 恢复）。作为 `backup push` 的警告：快照里没有它们 | `2`, `2`, `5` |
| `IMAGE_TOO_LARGE`、`IMAGE_UNSUPPORTED_TYPE`、`IMAGE_NOT_FOUND` | 图片上传限制 | `2` / `413`、`415`、`404` |
| `AVATAR_TOO_LARGE`, `AVATAR_BAD_TYPE` | 上传的头像超过 512 KB，或不是 PNG/JPEG/WebP | `2` / `413`, `415` |
| `TIMEOUT` | 页面的请求助手在 30 秒后放弃 | — |

## 采用新模式、装入与文档

除注明者外，退出码为 `5`。

| 错误码 | 触发条件 |
|---|---|
| `ALREADY_ADOPTED` | 项目已经采用新模式；`details` 给出第一次运行的计数 |
| `NOT_ADOPTED` | 在 `adopt` 之前执行 `load` |
| `ADOPT_COUNT_CHANGED`、`ADOPT_ARCHIVE_MISMATCH`、`ADOPT_UNRESOLVED` | adopt 事务内部的复核未通过；没有写入任何内容 |
| `DOC_TEXTS_MISSING` | 某个文档版本没有已保存的正文；运行 `doc write-revisions --apply` |
| `LOAD_ALREADY_DONE` | 在已有一次装入的库上再次装入 |
| `RECOVERY_UNPROVEN` | 两库提交被中断，且决策库无法读取 |
| `EXPORT_OTHER_DOCUMENT` | 目标是另一份文档的文件（`--force` 不能覆盖） |
| `RETIRED_COMMAND` | 退出码 `2`：采用新模式后的旧命令（`details {retired, useInstead}`） |
| `USAGE_RETIRED_KEY` | 退出码 `2`：采用新模式后在 `respond` 中使用旧键 |
| `USAGE_PATH_PROTECTED` | 退出码 `2`：导出目标落在 expnote 自己的数据或配置目录内 |
| `USAGE_NOT_A_FILE` | 退出码 `2`：把目录、FIFO 或设备当作文件传入 |
| `USAGE_NOT_UTF8` | 退出码 `2`：输入文本不是 UTF-8 |
| `USAGE_DUPLICATE_KEY` | 退出码 `2`：YAML 映射中键重复 |
| `USAGE_BAD_VALUE` | 退出码 `2`：对 Overview 文档（plan、exec-plan、evidence/appendix、result、analysis）执行 `doc publish`；补救说明指向 `methodology doc edit` 或 `ev publish` / `res publish` |

## 导出包与恢复

除注明者外，退出码为 `5`。

| 错误码 | 触发条件 |
|---|---|
| `BUNDLE_INVALID`、`RESTORE_INVALID`、`MANIFEST_INVALID` | 该目录或其 `MANIFEST.json` 不是 expnote 能读取的导出包 |
| `RESTORE_NEEDS_BUNDLE` | 在保存方法论条目的库上执行 `restore-store --replace` |
| `BUNDLE_INCOMPLETE`、`BUNDLE_UNREADABLE`、`BUNDLE_NOT_REGULAR`、`BUNDLE_UNSAFE_NAME` | 清单中的某一项缺失、读不了、不是普通文件，或逃出了导出包目录 |
| `CHECKSUM_MISMATCH` | 文件的 sha256 与清单不符 |
| `EXPORT_DIR_UNSET` | 命令形式：没有设置导出包目录 |
| `STORE_NOT_EMPTY` | 用 `restore-export` 恢复到已有内容的库 |
| `STORE_BACKUP_UNVERIFIED` | 退出码 `6`：库迁移时发现 `annotations.sqlite.v<N>.bak` 已存在，但无法确认是该版本的备份；该文件原样保留，库不迁移 |

这一区域的警告从不撤销已提交的动作：

| 警告 | 含义 |
|---|---|
| `EXPORT_DIR_UNSET` | 轮次已关闭，但没有设置导出包目录 |
| `EXPORT_FAILED` | 轮次已关闭，但导出包写不出来；关闭仍然成立 |
| `STORE_MIGRATED` | 每个自动 schema 步骤一条，所以 v12 的库打开一次会打印两条 |
| `STORE_MIGRATION_INCOMPLETE` | 有些版本缺少已保存的正文 |
| `STORE_RESTORE_PARTIAL` | `restore-store` 只携带了旧表 |
| `UNMARKED_CHANGES_IGNORED` | `doc import-comments` 跳过了没有 `by user:` 标记的文本 |
| `REVISION_UNUSABLE` | `doc write-revisions` 输出中的一条 |
| `DISCUSS_ROOT_UNSET` | 有文档属于 expnote 之外的讨论文件夹，而本机没有设置它：`expnote methodology root --project ID --set DIR --apply` |
| `BACKUP_PACK_LOST` | 备份远端少了若干个图和文档的包；push 会重发本机仍有的内容 |
| `PRUNE_FAILED` | 备份已上传成功，但没能删除更旧的快照；下次 push 会再试 |
| `DISCUSS_EXTERNAL_EDIT` | 文档的文件与 expnote 上次写出的内容不同 |
| `ROUND_MODE_SWITCHED` | 一次 `publish` 把打开的终端轮次切换成了文档轮次 |
| `EMPTY_USER_COMMENT` | 一个 `by user:` 标记后面没有文本 |

## 计划循环、方法论检查与文档

除注明者外，退出码为 `5`。

| 错误码 | 触发条件 |
|---|---|
| `LOOP.PLAN_UNLINKED` | 非豁免计划没有有效链接时被批准或关闭；补救说明指向 `plan link` / `plan request` |
| `LOOP.PLAN_UNTESTED` | 关闭一条方法论来源的计划，但它没有有效的 `tests` 链接 |
| `LOOP.FINDING_UNRESOLVED` | 关闭计划，但它产出的 Finding 未收束（`details.findings`）；没有 Finding 的计划可以关闭 |
| `FINDING_NEEDS_PLAN_SOURCE` | 计划的 Finding 没有有效的结论或分析来源 |
| `PLAN_EXEMPT` | 对 v14 迁移时豁免的计划执行 `plan link` / `plan request` |
| `PLAN_ALREADY_APPROVED` | 对已批准且已有链接的计划执行 `plan link` / `plan request` |
| `LOOP.PLAN_STORE_UNREADABLE` | 无法读取库的快照 |
| `LOOP.REVIEW_MARK_MISSING` | `res review` 与 `load` 时作为警告，`check` 中作为 `FAIL` |

`expnote check` 报告 `FAIL`、`WARN` 和 `INFO` 三个等级，有 `FAIL` 时退出码为 `1`：

| 错误码 | 等级 | 含义 |
|---|---|---|
| `LOOP.PLAN_UNLINKED` | 检查中 `WARN`，关闭时 `FAIL` | 已批准、运行中、读判中或已确认的计划没有链接 |
| `LOOP.PLAN_UNTESTED` | `FAIL` | 方法论来源的计划没有有效的 `tests` 链接 |
| `LOOP.REVIEW_MARK_MISSING` | `FAIL` | 已确认的结论丢失了审阅标记 |
| `LOOP.EXEMPTION_EMPTY` | `WARN`，只报一次 | v14 迁移发现豁免集为空 |
| `LOOP.USER_PLAN_REMINDER` | `WARN` | 用户请求、没有 `tests` 链接的计划关闭时还有未收束的 Finding；只是提醒 |
| `LOOP.REVIEW_OPEN` | `WARN` | Decision 处于审阅状态超过 14 天 |
| `METHOD.PLAN_DANGLING` | `FAIL` | 链接指向研究索引中不存在的计划 |
| `METHOD.FINDING_NO_SOURCE` | `FAIL` | Finding 没有引用任何来源 |
| `METHOD.DECISION_NO_FINDING` | `WARN` | 已决定的 Decision 没有对应 Finding |
| `METHOD.QUESTION_STALE` | `WARN` | Question 开放 30 天 |
| `METHOD.RISK_NO_LINK` | `WARN` | Risk 挂在任何东西之外 |
| `METHOD.ORPHAN` | `WARN` | 某条目不在任何链接中 |
| `METHOD.RULING_SOFT_LIMIT` | `WARN` | 同一组生效的 Ruling 超过 15 条 |
| `DOC.TEXT_MISSING` | `FAIL` | 某文档版本没有已保存的正文 |
| `SOURCE.CHANGED` | `WARN` | 被引用的目标自记录以来变了 |
| `SOURCE.MISSING` | `WARN` | 被引用的目标不见了 |
| `SOURCE.UNREADABLE` | `WARN` | 被引用的目标读不了 |
| `SOURCE.NEWER_VERSION` | `INFO` | 存在更新的文档版本 |

`methodology check` 把结果放在 `data.findings` 中，每项为
`{level, code, where, message}`，合计在 `data.counts`；除非给出 `--apply`
（记录每个来源的状态），它只读。`expnote check` 把方法论相关的码单独放在
`data.newCodes`，合计在 `data.newCodesSummary`，`--compat vault-py` 会隐藏这一块。

## 示例命令

| 错误码 | 触发条件 | 退出码 |
|---|---|---|
| `DEMO_MARKER_INVALID` | 示例的 `.expnote-demo.json` 不是可读的 JSON | `2` |
| `DEMO_PATH_IN_VAULT` | 目标落在 Obsidian 或研究 vault 内 | `2` |
| `DEMO_DIR_NOT_EMPTY` | 目标目录中有示例不拥有的文件 | `5` |
| `DEMO_NOT_FOUND` | `demo remove` 时目标处没有示例 | `3` |
| `DEMO_MARKER_MISMATCH` | 标记指向另一个示例，或标记与登记信息不一致 | `5` |
| `PROJECT_ID_TAKEN` | 示例的项目编号已登记在别的目录 | `5` |
| `USAGE_BAD_PATH` | `--dir` 指向的不是目录；也用于讨论主题文件夹或 `discuss ... --write` 的路径离开主题文件夹或经过符号链接 | `2` |

## 备份与机器切换

| 错误码 | 何时出现 | 退出码 |
|---|---|---|
| `BACKUP_NOT_CONFIGURED` | 尚未保存远端（`backup remote set`） | `6` |
| `BACKUP_CONFIG_INVALID` | URL 不合法、URL 含凭据、未同意却使用明文 `http://` | `2` |
| `CONFIG_INVALID` | `backup.toml` 或 `backup-state.json` 损坏或含密钥字段（绝不改写） | `6` |
| `WEBDAV_AUTH_FAILED`、`WEBDAV_UNREACHABLE`、`WEBDAV_TLS_ERROR`、`WEBDAV_HTTP_ERROR`、`WEBDAV_NOT_FOUND` | 服务器拒绝、连不上、TLS 校验失败或返回异常（密码已脱敏） | `6` |
| `WEBDAV_BUSY` | 服务器繁忙或限制调用次数（重试后仍是 HTTP 429 或 503）；等一会儿再运行 | `6` |
| `WEBDAV_REDIRECT_REFUSED`、`WEBDAV_XML_REFUSED`、`WEBDAV_XML_UNSAFE`、`WEBDAV_RESPONSE_TOO_LARGE` | 重定向（从不跟随）、响应不是合法 XML、响应含 DTD/实体/记法（任何编码）、响应过大 | `6` |
| `BACKUP_REMOTE_UNSUPPORTED` | 服务器不返回 ETag（见 `backup doctor`） | `6` |
| `SYNC_REMOTE_CHANGED` | 本机上次同步后另一台机器发布过，或条件写入竞争失败 | `5` |
| `SYNC_LOCAL_DIRTY` | pull 会覆盖从未 push 的本机改动（`--force` 可越过） | `5` |
| `SYNC_SERVER_RUNNING` | Web 服务器（后台，或任何前台 `expnote web`）在运行、有写锁被持有或有库正处于事务中（`--force` 不能越过） | `5` |
| `USER_ONLY`、`BACKUP_NOT_CONFIRMED` | 在非交互终端使用 `--apply`，或输入的词不匹配 | `5` |
| `BACKUP_CORRUPT`、`BACKUP_SCHEMA_TOO_NEW`、`BACKUP_SOURCE_CHANGED` | 包、图或库校验失败；库比当前 expnote 更新；上传期间文件被改动 | `5` |
| `SYNC_REMOTE_EMPTY`、`BACKUP_REV_NOT_FOUND` | 远端没有备份 / 没有该修订 | `3` |
| `BACKUP_PATH_UNSAFE` | 恢复或快照路径本身是、或位于符号链接/特殊文件之后 | `5` |
| `BACKUP_PULL_FAILED` | 替换失败并已回滚 | `6` |

## 环境

| 错误码 | 触发条件 | 退出码 |
|---|---|---|
| `ENV_MISSING_DEPENDENCY` | 未安装研究扩展（PyYAML）或绘图扩展 | `6` |
| `ENV_WRITE_LOCKED` | 另一个 expnote 进程持有写锁 | `6`，可重试 |
| `VAULT_UNAVAILABLE` | profile 笔记或 vault 读不了 | `6` |
| `CONTENT_UNAVAILABLE` | 已脱离 vault 的项目，其文件不在 expnote 自己的存储里（从备份恢复） | `6` |
| `PROJECT_DETACHED`、`PROJECT_HAS_NO_VAULT`、`DETACH_UNSUPPORTED` | 对已脱离的项目移动存储位置或 rebind；对独立项目运行 `project detach`；项目仍以文件保存页面 | `2` |
| `DETACH_SERVER_RUNNING`、`DETACH_INTERRUPTED` | Web 服务运行时执行 `project detach --apply`；之前的 `detach` 或 `--undo` 被中断，需要先完成 | `5` |
| `VERIFY_OTHER_FOLDER`、`VERIFY_NO_FILES` | `verify-vault`：不是旧 vault 的项目文件夹（`--any-folder` 可放行）；文件夹里没有文件 | `2`、`3` |
| `DETACH_BLOCKED`、`DETACH_COPY_FAILED`、`DETACH_VAULT_GONE`、`DETACH_NO_RECORD`、`PROJECT_NOT_DETACHED` | `project detach`：试运行列出的阻断项；文件在复制时变化；`--undo` 时旧文件夹或其记录不存在；在 `detach` 之前运行 `verify-vault` | `5` |
| `REGISTRY_INVALID` | `projects.toml` 读不了或解析失败 | `6` |
| `CONFIG_INVALID` | `semantic.toml` 或某个 `EXPNOTE_EMBEDDING_*` 值损坏或不安全，或密钥文件组/其他用户可读、不是单行（绝不会被改写） | `6` |
| `ANN_BUILD_FAILED` | （警告）语义索引的可选 ANN 文件没能写出；搜索改用精确路径 | `0` |
| `SEMANTIC_UNAVAILABLE` | 语义搜索未开启、未构建，或其提供方失败；`search --mode hybrid` 与 `auto` 只发警告 | `6` |
| `SQLITE_BUSY`、`SQLITE_LOCKED`、`SQLITE_CANTOPEN`、`SQLITE_READONLY` | SQLite 无法打开或锁定库 | `6` |
| `PROJECT_NOT_REGISTERED`、`PROJECT_NOT_FOUND` | 没有这个项目，或它未登记 | `3` |
| `RESULT_NOT_CONFIRMED` | `new analysis` 选择了未处于 `confirmed` 状态的 Result | `5` |
