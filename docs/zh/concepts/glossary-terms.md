(zh-concept-glossary-terms)=

# 方法论 Glossary

方法论 Glossary 保存 `TERM-` 记录：agent 和用户约定要用的具名含义。当一个短语在
问题、Plan 或后来的 Result 里本来可能有不同意思时，它就派上用场。

你在方法论讨论中遇到它：agent 提议一个定义，并请你同意。术语在得到你确认之前
一直处于提议状态；当项目不再使用那个含义时，它可以被废止。

## 范围与生命周期

术语可以属于整个项目，也可以属于某个特定的讨论 topic。项目术语提供共享词汇；
topic 术语针对那场对话对它做细化或限定。当 topic 内的含义缩小或替换了项目术语时，
术语之间可以用 `refines` 和 `refinedBy` 关系。

生命周期是 **proposed → agreed → retired**。agent 提议术语；用户同意展示出来的
那个确切定义。废止已同意的术语要带上用户本人的话。

```bash
expnote methodology glossary list --project ppo
expnote methodology glossary list --project ppo --topic 20260105_trpo-to-ppo
expnote methodology glossary agree TERM-0001 --expected-version 1 \
  --agent <model> --quote "Agreed" --apply
expnote methodology glossary retire TERM-0001 --agent <model> --quote "Retire this term" --apply
```

同意和废止是**你的**动作。你在 Web 页面上做；CLI 形式是给转述你的话的 agent
用的，所以它指明 agent 并原样引用你的话（见 {doc}`authorship`）。

:::{note}
`methodology glossary agree` 只处理**项目**术语。对于 topic 术语（示例里
`TERM-0002` 和 `TERM-0003` 属于 topic `20260119_clip-vs-kl`），它会以
`USAGE_BAD_OPTION` 拒绝。你在 topic 页面上同意 topic 术语，或者由 agent 在你的
话作为依据的前提下，把它记在 `methodology respond` 回复的 glossary 部分。
:::

`glossary list --format markdown` 渲染出 `GLOSSARY.md`。轮次导出包会在包里带上
当前有效的 Glossary，并在 `METHODOLOGY.md` 里渲染它。

## Web 位置

打开 `#/p/ppo/methodology`。索引显示项目术语，topic 视图显示项目术语加上属于该
topic 的术语。提议中的术语会一直可见，直到用户同意或拒绝。

内置示例里有 `TERM-0001`、`TERM-0002` 和 `TERM-0003`；用
`expnote methodology glossary list --project ppo --all` 查看它们。
在示例里，TERM-0001 “trust-region target” 是全项目范围的：它对整个 `ppo` 研究都
有用。TERM-0002 “clip range” 和 TERM-0003 “KL-penalty variant” 属于后面那个
`20260119_clip-vs-kl` topic；它们描述的是那场后续讨论所用的 epsilon 与惩罚变体，
而不是每一条项目决策。

这不是 expnote 文档术语表。那份单独的列表见 {doc}`../reference/glossary`。
