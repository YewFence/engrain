# Troubleshooting

这里收集使用 English Learn 时最常见的问题和排查方式。

## 命令找不到

现象。

```text
english-learn: command not found
```

处理方式是通过 uv 运行项目脚本。

```bash
uv run english-learn --help
```

如果 `uv` 本身不存在，需要先安装 uv。

## 数据库没有创建

先运行初始化。

```bash
uv run english-learn init
```

如果你用了自定义数据库路径，确认全局参数写在子命令之前。

```bash
uv run english-learn --db ./data/english.sqlite3 init
```

## 导入结果全是 filtered

导入输出类似。

```json
{"imported": 0, "duplicate": 0, "filtered": 10}
```

常见原因如下。

| 原因 | 处理 |
| --- | --- |
| 文本中文为主 | 换成英文占主导的记录 |
| 文本太短 | 使用更完整的句子 |
| 文件是系统提示或工具记录 | 换成包含用户消息的历史文件 |
| 内容带生成标记 | 不要把导出目录作为输入源 |
| 格式不受支持 | 参考 [importing-data.md](importing-data.md) 检查文件类型 |

## analyze 没有生成学习事件

先看统计。

```bash
uv run english-learn stats
```

如果 `pending_inputs` 为 0，说明没有待分析输入。如果 `candidate_issues` 有增长但 `learning_events` 没增长，说明当前文本没有命中高价值规则，或者 OpenAI 分析器把问题标记为 ignored。

可以用内置样例句验证链路。

```bash
uv run english-learn check-text "i has a problem and it works in my local."
uv run english-learn stats
```

## OpenAI 分析器报错

常见原因是缺少环境变量。

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run english-learn --analyzer openai analyze
```

如果使用兼容服务，检查 `OPENAI_BASE_URL` 是否以 `/v1` 结尾，项目会自动拼接 `/chat/completions`。

```bash
export OPENAI_BASE_URL="https://your-compatible-endpoint/v1"
```

如果模型没有返回 JSON 对象，分析器会报结构化解析错误。需要换成支持 JSON 输出的模型，或先使用本地分析器。

```bash
uv run english-learn --analyzer local analyze
```

## LanguageTool 不可用

如果配置了 LanguageTool 地址但服务不可用，系统会记录一个 `LANGUAGE_TOOL_UNAVAILABLE` 候选项，并继续执行后续分析。

检查服务地址。

```bash
uv run english-learn --language-tool-url http://localhost:8081 analyze
```

项目实际调用路径是 `/v2/check`。

## 日复盘显示没有事件

输出中出现。

```text
No learning events are ready for review yet.
```

可能原因如下。

| 原因 | 处理 |
| --- | --- |
| 没有导入输入 | 先运行 `import` 或 `check-text` |
| 没有分析输入 | 运行 `analyze` |
| 没有高价值事件 | 换用更典型的样例或 OpenAI 分析器 |
| 模式在冷却期 | 等冷却期结束，或查看周复盘和表达手册 |

## practice 没有目标

如果输出。

```text
No review target is available yet. Import and analyze some user English first.
```

说明数据库里还没有错误模式。先完成一次导入和分析，或用 `check-text` 验证。

```bash
uv run english-learn check-text "i has a problem and it works in my local."
uv run english-learn practice
```

## 日期格式错误

日期参数必须使用 `YYYY-MM-DD`。

```bash
uv run english-learn review --date 2026-05-07
uv run english-learn weekly-review --week 2026-05-07
```

周复盘的 `--week` 可以是目标周内任意一天，不要求必须是周一。

## 导出文件被覆盖

日复盘和周复盘按日期命名，个人表达手册使用固定文件名。重复导出会覆盖同名文件。

可以把导出目录放进 Git 管理，或在导出后由外部脚本归档。
