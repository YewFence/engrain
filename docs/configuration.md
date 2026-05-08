# 配置

English Learn 通过全局命令行参数和环境变量来配置数据库、导出目录、预检查服务和分析器。

## 全局参数

这些参数对所有子命令生效，必须写在子命令前面：

```bash
uv run english-learn --db ./data/english.sqlite3 --export-dir ./notes stats
```

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--db` | `.english-learn/english-learn.sqlite3` | SQLite 数据库路径 |
| `--export-dir` | `exports/english-learn` | Markdown 导出目录 |
| `--language-tool-url` | 无 | LanguageTool 服务地址 |
| `--analyzer` | 自动 | 分析器类型：`local` 或 `openai` |
| `--openai-base-url` | `https://api.openai.com/v1` | OpenAI 兼容接口地址 |
| `--openai-model` | 无 | OpenAI 模型名 |
| `--openai-timeout` | `600.0` | 请求超时，单位秒 |

## 默认路径

初始化后，数据库会建在：

```text
.english-learn/english-learn.sqlite3
```

导出目录在：

```text
exports/english-learn
```

这两个路径都相对于你执行命令时所在的目录，建议在项目或固定工作区的根目录下运行。

## 分析器选择

没配置 OpenAI 模型时，默认使用本地规则分析器：

```bash
uv run english-learn analyze
```

设置了 `OPENAI_MODEL` 或 `OPENAI_CHAT_MODEL` 环境变量后，默认分析器会自动切换为 `openai`。你也可以显式指定：

```bash
uv run english-learn --analyzer local analyze
uv run english-learn --analyzer openai analyze
```

## OpenAI 兼容分析器

OpenAI 分析器通过 `/chat/completions` 接口以流式方式读取模型输出，要求模型返回 JSON 格式的结果。

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run english-learn --analyzer openai analyze
```

使用兼容网关时，指定自定义地址：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="your-model"
export OPENAI_BASE_URL="https://your-compatible-endpoint/v1"
uv run english-learn analyze
```

相关环境变量：

| 环境变量 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` | API 密钥 |
| `OPENAI_MODEL` | 模型名 |
| `OPENAI_CHAT_MODEL` | 模型名的别名，二选一即可 |
| `OPENAI_BASE_URL` | 接口基础地址 |
| `ENGLISH_LEARN_ANALYZER` | 默认分析器类型 |

命令行参数的优先级高于环境变量。

## LanguageTool 配置

LanguageTool 是可选的预检查服务，适合补充拼写、大小写、基础语法和风格检查：

```bash
uv run english-learn --language-tool-url http://localhost:8081 analyze
```

项目会调用 `http://localhost:8081/v2/check`，语言固定为 `en-US`。

如果 LanguageTool 不可用，分析不会中断——系统会记录一个低置信度提示，本地分析器会忽略它。

## 周复盘渲染器

周复盘支持本地模板和 OpenAI 两种渲染方式：

```bash
uv run english-learn weekly-review --renderer local
uv run english-learn weekly-review --renderer openai
uv run english-learn weekly-review --renderer auto
```

`auto` 是默认值。当全局分析器为 `openai` 且配置完整时，周复盘会用 OpenAI 渲染，否则用本地模板。

## 日期参数

日复盘使用 `YYYY-MM-DD` 格式：

```bash
uv run english-learn review --date 2026-05-07
```

周统计和周复盘的 `--week` 参数可以传入目标周内的任意一天，系统会自动计算该 ISO 周的起止日期：

```bash
uv run english-learn weekly-review --week 2026-05-07
```

## 返回码

命令行入口用不同的返回码表示错误类型：

| 返回码 | 含义 |
| --- | --- |
| `0` | 成功 |
| `2` | loader 错误 |
| `3` | 数据库错误 |
| `4` | 分析器错误或参数值错误 |
