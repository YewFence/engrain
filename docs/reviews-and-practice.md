# 复盘与练习

复盘和短陪练都围绕「错误模式」展开，而不是围绕每一条输入。这样可以把反复出现的问题合并处理，减少重复提醒。

## 日复盘

`review` 会输出当天最值得关注的 2~3 个错误模式，把复盘 Markdown 打印到终端，同时更新数据库里的复盘状态：

```bash
uv run english-learn review
```

指定日期：

```bash
uv run english-learn review --date 2026-05-07
```

限制数量：

```bash
uv run english-learn review --limit 3
```

日复盘只查目标日期的学习事件。如果那天没有可复盘的内容，会显示暂无事件，不会把其他日期的记录混进来。默认日期按 UTC 当前日期计算。

### 复盘内容

日复盘是 Markdown 文本，包含生成标记、日期、生成时间、错误模式、真实例句、自然表达、来源摘要和下一步练习建议。

每个被选中的错误模式会触发以下状态更新：

| 行为 | 说明 |
| --- | --- |
| 标记已复盘 | 相关学习事件设为已复盘 |
| 设置冷却期 | 默认 3 天内不再重复出现 |

冷却期由 `AppConfig.review_cooldown_days` 控制，目前命令行没有暴露这个参数。

如果只想把同样的内容写入文件，用 `export-daily`。它内部调用同一套复盘逻辑，因此也会有相同的标记和冷却期行为：

```bash
uv run english-learn export-daily
```

## 周统计

周统计输出 JSON，适合接入脚本或界面：

```bash
uv run english-learn weekly-stats
uv run english-learn weekly-stats --week 2026-05-07 --limit 10
```

`--week` 可以传目标周内的任意一天，系统自动计算 ISO 周范围。

统计内容：

| 字段 | 说明 |
| --- | --- |
| `totals` | 本周事件数、模式数、复习次数 |
| `focus_patterns` | 本周重点模式 |
| `improved_patterns` | 相比上周减少的问题 |
| `review_struggles` | 复习中 again 或 hard 较多的薄弱项 |

## 周复盘

```bash
uv run english-learn weekly-review
uv run english-learn weekly-review --week 2026-05-07 --limit 5
```

周复盘默认用本地模板。可以指定渲染器：

```bash
uv run english-learn weekly-review --renderer local
uv run english-learn weekly-review --renderer openai
uv run english-learn weekly-review --renderer auto
```

OpenAI 渲染器只接收脱敏后的聚合统计，不会上传原始历史数据。

## 短陪练

短陪练会挑一个到期的错误模式。如果没有到期模式，就选当前优先级最高的：

```bash
uv run english-learn practice
```

指定轮次：

```bash
uv run english-learn practice --rounds 5
```

轮次会被限制在 3~5 之间，传入更小或更大的值都会压到这个范围。

## 记录复习结果

复习结果有 4 种：

| 结果 | 含义 |
| --- | --- |
| `again` | 失败了，需要尽快再练 |
| `hard` | 勉强完成，缩短复习间隔 |
| `good` | 正常完成 |
| `easy` | 很轻松，拉长复习间隔 |

记录指定错误模式的复习结果：

```bash
uv run english-learn review-result --pattern-id 1 --result good
```

生成陪练的同时记录结果：

```bash
uv run english-learn practice --rounds 4 --result hard
```

这会同时写入复习历史，并更新最近一次 practice session 的结果。

## 导出复盘

导出日复盘：

```bash
uv run english-learn export-daily
uv run english-learn export-daily --date 2026-05-07 --limit 3
```

导出周复盘：

```bash
uv run english-learn export-weekly
uv run english-learn export-weekly --week 2026-05-07 --limit 5
```

导出的文件会写入配置的导出目录。

## 使用建议

建议先积累少量真实输入，再开始看复盘：

```bash
uv run english-learn import --loader codex --path /path/to/history
uv run english-learn analyze --limit 50
uv run english-learn review
uv run english-learn practice --rounds 4
```

如果复盘显示「暂无事件」，通常是因为还没有导入合格英文、还没有执行 `analyze`，或者错误模式正在冷却期内。
