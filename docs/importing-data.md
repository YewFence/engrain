# 导入数据

English Learn 的导入流程只会读取你自己写的英文，系统提示、工具结果、模型回复这些都不会被当成学习材料。

## 导入做了什么

执行 `import` 时，`--path` 定义了扫描范围。可以是一个具体文件、某一天的目录、某个项目目录，也可以是一整个历史根目录。传目录时会递归扫描，从 agent 聊天记录里找出你发的消息，转换成统一的 `InputRecord`。

也就是说，除非你把整个历史根目录传进去，否则不会自动导入所有记录。比如传 `~/.codex/sessions` 会扫描所有 Codex 会话，传 `~/.codex/sessions/2026/05/07` 就只扫描这一天，传某个 `rollout-...jsonl` 就只扫描这一个会话。

Codex 和 Claude Code 主要读取 JSONL 记录，OpenCode 可以读取 SQLite 和 JSON 记录，普通文本日志只读取带有用户标记的片段。

导入过程中会跳过这些内容：

- 系统提示、开发者提示、环境上下文、权限上下文
- 工具调用和工具结果
- 模型回复
- 子 agent 任务
- 命令消息
- 带生成标记的 Markdown
- 英文占比不足或太短的文本

留下来的用户英文会先做规范化——移除代码块和行内代码、折叠多余空白——然后对邮箱、网址、密钥、令牌和本地路径做脱敏替换。最后基于脱敏后的文本生成哈希去重。

导入成功后，合格文本写入 `inputs` 表，标记为 `analyzed=false`。此时还没有候选问题、学习事件、错误模式、复习状态这些东西，只是进了待分析队列。

## --path 怎么填

`--path` 告诉 loader 从哪里读记录。当前版本不会自动探测聊天记录路径，需要手动指定，这是为了避免默认扫描全部历史。

| 工具 | 常见路径 | 建议 |
| --- | --- | --- |
| Codex | `~/.codex/sessions` 或 `$CODEX_HOME/sessions` | 目录结构是 `sessions/YYYY/MM/DD/rollout-...jsonl`，建议先传某一天的目录试试 |
| Claude Code | `~/.claude/projects` | 项目会话通常在这下面，路径可能随版本变化 |
| OpenCode | `~/.local/share/opencode` 或其下的 `opencode.db` | loader 可以读取 `opencode.db` 或包含它的目录 |
| 手动日志 | 任意 `.txt`、`.md`、`.json`、`.jsonl` 文件 | 只会读取能识别用户标记的片段 |

不确定范围时，先传窄一点。例如只导入 Codex 某一天：

```bash
uv run english-learn import --loader codex --path ~/.codex/sessions/2026/05/07
```

只导入一个 Codex 会话：

```bash
uv run english-learn import --loader codex --path ~/.codex/sessions/2026/05/07/rollout-2026-05-07T10-20-30-session.jsonl
```

导入 Claude Code 的一个项目目录：

```bash
uv run english-learn import --loader claude-code --path ~/.claude/projects/some-project
```

导入 OpenCode 的 SQLite 文件：

```bash
uv run english-learn import --loader opencode --path ~/.local/share/opencode/opencode.db
```

## 时间归属

导入不会把所有记录都标成「今天」。loader 会尽量用原始消息里的时间戳作为 `inputs.created_at`：

- Codex：JSONL 的行时间
- Claude Code：`timestamp` 字段
- OpenCode：SQLite 的 `time_created`

然后 `analyze` 会把生成的学习事件日期设为对应输入的原始日期。

如果原始记录没有消息时间（比如普通文本日志），系统会退回用文件修改时间。同一文件里的多个片段会用同一个文件修改时间。

复盘按学习事件日期过滤。所以如果你今天分析了 4 月 30 号的记录，应该用：

```bash
uv run english-learn review --date 2026-04-30
```

看一周的历史导入结果，用周复盘：

```bash
uv run english-learn weekly-review --week 2026-04-30
```

## 导入和分析的关系

导入和分析是分开的两步，这样你可以安全地重复导入，也可以先看统计再决定要不要分析：

1. **`import`** — 读取本地记录，抽取用户英文，脱敏，过滤，去重，写入待分析队列
2. **`analyze`** — 把待分析文本转成候选问题、学习事件、错误模式和复习状态

一次完整的处理流程：

```bash
uv run english-learn import --loader codex --path /path/to/history
uv run english-learn stats
uv run english-learn analyze --limit 50
uv run english-learn review
```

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

Codex loader 优先识别 Codex JSONL 结构，读取 `response_item` 中 role 为 `user` 的消息。会跳过 session meta、系统注入、环境上下文、权限上下文和子 agent 会话。

支持的文件类型：

| 类型 | 说明 |
| --- | --- |
| `.jsonl` | Codex 或通用 JSONL |
| `.ndjson` | 通用换行 JSON |
| `.json` | 通用 JSON |
| `.txt` | 带 `User:` 或 `Human:` 标记的文本日志 |
| `.md` | 带 `User:` 或 `Human:` 标记的 Markdown 日志 |

## OpenCode

```bash
uv run english-learn import --loader opencode --path /path/to/opencode/storage
```

OpenCode loader 支持读取 SQLite 存储。它会查找 `message` 和 `part` 表，只保留 role 为 `user` 的消息，把对应文本 part 合并成输入。

也支持 OpenCode JSON 消息文件。如果消息文件旁边有 `part` 目录，loader 会从 part 中读取文本内容。

支持的文件类型：

| 类型 | 说明 |
| --- | --- |
| `opencode.db` | OpenCode SQLite 数据库 |
| `.db` | SQLite 数据库 |
| `.sqlite` | SQLite 数据库 |
| `.sqlite3` | SQLite 数据库 |
| `.json` | OpenCode 或通用 JSON |
| `.jsonl` | 通用 JSONL |
| `.txt` | 文本日志 |
| `.md` | Markdown 日志 |

## Claude Code

```bash
uv run english-learn import --loader claude-code --path /path/to/claude/projects
```

Claude Code loader 识别 Claude Code JSONL 结构，读取 `message.role` 为 `user` 的内容。会跳过 `agent-` 开头的文件、meta 消息、纯 tool result 消息和命令消息。

`claude` 和 `claude-code` 是等价的：

```bash
uv run english-learn import --loader claude --path /path/to/claude/projects
```

## 文本日志格式

对于 `.txt`、`.md` 和 `.markdown` 文件，loader 只抽取明确标记为用户内容的片段：

```text
User: i has a problem and it works in my local.

Assistant: I have a problem and it works locally.

User: Can you help me to fix this issue?
```

支持的用户标记：`User:`、`Human:`、`### User`、`## User`。遇到 `Assistant:`、`System:`、`Developer:` 或 `Tool:` 后，当前用户片段结束。

## 过滤规则

文本进入 `prepare_input` 后还要过这些检查：

| 规则 | 行为 |
| --- | --- |
| 生成标记 | 包含 `<!-- english-learn:generated -->` 的内容会被跳过 |
| 长度 | 过短的文本会被跳过 |
| 英文占比 | 英文不占主导的内容会被跳过 |
| 代码块 | 代码块和行内代码在规范化时移除 |
| 注入上下文 | AGENTS、environment、permissions、skills 等上下文会被跳过 |
| 重复输入 | 相同规范化内容只保留一条 |

## 脱敏规则

导入阶段会替换以下敏感信息：

| 类型 | 示例占位符 |
| --- | --- |
| 邮箱 | `<EMAIL_1>` |
| 网址 | `<URL_1>` |
| 密钥和令牌 | `<SECRET_1>` |
| 包含 token、secret、password、api key 的赋值 | `name=<SECRET_1>` |
| Unix 本地路径 | `<PATH_1>` |
| Windows 本地路径 | `<PATH_1>` |

## 去重

去重基于脱敏后、规范化后、小写化后的文本哈希。重复输入不会新增 `inputs` 记录，但会把重复来源记录到原输入的 metadata 里。

导入结果输出 JSON：

```json
{"imported": 1, "duplicate": 0, "filtered": 2}
```

| 字段 | 说明 |
| --- | --- |
| `imported` | 新增输入数 |
| `duplicate` | 重复输入数 |
| `filtered` | 被过滤的输入数 |
