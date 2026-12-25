from typing import Annotated

import httpx
from fastapi import Depends, Request

from yumeiro.core.config import Settings


def create_http_client(settings: Settings) -> httpx.AsyncClient:
    """构造应用级共享异步 HTTP 客户端连接池"""
    timeout = httpx.Timeout(
        connect=settings.http_connect_timeout_seconds,
        read=settings.http_read_timeout_seconds,
        write=settings.http_read_timeout_seconds,
        pool=settings.http_connect_timeout_seconds,
    )
    limits = httpx.Limits(
        max_connections=settings.http_max_connections,
        max_keepalive_connections=max(1, settings.http_max_connections // 2),
    )
    return httpx.AsyncClient(timeout=timeout, limits=limits)


def get_http_client(request: Request) -> httpx.AsyncClient:
    """获取应用托管的共享异步 HTTP 客户端"""
    return request.app.state.http_client


HttpClientDep = Annotated[httpx.AsyncClient, Depends(get_http_client)]
