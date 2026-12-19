(zh-live-demo)=

# 在线演示：在浏览器里看 TRPO 到 PPO 示例

这一页内嵌了真正的 expnote Web UI——Research UI 和带 Plotly 图表与 benchmark
矩阵的 Runs UI——它们完全运行在内置示例项目的一份静态快照上。这份示例就是你用
`expnote demo init` 在本地得到的那个：一个独立的、文档存在 SQLite 里的科研项目
`ppo`，包含一项合成的 TRPO 对 PPO-clip 研究（已结题的 `PLAN-001`、已冻结并绑定
run 的阶段 `PLAN-001-S1`、打过标签的证据、已确认的结果、Finding，以及草稿
`PLAN-002`）、分布在两个 topic 下的六次 run（四次玩具 run 加两次机器人评估
run）、一篇分析文档、一个两任务 × 三算法 benchmark 矩阵，以及一个含三个待批
术语、一个待批协作约定、一份已批准 v1 Blueprint 加上等待中 v2 提议的方法记录库。
不需要服务器，所有数字都是合成的，快照是只读的：想写入的按钮会显示一条简短提示，
而不是改动任何东西。

```{raw} html
<div class="expnote-demo-stage expnote-demo-stage--large" data-base="../../_static/demo-app" data-height="740" data-lang="zh">
  <div class="expnote-demo-toolbar">
    <div class="expnote-demo-pills" role="group" aria-label="演示场景">
      <button type="button" data-app="research" data-hash="#/p/ppo">研究总览</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/methodology">方法记录与决策</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/methodology/blueprint">Blueprint</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/methodology/topic/20260119_clip-vs-kl">讨论</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/plan/PLAN-001">计划（PLAN-001）</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/ev">证据与结果</button>
      <button type="button" data-app="runs" data-hash="#/doc/t2p-analysis">Run 与 Plotly 图表</button>
      <button type="button" data-app="runs" data-hash="#/benchmark/trpo-vs-ppo">Benchmark 矩阵</button>
    </div>
    <div class="expnote-demo-actions">
      <span class="expnote-demo-badge">只读预览 · <code>expnote web --demo</code></span>
      <a class="expnote-demo-open" href="../../_static/demo-app/research/index.html?lang=zh#/p/ppo" target="_blank" rel="noopener">全屏打开 ↗</a>
    </div>
  </div>
  <iframe class="expnote-demo-frame" title="在线 expnote Web UI 演示：TRPO 到 PPO 示例" loading="lazy" src="../../_static/demo-app/research/index.html?lang=zh#/p/ppo"></iframe>
</div>
```

## 三分钟导览

1. **方法记录与待决事项。** 打开**方法记录与决策**：顶部队列是等用户处理的
   工作——`DSN-0002` 还开着（下一步跑 epsilon 扫描还是自适应 KL 惩罚实验组？），
   `QST-0002` 开着，Ruling `RUL-0003` 只是提议、尚未生效，`WA-0001` 提议中，
   Blueprint 还有一个等待中的提议。项目总览页也显示为 `PLAN-002` 提出的工作流
   决策 `PPO-DEC-0004`。页脚显示三个待批术语（`TERM-0001` … `TERM-0003`）。
   然后打开 **Blueprint**，对比已批准的 v1 和等待中的 v2 提议（它增加了一个撰写
   步骤和一个更靠后的长跑步骤，并收紧了更新规则的措辞）；再打开**讨论**，看它们
   背后的 topic：已关闭的 `20260105_trpo-to-ppo` 轮次，含 `DOC-0001`/`DOC-0002`
   和 `QST-0001`，以及打开着的 *Epsilon or KL-penalty* topic，含它的文献笔记
   （`DOC-0003`）。
2. **PLAN-001 到 EV 到 RES 的链。** 打开**计划（PLAN-001）**：一份已结题的、
   预注册的双臂比较，由 `PPO-DEC-0001` 批准、`PPO-DEC-0003` 结题。它的 Exec
   标签页链接到 `PLAN-001-S1`，后者在 `PPO-DEC-0002` 下冻结
   （`expnote exec show PLAN-001-S1` 会列出四次绑定 run）；该计划的 run 就是
   工作区 `ppo-runs` 里的四次玩具 run。打开**证据与结果**，点开证据条目
   （`DOC-0006`，附录 `DOC-0007`），看用户标注的端点表、`trpo-vs-ppo.svg` 图
   和它的附录，再顺着它喂给的那份经用户审阅、已确认的读解（`RES-PLAN-001`、
   `DOC-0008`）往下看。
3. **六次 run 与 Plotly 曲线。** **Run 与 Plotly 图表**打开的是 `t2p-analysis`
   文档：return 和 mean-KL 两张图是真正的 Plotly 图，由示例的 CSV 序列画出，
   链接到四次玩具 run（`t2p-trpo-s1`、`t2p-trpo-s2`、`t2p-ppo-s1`、
   `t2p-ppo-s2`）。用侧边栏浏览两个 topic 下的六次 run：那四次玩具 run 的
   Purpose、Relation、Result 和 Analysis 字段，以及机器人 topic *Arm policy
   evaluation (robotics)*，含 `rt-eval-a`/`rt-eval-b`、`robotics-policy-eval`
   模板、rig 修订 1 和 2，以及成功率 `k/n`。
4. **Benchmark 矩阵。** **Benchmark 矩阵**展示 `trpo-vs-ppo`：两个任务
   （*Toy locomotion*、*Adaptive-KL*）× 三个算法（TRPO、PPO-clip、Adaptive-KL）。
   只有 *Toy locomotion* 的 TRPO 和 PPO-clip 两格有链接；其余四格是空的，包括
   `DSN-0002` 的 KL 惩罚选项将会填上的 **Adaptive-KL** 列。

## 在本地运行，获得完整体验

在线预览是只读的。本地运行同一份示例则完全可写——批准待决的 ruling 和 Blueprint
提议、回答开着的 Decision、决定 `PPO-DEC-0004`、给证据打标签、重跑一次 run：

```console
$ expnote demo init
$ expnote web --demo
```

然后打开 `http://localhost:8765` 看 run 与 benchmark，打开
`http://localhost:8765/research/` 看方法记录与计划。想一步步走完整个科研闭环，
继续读 {doc}`../tutorials/research`；两个 Web UI 的细节见
{doc}`../guides/web-ui-runs` 和 {doc}`../guides/web-ui-research`。
