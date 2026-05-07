# Exports

English Learn 的导出文件都是普通 Markdown，不依赖 Obsidian、Anki 或其他知识库工具。

## 默认导出目录

默认导出目录是。

```text
exports/english-learn
```

可以通过全局参数修改。

```bash
uv run english-learn --export-dir ./notes/english-learn export-daily
```

## 生成标记

所有导出文件都应该包含生成标记。

```html
<!-- english-learn:generated -->
```

导入阶段会跳过带有这个标记的文件，避免把系统生成内容重新当成用户写作输入。

## 日复盘导出

```bash
uv run english-learn export-daily
```

指定日期。

```bash
uv run english-learn export-daily --date 2026-05-07
```

文件命名格式如下。

```text
daily-review-YYYY-MM-DD.md
```

内容包括日期、生成时间、重点错误模式、真实例句、自然版本、来源摘要和下一步练习建议。

## 周复盘导出

```bash
uv run english-learn export-weekly
```

指定目标周。

```bash
uv run english-learn export-weekly --week 2026-05-07 --renderer local
```

文件命名格式如下。

```text
weekly-review-YYYY-MM-DD.md
```

文件名中的日期是目标 ISO 周的周一。

## 个人表达手册导出

```bash
uv run english-learn export-handbook
```

限制条目数。

```bash
uv run english-learn export-handbook --limit 100
```

文件名固定为。

```text
personal-expression-handbook.md
```

表达手册会按优先级汇总错误模式，每个模式包含问题类型、可复用规则、严重度、触发次数、练习建议、用户例句、自然版本和来源摘要。

## Obsidian 使用方式

导出目录可以直接放在 Obsidian vault 里，或者导出后再移动到 vault。项目不会依赖 Obsidian 插件，也不会读取 Obsidian 作为默认输入源。

如果把导出目录放进后续扫描范围，生成标记会阻止这些文件被重新导入。

## Anki 状态

当前版本只在学习事件上记录 `output_anki` 候选标记，还没有实现 AnkiConnect 写入或卡组文件导出。Anki 属于后续输出端，不参与当前复习调度的核心逻辑。

## 文件覆盖行为

日复盘和周复盘的文件名包含日期，同一天或同一周重复导出会覆盖同名文件。个人表达手册文件名固定，重复导出也会覆盖旧文件。

如果需要保留历史版本，可以把导出目录交给 Git 或其他文件版本工具管理。
