from __future__ import annotations

from datetime import datetime, timezone

from botocore.exceptions import ClientError, EndpointConnectionError

from backupwatch.adapters.s3 import S3Adapter
from backupwatch.checks import check_job
from backupwatch.config import Job
from backupwatch.models import Status


def _job(**overrides) -> Job:
    values = dict(
        name="s3-job",
        backend="s3",
        bucket="example-bucket",
        prefix="backups/",
        filename_glob="backup-*.dump.gz",
        max_age_hours=24,
        min_bytes=10,
    )
    values.update(overrides)
    return Job(**values)


class FakePaginator:
    def __init__(self, pages=None, error: Exception | None = None):
        self.pages = pages or []
        self.error = error
        self.calls = []

    def paginate(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return iter(self.pages)


class FakeClient:
    def __init__(self, pages=None, error: Exception | None = None):
        self.paginator = FakePaginator(pages, error)
        self.paginator_name = None

    def get_paginator(self, name):
        self.paginator_name = name
        return self.paginator


class FakeSession:
    def __init__(self, client):
        self.client_value = client
        self.calls = []

    def client(self, service_name, **kwargs):
        self.calls.append((service_name, kwargs))
        return self.client_value


def test_s3_pagination_filtering_and_latest(fixed_now):
    old = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    new = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)
    pages = [
        {
            "Contents": [
                {"Key": "backups/backup-old.dump.gz", "Size": 100, "LastModified": old},
                {"Key": "backups/notes.txt", "Size": 5, "LastModified": new},
                {"Key": "backups/", "Size": 0, "LastModified": new},
            ]
        },
        {
            "Contents": [
                {"Key": "backups/backup-new.dump.gz", "Size": 200, "LastModified": new},
            ]
        },
    ]
    client = FakeClient(pages)
    adapter = S3Adapter(_job(), client=client)
    candidates = adapter.list_files()

    assert client.paginator_name == "list_objects_v2"
    assert client.paginator.calls == [{"Bucket": "example-bucket", "Prefix": "backups/"}]
    assert {candidate.location for candidate in candidates} == {
        "s3://example-bucket/backups/backup-old.dump.gz",
        "s3://example-bucket/backups/backup-new.dump.gz",
    }
    assert all(candidate.modified_at.tzinfo is not None for candidate in candidates)

    result = check_job(_job(), now=fixed_now, adapter=adapter)
    assert result.status is Status.HEALTHY
    assert result.latest.location.endswith("backup-new.dump.gz")
    assert result.latest.size_bytes == 200


def test_s3_empty_result_is_missing(fixed_now):
    adapter = S3Adapter(_job(), client=FakeClient([{"Contents": []}]))
    result = check_job(_job(), now=fixed_now, adapter=adapter)
    assert result.status is Status.MISSING


def test_s3_access_denied_is_check_error(fixed_now):
    error = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "Access Denied"}},
        "ListObjectsV2",
    )
    adapter = S3Adapter(_job(), client=FakeClient(error=error))
    result = check_job(_job(), now=fixed_now, adapter=adapter)

    assert result.status is Status.CHECK_ERROR
    assert "AccessDenied" in result.reasons[0]
    assert "https://" not in result.reasons[0]


def test_s3_endpoint_failure_is_check_error(fixed_now):
    error = EndpointConnectionError(endpoint_url="https://user:secret@example.test")
    adapter = S3Adapter(_job(), client=FakeClient(error=error))
    result = check_job(_job(), now=fixed_now, adapter=adapter)

    assert result.status is Status.CHECK_ERROR
    assert "secret" not in result.reasons[0]
    assert "https://" not in result.reasons[0]


def test_s3_session_receives_region_and_endpoint():
    client = FakeClient([])
    session = FakeSession(client)
    job = _job(region="eu-west-1", endpoint_url="https://s3.example.test")
    adapter = S3Adapter(job, session=session)

    assert adapter.client is client
    assert session.calls == [
        ("s3", {"region_name": "eu-west-1", "endpoint_url": "https://s3.example.test"})
    ]


def test_s3_iso_string_timestamp_is_supported(tmp_path):
    client = FakeClient(
        [
            {
                "Contents": [
                    {
                        "Key": "backups/backup-one.dump.gz",
                        "Size": 50,
                        "LastModified": "2026-12-06T11:00:00Z",
                    }
                ]
            }
        ]
    )
    adapter = S3Adapter(_job(), client=client)
    candidates = adapter.list_files()
    assert candidates[0].modified_at == datetime(2026, 12, 6, 11, 0, tzinfo=timezone.utc)
