import json
import logging

import pytest
import structlog

from yumeiro.core.config import AppEnv, Settings, get_settings
from yumeiro.core.logging import setup_logging


def test_settings_defaults_and_json_log_switch() -> None:
    dev = Settings.model_validate({})
    assert dev.app_env is AppEnv.DEVELOPMENT
    assert dev.is_development is True
    assert dev.should_log_json is False

    prod = Settings.model_validate(
        {
            "app_env": AppEnv.PRODUCTION,
            "jwt_secret_key": "prod-test-secret-key-at-least-32-bytes",
        }
    )
    assert prod.is_development is False
    assert prod.should_log_json is True

    dev_json = Settings.model_validate({"log_json": True})
    assert dev_json.should_log_json is True

    get_settings.cache_clear()
    assert get_settings() is get_settings()
    get_settings.cache_clear()


def test_structlog_unifies_stdlib_and_binds_request_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = Settings.model_validate(
        {
            "app_env": AppEnv.PRODUCTION,
            "log_level": "INFO",
            "jwt_secret_key": "prod-test-secret-key-at-least-32-bytes",
        }
    )
    setup_logging(settings)

    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id="req-12345")
    try:
        structlog.get_logger("yumeiro.test").info("结构化日志测试", user_id=1)
        logging.getLogger("uvicorn.error").warning("标准库日志统一接管")
    finally:
        structlog.contextvars.clear_contextvars()

    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(lines) == 2

    first = json.loads(lines[0])
    second = json.loads(lines[1])

    assert first["request_id"] == "req-12345"
    assert first["event"] == "结构化日志测试"
    assert first["user_id"] == 1
    assert first["level"] == "info"

    assert second["request_id"] == "req-12345"
    assert second["event"] == "标准库日志统一接管"
    assert second["logger"] == "uvicorn.error"
    assert second["level"] == "warning"
