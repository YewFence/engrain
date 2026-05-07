# Importing Data

English Learn 的导入流程只读取用户自己写过的英文，不会把系统提示、开发者提示、工具结果和模型回复当成学习材料。

## 导入和分析的关系

导入命令只负责读取本地记录、抽取用户文本、脱敏、过滤和去重，然后把合格输入写入数据库。

```bash
uv run english-learn import --loader codex --path /path/to/history
```

分析命令负责把待分析输入转成候选问题、学习事件、错误模式和复习状态。

```bash
uv run english-learn analyze
```

这两个步骤分开设计，是为了让导入可以安全重复执行，也方便你先检查统计再决定是否分析。

## 支持的 loader

| loader | 来源 |
| --- | --- |
| `codex` | Codex JSONL、通用 JSON、文本记录 |
| `opencode` | OpenCode SQLite、OpenCode JSON、通用 JSON、文本记录 |
| `claude-code` | Claude Code JSONL、通用 JSON、文本记录 |
| `claude` | `claude-code` 的别名 |

## Codex

```bash
uv run english-learn import --loader codex --path /path/to/codex/history
```

Codex loader 会优先识别 Codex JSONL 结构，读取 `response_item` 中 role 为 `user` 的 message。它会跳过 session meta、系统注入内容、环境上下文、权限上下文和子 agent 会话。

支持的文件类型包括。

| 类型 | 说明 |
| --- | --- |
| `.jsonl` | Codex 或通用 JSONL 记录 |
| `.ndjson` | 通用换行 JSON 记录 |
| `.json` | 通用 JSON 记录 |
| `.txt` | 带 `User:` 或 `Human:` 标记的文本日志 |
| `.md` | 带 `User:` 或 `Human:` 标记的 Markdown 日志 |

## OpenCode

```bash
uv run english-learn import --loader opencode --path /path/to/opencode/storage
```

OpenCode loader 支持读取 SQLite 存储。它会查找 `message` 和 `part` 表，只保留 role 为 `user` 的消息，并把对应文本 part 合并成输入。

也支持 OpenCode JSON 消息文件。如果消息文件旁边存在 `part` 目录，loader 会从 part 中读取文本内容。

支持的文件类型包括。

| 类型 | 说明 |
| --- | --- |
| `opencode.db` | OpenCode SQLite 数据库 |
| `.db` | SQLite 数据库 |
| `.sqlite` | SQLite 数据库 |
| `.sqlite3` | SQLite 数据库 |
| `.json` | OpenCode 或通用 JSON 记录 |
| `.jsonl` | 通用 JSONL 记录 |
| `.txt` | 文本日志 |
| `.md` | Markdown 日志 |

## Claude Code

```bash
uv run english-learn import --loader claude-code --path /path/to/claude/projects
```

Claude Code loader 会识别 Claude Code JSONL 结构，读取 `message.role` 为 `user` 的内容。它会跳过 `agent-` 开头的文件、meta 消息、tool result-only 消息和命令消息。

`claude` 和 `claude-code` 是等价写法。

```bash
uv run english-learn import --loader claude --path /path/to/claude/projects
```

## 文本日志格式

对于 `.txt`、`.md` 和 `.markdown` 文件，loader 只会抽取明确标记为用户内容的片段。

```text
User: i has a problem and it works in my local.

Assistant: I have a problem and it works locally.

User: Can you help me to fix this issue?
```

支持的用户标记包括 `User:`、`Human:`、`### User` 和 `## User`。遇到 `Assistant:`、`System:`、`Developer:` 或 `Tool:` 后，当前用户片段会结束。

## 过滤规则

导入后进入 `prepare_input` 的文本还会经过这些检查。

| 规则 | 行为 |
| --- | --- |
| 生成标记 | 包含 `<!-- english-learn:generated -->` 的内容会被跳过 |
| 长度 | 过短文本会被跳过 |
| 英文占比 | 英文不占主导的内容会被跳过 |
| 代码块 | 代码块和行内代码会在规范化时移除 |
| 注入上下文 | AGENTS、environment、permissions、skills 等上下文会被跳过 |
| 重复输入 | 相同规范化内容只保留一条输入 |

## 脱敏规则

导入阶段会替换常见敏感信息。

| 类型 | 示例占位符 |
| --- | --- |
| 邮箱 | `<EMAIL_1>` |
| 网址 | `<URL_1>` |
| 密钥和令牌 | `<SECRET_1>` |
| 包含 token、secret、password、api key 的赋值 | `name=<SECRET_1>` |
| Unix 本地路径 | `<PATH_1>` |
| Windows 本地路径 | `<PATH_1>` |

## 去重行为

去重基于脱敏后、规范化后、小写化后的文本哈希。重复输入不会新增一条 `inputs` 记录，但数据库会把重复来源记录到原输入的 metadata 中。

导入结果会输出 JSON。

```json
{"imported": 1, "duplicate": 0, "filtered": 2}
```

含义如下。

| 字段 | 说明 |
| --- | --- |
| `imported` | 新增输入数量 |
| `duplicate` | 重复输入数量 |
| `filtered` | 被过滤掉的输入数量 |

## 建议流程

先对小目录试跑导入。

```bash
uv run english-learn import --loader codex --path ./samples
uv run english-learn stats
```

确认输入数量合理后再分析。

```bash
uv run english-learn analyze --limit 50
uv run english-learn stats
```

如果导入结果里 `filtered` 很高，通常表示目录里有大量非用户英文、生成内容、中文为主内容或不受支持的记录格式。
