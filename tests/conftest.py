from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from backupwatch.config import Job

FIXED_NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def fixed_now() -> datetime:
    return FIXED_NOW


def write_backup(
    directory: Path,
    name: str,
    *,
    size: int,
    modified_at: datetime,
    folder: str | None = None,
) -> Path:
    target_dir = directory if folder is None else directory / folder
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / name
    pattern = b"backup-data\n"
    path.write_bytes((pattern * ((size // len(pattern)) + 1))[:size])
    timestamp = modified_at.timestamp()
    os.utime(path, (timestamp, timestamp))
    return path


def make_local_job(
    root: Path,
    *,
    name: str = "test-job",
    filename_glob: str = "backup-*.tar.gz",
    max_age_hours: float = 24.0,
    min_bytes: int = 0,
    baseline_bytes: int | None = None,
    path: Path | None = None,
    **integrity_kwargs,
) -> Job:
    from backupwatch.config import IntegrityConfig

    return Job(
        name=name,
        backend="local",
        path=str(path if path is not None else root),
        filename_glob=filename_glob,
        max_age_hours=max_age_hours,
        min_bytes=min_bytes,
        baseline_bytes=baseline_bytes,
        integrity=IntegrityConfig(**integrity_kwargs),
    )
