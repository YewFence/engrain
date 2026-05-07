# Privacy

English Learn 的默认边界是本地优先，只分析用户自己写过的英文，并在分析前做过滤和脱敏。

## 本地优先

默认情况下，项目数据保存在当前工作区。

| 数据 | 默认位置 |
| --- | --- |
| SQLite 数据库 | `.english-learn/english-learn.sqlite3` |
| Markdown 导出 | `exports/english-learn` |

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

## 哈希和去重

项目会对规范化后的脱敏文本生成 SHA-256 哈希，用于判断重复输入。重复输入不会写入新的 input 记录，但会把重复来源摘要写入原记录 metadata。

## OpenAI 兼容分析器边界

使用 OpenAI 兼容分析器时，请求中会包含当前脱敏用户文本、来源摘要和候选问题，不包含全量聊天历史。

```bash
uv run english-learn --analyzer openai analyze
```

如果不希望任何分析请求离开本机，请显式使用本地分析器，并不要配置 LanguageTool 远端服务。

```bash
uv run english-learn --analyzer local analyze
```

## LanguageTool 边界

配置 `--language-tool-url` 后，项目会把当前脱敏文本发送到对应 LanguageTool 服务。

```bash
uv run english-learn --language-tool-url http://localhost:8081 analyze
```

如果这个地址是本地服务，文本不会离开本机。如果这个地址是远端服务，就需要按该服务的隐私策略处理。

## 生成内容隔离

所有导出 Markdown 都带有。

```html
<!-- english-learn:generated -->
```

`prepare_input` 会跳过包含该标记的文本。这个机制可以避免日复盘、周复盘和表达手册被再次导入，污染用户真实英语画像。

## 当前限制

脱敏规则覆盖常见邮箱、URL、密钥、赋值型密钥和路径，但它不是完整的数据丢失防护系统。对于高度敏感的历史目录，建议先用小样本导入，并检查数据库中的 `inputs` 内容是否符合预期。

当前项目不会加密 SQLite 数据库。如果需要加密存储，可以把工作区放在系统级加密磁盘或加密目录中。
