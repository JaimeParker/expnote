(zh-tutorials-research-next-cycle)=

# 自己跑下一轮研究循环

{doc}`读一个已经结束的研究循环 <research>` 走过了已经结束的第一轮循环
`PLAN-001`。这里你在同一个内置样例上亲手跑第二轮循环：批准等待中的
`Blueprint` v2、决定 `DSN-0002`、批准并执行 `PLAN-002`、阅读它的 `Evidence`
和 `Result`、关闭它、写一份总结 `Analysis`，再把结果反馈回 `Blueprint` 和一个
新的 Methodology 轮次。

**适合谁：** 拥有这个项目的研究者。**用时：** 25–30 分钟。
下面每条 CLI 命令也都会由 `docs/examples/research.sh` 跑（`expnote web --demo`
除外，它启动浏览器 UI）。

```{note}
除非加 `--apply`，写操作都只做预览。Methodology 写操作还要用 `--agent` 指定
执行动作的 agent；本篇教程用 `--agent reader`。这个名字只用于署名：**你**的
操作由你在 `--quote`、`--authorization` 或 Web UI 点击中给出的原话授权。只有你
能做的操作标为 **你的操作**。

样例是独立项目：它的 plan、exec plan、evidence、result 和 analysis 都由项目状态
目录下的 SQLite 承载，而不是放在 vault 里。`expnote methodology doc edit` 替换
plan、exec-plan 或 analysis 的正文（plan 和 exec-plan 只在 draft 时可改；
analysis 除非 frozen 否则可改）；Web UI 的 **Edit** 按钮做同样的事。`ev
publish` 和 `res publish` 写 evidence 和 result 正文。它们接收的正文都**不含**
`---` 前置信息块。`--expected-sha256` 是文档当前的 `sha256`；过期的值会以
`CONFLICT` 拒绝，所以写操作不会覆盖更新的版本。下面的 `sha` 和 `ev_sha` 辅助
函数读取这些哈希。
```

## 从样例开始

用一次性主目录，避免碰到真实配置或数据：

```bash
T=$(mktemp -d)
export EXPNOTE_DATA_HOME="$T/data"
export EXPNOTE_CONFIG_HOME="$T/config"

expnote demo init
expnote methodology status --project ppo

PROJECT_DIR="$EXPNOTE_DATA_HOME/expnote/research/projects/ppo"
IMAGES="$PROJECT_DIR/images"
EVIDENCE="$PROJECT_DIR/evidence"

sha() {
  expnote methodology doc show "$1" --project ppo --json \
    | python -c 'import sys,json; print(json.load(sys.stdin)["data"]["sha256"])'
}
ev_sha() {
  expnote ev label show "$1" --project ppo --json \
    | python -c 'import sys,json; print(json.load(sys.stdin)["data"]["ev"]["sha256"])'
}
```

```console
$ expnote demo init
sample ready: …/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
$ expnote methodology status --project ppo
Adoption: not adopted
Rulings: inForce=2, proposed=1, pendingTexts=1
Decisions: open=1, decided=0, review=1, agentDefault=0
Questions: open=1
Risks: open=1
Batches: open=0, uninstructed=0
```

样例状态位于 `$EXPNOTE_DATA_HOME/expnote/research/projects/ppo`
（`profile.md`、`images/`、`evidence/`、`ops/`）。没有 vault。这一轮循环的起始
状态是：

| 对象 | 起始状态 |
| --- | --- |
| `Blueprint` | v1 已批准；修订 2（write-up 步骤 + longer-runs 步骤）在等待 |
| `DSN-0002` | 开放：*Which arm does the next comparison run?*（推荐 `eps3`，另一个是 `klpen`） |
| `DSN-0001` | 在已确认的 `RES-PLAN-001` 之后处于审阅中 |
| `PLAN-002` | 草稿 `DOC-0009` *Clip epsilon ablation*，已链接到 `DSN-0002` 并记录预测 |
| `PPO-DEC-0004` | 为 `PLAN-002` 提议的计划批准 decision |
| `RES-PLAN-001` | 已确认；`EV--PLAN-001` 已标注 |
| Glossary | `TERM-0001` 项目级；`TERM-0002`/`TERM-0003` topic 级，全部是提议中 |

在另一个终端启动 Web UI，并记住这些基础地址：

```bash
expnote web --demo
```

- Research UI：`http://127.0.0.1:8765/research/#/p/ppo`
- Run Registry：`http://127.0.0.1:8765/#/collections`

## 第 1 步 —— Blueprint：批准等待中的 v2 提案

**为什么：** `Blueprint` 是整个研究的路线图，已批准的版本是不可变快照。agent
可以提议修订，但只有你能把它变成下一个已批准版本。见
{doc}`../concepts/blueprint`。

**谁操作：** 提案由 agent 起草；**你的操作**是阅读 diff 并批准它。**Web UI：**
`#/p/ppo/methodology/blueprint`（等待中的 diff 带 **Approve** / **Reject** 按钮）。

```bash
expnote methodology blueprint show --project ppo
expnote methodology blueprint diff --to proposal --project ppo
expnote methodology blueprint approve --revision 2 \
  --quote "Approve Blueprint revision 2; record the write-up and longer-runs steps." \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology blueprint diff --to proposal --project ppo
Blueprint diff: version 1 -> proposal revision 2
2 added, 0 removed, 0 moved, 1 reworded, 0 state changed, 0 records changed; 6 unchanged
- update-rule: reworded
    from: Clipped surrogate against the TRPO step [compare/objective, under_review] …
    to: Clipped surrogate against the TRPO step [compare/objective, under_review] The first comparison runs the clipped surrogate against the …
- write-up: added
    to: Write the comparison note [tune/evidence, missing] Write one note that reads both arms against the stated KL target.
- longer-runs: added
    to: Longer runs with a drifting clip range [tune/objective, postponed] Re-run the clipped arm on longer runs and watch whether the clip range drifts from the trust region.
$ expnote methodology blueprint approve --revision 2 ... --apply
{"applied": true, "blueprint": {"approvedVersion": 2, "basedOnVersion": 1, "seq": 2, "status": "approved", "versionId": 2}, "revision": 2, "status": "approved", "version": 2, ...}
```

批准会原样保存等待中的修订；如果另一个提案替换了修订 2，命令会拒绝，而不是
批准错误的那份。

## 第 2 步 —— Question / Methodology：决定 DSN-0002 并同意一个 Glossary 术语

**为什么：** 设计选择属于你，而不是 agent。回答连同你自己的原话和选中的选项
一起记录，这样 plan 和 readout 可以指向它。项目的 Glossary（`TERM-` 记录）
固定共享措辞；它不是文档里的术语列表。见
{doc}`../concepts/methodology-records` 和 {doc}`../concepts/glossary-terms`。

**谁操作：** 选项由 agent 提议；**你的操作**是选择其中一个并同意一个 glossary
定义。**Web UI：** decision 在 `#/p/ppo/methodology` 和 `#/p/ppo/m/DSN-0002`；
项目级术语在 `#/p/ppo/methodology` 的 Glossary 里。

```bash
expnote methodology decision answer DSN-0002 --option eps3 \
  --quote "Run the epsilon sweep over three clip ranges." \
  --agent reader --project ppo --apply
expnote methodology glossary agree TERM-0001 --expected-version 1 \
  --quote "Agree: the trust-region target is the mean KL the update is not meant to exceed." \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology decision answer DSN-0002 --option eps3 ... --apply
{"applied": true, "decision": {"answerText": "Run the epsilon sweep over three clip ranges.", "chosen": {"label": "eps3", "text": "An epsilon sweep over three clip ranges"}, "decidedBy": "user", "id": "DSN-0002", "status": "decided", "version": 2}, ...}
$ expnote methodology glossary agree TERM-0001 --expected-version 1 ... --apply
{"applied": true, "term": {"basisQuote": "Agree: the trust-region target is the mean KL the update is not meant to exceed.", "id": "TERM-0001", "level": "project", "status": "agreed", "term": "trust-region target", "version": 2}, ...}
```

```{note}
`TERM-0002`（"clip range"）和 `TERM-0003`（"KL-penalty variant"）是 topic 级
术语。CLI 只同意项目级术语；尝试运行
`expnote methodology glossary agree TERM-0002 --expected-version 1 --quote "Agree: clip range is the epsilon." --agent reader --project ppo --apply`
会以 `USAGE_BAD_OPTION: TERM-0002 is a term of topic
20260119_clip-vs-kl; the methodology glossary agrees project-level terms only`
拒绝。请改在 topic 页面
`#/p/ppo/methodology/topic/20260119_clip-vs-kl` 上同意 topic 术语。
```

## 第 3 步 —— Plan：编写 PLAN-002、提交它，并确认 PPO-DEC-0004

**为什么：** Plan 是预注册：在数据存在之前写明问题、范围、预测和读数。批准
受制于已经为 `PLAN-002` 对 `DSN-0002` 记录的现役检验链接和预测，以及一个已确认
的 plan 批准 decision。见 {doc}`../concepts/authorship`。

**谁操作：** 草稿由 agent（或你）写；**你的操作**是确认 `PPO-DEC-0004`。
**Web UI：** plan 在 `#/p/ppo/plan/PLAN-002`（draft 时可 **Edit**），decision
在 `#/p/ppo/decision/PPO-DEC-0004`。

`PLAN-002` 草稿已经有其他章节；修改第 3 节，让它记录选定的臂。把正文（不含
`---` 前置信息块）写到 `$T/plan2-body.md`：

```markdown
## 3. What to test

用户选择了 epsilon sweep（`eps3`，DSN-0002）。这个 sweep 在与基线相同的 seed
和更新预算上跑三个 clip 范围；KL-penalty 变体留作备选。
```

```bash
expnote methodology doc edit PLAN-002 --from "$T/plan2-body.md" \
  --expected-sha256 "$(sha PLAN-002)" \
  --note "Record the chosen eps3 arm" \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology doc edit PLAN-002 ... --apply
{"applied": true, "beforeSha256": "e06cf3…", "docId": "DOC-0009", "kind": "plan", "sha256": "16e65e…", "versionSeq": 3}
```

写出 `plan submit` 要绑定到 plan 的工作流契约，然后提交并确认 decision：

```bash
cat > "$T/contract.json" <<'JSON'
{
  "deliverables": [
    {
      "id": "sweep",
      "question": "Does the epsilon sweep keep the mean KL below the trust-region target with one fixed clip range?",
      "files": ["readout"],
      "criteria": "Mean KL below the trust-region target and mean return inside the baseline seed spread",
      "review": "user"
    }
  ]
}
JSON
expnote plan submit PLAN-002 --decision PPO-DEC-0004 \
  --workflow "$T/contract.json" --project ppo --apply
expnote decision set PPO-DEC-0004 --status confirmed \
  --authorization "Confirm PPO-DEC-0004: approve PLAN-002 to run the epsilon sweep." \
  --project ppo --apply
expnote plan list --project ppo
```

```console
$ expnote plan submit PLAN-002 --decision PPO-DEC-0004 --workflow "$T/contract.json" ... --apply
plan-submit  decisions.sqlite  [PLAN-002]
Submit 16e65eb6c0e3bf04e0f42e571ee198c96353cd05bfa73576134530926a5d4528
applied 2 change(s)
$ expnote decision set PPO-DEC-0004 --status confirmed ... --apply
decision-set  decisions.sqlite  [decision:PPO-DEC-0004]
-status: proposed
+status: confirmed
+confirmed_by: agent-for-user
+authorization: Confirm PPO-DEC-0004: approve PLAN-002 to run the epsilon sweep.
applied 2 change(s)
$ expnote plan list --project ppo
PLAN-001	closed	confirmed	TRPO vs PPO-clip baseline
PLAN-002	approved		Clip epsilon ablation
```

确认 decision 会激活提交并让 `PLAN-002` 变为 `approved`；不需要再单独跑
`plan advance --to approved`。`sweep` 交付物带 `review: "user"`，所以提交
Result 之前必须先提交它的证据标签；你在审阅 Result 时确认这些标签。

## 第 4 步 —— EXEC：冻结规则并绑定 Run

**为什么：** 执行阶段在读取数据之前冻结规则哈希，这样之后改规则不能悄悄改写
方法。Run 本身登记在 Run Registry 里；研究项目指向它们。EXEC 阶段是 plan 的成员，
不是一条 Run。

**谁操作：** exec 草稿和 Run 登记由 agent（或你）做；**你的操作**是确认
`PPO-DEC-0005` 里的规则摘要。**Web UI：** exec plan 在
`#/p/ppo/plan/PLAN-002`（或它的笔记页），decision 在
`#/p/ppo/decision/PPO-DEC-0005`。

创建 exec plan，然后编写它的规则摘要：

```bash
expnote new exec --plan PLAN-002 --stage S1 --title "Clip epsilon ablation" \
  --project ppo --apply
```

把正文（不含 `---` 前置信息块）写到 `$T/exec-body.md`：

```markdown
## 1. Stages

一个阶段：在与 PLAN-001 相同的玩具任务和 seed 集上，对 clip 范围 0.1、0.2 和
0.3 跑 epsilon sweep，然后渲染一个 evidence 页面及其附录。

## 2. Materials and commands

只用合成的玩具 run。两条新的 Run Registry 记录登记在 workspace ppo-runs 的
Runs topic "Clip epsilon ablation" 下。

## Rules summary (needs confirmation)

- **Arms**：epsilon sweep，clip 范围 0.1、0.2 和 0.3，seed 与更新预算同
  PLAN-001。
- **Verdict**：该 sweep 用一个固定 clip 范围让 mean KL 保持在 trust-region
  target 0.015 以下。
- **Deviation impact**：读标签之前发现跑坏的 run 记为一条 deviation。

## 3. Risks and resources

只用合成玩具任务；没有真实训练 run。
```

```bash
expnote methodology doc edit PLAN-002-S1 --from "$T/exec-body.md" \
  --expected-sha256 "$(sha PLAN-002-S1)" \
  --note "Author the S1 rules summary" \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology doc edit PLAN-002-S1 ... --apply
{"applied": true, "beforeSha256": "974cf9…", "docId": "DOC-0010", "kind": "plan", "sha256": "2d2a36…", "versionSeq": 2}
```

确认规则、冻结阶段、冻结检查清单并启动 plan：

```bash
expnote decision new --title "Confirm the rules summary of PLAN-002 S1" \
  --layer engineering \
  --decided "Freeze the S1 execution rules as summarized in the exec plan." \
  --reason "The rules hash freezes the sweep rules before the synthetic runs are read." \
  --plans PLAN-002 --targets "exec--PLAN-002 Clip epsilon ablation" \
  --project ppo --apply
expnote decision set PPO-DEC-0005 --status confirmed \
  --authorization "Confirm the PLAN-002 S1 rules summary and freeze it." \
  --project ppo --apply
expnote exec freeze PLAN-002-S1 --rules-decision PPO-DEC-0005 \
  --no-quiet --project ppo --apply
cat > "$T/checklist.json" <<'JSON'
{"PLAN-002-S1": {"deliverables": ["sweep"]}}
JSON
expnote plan checklist PLAN-002 --from-file "$T/checklist.json" \
  --project ppo --apply
expnote plan advance PLAN-002 --to running --no-quiet --project ppo --apply
```

```console
$ expnote exec freeze PLAN-002-S1 --rules-decision PPO-DEC-0005 ... --apply
workflow  decisions.sqlite  [PLAN-002-S1]
exec freeze: PLAN-002-S1
applied 1 change(s)
$ expnote plan advance PLAN-002 --to running ... --apply
workflow  decisions.sqlite  [PLAN-002]
plan advance: PLAN-002
applied 1 change(s)
```

现在在 `ppo-runs` 工作区里，合集 `default` 下一个新的 **Runs topic**
"Clip epsilon ablation" 下登记两条明显合成的 Run。这是 Run Registry 的 topic，
不是 Methodology 讨论 topic。

```bash
expnote topic add "Clip epsilon ablation" --workspace ppo-runs \
  --collection-id default --summary "Synthetic epsilon sweep for PLAN-002" --json
expnote run add --workspace ppo-runs --collection-id default \
  --topic "Clip epsilon ablation" --run-id t2p-eps3-s1 \
  --purpose "Synthetic epsilon sweep, clip range 0.1, seed 1" --status running \
  --meta arm=eps3 --meta seed=1 --meta synthetic=true
expnote run add --workspace ppo-runs --collection-id default \
  --topic "Clip epsilon ablation" --run-id t2p-eps3-s2 \
  --purpose "Synthetic epsilon sweep, clip range 0.1, seed 2" --status running \
  --meta arm=eps3 --meta seed=2 --meta synthetic=true
expnote exec advance PLAN-002-S1 --to running \
  --run t2p-eps3-s1 --run t2p-eps3-s2 --no-quiet --project ppo --apply
expnote run update t2p-eps3-s1 --workspace ppo-runs --status finished \
  --result "Mean return 3.74; mean KL 0.009 (synthetic)" \
  --relation "Same toy task and budget as PLAN-001 baseline"
expnote run update t2p-eps3-s2 --workspace ppo-runs --status finished \
  --result "Mean return 3.70; mean KL 0.013 (synthetic)" \
  --relation "Same toy task and budget as PLAN-001 baseline"
```

```console
$ expnote topic add "Clip epsilon ablation" ... --json
{"collection_id": "default", "id": "topic_a81c638d92a8", "summary": "Synthetic epsilon sweep for PLAN-002", "title": "Clip epsilon ablation"}
$ expnote exec advance PLAN-002-S1 --to running --run t2p-eps3-s1 --run t2p-eps3-s2 ... --apply
workflow  decisions.sqlite  [PLAN-002-S1]
exec advance: PLAN-002-S1
applied 1 change(s)
$ expnote run update t2p-eps3-s2 --workspace ppo-runs --status finished ...
{"id": "t2p-eps3-s2", ..., "result": "Mean return 3.70; mean KL 0.013 (synthetic)", "status": "finished", ...}
```

`exec advance --run` 绑定时 Run 必须是 `running`，所以先把它们登记为
`running`，绑定，再标为 `finished`。在 Run Registry 里打开
`#/run/t2p-eps3-s1`、`#/run/t2p-eps3-s2`、新的 Runs topic
`#/topic/topic_a81c638d92a8`（id 由 `topic add` 打印）以及合集
`#/collection/default`。

该阶段保持 `running`，直到第 5 步登记并标注它的证据；`exec advance --to done`
会拒绝还有未登记证据的阶段。

## 第 5 步 —— EV + RES：发布并标注 Evidence，然后审阅 Result

**为什么：** `Evidence` 是一个阶段的观察；标签在完整读解之前记下图看起来怎样，让
解读显式化。`Result` 是单个 Plan 的判定；你审阅并确认它或退回它。见
{doc}`../concepts/evidence-result-analysis`。

**谁操作：** EV 和 RES 正文由 agent（或你）写；**你的操作**是审阅
RES，同时也就确认了标签。标签由 agent 填写并提交，引用你的原话（如本例）或委托打标签的
已确认 decision；你也可以自己填。**Web UI：** evidence 在
`#/p/ppo/ev/EV--PLAN-002%20Epsilon%20sweep%20readout`，result 在
`#/p/ppo/note/RES--PLAN-002%20Epsilon%20sweep%20readout`，exec plan 在
`PLAN-002` 页面上。

创建 evidence 页面及其附录，然后写出合成输出文件并发布两份正文：

```bash
expnote new ev --plan PLAN-002 --exec PLAN-002-S1 --title "Epsilon sweep readout" \
  --project ppo --apply
# 写一个小的合成 SVG 到 "$IMAGES/eps3-kl.svg"，以及 readout 数据：
cat > "$EVIDENCE/eps3.json" <<'JSON'
{"mean_return": [3.74, 3.70], "mean_kl": [0.009, 0.013]}
JSON
```

把带端点表、图嵌入、空标签表和观察的 `$T/ev.md` 写好，以及 `$T/appendix.md`
（含对应的 run 身份表和端点表）；确切正文在 `docs/examples/research.sh` 里。
然后发布两者，登记输出文件并绑定两条 run：

```bash
EV="EV--PLAN-002 Epsilon sweep readout"
expnote ev publish "$EV" --from-file "$T/ev.md" \
  --expected-sha256 "$(sha "$EV")" --project ppo --apply
APPENDIX="appendix--EV--PLAN-002 Epsilon sweep readout"
expnote ev publish "$APPENDIX" --from-file "$T/appendix.md" \
  --expected-sha256 "$(sha "$APPENDIX")" --project ppo --apply
cat > "$T/outputs.json" <<'JSON'
{"sweep": {"readout": "evidence/eps3.json"}}
JSON
expnote ev register "$EV" --exec PLAN-002-S1 \
  --from-file "$T/outputs.json" --project ppo --apply
```

```console
$ expnote ev publish "$EV" --from-file "$T/ev.md" --expected-sha256 "$(sha "$EV")" ... --apply
Publish document
replace  EV-PLAN-002-1  [published-body]
figures: ["images/eps3-kl.svg"]
runs: ["t2p-eps3-s1", "t2p-eps3-s2"]
applied 2 change(s)
$ expnote ev register "$EV" --exec PLAN-002-S1 --from-file "$T/outputs.json" ... --apply
ev register: PLAN-002, record-a295e027d7a05cde811c2002e6a09f42
applied 1 change(s)
```

阅读标签表，填写每一行，然后提交：

```bash
expnote ev label set "$EV" --row "eps3 seed 1" \
  --value "Reading=mean KL 0.009, below target" \
  --authorization "The figure is synthetic; label seed 1 mean KL below target." \
  --expected-sha256 "$(ev_sha "$EV")" --no-quiet --project ppo --apply
expnote ev label set "$EV" --row "eps3 seed 2" \
  --value "Reading=mean KL 0.013, below target" \
  --authorization "The figure is synthetic; label seed 2 mean KL below target." \
  --expected-sha256 "$(ev_sha "$EV")" --no-quiet --project ppo --apply
expnote ev label commit "$EV" \
  --authorization "I have labelled both synthetic sweep rows; mark the evidence labelled." \
  --expected-sha256 "$(ev_sha "$EV")" --no-quiet --project ppo --apply
```

```console
$ expnote ev label set "$EV" --row "eps3 seed 1" ... --apply
edit-row  EV-PLAN-002-1  [label-row:eps3 seed 1]
-| eps3 seed 1 |  |
+| eps3 seed 1 | mean KL 0.009, below target |
applied 2 change(s)
$ expnote ev label commit "$EV" ... --apply
ev label commit: record-a295e027d7a05cde811c2002e6a09f42
applied 1 change(s)
```

该阶段现在可以完成了。然后创建 Result、发布其正文、提交它，并作为用户确认它：

```bash
expnote exec advance PLAN-002-S1 --to done --no-quiet --project ppo --apply
expnote new res --plan PLAN-002 --title "Epsilon sweep readout" \
  --project ppo --apply
expnote res publish RES-PLAN-002 --from-file "$T/res.md" \
  --expected-sha256 "$(sha "RES--PLAN-002 Epsilon sweep readout")" --project ppo --apply
expnote res submit RES-PLAN-002 --deviation-impact none --no-quiet \
  --project ppo --apply
expnote res review RES-PLAN-002 --verdict pass \
  --authorization "Pass the synthetic epsilon sweep readout; the pre-registered verdict holds." \
  --no-quiet --project ppo --apply
```

```console
$ expnote exec advance PLAN-002-S1 --to done ... --apply
workflow  decisions.sqlite  [PLAN-002-S1]
exec advance: PLAN-002-S1
applied 1 change(s)
$ expnote res submit RES-PLAN-002 --deviation-impact none ... --apply
res submit: RES-PLAN-002, PLAN-002
applied 1 change(s)
$ expnote res review RES-PLAN-002 --verdict pass ... --apply
res review: RES-PLAN-002, PLAN-002
applied 1 change(s)
```

`res submit` 把 Result 移到 `first-read`，把 Plan 移到 `read-out`；
`res review --verdict pass` 同时确认 Result 和 Plan。

## 第 6 步 —— Finding 和 Analysis：关闭 PLAN-002，再做综合

**为什么：** `Result` 的判定还不是对方法的后果。Finding 把有来源的具体论断带进
Decision 和 Ruling，而关闭闸门会拒绝仍有未收束 Finding 的 Plan。`Analysis` 是跨
已确认 Result 的可选综合；**是否写一份由你决定**。

**谁操作：** Finding 和 Analysis 草稿由 agent（或你）写；**你的操作**是解决
Finding 的后果、关闭 `PLAN-002`，并决定写这份总结 Analysis。**Web UI：**
Finding 在 `#/p/ppo/m/FND-0005`，Plan 在 `#/p/ppo/plan/PLAN-002`，Analysis 在
`#/p/ppo/note/Analysis--Clip%20epsilon%20sweep%20synthesis`。

先记录不带后果链接的 Finding，让你看到关闭闸门，然后把它链接到 `DSN-0002`
并关闭：

```bash
expnote methodology finding add --plan PLAN-002 \
  --statement "On the synthetic toy task, clip range 0.1 keeps mean KL below the 0.015 trust-region target for both seeds." \
  --grade toy \
  --source '{"kind":"plan-material","planPart":"result","target":"RES-PLAN-002"}' \
  --agent reader --project ppo --apply
expnote plan close PLAN-002 \
  --reason "Close after the confirmed epsilon sweep readout." \
  --authorization "Close PLAN-002; the synthetic readout is confirmed." \
  --project ppo --apply
expnote methodology link add FND-0005 supports DSN-0002 \
  --note "Supports keeping eps3 as the next arm." \
  --agent reader --project ppo --apply
expnote plan close PLAN-002 \
  --reason "Close after the confirmed epsilon sweep readout." \
  --authorization "Close PLAN-002; the synthetic readout is confirmed." \
  --no-quiet --project ppo --apply
```

```console
$ expnote methodology finding add ... --apply
{"applied": true, "finding": {"grade": "toy", "id": "FND-0005", "statement": "On the synthetic toy task, clip range 0.1 keeps mean KL below the 0.015 trust-region target for both seeds.", "status": "recorded", "supports": []}, ...}
$ expnote plan close PLAN-002 ... --apply
LOOP.FINDING_UNRESOLVED: PLAN-002 has unresolved Findings: FND-0005
  try: link each Finding to methodology or run expnote methodology finding no-consequence <finding> --reason <why> --apply
$ expnote methodology link add FND-0005 supports DSN-0002 ... --apply
{"applied": true, "link": {"dst": "DSN-0002", "rel": "supports", "src": "FND-0005", ...}}
$ expnote plan close PLAN-002 ... --apply
plan close: PLAN-002
applied 2 change(s)
```

现在用户决定跨两个已确认 Result 写一份总结 Analysis。`new analysis` 会拒绝任何
未确认的 Result：

```bash
expnote new analysis --title "Clip epsilon sweep synthesis" \
  --results RES-PLAN-001 --results RES-PLAN-002 --project ppo --apply
```

```console
$ expnote new analysis --title "Clip epsilon sweep synthesis" --results RES-PLAN-001 --results RES-PLAN-002 ... --apply
create  @docs/DOC-0014.md  [new-file]
+| [[RES--PLAN-001 Two-arm readout]] | [[PLAN-001--TRPO vs PPO-clip baseline]] | confirmed |
+| [[RES--PLAN-002 Epsilon sweep readout]] | [[PLAN-002--Clip epsilon ablation]] | confirmed |
applied 1 change(s)
```

把综合写成 Analysis 正文（不含 `---` 前置信息块）到 `$T/analysis-body.md`：
保留命令生成的 `Results compared` 表，并填好其他章节。命令还会给出每一节怎么写
（`how to write this page`）以及你添加过的写作要求，动笔前先读。

```markdown
# Clip epsilon sweep synthesis

## 1. Introduction

PLAN-001 比较了 TRPO 与 PPO-clip，PLAN-002 扫描了 PPO-clip 的 clip 范围。本页回答：
这次扫描是否改变下一次比较应如何解读 trust-region target？没有改变：两轮循环里
mean KL 都低于目标。

**Results compared**

| Result | Plan | Verdict/status |
|---|---|---|
| [[RES--PLAN-001 Two-arm readout]] | [[PLAN-001--TRPO vs PPO-clip baseline]] | confirmed |
| [[RES--PLAN-002 Epsilon sweep readout]] | [[PLAN-002--Clip epsilon ablation]] | confirmed |

## 2. Preliminary

### 2.1 名称与符号

| 名称或符号 | 含义 |
|---|---|
| $\bar D$ | 一次 policy 更新的 mean KL，见式 (1) |
| trust-region target | 预注册的 $\bar D$ 上限 |

### 2.2 公式

$$
\bar D = \mathbb E_t\left[\mathrm{KL}\left(\pi_{\rm old}(\cdot\mid s_t)\,\Vert\,\pi_{\rm new}(\cdot\mid s_t)\right)\right] \tag{1}
$$

## 3. Main Conclusion

trust-region target 是一个稳定的预注册阈值：换算法、换 clip 范围时它都成立。两个
Result 都是合成的玩具读数，所以这里只描述这些 run。

### 3.1 换算法时目标成立

PPO-clip 保持在 TRPO 的 seed 波动范围内，$\bar D$ 低于目标（RES-PLAN-001）。

### 3.2 换 clip 范围时目标成立

eps3 sweep 同样让 $\bar D$ 保持在目标以下（RES-PLAN-002）。它只覆盖一个 clip 范围。

## 4. Discussion and Future Work

### 4.1 对已有方法的影响

结果支持让 `DSN-0001` 和 `DSN-0002` 保持已决定，并把下一臂结果记录到 Blueprint
（修订 3）上。`RSK-0001` 仍未关闭：固定 clip 范围在更长的 run 上仍可能漂移。

### 4.2 未决问题

固定 clip 范围在更长的 run 上会不会漂移出 trust region？下一轮循环用 `QST-0003`
检验。

## 5. Appendix

没有补充。

## 6. Changes

- 第一版。
```

```bash
expnote methodology doc edit "Analysis--Clip epsilon sweep synthesis" \
  --from "$T/analysis-body.md" \
  --expected-sha256 "$(sha "Analysis--Clip epsilon sweep synthesis")" \
  --note "Write the cross-Result synthesis" \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology doc edit "Analysis--Clip epsilon sweep synthesis" ... --apply
{"applied": true, "beforeSha256": "d51408…", "docId": "DOC-0014", "kind": "analysis", "sha256": "785d47…", "versionSeq": 2}
```

然后把它读回来：

```bash
expnote methodology doc show "Analysis--Clip epsilon sweep synthesis" \
  --project ppo --lines 1:10
```

```console
$ expnote methodology doc show "Analysis--Clip epsilon sweep synthesis" --project ppo --lines 1:10
{
  "doc_id": "DOC-0014",
  "file_key": "@docs/DOC-0014.md",
  "text": "1: ---\n2: schema: 3\n3: type: research-analysis\n...\n10: ## 1. Introduction\n...",
  "versionSeq": 2
}
```

**EV、RES 和 Analysis 各自的用途：**

| | Evidence (EV) | Result (RES) | Research Analysis |
| --- | --- | --- | --- |
| 范围 | 一个 EXEC 阶段 | 一个 Plan 循环 | 跨多个已确认 Result |
| 谁来写 | agent 渲染并登记 | agent 编写并提交 | 只有用户决定时 agent 才起草 |
| 必需的用户操作 | 没有单独的动作：随 Result 一起确认标签 | **审阅并确认或退回** | **决定是否真的写一份** |
| 状态 | `rendered` → `labelled` 或 `label-na` | `draft` → `first-read` → `confirmed` | Overview 文档状态 |
| 命令 | `expnote new ev --plan PLAN --exec EXEC --title "..." --apply` | `expnote new res --plan PLAN --title "..." --apply` | `expnote new analysis --title "..." --results RES-A --results RES-B --apply` |
| 供给 | 给一个阶段的已标注观察 | Plan 的判定和被检验的 Decision | 方法论变更与下一轮 |

`EV--PLAN-002 Epsilon sweep readout` 是阶段层面带标签的观察。
`RES-PLAN-002` 是一个 Plan 对照其预注册预测的判定，由你审阅并确认。Analysis 是
由用户决定、跨 `RES-PLAN-001` 和 `RES-PLAN-002` 的综合。见
{doc}`../concepts/evidence-result-analysis`。

## 第 7 步 —— 反馈：审阅 Decision、Blueprint v3、下一轮

**为什么：** 循环只有在它改变接下来发生什么时才有意义。已确认的 Result 把被
检验的 Decision 移到审阅中；你保持或修改它们，Blueprint 记录结果，下一轮或
Question 启动下一次循环。

**谁操作：** agent（或你）起草反馈记录；**你的操作**是回答审阅中的 Decision 并
批准 Blueprint 修订 3。**Web UI：** Decision 在 `#/p/ppo/methodology` 和
`#/p/ppo/m/DSN-0001`、`#/p/ppo/m/DSN-0002`；Blueprint 在
`#/p/ppo/methodology/blueprint`；轮次和 Question 在
`#/p/ppo/methodology/topic/20260119_clip-vs-kl` 和 `#/p/ppo/m/QST-0003`。

两个 Plan 检验的两个 Decision 都处于 `review`。用你自己的话分别回答；选择同一个
选项就保持它：

```bash
expnote methodology decision answer DSN-0001 --option clip \
  --quote "Keep the clipped surrogate as the update rule; the toy result supports it." \
  --agent reader --project ppo --apply
expnote methodology decision answer DSN-0002 --option eps3 \
  --quote "Keep eps3; the synthetic sweep stayed below the KL target." \
  --agent reader --project ppo --apply
```

导出已批准的 Blueprint，编辑结果触及的步骤（在 `next-arm` 上 settle
`DSN-0002`，并在 sweep readout 之后改写 `klpen-variant` 的措辞），然后提议并
批准修订 3：

```bash
expnote methodology blueprint export-template --out "$T/blueprint.yml" --project ppo
# 编辑 $T/blueprint.yml：next-arm 的 title/summary/records（settle DSN-0002），并
# 在 epsilon sweep readout 之后改写 klpen-variant 的措辞。
expnote methodology blueprint propose "$T/blueprint.yml" --agent reader \
  --reason "Record the confirmed PLAN-002 epsilon sweep outcome on the next-arm step." \
  --project ppo --apply
expnote methodology blueprint approve --revision 3 \
  --quote "Approve Blueprint revision 3; record the confirmed epsilon sweep outcome." \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology blueprint propose "$T/blueprint.yml" --agent reader ... --apply
Proposed Blueprint revision 3 (stored, waiting for approval).
Blueprint diff: version 2 -> proposal revision 3
0 added, 0 removed, 0 moved, 2 reworded, 2 state changed, 1 records changed; 6 unchanged
- update-rule: state changed
    from: Clipped surrogate against the TRPO step [compare/objective, under_review]
    to: Clipped surrogate against the TRPO step [compare/objective, settled]
- klpen-variant: reworded
    from: Adaptive KL-penalty variant [tune/tuning, postponed] Try the adaptive KL-penalty variant once the next arm is chosen.
    to: Adaptive KL-penalty variant [tune/tuning, postponed] Try the adaptive KL-penalty variant after the epsilon sweep readout.
- next-arm: reworded, state changed, records changed
    from: Choose the next arm [tune/tuning, open] Pick between an epsilon sweep and the adaptive KL-penalty variant for the follow-up run.
    to: Choose and run the next arm [tune/tuning, settled] Run the epsilon sweep over three clip ranges and check mean KL against the trust-region target; PLAN-002 confirmed the …
$ expnote methodology blueprint approve --revision 3 ... --apply
{"applied": true, "blueprint": {"approvedVersion": 3, "basedOnVersion": 2, "seq": 3, "status": "approved", "versionId": 3}, "revision": 3, "status": "approved", "version": 3, ...}
```

用你的话关闭当前轮次，打开下一轮，并为 longer-runs 步骤提出 Question：

```bash
expnote methodology round close --topic 20260119_clip-vs-kl \
  --quote "Close round 1; the epsilon sweep owned the next arm." \
  --note "PLAN-002 confirmed the synthetic eps3 readout." \
  --agent reader --project ppo --apply
expnote methodology round open --topic 20260119_clip-vs-kl --mode documents \
  --note "Next cycle: test whether longer runs drift the clip range." \
  --project ppo --apply
expnote methodology question new \
  --text "Does a fixed clip range drift from the trust region on longer runs?" \
  --raised-in 20260119_clip-vs-kl --step longer-runs \
  --agent reader --project ppo --apply
expnote methodology link add QST-0003 depends-on DSN-0001 \
  --note "Longer-run drift test builds on the chosen clipped update rule." \
  --agent reader --project ppo --apply
```

```console
$ expnote methodology round close --topic 20260119_clip-vs-kl ... --apply
"round": {"close_note": "PLAN-002 confirmed the synthetic eps3 readout.", "round_no": 1, "status": "closed", ...}
warning: EXPORT_DIR_UNSET: the round is closed and no export directory is set; run `expnote methodology export --apply` after `export-dir --set`
$ expnote methodology round open --topic 20260119_clip-vs-kl --mode documents ... --apply
{"round": {"mode": "documents", "open_note": "Next cycle: test whether longer runs drift the clip range.", "round_no": 2, "status": "open", ...}}
$ expnote methodology question new ... --apply
{"applied": true, "question": {"id": "QST-0003", "raisedIn": ["20260119_clip-vs-kl"], "status": "open", ...}}
$ expnote methodology link add QST-0003 depends-on DSN-0001 ... --apply
{"applied": true, "link": {"dst": "DSN-0001", "rel": "depends-on", "src": "QST-0003", ...}}
```

```{note}
没有设置导出目录时，`round close` 会警告 `EXPORT_DIR_UNSET`。轮次仍然关闭；如果
你想要导出包，用 `expnote methodology export-dir --set DIR --apply` 设置目录，再运行
`expnote methodology export --apply`。
```

最后追踪下一臂 Decision 的链条，并确认两个库都一致：

```bash
expnote methodology trace DSN-0002 --project ppo
expnote methodology check --project ppo
expnote check --project ppo
```

```console
$ expnote methodology trace DSN-0002 --project ppo
{
  "decision": {"answerText": "Keep eps3; the synthetic sweep stayed below the KL target.",
    "chosen": {"label": "eps3"}, "id": "DSN-0002", "status": "decided", ...},
  "findings": [{"id": "FND-0005", "rel": "supports", "status": "recorded", ...}],
  "plans": [{"id": "PLAN-002", "produced": ["FND-0005"], ...}],
  "raisedIn": [{"id": "20260119_clip-vs-kl", "kind": "topic"}],
  ...
}
$ expnote methodology check --project ppo
methodology check: clean
$ expnote check --project ppo
INFO LINK.ORPHAN_IMAGES images: images dir holds 2 files, 0 unreferenced inside the project
...
FAIL 0  WARN 0  INFO 1
```

用 `rm -rf "$T"` 清理一次性主目录。下一轮循环从新轮次和 `QST-0003` 开始；把
Blueprint 修订 3 当作下一次已确认 Result 之后要再次修订的路线图。

## 下一步

- {doc}`../concepts/research-loop`
- {doc}`../concepts/evidence-result-analysis`
- {doc}`../concepts/blueprint`
- {doc}`../concepts/authorship`
- {doc}`/guides/discussion-agent-guide`
