# Run Registry Web UI

Run Registry 是 expnote 在 `/` 上提供的页面：一个 run 工作区的 SQLite 记录
（合集、topic、run、分析文档、benchmark 矩阵），带编辑控件和图表。Research Web UI
在旁边的 `/research/`（{doc}`web-ui-research`）。

```bash
expnote web --workspace ppo-runs              # 打开浏览器，地址是 /
expnote web --workspace ppo-runs --no-open    # 只打印地址
expnote web --workspace ppo-runs --detach --no-open
expnote web --restart                        # 停掉该端口的服务器，再重新启动
```

除非传入 `--host` 或 `--port`，服务器绑定 `127.0.0.1:8765`。页面直接读 SQLite，
浏览不会往 Markdown 里投影任何东西。

:::{note}
下面每条指令都是一个 hash 路由。改 hash 不会重载页面，所以地址栏是可靠的定位
方式：`/` 加上 `#/run/t2p-trpo-s1` 就是那条 run 的页面。
:::

## 外壳

两个区域在每个页面上都可见。

**侧边栏。** `Workspace` 列出四个登记表级视图：*Overview*、*All runs*、
*All docs*、*All benchmarks*。`Collections` 每个合集一个按钮，标题下面印着合集 id；
当前所在的按钮会高亮。

**工具栏。** *Back*（浏览器历史）、同样四个视图按钮、一个搜索框和一个状态筛选。
搜索框过滤 run 列表和文档列表；状态筛选（`running`、`finished`、`failed`）
作用于 run 列表。两者在回车或离开输入框时重新查询。

```{figure} /_static/img/ui-runs.svg
:alt: `/` 上 Run Registry 页面的示意：侧边栏的四个工作区视图、总览计数、包含 t2p-trpo-s1 与 t2p-ppo-s1 的 run 表、TRPO 与 PPO-clip 已填而 Adaptive-KL 仍为空的 trpo-vs-ppo benchmark 矩阵，以及 t2p-analysis 的图表卡片。
:width: 100%

示例工作区 `ppo-runs` 在页面上的样子：总览计数、run 表、还有一个空列的
benchmark 矩阵，以及一篇文档的图表。
```

## `#/` —— 总览

落地页回答“这个工作区里有什么”：

- 计数：多少个合集、多少个 benchmark，以及每种 run 状态一张卡片；
- 本地 W&B 图表缓存的大小，带一个 **Clear W&B cache** 按钮（只删缓存的图表数据，
  从不删记录）；
- 一个 *New runs per week* 条形列表，按 run 的创建日期统计；
- 每个合集一张卡片（标题、id、摘要），每个 benchmark 一张卡片。

点合集卡片打开 `#/collection/<id>`，点 benchmark 卡片打开 `#/benchmark/<id>`。

## `#/runs` —— 所有 run

所有活跃 run 一张表，搜索框和状态筛选都在这页生效。列是 `run`、`status`、
`purpose`、`relation`、`result`。run id 是详情页链接；`purpose`、`relation` 和
`result` 按行内 Markdown 渲染，所以 `[[other_run]]` 会变成链接，行内代码保留格式。

上面这些列是默认模板的。用了其他模板的 topic（{doc}`run-templates`）会带上自己的列、
状态标签和 benchmark 标题。当列表里的 run 全都用同一个模板时，列表采用该模板的列；
混合了多种模板的列表（例如 *All runs*）保持上面的默认列，而每个状态徽章仍然遵循
它自己那条 run 所用模板。

## `#/docs` —— 所有分析文档

`doc`、`collection`、`updated`。搜索框按标题和正文过滤。点一行打开 `#/doc/<id>`。

## `#/benchmarks` 与 `#/benchmark/<id>`

列表显示每个矩阵和它的更新时间。benchmark 页就是矩阵本身：一行一个 task，
一列一个 algorithm，格子里是关联的 run id，空单元格显示破折号。点格子打开那条
run。列宽可以拖动，宽度按 benchmark 记在浏览器里，所以宽矩阵下次打开还是可读的。

## `#/collection/<id>` —— 单个合集

合集头部重复 id 和摘要，然后是 *Topics* 网格（每个 topic 一张卡片）和这个合集级
分析文档的 *Docs* 表。

## `#/topic/<id>` —— 单个 topic

topic 页是按 topic 限定的 run 表，头部是 topic 标题和它所属的合集。想“这个想法
下的所有 run”而不带全工作区搜索时，就打开这页。

## `#/run/<id>` —— 单条 run

下面是默认 `ml-rl` 页面的区块。topic 用了其他模板（{doc}`run-templates`）时，页面显示
该模板列出的区块：例如机器人预设会增加*平台 / 硬件*（固定的 rig 版本）、*试验协议*、
*逐次试验结果*、带置信区间的*成功率*、*控制指标*、*影像与图表*和*数据与日志*，并把
Purpose 叫作*研究问题*。编辑表单里的 Purpose、Relation、Result、Analysis 文本框，
以及保存与 409 的行为，对所有模板都一样。如果页面指定的模板加载不了，会显示默认
页面并附一条说明。

`ml-rl` 的区块依次是：

| 区块 | 内容 |
| --- | --- |
| Purpose | 这条 run 为了什么；可点击的 `[[run_id]]` 引用 |
| Relation | 与其他 run 的关系，链接规则同上 |
| Result | 一行头条指标，带评测范围 |
| Metadata | 每个键值，`wandb_url` 显示为链接 |
| W&B Charts | 只有设置了 `metadata.wandb_url` 才出现 |
| TensorBoard Charts | 只有设置了 `metadata.tensorboard_dir` 才出现 |
| Analysis | 解读、比较和下一步 |
| Related Docs | 所有关联这条 run 的分析文档 |

关联文档会带出 `role` 和 `note` 列（如果文档记了的话），所以 run 页能显示某篇
文档*为什么*引用它。

### Edit → Save

**Edit** 把 Purpose、Relation、Result 和 Analysis 变成文本框；**Cancel** 回到
只读视图。**Save** 向 `/api/runs/<id>` 发一个 `PATCH`，把记录的 `updated_at`
作为 `expected_updated_at` 带上去：

- 成功时写 SQLite、往 `events.jsonl` 追加一条 `run.update` 审计事件、重绘页面，
  并丢弃已加载的图表数据；
- 冲突时（页面加载之后记录被改过）返回
  `409 Record changed since it was loaded. Refresh before saving.`，
  消息显示在按钮旁边，什么都没写。刷新页面，重做你的修改，再保存一次。

Metadata、模板字段、status 和 run 身份不在这页编辑，用 CLI：

```bash
expnote run update t2p-trpo-s1 --workspace ppo-runs --status finished \
  --result "Synthetic final mean return" --meta seed=1 --json
```

## `#/doc/<id>` —— 单篇分析文档

两部分：*Related Runs* 表（有 `role` 和 `note` 就一起显示）和文档 *Body*，按
Markdown 渲染，图表占位符解析成可交互的图。**Edit** 暴露标题和原始正文；
保存时用与 run 相同的乐观锁，所以期间在 CLI 里改过正文会得到上面那个 409，
而不是被覆盖。有记录版本的文档用**修改此版本**和**另存为新版本**代替**保存**；见
{doc}`web-ui-research`。

## 文档正文里的图表

正文在图形该出现的位置放一个占位符 `{{ chart:<chart_id> }}`：

```markdown
## Return curve

{{ chart:returns }}

## Trust-region behaviour

{{ chart:kl }}
```

占位符只在 Web 端有效，在 `expnote web` 里渲染。图表定义和数据放在文档旁边，
位于工作区目录下：

```text
<workspace-dir>/doc-assets/<doc_id>/
  charts.json
  returns.csv
  kl.csv
```

`charts.json` 是一组图表对象。`series` 图读 `.csv` 或 `.npz` 数据源，需要 `x` 和
`y`；`max_points` 通过对超长序列抽样保持渲染速度（图上会印 “N / M points”）：

```json
[
  {
    "id": "returns",
    "title": "Synthetic data: episode return",
    "type": "series",
    "source": "returns.csv",
    "x": "step",
    "y": ["trpo", "ppo_clip"],
    "max_points": 2000
  }
]
```

`python` 图是兜底方案：它指定一个 `script`、一个 `png` 和一个 `plotly` 文件；
脚本在资源目录里运行，必须同时写出两个输出，并有时间上限（`timeout_seconds`）。
只有 `python` 图显示 **Refresh** 按钮，因为只有重跑脚本才能改变它的输出；
`series` 图每次加载都重新读 CSV。

图表文件是普通的文件，由你自己写；`doc` 命令只负责正文，所以清单写好之后，
用 `expnote doc update <doc_id> --append-body "{{ chart:returns }}"`
把占位符加进去。

## run 页上的 W&B 图表

给 run 设置 `metadata.wandb_url`，run 页就多一个 **W&B Charts** 面板：

```bash
expnote run update t2p-ppo-s1 --workspace ppo-runs \
  --meta wandb_url=https://wandb.ai/<entity>/<project>/runs/<run_id> --json
```

- 有本地缓存时面板直接读缓存并显示 `cached` 标记；**Fetch live W&B charts**
  从 W&B 重新读这条 run、替换缓存，并报告拿到多少个指标组、抽样了多少行历史。
- 指标组会按组分画成小图：指标多的 run 得到每组一张小图，而不是一张拥挤的大图。
- **Compare runs** 在图表加载后出现，把你选中的几条 run 的 W&B 历史放在一起比较。
- 缓存大小和 **Clear W&B cache** 按钮在 `#/` 上。
- 画图需要可选的 `wandb` 依赖，以及本机能访问的 `wandb_url`；读不到时面板报告
  原因，而不是给一张空图。

`expnote sync wandb-status` 把存储的状态和 W&B 对比，加 `--apply` 可把建议状态写回。

## run 页上的 TensorBoard 图表

如果一条 run 的指标只存在于本地 TensorBoard event 文件里，把
`metadata.tensorboard_dir` 指向那个日志目录：

```bash
expnote run update t2p-trpo-s1 --workspace ppo-runs \
  --meta tensorboard_dir=/data/logs/t2p-trpo-s1 --json
expnote run update t2p-trpo-s1 --workspace ppo-runs \
  --unset-meta tensorboard_dir --json
```

- 这个路径必须能被运行 `expnote web` 的机器读到；另一台机器上的日志目录要先挂载
  或复制过来。
- 目录里直接放 event 文件（扁平结构）和放各阶段子目录（如 `offline/`、`online/`）
  两种都能读。如果父目录下有一个子目录的名字正好等于 run id，就读那个子目录，
  而不是展开整个批次。
- **Fetch TensorBoard charts** 每次都从磁盘重新读标量点，没有缓存，这一点与 W&B
  不同。超大的日志可以用 `?samples=50000` 限制标量数；`samples=0` 表示不采样。
- `hparam/*` 标量和单点标量不画成曲线。
- 服务器环境里必须装有 `tensorboard` 包；没装时读取会报
  `tensorboard_not_installed`。
- 一条 run 可以同时有 `wandb_url` 和 `tensorboard_dir`，两个面板独立渲染。

## 用内置示例走一遍

内置示例会写一个叫 `ppo-runs` 的合成 run 工作区：

```bash
expnote demo init
expnote web --demo          # 或者：expnote demo open
```

在 `ppo-runs` 里可以对着真实的（合成的）对象看到：

- 合集 `default`，含两个 topic：*Two-arm baseline*（四条玩具 run）和
  *Arm policy evaluation (robotics)*，后者对 `rt-eval-a` 和 `rt-eval-b` 使用
  `robotics-policy-eval` 模板，并固定 rig `demo-arm` 的修订 1 和 2；
- 六条已完成的 run —— `t2p-trpo-s1`、`t2p-trpo-s2`、`t2p-ppo-s1`、`t2p-ppo-s2`
  （每条都有 purpose、与另一臂的 relation、合成 result 以及 `arm`/`seed`
  元数据），加上 `rt-eval-a` 和 `rt-eval-b`（成功率 `k/n`、失败次数以及模板的
  机器人章节）；
- 分析文档 `t2p-analysis`（“Two-arm analysis”），关联四条玩具 run，正文里有两个
  `series` 图（`returns`、`kl`），数据分别来自 `returns.csv` 和 `kl.csv`；
- benchmark `trpo-vs-ppo`：两个 task 行（*Toy locomotion*、*Adaptive-KL*）×
  三个算法列（TRPO、PPO-clip、Adaptive-KL）。只有 *Toy locomotion* 行的 TRPO
  和 PPO-clip 两格填上了（`t2p-trpo-s2`、`t2p-ppo-s2`）；其余四格空着，显示为
  破折号。

示例里的每个数字都是合成的。`expnote demo reset` 重建它，`expnote demo remove` 删除它。

## run 页上的影像与文件

run 的附件是登记的路径，不是副本。模板有*影像与图表*或*数据与日志*区块时，图片和
视频直接从登记的文件播放，PDF 在新标签页打开，其余一切（bag、日志、数据集）显示为
带路径、大小和哈希状态的文件条。工作区之外的文件，只有它所在的目录是媒体根目录
（`expnote run-media add-root`）时才会显示。怎样登记、计算哈希和校验文件，见
{doc}`run-templates`。

## 这页不做的事

- 不创建 run、文档或 benchmark；用 `run`、`doc`、`benchmark`、`collection` 命令。
- 不做软删除。
- 不碰研究 vault。run 页和 Research Web UI 是由同一个进程提供的两个应用。

## 参见

- 全部登记表命令：{doc}`../reference/cli`。
- 文件都在哪：{doc}`../reference/storage-layout`。
- Research 页面：{doc}`web-ui-research`。
- 模板、rig 和影像：{doc}`run-templates`；写你自己的模板：
  {doc}`run-templates-extending`。
