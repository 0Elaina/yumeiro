from http import HTTPStatus
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import Depends
from limits.aio.storage import MemoryStorage

from yumeiro.app import create_app
from yumeiro.common.codes import CommonApiCode
from yumeiro.common.responses import ApiResponse
from yumeiro.core.config import AppEnv, Settings
from yumeiro.infra.rate_limit import RateLimiter, rate_limit
from yumeiro.infra.redis import RedisManager


def test_redis_key_prefix_formatting() -> None:
    mgr = RedisManager(client=None, key_prefix="yumeiro")  # type: ignore[arg-type]
    assert mgr.key("oauth", "state", "abc") == "yumeiro:oauth:state:abc"
    assert mgr.key(":session:", "123") == "yumeiro:session:123"


def test_rate_limit_invalid_rule_fails_fast() -> None:
    with pytest.raises(ValueError):
        rate_limit("invalid-rule", scope="demo")


@pytest.mark.asyncio
async def test_rate_limit_enforces_window_with_memory_storage() -> None:
    settings = Settings.model_validate({"app_env": AppEnv.DEVELOPMENT, "log_level": "WARNING"})
    app = create_app(settings)
    app.state.rate_limiter = RateLimiter(MemoryStorage(), enabled=True, fail_open=True)

    @app.get("/_test/limited", dependencies=[Depends(rate_limit("2/minute", scope="demo"))])
    async def _limited() -> ApiResponse[str]:
        return ApiResponse.success("ok")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/_test/limited")).status_code == HTTPStatus.OK
        assert (await client.get("/_test/limited")).status_code == HTTPStatus.OK
        blocked = await client.get("/_test/limited")
        assert blocked.status_code == HTTPStatus.TOO_MANY_REQUESTS
        assert blocked.json()["code"] == CommonApiCode.TOO_MANY_REQUESTS.code


class _BrokenStorage(MemoryStorage):
    async def acquire_entry(self, *args: Any, **kwargs: Any) -> bool:
        raise ConnectionError("redis down")


@pytest.mark.asyncio
async def test_rate_limit_fail_open_and_fail_closed() -> None:
    settings = Settings.model_validate({"app_env": AppEnv.DEVELOPMENT, "log_level": "WARNING"})
    app = create_app(settings)

    @app.get("/_test/broken", dependencies=[Depends(rate_limit("1/minute", scope="broken"))])
    async def _broken() -> ApiResponse[str]:
        return ApiResponse.success("ok")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        app.state.rate_limiter = RateLimiter(_BrokenStorage(), enabled=True, fail_open=True)
        ok_resp = await client.get("/_test/broken")
        assert ok_resp.status_code == HTTPStatus.OK

        app.state.rate_limiter = RateLimiter(_BrokenStorage(), enabled=True, fail_open=False)
        err_resp = await client.get("/_test/broken")
        assert err_resp.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        assert err_resp.json()["code"] == CommonApiCode.SERVICE_UNAVAILABLE.code


@pytest.mark.asyncio
async def test_rate_limiter_close_respects_pool_ownership() -> None:
    closed: list[str] = []

    class _FakeConn:
        async def aclose(self) -> None:
            closed.append("closed")

    class _BridgedMemoryStorage(MemoryStorage):
        bridge = SimpleNamespace(get_connection=lambda: _FakeConn())

    fake_storage = _BridgedMemoryStorage()

    borrowed = RateLimiter(fake_storage, owns_pool=False)
    await borrowed.close()
    assert closed == []

    owned = RateLimiter(fake_storage, owns_pool=True)
    await owned.close()
    assert closed == ["closed"]
