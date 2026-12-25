from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from botocore.exceptions import ClientError
from pydantic import ValidationError

from yumeiro.core.config import Settings
from yumeiro.infra.storage import (
    S3_DELETE_BATCH_LIMIT,
    TMP_LIFECYCLE_RULE_ID,
    StorageBatchDeleteError,
    StorageClient,
)


def test_settings_rejects_same_or_empty_buckets() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate(
            {"s3_public_bucket": "shared-bucket", "s3_private_bucket": "shared-bucket"}
        )

    with pytest.raises(ValidationError):
        Settings.model_validate({"s3_public_bucket": "   ", "s3_private_bucket": "priv"})


def test_presign_uses_public_endpoint_path_style_and_content_type() -> None:
    settings = Settings.model_validate(
        {
            "s3_endpoint_url": "http://rustfs:9000",
            "s3_public_endpoint_url": "https://s3.example.com",
            "s3_access_key": "test-key",
            "s3_secret_key": "test-secret",
            "s3_public_bucket": "yumeiro-public",
            "s3_private_bucket": "yumeiro-private",
            "s3_public_base_url": "https://assets.example.com/",
        }
    )
    storage = StorageClient.from_settings(settings)
    try:
        upload = storage.presign_put("tmp/demo.webp", content_type="image/webp")
        parsed_put = urlparse(upload.url)
        assert parsed_put.scheme == "https"
        assert parsed_put.netloc == "s3.example.com"
        assert parsed_put.path == "/yumeiro-private/tmp/demo.webp"
        assert upload.bucket == "yumeiro-private"
        assert upload.headers == {"Content-Type": "image/webp"}
        assert "content-type" in parse_qs(parsed_put.query)["X-Amz-SignedHeaders"][0]

        download_url = storage.presign_get("docs/note.pdf", download_filename="笔记.pdf")
        parsed_get = urlparse(download_url)
        assert parsed_get.netloc == "s3.example.com"
        assert parsed_get.path == "/yumeiro-private/docs/note.pdf"
        assert "response-content-disposition" in parse_qs(parsed_get.query)

        assert (
            storage.public_url("/posts/cover.webp") == "https://assets.example.com/posts/cover.webp"
        )
    finally:
        storage.close()


class _FakeS3Client:
    def __init__(self) -> None:
        self.deleted_batches: list[list[str]] = []
        self.fail_keys: set[str] = set()
        self.existing_rules: list[dict[str, Any]] = []
        self.saved_lifecycle: dict[str, Any] | None = None
        self.policies: dict[str, str] = {}

    def head_bucket(self, *, Bucket: str) -> None:
        return None

    def put_bucket_policy(self, *, Bucket: str, Policy: str) -> None:
        self.policies[Bucket] = Policy

    def get_bucket_lifecycle_configuration(self, *, Bucket: str) -> dict[str, Any]:
        if not self.existing_rules:
            raise ClientError(
                {"Error": {"Code": "NoSuchLifecycleConfiguration", "Message": "none"}},
                "GetBucketLifecycleConfiguration",
            )
        return {"Rules": self.existing_rules}

    def put_bucket_lifecycle_configuration(
        self, *, Bucket: str, LifecycleConfiguration: dict[str, Any]
    ) -> None:
        self.saved_lifecycle = LifecycleConfiguration

    def copy_object(self, **kwargs: Any) -> None:
        return None

    def delete_objects(self, *, Bucket: str, Delete: dict[str, Any]) -> dict[str, Any]:
        keys = [obj["Key"] for obj in Delete["Objects"]]
        self.deleted_batches.append(keys)
        errors = [
            {"Key": key, "Code": "AccessDenied", "Message": "denied"}
            for key in keys
            if key in self.fail_keys
        ]
        return {"Errors": errors} if errors else {}

    def close(self) -> None:
        return None


def _make_storage(fake: Any) -> StorageClient:
    return StorageClient(
        internal_client=fake,
        presign_client=fake,
        public_bucket="pub",
        private_bucket="priv",
        public_base_url="https://assets.example.com",
        tmp_prefix="tmp/",
        tmp_expire_days=1,
        presign_put_expire_seconds=600,
        presign_get_expire_seconds=300,
    )


@pytest.mark.asyncio
async def test_delete_objects_chunks_batches_and_raises_on_partial_failure() -> None:
    fake = _FakeS3Client()
    storage = _make_storage(fake)

    keys = [f"k-{i}" for i in range(S3_DELETE_BATCH_LIMIT + 5)]
    await storage.delete_objects("priv", keys)
    assert [len(batch) for batch in fake.deleted_batches] == [S3_DELETE_BATCH_LIMIT, 5]

    fake.deleted_batches.clear()
    await storage.delete_object("priv", "single-key")
    assert fake.deleted_batches == [["single-key"]]

    fake.fail_keys = {"bad-key"}
    with pytest.raises(StorageBatchDeleteError) as exc_info:
        await storage.move_object("priv", "bad-key", "pub", "final.png")
    assert exc_info.value.bucket == "priv"
    assert len(exc_info.value.errors) == 1
    assert exc_info.value.errors[0].key == "bad-key"
    assert exc_info.value.errors[0].code == "AccessDenied"


@pytest.mark.asyncio
async def test_ensure_buckets_preserves_existing_lifecycle_rules() -> None:
    fake = _FakeS3Client()
    fake.existing_rules = [
        {
            "ID": "custom-archive-rule",
            "Status": "Enabled",
            "Filter": {"Prefix": "archive/"},
            "Expiration": {"Days": 90},
        },
        {
            "ID": TMP_LIFECYCLE_RULE_ID,
            "Status": "Enabled",
            "Filter": {"Prefix": "old-tmp/"},
            "Expiration": {"Days": 7},
        },
    ]
    storage = _make_storage(fake)

    await storage.ensure_buckets()

    assert fake.saved_lifecycle is not None
    rules = fake.saved_lifecycle["Rules"]
    assert len(rules) == 2
    assert rules[0]["ID"] == "custom-archive-rule"
    assert rules[1]["ID"] == TMP_LIFECYCLE_RULE_ID
    assert rules[1]["Filter"] == {"Prefix": "tmp/"}
    assert rules[1]["Expiration"] == {"Days": 1}
