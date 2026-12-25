import taskiq_fastapi
from taskiq import AsyncBroker, TaskiqScheduler
from taskiq.schedule_sources import LabelScheduleSource
from taskiq_redis import RedisAsyncResultBackend, RedisStreamBroker

from yumeiro.core.config import Settings, get_settings


def create_broker(settings: Settings) -> AsyncBroker:
    """基于 Redis Stream 与带 TTL 的结果后端构造 Taskiq Broker"""
    prefix = settings.redis_key_prefix.strip(":")
    result_prefix = f"{prefix}:taskiq:result" if prefix else "taskiq:result"

    result_backend = RedisAsyncResultBackend(
        redis_url=settings.redis_url,
        result_ex_time=settings.taskiq_result_ttl_seconds,
        prefix_str=result_prefix,
    )
    return RedisStreamBroker(
        url=settings.redis_url,
        queue_name=settings.taskiq_queue_name,
        consumer_group_name=f"{settings.taskiq_queue_name}:workers",
        maxlen=settings.taskiq_stream_maxlen,
        approximate=True,
    ).with_result_backend(result_backend)


broker: AsyncBroker = create_broker(get_settings())
taskiq_fastapi.init(broker, "yumeiro.app:create_app")

scheduler = TaskiqScheduler(
    broker=broker,
    sources=[LabelScheduleSource(broker)],
)
