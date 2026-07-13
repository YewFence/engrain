# MCP Contract

Engrain 当前提供 MCP 接口契约输出，用来描述后续本地 MCP 服务应该暴露哪些工具、schema 和隐私边界。当前版本还没有启动 MCP 服务，只能输出契约 JSON。

## 输出契约

```bash
uv run engrain mcp-contract
```

输出内容是 JSON，包含服务名称、版本、隐私策略、schema 和工具定义。根对象声明 JSON Schema Draft 2020-12；每个工具都带有可机读的 `inputSchema` 和 `outputSchema`，可以直接用于参数校验和客户端生成。

## 隐私策略

契约中的默认原则是本地优先。

| 字段 | 含义 |
| --- | --- |
| `default` | 默认本地优先 |
| `history_access` | 工具返回脱敏摘要，不返回完整原始聊天记录 |
| `generated_marker` | 生成内容标记 |
| `raw_history_policy` | 不返回完整未脱敏历史 |

## Schema

契约声明了四类核心领域 schema，并提供 `$defs` 中可被工具输出引用的严格 JSON Schema。

| Schema | 用途 |
| --- | --- |
| `CandidateIssue` | 预检查候选问题 |
| `LearningEvent` | 结构化学习事件 |
| `ErrorPattern` | 合并后的错误模式 |
| `ReviewState` | 复习调度状态 |

这些 schema 和当前数据库概念一致，后续 MCP 服务可以直接围绕这些结构实现。

## 计划工具

契约声明的工具包括。

| 工具 | 用途 |
| --- | --- |
| `check_text` | 检查指定文本 |
| `check_recent_user_english` | 检查最近一条用户英文 |
| `recent_error_profile` | 获取近期错误画像 |
| `daily_review` | 默认预览到期复习队列，可显式完成并更新 FSRS |
| `short_practice` | 生成短陪练 |
| `complete_practice` | 按 `session_id` 完成一次短陪练并记录 FSRS 结果 |
| `export_markdown` | 导出 Markdown |

每个工具都保留便于阅读的 request、response、errors 和 privacy 字段，同时提供真实的 `inputSchema` / `outputSchema`。Schema 会限制必填字段、枚举值、数值范围和是否允许额外字段，而不只是自然语言描述。

## 状态变更边界

`daily_review` 默认是只读预览。只有请求显式传入 `complete: true` 时，服务实现才应完成这份实际生成的复盘；`result` 使用 FSRS 的 `again`、`hard`、`good`、`easy` 四档，默认是 `good`。

`short_practice` 只负责创建练习并返回不透明的 `session_id`，不接受 `result`，也不会在创建时猜测练习结果。完成后应调用：

```json
{
  "tool": "complete_practice",
  "arguments": {
    "session_id": 42,
    "result": "good"
  }
}
```

这样结果会精确绑定到一次 practice session，并更新该会话关联模式的 FSRS 调度。

## 当前状态

`mcp-contract` 只是契约输出，不会监听端口，也不会注册到任何 MCP 客户端。

后续实现 MCP 服务时，应保持这些约束。

| 约束 | 要求 |
| --- | --- |
| 最小上下文 | 不向调用方返回全量聊天历史 |
| 脱敏优先 | 返回当前文本或例句时只返回脱敏版本 |
| 来源可追踪 | 返回学习事件时保留来源摘要 |
| 生成隔离 | Markdown 导出必须带生成标记 |
| 权限清晰 | 调用方必须显式提供允许读取的路径或数据范围 |
| 状态显式 | 预览与完成分离，完成复盘或练习必须显式传参并定位具体对象 |

## 检查契约格式

可以把输出重定向到文件做快照或对接测试。

```bash
uv run engrain mcp-contract > mcp-contract.json
```

如果后续对契约做破坏性修改，建议同步更新本文档和相关测试。
