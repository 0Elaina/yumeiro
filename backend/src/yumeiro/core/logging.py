import logging
import sys

import structlog

from yumeiro.core.config import Settings

UNIFIED_LOGGERS = ("uvicorn", "uvicorn.error")
DISABLED_LOGGERS = ("uvicorn.access",)


def setup_logging(settings: Settings) -> None:
    """初始化结构化日志: 开发彩色控制台, 生产 JSON 输出至 stdout 交由容器驱动轮转"""
    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
    ]

    if settings.should_log_json:
        shared_processors.append(structlog.processors.format_exc_info)
        renderer: structlog.types.Processor = structlog.processors.JSONRenderer(ensure_ascii=False)
    else:
        renderer = structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers = [handler]
    root_logger.setLevel(settings.log_level)

    for logger_name in UNIFIED_LOGGERS:
        target = logging.getLogger(logger_name)
        target.handlers.clear()
        target.propagate = True

    for logger_name in DISABLED_LOGGERS:
        target = logging.getLogger(logger_name)
        target.handlers.clear()
        target.propagate = False
        target.disabled = True
