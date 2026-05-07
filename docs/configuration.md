# Configuration

English Learn 可以通过全局命令行参数和环境变量配置数据库、导出目录、预检查服务和分析器。

## 全局参数

所有子命令都支持这些全局参数，它们必须写在子命令之前。

```bash
uv run english-learn --db ./data/english.sqlite3 --export-dir ./notes stats
```

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--db` | `.english-learn/english-learn.sqlite3` | SQLite 数据库路径 |
| `--export-dir` | `exports/english-learn` | Markdown 导出目录 |
| `--language-tool-url` | 无 | LanguageTool 服务地址 |
| `--analyzer` | 自动 | 分析器，支持 `local` 和 `openai` |
| `--openai-base-url` | `https://api.openai.com/v1` | OpenAI 兼容接口地址 |
| `--openai-model` | 无 | OpenAI 兼容模型名 |
| `--openai-timeout` | `45.0` | OpenAI 请求超时时间，单位为秒 |

## 默认路径

初始化后，默认数据库路径是。

```text
.english-learn/english-learn.sqlite3
```

默认导出目录是。

```text
exports/english-learn
```

这两个路径都相对于执行命令时的当前工作目录，所以建议在项目或固定工作区根目录执行命令。

## 分析器选择

如果没有配置 OpenAI 模型，默认使用本地规则分析器。

```bash
uv run english-learn analyze
```

如果设置了 `OPENAI_MODEL` 或 `OPENAI_CHAT_MODEL`，默认分析器会变成 `openai`。你也可以显式指定。

```bash
uv run english-learn --analyzer local analyze
uv run english-learn --analyzer openai analyze
```

## OpenAI 兼容分析器

OpenAI 兼容分析器使用 `/chat/completions` 接口，并要求模型返回 JSON 对象。

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run english-learn --analyzer openai analyze
```

使用兼容网关时，可以指定基础地址。

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="your-model"
export OPENAI_BASE_URL="https://your-compatible-endpoint/v1"
uv run english-learn analyze
```

对应环境变量如下。

| 环境变量 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` | 接口密钥 |
| `OPENAI_MODEL` | 模型名 |
| `OPENAI_CHAT_MODEL` | 模型名兼容别名 |
| `OPENAI_BASE_URL` | 接口基础地址 |
| `ENGLISH_LEARN_ANALYZER` | 默认分析器类型 |

命令行参数优先级高于环境变量。

## LanguageTool 配置

LanguageTool 是可选预检查服务，适合补充拼写、大小写、基础语法和风格候选问题。

```bash
uv run english-learn --language-tool-url http://localhost:8081 analyze
```

项目会调用 `http://localhost:8081/v2/check`，语言固定为 `en-US`。

如果 LanguageTool 不可用，分析不会中断，系统会记录一个低置信度的工具不可用候选项，本地分析器会忽略它。

## 周复盘渲染器

周复盘支持本地模板和 OpenAI 渲染。

```bash
uv run english-learn weekly-review --renderer local
uv run english-learn weekly-review --renderer openai
uv run english-learn weekly-review --renderer auto
```

`auto` 是默认值。如果全局分析器为 `openai` 且 OpenAI 配置完整，周复盘会使用 OpenAI 渲染，否则使用本地模板。

## 日期参数

日复盘使用 `YYYY-MM-DD`。

```bash
uv run english-learn review --date 2026-05-07
```

周统计和周复盘的 `--week` 参数可以传入目标周内任意一天，系统会自动计算该 ISO 周的周一到下周一。

```bash
uv run english-learn weekly-review --week 2026-05-07
```

## 返回码

命令行入口会使用不同返回码表示错误类型。

| 返回码 | 含义 |
| --- | --- |
| `0` | 成功 |
| `2` | loader 错误 |
| `3` | 数据库错误 |
| `4` | 分析器错误或参数值错误 |
