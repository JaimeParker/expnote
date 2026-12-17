# 运行模板

运行模板决定一个 **topic** 下的 run 页面、run 列表和状态徽章长什么样。记录本身不变：
每条 run 仍然有 Purpose、Relation、Result、Analysis、Metadata 和状态，每条命令的
参数也照旧。模板只是在这条记录之上加类型化的字段（以扁平键存进 run 的 metadata）、
选择页面显示哪些区块，并替换部分用词。

没有指定模板的 topic 使用 `ml-rl`，它就是模板出现之前的那个页面。在你给某个 topic
挂上模板之前，已有工作区不会有任何变化。

## 给 topic 选一个模板

```bash
expnote run-template list                              # 模板 id、来源、各有多少个 topic 在用
expnote run-template show robotics-policy-eval --json  # 完全解析后的模板

expnote topic add "Pick and place" --template robotics-policy-eval
expnote topic update "Pick and place" --template robotics-control-tuning
expnote topic update "Pick and place" --clear-template  # 回到 ml-rl
```

不认识的 id 会被拒绝，退出码 **2**，错误信息里列出可用的 id。`topic list --json`
只在 topic 设置了模板时才带 `template` 键。

如果 topic 指定的模板之后加载不了（文件被删或损坏），run 页、列表和 CLI 会回退到
`ml-rl` 并说明情况；模板出问题永远不会让它们失败。

内置模板：

| Id | 适用于 |
| --- | --- |
| `ml-rl` | ML / RL 训练。就是现在的页面，默认模板。 |
| `robotics-policy-eval` | 在机器人上评测学到的策略：试验协议、逐次结果、成功率 |
| `robotics-control-tuning` | 控制器调参：阶跃响应、跟踪误差、裕度，并附带指标定义 |
| `robotics-field-trial` | 室外或现场的路线 / 任务试验：定位、导航、事件 |

`robotics` 本身是一个抽象的区块库，三个预设从中挑选区块。你选的是预设，不是区块库。

## 机器人预设记录什么

三个预设共用同一种记录形状。区别在于显示哪些区块、要求哪些字段（缺了只给警告，不会
报错）以及用词。*Purpose* 区块显示为**研究问题（Question）**。状态为 `planned`、
`running`、`finished`、`failed`、`aborted`；自由文本状态仍然可以用。

| 区块 | 内容 |
| --- | --- |
| 平台 / 硬件 | 这次 run 用的 **rig**（固定到某个版本，见下文），加上本次的偏离：负载、电量、标定日期与残差、时间同步 |
| 软件与版本 | git 提交与是否有未提交修改、ROS 发行版、仿真器版本、固件与驱动、随机种子 |
| 被测策略 | 模型、检查点、步数、选取规则、训练记录（链接）、数据集 `id@rev` |
| 任务与场景 | 任务指令、**试验前写定的成功判据**、场景、分布内还是分布外 |
| 试验协议 | 计划试验数、顺序、盲法、复位方式、基础设施故障如何计入、时限、操作员 |
| 逐次试验结果 | 从 `trials` 附件读出的表（结果、进度、失败类别、耗时、接管次数） |
| 成功率 | 以 `k/n` 记录的成功率及其置信区间、进度得分、A/B 对比 |
| 控制指标 | 阶跃响应、跟踪误差、控制量、裕度，以及它们所依据的**定义** |
| 定位与导航 | ATE/RPE、SPL、里程、碰撞与接管 |
| 影像与图表 | 附在 run 上的视频、图片、图和 PDF |
| 安全与事件 | 事件表、损伤与磨损、安全配置 |
| 数据与日志 | bag、数据集、检查点、日志、查看器链接 |

三个预设的区别：

- **policy_eval**（`robotics-policy-eval`）要求填写 rig、git 提交、策略、任务、成功
  判据、计划试验数、顺序、故障处理方式、成功率和操作员；显示试验协议和逐次结果表。
- **control_tuning**（`robotics-control-tuning`）要求填写控制器、其参数、被控对象
  模型、参考信号、指标定义、阶跃响应和控制量；影像区块只收图、图片和视频。
- **field_trial**（`robotics-field-trial`）要求填写 rig、路线、环境、成功率、导航
  和事件；逐次结果表的标题是“逐段结果”。

字段是带前缀的扁平键，例如 `robotics.git_commit`，与其他 metadata 一样存在 run 的
metadata 里（`run show --json` 把它们打印在 `metadata` 下）。结构化的值（表、键值块、
带单位的量）是存在同一个键下的 JSON，所以要用 `--meta-json` 写入：

```bash
expnote run add --run-id pick-a-001 --topic "Pick and place" \
  --purpose "Does the new checkpoint beat the baseline on the cup task?" \
  --meta robotics.git_commit=3f9a2c1 \
  --meta-json 'robotics.git_dirty=false' \
  --meta-json 'robotics.success={"k": 14, "n": 20}' \
  --meta-json 'robotics.payload={"value": 0.4, "unit": "kg"}' \
  --meta-json 'robotics.policy={"model": "diffusion-small", "step": 120000}'

expnote run update pick-a-001 --status finished \
  --result "14/20 on the cup task, in-distribution"
```

类型只负责校验和格式化，从不改写你存进去的值。`--meta seed=1` 存的仍然是文本
`"1"`，页面把它显示成数字。当 topic 的模板开启校验（`validation: "warn"`）时，
`run add` 和 `run update` 会在缺必填字段、类型不对或缺配对字段时，向 **stderr** 打印
一行 `Warning: …`；stdout、`--json` 和退出码都不变。

### 成功率：`k/n` 加 Wilson 区间

成功率存的是计数而不是百分比：`{"k": 14, "n": 20}`。页面在绘制时计算区间，不会把它
存起来：

```text
14/20 = 70.0% (Wilson 95% CI 48.1–85.5%)
```

方法是 95 % 的 Wilson 得分区间；样本量 `n` 很小、或 `k = 0`、`k = n` 时，常见的正态
近似会失效，而它依然表现正常。`ci_level` 可取 `0.90`、`0.95`、`0.99`。`k` 大于 `n`
会给校验警告。其他方法名按原样存储，页面只显示 `k/n`，并注明“暂不支持该置信区间
方法”。

成功率**不会**从逐次结果表自动算出；两者要由你自己保持一致。

### 控制指标与它们的定义

没有产生数字的规则，阶跃响应的数字就没有意义，所以定义也是数据，与指标记录在一起：

```bash
expnote run update tune-007 \
  --meta-json 'robotics.definitions={"rise_low_pct": 10, "rise_high_pct": 90, "settle_band_pct": 2, "sse_window_samples": 50}' \
  --meta-json 'robotics.step_response={"rise_time": {"value": 0.18, "unit": "s"}, "overshoot_pct": 4.2, "settling_time": {"value": 0.62, "unit": "s"}, "sse": {"value": 0.003, "unit": "rad"}}'
```

页面把*指标定义*块直接印在指标上方。只有 `step_response` 而没有
`robotics.definitions` 会触发 `requires` 警告。上升时间的阈值不设默认值。

## Rig：带版本的试验台记录

rig 是许多 run 共用的物理试验台：平台与序列号、末端执行器、传感器、固件、标定文件、
安全配置。它有一个你自己取的 id 和若干**版本**。版本不可变；改动任何内容（例如重新
标定）都会生成第 `n+1` 版，而内容完全相同的改动不会生成新版本。

```bash
expnote rig add rig-arm-a --title "Arm A bench" --content-file rig-arm-a.json \
  --note "initial record"
expnote rig revise rig-arm-a --set 'calibration=[{"name": "hand-eye", "date": "2026-03-02"}]' \
  --note "recalibrated after the camera swap"
expnote rig list
expnote rig show rig-arm-a --rev 1
expnote rig history rig-arm-a
expnote rig diff rig-arm-a --from 1 --to 2
expnote rig delete rig-arm-a            # 软删除；旧版本仍可读取
```

run 指向的是一个 rig **加一个版本**：`robotics.rig = {"id": "rig-arm-a", "rev": 2}`。

```bash
expnote run add --run-id pick-a-002 --topic "Pick and place" --rig rig-arm-a   # 固定到当前版本
expnote run update pick-a-002 --rig rig-arm-a@1                                 # 固定到指定版本
```

run 页在*平台 / 硬件*区块显示这个版本。如果该 rig 之后又有了新版本，会多出一行
“已有更新的版本（第 3 版）。”并附上差异链接，让你判断这个结果是否早于某次重新标定。
已删除的 rig 仍会显示，并标明已删除。如果 topic 的模板没有 rig 字段，`--rig` 会被
拒绝（退出码 **2**）。

## 附加影像与日志

大数据从不复制进工作区。你把一个**路径**（以及可选的哈希）登记为 run 的附件：

```bash
expnote artifact add pick-a-001 /data/trials/pick-a-001/overview.mp4 \
  --kind video --hash --meta-json '{"label": "overview camera", "fps": 30}'
expnote artifact add pick-a-001 /data/trials/pick-a-001/trials.jsonl --kind trials --hash
expnote artifact add pick-a-001 /data/bags/pick-a-001.mcap --kind bag --hash
expnote artifact add pick-a-001 https://example.org/viewer/session/42 --kind viewer-link
expnote artifact verify pick-a-001            # ok | missing | changed | no-hash | remote | unsupported
```

- `--hash` 把本地文件完整读一遍，记下 SHA-256 和大小；`--sha256 HEX` 记录你已有的
  摘要。文件不会被复制。
- `--meta-json` 接受一个对象（label、camera、fps、`t_start`、`t_end`、`trial_id`
  等），随附件保存。
- 附件的 kind 是自由文本。内置区块使用 `video`、`image`、`plot`、`pdf`、`trials`、
  `plot-data`、`bag`、`dataset`、`checkpoint`、`log`、`calibration`、`viewer-link`、
  `file`。
- URI 可以是本地文件、本地**目录**（目录里的行或媒体文件单独寻址）、`file:///` URL
  或 `http(s)` URL。`http(s)` URL 只显示为链接，从不抓取。
- `artifact verify` 是只读的。`changed` 表示大小或摘要与登记时不同。

run 页如何显示：

| 文件类型 | 页面上 |
| --- | --- |
| `.png` `.jpg` `.jpeg` `.webp` `.gif` `.svg` | 图片；点击打开图片查看器 |
| `.mp4` `.m4v` `.webm` `.mov` `.ogv` | 视频播放器（可拖动进度） |
| `.pdf` | 一个*打开 PDF*链接，在新标签页中打开 |
| `trials` 附件（`.jsonl` / `.csv`） | 逐次结果表：可排序、可筛选，带结果标签 |
| 其余一切（bag、MCAP、HDF5、日志、CSV） | 文件条：路径、大小、哈希状态（*哈希一致* / *文件已变化* / *未记录哈希*）和*复制路径* |

已登记但磁盘上找不到的文件显示*找不到文件*；位于允许目录之外的文件显示*文件不在允许
访问的目录内*。

### 媒体根目录

页面只能提供位于某个**允许的根目录**之下的已登记文件。工作区自己的目录默认允许。
其他位置的文件（数据盘、挂载的实验室共享盘）需要一个**用户级根目录**：

```bash
expnote run-media roots
expnote run-media add-root /data/trials
expnote run-media remove-root /data/trials
```

根目录必须是已存在的绝对路径目录，且至少两级深；你的主目录、`/` 和 expnote 自己的
配置目录会被拒绝。根目录记录在配置目录的 `run-media.json` 中，对所有工作区生效。
工作区无法扩大它们，所以别人给你的打包工作区永远拿不到你磁盘的读取权限。服务器先
解析符号链接再检查，只提供上面列出的扩展名，内容类型固定；任何一项检查失败都返回
`404`，且不泄露路径。

Foxglove 和 Rerun 通过链接打开：把 `http(s)` 或 `foxglove://` 链接放进 `viewer-link`
附件或 `robotics.viewer_links` 表。

## 其他页面有什么变化

- **run 列表。** 当一个列表里所有 run 用同一个模板时（例如 topic 页），列由该模板
  决定。`ml-rl` 保留 `run`、`status`、`purpose`、`relation`、`result`；机器人模板
  去掉 `relation`。混合了多种模板的列表（如 *All runs*）保持默认列。
- **状态。** 徽章和状态筛选使用模板声明的状态与色调；模板没列出的状态仍按纯文本
  显示。
- **benchmark。** 当关联的 run 共用同一个模板时，矩阵的行、列标题取自该模板（机器人
  预设写的是*任务*和*控制器 / 策略*），否则显示*行*和*列*。
- **vault 中的 run 笔记与 MOC Markdown** 对所有模板都保持不变。

## 你自己的模板

模板是一个小 JSON 文件；加一个你自己的领域不需要写代码。见
{doc}`run-templates-extending`。

## 参见

- run 页面与编辑表单：{doc}`web-ui-runs`。
- 全部命令：{doc}`../reference/cli`。
- 编写模板、字段类型或组件：{doc}`run-templates-extending`。
