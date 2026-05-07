# Analysis Pipeline

English Learn 的分析链路从本地输入开始，最终写入学习事件、错误模式和复习状态。

## 总览

流程顺序如下。

```text
loader -> prepare_input -> Store.add_input -> Prechecker -> analyzer -> Store.add_learning_event -> review state
```

每一步都尽量保留来源摘要，并避免把模型回复或导出内容当成用户真实水平证据。

## 输入标准化

loader 输出统一的 `InputRecord`。

| 字段 | 说明 |
| --- | --- |
| `source_type` | 来源类型，比如 `codex`、`opencode`、`claude-code` 或 `manual` |
| `source_id` | 来源内部消息编号 |
| `source_path` | 来源文件或数据库位置 |
| `created_at` | 原始消息时间或文件时间 |
| `session_id` | 会话编号 |
| `text` | 用户文本 |
| `context_tags` | 来源标签 |
| `metadata` | loader 附加信息 |

手动输入通过 `check-text` 进入，同样会被包装成 `InputRecord`。

## 规范化和过滤

`prepare_input` 会做这些处理。

| 步骤 | 行为 |
| --- | --- |
| 生成内容检查 | 跳过包含生成标记的内容 |
| 文本规范化 | 去掉代码块、行内代码和多余空白 |
| 英文占比判断 | 只保留英文占主导且长度足够的片段 |
| 脱敏 | 替换邮箱、网址、密钥、令牌和路径 |
| 哈希 | 生成用于去重的 `content_hash` |

不通过过滤的文本不会写入分析队列。

## 候选预检查

`Prechecker` 先运行本地规则，再按配置调用 LanguageTool。

本地规则覆盖少量高频问题，比如。

| 规则 | 示例 |
| --- | --- |
| `EN_CAPITALIZE_I` | `i` 应写作 `I` |
| `SUBJECT_VERB_AGREEMENT` | `I has` 应写作 `I have` |
| `LOCAL_MACHINE` | `in my local` 更自然地写作 `locally` 或 `on my machine` |
| `DISCUSS_TRANSITIVE` | `discuss about` 应写作 `discuss` |
| `QUESTION_FRAGMENT` | `How to ...` 可以改成完整问题 |

候选问题会写入 `candidate_issues` 表，但候选问题不是最终结论。分析器会决定哪些候选值得保留成学习事件。

## 本地分析器

默认本地分析器由 `analyze_input` 实现，它会把高价值候选规则转成结构化 `LearningEvent`，并额外检查少量自然表达规则。

学习事件包含这些核心字段。

| 字段 | 说明 |
| --- | --- |
| `original_text` | 脱敏后的用户原句 |
| `natural_text` | 更自然或更正确的版本 |
| `issue_type` | 问题类型 |
| `explanation` | 简短解释 |
| `reusable_rule` | 可复用规则 |
| `similar_expressions` | 相似表达 |
| `practice_type` | 推荐练习类型 |
| `severity` | 严重度，范围 1 到 5 |
| `review_priority` | 复习优先级 |
| `output_markdown` | 是否适合 Markdown 输出 |
| `output_anki` | 是否适合后续 Anki 输出 |
| `source_summary` | 来源摘要 |

## OpenAI 兼容分析器

OpenAI 分析器会把脱敏文本、来源摘要和候选问题发送到 OpenAI 兼容 `/chat/completions` 接口，并要求返回 JSON。

请求中只包含当前输入和候选问题，不包含全量历史记录。

响应必须是对象，并包含 `events` 数组。每个事件应包含本地 `LearningEvent` 对应字段。标记为 `ignored: true` 的事件会被丢弃。

## 错误模式合并

写入学习事件时，系统会根据 `issue_type` 和规范化后的 `reusable_rule` 生成模式签名。

```text
issue_type::normalized reusable rule
```

如果签名已存在，系统会更新原错误模式的触发次数、优先级、严重度和最近触发时间。如果签名不存在，系统会创建新的错误模式。

这种设计可以避免每个句子都变成独立知识点，让复盘和陪练围绕稳定的错误模式展开。

## 复习状态

每个错误模式都会有对应的 review state。

| 字段 | 说明 |
| --- | --- |
| `object_type` | 当前为 `pattern` |
| `object_id` | 错误模式编号 |
| `stability` | 稳定度 |
| `difficulty` | 难度 |
| `due_at` | 下次复习时间 |
| `last_reviewed_at` | 最近复习时间 |
| `last_result` | 最近结果 |
| `lapse_count` | 失败次数 |

复习结果使用 `again`、`hard`、`good` 和 `easy`。调度逻辑会根据结果更新下次复习时间。

## 数据表概念

项目通过 SQLAlchemy 和 Alembic 管理 SQLite schema。核心概念包括。

| 概念 | 用途 |
| --- | --- |
| input | 脱敏后的用户输入 |
| candidate issue | 预检查候选问题 |
| learning event | 结构化学习事件 |
| error pattern | 合并后的错误模式 |
| review state | 复习调度状态 |
| review history | 复习历史 |
| practice session | 短陪练记录 |

## 分析建议

日常使用时可以分批分析，避免一次处理过多历史记录。

```bash
uv run english-learn analyze --limit 50
```

如果使用 OpenAI 兼容分析器，建议先用小批量验证输出质量和成本。

```bash
uv run english-learn --analyzer openai analyze --limit 10
```
