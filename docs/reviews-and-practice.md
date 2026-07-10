# 复盘与练习

复盘和短陪练都围绕「错误模式」展开，而不是围绕每一条输入。这样可以把反复出现的问题合并处理，减少重复提醒。

## 日复盘

`review` 会输出当天最值得关注的 2~3 个错误模式，把复盘 Markdown 打印到终端。默认只是预览，不会修改数据库里的复盘状态：

```bash
uv run engrain review
```

指定日期：

```bash
uv run engrain review --date 2026-05-07
```

限制数量：

```bash
uv run engrain review --limit 3
```

日复盘只查目标本地日期的 occurrence observations。如果那天没有可复盘的内容，会显示暂无事件，不会把其他日期的记录混进来。未传 `--date` 时，默认使用系统 IANA 时区里的“今天”。

数据库时间仍统一保存为 UTC。Engrain 会把目标本地日期的起止午夜分别换算为 UTC，并用半开区间 `[start, end)` 查询，因此跨时区或夏令时切换不会把边界 observation 算进错误日期。可以用全局参数或环境变量覆盖时区：

```bash
uv run engrain --timezone Asia/Shanghai review
ENGRAIN_TIMEZONE=America/New_York uv run engrain review --date 2026-05-07
```

确认自己已经完成复盘时，显式传入 `--complete`：

```bash
uv run engrain review --complete
uv run engrain review --date 2026-05-07 --complete
```

### 复盘内容

日复盘是 Markdown 文本，包含生成标记、日期、生成时间、错误模式、真实例句、自然表达、公开来源摘要和下一步练习建议。公开摘要采用 `provider#短指纹` 格式，不包含完整本地路径；旧数据库里的旧版来源字符串也会在渲染时转换。

预览不会触发任何状态更新。只有 `review --complete` 才会对这次实际展示的内容执行：

| 行为 | 说明 |
| --- | --- |
| 标记已复盘 | 仅把这份复盘草稿中列出的 `learning_observations` 设为已复盘，不波及同一模式的其他历史 occurrence |
| 设置冷却期 | 默认 3 天内不再重复出现 |

冷却期由 `AppConfig.review_cooldown_days` 控制，可以通过 `ENGRAIN_REVIEW_COOLDOWN_DAYS` 设置为大于等于 `0` 的整数。

如果想把同样的内容写入文件，用 `export-daily`。导出永远是纯读取操作，不会标记事件，也不会设置冷却期：

```bash
uv run engrain export-daily
```

## 周统计

周统计输出 JSON，适合接入脚本或界面：

```bash
uv run engrain weekly-stats
uv run engrain weekly-stats --week 2026-05-07 --limit 10
```

`--week` 可以传目标周内的任意本地日期，系统会在配置时区中计算 ISO 周范围，再转换成 UTC 半开区间进行查询。

统计内容：

| 字段 | 说明 |
| --- | --- |
| `totals` | 全量 occurrence observation 数、模式数、已分析来源 occurrence 数、这些已分析 occurrence 的英文词数和复习次数，不受 Top-N 列表截断影响 |
| `focus_patterns` | 本周重点模式 |
| `improved_patterns` | 相比上周每千英文词 occurrence rate 下降的问题；分母只统计已分析 occurrence，任一周没有有效词数时不宣称改善 |
| `review_struggles` | 复习中 again 或 hard 较多的薄弱项 |

机器可读 payload 的 `week.start` 是周一，`week.end` 是排他的下周一，并包含实际使用的 `timezone`。Markdown 标题为了符合阅读习惯，会把结束日期显示为包含性的周日。例如 payload 是 `2026-07-06` 到排他的 `2026-07-13`，标题显示 `2026-07-06 to 2026-07-12`。

## 周复盘

```bash
uv run engrain weekly-review
uv run engrain weekly-review --week 2026-05-07 --limit 5
```

周复盘默认用本地模板。可以指定渲染器：

```bash
uv run engrain weekly-review --renderer local
uv run engrain weekly-review --renderer openai
uv run engrain weekly-review --renderer auto
```

OpenAI 渲染器只接收脱敏后的聚合统计和公开来源摘要，不会上传原始历史数据或完整本地路径。

## 短陪练

短陪练只考虑 `trigger_count > 0` 的 active pattern：先挑一个到期目标；如果没有到期目标，就选当前优先级最高的 active pattern，并创建一条明确的 practice session。分析重跑后触发数降为 `0` 的历史 pattern 不会进入练习。

```bash
uv run engrain practice
```

指定轮次：

```bash
uv run engrain practice --rounds 5
```

轮次只接受 3~5；传入范围外的值会直接返回命令行参数错误。

命令输出会包含 `session_id`、`pattern_id` 和练习内容。请保留 `session_id`，完成练习时需要用它准确关联这一次会话。启动练习不会自动记录 `good`、`hard` 等结果。

## 记录复习结果

复习结果有 4 种：

| 结果 | 含义 |
| --- | --- |
| `again` | 失败了，需要尽快再练 |
| `hard` | 勉强完成，缩短复习间隔 |
| `good` | 正常完成 |
| `easy` | 很轻松，拉长复习间隔 |

完成某一次短陪练时，按启动命令返回的 session ID 记录结果：

```bash
uv run engrain practice-result --session-id 42 --result good
```

系统会更新 ID 为 `42` 的那一次 practice session，并用该会话关联的错误模式更新复习调度；不会再按错误模式猜测“最近一次”会话。

复习调度由官方 `fsrs` 6.x 包完成。`again`、`hard`、`good`、`easy` 映射到 FSRS 的四档 Rating，系统持久化 stability、difficulty、card state、learning step 和 due time。模式 priority 只影响「先练哪个」，不会被当成记忆稳定度。

如果进行的是不依赖短陪练会话的独立复习，仍可直接记录指定错误模式的结果：

```bash
uv run engrain review-result --pattern-id 1 --result good
```

## 导出复盘

导出日复盘：

```bash
uv run engrain export-daily
uv run engrain export-daily --date 2026-05-07 --limit 3
```

导出周复盘：

```bash
uv run engrain export-weekly
uv run engrain export-weekly --week 2026-05-07 --limit 5
```

导出的文件会写入配置的导出目录。

## 使用建议

建议先积累少量真实输入，再开始看复盘：

```bash
uv run engrain import --loader codex --path /path/to/history
uv run engrain analyze --limit 50
uv run engrain review
uv run engrain practice --rounds 4
uv run engrain practice-result --session-id SESSION_ID --result good
```

如果复盘显示「暂无事件」，通常是因为还没有导入合格英文、还没有执行 `analyze`，或者错误模式正在冷却期内。
