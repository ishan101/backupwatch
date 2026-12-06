"""Amazon S3 adapter using the standard boto3 credential chain."""

from __future__ import annotations

import fnmatch
from datetime import datetime
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from ..config import Job
from ..errors import BackendError
from ..models import UTC, Candidate, as_utc, safe_error_text


def _timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return as_utc(value)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return as_utc(parsed)
    raise BackendError("S3 object is missing a valid LastModified timestamp")


class S3Adapter:
    """Lists S3 objects.

    The adapter only calls ``ListObjectsV2`` through its paginator. It never
    reads object bodies, so backup contents are not downloaded or logged.
    """

    def __init__(self, job: Job, *, session: Any | None = None, client: Any | None = None) -> None:
        self.job = job
        if client is not None:
            self.client = client
        else:
            if session is None:
                import boto3

                session = boto3.session.Session()
            kwargs: dict[str, Any] = {}
            if job.region:
                kwargs["region_name"] = job.region
            if job.endpoint_url:
                kwargs["endpoint_url"] = job.endpoint_url
            self.client = session.client("s3", **kwargs)

    def list_files(self) -> list[Candidate]:
        candidates: list[Candidate] = []
        try:
            paginator = self.client.get_paginator("list_objects_v2")
            pages = paginator.paginate(Bucket=self.job.bucket, Prefix=self.job.prefix)
            for page in pages:
                for obj in page.get("Contents", []) or []:
                    key = obj.get("Key", "")
                    if not key or key.endswith("/"):
                        continue
                    name = key.rsplit("/", 1)[-1]
                    if not fnmatch.fnmatchcase(name, self.job.filename_glob):
                        continue
                    candidates.append(
                        Candidate(
                            location=f"s3://{self.job.bucket}/{key}",
                            size_bytes=int(obj.get("Size", 0)),
                            modified_at=_timestamp(obj.get("LastModified")),
                        )
                    )
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "ClientError")
            raise BackendError(
                f"S3 listing failed ({code}): {safe_error_text(exc)}"
            ) from exc
        except BotoCoreError as exc:
            raise BackendError(f"S3 listing failed: {safe_error_text(exc)}") from exc
        return candidates
