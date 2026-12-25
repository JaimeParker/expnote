# 扩展运行模板

本页写给要添加领域、字段类型或页面组件的人。内置的 `ml-rl` 和 `robotics*` 模板用的
就是你要用的机制：没有任何私有 API。先读 {doc}`run-templates`，了解模板对使用者做了
什么。

| 你想要… | 做法 | 要写代码？ |
| --- | --- | --- |
| 一个沿用现有组件的新领域 | 写 `run-templates/<id>.json`，用 `extends` | 否 |
| 替换或隐藏基础字段的叫法、改列表列或状态 | 编辑 `labels`、`hide`、`list`、`statuses` | 否 |
| 新字段类型（在仓库内） | Python 里 `register_field_type(...)`，`field-types.js` 里写对应的 JS | 是 |
| 新的内置组件（在仓库内） | `components/<id>.js`，并在 `components/index.js` 加一行 | 是 |
| 仓库之外你自己的组件 | 用户 JS 模块（第 3 阶段，需主动开启，见下） | 是，需信任 |
| 各 run 共用的新记录类型（像 rig 那样） | 一张表、一组 CLI 命令、两个注册钩子后的路由 | 是 |

规范性的完整描述（每个键、合并规则和 HTTP 形状）在 `docs/design/run-templates.md`；
本页是操作指南。

## 1. 写一个模板（JSON，不写代码）

模板是数据文件，永远不会被当作代码执行，所以带着 `run-templates/` 的工作区可以放心
打包和分享。

放在哪里，优先级从高到低：

| 层 | 目录 |
| --- | --- |
| 项目（只对这个工作区） | `<工作区目录>/run-templates/<id>.json` |
| 用户（这个用户的所有工作区） | `<配置目录>/run-templates/<id>.json`（`~/.config/expnote/run-templates/`） |
| 内置 | 随 expnote 发布 |

文件名就是模板 id（`^[a-z][a-z0-9_-]{0,47}$`）。文件在调用时才读取，所以改动在下一次
打开页面或执行命令时就生效。损坏的文件不会弄坏页面：它被跳过，列在
`GET /api/run-templates` 和 `run-template validate` 的 `errors` 下，解析回落到下一层。
用户或项目文件可以沿用内置的 id；这时它**覆盖**内置模板（`run-template list` 会显示
哪个生效）。

下面这个模板为一次仿真扫描扩展 `ml-rl`：加了两个字段，把 Relation 区块叫作“基线”，
增加一个 `queued` 状态和一列成功率，并列出要显示的区块：

```json
{
  "kind": "expnote-run-template",
  "schema_version": 1,
  "id": "sim-sweep",
  "version": 1,
  "label": ["Simulation sweep", "仿真扫描"],
  "extends": "ml-rl",
  "validation": "warn",
  "labels": {"relation": ["Baseline", "基线"]},
  "statuses": [
    {"id": "queued", "label": ["queued", "排队中"], "tone": "neutral"},
    {"id": "running", "tone": "info"},
    {"id": "finished", "tone": "ok"},
    {"id": "failed", "tone": "bad"}
  ],
  "fields": [
    {"key": "sweep.grid", "type": "table", "label": ["Grid", "网格"], "columns": [
      {"key": "name", "type": "text", "label": ["Parameter", "参数"]},
      {"key": "values", "type": "text", "label": ["Values", "取值"]}]},
    {"key": "sweep.success", "type": "ratio", "label": ["Success", "成功率"], "required": true}
  ],
  "list": {"columns": [
    {"id": "run", "source": "id", "label": "@runs.table.run", "col": "id", "render": "run-link"},
    {"id": "status", "source": "status", "label": "@runs.table.status", "col": "fit", "render": "status"},
    {"id": "success", "source": "metadata:sweep.success", "label": ["Success", "成功率"], "col": "num", "render": "ratio"},
    {"id": "result", "source": "result", "label": "@runs.table.result", "col": "text", "render": "math-text"}
  ]},
  "sections": [
    {"use": "purpose"}, {"use": "relation"}, {"use": "result"},
    {"id": "sweep", "component": "kv", "title": ["Sweep", "扫描"], "options": {"fields": ["sweep.grid", "sweep.success"]}},
    {"use": "metadata"}, {"use": "analysis"}, {"use": "docs"}
  ]
}
```

```bash
mkdir -p ~/.config/expnote/run-templates
cp sim-sweep.json ~/.config/expnote/run-templates/
expnote run-template validate ~/.config/expnote/run-templates/sim-sweep.json   # 有错误时退出码 1
expnote topic add "Learning-rate sweep" --template sim-sweep
```

### 要紧的规则

- **标签（Label）。** 标签可以是字面字符串、`"@runs.run.purpose"`（一个目录键）、
  `["English", "中文"]`（模板专属用词的常规写法），或 `{"en": …, "zh": …, "mixed": …}`。
  属于你自己模板的词用内联数组；只有 Web UI 已经翻译好的词才用 `@键`。
- **字段键** 是扁平的、带点的，`^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$`，且不能与基础
  字段重名（`purpose`、`relation`、`result`、`analysis`、`status`、`id`）。给你的字段
  加前缀。结构化的值是同一个键下的 JSON。类型只校验和格式化，不改写已存的值。
- **`namespace`。** 一旦设置，模板的每个字段键（包括继承来的）都必须以
  `<namespace>.` 开头。`ml-rl` 没有 namespace，因为它的键（`seed`、`algo` 等）早于这条
  规则，所以 `ml-rl` 的子模板不写 `namespace`，只按惯例给自己的键加前缀，如上所示。
- **`extends`。** `fields` 按键合并（子模板覆盖属性，新键追加在后）。`labels` 按基础
  字段合并，`hide` 取并集，`statuses`、`list.columns`、`benchmark` 和 `projection`
  给出就整体替换。**`sections` 整体替换**：把你要的每个区块都列出来，用
  `{"use": "<父区块 id>"}` 取父模板的区块（该条目的其他键合并在其上；`options` 合并
  一层）。没提到的父区块会被丢弃。深度上限为 8；出现环只会让该模板失败。
  `abstract: true` 的模板只能通过 `extends` 使用。
- **`validation`。** `"warn"`（默认）时，类型、`required` 和 `requires` 问题会在
  `run add` / `run update` 时以 `Warning: …` 打到 stderr；它们不会改变 stdout、
  `--json` 或退出码。`"off"` 则关闭。
- **`when`。** 区块可以带条件：`{"present": "wandb_url"}`、`{"absent": …}`、
  `{"equals": [key, value]}`、`{"any": […]}`、`{"all": […]}`。
- **未知的顶层键会被拒绝**，`x-*` 除外，它保留给你，expnote 不理会。

`run-template show <id> --json` 打印完全解析后的结果，也就是 Web UI 收到的内容；某个
区块没出现时，先从这里查。

## 2. 添加字段类型

字段类型是一对函数，`validate` 和 `format`，注册在某个 id 下。它同时存在于 Python 和
JavaScript 两处，对同一个值两边必须给出相同的文本。

Python，写在 `expnote/run_templates/fields.py`（或你自己导入
`register_field_type` 的模块）：

```python
from expnote.run_templates.fields import FieldType, register_field_type


def _percent_validate(value, fd):
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 100
    return [] if ok else [f"{fd.key}: expected a number from 0 to 100"]


def _percent_format(value, fd, lang):
    return f"{value:g}%"


register_field_type(FieldType("percent", _percent_validate, _percent_format))
```

JavaScript，写在 `static/runs/field-types.js`：

```js
registerFieldType({
  id: "percent",
  validate: (value, def) =>
    typeof value === "number" && value >= 0 && value <= 100 ? [] : [`${def.key}: expected a number from 0 to 100`],
  format: (value) => `${Number(value)}%`,
});
```

规则：id 匹配 `^[a-z][a-z0-9-]*$`；重复的 id 会抛错；模板里出现未知 id 时按 `json`
处理（显示为代码）并作为模板问题报告。`validate` 返回人能读懂的问题（`[]` 表示没问题）。
`format` 针对 `en`、`zh` 或 `mixed` 返回纯文本。请在 Python 和 JavaScript 两边的测试里
加同一行用例，免得两份实现走偏。之后在任何 `FieldDef` 或表 / kv 的列里写
`"type": "percent"` 即可使用。

第三方入口点（`expnote.run_field_types`）计划在第 2 阶段提供；在此之前，字段类型要
加在仓库里。

## 3. 写一个组件

### 分层

如果你熟悉 C++，这套工具箱的搭法是一样的：

| 层 | 类比 | 位置 |
| --- | --- | --- |
| 1. 静态辅助函数 | 自由函数与工具命名空间 | `ui.js`（`h`、`prose`）、`table.js`（`enhanceTables`）、`image-viewer.js`、`diagram-canvas.js`、`math.js`、`runs/charts.js`（`renderPlot`）、`runs/layout.js`（`statusBadge`） |
| 2. 基类 | 抽象基类与工厂 | `component.js`（`RunComponent`、`defineComponent`）、`registry.js`、`template-page.js` |
| 3. 具体组件 | 派生类 | `components/*.js`（`kv`、`table`、`media`、`files`、`rig-card`、`text`、`markdown`、`metadata`、`metrics`、`docs`） |
| 4. 声明式 | 配置好的实例，不新增类 | 模板里一个区块，用 `options` 配置某个内置组件 |
| 5. 用户 JS | 运行时加载的插件 | 第 3 阶段，见下 |

能用低层就用低层：大多数需求只是一个带 `options` 的区块（第 4 层）。只有现有内置
组件都画不出你要的东西时，才写新组件。

### 契约

组件模块的默认导出是一个普通的定义对象：

```js
// expnote/research/static/runs/components/progress.js
export default {
  id: "progress",           // 内置：^[a-z][a-z0-9-]*$；第三方的 id 必须含点号
  version: 1,               // 整数；区块可以用 "v" 钉住版本
  accepts: {                // 该组件接受的 options（JSON schema 的子集）
    field: { type: "string", required: true },
  },
  needs: [],                // "live" = 只在当前（可写）工作区里使用
  render(el, ctx) {
    // el 是一个空的 <div class="section-body">，由本组件独占
    const { h } = ctx.helpers;
    const draw = (c) => {
      const value = c.value(c.options.field);
      el.replaceChildren(h("p", null, value === undefined ? c.t("runs.cmp.empty") : c.format(c.options.field, value)));
    };
    draw(ctx);
    return { update: draw, refit() {}, destroy() {} };   // 三者都可选，也可以是 Promise
  },
};
```

有状态的组件也可以继承基类，`defineComponent` 会把它转成同样的对象：

```js
import { RunComponent } from "/research/runs/component.js";

export default class Progress extends RunComponent {
  static id = "progress";
  static version = 1;
  static accepts = { field: { type: "string", required: true } };
  render(el) { this.el = el; this.draw(); }
  update(ctx) { super.update(ctx); this.draw(); }
  draw() { /* 读 this.ctx，写 this.el */ }
}
```

`ctx` 是冻结的，保存或切换语言之后由 `update(ctx)` 换成新的：

| 成员 | 含义 |
| --- | --- |
| `ctx.run` | run 详情对象（`GET /api/runs/{id}`） |
| `ctx.template`、`ctx.section`、`ctx.options` | 解析后的模板、本区块、应用默认值之后的 options |
| `ctx.value(key)`、`ctx.fieldDef(key)` | 基础字段或扁平 metadata 的值；模板对它的定义 |
| `ctx.t(key, params)`、`ctx.label(label)`、`ctx.lang` | 国际化 |
| `ctx.format(key 或 def, value)` | 字段类型的格式化，与 Python 那份对应 |
| `ctx.ws`、`ctx.readonly` | 关联工作区的键或 `null`；只读标志 |
| `ctx.api` | `{get(path, opts), url(path)}`；自动加 `?ws=` 和中止信号 |
| `ctx.signal` | 页面离开时结束的 `AbortSignal` |
| `ctx.helpers` | 第 1 层工具箱：`esc, h, prose, copyText, copyMessage, enhanceTables, fitTable, refitTable, openImage, createDiagramCanvas, openDiagramDialog, typesetMath, renderPlot, statusBadge` |
| `ctx.theme` | `{palette(), onChange(cb)}` |
| `ctx.emit(name, detail)` | 从 `el` 冒泡一个 `CustomEvent`（`expnote:refit`、`expnote:changed`） |

规则，`static/runs/` 下的所有文件都由静态规则测试检查：

- 不用内联 `style` 或 `onclick`，不用 `eval` 或 `new Function`，不引用外部 URL。
  量出来的尺寸通过 CSSOM 辅助函数设置，颜色用 CSS 变量或 `ctx.theme`。
- 文字通过文本节点或 `esc` 输出。需要随语言切换的标记用 `data-i18n` 或 `bind`；
  公式用 `typesetMath`。
- 第 1 阶段里组件从不写数据，只通过 `ctx` 读。
- 显示给人的文字来自目录，不要写字面量：在三个 `i18n-runs-*.js` 里的 `runs.cmp.*` 下
  加键，并让中英文的占位符保持一致。

### 注册

加上文件，并在 `components/index.js` 加一行，那里是唯一列出内置组件的地方：

```js
import progress from "/research/runs/components/progress.js";
// …
export const BUILTIN_COMPONENTS = [text, markdown, metadata, metrics, kv, table, media, files, rigCard, docs, progress];
```

组件样式写在 `components/components.css` 的 `@layer runs` 里，限定在 `.runs-view`
之下。然后模板就能按 id 使用它：

```json
{"id": "coverage", "component": "progress", "title": ["Coverage", "覆盖率"], "options": {"field": "sweep.coverage"}}
```

`registry.mount` 从不抛错：未知 id 显示“不可用”卡片，`v` 不匹配显示版本卡片，
`render` 内部抛异常只会让该区块显示错误卡片，`live` 组件在只读工作区里不会挂载。
组件用 Node 测试加 DOM shim 来测，按上面的方式只通过 `ctx` 调用（参见
`tests/research/js/components_*.mjs`）。

## 4. 新的记录类型

照着 rig 来：它是与模板无关的记录，有自己的表、一组 CLI 命令（`expnote rig …`，带
`--json` 和审计事件）以及只读路由。在 `db.py` 里用 `CREATE TABLE IF NOT EXISTS` 加表，
CLI 写在你模块的 `register(app, groups)` 里，路由写在 `build_router(ctx)` 里，两个
注册钩子（`ext_cli.register_extensions`、`ext_web.mount_extensions`）会调用它们。
每条会写入的命令都要把事件写进 `events.jsonl`；每个新的 GET 都要加进
`docs/scripts/export_demo_app.py` 的 `_seeds`，静态演示才会有它。

## 5. 用户 JS 组件（第 3 阶段，尚未启用）

这里写的是契约，好让你今天写的模板将来仍然可用；当前版本里它的任何部分都没有打开。

- **位置。** 只能是 `<配置目录>/run-components/<文件>.js`。组件永远不会从工作区目录、
  模板或打包的工作区里读取。
- **主动开启。** `<配置目录>/run-components.json`：

  ```json
  {"kind": "expnote-run-components", "schema_version": 1, "enabled": false,
   "components": [{"id": "acme.heatmap", "file": "heatmap.js", "sha256": "<hex>"}]}
  ```

  在你打开之前 `enabled` 都是 `false`，与自定义 CSS 的开关一样。只有当 `enabled` 为
  真、文件在列表里、且摘要仍然匹配（每次请求都重新计算）时，服务器才会提供
  `/research/run-components/<文件>`；否则返回 `404`。页面的安全策略不变。
- **CLI 与安全。** `run-components list|enable|disable|trust FILE|reset`，每条都在配置
  目录里写审计事件；`?safe_components=1` 让页面不加载任何用户组件。
- **模块。** 它的默认导出就是上面那种定义，以 `origin: "user"` 注册，id 必须含点号
  （`acme.heatmap`）。模板像引用其他组件一样引用它：`"component": "acme.heatmap"`。
  在未开启时，该区块显示“不可用”卡片。
- **信任。** 用户组件以页面的全部权限运行，信任级别与 `custom.css` 和文档图表的
  `python` 脚本相同，所以只开启你自己写的或读过的文件。

## 参见

- 模板对使用者做了什么：{doc}`run-templates`。
- 完整契约，包括每个键和每种 HTTP 形状：`docs/design/run-templates.md`。
- agent 的命令面：{doc}`agent-protocol`（methodology）和 `expnote guide`。
