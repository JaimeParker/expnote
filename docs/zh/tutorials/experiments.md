(zh-tutorial-experiments)=

# 记录实验与 benchmark

这篇教程讲 expnote 独立的那一半：**实验登记库**和它的 **benchmark 矩阵**。run、
topic、分析文档以及任务 × 算法表都存在同一个 SQLite 工作区里，你可以查询、对比、
校验和打包它。如果你只需要一份可查询的实验记录，就停在这一层。

**适合谁：** 记录实验的人，以及负责登记实验的 agent。
**用时：** 10–15 分钟。

你可以用两分钟浏览已经建好的这一层，也可以一步一步自己搭出同样的东西。两条路径
最终得到同一批记录。

```{note}
内置样例里的内容全部是**合成数据**。四条 run 都带 `"synthetic": "true"` 标记，
曲线只呈现两种更新规则的教科书形状，分析文档里也写明了这一点。玩具数字只用来
走通流程，说明不了任何真实训练的结果。
```

## 几个组成部分

- **工作区（workspace）** —— 一个目录里的 SQLite 数据库（`expnote.sqlite`）、
  它的 `events.jsonl` 审计日志和 `config.toml`。用 `--workspace NAME` 选择已注册的
  工作区。
- **合集（Collection）** —— 一组有名字的主题，最外层的分组。`expnote init` 会自动创建合集
  `default`。
- **Topic** —— 把回答同一个问题的 run 分到一组，例如 *Two-arm baseline*。
- **Run** —— 一条训练或评估记录：purpose、与其他 run 的 relation、一行结果、
  analysis、带类型的 metadata，以及手动维护的 status。
- **分析文档** —— 跨 run 的笔记，正文存在 SQLite 里；图表读取工作区
  `doc-assets/` 目录下的 CSV 序列。
- **Benchmark** —— 任务 × 算法矩阵。每个单元格放一条 run；没有 run 的单元格一眼
  就能看出是空的。

这里出现的数据，在 {doc}`../concepts/records-and-stores` 和
{doc}`../concepts/run-registry` 里按记录逐项说明。

## 快速路径：内置样例

`expnote demo init` 会把样例写进你的数据主目录，并注册项目 `ppo` 和工作区
`ppo-runs`：

```console
$ expnote demo init
sample ready: <data home>/expnote/demos/trpo-to-ppo
project: ppo  workspace: ppo-runs
next: expnote check --project ppo ; expnote web --demo
```

工作区里有四条已完成的 run 和一份分析文档：

```console
$ expnote validate --workspace ppo-runs
{"ok": true, "counts": {"topics": 1, "runs": 4, "artifacts": 0, "benchmarks": 1}, "projection_conflicts": [], "stale_running_runs": [], "missing_required_metadata": []}
```

`validate` 是只读的。它统计 topic、run、artifact 和 benchmark，并报告长期停在
`running` 的 run、缺失的必需 metadata，以及旧版投影冲突。`"ok": true` 且各列表为
空，说明登记库是自洽的。

看一条 run 和 benchmark 矩阵：

```console
$ expnote run show t2p-trpo-s2 --workspace ppo-runs
$ expnote benchmark matrix trpo-vs-ppo --workspace ppo-runs
                TRPO         PPO-clip    Adaptive-KL
Toy locomotion  t2p-trpo-s2  t2p-ppo-s2  —
Adaptive-KL     —            —           —
```

`—` 表示该格还是空的。*Toy locomotion* 这一行链上了 TRPO 和 PPO-clip，Adaptive-KL
这一列还没有 run —— 这正是矩阵的用途：它直接告诉你哪一组比较还缺东西。

最后在 Web UI 里同时打开这两半：

```console
$ expnote web --demo
expnote demo: <data home>/expnote/demos/trpo-to-ppo
expnote web: http://localhost:8765
```

把上面打印的地址加上这些 hash 逐个浏览：

- `#/collection/default` —— 合集和它下面的 topic *Two-arm baseline*。
- `#/run/t2p-ppo-s2` —— run 页面：purpose、relation、result、analysis，以及带类型
  的 metadata（`arm`、`seed`、`synthetic`）。
- `#/doc/t2p-analysis` —— *Two-arm analysis*，两张图分别由 `returns.csv` 和
  `kl.csv` 填充。
- `#/benchmarks`，再进 `#/benchmark/trpo-vs-ppo` —— 就是上面的矩阵，可交互；点已
  填充的单元格会跳到对应 run。

按 `Ctrl+C` 停止服务。`expnote demo reset` 会重建样例；`expnote demo remove` 会
删除它和它的注册信息。

## 从零搭建同一个工作区

用你自己的名字（`t2p-runs`）建工作区，样例就保持原样。先初始化并加 topic：

```bash
expnote init --workspace t2p-runs
expnote topic add "Two-arm baseline" --workspace t2p-runs --collection-id default \
  --summary "TRPO and PPO-clip on one toy task"
```

`init` 同时创建了合集 `default`；`expnote workspace list` 会打印后面画图需要的工作区
目录。

每个臂、每个 seed 登记一条 run。Result 只写一行主要指标，解释放在 Analysis 里；
每个 seed 单独一条 run：

```bash
expnote run add --workspace t2p-runs --collection-id default --topic "Two-arm baseline" \
  --run-id t2p-trpo-s1 --purpose "TRPO arm, seed 1" \
  --relation "Same toy task and update budget as the other arm." \
  --status finished --result "Synthetic final mean return" \
  --analysis "Synthetic data: the return curve follows the textbook shape of the trust-region update." \
  --meta arm=trpo --meta seed=1 --meta synthetic=true
```

对 `t2p-trpo-s2`、`t2p-ppo-s1`、`t2p-ppo-s2` 重复这条命令，改 `--run-id`、
`--purpose`、`--meta arm`/`--meta seed`，PPO 臂再换上对应的 analysis 措辞。从第二条
run 起，CLI 会提示可以用 `run add --from t2p-trpo-s1`；那只是关于复用 metadata 的
建议，不是错误。

搭建矩阵：先声明任务和三个算法，再把已完成的 run 链到对应单元格。

```bash
expnote benchmark add --workspace t2p-runs --benchmark-id trpo-vs-ppo \
  --title "TRPO vs PPO-clip" \
  --summary "Synthetic matrix: one task, two algorithms, one open cell"
expnote benchmark task add trpo-vs-ppo --workspace t2p-runs --title "Toy locomotion"
expnote benchmark algo add trpo-vs-ppo --workspace t2p-runs --title TRPO
expnote benchmark algo add trpo-vs-ppo --workspace t2p-runs --title PPO-clip
expnote benchmark algo add trpo-vs-ppo --workspace t2p-runs --title Adaptive-KL
expnote benchmark link trpo-vs-ppo t2p-trpo-s2 --workspace t2p-runs \
  --task "Toy locomotion" --algo TRPO
expnote benchmark link trpo-vs-ppo t2p-ppo-s2 --workspace t2p-runs \
  --task "Toy locomotion" --algo PPO-clip
expnote benchmark matrix trpo-vs-ppo --workspace t2p-runs
```

接着加跨 run 的分析文档。先把正文写到临时文件；`{{ chart:... }}` 是占位符，Web UI
在读取时才填入图表。

```bash
cat > /tmp/t2p-analysis.md <<'NOTE'
# Two-arm analysis (synthetic)

Both arms share the task, the network, and the seed set. The curves are
synthetic: they follow the textbook shape of each update rule.

## Return curve

{{ chart:returns }}

## Trust-region behaviour

{{ chart:kl }}
NOTE

expnote doc add --workspace t2p-runs --doc-id t2p-analysis --collection-id default \
  --title "Two-arm analysis" --body-file /tmp/t2p-analysis.md \
  --run-id t2p-trpo-s1 --run-id t2p-trpo-s2 \
  --run-id t2p-ppo-s1 --run-id t2p-ppo-s2
```

图表数据不在 SQLite 里，而在工作区目录中：

```bash
workspace_dir=$(expnote workspace list --json \
  | python -c 'import json,sys; print(next(w["workspace_dir"] for w in json.load(sys.stdin) if w["name"] == "t2p-runs"))')
assets="$workspace_dir/doc-assets/t2p-analysis"
mkdir -p "$assets"
printf 'step,trpo,ppo_clip\n0,0.00,0.00\n10000,0.35,0.30\n20000,0.92,0.95\n' > "$assets/returns.csv"
printf 'step,trpo,ppo_clip\n0,0.0000,0.0000\n10000,0.0120,0.0100\n20000,0.0070,0.0115\n' > "$assets/kl.csv"
cat > "$assets/charts.json" <<'JSON'
[
  {"id": "returns", "title": "Synthetic data: episode return (TRPO vs PPO-clip)",
   "type": "series", "source": "returns.csv", "x": "step",
   "y": ["trpo", "ppo_clip"]},
  {"id": "kl", "title": "Synthetic data: mean KL (TRPO vs PPO-clip)",
   "type": "series", "source": "kl.csv", "x": "step",
   "y": ["trpo", "ppo_clip"]}
]
JSON
```

每张图的 `source` 相对于该文档的资源目录；`x` 和 `y` 里的每一列都必须能解析成数字。
series 图不需要绘图库，序列过长时会自动降采样。只有在 `charts.json` 里定义过的
占位符，文档里才会显示对应图表。

检查结果，然后单独打开这个工作区：

```bash
expnote validate --workspace t2p-runs
expnote web --workspace t2p-runs --no-open
```

## 查询与对比

`run query` 接受受限的 `--where` 条件（作用于 run 列和 metadata），还有
`--order-by` 与 `--limit`。以样例为例：

```bash
expnote run query --workspace ppo-runs --where "metadata.arm = 'trpo'" \
  --order-by "id ASC"
```

它返回两条 TRPO 记录组成的 JSON 数组，每项都带 `id`、`purpose`、`status`、
`result`、`analysis`、`topic_title` 和 `metadata` 对象。同样的过滤条件可以回答
“这个臂所有已完成的 run”或“seed 为 2 的 run”这类问题。

逐字段对比两条 run：

```console
$ expnote run diff t2p-trpo-s2 t2p-ppo-s2 --workspace ppo-runs
Run A: t2p-trpo-s2
Run B: t2p-ppo-s2
Fields:
  purpose: 'TRPO arm, seed 2' -> 'PPO arm, seed 2'
  analysis: 'Synthetic data: the return curve follows the textbook shape of the trust-region update.' -> 'Synthetic data: the return curve follows the textbook shape of the clipped update.'
Metadata:
  arm: 'trpo' -> 'ppo'
```

按 status 的统计来自 `run stats`：

```console
$ expnote run stats --workspace ppo-runs
group (status)  count
finished  4
```

脚本需要解析输出时，给任何读取命令加 `--json`；信封格式见
{doc}`../reference/json-envelope`。

## 把工作区搬到另一台机器

工作区目录是自包含的。打包、复制归档，然后在需要的地方解包：

```bash
expnote workspace pack /tmp/t2p-runs.tar.gz --workspace t2p-runs
expnote workspace unpack /tmp/t2p-runs.tar.gz --workspace t2p-runs
```

`pack` 写出一个 `expnote.workspace.v1` 归档。`unpack` 会为新机器重写本地路径配置，
注册工作区，并把它设为激活工作区。`--obsidian-root`、
`--notes-dir`、`--docs-dir` 是给旧版投影用的；纯 Web 工作区不需要它们。各文件的
存放位置见 {doc}`../reference/storage-layout`。

## 下一步

- 继续读 {doc}`research`，在这些 run 之上加计划、证据和已确认的结论。
- {doc}`../guides/web-ui-runs` 说明每个 run 页面和图表控件。
- {doc}`../concepts/run-registry` 解释 status、软删除和索引方式；
  {doc}`../templates/training-record-example` 给出一条完整的 run 记录。
