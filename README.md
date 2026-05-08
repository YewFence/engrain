# English Learn

English Learn 是一个本地优先的英语学习助手。它会从你日常写的英文里提取素材，自动完成脱敏、分析、错误归类，然后帮你安排复习和短陪练，最后导出 Markdown 方便随时翻看。

简单来说，它不替代语法检查器，也不是在线课程平台。它只做一件事：把你跟 AI 协作时写过的英文沉淀下来，变成可以复盘、可以练习、可以长期跟踪的个人学习笔记。

## 功能概览

| 能力 | 状态 |
| --- | --- |
| 本地 SQLite 学习事件库 | 已支持 |
| Codex 记录导入 | 已支持 |
| OpenCode 记录导入 | 已支持 |
| Claude Code 记录导入 | 已支持 |
| 文本过滤与脱敏 | 已支持 |
| 本地规则预检查 | 已支持 |
| 可选 LanguageTool 预检查 | 已支持 |
| 本地规则分析器 | 已支持 |
| OpenAI 兼容分析器 | 已支持 |
| 日复盘与周复盘 | 已支持 |
| 短陪练与复习结果记录 | 已支持 |
| Markdown 导出 | 已支持 |
| MCP 接口契约输出 | 已支持 |

## 安装

需要 Python 3.11 及以上版本，用 uv 管理依赖。

```bash
uv sync
```

初始化本地数据库：

```bash
uv run english-learn init
```

数据库默认放在 `.english-learn/english-learn.sqlite3`，导出文件默认放在 `exports/english-learn`。

## 快速开始

第一次用建议先跑一遍完整流程，感受一下从输入到复盘的全过程。

### 1. 先试一段英文

默认使用本地规则分析器，不需要联网、不需要 API key，开箱即用：

```bash
uv run english-learn check-text "i has a problem and it works in my local."
```

### 2. (可选) 切换到 OpenAI 分析器

如果你有 OpenAI 兼容的 API，设置好环境变量后分析器会自动切换：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run english-learn check-text "Can you help me to fix this issue in my local?"
```

也可以显式指定分析器：

```bash
uv run english-learn --analyzer openai check-text "Can you help me to fix this issue in my local?"
```

### 3. (可选) 接入 LanguageTool

LanguageTool 是预检查层，会先帮你找出拼写和基础语法问题，再交给分析器判断要不要沉淀成学习事件：

```bash
uv run english-learn --language-tool-url http://localhost:8081 check-text "i has a problem and it works in my local."
```

### 4. 从聊天记录导入

`import` 命令从你的 agent 聊天记录里抽取出你写过的英文，做清洗、脱敏、去重后写入待分析队列。它不会调用 AI、不会修改原始文件：

```bash
uv run english-learn import --loader codex --path ~/.codex/sessions/2026/5/8
uv run english-learn analyze
```

`--path` 决定了扫描范围，可以是一个文件、某一天的目录，也可以是整个历史根目录。传目录时会递归扫描。建议第一次先传一个小范围试试，比如某一天的目录或单个 JSONL 文件。

常见路径：Codex 是 `~/.codex/sessions`，Claude Code 是 `~/.claude/projects`，OpenCode 是 `~/.local/share/opencode` 或里面的 `opencode.db`。

### 5. 查看统计

```bash
uv run english-learn stats
```

### 6. 日复盘

`review` 会挑出当天最值得关注的 2~3 个错误模式，打印 Markdown 复盘报告，同时把相关事件标记为已复盘并进入 3 天冷却期：

```bash
uv run english-learn review
```

如果只想导出文件不修改状态，用 `export-daily`。

### 7. 周复盘

周复盘帮你回顾一周的重点模式、改善情况和复习薄弱项：

```bash
uv run english-learn weekly-review
```

### 8. 短陪练

`practice` 会挑一个需要复习的错误模式，生成 3~5 轮练习。练完后用 `review-result` 或 `practice --result` 记录结果，系统会自动更新下次复习时间：

```bash
uv run english-learn practice
uv run english-learn practice --rounds 4 --result good
```

### 9. 导出文件

```bash
uv run english-learn export-daily
uv run english-learn export-weekly
uv run english-learn export-handbook
```

## 常用命令

| 命令 | 用途 |
| --- | --- |
| `english-learn init` | 初始化或迁移本地数据库 |
| `english-learn import --loader codex --path PATH` | 从 Codex 导入用户英文 |
| `english-learn import --loader opencode --path PATH` | 从 OpenCode 导入用户英文 |
| `english-learn import --loader claude-code --path PATH` | 从 Claude Code 导入用户英文 |
| `english-learn analyze --limit 100` | 分析待处理文本，生成学习事件 |
| `english-learn check-text TEXT` | 手动输入一段英文并分析 |
| `english-learn review --date YYYY-MM-DD` | 生成日复盘 |
| `english-learn weekly-stats --week YYYY-MM-DD` | 输出周统计 JSON |
| `english-learn weekly-review --week YYYY-MM-DD` | 生成周复盘 |
| `english-learn practice --rounds 4` | 生成一次短陪练 |
| `english-learn review-result --pattern-id ID --result good` | 记录复习结果 |
| `english-learn export-daily` | 导出日复盘 Markdown |
| `english-learn export-weekly` | 导出周复盘 Markdown |
| `english-learn export-handbook` | 导出个人表达手册 |
| `english-learn stats` | 查看数据库统计 |
| `english-learn mcp-contract` | 输出 MCP 接口契约 |

所有命令都可以加全局参数来覆盖默认配置：

```bash
uv run english-learn --db ./data/english.sqlite3 --export-dir ./notes review
```

## 分析器配置

不配置 OpenAI 的话，默认用本地规则分析器，不需要联网。

想用 OpenAI 兼容接口时，设置环境变量即可：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run english-learn --analyzer openai analyze
```

可用的环境变量：

| 变量 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` | API 密钥 |
| `OPENAI_MODEL` | 模型名称 |
| `OPENAI_CHAT_MODEL` | `OPENAI_MODEL` 的别名，二选一 |
| `OPENAI_BASE_URL` | 接口地址，默认 `https://api.openai.com/v1` |
| `ENGLISH_LEARN_ANALYZER` | 分析器类型：`local` 或 `openai` |

也可以用命令行参数：

```bash
uv run english-learn --analyzer openai --openai-model gpt-4.1-mini analyze
```

## LanguageTool

项目内置了少量本地预检查规则。你也可以接入 LanguageTool 来补充拼写、语法和风格检查：

```bash
uv run english-learn --language-tool-url http://localhost:8081 analyze
```

LanguageTool 的结果只作为候选问题进入分析链，最终是否成为学习事件由分析器决定。

## 数据与隐私

项目默认一切数据都留在本地——数据库、导出文件、复习状态都在当前工作目录下。

导入时，系统提示、开发者提示、工具消息、模型回复和带生成标记的 Markdown 都会被跳过，只保留你自己写的、以英文为主的内容。分析前还会对邮箱、网址、密钥、令牌和本地路径做脱敏。

所有导出的 Markdown 都包含生成标记：

```html
<!-- english-learn:generated -->
```

下次导入时，带这个标记的内容会被自动跳过，避免把机器生成的内容误当成你的英文。

## 文档

详细文档在 `docs` 目录下：

| 文档 | 内容 |
| --- | --- |
| [docs/getting-started.md](docs/getting-started.md) | 从安装到第一次复盘 |
| [docs/configuration.md](docs/configuration.md) | 数据库、导出、分析器和 LanguageTool 配置 |
| [docs/importing-data.md](docs/importing-data.md) | Codex、OpenCode、Claude Code 导入说明 |
| [docs/analysis-pipeline.md](docs/analysis-pipeline.md) | 清洗、脱敏、预检查、分析和错误合并流程 |
| [docs/reviews-and-practice.md](docs/reviews-and-practice.md) | 日复盘、周复盘、短陪练和复习结果 |
| [docs/exports.md](docs/exports.md) | Markdown 导出和生成标记 |
| [docs/privacy.md](docs/privacy.md) | 数据边界、脱敏规则和输入隔离 |
| [docs/mcp-contract.md](docs/mcp-contract.md) | MCP 接口契约说明 |
| [docs/development.md](docs/development.md) | 本地开发、测试和项目结构 |
| [docs/troubleshooting.md](docs/troubleshooting.md) | 常见问题排查 |

## 开发

运行测试：

```bash
uv run pytest
```

查看命令行帮助：

```bash
uv run english-learn --help
uv run english-learn analyze --help
```

主要代码在 `src/english_learn`，测试在 `tests`。

## 许可证

MIT License，版权归 2026 YewFence 所有。
