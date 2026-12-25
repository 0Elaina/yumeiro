import json
from pathlib import Path
from typing import Any

import pytest

from yumeiro import cli


def test_cli_init_storage_invokes_ensure_buckets_and_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class _FakeStorage:
        public_bucket = "yumeiro-public"
        private_bucket = "yumeiro-private"

        async def ensure_buckets(self) -> None:
            events.append("ensure_buckets")

        def close(self) -> None:
            events.append("close")

    monkeypatch.setattr(cli.StorageClient, "from_settings", staticmethod(lambda _s: _FakeStorage()))

    cli.main(["init-storage"])
    assert events == ["ensure_buckets", "close"]


def test_cli_export_openapi_writes_valid_schema(tmp_path: Path) -> None:
    output = tmp_path / "openapi.json"
    cli.main(["export-openapi", "--output", str(output)])

    schema = json.loads(output.read_text(encoding="utf-8"))
    assert schema["info"]["title"] == "yumeiro"
    assert "/health" in schema["paths"]

    health_ref = schema["paths"]["/health"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["$ref"]
    schema_name = health_ref.rsplit("/", 1)[-1]
    health_schema = schema["components"]["schemas"][schema_name]
    assert "properties" in health_schema
    assert {"code", "message", "data"} <= set(health_schema["properties"].keys())
    assert set(health_schema["required"]) == {"code", "message", "data"}
    data_schema = health_schema["properties"]["data"]
    assert any(
        branch.get("type") == "object"
        and branch.get("additionalProperties", {}).get("type") == "string"
        for branch in data_schema.get("anyOf", [])
    )


def test_cli_requires_subcommand(capsys: Any) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.main([])
    assert exc_info.value.code == 2
    assert "init-storage" in capsys.readouterr().err
