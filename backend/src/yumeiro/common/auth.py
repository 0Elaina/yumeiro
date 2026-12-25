from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class UserRole(StrEnum):
    """用户角色枚举"""

    ADMIN = "admin"
    USER = "user"


class TokenType(StrEnum):
    """JWT 令牌类型"""

    ACCESS = "access"
    REFRESH = "refresh"


@dataclass(frozen=True, slots=True)
class AuthPrincipal:
    """跨模块传递的已认证主体信息 (与数据库实体解耦)"""

    user_id: UUID
    role: UserRole
    session_id: UUID
    jti: UUID


@dataclass(frozen=True, slots=True)
class IssuedToken:
    """单枚已签发令牌及其元数据"""

    token: str
    jti: UUID
    expires_at: datetime
    expires_in: int


@dataclass(frozen=True, slots=True)
class IssuedTokenPair:
    """双 JWT 签发结果 (refresh.jti 供 auth_sessions 持久化, 不存令牌明文)"""

    access: IssuedToken
    refresh: IssuedToken
