from typing import Annotated

import redis.asyncio as aioredis
from fastapi import Depends, Request

from yumeiro.core.config import Settings

DEFAULT_REDIS_HEALTH_CHECK_INTERVAL = 30


class RedisManager:
    """Redis 异步连接池与统一键前缀管理"""

    def __init__(self, client: aioredis.Redis, *, key_prefix: str) -> None:
        self.client = client
        self.key_prefix = key_prefix.strip(":")

    @classmethod
    def from_settings(cls, settings: Settings) -> "RedisManager":
        client = aioredis.Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            max_connections=settings.redis_max_connections,
            health_check_interval=DEFAULT_REDIS_HEALTH_CHECK_INTERVAL,
        )
        return cls(client, key_prefix=settings.redis_key_prefix)

    def key(self, *parts: str) -> str:
        clean_parts = [part.strip(":") for part in parts if part.strip(":")]
        if not self.key_prefix:
            return ":".join(clean_parts)
        return ":".join([self.key_prefix, *clean_parts])

    async def ping(self) -> bool:
        return bool(await self.client.ping())

    async def close(self) -> None:
        await self.client.aclose()


def get_redis(request: Request) -> RedisManager:
    """获取应用托管的 Redis 客户端封装"""
    return request.app.state.redis


RedisDep = Annotated[RedisManager, Depends(get_redis)]
