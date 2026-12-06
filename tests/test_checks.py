from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from backupwatch.checks import check_job, run_checks
from backupwatch.config import AppConfig
from backupwatch.models import Candidate, RunReport, Status, as_utc, safe_error_text

from .conftest import make_local_job, write_backup


class StubAdapter:
    def __init__(self, candidates=None, error=None):
        self.candidates = candidates or []
        self.error = error
        self.calls = 0

    def list_files(self):
        self.calls += 1
        if self.error:
            raise self.error
        return self.candidates


def _candidate(modified_at, size=100, location="/backups/backup-one.tar.gz"):
    return Candidate(location=location, size_bytes=size, modified_at=modified_at)


def test_healthy_result_and_report_exit_zero(fixed_now):
    job = make_local_job(
        Path("."),
        max_age_hours=24,
        min_bytes=10,
    )
    adapter = StubAdapter([_candidate(fixed_now - timedelta(hours=1), size=100)])
    result = check_job(job, now=fixed_now, adapter=adapter)
    report = RunReport(generated_at=fixed_now, results=[result])

    assert result.status is Status.HEALTHY
    assert report.healthy is True
    assert report.exit_code == 0


def test_unhealthy_report_exit_one(fixed_now):
    job = make_local_job(Path("."), max_age_hours=24)
    adapter = StubAdapter([_candidate(fixed_now - timedelta(hours=30))])
    result = check_job(job, now=fixed_now, adapter=adapter)
    report = RunReport(generated_at=fixed_now, results=[result])
    assert result.status is Status.OVERDUE
    assert report.exit_code == 1


def test_check_error_report_exit_two(fixed_now):
    job = make_local_job(Path("."))
    adapter = StubAdapter(error=RuntimeError("boom"))
    result = check_job(job, now=fixed_now, adapter=adapter)
    report = RunReport(generated_at=fixed_now, results=[result])
    assert result.status is Status.CHECK_ERROR
    assert report.exit_code == 2


def test_multiple_status_precedence(fixed_now):
    job = make_local_job(
        Path("."),
        max_age_hours=24,
        min_bytes=1000,
        baseline_bytes=2000,
    )
    adapter = StubAdapter([_candidate(fixed_now - timedelta(hours=50), size=100)])
    result = check_job(job, now=fixed_now, adapter=adapter)
    assert result.status is Status.OVERDUE
    assert len(result.reasons) == 3


def test_error_messages_are_sanitised(fixed_now):
    job = make_local_job(Path("."))
    adapter = StubAdapter(
        error=RuntimeError("failed password=hunter2 https://user:secret@example.test/path")
    )
    result = check_job(job, now=fixed_now, adapter=adapter)
    message = result.reasons[0]
    assert "hunter2" not in message
    assert "user:secret" not in message
    assert "https://" not in message


def test_run_checks_preserves_job_order(tmp_path, fixed_now):
    first = make_local_job(tmp_path, name="first")
    write_backup(tmp_path, "backup-one.tar.gz", size=10, modified_at=fixed_now - timedelta(hours=1))
    second = make_local_job(tmp_path, name="second", path=tmp_path / "empty")
    config = AppConfig(jobs=[first, second])

    report = run_checks(config, now=fixed_now)
    assert [result.job for result in report.results] == ["first", "second"]
    assert [result.status for result in report.results] == [Status.HEALTHY, Status.MISSING]
    assert report.exit_code == 1


def test_adapter_factory_is_used(tmp_path, fixed_now):
    job = make_local_job(tmp_path)
    adapter = StubAdapter([_candidate(fixed_now)])
    calls = []

    def factory(received_job):
        calls.append(received_job)
        return adapter

    report = run_checks(AppConfig(jobs=[job]), now=fixed_now, adapter_factory=factory)
    assert calls == [job]
    assert adapter.calls == 1
    assert report.results[0].status is Status.HEALTHY


def test_naive_datetimes_are_interpreted_as_utc():
    naive = datetime(2026, 12, 6, 12, 0)
    aware = as_utc(naive)
    assert aware.tzinfo is timezone.utc
    assert aware.hour == 12


def test_safe_error_text_redacts_credentials_and_urls():
    text = safe_error_text(
        RuntimeError("access_key=AKIAABCDEFGHIJKLMNOP password=abc https://x.test/a?token=1")
    )
    assert "AKIA" not in text
    assert "abc" not in text
    assert "https://" not in text
