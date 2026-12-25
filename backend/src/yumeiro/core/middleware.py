import re
import time

import structlog
import uuid_utils.compat as uuid
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-Id"
MAX_REQUEST_ID_LENGTH = 64
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")
QUIET_ACCESS_LOG_PATHS = frozenset({"/health", "/health/ready"})

access_logger = structlog.get_logger("yumeiro.access")


def _resolve_request_id(headers: Headers) -> str:
    incoming = headers.get(REQUEST_ID_HEADER)
    if (
        incoming
        and len(incoming) <= MAX_REQUEST_ID_LENGTH
        and REQUEST_ID_PATTERN.fullmatch(incoming)
    ):
        return incoming
    return uuid.uuid7().hex


class RequestIdMiddleware:
    """纯 ASGI 请求追踪中间件: 维护 X-Request-Id 并注入 structlog 上下文"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _resolve_request_id(Headers(scope=scope))
        scope.setdefault("state", {})["request_id"] = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            structlog.contextvars.clear_contextvars()


class AccessLogMiddleware:
    """纯 ASGI 结构化访问日志中间件: 替代纯文本 uvicorn.access"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status_code = 500

        async def send_with_status(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_with_status)
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            path = scope.get("path", "")
            method = scope.get("method", "")
            client = scope.get("client")
            client_ip = client[0] if client else "unknown"

            if path in QUIET_ACCESS_LOG_PATHS and status_code < 400:
                log_fn = access_logger.debug
            elif status_code >= 500:
                log_fn = access_logger.error
            elif status_code >= 400:
                log_fn = access_logger.warning
            else:
                log_fn = access_logger.info

            log_fn(
                "http_request",
                method=method,
                path=path,
                status_code=status_code,
                duration_ms=duration_ms,
                client_ip=client_ip,
            )
