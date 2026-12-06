"""Job evaluation: discovery, freshness, size and optional integrity checks."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from .adapters import build_adapter, select_latest
from .config import AppConfig, Job
from .errors import BackupwatchError, IntegrityError, NotFoundError
from .integrity import verify_zip
from .models import (
    CheckResult,
    RunReport,
    Status,
    as_utc,
    format_hours,
    human_bytes,
    primary_status,
    safe_error_text,
    utc_now,
)


def _base_result(job: Job, now: datetime) -> CheckResult:
    return CheckResult(
        job=job.name,
        backend=job.backend,
        target=job.target,
        status=Status.HEALTHY,
        reasons=[],
        checked_at=now,
        max_age_hours=job.max_age_hours,
        min_bytes=job.min_bytes,
        baseline_bytes=job.baseline_bytes,
    )


def _check_integrity(job: Job, result: CheckResult) -> None:
    if not job.integrity.enabled or result.latest is None:
        return
    if not result.latest.location.lower().endswith(".zip"):
        result.reasons.append(
            "integrity check requested but the newest matching file is not a .zip archive"
        )
        result.extra["integrity_status"] = "not_applicable"
        result.status = primary_status([result.status, Status.CHECK_ERROR])
        return

    try:
        verification = verify_zip(result.latest.location, job.integrity)
    except IntegrityError as exc:
        result.integrity_checked = True
        result.integrity_ok = False
        result.reasons.append(f"ZIP integrity check failed: {exc}")
        result.extra["integrity_status"] = "failed"
        result.status = primary_status([result.status, Status.INTEGRITY_FAILED])
    else:
        result.integrity_checked = True
        result.integrity_ok = True
        result.extra.update(
            {
                "integrity_status": "passed",
                "zip_members": verification.members,
                "zip_uncompressed_bytes": verification.uncompressed_bytes,
                "zip_archive_bytes": verification.archive_bytes,
            }
        )


def check_job(
    job: Job,
    *,
    now: datetime | None = None,
    adapter: Any | None = None,
) -> CheckResult:
    """Check one job. The adapter is injectable for tests."""
    checked_at = as_utc(now if now is not None else utc_now())
    result = _base_result(job, checked_at)

    try:
        source = adapter if adapter is not None else build_adapter(job)
        candidates = source.list_files()
    except NotFoundError as exc:
        result.status = Status.MISSING
        result.reasons.append(str(exc))
        return result
    except BackupwatchError as exc:
        result.status = Status.CHECK_ERROR
        result.reasons.append(f"check failed: {exc}")
        return result
    except Exception as exc:  # defensive: provider libraries can raise anything
        result.status = Status.CHECK_ERROR
        result.reasons.append(f"check failed: {safe_error_text(exc)}")
        return result

    latest = select_latest(candidates)
    if latest is None:
        result.status = Status.MISSING
        result.reasons.append(
            f"no matching backup files found in {job.target} for {job.filename_glob!r}"
        )
        return result

    result.latest = latest
    age = latest.age_hours(checked_at)
    result.age_hours = age
    statuses: list[Status] = []

    if age > job.max_age_hours:
        statuses.append(Status.OVERDUE)
        result.reasons.append(
            f"newest backup is {format_hours(age)} old "
            f"(max_age_hours {format_hours(job.max_age_hours)})"
        )

    if latest.size_bytes < job.min_bytes:
        statuses.append(Status.SUSPICIOUS_SIZE)
        result.reasons.append(
            f"newest backup is {human_bytes(latest.size_bytes)}, "
            f"below min_bytes {human_bytes(job.min_bytes)}"
        )

    if job.baseline_bytes is not None and latest.size_bytes < job.baseline_bytes:
        statuses.append(Status.SUSPICIOUS_SIZE)
        result.reasons.append(
            f"newest backup is {human_bytes(latest.size_bytes)}, "
            f"below baseline_bytes {human_bytes(job.baseline_bytes)}"
        )

    result.status = primary_status(statuses)

    _check_integrity(job, result)
    return result


def run_checks(
    config: AppConfig,
    *,
    now: datetime | None = None,
    adapter_factory: Callable[[Job], Any] | None = None,
) -> RunReport:
    checked_at = as_utc(now if now is not None else utc_now())
    results: list[CheckResult] = []
    for job in config.jobs:
        adapter = adapter_factory(job) if adapter_factory is not None else None
        results.append(check_job(job, now=checked_at, adapter=adapter))
    return RunReport(generated_at=checked_at, results=results)
