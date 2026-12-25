from collections.abc import Iterator

import pytest

from yumeiro.core.config import Settings, get_settings


@pytest.fixture(autouse=True)
def _isolate_local_env_file(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """隔离本地 .env 文件, 防止开发环境变量污染单测结果"""
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
