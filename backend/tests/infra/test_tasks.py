import pytest
import taskiq_fastapi
from fastapi import Depends, FastAPI
from taskiq import InMemoryBroker
from taskiq.schedule_sources import LabelScheduleSource
from taskiq_redis import RedisAsyncResultBackend, RedisStreamBroker

from yumeiro.core.config import Settings
from yumeiro.infra.tasks import create_broker, scheduler


def test_create_broker_and_scheduler_configuration() -> None:
    settings = Settings.model_validate(
        {
            "redis_url": "redis://127.0.0.1:6379/2",
            "redis_key_prefix": "yumeiro",
            "taskiq_queue_name": "yumeiro:taskiq",
            "taskiq_result_ttl_seconds": 1800,
        }
    )
    built = create_broker(settings)
    assert isinstance(built, RedisStreamBroker)
    assert built.queue_name == "yumeiro:taskiq"
    assert built.consumer_group_name == "yumeiro:taskiq:workers"
    assert built.maxlen == 10_000
    assert built.approximate is True
    assert isinstance(built.result_backend, RedisAsyncResultBackend)
    assert any(isinstance(src, LabelScheduleSource) for src in scheduler.sources)


@pytest.mark.asyncio
async def test_taskiq_fastapi_dependency_injection_in_memory() -> None:
    test_app = FastAPI()
    test_broker = InMemoryBroker()
    taskiq_fastapi.init(test_broker, test_app)

    def _provide_prefix() -> str:
        return "yumeiro"

    @test_broker.task
    async def _format_label(name: str, prefix: str = Depends(_provide_prefix)) -> str:
        return f"{prefix}:{name}"

    await test_broker.startup()
    try:
        task = await _format_label.kiq("job-1")
        result = await task.wait_result()
        assert result.is_err is False
        assert result.return_value == "yumeiro:job-1"
    finally:
        await test_broker.shutdown()
