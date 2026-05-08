# 快速入门

这篇文档带你从零开始跑通一次完整流程：安装 → 初始化 → 输入英文 → 分析 → 复盘 → 导出。

## 前置要求

需要 Python 3.11 或更高版本，以及 uv 包管理器：

```bash
uv --version
python --version
```

## 第一步：安装依赖

在项目根目录执行：

```bash
uv sync
```

它会根据 `pyproject.toml` 和 `uv.lock` 创建或更新本地虚拟环境。

## 第二步：初始化数据库

```bash
uv run english-learn init
```

数据库会建在 `.english-learn/english-learn.sqlite3`。如果数据库已存在，这个命令会执行迁移，保持 schema 最新。

## 第三步：选分析器

默认是 `local` 分析器，用项目内置规则，不需要联网也不需要 API key。第一次建议先用它验证整套流程能不能跑通。

### 用本地分析器试一段

```bash
uv run english-learn check-text "i has a problem and it works in my local."
```

这条命令会把手动输入的英文写入数据库，完成脱敏和分析，然后输出结果。

### 想用 OpenAI 的话

设置好 API key 和模型名，分析器会自动切换到 `openai`：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run english-learn check-text "Can you help me to fix this issue in my local?"
```

也可以显式指定，全局参数要写在子命令前面：

```bash
uv run english-learn --analyzer openai check-text "Can you help me to fix this issue in my local?"
```

OpenAI 分析器只会发送脱敏后的用户文本和来源摘要，不会上传完整的聊天历史。

## (可选) 接入 LanguageTool

LanguageTool 是预检查层，用来补充拼写和基础语法问题。最终要不要生成学习事件，还是由分析器决定：

```bash
uv run english-learn --language-tool-url http://localhost:8081 check-text "i has a problem and it works in my local."
```

后续 `analyze` 也要用的话，同样把 `--language-tool-url` 写在子命令前面：

```bash
uv run english-learn --language-tool-url http://localhost:8081 analyze
```

## 第四步：从聊天记录导入

试试从你日常用的 agent 里导入一些真实的英文。`import` 命令会抽取你写的英文、清洗脱敏、去重，写入待分析队列。它不会调用 AI、不会修改原始文件：

```bash
uv run english-learn import --loader codex --path ./samples
```

`--path` 决定了扫描范围。可以是一个文件、某一天的目录、一个项目目录，也可以是一整个历史根目录。传目录时会递归扫描。**建议第一次先传小范围试试**，比如某一天的目录或单个 JSONL 文件。

常见路径参考：

| 工具 | 路径 |
| --- | --- |
| Codex | `~/.codex/sessions` |
| Claude Code | `~/.claude/projects` |
| OpenCode | `~/.local/share/opencode` 或其下的 `opencode.db` |

导入完成后，运行分析：

```bash
uv run english-learn analyze
```

`import` 只是把原材料准备好，`analyze` 才真正生成候选问题、学习事件和错误模式。

导入不会把所有记录都当成「今天」的。系统会尽可能用原始消息里的时间戳，所以分析旧记录后，用对应日期查看即可：

```bash
uv run english-learn import --loader codex --path ~/.codex/sessions/2026/05/07
uv run english-learn analyze
uv run english-learn review --date 2026-05-07
```

OpenCode 导入：

```bash
uv run english-learn import --loader opencode --path /path/to/opencode/storage
uv run english-learn analyze
```

Claude Code 导入：

```bash
uv run english-learn import --loader claude-code --path /path/to/claude/projects
uv run english-learn analyze
```

## 第五步：查看统计

```bash
uv run english-learn stats
```

会显示输入总数、待分析数、候选问题数、学习事件数和错误模式数。

## 第六步：日复盘

```bash
uv run english-learn review
```

`review` 会挑出当天优先级最高的 2~3 个错误模式，生成 Markdown 复盘报告（含原句、自然表达、来源摘要和练习建议），同时把相关事件标记为已复盘并进入 3 天冷却期。

只想导出文件、不改数据库状态的话，用 `export-daily`：

```bash
uv run english-learn export-daily
```

## 第七步：短陪练

```bash
uv run english-learn practice --rounds 4
```

短陪练会挑一个最值得练习的错误模式，生成 3~5 轮练习。练完后记录结果，系统会自动更新下次复习时间：

```bash
uv run english-learn review-result --pattern-id 1 --result good
```

也可以在生成陪练时直接记录：

```bash
uv run english-learn practice --rounds 4 --result good
```

## 第八步：导出文件

```bash
uv run english-learn export-daily
uv run english-learn export-weekly
uv run english-learn export-handbook
```

导出目录默认是 `exports/english-learn`。所有导出的文件都带有 `<!-- english-learn:generated -->` 标记，下次导入时会被自动跳过。

## 接下来

- 调整配置 → [configuration.md](configuration.md)
- 了解更多导入方式 → [importing-data.md](importing-data.md)
- 深入复盘和练习 → [reviews-and-practice.md](reviews-and-practice.md)
