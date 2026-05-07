# Reviews and Practice

复盘和短陪练都围绕错误模式展开，不直接围绕每条输入展开。这样可以把重复出现的问题合并处理，并减少打扰。

## 日复盘

输出当天最值得处理的 2 到 3 个错误模式。

```bash
uv run english-learn review
```

指定日期。

```bash
uv run english-learn review --date 2026-05-07
```

限制数量。

```bash
uv run english-learn review --limit 3
```

日复盘会优先查找目标日期的学习事件。如果目标日期没有可复盘事件，会回退到全局最高优先级模式。

## 日复盘内容

日复盘是 Markdown 文本，包含生成标记、日期、生成时间、错误模式、真实例句、自然版本、来源摘要和下一步练习建议。

每个被选中的错误模式会执行两件事。

| 行为 | 说明 |
| --- | --- |
| 标记已进入日复盘 | 相关学习事件会设置为已复盘 |
| 设置冷却期 | 默认 3 天内不再重复进入复盘 |

冷却期由 `AppConfig.review_cooldown_days` 控制，目前命令行没有暴露这个参数。

## 周统计

周统计输出 JSON，适合后续接入脚本或界面。

```bash
uv run english-learn weekly-stats
uv run english-learn weekly-stats --week 2026-05-07 --limit 10
```

`--week` 可以传入目标周里的任意一天，系统会自动计算 ISO 周。

统计内容包括。

| 字段 | 说明 |
| --- | --- |
| `totals` | 本周事件数、模式数、复习次数 |
| `focus_patterns` | 本周重点模式 |
| `improved_patterns` | 相比上周减少的问题 |
| `review_struggles` | 本周复习里 again 或 hard 较多的问题 |

## 周复盘

```bash
uv run english-learn weekly-review
uv run english-learn weekly-review --week 2026-05-07 --limit 5
```

周复盘默认使用本地模板。也可以指定渲染器。

```bash
uv run english-learn weekly-review --renderer local
uv run english-learn weekly-review --renderer openai
uv run english-learn weekly-review --renderer auto
```

OpenAI 渲染器只接收脱敏聚合统计，不接收全量原始历史。

## 短陪练

短陪练会选择一个到期的错误模式。如果没有到期模式，会使用当前最高优先级模式。

```bash
uv run english-learn practice
```

指定轮次。

```bash
uv run english-learn practice --rounds 5
```

轮次会被限制在 3 到 5 之间。即使传入更小或更大的值，系统也会自动压到这个范围。

## 记录复习结果

复习结果支持四种。

| 结果 | 含义 |
| --- | --- |
| `again` | 失败，需要尽快再练 |
| `hard` | 勉强完成，应该缩短间隔 |
| `good` | 正常完成 |
| `easy` | 很轻松，可以拉长间隔 |

记录指定错误模式的结果。

```bash
uv run english-learn review-result --pattern-id 1 --result good
```

生成陪练后立即记录结果。

```bash
uv run english-learn practice --rounds 4 --result hard
```

这会同时写入 review history，并更新最新一次 practice session 的结果。

## 导出复盘

导出日复盘。

```bash
uv run english-learn export-daily
uv run english-learn export-daily --date 2026-05-07 --limit 3
```

导出周复盘。

```bash
uv run english-learn export-weekly
uv run english-learn export-weekly --week 2026-05-07 --limit 5
```

导出的复盘文件会写到配置的导出目录。

## 使用建议

建议先积累少量真实输入，再开始看复盘。

```bash
uv run english-learn import --loader codex --path /path/to/history
uv run english-learn analyze --limit 50
uv run english-learn review
uv run english-learn practice --rounds 4
```

如果复盘显示暂无事件，通常表示还没有导入合格英文、还没有执行 `analyze`，或者错误模式正在冷却期。
