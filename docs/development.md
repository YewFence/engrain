# Development

这篇文档说明本地开发、测试、项目结构和提交前检查。

## 环境准备

项目使用 uv 管理依赖。

```bash
uv sync
```

运行命令行入口。

```bash
uv run english-learn --help
```

## 运行测试

```bash
uv run pytest
```

当前测试覆盖 loader 过滤、重复导入、分析管线、OpenAI 结构化解析、短陪练、MCP 契约和周复盘。

## 项目结构

```text
src/english_learn/
  analyze.py
  cli.py
  config.py
  db.py
  exporters.py
  llm.py
  loaders/
  mcp_contract.py
  migrations/
  models.py
  orm.py
  practice.py
  precheck.py
  review.py
  sanitize.py
  scheduler.py
  weekly.py
tests/
  test_pipeline.py
```

关键模块说明。

| 模块 | 职责 |
| --- | --- |
| `cli.py` | 命令行入口和参数解析 |
| `config.py` | 全局配置解析 |
| `loaders/base.py` | Codex、OpenCode、Claude Code 和通用记录导入 |
| `sanitize.py` | 文本规范化、英文占比判断、脱敏和哈希 |
| `precheck.py` | 本地预检查规则和 LanguageTool 调用 |
| `analyze.py` | 本地规则分析器 |
| `llm.py` | OpenAI 兼容分析器 |
| `db.py` | 数据库访问和错误模式合并 |
| `review.py` | 日复盘生成 |
| `weekly.py` | 周统计和周复盘 |
| `practice.py` | 短陪练生成 |
| `exporters.py` | Markdown 导出 |
| `mcp_contract.py` | MCP 接口契约 |

## 数据库迁移

项目使用 Alembic 迁移，迁移文件在。

```text
src/english_learn/migrations/
```

初始化数据库时会执行。

```bash
uv run english-learn init
```

代码中对应 `Store.init()`，它会调用 Alembic upgrade 到 head。

## 添加 loader

新增 loader 时建议保持统一输出 `InputRecord`，并确保只返回用户自己写过的内容。

需要关注这些点。

| 点 | 要求 |
| --- | --- |
| 角色识别 | 跳过 assistant、system、developer、tool 和 function |
| 注入上下文 | 跳过环境、权限、AGENTS 和命令消息 |
| 来源摘要 | 保留 source type、session id、source id 和 path |
| 时间 | 尽量使用原消息时间，失败时使用文件时间 |
| 测试 | 增加混入系统消息和模型回复的测试 |

## 添加分析规则

本地预检查规则在 `precheck.py`，候选规则转学习事件的 catalog 在 `analyze.py`。

新增规则通常需要同时做三件事。

| 文件 | 修改 |
| --- | --- |
| `precheck.py` | 增加正则、rule id、候选说明和替换建议 |
| `analyze.py` | 在 `candidate_catalog()` 中增加结构化学习事件模板 |
| `tests/test_pipeline.py` | 增加输入样例和断言 |

如果是不用候选问题也能识别的自然表达，可以放在 `naturalness_rules()`。

## OpenAI 分析器约束

OpenAI 分析器必须返回 JSON 对象，顶层字段为 `events`。每个 event 必须可映射到 `LearningEvent`。

低价值或误报问题应返回 `ignored: true`，系统会丢弃这类事件。

## 文档约束

README 负责快速理解和入口索引，`docs` 负责完整使用说明。新增命令、参数或导出行为时，应同步更新 README 和对应 docs 文件。

## 提交前检查

推荐在提交前运行。

```bash
uv run pytest
```

如果修改了命令行行为，也建议查看帮助输出。

```bash
uv run english-learn --help
```
