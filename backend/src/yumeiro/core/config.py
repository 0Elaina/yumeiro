from enum import StrEnum
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_FALLBACK_JWT_SECRET = "dev-only-insecure-jwt-secret-change-me-32b"
MIN_JWT_SECRET_BYTES = 32


class AppEnv(StrEnum):
    """应用运行环境枚举"""

    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    """应用全局配置"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 基础运行配置
    app_name: str = "yumeiro"
    app_env: AppEnv = AppEnv.DEVELOPMENT
    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )

    # 日志配置
    log_level: LogLevel = "INFO"
    log_json: bool | None = None

    # PostgreSQL 数据库配置
    database_url: str = "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/yumeiro"
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    db_pool_timeout: int = Field(default=30, ge=1)
    db_pool_recycle: int = Field(default=1800, ge=60)
    db_echo: bool = False

    # Redis 与限流配置
    redis_url: str = "redis://127.0.0.1:6379/2"
    redis_key_prefix: str = "yumeiro"
    redis_max_connections: int = Field(default=20, ge=1)
    rate_limit_enabled: bool = True
    rate_limit_fail_open: bool = True

    # RustFS / S3 对象存储配置
    s3_endpoint_url: str = "http://127.0.0.1:9000"
    s3_public_endpoint_url: str = "http://127.0.0.1:9000"
    s3_access_key: str = "rustfsadmin"
    s3_secret_key: str = "change_me"
    s3_region: str = "us-east-1"
    s3_public_bucket: str = "yumeiro-public"
    s3_private_bucket: str = "yumeiro-private"
    s3_public_base_url: str = "http://127.0.0.1:9000/yumeiro-public"
    s3_tmp_prefix: str = "tmp/"
    s3_tmp_expire_days: int = Field(default=1, ge=1)
    s3_presign_put_expire_seconds: int = Field(default=600, ge=60, le=3600)
    s3_presign_get_expire_seconds: int = Field(default=300, ge=30, le=3600)

    # Taskiq 异步任务与定时调度配置
    taskiq_queue_name: str = "yumeiro:taskiq"
    taskiq_result_ttl_seconds: int = Field(default=3600, ge=60)
    taskiq_stream_maxlen: int = Field(default=10_000, ge=100)

    # 外部 HTTP 客户端与就绪探测配置
    http_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    http_read_timeout_seconds: float = Field(default=15.0, gt=0)
    http_max_connections: int = Field(default=50, ge=1)
    health_check_timeout_seconds: float = Field(default=2.0, gt=0)

    # JWT 与 Refresh Cookie 配置
    jwt_secret_key: SecretStr | None = None
    jwt_issuer: str = "yumeiro"
    jwt_access_expire_minutes: int = Field(default=15, ge=1)
    jwt_refresh_expire_days: int = Field(default=14, ge=1)
    refresh_cookie_name: str = "yumeiro_refresh_token"
    refresh_cookie_domain: str | None = None
    refresh_cookie_path: str = "/api/v1/auth"
    refresh_cookie_secure: bool | None = None

    @model_validator(mode="after")
    def _validate_security_and_storage(self) -> Self:
        public_bucket = self.s3_public_bucket.strip()
        private_bucket = self.s3_private_bucket.strip()
        if not public_bucket or not private_bucket:
            raise ValueError("S3_PUBLIC_BUCKET 与 S3_PRIVATE_BUCKET 不能为空")
        if public_bucket == private_bucket:
            raise ValueError("S3_PUBLIC_BUCKET 与 S3_PRIVATE_BUCKET 不能同名")
        self.s3_public_bucket = public_bucket
        self.s3_private_bucket = private_bucket

        raw_secret = self.jwt_secret_key.get_secret_value() if self.jwt_secret_key else ""
        if not raw_secret:
            if not self.is_development:
                raise ValueError("非开发环境必须显式配置 JWT_SECRET_KEY")
            self.jwt_secret_key = SecretStr(DEV_FALLBACK_JWT_SECRET)
            return self

        if len(raw_secret.encode("utf-8")) < MIN_JWT_SECRET_BYTES:
            raise ValueError(f"JWT_SECRET_KEY 长度不得少于 {MIN_JWT_SECRET_BYTES} 字节")
        if not self.is_development and raw_secret == DEV_FALLBACK_JWT_SECRET:
            raise ValueError("非开发环境禁止使用默认 JWT_SECRET_KEY")
        return self

    @property
    def is_development(self) -> bool:
        return self.app_env is AppEnv.DEVELOPMENT

    @property
    def should_log_json(self) -> bool:
        if self.log_json is not None:
            return self.log_json
        return not self.is_development

    @property
    def should_use_secure_cookie(self) -> bool:
        if self.refresh_cookie_secure is not None:
            return self.refresh_cookie_secure
        return not self.is_development

    @property
    def resolved_jwt_secret(self) -> str:
        assert self.jwt_secret_key is not None
        return self.jwt_secret_key.get_secret_value()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取缓存后的全局配置实例"""
    return Settings()
