"""进程内异步任务队列（将 API 路由/服务层与 JobRunner 执行器彻底解耦）。"""

import asyncio

job_queue: asyncio.Queue[str] = asyncio.Queue()


async def enqueue_job(job_id: str) -> None:
    """将待执行任务 ID 投递到调度队列。"""
    await job_queue.put(job_id)
