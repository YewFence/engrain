# 导入数据

Engrain 的导入流程只会读取你自己写的英文，系统提示、工具结果、模型回复这些都不会被当成学习材料。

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

留下来的用户英文会先做规范化——移除代码块和行内代码、折叠多余空白——然后对邮箱、网址、密钥、令牌和本地路径做脱敏替换。最后基于脱敏后的文本生成内容哈希，用来复用分析结果。

导入成功后，系统分别保存两层记录：

| 表 | 语义 |
| --- | --- |
| `inputs` | 唯一的规范化、脱敏且大小写敏感的内容；新内容标记为 `analyzed=false`，进入待分析队列 |
| `source_occurrences` | 每次不同来源的真实出现，保留原始发生时间和本地追溯信息 |

大小写完全一致的同一句文本在不同会话里出现时，不会重复创建或重复分析 `inputs` 内容，但会新增 occurrence。若这份内容已经分析过，系统会直接为新 occurrence 建立 learning observations，让触发次数和历史日期仍然准确。`i` 与 `I` 会被视为不同内容，分别分析。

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
uv run engrain import --loader codex --path ~/.codex/sessions/2026/05/07
```

只导入一个 Codex 会话：

```bash
uv run engrain import --loader codex --path ~/.codex/sessions/2026/05/07/rollout-2026-05-07T10-20-30-session.jsonl
```

导入 Claude Code 的一个项目目录：

```bash
uv run engrain import --loader claude-code --path ~/.claude/projects/some-project
```

导入 OpenCode 的 SQLite 文件：

```bash
uv run engrain import --loader opencode --path ~/.local/share/opencode/opencode.db
```

## 时间归属

导入不会把所有记录都标成「今天」。loader 会尽量用原始消息里的时间戳作为 `source_occurrences.occurred_at`：

- Codex：JSONL 的行时间
- Claude Code：`timestamp` 字段
- OpenCode：SQLite 的 `time_created`

`analyze` 会把内容级学习事件映射成 occurrence 级的 `learning_observations`，并沿用各自的 `occurred_at`。持久化时间统一使用 UTC。

如果原始记录没有消息时间（比如普通文本日志），系统会退回用文件修改时间。同一文件里的多个片段会用同一个文件修改时间。

日复盘和周统计会先按配置的 IANA 时区，把本地日/周边界转换成 UTC 半开区间，再按 observation 的真实发生时间过滤。所以如果你今天分析了当地 4 月 30 号的记录，它仍然归到当地 4 月 30 号：

```bash
uv run engrain review --date 2026-04-30
```

默认使用系统 IANA 时区，也可以显式覆盖；全局参数要写在子命令前：

```bash
uv run engrain --timezone Asia/Shanghai review --date 2026-04-30
```

看一周的历史导入结果，用周复盘：

```bash
uv run engrain weekly-review --week 2026-04-30
```

## 导入和分析的关系

导入和分析是分开的两步，这样你可以安全地重复导入，也可以先看统计再决定要不要分析：

1. **`import`** — 读取本地记录，抽取用户英文，脱敏和过滤；复用相同内容，同时逐次保存真实 occurrence
2. **`analyze`** — 把待分析内容原子地转成候选问题、学习事件、错误模式、learning observations 和复习状态

一次完整的处理流程：

```bash
uv run engrain import --loader codex --path /path/to/history
uv run engrain stats
uv run engrain analyze --limit 50
uv run engrain review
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
uv run engrain import --loader codex --path /path/to/codex/history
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
uv run engrain import --loader opencode --path /path/to/opencode/storage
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
uv run engrain import --loader claude-code --path /path/to/claude/projects
```

Claude Code loader 识别 Claude Code JSONL 结构，读取 `message.role` 为 `user` 的内容。会跳过 `agent-` 开头的文件、meta 消息、纯 tool result 消息和命令消息。

`claude` 和 `claude-code` 是等价的：

```bash
uv run engrain import --loader claude --path /path/to/claude/projects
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
| 生成标记 | 包含 `<!-- engrain:generated -->` 的内容会被跳过 |
| 长度 | 过短的文本会被跳过 |
| 英文占比 | 英文不占主导的内容会被跳过 |
| 代码块 | 代码块和行内代码在规范化时移除 |
| 注入上下文 | AGENTS、environment、permissions、skills 等上下文会被跳过 |
| 重复内容 | 大小写一致的相同规范化内容复用一条 `inputs` 内容，但不同来源 occurrence 仍各自保留 |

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

## 内容复用与幂等导入

内容复用基于脱敏后、规范化且保留大小写的文本哈希。大小写本身可能就是英语错误，因此 `i have a problem` 和 `I have a problem` 不会共享 content 或分析缓存。

source occurrence identity 优先由 provider、session ID 和 source ID 组成。只要 session ID 或 source ID 任一存在，`source_path` 就不参与 source key；移动同一日志、保持消息 ID 不变后重新导入，仍会命中原 occurrence。只有两个稳定 ID 都缺失时，才使用路径作为回退身份。

常见情况如下：

| 情况 | 结果 |
| --- | --- |
| 大小写一致的相同文本，来自不同会话或消息 ID | 复用 `inputs`，新增 `source_occurrences`，真实触发次数加一 |
| 同一 provider/session/source，只移动日志路径 | 复用原 occurrence，不重复计数 |
| 没有 session/source ID，路径发生变化 | 路径是回退 identity，可能新增 occurrence |
| 文本只差大小写，例如 `i` 与 `I` | 分别创建 content，各自分析 |
| 完全相同的 source occurrence 再次导入 | 幂等跳过，不重复计数 |

如果同一个 source key 再次出现却对应不同内容，Engrain 会报输入冲突，不会把新内容静默塞进旧记录。

兼容旧数据库时采用惰性升级：旧版依赖路径的 source key 会在稳定 provider/session/source 唯一匹配时被接纳；旧版不区分大小写的 content hash 只有在文本完全一致时才会被接纳并升级，不能吞掉新的大小写变体。

导入结果输出 JSON：

```json
{"imported_occurrences": 2, "new_contents": 1, "duplicate_sources": 0, "filtered": 2}
```

| 字段 | 说明 |
| --- | --- |
| `imported_occurrences` | 新增真实 occurrence 数 |
| `new_contents` | 其中首次出现、需要建立 `inputs` 内容的数量 |
| `duplicate_sources` | 完全相同 source occurrence 的幂等重复数 |
| `filtered` | 被过滤的输入数 |
