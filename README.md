# Engrain

Engrain 是一个本地优先的英语学习助手。它会从你日常写的英文里提取素材，自动完成脱敏、分析、错误归类，然后帮你安排复习和短陪练，最后导出 Markdown 方便随时翻看。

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
| 官方 FSRS 6.x 复习调度 | 已支持 |
| Markdown 导出 | 已支持 |
| MCP 接口契约输出 | 已支持 |

## 安装

需要 Python 3.11 及以上版本，用 uv 管理依赖。

```bash
uv sync
```

初始化本地数据库：

```bash
uv run engrain init
```

数据库和导出文件默认放在 XDG 用户数据目录：

```text
$XDG_DATA_HOME/engrain/engrain.sqlite3
$XDG_DATA_HOME/engrain/exports
```

没有设置 `XDG_DATA_HOME` 时，对应 `~/.local/share/engrain/engrain.sqlite3` 和 `~/.local/share/engrain/exports`。因此从不同工作目录运行 Engrain，也会使用同一份默认数据。

在 POSIX 系统上，新建的应用数据目录使用 `0700`，SQLite 数据库和 Markdown 导出文件使用 `0600`，默认只允许当前用户访问。

## 快速开始

第一次用建议先跑一遍完整流程，感受一下从输入到复盘的全过程。

### 1. 先试一段英文

默认使用本地规则分析器，不需要联网、不需要 API key，开箱即用：

```bash
uv run engrain check-text "i has a problem and it works in my local."
```

`check-text` 默认只输出候选问题和学习事件，不写入长期学习画像。确认要保存这次真实出现时，显式加上 `--save`：

```bash
uv run engrain check-text "i has a problem and it works in my local." --save
```

### 2. (可选) 切换到 OpenAI 分析器

如果你有 OpenAI 兼容的 API，先设置凭据和模型，再显式选择 `openai` 分析器：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run engrain --analyzer openai check-text "Can you help me to fix this issue in my local?"
```

例如，使用 DeepSeek 的 OpenAI-compatible 接口：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="deepseek-v4-pro"
export OPENAI_BASE_URL="https://api.deepseek.com"
uv run engrain --analyzer openai check-text "Can you help me to fix this issue in my local?"
```

也可以通过环境变量持续启用：

```bash
export ENGRAIN_ANALYZER="openai"
uv run engrain check-text "Can you help me to fix this issue in my local?"
```

仅设置 `OPENAI_MODEL` 或 `OPENAI_CHAT_MODEL` 不会改变默认分析器；默认始终是离线的 `local`。OpenAI 路径使用官方 Python SDK，以流式 Chat Completions JSON mode 获取结构化结果，同时保留对 OpenAI-compatible 网关的兼容性。流式内容会在本地拼接完成后再进行 JSON 校验和落库。

`analyze` 会把批次大小、当前输入、单条耗时和失败原因作为日志写到 stderr。收到首个响应 chunk 时会立即记录；之后每 15 秒输出一次心跳，包含累计 chunk 数和最近一次流式活动时间。最终汇总 JSON 仍写到 stdout，不影响脚本解析。

### 3. (可选) 接入 LanguageTool

LanguageTool 是预检查层，会先帮你找出拼写和基础语法问题，再交给分析器判断要不要沉淀成学习事件：

```bash
uv run engrain --language-tool-url http://localhost:8081 check-text "i has a problem and it works in my local."
```

### 4. 从聊天记录导入

`import` 命令从你的 agent 聊天记录里抽取出你写过的英文，做清洗和脱敏后写入本地数据库。完全相同、大小写也一致的文本只保留一份待分析内容，但每条不同来源消息对应的真实出现都会单独记录；`i` 和 `I` 会分开分析。来源 identity 优先使用 provider/session/source，所以移动同一份日志不会制造新 occurrence。导入不会调用 AI，也不会修改原始文件：

```bash
uv run engrain import --loader codex --path ~/.codex/sessions/2026/5/8
uv run engrain analyze
```

`--path` 决定了扫描范围，可以是一个文件、某一天的目录，也可以是整个历史根目录。传目录时会递归扫描。建议第一次先传一个小范围试试，比如某一天的目录或单个 JSONL 文件。

常见路径：Codex 是 `~/.codex/sessions`，Claude Code 是 `~/.claude/projects`，OpenCode 是 `~/.local/share/opencode` 或里面的 `opencode.db`。

### 5. 查看统计

```bash
uv run engrain stats
```

### 6. 日复盘

`review` 会从 FSRS 已到期的错误模式中挑出最值得关注的 2~3 个，并配上最近的真实例句。默认只是预览；确认完成后会按 `good` 更新 FSRS，也可以显式选择其他结果：

```bash
uv run engrain review
uv run engrain review --complete
uv run engrain review --complete --result hard
```

如果只想导出文件不修改状态，用 `export-daily`。

### 7. 周复盘

周复盘按同一本地时区回顾周一到周日的重点模式、改善情况和复习薄弱项：

```bash
uv run engrain weekly-review
```

### 8. 短陪练

`practice` 只会从 `trigger_count > 0` 的 active pattern 中挑选需要复习的目标，创建带 `session_id` 的 3~5 轮练习。练完后用 `practice-result` 精确完成这一次会话，系统会自动更新下次复习时间：

```bash
uv run engrain practice
uv run engrain practice-result --session-id 42 --result good
```

### 9. 导出文件

```bash
uv run engrain export-daily
uv run engrain export-weekly
uv run engrain export-handbook
```

## 常用命令

| 命令 | 用途 |
| --- | --- |
| `engrain init` | 初始化或迁移本地数据库 |
| `engrain import --loader codex --path PATH` | 从 Codex 导入用户英文 |
| `engrain import --loader opencode --path PATH` | 从 OpenCode 导入用户英文 |
| `engrain import --loader claude-code --path PATH` | 从 Claude Code 导入用户英文 |
| `engrain analyze --limit 100` | 分析待处理文本，生成学习事件 |
| `engrain check-text TEXT` | 临时分析一段英文，不保存 |
| `engrain check-text TEXT --save` | 分析并保存这次真实出现 |
| `engrain review --date YYYY-MM-DD` | 预览截至该日期已到期的复习队列 |
| `engrain review --complete --result good` | 完成日复盘并更新 FSRS 调度 |
| `engrain weekly-stats --week YYYY-MM-DD` | 输出周统计 JSON |
| `engrain weekly-review --week YYYY-MM-DD` | 生成周复盘 |
| `engrain practice --rounds 4` | 生成一次短陪练 |
| `engrain practice-result --session-id ID --result good` | 完成指定短陪练会话 |
| `engrain review-result --pattern-id ID --result good` | 记录复习结果 |
| `engrain export-daily` | 纯读取地导出日复盘 Markdown |
| `engrain export-weekly` | 导出周复盘 Markdown |
| `engrain export-handbook` | 导出个人表达手册 |
| `engrain stats` | 查看数据库统计 |
| `engrain mcp-contract` | 输出 MCP 接口契约 |

所有命令都可以加全局参数来覆盖默认配置：

```bash
uv run engrain --db ./data/english.sqlite3 --export-dir ./notes --timezone Asia/Shanghai review
```

## 分析器配置

默认用本地规则分析器，不需要联网。即使环境里已经有 `OPENAI_MODEL`，也不会自动发送请求。

想用 OpenAI 兼容接口时，设置凭据后还要显式选择分析器：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run engrain --analyzer openai analyze
```

自定义 OpenAI-compatible endpoint 时，设置 `OPENAI_BASE_URL`。例如使用 DeepSeek：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="deepseek-v4-pro"
export OPENAI_BASE_URL="https://api.deepseek.com"
uv run engrain --analyzer openai analyze
```

可用的环境变量：

| 变量 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` | API 密钥 |
| `OPENAI_MODEL` | 模型名称 |
| `OPENAI_CHAT_MODEL` | `OPENAI_MODEL` 的别名，二选一 |
| `OPENAI_BASE_URL` | 接口地址，默认 `https://api.openai.com/v1` |
| `ENGRAIN_ANALYZER` | 分析器类型：`local` 或 `openai` |
| `ENGRAIN_DB` | SQLite 数据库路径 |
| `ENGRAIN_EXPORT_DIR` | Markdown 导出目录 |
| `ENGRAIN_LANGUAGE_TOOL_URL` | LanguageTool 服务地址 |
| `ENGRAIN_TIMEZONE` | 日/周边界使用的 IANA 时区，默认自动检测系统时区 |

也可以用命令行参数：

```bash
uv run engrain --analyzer openai --openai-model gpt-4.1-mini analyze
```

排查慢请求时，可以先限制为一条。`--openai-timeout` 仍可按模型特点调整，不必为了长推理刻意设得很短：

```bash
uv run engrain --analyzer openai analyze --limit 1
```

## LanguageTool

项目内置了少量本地预检查规则。你也可以接入 LanguageTool 来补充拼写、语法和风格检查：

```bash
uv run engrain --language-tool-url http://localhost:8081 analyze
```

LanguageTool 的结果只作为候选问题进入分析链，最终是否成为学习事件由分析器决定。

## 数据与隐私

项目默认一切数据都留在本地——数据库、导出文件和复习状态位于 XDG 用户数据目录，不依赖当前工作目录。POSIX 下数据库与导出文件会收紧到 `0600`，新建应用目录为 `0700`。只有显式启用 OpenAI 分析器或 OpenAI 周复盘渲染器时，才会发出模型请求。

导入时，系统提示、开发者提示、工具消息、模型回复和带生成标记的 Markdown 都会被跳过，只保留你自己写的、以英文为主的内容。分析前还会对邮箱、网址、密钥、令牌和本地路径做脱敏。来源路径仅留在本地 occurrence 记录中用于追溯；学习事件、OpenAI 请求和 Markdown 导出使用 `provider#短指纹` 形式的公开来源摘要。

所有导出的 Markdown 都包含生成标记：

```html
<!-- engrain:generated -->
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
uv run engrain --help
uv run engrain analyze --help
```

主要代码在 `src/engrain`，测试在 `tests`。

## 许可证

MIT License，版权归 2026 YewFence 所有。
