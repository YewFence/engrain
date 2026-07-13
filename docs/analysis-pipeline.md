# Analysis Pipeline

Engrain 的分析链路从本地来源 occurrence 开始，把「内容分析」和「真实出现次数」分开保存，最终写入学习事件、错误模式、observation 和复习状态。

## 总览

流程顺序如下。

```text
loader
  -> prepare_input
  -> Store.ingest_input (unique content + source occurrence)
  -> Store.claim_analysis
  -> Prechecker
  -> analyzer
  -> Store.complete_analysis (event + pattern + observation + review state)
```

每一步都尽量保留真实发生时间和公开来源摘要，并避免把模型回复或导出内容当成用户真实水平证据。候选问题、学习事件、错误模式、observation、复习初始状态和 analysis run 完成状态由一个事务提交；中途失败会整体回滚。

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

手动输入通过 `check-text` 进入，同样会先被包装成 `InputRecord`。默认命令只在内存中分析并打印结果；`check-text TEXT --save` 才会调用 `Store.ingest_input`，把这次 occurrence 纳入长期画像。

## 规范化和过滤

`prepare_input` 会做这些处理。

| 步骤 | 行为 |
| --- | --- |
| 生成内容检查 | 跳过包含生成标记的内容 |
| 文本规范化 | 去掉代码块、行内代码和多余空白 |
| 英文占比判断 | 只保留英文占主导且长度足够的片段 |
| 脱敏 | 替换邮箱、网址、密钥、令牌和路径 |
| 哈希 | 生成保留大小写、用于复用唯一内容的 `content_hash` |

不通过过滤的文本不会写入分析队列。

## 内容与 occurrence

`content_hash` 只用于避免对同一份脱敏内容重复分析，不用于抹掉实际出现次数。文本规范化会整理代码和空白，但 hash 不再 `casefold`：`i` 与 `I` 是不同分析身份。

| 记录 | 语义 |
| --- | --- |
| `inputs` | 唯一脱敏内容；同一句规范化文本通常只有一行 |
| `source_occurrences` | 一次真实来源出现，保存稳定 source key、UTC `occurred_at` 和本地追溯信息 |
| `analysis_runs` | 某份内容在指定分析器、模型、prompt/schema 版本下的一次可重试分析 |
| `learning_events` | 内容级的结构化分析结论 |
| `learning_observations` | 某个 learning event / pattern 在某次 source occurrence 上的实际观察 |

大小写一致的相同内容通过不同 source key（例如不同会话或消息）出现时，会复用 `inputs` 和已成功的分析结果，但新增 `source_occurrences`，并为已有学习事件物化新的 `learning_observations`。只有完全相同的 source occurrence 再次导入时才幂等跳过；同一个 source key 对应不同内容会报错。

source key 由 provider、session ID 和 source ID 组成。只要 session/source 任一稳定 ID 存在，文件路径就不参与 key，因此把同一日志移动到新目录后重导不会新增 occurrence；两个 ID 都缺失时才回退到路径。

旧数据库的兼容采用惰性接纳：旧的路径相关 source key 可以通过唯一的 provider/session/source 匹配升级；旧的大小写不敏感 content hash 只有在完整文本也完全一致时才升级到当前 hash。大小写变体绝不会复用错误的旧分析缓存。

## 时间与统计边界

occurrence、observation、analysis 和 review 时间统一以 UTC 持久化。日/周 API 接收本地日期和 IANA 时区，把每个本地午夜独立转换成 UTC，使用半开区间 `[start, end)` 查询；这也覆盖夏令时造成的 23 或 25 小时本地日。

周统计的 occurrence rate 以每千英文词表示。分母只计入已经分析、`analyzed_at` 非空的 source occurrences；尚在 pending 的输入不会稀释错误率。机器 payload 的周 `end` 是排他的下周一，Markdown 标题则显示包含性的周日。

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
| `pattern_key` | 稳定、带命名空间的错误模式身份 |
| `similar_expressions` | 相似表达 |
| `practice_type` | 推荐练习类型 |
| `severity` | 严重度，范围 1 到 5 |
| `review_priority` | 复习优先级 |
| `output_markdown` | 是否适合 Markdown 输出 |
| `output_anki` | 是否适合后续 Anki 输出 |
| `source_summary` | 公开来源摘要，格式为 `provider#16位短指纹`，不包含 session/source 原值或本地路径 |

## OpenAI 兼容分析器

OpenAI 分析器使用官方 OpenAI Python SDK，把脱敏文本、公开来源摘要和候选问题发送到 OpenAI-compatible Chat Completions 接口。请求使用流式 JSON mode 和 `response_format={"type": "json_object"}`，客户端拼接 `delta.content` 后再解析完整对象。完整的 occurrence 来源路径仅保存在本地；发送前整个请求还会递归过滤意外残留在嵌套字段中的绝对本地路径。

请求中只包含当前输入和候选问题，不包含全量历史记录。

响应必须是对象，并包含 `events` 数组。每个事件应包含本地 `LearningEvent` 对应字段。标记为 `ignored: true` 的事件会被丢弃。

OpenAI 不会因为环境里存在 `OPENAI_MODEL` 就自动启用；必须显式传 `--analyzer openai` 或设置 `ENGRAIN_ANALYZER=openai`。

## 稳定 PatternKey

错误模式以稳定、带命名空间的 `pattern_key` 为核心身份，展示文案 `reusable_rule` 不再承担主键职责。

| 来源 | PatternKey |
| --- | --- |
| 内置规则 | `engrain:<rule-id>` |
| LanguageTool | `languagetool:<rule-id>` |
| LLM 显式返回 | 规范化后的显式 `pattern_key` |
| LLM 未返回稳定 key | candidate key，最后才回退到 `provisional:<hash>` |

如果 key 已存在，系统会合并到原错误模式并按 occurrence 重新计算触发次数和最近发生时间；如果 key 不存在，系统会创建新模式。旧的 `issue_type + reusable_rule` signature 只用于迁移和 legacy 提升，不再决定新模式身份。

这种设计可以避免每个句子都变成独立知识点，让复盘和陪练围绕稳定的错误模式展开。

分析重跑可能让旧 pattern 的 observation 全部消失，此时该行会保留用于历史身份，但 `trigger_count` 会刷新为 `0`。只有 `trigger_count > 0` 的 active pattern 才能进入短陪练和个人表达手册。

## 复习状态

每个错误模式都会有对应的 review state，调度由官方 `fsrs` 6.x 包完成，当前持久化调度器名称为 `fsrs-6`。

| 字段 | 说明 |
| --- | --- |
| `object_type` | 当前为 `pattern` |
| `object_id` | 错误模式编号 |
| `stability` | 稳定度 |
| `difficulty` | 难度 |
| `scheduler_name` | 调度器版本，当前为 `fsrs-6` |
| `fsrs_state` | FSRS 卡片状态 |
| `fsrs_step` | FSRS learning/relearning step |
| `due_at` | 下次复习时间 |
| `last_reviewed_at` | 最近复习时间 |
| `last_result` | 最近结果 |
| `lapse_count` | 失败次数 |

复习结果使用 `again`、`hard`、`good` 和 `easy`，分别映射到 FSRS 的四档 Rating。模式业务优先级只决定选题顺序，不会写进 FSRS 的 stability 或 difficulty。

## 数据表概念

项目通过 SQLAlchemy 和 Alembic 管理 SQLite schema。核心概念包括。

| 概念 | 用途 |
| --- | --- |
| input/content | 唯一脱敏内容 |
| source occurrence | 一次可追溯的真实来源出现 |
| analysis run | 带分析配置身份和状态的分析尝试 |
| candidate issue | 预检查候选问题 |
| learning event | 内容级结构化学习事件 |
| learning observation | 学习事件在某次 occurrence 上的观察，用于真实计数和日期归属 |
| error pattern | 合并后的错误模式 |
| review state | 复习调度状态 |
| review history | 复习历史 |
| practice session | 短陪练记录 |

## 分析建议

日常使用时可以分批分析，避免一次处理过多历史记录。

```bash
uv run engrain analyze --limit 50
```

如果使用 OpenAI 兼容分析器，建议先用小批量验证输出质量和成本。

```bash
uv run engrain --analyzer openai analyze --limit 10
```
