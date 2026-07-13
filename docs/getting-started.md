# 快速入门

这篇文档带你从零开始跑通一次完整流程：安装 → 初始化 → 输入英文 → 分析 → 复盘 → 导出。

## 前置要求

需要 Python 3.11 或更高版本，以及 uv 包管理器：

```bash
uv --version
python --version
```

## 第一步：安装依赖

在项目根目录执行：

```bash
uv sync
```

它会根据 `pyproject.toml` 和 `uv.lock` 创建或更新本地虚拟环境。

## 第二步：初始化数据库

```bash
uv run engrain init
```

数据库会建在 `$XDG_DATA_HOME/engrain/engrain.sqlite3`；没有设置 `XDG_DATA_HOME` 时使用 `~/.local/share/engrain/engrain.sqlite3`。如果数据库已存在，这个命令会执行迁移，保持 schema 最新。

## 第三步：选分析器

默认是 `local` 分析器，用项目内置规则，不需要联网也不需要 API key。第一次建议先用它验证整套流程能不能跑通。

### 用本地分析器试一段

```bash
uv run engrain check-text "i has a problem and it works in my local."
```

这条命令会在内存中完成脱敏和分析，输出候选问题与学习事件，但不会写入长期学习画像。确认这句话是一次要纳入统计和复习的真实出现时，再显式保存：

```bash
uv run engrain check-text "i has a problem and it works in my local." --save
```

### 想用 OpenAI 的话

设置好 API key 和模型名后，还要显式选择 `openai` 分析器：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4.1-mini"
uv run engrain --analyzer openai check-text "Can you help me to fix this issue in my local?"
```

使用 DeepSeek 等 OpenAI-compatible 服务时，再通过 `OPENAI_BASE_URL` 指定接口地址：

```bash
export OPENAI_API_KEY="..."
export OPENAI_MODEL="deepseek-v4-pro"
export OPENAI_BASE_URL="https://api.deepseek.com"
uv run engrain --analyzer openai check-text "Can you help me to fix this issue in my local?"
```

也可以通过 `ENGRAIN_ANALYZER` 持续启用：

```bash
export ENGRAIN_ANALYZER="openai"
uv run engrain check-text "Can you help me to fix this issue in my local?"
```

仅设置模型变量不会自动联网，默认分析器仍然是 `local`。OpenAI 分析器使用官方 Python SDK，以流式 Chat Completions JSON mode 获取结果；流式内容会在本地拼接完成后再进行 JSON 校验。

批量运行 `analyze` 时，Engrain 会在 stderr 中显示总条数、当前输入、单条耗时和完成情况。收到首个响应 chunk 时会立即记录；之后每 15 秒输出一次心跳，显示累计 chunk 数和最近一次流式活动时间。最终汇总 JSON 仍单独写到 stdout。

OpenAI 分析器只会发送脱敏后的用户文本、候选问题和 `provider#短指纹` 形式的公开来源摘要，不会上传完整聊天历史或本地文件路径。

## (可选) 接入 LanguageTool

LanguageTool 是预检查层，用来补充拼写和基础语法问题。最终要不要生成学习事件，还是由分析器决定：

```bash
uv run engrain --language-tool-url http://localhost:8081 check-text "i has a problem and it works in my local."
```

后续 `analyze` 也要用的话，同样把 `--language-tool-url` 写在子命令前面：

```bash
uv run engrain --language-tool-url http://localhost:8081 analyze
```

## 第四步：从聊天记录导入

试试从你日常用的 agent 里导入一些真实的英文。`import` 命令会抽取你写的英文并清洗脱敏：相同文本复用一份待分析内容，每个不同来源的真实出现仍单独记录。它不会调用 AI、不会修改原始文件：

```bash
uv run engrain import --loader codex --path ./samples
```

`--path` 决定了扫描范围。可以是一个文件、某一天的目录、一个项目目录，也可以是一整个历史根目录。传目录时会递归扫描。**建议第一次先传小范围试试**，比如某一天的目录或单个 JSONL 文件。

常见路径参考：

| 工具 | 路径 |
| --- | --- |
| Codex | `~/.codex/sessions` |
| Claude Code | `~/.claude/projects` |
| OpenCode | `~/.local/share/opencode` 或其下的 `opencode.db` |

导入完成后，运行分析：

```bash
uv run engrain analyze
```

`import` 只是把原材料准备好，`analyze` 才真正生成候选问题、学习事件和错误模式。

导入不会把所有记录都当成「今天」的。系统会尽可能用原始消息里的时间戳，所以分析旧记录后，用对应日期查看即可：

```bash
uv run engrain import --loader codex --path ~/.codex/sessions/2026/05/07
uv run engrain analyze
uv run engrain review --date 2026-05-07
```

OpenCode 导入：

```bash
uv run engrain import --loader opencode --path /path/to/opencode/storage
uv run engrain analyze
```

Claude Code 导入：

```bash
uv run engrain import --loader claude-code --path /path/to/claude/projects
uv run engrain analyze
```

## 第五步：查看统计

```bash
uv run engrain stats
```

会显示唯一内容数、真实来源出现数、待分析内容数、候选问题数、学习事件数、学习 observation 数和错误模式数。

## 第六步：日复盘

```bash
uv run engrain review
```

`review` 会挑出当前已经到期、优先级最高的 2~3 个错误模式，配上最近的真实例句并生成 Markdown 复盘报告。默认只是预览，不会修改学习状态。

已经排到未来的 pattern 如果再次出现真实错误，会立即重新到期；完成复习后，再由 FSRS 根据评分计算下一次时间。

确认自己已经完成这份复盘后，再显式更新 FSRS 状态。默认结果是 `good`，也可以选择 `again`、`hard` 或 `easy`：

```bash
uv run engrain review --complete
uv run engrain review --complete --result hard
```

只想导出文件、不改数据库状态的话，用 `export-daily`：

```bash
uv run engrain export-daily
```

## 第七步：短陪练

```bash
uv run engrain practice --rounds 4
```

短陪练会挑一个最值得练习的错误模式，生成 3~5 轮练习，并输出这次练习的 `session_id` 和 `pattern_id`。练完后用 `session_id` 记录结果，系统会准确更新这一次会话和下次复习时间：

```bash
uv run engrain practice-result --session-id 42 --result good
```

下次复习时间由官方 `fsrs` 6.x 调度器根据 `again`、`hard`、`good` 或 `easy` 计算；模式优先级只影响选题顺序，不会污染 FSRS 记忆状态。

`review --complete` 会一次更新本次展示的全部 pattern；如果想给其中某个 pattern 单独评分，仍可以使用 `review-result --pattern-id 1 --result good`。

## 第八步：导出文件

```bash
uv run engrain export-daily
uv run engrain export-weekly
uv run engrain export-handbook
```

导出目录默认是 `$XDG_DATA_HOME/engrain/exports`；没有设置 XDG 时是 `~/.local/share/engrain/exports`。所有导出的文件都带有 `<!-- engrain:generated -->` 标记，下次导入时会被自动跳过。

## 接下来

- 调整配置 → [configuration.md](configuration.md)
- 了解更多导入方式 → [importing-data.md](importing-data.md)
- 深入复盘和练习 → [reviews-and-practice.md](reviews-and-practice.md)
