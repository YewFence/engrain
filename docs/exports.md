# Exports

Engrain 的导出文件都是普通 Markdown，不依赖 Obsidian、Anki 或其他知识库工具。

## 默认导出目录

默认导出目录是：

```text
$XDG_DATA_HOME/engrain/exports
```

没有设置 `XDG_DATA_HOME` 时是 `~/.local/share/engrain/exports`。默认位置不随当前工作目录变化。

可以通过全局参数或 `ENGRAIN_EXPORT_DIR` 修改。

```bash
uv run engrain --export-dir ./notes/engrain export-daily
```

在 POSIX 系统上，新建导出目录使用 `0700`，每个生成的 Markdown 文件写盘后收紧到 `0600`。若自定义导出目录已经存在，Engrain 保留目录本身的既有 mode，只收紧生成文件。

## 生成标记

所有导出文件都应该包含生成标记。

```html
<!-- engrain:generated -->
```

导入阶段会跳过带有这个标记的文件，避免把系统生成内容重新当成用户写作输入。

## 日复盘导出

```bash
uv run engrain export-daily
```

指定日期。

```bash
uv run engrain export-daily --date 2026-05-07
```

文件命名格式如下。

```text
daily-review-YYYY-MM-DD.md
```

内容包括日期、生成时间、FSRS 已到期的重点错误模式、最近真实例句、自然版本、公开来源摘要和下一步练习建议。来源以 `provider#短指纹` 显示，不包含完整本地路径。

文件名和内容中的日期按配置的 IANA 本地时区计算。默认导出当前已到期队列；显式传 `--date` 时，导出截至该本地日期末已经到期的队列。可以使用全局 `--timezone Asia/Shanghai` 或 `ENGRAIN_TIMEZONE` 覆盖系统时区。

日复盘导出是纯读取操作：它不会把 observation 标记为已复习，也不会推进 FSRS。需要在实际完成复盘后推进状态时，请使用 `review --complete`，必要时通过 `--result` 指定评分。

## 周复盘导出

```bash
uv run engrain export-weekly
```

指定目标周。

```bash
uv run engrain export-weekly --week 2026-05-07 --renderer local
```

文件命名格式如下。

```text
weekly-review-YYYY-MM-DD.md
```

文件名中的日期是目标时区里 ISO 周的周一。Markdown 标题显示包含性的周日，例如 `2026-07-06 to 2026-07-12`；底层统计 payload 的 `week.end` 仍是排他的下周一 `2026-07-13`。

## 个人表达手册导出

```bash
uv run engrain export-handbook
```

限制条目数。

```bash
uv run engrain export-handbook --limit 100
```

文件名固定为。

```text
personal-expression-handbook.md
```

表达手册只汇总 `trigger_count > 0` 的 active pattern，并按优先级排序。每个模式包含问题类型、可复用规则、严重度、触发次数、练习建议、用户例句、自然版本和公开来源摘要；分析重跑后已没有 observation 的零触发历史模式不会导出。

所有 Markdown 在写盘前都会再次过滤绝对本地路径。这层出口保护也覆盖旧数据库中尚未迁移的 legacy 来源摘要。

## Obsidian 使用方式

导出目录可以直接放在 Obsidian vault 里，或者导出后再移动到 vault。项目不会依赖 Obsidian 插件，也不会读取 Obsidian 作为默认输入源。

如果把导出目录放进后续扫描范围，生成标记会阻止这些文件被重新导入。

## Anki 状态

当前版本只在学习事件上记录 `output_anki` 候选标记，还没有实现 AnkiConnect 写入或卡组文件导出。Anki 属于后续输出端，不参与当前复习调度的核心逻辑。

## 文件覆盖行为

日复盘和周复盘的文件名包含日期，同一天或同一周重复导出会覆盖同名文件。个人表达手册文件名固定，重复导出也会覆盖旧文件。

如果需要保留历史版本，可以把导出目录交给 Git 或其他文件版本工具管理。
