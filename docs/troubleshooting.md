# Troubleshooting

这里收集使用 Engrain 时最常见的问题和排查方式。

## 数据库没有创建

先运行初始化。

```bash
uv run engrain init
```

如果你用了自定义数据库路径，确认全局参数写在子命令之前。

```bash
uv run engrain --db ./data/english.sqlite3 init
```

## 导入结果全是 filtered

导入输出类似。

```json
{"imported_occurrences": 0, "new_contents": 0, "duplicate_sources": 0, "filtered": 10}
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
uv run engrain stats
```

如果 `pending_inputs` 为 0，说明没有待分析输入。如果 `candidate_issues` 有增长但 `learning_events` 没增长，说明当前文本没有命中高价值规则，或者 OpenAI 分析器把问题标记为 ignored。

可以用内置样例句验证分析链路。默认 `check-text` 只预览，不会改变 `stats`；如果还要验证保存与统计，使用 `--save`。

```bash
uv run engrain check-text "i has a problem and it works in my local."
uv run engrain check-text "i has a problem and it works in my local." --save
uv run engrain stats
```

## OpenAI 分析器报错

常见原因是缺少环境变量。

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run engrain --analyzer openai analyze
```

如果使用兼容服务，检查 `OPENAI_BASE_URL` 是否是该服务要求的 API 根地址，通常以 `/v1` 结尾。Engrain 通过官方 OpenAI Python SDK 流式调用 Chat Completions，并在本地拼接和校验 JSON。

```bash
export OPENAI_BASE_URL="https://your-compatible-endpoint/v1"
```

如果模型没有返回 JSON 对象，分析器会报结构化解析错误。需要换成支持 JSON 输出的模型，或先使用本地分析器。

```bash
uv run engrain --analyzer local analyze
```

## analyze 看起来一直没有完成

`analyze` 会逐条处理待分析输入，OpenAI-compatible 分析器当前不会并发发送请求。运行时 stderr 会显示批次总数和当前进度；收到首个响应 chunk 时会立即记录，之后每 15 秒输出一次心跳。心跳中的累计 chunk 数持续增长，说明模型仍在输出；如果始终没有首 chunk，则可能仍在排队、推理首 token，或等待上游响应。

先用一条输入验证 endpoint、模型和返回格式：

```bash
uv run engrain --analyzer openai analyze --limit 1
```

默认 OpenAI 请求超时为 600 秒，也可以通过全局参数覆盖。这个参数必须写在 `analyze` 子命令之前：

```bash
uv run engrain --analyzer openai --openai-timeout 180 analyze --limit 1
```

日志写到 stderr，最终统计 JSON 写到 stdout。需要分别保存时可以使用 shell 重定向：

```bash
uv run engrain --analyzer openai analyze --limit 1 >result.json 2>analyze.log
```

## LanguageTool 不可用

如果配置了 LanguageTool 地址但服务不可用，系统会记录一个 `LANGUAGE_TOOL_UNAVAILABLE` 候选项，并继续执行后续分析。

检查服务地址。

```bash
uv run engrain --language-tool-url http://localhost:8081 analyze
```

项目实际调用路径是 `/v2/check`。

## 日复盘显示没有事件

输出中出现。

```text
No error patterns are due for review yet.
```

可能原因如下。

| 原因 | 处理 |
| --- | --- |
| 没有保存输入 | 先运行 `import` 或 `check-text TEXT --save`；默认 `check-text` 只预览 |
| 没有分析输入 | 运行 `analyze` |
| 没有高价值事件 | 换用更典型的样例或 OpenAI 分析器 |
| pattern 尚未到期 | 查看 Markdown 中的 `Due`，或稍后再运行；不要手工篡改 FSRS 状态 |

## practice 没有目标

如果输出。

```text
No review target is available yet. Import and analyze some user English first.
```

说明数据库里还没有 active pattern。陪练只使用 `trigger_count > 0` 的模式；数据库中即使保留了分析重跑后归零的历史 pattern，也不会拿它生成练习。先完成一次导入和分析，或用 `check-text --save` 写入一个样例。

```bash
uv run engrain check-text "i has a problem and it works in my local." --save
uv run engrain practice
```

## 日期格式错误

日期参数必须使用 `YYYY-MM-DD`。

```bash
uv run engrain review --date 2026-05-07
uv run engrain weekly-review --week 2026-05-07
```

周复盘的 `--week` 可以是目标周内任意一天，不要求必须是周一。

## 日期落在昨天或下一周

Engrain 默认按系统检测到的 IANA 时区解释“今天”和周边界，数据库中看到 UTC 时间是正常的。如果本地午夜附近的记录落入了意外日期，先显式指定时区；全局参数必须写在子命令前：

```bash
uv run engrain --timezone Asia/Shanghai review --date 2026-07-10
uv run engrain --timezone Asia/Shanghai weekly-stats --week 2026-07-10
```

也可以设置 `ENGRAIN_TIMEZONE=Asia/Shanghai`。值必须是有效 IANA 名称，像 `Mars/Olympus` 这样的值会返回 input error。周统计 payload 的 `week.end` 是排他的下周一，而 Markdown 标题显示包含性的周日，两者相差一天是有意设计。

## inputs 数量因大小写增加

content cache 有意保留大小写。`i have a problem` 与 `I have a problem` 会建立不同 `inputs` 并分别分析，因为 capitalization 本身就是学习信号。旧数据库的不区分大小写 hash 会在完全相同文本再次出现时惰性升级，不会继续吞掉大小写变体。

## 表达手册为空但数据库有 pattern

短陪练和个人表达手册只读取 `trigger_count > 0` 的 active pattern。分析重跑可能保留一个零触发的历史身份行；它仍可能计入底层 `error_patterns` 表行数，但不会进入练习或手册，这是预期行为。

## 数据文件权限比预期严格

在 POSIX 系统上，Engrain 会把 SQLite 数据库和生成的 Markdown 文件设为 `0600`，新建应用/导出目录使用 `0700`。需要让其他系统用户读取导出时，请在充分理解隐私影响后自行通过用户组、ACL 或复制流程授权；Engrain 不会默认放宽权限。已有自定义目录本身的 mode 不会被自动改写。

## 导出文件被覆盖

日复盘和周复盘按日期命名，个人表达手册使用固定文件名。重复导出会覆盖同名文件。

可以把导出目录放进 Git 管理，或在导出后由外部脚本归档。
