# 设置

Research Web UI 的**设置**按钮打开一个页面。页面按“这是谁的设置”分组：

| 分组 | 栏目 |
| --- | --- |
| 个人 | 通用、外观、字体、头像、默认设置 |
| 项目 | 概览、文档、模板、Agent、来源 |
| 集成 | 语义搜索、备份 |
| 高级 / 关于 | 自定义 CSS、关于 |

搜索框按栏目名或其中设置项的名称查找，中英文均可。“项目”分组需要一个项目；
没有项目时，其中的栏目会说明这一点。

标题旁的 **×** 关闭设置，回到打开设置之前的页面（通过链接直接进入时回到项目或首页）。
编辑器里有未保存的修改时会先询问。

## 设置对谁生效

每个栏目标明适用范围和保存它的文件。

- **此浏览器**——界面语言和视图选择（折叠的部分、列宽）。换一个浏览器看不到。
  *关于 > 重置视图状态* 清除视图选择，保留语言和所有已保存的设置。
- **你（所有项目，本机）**——外观、字体、头像、个人默认设置和集成。它们保存在
  配置目录和数据目录中。
- **本项目**——本项目的开关、模板、Agent 签名和来源。

## 地址

每个栏目有自己的地址 `#/settings/<group>/<section>`，例如
`#/settings/personal/typography`。分组为 `personal`、`project`、
`integrations` 和 `advanced`。项目栏目带上项目：
`#/settings/project/documents?project=ID`。普通路径 `/research/settings/...`
和 `/settings/...` 会跳转到同一页面。

## 保存

**选择类设置立即生效。** 模式（跟随系统、浅色、深色）、密度、主页布局、字体和
字号在选中时就改变页面，并显示“已保存”。保存失败的选择会撤回并给出提示。
*恢复默认设置* 只重置所在栏目的选择。

**编辑器有保存和取消。** 主题的颜色与形状、自定义 CSS 和研究模板在按下保存之前
只是预览或草稿。带着未保存的改动离开栏目、切换项目或关闭页面时，会先询问。

## 外观、字体和主题

*外观* 包含模式、密度和主题：一个预设，加上**颜色与形状**，浅色和深色分别编辑
（“编辑配色”）。*模式* 决定你看到哪一套；“编辑配色”只决定你正在编辑哪一套。

*字体* 是唯一的字体设置。**跟随主题** 使用主题自带的字体，包括旧主题文件里保存
过的字体值；其他选项会替换它们。

主题或自定义 CSS 让页面无法使用时，用 `?safe_theme=1` 打开页面、按
`Alt+Shift+T`，或运行 `expnote theme reset`。

## 默认设置与继承

*个人 > 默认设置* 对所有项目设定哪些文档可以批注和编辑，以及新文档使用的研究
模板。项目没有自行设置时继承这些值。

*项目 > 文档* 中每个开关显示实际生效的值及其来源：

| 标记 | 含义 |
| --- | --- |
| 默认 | expnote 内置 |
| 个人 | 来自个人默认设置 |
| 本项目 | 为本项目设置 |
| 已锁定 | 不可切换（methodology 文档） |

计划的编辑开关也管已批准的计划：其页面会提供**以修订方式编辑**，你在同一页面批准后生效。

**恢复继承** 删除该层设置的值，等同于选择“继承”。命令行按同样的顺序解析：
`expnote project doc-caps show`。

*项目 > 模板* 说明某类新文档使用本项目的模板还是所有项目的通用模板，包括各类项目页面
（方案到分析）和方法论主题的主文档。同一页还有本项目
的**写作要求**：用你自己的话写下文档应该怎么写。默认为空；agent 写作或修改之前会收到
它们。

## 只读设置

页面显示这些值，但不修改它们。每一行给出修改用的命令或文件；有些命令是用户本人
的操作，需要在交互式终端里确认。

| 栏目 | 设置项 | 修改方式 |
| --- | --- | --- |
| 概览 | Vault 根目录 | `expnote project rebind ID --vault-root PATH` |
| 概览 | 研究材料文件夹、布局 | `expnote project migrate-layout ID` |
| 概览 | 讨论根目录 | `expnote discuss root --set DIR --project ID --apply` |
| 概览 | 文档载体 | `expnote project carrier --project ID --to sqlite` |
| 概览 | 证据和结果存放位置 | `expnote project storage ID --ev <vault\|research> --res <vault\|research>` |
| 概览 | 项目 id、名称、项目文件夹、工作区、静默窗口 | `projects.toml` |
| 概览 | 项目配置笔记 | 笔记本身 |
| Agent | Agent 签名 | `expnote discuss signatures --set NAME --project ID --apply` |
| 来源 | 导出目录 | `expnote discuss export-dir --set DIR --project ID --apply` |
| 来源 | 外部来源根目录 | `expnote project mount add ID DIR --apply` |
| 来源 | 运行媒体根目录 | `expnote run-media add-root DIR` |
| 语义搜索 | 是否启用、提供方、模型、密钥 | `semantic.toml` |
| 语义搜索 | 索引 | `expnote index semantic build` |
| 备份 | WebDAV 远端 | `expnote backup remote set https://HOST/PATH/ --username USER` |
| 备份 | 上次推送或拉取 | `expnote backup push`、`expnote backup pull` |
| 关于 | 当前项目 | `expnote project use ID` |
| 关于 | 当前工作区 | `expnote workspace use NAME` |
| 关于 | 配置目录和数据目录 | `EXPNOTE_CONFIG_HOME`、`EXPNOTE_DATA_HOME` |

*关于* 还显示版本号；`expnote doctor` 检查安装情况。API 密钥只报告有或没有。
