"""S3 ``DocumentStore`` for staging and production (ADR-0022 §D1–D7).

Uses boto3, imported lazily so the module can be imported in dev and
test without boto3 installed. Region and credentials come from the
standard AWS environment variables (``AWS_REGION``,
``AWS_ACCESS_KEY_ID``, etc.), loaded via the existing secrets loader
in ``app/core/security/secrets.py``.
"""

from __future__ import annotations

from datetime import datetime

from .base import (
    DocumentStore,
    DocumentStoreError,
    ObjectInfo,
    ObjectNotFound,
)


class S3DocumentStore(DocumentStore):
    def __init__(
        self,
        bucket: str,
        region: str | None = None,
        endpoint_url: str | None = None,
    ):
        self.bucket = bucket
        self.region = region
        self.endpoint_url = endpoint_url
        self._client = None  # lazy

    @property
    def client(self):
        if self._client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:
                raise DocumentStoreError("boto3 is required for the S3 document store") from exc

            self._client = boto3.client(
                "s3",
                region_name=self.region,
                endpoint_url=self.endpoint_url,
                config=Config(
                    signature_version="s3v4",
                    retries={"max_attempts": 3, "mode": "standard"},
                ),
            )
        return self._client

    # -- presign --------------------------------------------------------

    def presign_put(
        self,
        key: str,
        content_type: str,
        ttl_seconds: int,
    ) -> str:
        return self.client.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ContentType": content_type,
            },
            ExpiresIn=int(ttl_seconds),
            HttpMethod="PUT",
        )

    def presign_get(self, key: str, ttl_seconds: int) -> str:
        return self.client.generate_presigned_url(
            ClientMethod="get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=int(ttl_seconds),
            HttpMethod="GET",
        )

    # -- head / delete --------------------------------------------------

    def head(self, key: str) -> ObjectInfo:
        try:
            resp = self.client.head_object(
                Bucket=self.bucket,
                Key=key,
            )
        except Exception as exc:
            # botocore raises ClientError with a 404 code when absent.
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if code in ("404", "NoSuchKey", "NotFound"):
                raise ObjectNotFound(key) from exc
            raise DocumentStoreError(str(exc)) from exc

        last_mod = resp.get("LastModified")
        if last_mod is not None and not isinstance(last_mod, datetime):
            last_mod = None

        return ObjectInfo(
            key=key,
            size_bytes=int(resp.get("ContentLength", 0)),
            content_type=(resp.get("ContentType") or "application/octet-stream"),
            etag=(resp.get("ETag") or "").strip('"'),
            last_modified=last_mod,
        )

    def delete(self, key: str) -> None:
        # S3 delete is idempotent — a missing object still returns 204.
        self.client.delete_object(Bucket=self.bucket, Key=key)

    # -- direct read/write (tests only) --------------------------------

    def write_bytes(
        self,
        key: str,
        data: bytes,
        content_type: str,
    ) -> ObjectInfo:
        """PUT ``data`` directly. Not part of the interface.

        Only used by tests that exercise the S3 backend without a
        browser. Production code always goes through presigned URLs.
        """
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )
        return self.head(key)

    def read_bytes(self, key: str) -> tuple[bytes, str]:
        try:
            resp = self.client.get_object(
                Bucket=self.bucket,
                Key=key,
            )
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if code in ("404", "NoSuchKey", "NotFound"):
                raise ObjectNotFound(key) from exc
            raise DocumentStoreError(str(exc)) from exc

        return (
            resp["Body"].read(),
            resp.get("ContentType") or "application/octet-stream",
        )
