(zh-authorship)=

# 署名

expnote 让一个人和一个 agent 操作同一批记录。让它安全的规则很简单：
**每个动作都写明是谁做的，而有些动作只属于用户。**

## 两个 actor

| | Agent | 用户 |
| --- | --- | --- |
| 如何表明身份 | `--agent <model>`，或 `EXPNOTE_ACTOR=agent:<model>` | 用户的原话：`--quote`、`--choice`、`--choice-file` |
| 可以做 | 读一切；记录 Finding；提议 Ruling、协作约定与术语；添加 Risk；提出 Question；链接计划；交付文档；写证据与结论 | agent 能做的全部，加上拍板 |
| 不能做 | 替用户回答 Decision、批准 Ruling 文本、同意术语、放弃 Question、结束一轮、给计划结题、adopt、promote | — |

`user`、`web`、`system` 是审计日志的保留名。当成 agent 名来用会被拒绝
（`USAGE_BAD_ACTOR`，退出码 2），相似写法也一样，所以模型没法悄悄给自己提权。

## 为什么必须带上用户原话

预演很便宜，错记成别人的决定不便宜。expnote 拒绝推测意图，所以每个用户动作都要
以下面三种形式之一原样带上用户的话：

```bash
# 用户说的一句话
expnote methodology decision answer DSN-0002 --option eps3 --project ppo \
  --agent analyst-model --quote "Go with the epsilon sweep for the next comparison." --apply

# 用户在终端对话框里的回答，JSON 形式
expnote methodology decision answer DSN-0002 --option eps3 --project ppo \
  --agent analyst-model \
  --choice '{"question": "Next arm?", "selected": ["eps3"], "shown": [{"label": "eps3", "act": "answer"}, {"label": "klpen", "act": "answer"}]}' --apply

# 同一份 JSON 写进文件，内容长的时候用这个
expnote methodology decision answer DSN-0002 --option eps3 --project ppo \
  --agent analyst-model --choice-file choice.json --apply
```

不做推测，也不留到以后：

| 拒绝 | 含义 |
| --- | --- |
| `USER_WORDS_REQUIRED`（7） | 没给 `--quote`、`--choice` 或 `--choice-file` |
| `CHOICE_MISMATCH`（7） | `selected` 不是对话框展示过的选项 |
| `CHOICE_TEXT_MISMATCH`（7） | 被批准的文本不是待批准的那段原文 |
| `SUPERSEDE_NOT_SHOWN`（7） | 这个回答取代了一条用户定的记录，而原话里没提到它 |
| `USAGE_AGENT_ACT`（2） | 把用户原话给了只有 agent 才能做的动作 |

没有确认队列。动作写入即生效；记录库从不保存“大概是这个意思”的状态。

## Web UI 记录了什么

点一下也是用户的原话。用户在某条 Decision 上回答时，页面会把它**展示过的内容**
一起发出去——问题、选项、选中的那一个——记录库把它记成用户的动作，并带上 `shown`。
如果这条记录在页面加载之后变过，动作会被拒绝（`PAGE_STALE`，HTTP 409），什么都
不写：刷新，再看一眼。

完全不带 `shown` 的页面写入会被拒绝（`PAGE_SHOWN_REQUIRED`）。每个页面写入在
30 秒后超时（`TIMEOUT`），此时页面会明确说它无法确定这次操作是否已被记录，而不是
假装成功。

## 谁在等谁

有两条命令，让双方在一轮开始时知道自己的处境：

```bash
expnote methodology inbox --project ppo --json        # 用户回了什么
expnote next --project ppo --json                     # agent 的有序下一步
expnote next --project ppo --owner user --json        # 用户要做的
```

`inbox` 列出游标之后用户的回答、待处理的批次指令、`uninstructed` 批次（发布时
没带指令，所以 agent 必须去问），以及正在 review 的记录。它只读：读 inbox 不会让
任何东西落定。

## 审计线索

每次写入都会在库旁边的 `events.jsonl` 追加一行，写明 actor 和改了什么。`--json`
输出把同一个事实放在信封里：

```json
{"ok": true, "command": "methodology finding add", "data": {"finding": {"recordedBy": "agent:analyst-model", "…": "…"}}}
```

两个可以依赖的结论：

- 一条记录的历史能回答“这是谁写的”，而不必去信提交信息里的叙述。
- 真正的空操作——例如把同一个 YAML 文件加载两次——不会写审计行，所以日志记的是
  变化，而不是尝试。

## 边界在实践中

| 情形 | 谁动手 |
| --- | --- |
| 用户说“用裁剪后的代理目标” | agent 用 `--quote` 转述；由记录库决定那条 Decision |
| 用户就在方法记录页上 | 用户点一下，记录下 `shown` 和原话，不需要 agent 参与 |
| agent 认为某个次要参数需要一个值 | `decision default`，附上公开方法引用；单独列出，可被重开 |
| agent 发现了东西 | `finding add`，并引用来源 |
| agent 认为项目需要一条原则 | `ruling propose`；在用户批准那段文本之前，什么都不生效 |
| 用户想收尾这一轮 | `round close` 带上他的原话；随后生成导出包 |
| 用户想把已结的一轮放进 vault | `methodology promote` —— 这是用户的动作，由用户自己在终端或 Web UI 里执行，永远不由 agent 代跑 |

## 接下来

- {doc}`methodology-records` —— 每个动作作用在什么记录上。
- {doc}`../guides/agent-protocol` —— agent 应当如何按轮次遵循这个协议。
- {doc}`/guides/discussion-agent-guide` —— 方法记录命令组的完整参考。
