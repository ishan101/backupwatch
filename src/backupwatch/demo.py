"""Generate a local demo backup set and matching configuration."""

from __future__ import annotations

import os
import zipfile
from datetime import datetime
from pathlib import Path

import yaml

from .models import UTC, as_utc


def _make_file(root: Path, directory: str, filename: str, size: int, age_hours: float, now: datetime) -> Path:
    folder = root / directory
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    pattern = b"backupwatch-demo\n"
    payload = (pattern * ((size // len(pattern)) + 1))[:size]
    path.write_bytes(payload)
    timestamp = now.timestamp() - age_hours * 3600.0
    os.utime(path, (timestamp, timestamp))
    return path


def _make_corrupt_zip(root: Path, now: datetime) -> Path:
    folder = root / "corrupt-zip"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "backup-corrupt.zip"
    with zipfile.ZipFile(path, mode="w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("data/one.txt", b"demo data that should be intact")
    # Remove the end-of-central-directory record so the archive is unreadable.
    raw = path.read_bytes()
    path.write_bytes(raw[:-6])
    timestamp = now.timestamp() - 2.0 * 3600.0
    os.utime(path, (timestamp, timestamp))
    return path


def create_demo(root: str | Path, *, now: datetime | None = None) -> Path:
    """Write synthetic fixtures and a demo YAML config. Returns the config path.

    Nothing is written outside ``root`` and no existing backup is touched.
    """
    root_path = Path(root).resolve(strict=False)
    root_path.mkdir(parents=True, exist_ok=True)
    current = as_utc(now if now is not None else datetime.now(UTC))

    _make_file(root_path, "healthy", "backup-healthy.tar.gz", 2 * 1024 * 1024, 1.5, current)
    _make_file(root_path, "overdue", "backup-stale.tar.gz", 5 * 1024 * 1024, 50.0, current)
    (root_path / "missing").mkdir(parents=True, exist_ok=True)
    _make_file(root_path, "small", "backup-tiny.tar.gz", 512, 1.0, current)
    _make_file(root_path, "baseline", "backup-baseline.tar.gz", 256 * 1024, 2.0, current)
    _make_file(root_path, "multi", "backup-multi.tar.gz", 512, 60.0, current)
    _make_corrupt_zip(root_path, current)

    config = {
        "version": 1,
        "history": {
            "enabled": False,
            "path": str(root_path / "backupwatch-history.db"),
        },
        "alerts": {
            "webhook": {
                "enabled": False,
                "url_env": "BACKUPWATCH_WEBHOOK_URL",
                "timeout_seconds": 5,
            }
        },
        "jobs": [
            {
                "name": "healthy-archive",
                "backend": "local",
                "path": str(root_path / "healthy"),
                "filename_glob": "backup-*.tar.gz",
                "max_age_hours": 24,
                "min_bytes": 1024 * 1024,
                "baseline_bytes": 1024 * 1024,
            },
            {
                "name": "stale-archive",
                "backend": "local",
                "path": str(root_path / "overdue"),
                "filename_glob": "backup-*.tar.gz",
                "max_age_hours": 24,
                "min_bytes": 1024 * 1024,
            },
            {
                "name": "missing-export",
                "backend": "local",
                "path": str(root_path / "missing"),
                "filename_glob": "backup-*.tar.gz",
                "max_age_hours": 24,
                "min_bytes": 1024,
            },
            {
                "name": "tiny-snapshot",
                "backend": "local",
                "path": str(root_path / "small"),
                "filename_glob": "backup-*.tar.gz",
                "max_age_hours": 24,
                "min_bytes": 1024 * 1024,
            },
            {
                "name": "baseline-drop",
                "backend": "local",
                "path": str(root_path / "baseline"),
                "filename_glob": "backup-*.tar.gz",
                "max_age_hours": 24,
                "min_bytes": 1024,
                "baseline_bytes": 1024 * 1024,
            },
            {
                "name": "multiple-problems",
                "backend": "local",
                "path": str(root_path / "multi"),
                "filename_glob": "backup-*.tar.gz",
                "max_age_hours": 24,
                "min_bytes": 1024,
                "baseline_bytes": 4096,
            },
            {
                "name": "corrupt-zip",
                "backend": "local",
                "path": str(root_path / "corrupt-zip"),
                "filename_glob": "backup-*.zip",
                "max_age_hours": 24,
                "min_bytes": 1,
                "integrity": {
                    "enabled": True,
                    "type": "zip",
                    "max_members": 100,
                    "max_uncompressed_bytes": 10 * 1024 * 1024,
                    "max_archive_bytes": 10 * 1024 * 1024,
                },
            },
        ],
    }

    config_path = root_path / "backupwatch-demo.yaml"
    config_path.write_text(
        yaml.safe_dump(config, sort_keys=False, default_flow_style=False),
        encoding="utf-8",
    )
    return config_path
