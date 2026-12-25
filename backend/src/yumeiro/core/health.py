import asyncio
from collections.abc import Awaitable
from typing import Any

import structlog
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from yumeiro.common.codes import CommonApiCode
from yumeiro.common.responses import ApiResponse
from yumeiro.core.config import Settings

logger = structlog.get_logger(__name__)

health_router = APIRouter(tags=["system"])


async def _probe(name: str, coro: Awaitable[Any], timeout: float) -> tuple[str, bool]:
    try:
        await asyncio.wait_for(coro, timeout=timeout)
    except Exception as exc:
        logger.warning("就绪探针检查失败", dependency=name, error=str(exc))
        return name, False
    return name, True


@health_router.get("/health", response_model=ApiResponse[dict[str, str]])
async def health_check() -> ApiResponse[dict[str, str]]:
    """存活探针: 仅校验应用进程响应正常"""
    return ApiResponse.success({"status": "ok"})


@health_router.get("/health/ready", response_model=ApiResponse[dict[str, Any]])
async def readiness_check(request: Request) -> JSONResponse:
    """就绪探针: 并发校验 PostgreSQL 与 Redis 连通性"""
    settings: Settings = request.app.state.settings
    timeout = settings.health_check_timeout_seconds

    results = await asyncio.gather(
        _probe("database", request.app.state.db.ping(), timeout),
        _probe("redis", request.app.state.redis.ping(), timeout),
    )
    checks = {name: ("ok" if ok else "error") for name, ok in results}

    if all(ok for _, ok in results):
        return ApiResponse.success(
            {"status": "ready", "checks": checks},
        ).to_json_response(CommonApiCode.SUCCESS.http_status)

    return ApiResponse(
        code=CommonApiCode.SERVICE_UNAVAILABLE.code,
        message=CommonApiCode.SERVICE_UNAVAILABLE.message,
        data={"status": "degraded", "checks": checks},
    ).to_json_response(CommonApiCode.SERVICE_UNAVAILABLE.http_status)
