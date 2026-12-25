import argparse
import asyncio
import json
from collections.abc import Sequence
from pathlib import Path

import structlog

from yumeiro.app import create_app
from yumeiro.core.config import get_settings
from yumeiro.core.logging import setup_logging
from yumeiro.infra.storage import StorageClient

logger = structlog.get_logger(__name__)


async def _init_storage() -> None:
    settings = get_settings()
    setup_logging(settings)
    storage = StorageClient.from_settings(settings)
    try:
        await storage.ensure_buckets()
        logger.info(
            "对象存储双桶初始化完成",
            public_bucket=storage.public_bucket,
            private_bucket=storage.private_bucket,
        )
    finally:
        storage.close()


def _export_openapi(output: Path | None) -> None:
    app = create_app(get_settings(), task_broker=None)
    content = json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n"
    if output is None:
        print(content, end="")
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content, encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="yumeiro", description="yumeiro 后端运维命令")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("init-storage", help="幂等初始化 RustFS 公开/私有双桶、策略与生命周期")

    openapi_parser = subparsers.add_parser("export-openapi", help="离线导出 OpenAPI 3.1 契约 JSON")
    openapi_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="输出文件路径 (不指定则打印至标准输出)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "init-storage":
        asyncio.run(_init_storage())
    elif args.command == "export-openapi":
        _export_openapi(args.output)


if __name__ == "__main__":
    main()
