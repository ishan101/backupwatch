from __future__ import annotations

import hashlib
import os
import zipfile
from datetime import timedelta

from backupwatch.checks import check_job
from backupwatch.integrity import verify_zip
from backupwatch.models import RunReport, Status

from .conftest import make_local_job, write_backup


def _write_zip(path, members=1, payload=b"hello backup world" * 10):
    with zipfile.ZipFile(path, mode="w", compression=zipfile.ZIP_STORED) as archive:
        for index in range(members):
            archive.writestr(f"file-{index}.txt", payload)
    return path


def _set_mtime(path, fixed_now, hours=1):
    timestamp = (fixed_now - timedelta(hours=hours)).timestamp()
    os.utime(path, (timestamp, timestamp))


def _zip_job(tmp_path, **overrides):
    values = dict(
        filename_glob="backup-*.zip",
        min_bytes=1,
        max_age_hours=24,
    )
    values.update(overrides)
    return make_local_job(tmp_path, **values, enabled=True)


def test_valid_zip_passes_and_is_read_only(tmp_path, fixed_now):
    path = _write_zip(tmp_path / "backup-good.zip")
    _set_mtime(path, fixed_now)
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    job = _zip_job(tmp_path)
    result = check_job(job, now=fixed_now)

    assert result.status is Status.HEALTHY
    assert result.integrity_checked is True
    assert result.integrity_ok is True
    assert result.extra["zip_members"] == 1
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_corrupt_zip_is_integrity_failure(tmp_path, fixed_now):
    path = _write_zip(tmp_path / "backup-bad.zip")
    raw = bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as archive:
        info = archive.getinfo("file-0.txt")
        offset = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
    raw[offset] ^= 0xFF
    path.write_bytes(raw)
    _set_mtime(path, fixed_now)

    job = _zip_job(tmp_path)
    result = check_job(job, now=fixed_now)
    report = RunReport(generated_at=fixed_now, results=[result])

    assert result.status is Status.INTEGRITY_FAILED
    assert result.integrity_checked is True
    assert result.integrity_ok is False
    assert "CRC" in " ".join(result.reasons)
    assert report.exit_code == 1


def test_bad_zip_structure_is_integrity_failure(tmp_path, fixed_now):
    path = _write_zip(tmp_path / "backup-truncated.zip")
    path.write_bytes(path.read_bytes()[:-8])
    _set_mtime(path, fixed_now)
    result = check_job(_zip_job(tmp_path), now=fixed_now)
    assert result.status is Status.INTEGRITY_FAILED
    assert "not a valid ZIP" in " ".join(result.reasons)


def test_integrity_is_opt_in(tmp_path, fixed_now):
    path = _write_zip(tmp_path / "backup-bad.zip")
    path.write_bytes(path.read_bytes()[:-8])
    _set_mtime(path, fixed_now)
    job = make_local_job(tmp_path, filename_glob="backup-*.zip", min_bytes=1)
    result = check_job(job, now=fixed_now)
    assert result.status is Status.HEALTHY
    assert result.integrity_checked is False
    assert result.integrity_ok is None


def test_integrity_member_limit(tmp_path, fixed_now):
    path = _write_zip(tmp_path / "backup-many.zip", members=3)
    _set_mtime(path, fixed_now)
    result = check_job(_zip_job(tmp_path, max_members=2), now=fixed_now)
    assert result.status is Status.INTEGRITY_FAILED
    assert "max_members" in " ".join(result.reasons)


def test_integrity_uncompressed_limit(tmp_path, fixed_now):
    path = _write_zip(tmp_path / "backup-big.zip", payload=b"x" * 1000)
    _set_mtime(path, fixed_now)
    result = check_job(_zip_job(tmp_path, max_uncompressed_bytes=100), now=fixed_now)
    assert result.status is Status.INTEGRITY_FAILED
    assert "max_uncompressed_bytes" in " ".join(result.reasons)


def test_integrity_archive_limit(tmp_path, fixed_now):
    path = _write_zip(tmp_path / "backup-large.zip", payload=b"x" * 1000)
    _set_mtime(path, fixed_now)
    result = check_job(_zip_job(tmp_path, max_archive_bytes=10), now=fixed_now)
    assert result.status is Status.INTEGRITY_FAILED
    assert "max_archive_bytes" in " ".join(result.reasons)


def test_integrity_requires_zip_when_enabled(tmp_path, fixed_now):
    write_backup(tmp_path, "backup-notzip.tar.gz", size=100, modified_at=fixed_now - timedelta(hours=1))
    job = make_local_job(
        tmp_path,
        filename_glob="backup-*.tar.gz",
        min_bytes=1,
        enabled=True,
    )
    result = check_job(job, now=fixed_now)
    assert result.status is Status.CHECK_ERROR
    assert "not a .zip" in " ".join(result.reasons)


def test_verify_zip_returns_stats(tmp_path):
    path = _write_zip(tmp_path / "backup-stats.zip", members=2)
    from backupwatch.config import IntegrityConfig

    stats = verify_zip(str(path), IntegrityConfig(enabled=True))
    assert stats.members == 2
    assert stats.uncompressed_bytes > 0
    assert stats.archive_bytes == path.stat().st_size
