import json
from http import HTTPStatus
from types import SimpleNamespace

import httpx
import pytest

from yumeiro.app import create_app, wrap_asgi
from yumeiro.common.codes import CommonApiCode
from yumeiro.common.responses import ApiResponse
from yumeiro.core.config import AppEnv, Settings
from yumeiro.core.middleware import REQUEST_ID_HEADER
from yumeiro.infra.http import create_http_client


@pytest.mark.asyncio
async def test_access_log_outputs_structured_fields_and_suppresses_health_info(
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = Settings.model_validate(
        {
            "app_env": AppEnv.PRODUCTION,
            "log_level": "INFO",
            "log_json": True,
            "jwt_secret_key": "prod-test-secret-key-at-least-32-bytes",
        }
    )
    app = create_app(settings, task_broker=None)

    @app.get("/_test/ping")
    async def _ping() -> ApiResponse[str]:
        return ApiResponse.success("pong")

    asgi_app = wrap_asgi(app, settings)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=asgi_app), base_url="http://test"
    ) as client:
        assert (await client.get("/health")).status_code == HTTPStatus.OK
        resp = await client.get("/_test/ping", headers={REQUEST_ID_HEADER: "trace-access-01"})
        assert resp.status_code == HTTPStatus.OK

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]
    access_events = [item for item in lines if item.get("event") == "http_request"]
    assert len(access_events) == 1
    record = access_events[0]
    assert record["request_id"] == "trace-access-01"
    assert record["method"] == "GET"
    assert record["path"] == "/_test/ping"
    assert record["status_code"] == HTTPStatus.OK
    assert isinstance(record["duration_ms"], float)


@pytest.mark.asyncio
async def test_readiness_probe_ok_and_degraded() -> None:
    settings = Settings.model_validate({"app_env": AppEnv.DEVELOPMENT, "log_level": "WARNING"})
    app = create_app(settings, task_broker=None)

    async def _ok() -> bool:
        return True

    async def _fail() -> bool:
        raise ConnectionError("down")

    app.state.db = SimpleNamespace(ping=_ok)
    app.state.redis = SimpleNamespace(ping=_ok)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        ready = await client.get("/health/ready")
        assert ready.status_code == HTTPStatus.OK
        assert ready.json()["data"] == {
            "status": "ready",
            "checks": {"database": "ok", "redis": "ok"},
        }

        app.state.redis = SimpleNamespace(ping=_fail)
        degraded = await client.get("/health/ready")
        assert degraded.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        assert degraded.json()["code"] == CommonApiCode.SERVICE_UNAVAILABLE.code
        assert degraded.json()["data"] == {
            "status": "degraded",
            "checks": {"database": "ok", "redis": "error"},
        }


@pytest.mark.asyncio
async def test_shared_http_client_factory_and_close() -> None:
    settings = Settings.model_validate(
        {
            "http_connect_timeout_seconds": 3.0,
            "http_read_timeout_seconds": 10.0,
            "http_max_connections": 20,
        }
    )
    client = create_http_client(settings)
    assert client.timeout.connect == 3.0
    assert client.timeout.read == 10.0
    await client.aclose()
    assert client.is_closed is True
