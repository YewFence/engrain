# Development

这篇文档说明本地开发、测试、项目结构和提交前检查。

## 环境准备

项目使用 uv 管理依赖。

```bash
uv sync
```

运行命令行入口。

```bash
uv run engrain --help
```

## 运行测试

```bash
uv run pytest
```

当前测试覆盖 loader 过滤、大小写敏感 content cache、稳定 source identity、内容与 occurrence 语义、分析事务幂等与回滚、稳定 PatternKey、POSIX 文件权限、隐私出口、IANA 时区边界、OpenAI 结构化解析、FSRS 调度、active pattern、日复盘状态流、短陪练 session、MCP 契约和周复盘。

## 项目结构

```text
src/engrain/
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
  pattern_keys.py
  practice.py
  precheck.py
  privacy.py
  review.py
  sanitize.py
  scheduler.py
  time_utils.py
  weekly.py
tests/
  test_cli_config_mcp.py
  test_core_invariants.py
  test_migrations.py
  test_pipeline.py
  test_practice_atomicity.py
  test_privacy_boundaries.py
  test_review_practice_flow.py
  test_timezones.py
```

关键模块说明。

| 模块 | 职责 |
| --- | --- |
| `cli.py` | 命令行入口和参数解析 |
| `config.py` | 全局配置解析 |
| `loaders/base.py` | Codex、OpenCode、Claude Code 和通用记录导入 |
| `sanitize.py` | 文本规范化、英文占比判断、脱敏和哈希 |
| `privacy.py` | 公开来源摘要、网络/Markdown 出口路径清理和本地文件权限 |
| `pattern_keys.py` | 稳定、带命名空间的错误模式身份 |
| `precheck.py` | 本地预检查规则和 LanguageTool 调用 |
| `analyze.py` | 本地规则分析器 |
| `llm.py` | OpenAI 兼容分析器 |
| `db.py` | 内容/occurrence 写入、分析事务、observation 和错误模式聚合 |
| `review.py` | 日复盘生成 |
| `weekly.py` | 周统计和周复盘 |
| `time_utils.py` | 系统 IANA 时区检测以及本地日期到 UTC 半开区间的转换 |
| `practice.py` | 短陪练生成 |
| `exporters.py` | Markdown 导出 |
| `mcp_contract.py` | MCP 接口契约 |

## 数据库迁移

项目使用 Alembic 迁移，迁移文件在。

```text
src/engrain/migrations/
```

初始化数据库时会执行。

```bash
uv run engrain init
```

代码中对应 `Store.init()`，它会调用 Alembic upgrade 到 head。

迁移 `0002_occurrences_analysis_runs` 把内容级 `inputs` 与真实 `source_occurrences` 分开，增加 analysis runs、learning observations 和 FSRS 持久化字段，并为旧数据回填 legacy 关系。修改这些表时要同时验证空库升级和已有 0001 数据升级。

当前 content/source identity 的兼容升级是运行时惰性完成的：完全一致的旧 case-insensitive content hash 可升级到大小写敏感 hash；旧的路径相关 occurrence key 可在 provider/session/source 唯一匹配时升级。不要用破坏性批量迁移把大小写变体或不同消息合并起来。

## 添加 loader

新增 loader 时建议保持统一输出 `InputRecord`，并确保只返回用户自己写过的内容。

需要关注这些点。

| 点 | 要求 |
| --- | --- |
| 角色识别 | 跳过 assistant、system、developer、tool 和 function |
| 注入上下文 | 跳过环境、权限、AGENTS 和命令消息 |
| 来源身份 | source key 优先使用 provider/session/source，只有两个稳定 ID 都缺失时才回退路径；公开出口只使用短指纹摘要 |
| 时间 | 尽量使用原消息时间，失败时使用文件时间，并规范化为 UTC 持久化 |
| 测试 | 增加混入系统消息和模型回复的测试 |

## 添加分析规则

本地预检查规则在 `precheck.py`，候选规则转学习事件的 catalog 在 `analyze.py`。

新增规则通常需要同时做三件事。

| 文件 | 修改 |
| --- | --- |
| `precheck.py` | 增加正则、rule id、候选说明和替换建议 |
| `analyze.py` | 在 `candidate_catalog()` 中增加结构化学习事件模板 |
| `tests/test_pipeline.py` | 增加输入样例和断言 |

如果是不用候选问题也能识别的自然表达，可以放在 `naturalness_rules()`。新规则还应提供稳定、带命名空间的 `pattern_key`：内置规则使用 `engrain:<rule-id>`，LanguageTool 使用 `languagetool:<rule-id>`；不要再用可能变化的 `reusable_rule` 文案充当身份。

## OpenAI 分析器约束

OpenAI 分析器通过官方 OpenAI Python SDK 发起流式 Chat Completions JSON mode 请求，在本地拼接 `delta.content` 后解析。最终响应必须是 JSON 对象，顶层字段为 `events`，每个 event 必须可映射到 `LearningEvent`。

低价值或误报问题应返回 `ignored: true`，系统会丢弃这类事件。

默认分析器永远是 `local`；测试 OpenAI 路径时必须显式传 `--analyzer openai` 或设置 `ENGRAIN_ANALYZER=openai`，不能依赖 `OPENAI_MODEL` 自动切换。

## 复习调度

复习调度使用官方 `fsrs` 6.x 包。review state 要持久化 `scheduler_name`、`fsrs_state`、`fsrs_step`、stability、difficulty 和 due time。业务 priority 只用于目标排序，不得写入 FSRS 记忆状态。

只有 `trigger_count > 0` 的 active pattern 可以进入陪练和个人表达手册。重跑分析时若旧事件被替换，需要刷新旧、新 pattern aggregate；零触发行可以保留身份，但不能继续出现在用户练习材料中。

## 时间、统计与文件权限不变量

- 数据库时间使用 UTC；用户传入的日/周是配置 IANA 时区中的本地日期，查询前转换成 UTC 半开区间。周 payload 的 `end` 是排他的下周一，Markdown 标题显示包含性的周日。
- 每千词 occurrence rate 的分母只统计已分析 occurrence；pending occurrence 不应影响 `word_count` 或 `occurrence_count`。
- `content_hash` 保留大小写；`i` 与 `I` 必须拥有不同 content/analysis identity。
- POSIX 下数据库和导出文件为 `0600`，新建应用/导出目录为 `0700`。对既有目录不要擅自 chmod。

## 文档约束

README 负责快速理解和入口索引，`docs` 负责完整使用说明。新增命令、参数或导出行为时，应同步更新 README 和对应 docs 文件。

## 提交前检查

推荐在提交前运行。

```bash
uv run pytest
```

如果修改了命令行行为，也建议查看帮助输出。

```bash
uv run engrain --help
```
