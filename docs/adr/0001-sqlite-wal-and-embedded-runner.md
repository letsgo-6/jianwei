# ADR-0001：采用 SQLite WAL 模式与进程内可续跑异步任务调度器

- **状态**：已采纳
- **日期**：2026-12-02

## 背景与约束
见微定位为单人或小团队本机一键部署的对话分析工作台（`make up && make seed && make demo`），不希望引入 Redis、Celery、PostgreSQL 等重型外部依赖，同时需要保证 10,000+ 条会话打标期间页面不卡顿，且进程崩溃重启后能从精确断点恢复执行。

## 决策
1. 主库使用 SQLite 并强制启用 `PRAGMA journal_mode = WAL` 与 `busy_timeout=5000`，由 CI 门禁 `check.ps1` 验证 WAL 生效。
2. 异步任务队列 `JobRunner` 内嵌运行于 FastAPI Lifespan，通过 `job_stages`（7 阶段）与 `label_tasks`（单条级状态机）记录细粒度进度，重启时自动重置处于 `running` 的任务并续跑；预留 `WORKER_MODE=standalone` 扩展口。

## 后果与取舍
- **优点**：零外部中间件、单文件备份恢复方便、开发与容器部署完全一致。
- **权衡**：单机并发写入吞吐上限约为 ≤ 5 个并行分析任务；当需要多机分布式队列时，可将 `DATABASE_URL` 切换为 PostgreSQL 并将 `enqueue_job` 替换为外部 Broker。
