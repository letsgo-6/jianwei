"""任务写入只读护栏（保护 is_demo=True / job_id="demo" 示例报告不被篡改）。"""

from app.core.errors import AppError
from app.models.job import Job


def ensure_job_writable(job: Job | None, *, allow_demo: bool = False) -> None:
    """若目标任务为只读示例报告且未显式允许种子初始化，则抛出 403 E_DEMO_READONLY。"""
    if job is not None and (job.is_demo or job.id == "demo") and not allow_demo:
        raise AppError(
            code="E_DEMO_READONLY",
            message="示例报告为只读模式，不支持修改或操作",
            status_code=403,
            details={"job_id": job.id},
        )
