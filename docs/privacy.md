# Privacy

Engrain 的默认边界是本地优先，只分析用户自己写过的英文，并在分析前做过滤和脱敏。

## 本地优先

默认情况下，项目数据保存在 XDG 用户数据目录，不依赖当前工作区。

| 数据 | 默认位置 |
| --- | --- |
| SQLite 数据库 | `$XDG_DATA_HOME/engrain/engrain.sqlite3` |
| Markdown 导出 | `$XDG_DATA_HOME/engrain/exports` |

没有设置 `XDG_DATA_HOME` 时，默认根目录是 `~/.local/share/engrain`。路径可分别通过 `ENGRAIN_DB`、`ENGRAIN_EXPORT_DIR` 或全局命令行参数覆盖。

### 本地文件权限

在 POSIX 系统上，SQLite 数据库和每个 Markdown 导出文件都会收紧到 `0600`，只允许文件所有者读写。Engrain 新建应用数据目录或导出目录时使用 `0700`。这不是数据库加密，但可以避免同一台多用户机器上的其他普通用户直接读取新建产物；已有父目录的 mode 不会被擅自改写。

使用本地规则分析器时，已导入内容的分析、复盘、陪练和导出都可以离线运行。

## 不读取的内容

loader 会尽量跳过这些内容。

| 内容 | 行为 |
| --- | --- |
| 系统提示 | 不作为输入 |
| 开发者提示 | 不作为输入 |
| 工具消息 | 不作为输入 |
| 模型回复 | 不作为输入 |
| 子 agent 会话 | Codex 和 Claude Code 特定路径会跳过 |
| 命令消息 | Claude Code 命令消息会跳过 |
| 生成 Markdown | 包含生成标记时跳过 |
| 中文为主文本 | 英文不占主导时跳过 |

## 脱敏范围

分析前会替换常见敏感信息。

| 类型 | 替换示例 |
| --- | --- |
| 邮箱 | `<EMAIL_1>` |
| URL | `<URL_1>` |
| API key、token、secret | `<SECRET_1>` |
| `token=...` 等赋值 | `token=<SECRET_1>` |
| Unix 路径 | `<PATH_1>` |
| Windows 路径 | `<PATH_1>` |

脱敏发生在输入写入数据库之前，所以数据库保存的是脱敏后的文本。

原始来源路径是一个例外：它会留在本地 `source_occurrences.source_path` 中，供定位和排查导入来源；`inputs` 中也暂时保留首个来源字段以兼容旧 schema。路径不会直接写入 `LearningEvent.source_summary`、发送给 OpenAI 兼容接口或出现在 Markdown 导出里。

## 公开来源摘要

需要在学习事件、联网请求或导出中引用来源时，Engrain 使用下面这种公开摘要。

```text
codex#8d2f56a1c20e44f7
```

摘要由 provider 名称和 16 位不透明短指纹组成。通常指纹根据 provider、session ID 和 source ID 稳定生成；这些本地标识及文件路径本身不会出现在摘要中，因此有稳定消息标识的来源移动目录后摘要不变。只有 loader 无法提供 session ID 和 source ID 时，才会在本地用来源路径参与指纹计算，但路径原文仍不会公开。

读取旧数据库时，包含路径的旧版来源摘要会在联网和 Markdown 出口被即时转换，不需要先迁移数据库。

数据库内部的 occurrence source key 使用相同的稳定身份原则：由 provider、session ID 和 source ID 组成；只要 session ID 或 source ID 任一存在，文件路径就不参与 identity。因此移动或复制同一份日志后重新导入，不会凭空增加 occurrence。只有两个稳定 ID 都缺失时才回退到本地路径。

## 内容去重与 occurrence 保真

项目会对规范化后的脱敏文本生成 SHA-256 哈希，用于复用唯一内容，但不会因此吞掉真实出现次数。哈希保留大小写，因为 `i` 与 `I` 对英语分析有不同含义：

| 表 | 隐私与计数语义 |
| --- | --- |
| `inputs` | 每份唯一脱敏内容一行，用于只分析一次 |
| `source_occurrences` | 每个不同 source key 的真实出现一行，保存 `occurred_at` 并在本地保留追溯字段 |
| `learning_observations` | 把内容级学习事件映射到每次 occurrence，供日/周统计和复盘使用 |

因此，大小写完全一致的同一句话在两个会话里出现，会复用一个 `inputs` 内容，但产生两个 `source_occurrences` 和各自的 learning observations；只差大小写的文本会使用不同 content。只有完全相同的 source occurrence 被再次导入时才算幂等重复；同一 source key 如果后来对应了不同内容，导入会报错而不是静默覆盖。

旧数据库可能仍有不区分大小写的 content hash。Engrain 会在再次遇到完全相同文本时惰性接纳并升级旧 hash；不会让旧的大写记录错误捕获新导入的小写变体。

手动 `check-text` 默认不保存任何内容或 occurrence；只有显式传入 `--save` 才会进入长期画像。

## OpenAI 兼容分析器边界

使用 OpenAI 兼容分析器时，请求中会包含当前脱敏用户文本、公开来源摘要和候选问题，不包含全量聊天历史。发送前还会递归检查整个 payload，替换候选问题原始数据等嵌套字段中意外残留的绝对本地路径。

OpenAI 只有在显式选择 `--analyzer openai`、`ENGRAIN_ANALYZER=openai`，或显式选择 OpenAI 周复盘渲染器时才会启用。仅设置模型名不会自动联网。分析请求通过官方 OpenAI Python SDK 以流式 Chat Completions JSON mode 发出；周复盘渲染请求仍为非流式。

OpenAI 周复盘渲染器遵守同一边界：例句只携带公开来源摘要，完整本地路径不会进入统计 payload。模型返回的 Markdown 在交付和写盘前也会再次过滤本地路径。

```bash
uv run engrain --analyzer openai analyze
```

如果不希望任何分析请求离开本机，请显式使用本地分析器，并不要配置 LanguageTool 远端服务。

```bash
uv run engrain --analyzer local analyze
```

## LanguageTool 边界

配置 `--language-tool-url` 后，项目会把当前脱敏文本发送到对应 LanguageTool 服务。

```bash
uv run engrain --language-tool-url http://localhost:8081 analyze
```

如果这个地址是本地服务，文本不会离开本机。如果这个地址是远端服务，就需要按该服务的隐私策略处理。

## 生成内容隔离

所有导出 Markdown 都带有。

```html
<!-- engrain:generated -->
```

`prepare_input` 会跳过包含该标记的文本。这个机制可以避免日复盘、周复盘和表达手册被再次导入，污染用户真实英语画像。

日复盘、周复盘和个人表达手册在写盘前都有统一的路径过滤边界。即使旧数据库中的来源摘要仍采用 `provider:session:source@/完整/路径` 格式，导出内容也只会显示新的公开来源摘要。

## 当前限制

脱敏规则覆盖常见邮箱、URL、密钥、赋值型密钥和路径，但它不是完整的数据丢失防护系统。对于高度敏感的历史目录，建议先用小样本导入，并检查数据库中的 `inputs` 内容与 `source_occurrences` 本地追溯字段是否符合预期。

当前项目不会加密 SQLite 数据库。`0600` 只能约束 POSIX 文件访问，不能替代磁盘加密；如果需要静态加密，可以把数据目录放在系统级加密磁盘或加密目录中。
