from __future__ import annotations

import os
from datetime import timedelta

from backupwatch.adapters.local import LocalAdapter
from backupwatch.checks import check_job
from backupwatch.models import Status, UTC

from .conftest import make_local_job, write_backup


def test_selects_newest_matching_file(tmp_path, fixed_now):
    write_backup(tmp_path, "backup-old.tar.gz", size=1024, modified_at=fixed_now - timedelta(hours=10))
    newest = write_backup(
        tmp_path, "backup-new.tar.gz", size=2048, modified_at=fixed_now - timedelta(hours=2)
    )
    write_backup(tmp_path, "notes.txt", size=99, modified_at=fixed_now)

    job = make_local_job(tmp_path, min_bytes=1024)
    result = check_job(job, now=fixed_now)

    assert result.status is Status.HEALTHY
    assert result.latest is not None
    assert result.latest.location == str(newest)
    assert result.latest.size_bytes == 2048
    assert 1.9 < result.age_hours < 2.1
    assert result.reasons == []


def test_overdue_status_and_reason(tmp_path, fixed_now):
    write_backup(tmp_path, "backup-old.tar.gz", size=4096, modified_at=fixed_now - timedelta(hours=30))
    job = make_local_job(tmp_path, max_age_hours=24)
    result = check_job(job, now=fixed_now)

    assert result.status is Status.OVERDUE
    assert any("30.0h old" in reason for reason in result.reasons)


def test_missing_directory_is_missing_not_error(tmp_path, fixed_now):
    job = make_local_job(tmp_path, path=tmp_path / "does-not-exist")
    result = check_job(job, now=fixed_now)
    assert result.status is Status.MISSING
    assert "does not exist" in result.reasons[0]


def test_empty_directory_is_missing(tmp_path, fixed_now):
    job = make_local_job(tmp_path)
    result = check_job(job, now=fixed_now)
    assert result.status is Status.MISSING
    assert "no matching backup files" in result.reasons[0]


def test_small_file_is_suspicious(tmp_path, fixed_now):
    write_backup(tmp_path, "backup-small.tar.gz", size=100, modified_at=fixed_now - timedelta(hours=1))
    job = make_local_job(tmp_path, min_bytes=1024)
    result = check_job(job, now=fixed_now)

    assert result.status is Status.SUSPICIOUS_SIZE
    assert "below min_bytes" in " ".join(result.reasons)


def test_baseline_size_threshold(tmp_path, fixed_now):
    write_backup(tmp_path, "backup-baseline.tar.gz", size=100, modified_at=fixed_now - timedelta(hours=1))
    job = make_local_job(tmp_path, min_bytes=10, baseline_bytes=500)
    result = check_job(job, now=fixed_now)

    assert result.status is Status.SUSPICIOUS_SIZE
    assert any("baseline_bytes" in reason for reason in result.reasons)


def test_multiple_reasons_are_preserved(tmp_path, fixed_now):
    write_backup(tmp_path, "backup-bad.tar.gz", size=100, modified_at=fixed_now - timedelta(hours=40))
    job = make_local_job(tmp_path, max_age_hours=24, min_bytes=1000, baseline_bytes=500)
    result = check_job(job, now=fixed_now)

    assert result.status is Status.OVERDUE
    assert len(result.reasons) == 3
    joined = " ".join(result.reasons)
    assert "old" in joined
    assert "min_bytes" in joined
    assert "baseline_bytes" in joined


def test_permission_error_becomes_check_error(tmp_path, fixed_now, monkeypatch):
    def denied(*args, **kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(os, "scandir", denied)
    job = make_local_job(tmp_path)
    result = check_job(job, now=fixed_now)

    assert result.status is Status.CHECK_ERROR
    assert "permission denied" in result.reasons[0].lower()


def test_non_directory_path_is_check_error(tmp_path, fixed_now):
    file_path = tmp_path / "not-a-dir"
    file_path.write_text("data", encoding="utf-8")
    job = make_local_job(tmp_path, path=file_path)
    result = check_job(job, now=fixed_now)
    assert result.status is Status.CHECK_ERROR
    assert "not a directory" in result.reasons[0]


def test_adapter_returns_utc_candidates(tmp_path, fixed_now):
    modified = fixed_now - timedelta(hours=1)
    write_backup(tmp_path, "backup-one.tar.gz", size=10, modified_at=modified)
    candidates = LocalAdapter(make_local_job(tmp_path)).list_files()
    assert len(candidates) == 1
    assert candidates[0].modified_at.tzinfo is UTC
    assert candidates[0].modified_at.utcoffset().total_seconds() == 0
