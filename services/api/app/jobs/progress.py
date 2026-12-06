"""SSE 进度事件广播封装（严格遵守 01 §5.4 四类事件：stage / cost / log / done）。"""

from collections import defaultdict, deque
from datetime import UTC, datetime

from app.core.events import event_bus
from app.schemas.jobs import JobLogEntry


def job_channel(job_id: str) -> str:
    """返回任务的 EventBus 频道名。"""
    return f"job:{job_id}"


class JobProgressTracker:
    """管理任务进度广播与最近 50 条运行日志缓存。"""

    def __init__(self) -> None:
        self._logs: dict[str, deque[JobLogEntry]] = defaultdict(lambda: deque(maxlen=50))

    def get_logs(self, job_id: str) -> list[JobLogEntry]:
        return list(self._logs.get(job_id, ()))

    async def emit_stage(
        self,
        job_id: str,
        *,
        stage: str,
        status: str,
        done: int,
        total: int,
        failed: int,
        eta_sec: int | None = None,
    ) -> None:
        await event_bus.publish(
            job_channel(job_id),
            {
                "event": "stage",
                "data": {
                    "stage": stage,
                    "status": status,
                    "done": done,
                    "total": total,
                    "failed": failed,
                    "eta_sec": eta_sec,
                },
            },
        )

    async def emit_cost(self, job_id: str, *, spent: float, cap: float) -> None:
        await event_bus.publish(
            job_channel(job_id),
            {
                "event": "cost",
                "data": {
                    "spent": round(spent, 4),
                    "cap": round(cap, 2),
                    "currency": "CNY",
                },
            },
        )

    async def emit_log(self, job_id: str, *, level: str, message: str) -> None:
        entry = JobLogEntry(ts=datetime.now(UTC), level=level, message=message)
        self._logs[job_id].append(entry)
        await event_bus.publish(
            job_channel(job_id),
            {
                "event": "log",
                "data": {
                    "ts": entry.ts.isoformat(),
                    "level": level,
                    "message": message,
                },
            },
        )

    async def emit_done(self, job_id: str, *, status: str, duration_sec: int) -> None:
        await event_bus.publish(
            job_channel(job_id),
            {
                "event": "done",
                "data": {
                    "status": status,
                    "duration_sec": duration_sec,
                },
            },
        )


progress_tracker = JobProgressTracker()
