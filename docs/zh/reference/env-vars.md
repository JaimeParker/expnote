(zh-reference-env-vars)=

# 环境变量

expnote 只读取很少几个环境变量。其他一切都通过选项给出，而且选项优先于环境变量。

## 主目录

| 变量 | 作用 |
|---|---|
| `EXPNOTE_CONFIG_HOME` | 配置目录的基础路径；expnote 会追加自己的目录名，因此是 `.../expnote/config.toml` 与 `.../expnote/projects.toml` |
| `EXPNOTE_DATA_HOME` | 数据目录的基础路径；expnote 会追加自己的目录名，因此是 `.../expnote/research/...` 与 `.../expnote/workspaces/...` |
| `XDG_CONFIG_HOME` | `EXPNOTE_CONFIG_HOME` 未设置时配置目录的回退 |
| `XDG_DATA_HOME` | `EXPNOTE_DATA_HOME` 未设置时数据目录的回退 |

默认值分别是 `~/.config/expnote` 与 `~/.local/share/expnote`。`EXPNOTE_*` 优先于
`XDG_*`，`XDG_*` 优先于主目录。

```bash
EXPNOTE_CONFIG_HOME=/tmp/scratch/config EXPNOTE_DATA_HOME=/tmp/scratch/data expnote project list --json
```

两个根目录都在打开任何文件之前解析完成，所以错误的值会在创建任何东西之前就失败。
在不该触碰真实主目录的脚本和测试装置里使用它们。

## 执行动作的 agent

| 变量 | 作用 |
|---|---|
| `EXPNOTE_ACTOR` | 写入审计日志的 actor，也是方法论写入时 agent 名字的回退 |
| `EXPNOTE_AGENT_PRODUCT` | agent 程序的 slug（`codex`、`pi` 等），`--product` 的默认值；未设置时识别 `CLAUDECODE=1` 和 `GEMINI_CLI=1` |

方法论写入时该值必须写成 `agent:<model>`；首选 `--agent <model>`，且它优先于变量。
格式不对，或者使用了保留名（`user`、`web`、`system` 及其形似写法），都是
`USAGE_BAD_ACTOR`（退出码 `2`）。保留给用户的动作绝不会因为设置了该变量而接受它来
代替用户原话。

## WebDAV 备份

| 变量 | 作用 |
|---|---|
| `EXPNOTE_WEBDAV_PASSWORD` | `expnote backup` 使用的 WebDAV 密码；只在内存中读取，从不写入、输出或审计。它优先于设置页里保存的密码、`~/.netrc` 和可选的 keyring |

## 浏览器

| 变量 | 作用 |
|---|---|
| `EXPNOTE_NO_BROWSER=1` | `expnote web` 与 `expnote demo open` 启动服务但不打开浏览器 |

单次调用也可以用 `--no-open` 达到同样效果。

## 测试隔离

| 变量 | 作用 |
|---|---|
| `EXPNOTE_TEST_MODE=1` | 打开主目录守卫 |

守卫打开时，对默认的 `~/.config/expnote`、`~/.local/share/expnote`，以及
`tempfile.gettempdir()`（`TMPDIR` 也算）之外任何主目录，`config_home()` 与
`data_home()` 都抛出 `RealHomeUnderTest`（一个 `RuntimeError`，不是
`ResearchError`）。当 pytest 或 `PYTEST_CURRENT_TEST` 存在时守卫同样打开。

守卫的存在是为了让测试永远无法写进真实的主目录。命令行和 Web 服务从不导入 pytest，
所以**在真实机器上设置这个变量只会让真实命令失败**——不要把它写进 shell 配置。

`RealHomeUnderTest` 有意不是 `ResearchError`：它没有错误码，也不参与退出码映射，
因此它会以堆栈回溯的形式出现，而不是一个整齐的信封。

## Parity 校验（仅供测试）

| 变量 | 作用 |
|---|---|
| `EXPNOTE_PARITY_VAULT` | 用于对比索引的冻结 vault 副本 |
| `EXPNOTE_PARITY_PROJECT` | 该副本中的项目目录 |
| `EXPNOTE_PARITY_IMAGES` | 该副本中的插图目录 |

它们的存在是为了让暂停中的 parity 校验能针对一份快照运行。它们不属于用户面，正常
使用时不改变任何行为，命令也从不读取它们。把它们当作内部实现。

## `EXPNOTE_WORKSPACE` —— 不是受支持的变量

不存在 `$EXPNOTE_WORKSPACE`。运行登记的命令按以下顺序找到工作区：

1. 命令行上的 `--workspace <name>` 或 `--workspace-dir <path>`；
2. `~/.config/expnote/config.toml` 中的 `active_workspace`，由
   `expnote workspace use <name>` 设置；
3. 以上都没有时命令失败，并要求执行 `expnote init --workspace <name>` 或
   `expnote workspace use <name>`。

方法论与计划命令用同样的方式找项目：`--project <id>`，然后是 `projects.toml` 中的
`active_project`，然后是 `expnote project use <id>`。设置环境变量没有任何效果，所以
需要特定工作区的脚本应当直接传 `--workspace`，而不要依赖当前活动的工作区。

## 内部变量

代码里还出现两个名字，它们不是给脚本用的：

| 变量 | 作用 |
|---|---|
| `EXPNOTE_READER` | 计算某文档未读反馈时使用的读者身份 |
| `EXPNOTE_WEB_DETACHED_CHILD=1` | 由 `expnote web --detach` 设置在它派生的子进程上，避免子进程再去派生 |
