import json
from http import HTTPStatus

import httpx
import pytest
from pydantic import BaseModel, Field
from starlette.types import ASGIApp

from yumeiro.app import create_app, wrap_asgi
from yumeiro.common.codes import ApiCode, CommonApiCode
from yumeiro.common.exceptions import BusinessException
from yumeiro.common.responses import ApiResponse
from yumeiro.core.config import AppEnv, Settings
from yumeiro.core.middleware import REQUEST_ID_HEADER


class _DemoPayload(BaseModel):
    slug: str = Field(min_length=3)


class _DemoApiCode:
    POST_LOCKED = ApiCode(HTTPStatus.CONFLICT, "POST_LOCKED", "文章已锁定")


def _build_test_app(env: AppEnv = AppEnv.DEVELOPMENT) -> ASGIApp:
    settings = Settings.model_validate(
        {
            "app_env": env,
            "log_level": "WARNING",
            "jwt_secret_key": "prod-test-secret-key-at-least-32-bytes",
        }
    )
    app = create_app(settings, task_broker=None)

    @app.get("/_test/business-error")
    async def _raise_business() -> ApiResponse[None]:
        raise BusinessException(_DemoApiCode.POST_LOCKED, "自定义锁定提示")

    @app.post("/_test/validate")
    async def _validate(body: _DemoPayload) -> ApiResponse[_DemoPayload]:
        return ApiResponse.success(body)

    @app.get("/_test/crash")
    async def _crash() -> ApiResponse[None]:
        raise RuntimeError("sensitive internal detail")

    return wrap_asgi(app, settings)


@pytest.mark.asyncio
async def test_health_and_request_id_handling() -> None:
    app = _build_test_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health")
        assert resp.status_code == HTTPStatus.OK
        assert resp.json() == {"code": "SUCCESS", "message": "响应成功", "data": {"status": "ok"}}
        assert "errors" not in resp.json()
        assert len(resp.headers[REQUEST_ID_HEADER]) == 32

        upstream = await client.get("/health", headers={REQUEST_ID_HEADER: "caddy-req-001"})
        assert upstream.headers[REQUEST_ID_HEADER] == "caddy-req-001"

        invalid = await client.get("/health", headers={REQUEST_ID_HEADER: "bad id with spaces"})
        assert invalid.headers[REQUEST_ID_HEADER] != "bad id with spaces"
        assert len(invalid.headers[REQUEST_ID_HEADER]) == 32


@pytest.mark.asyncio
async def test_exception_handlers_unified_api_response() -> None:
    app = _build_test_app()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        biz = await client.get("/_test/business-error")
        assert biz.status_code == HTTPStatus.CONFLICT
        assert biz.json() == {"code": "POST_LOCKED", "message": "自定义锁定提示", "data": None}

        val = await client.post("/_test/validate", json={"slug": "a"})
        assert val.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
        val_body = val.json()
        assert val_body["code"] == CommonApiCode.VALIDATION_ERROR.code
        assert val_body["data"] is None
        assert val_body["errors"][0]["field"] == "slug"

        not_found = await client.get("/_test/missing")
        assert not_found.status_code == HTTPStatus.NOT_FOUND
        assert not_found.json()["code"] == CommonApiCode.NOT_FOUND.code

        method_not_allowed = await client.post("/health")
        assert method_not_allowed.status_code == HTTPStatus.METHOD_NOT_ALLOWED
        assert method_not_allowed.json()["code"] == CommonApiCode.METHOD_NOT_ALLOWED.code

        crash = await client.get("/_test/crash", headers={REQUEST_ID_HEADER: "crash-trace-01"})
        assert crash.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
        assert crash.headers[REQUEST_ID_HEADER] == "crash-trace-01"
        assert crash.json() == {
            "code": CommonApiCode.INTERNAL_ERROR.code,
            "message": CommonApiCode.INTERNAL_ERROR.message,
            "data": None,
        }


@pytest.mark.asyncio
async def test_cors_500_and_preflight_preserve_request_id_and_access_log(
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = Settings.model_validate(
        {
            "app_env": AppEnv.PRODUCTION,
            "log_level": "INFO",
            "log_json": True,
            "jwt_secret_key": "prod-test-secret-key-at-least-32-bytes",
            "cors_allowed_origins": ["https://admin.example.com"],
        }
    )
    app = create_app(settings, task_broker=None)

    @app.get("/_test/crash-cors")
    async def _crash() -> ApiResponse[None]:
        raise RuntimeError("boom")

    asgi_app = wrap_asgi(app, settings)
    transport = httpx.ASGITransport(app=asgi_app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 跨域未捕获 500 响应携带 CORS 头与 X-Request-Id
        crash = await client.get(
            "/_test/crash-cors",
            headers={
                "Origin": "https://admin.example.com",
                REQUEST_ID_HEADER: "cors-500-trace",
            },
        )
        assert crash.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
        assert crash.headers["access-control-allow-origin"] == "https://admin.example.com"
        assert crash.headers["access-control-allow-credentials"] == "true"
        assert REQUEST_ID_HEADER in crash.headers["access-control-expose-headers"]
        assert crash.headers[REQUEST_ID_HEADER] == "cors-500-trace"
        assert crash.json()["code"] == CommonApiCode.INTERNAL_ERROR.code

        # 跨域预检 OPTIONS (合法来源 200 与非法来源 400) 均携带 X-Request-Id 与访问日志
        ok_preflight = await client.options(
            "/_test/crash-cors",
            headers={
                "Origin": "https://admin.example.com",
                "Access-Control-Request-Method": "GET",
                REQUEST_ID_HEADER: "preflight-ok-01",
            },
        )
        assert ok_preflight.status_code == HTTPStatus.OK
        assert ok_preflight.headers[REQUEST_ID_HEADER] == "preflight-ok-01"

        bad_preflight = await client.options(
            "/_test/crash-cors",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "GET",
                REQUEST_ID_HEADER: "preflight-bad-01",
            },
        )
        assert bad_preflight.status_code == HTTPStatus.BAD_REQUEST
        assert bad_preflight.headers[REQUEST_ID_HEADER] == "preflight-bad-01"

    access_logs = [
        json.loads(line)
        for line in capsys.readouterr().out.splitlines()
        if line.strip() and json.loads(line).get("event") == "http_request"
    ]
    by_req = {item["request_id"]: item for item in access_logs}
    assert by_req["cors-500-trace"]["status_code"] == HTTPStatus.INTERNAL_SERVER_ERROR
    assert by_req["preflight-ok-01"]["method"] == "OPTIONS"
    assert by_req["preflight-ok-01"]["status_code"] == HTTPStatus.OK
    assert by_req["preflight-bad-01"]["method"] == "OPTIONS"
    assert by_req["preflight-bad-01"]["status_code"] == HTTPStatus.BAD_REQUEST


@pytest.mark.asyncio
async def test_docs_disabled_in_production() -> None:
    dev_app = _build_test_app(AppEnv.DEVELOPMENT)
    prod_app = _build_test_app(AppEnv.PRODUCTION)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=dev_app), base_url="http://test"
    ) as dev_client:
        assert (await dev_client.get("/openapi.json")).status_code == HTTPStatus.OK

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=prod_app), base_url="http://test"
    ) as prod_client:
        assert (await prod_client.get("/openapi.json")).status_code == HTTPStatus.NOT_FOUND
        assert (await prod_client.get("/docs")).status_code == HTTPStatus.NOT_FOUND
