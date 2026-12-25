from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp
from taskiq import AsyncBroker

from yumeiro.core.config import AppEnv, Settings, get_settings
from yumeiro.core.exception_handlers import register_exception_handlers
from yumeiro.core.logging import setup_logging
from yumeiro.core.middleware import REQUEST_ID_HEADER, AccessLogMiddleware, RequestIdMiddleware
from yumeiro.core.security import JwtManager
from yumeiro.infra.database import Database
from yumeiro.infra.http import create_http_client
from yumeiro.infra.rate_limit import RateLimiter
from yumeiro.infra.redis import RedisManager
from yumeiro.infra.storage import StorageClient
from yumeiro.infra.tasks import broker as default_broker
from yumeiro.router import root_router


def create_app(
    settings: Settings | None = None,
    *,
    task_broker: AsyncBroker | None = default_broker,
) -> FastAPI:
    """构造内部 FastAPI 实例 (供 CLI、Taskiq 与路由装配使用)"""
    cfg = settings or get_settings()
    setup_logging(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = Database.from_settings(cfg)
        redis_mgr = RedisManager.from_settings(cfg)
        rate_limiter = RateLimiter.from_settings(
            cfg,
            connection_pool=redis_mgr.client.connection_pool,
        )
        storage = StorageClient.from_settings(cfg)
        http_client = create_http_client(cfg)
        app.state.db = db
        app.state.redis = redis_mgr
        app.state.rate_limiter = rate_limiter
        app.state.storage = storage
        app.state.http_client = http_client
        if task_broker is not None and not task_broker.is_worker_process:
            await task_broker.startup()
        try:
            yield
        finally:
            if task_broker is not None and not task_broker.is_worker_process:
                await task_broker.shutdown()
            await http_client.aclose()
            storage.close()
            await rate_limiter.close()
            await redis_mgr.close()
            await db.close()

    enable_docs = cfg.app_env is not AppEnv.PRODUCTION
    app = FastAPI(
        title=cfg.app_name,
        docs_url="/docs" if enable_docs else None,
        redoc_url="/redoc" if enable_docs else None,
        openapi_url="/openapi.json" if enable_docs else None,
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.jwt_manager = JwtManager.from_settings(cfg)

    register_exception_handlers(app)
    app.include_router(root_router)

    return app


def wrap_asgi(app: ASGIApp, settings: Settings) -> ASGIApp:
    """按从外到内 RequestId -> AccessLog -> CORS -> FastAPI 装配最外层 ASGI 栈"""
    cors_app = CORSMiddleware(
        app=app,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER],
    )
    return RequestIdMiddleware(AccessLogMiddleware(cors_app))


def create_asgi_app(
    settings: Settings | None = None,
    *,
    task_broker: AsyncBroker | None = default_broker,
) -> ASGIApp:
    """构造对外服务的完整 ASGI 入口 (Uvicorn 使用 --factory 启动)"""
    cfg = settings or get_settings()
    app = create_app(cfg, task_broker=task_broker)
    return wrap_asgi(app, cfg)
