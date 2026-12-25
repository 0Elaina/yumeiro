from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import quote

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError
from fastapi import Depends, Request

from yumeiro.core.config import Settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

S3_DELETE_BATCH_LIMIT = 1000
S3_NOT_FOUND_CODES = {"404", "NoSuchKey", "NoSuchBucket", "NotFound"}
S3_NO_LIFECYCLE_CODES = {"NoSuchLifecycleConfiguration", "404", "NotFound"}
TMP_LIFECYCLE_RULE_ID = "expire-tmp-uploads"


@dataclass(frozen=True, slots=True)
class PresignedUpload:
    """预签名直传凭证"""

    url: str
    method: str
    headers: dict[str, str]
    bucket: str
    key: str
    expires_in: int


@dataclass(frozen=True, slots=True)
class ObjectMeta:
    """对象存储元信息"""

    bucket: str
    key: str
    size: int
    content_type: str
    etag: str


@dataclass(frozen=True, slots=True)
class ObjectDeleteError:
    """S3 批量删除单项失败明细"""

    key: str
    code: str
    message: str


class StorageBatchDeleteError(RuntimeError):
    """S3 批量删除出现部分或全部失败时抛出的异常"""

    def __init__(self, bucket: str, errors: tuple[ObjectDeleteError, ...]) -> None:
        self.bucket = bucket
        self.errors = errors
        summary = ", ".join(f"{item.key}({item.code})" for item in errors)
        super().__init__(f"桶 {bucket} 删除对象失败: {summary}")


def _create_s3_client(
    *,
    endpoint_url: str,
    access_key: str,
    secret_key: str,
    region: str,
) -> S3Client:
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
        config=BotoConfig(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
        ),
    )


class StorageClient:
    """RustFS (S3 兼容) 双端点对象存储客户端"""

    def __init__(
        self,
        *,
        internal_client: S3Client,
        presign_client: S3Client,
        public_bucket: str,
        private_bucket: str,
        public_base_url: str,
        tmp_prefix: str,
        tmp_expire_days: int,
        presign_put_expire_seconds: int,
        presign_get_expire_seconds: int,
    ) -> None:
        self._internal = internal_client
        self._presign = presign_client
        self.public_bucket = public_bucket
        self.private_bucket = private_bucket
        self.public_base_url = public_base_url.rstrip("/")
        self.tmp_prefix = f"{tmp_prefix.strip('/')}/" if tmp_prefix.strip("/") else ""
        self.tmp_expire_days = tmp_expire_days
        self.presign_put_expire_seconds = presign_put_expire_seconds
        self.presign_get_expire_seconds = presign_get_expire_seconds

    @classmethod
    def from_settings(cls, settings: Settings) -> StorageClient:
        internal_client = _create_s3_client(
            endpoint_url=settings.s3_endpoint_url,
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key,
            region=settings.s3_region,
        )
        presign_client = _create_s3_client(
            endpoint_url=settings.s3_public_endpoint_url,
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key,
            region=settings.s3_region,
        )
        return cls(
            internal_client=internal_client,
            presign_client=presign_client,
            public_bucket=settings.s3_public_bucket,
            private_bucket=settings.s3_private_bucket,
            public_base_url=settings.s3_public_base_url,
            tmp_prefix=settings.s3_tmp_prefix,
            tmp_expire_days=settings.s3_tmp_expire_days,
            presign_put_expire_seconds=settings.s3_presign_put_expire_seconds,
            presign_get_expire_seconds=settings.s3_presign_get_expire_seconds,
        )

    def public_url(self, key: str) -> str:
        return f"{self.public_base_url}/{key.lstrip('/')}"

    def presign_put(
        self,
        key: str,
        *,
        content_type: str,
        bucket: str | None = None,
        expires_in: int | None = None,
    ) -> PresignedUpload:
        target_bucket = bucket or self.private_bucket
        ttl = expires_in or self.presign_put_expire_seconds
        url = self._presign.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": target_bucket,
                "Key": key,
                "ContentType": content_type,
            },
            ExpiresIn=ttl,
        )
        return PresignedUpload(
            url=url,
            method="PUT",
            headers={"Content-Type": content_type},
            bucket=target_bucket,
            key=key,
            expires_in=ttl,
        )

    def presign_get(
        self,
        key: str,
        *,
        bucket: str | None = None,
        expires_in: int | None = None,
        download_filename: str | None = None,
    ) -> str:
        target_bucket = bucket or self.private_bucket
        ttl = expires_in or self.presign_get_expire_seconds
        params: dict[str, str] = {"Bucket": target_bucket, "Key": key}
        if download_filename:
            encoded = quote(download_filename)
            params["ResponseContentDisposition"] = f"attachment; filename*=UTF-8''{encoded}"
        return self._presign.generate_presigned_url(
            ClientMethod="get_object",
            Params=params,
            ExpiresIn=ttl,
        )

    async def head_object(self, bucket: str, key: str) -> ObjectMeta | None:
        def _head() -> ObjectMeta | None:
            try:
                resp = self._internal.head_object(Bucket=bucket, Key=key)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in S3_NOT_FOUND_CODES:
                    return None
                raise
            return ObjectMeta(
                bucket=bucket,
                key=key,
                size=resp["ContentLength"],
                content_type=resp.get("ContentType", "application/octet-stream"),
                etag=resp.get("ETag", "").strip('"'),
            )

        return await asyncio.to_thread(_head)

    async def copy_object(
        self,
        src_bucket: str,
        src_key: str,
        dst_bucket: str,
        dst_key: str,
    ) -> None:
        await asyncio.to_thread(
            self._internal.copy_object,
            CopySource={"Bucket": src_bucket, "Key": src_key},
            Bucket=dst_bucket,
            Key=dst_key,
        )

    async def delete_objects(self, bucket: str, keys: Sequence[str]) -> None:
        unique_keys = [key for key in dict.fromkeys(keys) if key]
        if not unique_keys:
            return

        def _delete_all() -> list[ObjectDeleteError]:
            failures: list[ObjectDeleteError] = []
            for i in range(0, len(unique_keys), S3_DELETE_BATCH_LIMIT):
                batch = unique_keys[i : i + S3_DELETE_BATCH_LIMIT]
                resp = self._internal.delete_objects(
                    Bucket=bucket,
                    Delete={"Objects": [{"Key": key} for key in batch], "Quiet": True},
                )
                for err in resp.get("Errors", []):
                    failures.append(
                        ObjectDeleteError(
                            key=err.get("Key", ""),
                            code=err.get("Code", "Unknown"),
                            message=err.get("Message", ""),
                        )
                    )
            return failures

        failures = await asyncio.to_thread(_delete_all)
        if failures:
            raise StorageBatchDeleteError(bucket, tuple(failures))

    async def delete_object(self, bucket: str, key: str) -> None:
        await self.delete_objects(bucket, [key])

    async def move_object(
        self,
        src_bucket: str,
        src_key: str,
        dst_bucket: str,
        dst_key: str,
    ) -> None:
        await self.copy_object(src_bucket, src_key, dst_bucket, dst_key)
        await self.delete_object(src_bucket, src_key)

    async def ensure_buckets(self) -> None:
        """幂等初始化双桶、公开桶只读策略与私有桶临时目录生命周期规则 (保留其他已有规则)"""

        def _ensure() -> None:
            for bucket in (self.public_bucket, self.private_bucket):
                try:
                    self._internal.head_bucket(Bucket=bucket)
                except ClientError as exc:
                    if exc.response.get("Error", {}).get("Code") in S3_NOT_FOUND_CODES:
                        self._internal.create_bucket(Bucket=bucket)
                    else:
                        raise

            public_read_policy = {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Sid": "PublicReadGetObject",
                        "Effect": "Allow",
                        "Principal": "*",
                        "Action": ["s3:GetObject"],
                        "Resource": [f"arn:aws:s3:::{self.public_bucket}/*"],
                    }
                ],
            }
            self._internal.put_bucket_policy(
                Bucket=self.public_bucket,
                Policy=json.dumps(public_read_policy),
            )

            if self.tmp_prefix:
                existing_rules: list[dict[str, Any]] = []
                try:
                    current = self._internal.get_bucket_lifecycle_configuration(
                        Bucket=self.private_bucket
                    )
                    existing_rules = [
                        dict(rule)
                        for rule in current.get("Rules", [])
                        if rule.get("ID") != TMP_LIFECYCLE_RULE_ID
                    ]
                except ClientError as exc:
                    if exc.response.get("Error", {}).get("Code") not in S3_NO_LIFECYCLE_CODES:
                        raise

                managed_rule: dict[str, Any] = {
                    "ID": TMP_LIFECYCLE_RULE_ID,
                    "Status": "Enabled",
                    "Filter": {"Prefix": self.tmp_prefix},
                    "Expiration": {"Days": self.tmp_expire_days},
                }
                self._internal.put_bucket_lifecycle_configuration(
                    Bucket=self.private_bucket,
                    LifecycleConfiguration={"Rules": [*existing_rules, managed_rule]},  # type: ignore[typeddict-item]
                )

        await asyncio.to_thread(_ensure)

    def close(self) -> None:
        self._internal.close()
        self._presign.close()


def get_storage(request: Request) -> StorageClient:
    """获取应用托管的对象存储客户端"""
    return request.app.state.storage


StorageDep = Annotated[StorageClient, Depends(get_storage)]
