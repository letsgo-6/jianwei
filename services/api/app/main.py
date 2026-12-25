"""FastAPI 应用入口：CORS、trace_id 中间件、错误信封、JobRunner 生命周期与路由注册。"""

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import (
    clusters,
    conversations,
    datasets,
    evalcases,
    health,
    insights,
    jobs,
    opportunities,
)
from app.api.routers import settings as settings_router
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, trace_id_var
from app.jobs.runner import JobRunner
from app.llm.gateway import probe_llm_connection
from app.privacy.settings_service import register_llm_probe_executor

job_runner = JobRunner(session_factory=SessionLocal)


@asynccontextmanager
async def _lifespan(_application: FastAPI) -> AsyncIterator[None]:
    """启动与停止内嵌 JobRunner，并自动恢复上次中断的任务。"""
    await job_runner.start()
    try:
        yield
    finally:
        await job_runner.stop()


def create_app(*, enable_runner: bool = True) -> FastAPI:
    """构建并返回配置完整的 FastAPI 应用实例。"""
    settings = get_settings()
    configure_logging(settings.log_level)

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=_lifespan if enable_runner else None,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def attach_trace_id(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        trace_id = request.headers.get("X-Trace-Id") or uuid.uuid4().hex[:12]
        token = trace_id_var.set(trace_id)
        try:
            response = await call_next(request)
            response.headers["X-Trace-Id"] = trace_id
            return response
        finally:
            trace_id_var.reset(token)

    register_llm_probe_executor(probe_llm_connection)
    register_exception_handlers(application)
    application.include_router(health.router, prefix="/api")
    application.include_router(datasets.router, prefix="/api")
    application.include_router(jobs.router, prefix="/api")
    application.include_router(clusters.router, prefix="/api")
    application.include_router(insights.router, prefix="/api")
    application.include_router(conversations.router, prefix="/api")
    application.include_router(opportunities.router, prefix="/api")
    application.include_router(evalcases.router, prefix="/api")
    application.include_router(settings_router.router, prefix="/api")
    return application


app = create_app()
