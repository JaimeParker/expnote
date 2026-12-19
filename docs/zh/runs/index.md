(zh-runs-index)=

# 实验与训练日志

expnote 的功能一是 **Run 登记库**：一份可查询的 SQLite 记录，记下你跑了什么、
得分如何、怎么对比。只要你想记录实验或训练 run——不论有没有科研项目——就可以
用它。登记库单独就能用：不需要 vault、不需要方法记录库、不需要科研项目。

## 对象地图

```text
工作区（一个 expnote.sqlite）
├── collection
│   ├── topic
│   │   └── run          （purpose、relation、result、analysis、metadata、status）
│   │       ├── artifact
│   │       └── relation
│   └── analysis doc     （引用同一 collection 里的多个 run，带图表）
└── benchmark            （工作区级：任务行 × 算法列，
                          每个格子至多一次 finished/failed run）
```

一条 run 恰好属于一个 topic，一个 topic 恰好属于一个 collection。分析文档带由
CSV/NPZ 数据支撑的图表；benchmark 的空格子表示“还没跑”。完整的对象关系、基数表
和五个 run 字段见 {doc}`../concepts/run-registry`。

科研 SOP 在执行这一步接上这里：它的执行步骤用
`expnote exec advance EXEC --to running --run RUN_ID` 绑定已存在的 run；它从不
创建或启动 run。

## 从这里开始

- 从零搭一项小型研究，再拿它和示例对比：{doc}`../tutorials/experiments`。
- 弄懂各个对象及其关系：{doc}`../concepts/run-registry`。
- 浏览 `/` 上的页面：{doc}`../guides/web-ui-runs`。
- 给 topic 选一个模板：{doc}`../guides/run-templates`；写自己的模板：
  {doc}`../guides/run-templates-extending`。
