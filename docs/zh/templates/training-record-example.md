# run 记录示例

一条 run 记录就是五个字段，每个字段只干一件事。本页给出一条写完的记录和写出它的
命令。数字都是合成的。

| 字段 | 回答什么 | 放在哪 |
| --- | --- | --- |
| Purpose | 这条 run 为了什么，一句话，要具体 | run 记录 |
| Relation | 它和其他 run 的关系 | run 记录，用 `[[run_id]]` 链接 |
| Result | 一行头条指标，带评测范围 | run 记录 |
| Metadata | 复现它需要的每个键值 | run 记录，按类型写 |
| Analysis | 解读、比较、下一步 | run 记录，或一篇跨 run 文档 |

## 这条记录

```bash
expnote init --workspace example-runs
expnote collection add --workspace example-runs \
  --collection-id example --title "Example training"
expnote topic add "Two-arm baseline" --workspace example-runs --collection-id example
```

run 开始时创建：

```bash
expnote run add --workspace example-runs \
  --collection-id example --topic "Two-arm baseline" --run-id ex000001 \
  --purpose "Train arm A on the toy task, seed 1" \
  --relation "Baseline arm for the arm B comparison" \
  --status running \
  --meta algo=arm-a --meta env_id=toy-task --meta-json seed=1 \
  --json
```

结束时收尾：

```bash
expnote run update ex000001 --workspace example-runs \
  --status finished \
  --result "Mean return 3.75, 2 seeds, 200k steps" \
  --append-analysis "Return plateaus after roughly 120k steps. Arm B tracked it within the seed spread; the difference is not a result yet. Next: run seed 3 on both arms before reading anything into the gap. [[ex000002]]" \
  --meta-json total_steps=200000 \
  --json
```

run id 在多次更新中永远不变。`--append-analysis` 追加一段并保留旧文字；
`--analysis` 替换整个字段。

## 每个字段怎样算写好

- **Purpose** 写清被测的配置，而不是“做了什么事”：
  *“Train arm A on the toy task, seed 1”*，不是 *“training run”*。
- **Relation** 用 `[[run_id]]` 把 run 放进一条链里，Web UI 才能跟过去：
  *“Baseline arm for the arm B comparison”*。
- **Result** 只有一行，只有最终头条指标：不写原因、不写比较。
  *“Mean return 3.75, 2 seeds, 200k steps”* 说清了测了什么、在什么范围上测。
- **Metadata** 把每个超参都写成带类型的键值，绝不塞进散文。`--meta seed=1`
  会按需存成数字或字符串；要合并整个对象用
  `--metadata-json '{"algo":"arm-a","seed":1}'`。
- **Analysis** 承载解读、诊断、用 `[[run_id]]` 做的比较和下一步。解释“为什么”的内容
  都属于这里，绝不属于 Result。
- **Status** 在 run 结束时明确设成 `finished` 或 `failed`。已报告结果的 run 不该停在
  `running`。

## 一篇跨 run 分析文档

比较一旦超出一个字段的容量，就写文档：

```bash
expnote doc add --workspace example-runs --collection-id example \
  --doc-id two-arm-summary --title "Two-arm summary" \
  --run-id ex000001 --run-id ex000002 \
  --body "Both arms share the task and the seed set." --json

expnote doc link two-arm-summary ex000001 --workspace example-runs \
  --role baseline --note "arm A, seeds 1 and 2" --json

expnote doc update two-arm-summary --workspace example-runs \
  --append-body "{{ chart:returns }}" --json
```

正文是 Markdown；`[[run_id]]` 会变成链接，`{{ chart:<id> }}` 占位符渲染成只在 Web 端
出现的图。图表定义和它的 CSV 数据放在工作区里、文档旁边：

```text
<workspace-dir>/doc-assets/two-arm-summary/
  charts.json
  returns.csv
```

```json
[
  {
    "id": "returns",
    "title": "Mean return by step",
    "type": "series",
    "source": "returns.csv",
    "x": "step",
    "y": ["arm_a", "arm_b"],
    "max_points": 2000
  }
]
```

`returns.csv` 里每个你点名的键都要有一列：

```text
step,arm_a,arm_b
0,0.00,0.00
20000,0.90,0.80
120000,3.60,3.55
200000,3.75,3.72
```

## 读回来

```bash
expnote run show ex000001 --workspace example-runs --field purpose --json
expnote run query --workspace example-runs --status finished \
  --where "metadata.seed = 1" --order-by updated_at DESC --json
expnote run status running --workspace example-runs --json
```

查事实要走 expnote 查 SQLite，不要 grep 生成的 Markdown。

## 交接之前

```bash
expnote validate --workspace example-runs --json
```

`ok: false` 会点出问题：有 run 停在 `running`、topic 声明的必需 metadata 某个 run
缺了，或者有投影冲突。修好记录再跑一次。

## 参见

- 这些字段渲染成的页面：{doc}`../guides/web-ui-runs`。
- 命令集合：{doc}`../reference/cli`。
- 与它配套的研究笔记：{doc}`plan-exec-evidence-result`。
