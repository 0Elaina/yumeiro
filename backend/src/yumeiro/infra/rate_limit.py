from collections.abc import Awaitable, Callable
from typing import Any

import redis.asyncio as aioredis
import structlog
from fastapi import Request
from limits import RateLimitItem, parse
from limits.aio.storage import RedisStorage, Storage
from limits.aio.strategies import MovingWindowRateLimiter

from yumeiro.common.codes import CommonApiCode
from yumeiro.common.exceptions import BusinessException
from yumeiro.core.config import Settings

logger = structlog.get_logger(__name__)

KeyFunc = Callable[[Request], str]


def client_ip_key(request: Request) -> str:
    """读取受 Uvicorn proxy-headers 边界处理后的客户端地址"""
    return request.client.host if request.client else "unknown"


class RateLimiter:
    """基于 limits 异步滑动窗口的限流底座"""

    def __init__(
        self,
        storage: Storage,
        *,
        enabled: bool = True,
        fail_open: bool = True,
        owns_pool: bool = True,
    ) -> None:
        self.storage = storage
        self.strategy = MovingWindowRateLimiter(storage)
        self.enabled = enabled
        self.fail_open = fail_open
        self._owns_pool = owns_pool

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        connection_pool: aioredis.ConnectionPool | None = None,
    ) -> "RateLimiter":
        prefix = settings.redis_key_prefix.strip(":")
        key_prefix = f"{prefix}:ratelimit" if prefix else "ratelimit"
        options: dict[str, Any] = {}
        if connection_pool is not None:
            options["connection_pool"] = connection_pool
        storage = RedisStorage(
            settings.redis_url,
            implementation="redispy",
            key_prefix=key_prefix,
            **options,
        )
        return cls(
            storage,
            enabled=settings.rate_limit_enabled,
            fail_open=settings.rate_limit_fail_open,
            owns_pool=connection_pool is None,
        )

    async def hit(self, rule: RateLimitItem, *identifiers: str) -> bool:
        if not self.enabled:
            return True
        try:
            return await self.strategy.hit(rule, *identifiers)
        except Exception as exc:
            logger.warning("限流存储访问失败", error=str(exc), fail_open=self.fail_open)
            if self.fail_open:
                return True
            raise BusinessException(CommonApiCode.SERVICE_UNAVAILABLE) from exc

    async def close(self) -> None:
        if not self._owns_pool:
            return
        bridge = getattr(self.storage, "bridge", None)
        if bridge is not None and hasattr(bridge, "get_connection"):
            conn = bridge.get_connection()
            if hasattr(conn, "aclose"):
                await conn.aclose()


def rate_limit(
    limit: str,
    *,
    scope: str,
    key_func: KeyFunc = client_ip_key,
) -> Callable[[Request], Awaitable[None]]:
    """构造 FastAPI 路由级限流依赖, 如 Depends(rate_limit('10/minute', scope='oauth'))"""
    rule = parse(limit)

    async def _enforce(request: Request) -> None:
        limiter: RateLimiter = request.app.state.rate_limiter
        allowed = await limiter.hit(rule, scope, key_func(request))
        if not allowed:
            raise BusinessException(CommonApiCode.TOO_MANY_REQUESTS)

    return _enforce
