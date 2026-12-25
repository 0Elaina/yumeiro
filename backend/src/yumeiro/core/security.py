from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import jwt
import uuid_utils.compat as uuid
from fastapi import Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError

from yumeiro.common.auth import (
    AuthPrincipal,
    IssuedToken,
    IssuedTokenPair,
    TokenType,
    UserRole,
)
from yumeiro.common.codes import CommonApiCode
from yumeiro.common.exceptions import BusinessException
from yumeiro.core.config import Settings

JWT_ALGORITHM = "HS256"
REQUIRED_JWT_CLAIMS = ["sub", "sid", "role", "jti", "type", "exp", "iat", "iss"]

bearer_scheme = HTTPBearer(auto_error=False)


class JwtManager:
    """无状态双 JWT 签发与验签原语 (HS256 + UUIDv7 jti)"""

    def __init__(
        self,
        *,
        secret_key: str,
        issuer: str,
        access_expire_minutes: int,
        refresh_expire_days: int,
    ) -> None:
        self._secret_key = secret_key
        self._issuer = issuer
        self.access_ttl = timedelta(minutes=access_expire_minutes)
        self.refresh_ttl = timedelta(days=refresh_expire_days)

    @classmethod
    def from_settings(cls, settings: Settings) -> JwtManager:
        return cls(
            secret_key=settings.resolved_jwt_secret,
            issuer=settings.jwt_issuer,
            access_expire_minutes=settings.jwt_access_expire_minutes,
            refresh_expire_days=settings.jwt_refresh_expire_days,
        )

    def _issue(
        self,
        *,
        user_id: UUID,
        role: UserRole,
        session_id: UUID,
        token_type: TokenType,
        ttl: timedelta,
    ) -> IssuedToken:
        now = datetime.now(tz=UTC)
        expires_at = now + ttl
        jti = uuid.uuid7()
        payload = {
            "sub": str(user_id),
            "sid": str(session_id),
            "role": role.value,
            "jti": str(jti),
            "type": token_type.value,
            "iss": self._issuer,
            "iat": now,
            "exp": expires_at,
        }
        encoded = jwt.encode(payload, self._secret_key, algorithm=JWT_ALGORITHM)
        return IssuedToken(
            token=encoded,
            jti=jti,
            expires_at=expires_at,
            expires_in=int(ttl.total_seconds()),
        )

    def issue_access_token(
        self,
        *,
        user_id: UUID,
        role: UserRole,
        session_id: UUID,
    ) -> IssuedToken:
        return self._issue(
            user_id=user_id,
            role=role,
            session_id=session_id,
            token_type=TokenType.ACCESS,
            ttl=self.access_ttl,
        )

    def issue_refresh_token(
        self,
        *,
        user_id: UUID,
        role: UserRole,
        session_id: UUID,
    ) -> IssuedToken:
        return self._issue(
            user_id=user_id,
            role=role,
            session_id=session_id,
            token_type=TokenType.REFRESH,
            ttl=self.refresh_ttl,
        )

    def issue_token_pair(
        self,
        *,
        user_id: UUID,
        role: UserRole,
        session_id: UUID,
    ) -> IssuedTokenPair:
        return IssuedTokenPair(
            access=self.issue_access_token(user_id=user_id, role=role, session_id=session_id),
            refresh=self.issue_refresh_token(user_id=user_id, role=role, session_id=session_id),
        )

    def decode_token(self, token: str, *, expected_type: TokenType) -> AuthPrincipal:
        try:
            payload = jwt.decode(
                token,
                self._secret_key,
                algorithms=[JWT_ALGORITHM],
                issuer=self._issuer,
                options={"require": REQUIRED_JWT_CLAIMS},
            )
            if payload.get("type") != expected_type.value:
                raise BusinessException(CommonApiCode.UNAUTHORIZED)
            return AuthPrincipal(
                user_id=UUID(str(payload["sub"])),
                role=UserRole(str(payload["role"])),
                session_id=UUID(str(payload["sid"])),
                jti=UUID(str(payload["jti"])),
            )
        except BusinessException:
            raise
        except (InvalidTokenError, ValueError, KeyError) as exc:
            raise BusinessException(CommonApiCode.UNAUTHORIZED) from exc


def set_refresh_cookie(response: Response, issued: IssuedToken, settings: Settings) -> None:
    """将刷新令牌写入 HttpOnly Cookie"""
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=issued.token,
        max_age=issued.expires_in,
        path=settings.refresh_cookie_path,
        domain=settings.refresh_cookie_domain,
        secure=settings.should_use_secure_cookie,
        httponly=True,
        samesite="lax",
    )


def clear_refresh_cookie(response: Response, settings: Settings) -> None:
    """清除刷新令牌 Cookie"""
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=settings.refresh_cookie_path,
        domain=settings.refresh_cookie_domain,
        secure=settings.should_use_secure_cookie,
        httponly=True,
        samesite="lax",
    )


def get_jwt_manager(request: Request) -> JwtManager:
    return request.app.state.jwt_manager


JwtManagerDep = Annotated[JwtManager, Depends(get_jwt_manager)]


def get_optional_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    jwt_manager: JwtManagerDep,
) -> AuthPrincipal | None:
    """解析可选 Bearer Access Token: 未携带 Authorization 头返回 None, 携带无效头立即抛 401"""
    if credentials is None:
        if "authorization" in request.headers:
            raise BusinessException(CommonApiCode.UNAUTHORIZED)
        return None
    return jwt_manager.decode_token(credentials.credentials, expected_type=TokenType.ACCESS)


OptionalPrincipal = Annotated[AuthPrincipal | None, Depends(get_optional_principal)]


def get_current_principal(principal: OptionalPrincipal) -> AuthPrincipal:
    """强制要求已认证主体, 未登录抛 401"""
    if principal is None:
        raise BusinessException(CommonApiCode.UNAUTHORIZED)
    return principal


CurrentPrincipal = Annotated[AuthPrincipal, Depends(get_current_principal)]


def require_roles(*roles: UserRole) -> Callable[[CurrentPrincipal], AuthPrincipal]:
    """构造角色鉴权依赖, 角色不匹配抛 403"""
    allowed = frozenset(roles)

    def _check_role(principal: CurrentPrincipal) -> AuthPrincipal:
        if principal.role not in allowed:
            raise BusinessException(CommonApiCode.FORBIDDEN)
        return principal

    return _check_role


AdminPrincipal = Annotated[AuthPrincipal, Depends(require_roles(UserRole.ADMIN))]
