"""Object storage in an S3 bucket, for more than one host.

Credentials come from the AWS SDK's own lookup (environment, profile or instance role) and are never
read or logged by this application.
"""

import hashlib
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import BinaryIO

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from vibe_audit.storage.objects import StoredObject, check_key

IN_MEMORY = 8 * 1024 * 1024


class S3ObjectStore:
    def __init__(self, bucket: str, *, endpoint_url: str | None = None, region: str | None = None):
        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            region_name=region,
            config=Config(
                connect_timeout=5, read_timeout=30, retries={"max_attempts": 3, "mode": "standard"}
            ),
        )

    def put(self, key: str, data: BinaryIO) -> StoredObject:
        check_key(key)
        hasher, size = hashlib.sha256(), 0
        # The upload may need to resend a part, so it reads from a file it can seek in.
        with tempfile.SpooledTemporaryFile(max_size=IN_MEMORY) as body:
            while chunk := data.read(1024 * 1024):
                hasher.update(chunk)
                size += len(chunk)
                body.write(chunk)
            body.seek(0)
            self.client.upload_fileobj(
                body, self.bucket, key, ExtraArgs={"ServerSideEncryption": "AES256"}
            )
        return StoredObject(key, hasher.hexdigest(), size)

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=check_key(key))

    def open(self, key: str) -> BinaryIO:
        """Raises FileNotFoundError if the object was deleted."""
        out = tempfile.SpooledTemporaryFile(max_size=IN_MEMORY)  # noqa: SIM115 (the caller closes it)
        try:
            self.client.download_fileobj(self.bucket, check_key(key), out)
        except ClientError as exc:
            out.close()
            if exc.response["Error"]["Code"] in ("404", "NoSuchKey"):
                raise FileNotFoundError(key) from None
            raise
        out.seek(0)
        return out  # type: ignore[return-value]

    def _list(self, prefix: str) -> Iterator[dict]:
        pages = self.client.get_paginator("list_objects_v2")
        for page in pages.paginate(Bucket=self.bucket, Prefix=prefix):
            yield from page.get("Contents", [])

    def prune(self, prefix: str, max_age_seconds: float) -> int:
        """Delete objects under prefix that were stored longer ago than max_age_seconds."""
        cutoff = datetime.now(UTC) - timedelta(seconds=max_age_seconds)
        # The slash keeps audits/1 from matching audits/10.
        old = [o["Key"] for o in self._list(check_key(prefix) + "/") if o["LastModified"] <= cutoff]
        for key in old:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        return len(old)

    def keys(self) -> Iterator[str]:
        return (o["Key"] for o in self._list(""))
