from http import HTTPStatus

import httpx
import pytest
import uuid_utils.compat as uuid
from fastapi import Response
from pydantic import ValidationError

from yumeiro.app import create_app
from yumeiro.common.auth import AuthPrincipal, TokenType, UserRole
from yumeiro.common.codes import CommonApiCode
from yumeiro.common.responses import ApiResponse
from yumeiro.core.config import AppEnv, Settings
from yumeiro.core.security import (
    AdminPrincipal,
    CurrentPrincipal,
    JwtManager,
    OptionalPrincipal,
    clear_refresh_cookie,
    set_refresh_cookie,
)

TEST_SECRET = "unit-test-jwt-secret-key-at-least-32-bytes"


def test_jwt_secret_validation_in_production_and_length_check() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"jwt_secret_key": "too-short"})

    with pytest.raises(ValidationError):
        Settings.model_validate({"app_env": AppEnv.PRODUCTION})

    with pytest.raises(ValidationError):
        Settings.model_validate({"app_env": AppEnv.PRODUCTION, "jwt_secret_key": ""})

    prod = Settings.model_validate({"app_env": AppEnv.PRODUCTION, "jwt_secret_key": TEST_SECRET})
    assert prod.should_use_secure_cookie is True


def test_jwt_issue_and_decode_enforces_token_type() -> None:
    mgr = JwtManager(
        secret_key=TEST_SECRET,
        issuer="yumeiro",
        access_expire_minutes=15,
        refresh_expire_days=14,
    )
    user_id = uuid.uuid7()
    session_id = uuid.uuid7()
    pair = mgr.issue_token_pair(user_id=user_id, role=UserRole.ADMIN, session_id=session_id)

    access_principal = mgr.decode_token(pair.access.token, expected_type=TokenType.ACCESS)
    assert access_principal == AuthPrincipal(
        user_id=user_id,
        role=UserRole.ADMIN,
        session_id=session_id,
        jti=pair.access.jti,
    )

    refresh_principal = mgr.decode_token(pair.refresh.token, expected_type=TokenType.REFRESH)
    assert refresh_principal.jti == pair.refresh.jti

    # 禁止拿 Refresh Token 冒充 Access Token
    with pytest.raises(Exception) as exc_info:
        mgr.decode_token(pair.refresh.token, expected_type=TokenType.ACCESS)
    assert getattr(exc_info.value, "api_code", None) == CommonApiCode.UNAUTHORIZED


@pytest.mark.asyncio
async def test_principal_dependencies_roles_and_refresh_cookie() -> None:
    settings = Settings.model_validate(
        {
            "app_env": AppEnv.DEVELOPMENT,
            "log_level": "WARNING",
            "jwt_secret_key": TEST_SECRET,
        }
    )
    app = create_app(settings, task_broker=None)

    @app.get("/_test/optional")
    async def _optional(principal: OptionalPrincipal) -> ApiResponse[str | None]:
        return ApiResponse.success(principal.role.value if principal else None)

    @app.get("/_test/me")
    async def _me(principal: CurrentPrincipal) -> ApiResponse[str]:
        return ApiResponse.success(str(principal.user_id))

    @app.get("/_test/admin")
    async def _admin(principal: AdminPrincipal) -> ApiResponse[str]:
        return ApiResponse.success(principal.role.value)

    @app.post("/_test/cookie")
    async def _cookie(response: Response) -> ApiResponse[str]:
        issued = app.state.jwt_manager.issue_refresh_token(
            user_id=uuid.uuid7(),
            role=UserRole.ADMIN,
            session_id=uuid.uuid7(),
        )
        set_refresh_cookie(response, issued, settings)
        return ApiResponse.success("set")

    @app.delete("/_test/cookie")
    async def _clear(response: Response) -> ApiResponse[str]:
        clear_refresh_cookie(response, settings)
        return ApiResponse.success("cleared")

    jwt_mgr: JwtManager = app.state.jwt_manager
    admin_uid = uuid.uuid7()
    user_uid = uuid.uuid7()
    sid = uuid.uuid7()
    admin_token = jwt_mgr.issue_access_token(user_id=admin_uid, role=UserRole.ADMIN, session_id=sid)
    user_token = jwt_mgr.issue_access_token(user_id=user_uid, role=UserRole.USER, session_id=sid)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 游客访问可选鉴权接口返回 None, 携带任何无效/畸形 Authorization 头立即 401
        assert (await client.get("/_test/optional")).json()["data"] is None
        bad_opt = await client.get("/_test/optional", headers={"Authorization": "Bearer broken"})
        assert bad_opt.status_code == HTTPStatus.UNAUTHORIZED
        basic_opt = await client.get("/_test/optional", headers={"Authorization": "Basic dXNlcjpw"})
        assert basic_opt.status_code == HTTPStatus.UNAUTHORIZED
        empty_bearer = await client.get("/_test/optional", headers={"Authorization": "Bearer "})
        assert empty_bearer.status_code == HTTPStatus.UNAUTHORIZED

        # 必认证与角色校验
        assert (await client.get("/_test/me")).status_code == HTTPStatus.UNAUTHORIZED
        me_ok = await client.get(
            "/_test/me", headers={"Authorization": f"Bearer {admin_token.token}"}
        )
        assert me_ok.status_code == HTTPStatus.OK
        assert me_ok.json()["data"] == str(admin_uid)

        admin_ok = await client.get(
            "/_test/admin", headers={"Authorization": f"Bearer {admin_token.token}"}
        )
        assert admin_ok.status_code == HTTPStatus.OK

        user_forbidden = await client.get(
            "/_test/admin", headers={"Authorization": f"Bearer {user_token.token}"}
        )
        assert user_forbidden.status_code == HTTPStatus.FORBIDDEN
        assert user_forbidden.json()["code"] == CommonApiCode.FORBIDDEN.code

        # Refresh Cookie 写入属性校验
        set_resp = await client.post("/_test/cookie")
        set_cookie_hdr = set_resp.headers["set-cookie"]
        assert "yumeiro_refresh_token=" in set_cookie_hdr
        assert "HttpOnly" in set_cookie_hdr
        assert "SameSite=lax" in set_cookie_hdr
        assert "Path=/api/v1/auth" in set_cookie_hdr

        clear_resp = await client.delete("/_test/cookie")
        assert "Max-Age=0" in clear_resp.headers["set-cookie"]
