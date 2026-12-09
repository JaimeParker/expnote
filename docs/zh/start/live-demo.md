(zh-live-demo)=

# 在线演示：在浏览器里看 TRPO 到 PPO 示例

这一页内嵌了真正的 expnote Web UI——Research UI，以及带 Plotly 图表和
benchmark 矩阵的 Runs UI——它们运行在一份内置示例项目的静态快照上。
这正是你本地用 `expnote demo init` 得到的那份示例：一项合成的
TRPO 对 PPO-clip 研究，包含一份已结题的计划、一份已确认的结论、若干
Finding、四次 run、一份分析文档，以及方法记录库里等着你处理的工作。
不需要服务器，所有数字都是合成的，快照也是只读的：想写入的按钮会
弹出简短提示，而不是真的改动任何东西。

```{raw} html
<div class="expnote-demo-stage expnote-demo-stage--large" data-base="../../_static/demo-app" data-height="740" data-lang="zh">
  <div class="expnote-demo-toolbar">
    <div class="expnote-demo-pills" role="group" aria-label="演示场景">
      <button type="button" data-app="research" data-hash="#/p/ppo">研究总览</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/methodology">方法记录与决策</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/methodology/topic/20260119_clip-vs-kl">讨论</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/plan/PLAN-001">计划（PLAN-001）</button>
      <button type="button" data-app="research" data-hash="#/p/ppo/ev">证据与结论</button>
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

1. **方法记录与待决事项。** 打开**方法记录与决策**：顶部队列是等用户
   处理的工作——`DSN-0002` 还没决定（下一步跑 epsilon 扫描还是
   Adaptive-KL 变体？），Ruling `RUL-0003` 也还只是提议、没有生效。
   再打开**讨论**，看它们背后的 topic：一个开着的轮次，里面有一份
   文献文档（`DOC-0003`）和框定下一项比较的简报。
2. **PLAN-001 到 EV 到 RES 的链。** 打开**计划（PLAN-001）**：一份已
   结题的、预注册的双臂比较。打开**证据与结论**，点开证据条目，看
   已标注的端点表、`trpo-vs-ppo.svg` 图和它的附录，再跟到它支撑的
   已确认结论读解（`RES-PLAN-001`）。
3. **四次 run 与 Plotly 曲线。** **Run 与 Plotly 图表**打开的是
   `t2p-analysis` 文档：return 与 mean-KL 两张图是真实的 Plotly 图，
   由示例的 CSV 数据画出。用侧边栏浏览四次 run
   （`t2p-trpo-s1` … `t2p-ppo-s2`，每臂两个种子），看它们的
   Purpose、Relation、Result 与 Analysis 字段。
4. **Benchmark 矩阵。** **Benchmark 矩阵**展示 `trpo-vs-ppo`：一个
   任务、两个算法，格子里链接着上面那些 run——包括还空着的
   **Adaptive-KL** 格子，它正是 `DSN-0002` 在等的那一项。

## 在本地运行，获得完整体验

在线预览是只读的。本地运行同一份示例则完全可写——批准待决的
Ruling、回答悬而未决的 Decision、给证据打标签、重跑一次 run：

```console
$ expnote demo init
$ expnote web --demo
```

然后打开 `http://localhost:8765` 看 run 与 benchmark，打开
`http://localhost:8765/research/` 看方法记录与计划。想一步步走完
整个科研闭环，继续读 {doc}`../tutorials/research`；两个 Web UI 的
细节见 {doc}`../guides/web-ui-runs` 与 {doc}`../guides/web-ui-research`。
