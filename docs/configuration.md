# 配置

Engrain 通过全局命令行参数和环境变量来配置数据库、导出目录、本地日期边界、预检查服务和分析器。

## 全局参数

这些参数对所有子命令生效，必须写在子命令前面：

```bash
uv run engrain --db ./data/english.sqlite3 --export-dir ./notes --timezone Asia/Shanghai stats
```

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--db` | `$XDG_DATA_HOME/engrain/engrain.sqlite3` | SQLite 数据库路径 |
| `--export-dir` | `$XDG_DATA_HOME/engrain/exports` | Markdown 导出目录 |
| `--timezone` | 系统 IANA 时区 | 日复盘和周统计使用的本地日期时区 |
| `--language-tool-url` | 无 | LanguageTool 服务地址 |
| `--analyzer` | `local` | 分析器类型：`local` 或 `openai` |
| `--openai-base-url` | `https://api.openai.com/v1` | OpenAI 兼容接口地址 |
| `--openai-model` | 无 | OpenAI 模型名 |
| `--openai-timeout` | `600.0` | 请求超时，单位秒 |

## 默认路径

初始化后，数据库会建在：

```text
$XDG_DATA_HOME/engrain/engrain.sqlite3
```

导出目录在：

```text
$XDG_DATA_HOME/engrain/exports
```

如果没有设置 `XDG_DATA_HOME`，Engrain 使用标准回退目录：

```text
~/.local/share/engrain/engrain.sqlite3
~/.local/share/engrain/exports
```

默认路径不依赖当前工作目录。可以用 `--db`、`--export-dir`，或对应的 `ENGRAIN_DB`、`ENGRAIN_EXPORT_DIR` 环境变量覆盖。

在 POSIX 系统上，Engrain 新建应用数据目录时使用 `0700`；初始化或打开数据库后会把数据库文件收紧到 `0600`。Markdown 导出文件同样写为 `0600`。若目标目录已经存在，Engrain 不会擅自重写该目录本身的既有 mode。

## 分析器选择

默认始终使用本地规则分析器：

```bash
uv run engrain analyze
```

`OPENAI_MODEL` 和 `OPENAI_CHAT_MODEL` 只提供模型名，不会自动开启联网分析。要使用 OpenAI，必须通过命令行或环境变量显式选择：

```bash
uv run engrain --analyzer local analyze
uv run engrain --analyzer openai analyze
ENGRAIN_ANALYZER=openai uv run engrain analyze
```

## OpenAI 兼容分析器

OpenAI 分析器使用官方 OpenAI Python SDK 流式调用 Chat Completions，并设置 `response_format={"type": "json_object"}`，要求模型返回 JSON 对象。Engrain 会在本地拼接 `delta.content`，流结束后再校验为包含 `events` 数组的结构。

批量 `analyze` 会将进度日志写到 stderr，包括待处理总数、当前输入、首个响应 chunk、完成耗时和错误信息。等待期间每 15 秒输出一次心跳；收到过流式数据后，心跳还会显示累计 chunk 数与最近一次 chunk 距今时间。命令完成后的汇总 JSON 单独写到 stdout，因此重定向或脚本解析 stdout 时不会混入日志。

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run engrain --analyzer openai analyze
```

使用兼容网关时，指定自定义地址：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="your-model"
export OPENAI_BASE_URL="https://your-compatible-endpoint/v1"
uv run engrain --analyzer openai analyze
```

相关环境变量：

| 环境变量 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` | API 密钥 |
| `OPENAI_MODEL` | 模型名 |
| `OPENAI_CHAT_MODEL` | 模型名的别名，二选一即可 |
| `OPENAI_BASE_URL` | 接口基础地址 |
| `ENGRAIN_ANALYZER` | 分析器类型，只接受 `local` 或 `openai` |
| `ENGRAIN_DB` | SQLite 数据库路径 |
| `ENGRAIN_EXPORT_DIR` | Markdown 导出目录 |
| `ENGRAIN_LANGUAGE_TOOL_URL` | LanguageTool 服务地址 |
| `ENGRAIN_REVIEW_COOLDOWN_DAYS` | 日复盘冷却天数，必须是大于等于 `0` 的整数 |
| `ENGRAIN_TIMEZONE` | IANA 时区名，例如 `Asia/Shanghai` |

命令行参数的优先级高于环境变量。`--openai-timeout` 当前只提供命令行配置，没有对应环境变量。

## LanguageTool 配置

LanguageTool 是可选的预检查服务，适合补充拼写、大小写、基础语法和风格检查：

```bash
uv run engrain --language-tool-url http://localhost:8081 analyze
```

项目会调用 `http://localhost:8081/v2/check`，语言固定为 `en-US`。

如果 LanguageTool 不可用，分析不会中断——系统会记录一个低置信度提示，本地分析器会忽略它。

## 周复盘渲染器

周复盘支持本地模板和 OpenAI 两种渲染方式：

```bash
uv run engrain weekly-review --renderer local
uv run engrain weekly-review --renderer openai
uv run engrain weekly-review --renderer auto
```

`auto` 是默认值。当全局分析器已经显式设为 `openai` 且配置完整时，周复盘会用 OpenAI 渲染，否则用本地模板。OpenAI 周复盘同样通过官方 SDK 发送非流式 JSON mode 请求。

## 日期与时区

日复盘、日导出、周统计和周导出默认使用检测到的系统 IANA 时区。检测顺序会参考 `TZ`、系统 zoneinfo 配置和运行时本地时区；确实无法识别时才回退到 `UTC`。可以用全局参数或环境变量覆盖：

```bash
uv run engrain --timezone Asia/Shanghai review
ENGRAIN_TIMEZONE=America/New_York uv run engrain weekly-stats
```

时区名必须是可用的 IANA 名称。`--timezone` 是全局参数，必须写在子命令前；命令行值优先于 `ENGRAIN_TIMEZONE`。

数据库中的 occurrence、observation 和复习时间仍统一保存为 UTC。查询某个本地日期时，Engrain 会把该时区的两个本地午夜分别转换成 UTC，并使用半开区间 `[start, end)`；因此夏令时切换日即使不是 24 小时也不会串日。

日复盘使用 `YYYY-MM-DD` 格式：

```bash
uv run engrain review --date 2026-05-07
```

周统计和周复盘的 `--week` 参数可以传入目标周内的任意本地日期，系统会自动计算该 ISO 周的周一到周日：

```bash
uv run engrain weekly-review --week 2026-05-07
```

周复盘 Markdown 标题显示包含性的周日，例如 `2026-07-06 to 2026-07-12`。机器可读统计 payload 的 `week.end` 则保持半开区间语义，值为排他的下周一 `2026-07-13`；payload 同时包含实际使用的 `timezone`。

## 返回码

命令行入口用不同的返回码表示错误类型：

| 返回码 | 含义 |
| --- | --- |
| `0` | 成功 |
| `2` | loader、输入或配置值错误 |
| `3` | 数据库错误 |
| `4` | OpenAI SDK 请求或响应解析错误 |
