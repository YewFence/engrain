# English Learn

English Learn 是一个本地优先的英语学习代理，用来从真实写作场景里抽取用户自己写过的英文，完成脱敏、预检查、结构化分析、错误模式合并、复习调度、短陪练和 Markdown 导出。

项目的目标不是替代通用语法检查器，也不是做课程平台，而是把日常和人工智能代理协作时写过的英文沉淀成可复盘、可练习、可长期跟踪的个人学习事件库。

## 功能概览

| 能力 | 当前状态 |
| --- | --- |
| 本地 SQLite 学习事件库 | 已支持 |
| Codex 记录导入 | 已支持 |
| OpenCode 记录导入 | 已支持 |
| Claude Code 记录导入 | 已支持 |
| 用户文本过滤和脱敏 | 已支持 |
| 本地规则预检查 | 已支持 |
| 可选 LanguageTool 预检查 | 已支持 |
| 本地规则分析器 | 已支持 |
| OpenAI 兼容分析器 | 已支持 |
| 日复盘和周复盘 | 已支持 |
| 短陪练和复习结果记录 | 已支持 |
| Markdown 导出 | 已支持 |
| MCP 接口契约输出 | 已支持接口契约 |

## 安装

本项目使用 Python 3.11 或更高版本，并使用 uv 管理依赖。

```bash
uv sync
```

初始化本地数据库。

```bash
uv run english-learn init
```

默认数据库路径是 `.english-learn/english-learn.sqlite3`，默认导出目录是 `exports/english-learn`。

## 快速开始

用一段手写英文做一次检查。

```bash
uv run english-learn check-text "i has a problem and it works in my local."
```

查看数据库统计。

```bash
uv run english-learn stats
```

从本地代理记录导入英文输入。

```bash
uv run english-learn import --loader codex --path ./samples
uv run english-learn analyze
```

生成日复盘、周复盘和短陪练。

```bash
uv run english-learn review
uv run english-learn weekly-review
uv run english-learn practice
```

导出 Markdown 文件。

```bash
uv run english-learn export-daily
uv run english-learn export-weekly
uv run english-learn export-handbook
```

## 常用命令

| 命令 | 用途 |
| --- | --- |
| `english-learn init` | 初始化或迁移本地 SQLite 数据库 |
| `english-learn import --loader codex --path PATH` | 从 Codex 记录导入用户英文 |
| `english-learn import --loader opencode --path PATH` | 从 OpenCode 记录导入用户英文 |
| `english-learn import --loader claude-code --path PATH` | 从 Claude Code 记录导入用户英文 |
| `english-learn analyze --limit 100` | 分析待处理输入并生成学习事件 |
| `english-learn check-text TEXT` | 检查一段手动输入的英文并写入事件库 |
| `english-learn review --date YYYY-MM-DD` | 输出日复盘 |
| `english-learn weekly-stats --week YYYY-MM-DD` | 输出周统计 JSON |
| `english-learn weekly-review --week YYYY-MM-DD` | 输出周复盘 Markdown |
| `english-learn practice --rounds 4` | 生成一次短陪练 |
| `english-learn review-result --pattern-id ID --result good` | 记录复习结果 |
| `english-learn export-daily` | 导出日复盘 Markdown |
| `english-learn export-weekly` | 导出周复盘 Markdown |
| `english-learn export-handbook` | 导出个人表达手册 |
| `english-learn stats` | 查看数据库统计 |
| `english-learn mcp-contract` | 输出 MCP 接口契约 |

所有命令都可以使用全局参数覆盖默认配置。

```bash
uv run english-learn --db ./data/english.sqlite3 --export-dir ./notes review
```

## 分析器配置

默认情况下，如果没有配置 OpenAI 模型，项目会使用本地规则分析器，它不需要网络。

如果想使用 OpenAI 兼容接口，可以设置环境变量。

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run english-learn --analyzer openai analyze
```

可选配置如下。

| 配置 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` | OpenAI 兼容接口密钥 |
| `OPENAI_MODEL` | 分析使用的模型名 |
| `OPENAI_CHAT_MODEL` | `OPENAI_MODEL` 的兼容别名 |
| `OPENAI_BASE_URL` | OpenAI 兼容接口地址，默认是 `https://api.openai.com/v1` |
| `ENGLISH_LEARN_ANALYZER` | 分析器类型，支持 `local` 和 `openai` |

也可以用命令行参数指定。

```bash
uv run english-learn --analyzer openai --openai-model gpt-4.1-mini analyze
```

## LanguageTool

项目内置了少量本地预检查规则，也可以接入本地或远端 LanguageTool 服务，用来补充拼写、语法和风格候选信号。

```bash
uv run english-learn --language-tool-url http://localhost:8081 analyze
```

LanguageTool 的结果只会作为候选问题进入分析链，不会直接作为最终学习事件。

## 数据和隐私

项目默认本地优先，数据库、导出文件和复习状态都保存在当前工作区下。

导入阶段会跳过系统提示、开发者提示、工具消息、模型回复和带生成标记的 Markdown，只保留用户自己写过且英文占主导的内容。分析前会对邮箱、网址、密钥、令牌和常见本地路径做脱敏处理。

所有由项目导出的 Markdown 都带有生成标记。

```html
<!-- english-learn:generated -->
```

再次导入时，带有这个标记的内容会被跳过，避免把生成内容误当成用户真实英文。

## 文档

完整使用文档放在 `docs` 目录。

| 文档 | 内容 |
| --- | --- |
| [docs/getting-started.md](docs/getting-started.md) | 从安装到完成第一次复盘 |
| [docs/configuration.md](docs/configuration.md) | 数据库、导出目录、分析器和 LanguageTool 配置 |
| [docs/importing-data.md](docs/importing-data.md) | Codex、OpenCode 和 Claude Code 导入说明 |
| [docs/analysis-pipeline.md](docs/analysis-pipeline.md) | 清洗、脱敏、预检查、分析和错误模式合并流程 |
| [docs/reviews-and-practice.md](docs/reviews-and-practice.md) | 日复盘、周复盘、短陪练和复习结果 |
| [docs/exports.md](docs/exports.md) | Markdown 导出文件和生成标记 |
| [docs/privacy.md](docs/privacy.md) | 数据边界、脱敏规则和输入隔离 |
| [docs/mcp-contract.md](docs/mcp-contract.md) | MCP 接口契约说明 |
| [docs/development.md](docs/development.md) | 本地开发、测试和项目结构 |
| [docs/troubleshooting.md](docs/troubleshooting.md) | 常见问题排查 |

## 开发

运行测试。

```bash
uv run pytest
```

查看命令行帮助。

```bash
uv run english-learn --help
uv run english-learn analyze --help
```

项目主要代码位于 `src/english_learn`，测试位于 `tests`。

## 许可证

本项目使用 MIT License，版权归 2026 YewFence 所有。
