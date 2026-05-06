# English Learn

本项目是本地优先的英语学习代理，第一阶段实现从本地代理记录导入用户英文、脱敏过滤、候选检查、结构化学习事件、错误模式合并、复习调度、日复盘、短陪练和 Markdown 导出。

## 快速开始

```bash
uv run english-learn init
uv run english-learn import --loader codex --path ./samples
uv run english-learn analyze
uv run english-learn review
uv run english-learn practice
uv run english-learn export-daily
uv run english-learn export-handbook
```

默认数据库路径是 `.english-learn/english-learn.sqlite3`，默认导出目录是 `exports/english-learn`。
