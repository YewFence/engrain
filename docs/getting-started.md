# Getting Started

这篇文档从空环境开始，带你完成一次最小闭环，包括安装依赖、初始化数据库、检查一段英文、生成复盘和导出 Markdown。

## 前置要求

English Learn 需要 Python 3.11 或更高版本，并使用 uv 管理依赖。

```bash
uv --version
python --version
```

如果当前环境没有 Python 3.11，可以先用你本机的 Python 管理工具安装，项目本身不强制绑定具体 Python 发行版。

## 安装依赖

在项目根目录执行。

```bash
uv sync
```

这个命令会根据 `pyproject.toml` 和 `uv.lock` 创建或更新本地虚拟环境。

## 初始化数据库

```bash
uv run english-learn init
```

默认数据库会创建在 `.english-learn/english-learn.sqlite3`。如果数据库已经存在，这个命令会执行迁移，让 schema 保持最新。

## 检查一段英文

```bash
uv run english-learn check-text "i has a problem and it works in my local."
```

这条命令会把手动输入当作 `manual` 来源写入数据库，执行脱敏、候选检查和分析，然后输出存储结果和学习事件编号。

## 查看统计

```bash
uv run english-learn stats
```

输出会包含输入数、待分析输入数、候选问题数、学习事件数和错误模式数。

## 生成日复盘

```bash
uv run english-learn review
```

日复盘会选择优先级较高的错误模式，包含用户原句、自然表达、来源摘要和下一步练习建议。被复盘过的模式会进入冷却期，短时间内不会反复出现。

## 生成短陪练

```bash
uv run english-learn practice --rounds 4
```

短陪练默认选择一个最值得练习的错误模式，轮次会被限制在 3 到 5 之间。

练习完成后，可以记录结果。

```bash
uv run english-learn review-result --pattern-id 1 --result good
```

如果你已经知道本次 `practice` 命中的模式，也可以直接在生成陪练时记录结果。

```bash
uv run english-learn practice --rounds 4 --result good
```

## 导出 Markdown

```bash
uv run english-learn export-daily
uv run english-learn export-weekly
uv run english-learn export-handbook
```

默认导出目录是 `exports/english-learn`，导出的文件都带有 `<!-- english-learn:generated -->` 标记，后续导入时会自动跳过。

## 使用真实代理记录

从 Codex 记录导入。

```bash
uv run english-learn import --loader codex --path /path/to/codex/history
uv run english-learn analyze
```

从 OpenCode 记录导入。

```bash
uv run english-learn import --loader opencode --path /path/to/opencode/storage
uv run english-learn analyze
```

从 Claude Code 记录导入。

```bash
uv run english-learn import --loader claude-code --path /path/to/claude/projects
uv run english-learn analyze
```

导入命令只负责把符合条件的用户英文写入待分析队列，`analyze` 才会把待分析输入转成候选问题、学习事件和错误模式。

## 下一步

常用配置见 [configuration.md](configuration.md)，导入细节见 [importing-data.md](importing-data.md)，复盘和陪练见 [reviews-and-practice.md](reviews-and-practice.md)。
