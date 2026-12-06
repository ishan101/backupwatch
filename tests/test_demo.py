from __future__ import annotations

from pathlib import Path

from backupwatch.checks import run_checks
from backupwatch.config import load_config
from backupwatch.demo import create_demo
from backupwatch.models import Status


def test_demo_generates_fixtures_and_config(tmp_path, fixed_now):
    config_path = create_demo(tmp_path, now=fixed_now)
    assert config_path.exists()
    config = load_config(config_path)

    assert len(config.jobs) == 7
    assert config.history.enabled is False
    assert config.webhook.enabled is False
    assert not (tmp_path / "backupwatch-history.db").exists()

    healthy = tmp_path / "healthy" / "backup-healthy.tar.gz"
    assert healthy.exists()
    assert healthy.stat().st_size == 2 * 1024 * 1024


def test_demo_covers_all_statuses(tmp_path, fixed_now):
    config = load_config(create_demo(tmp_path, now=fixed_now))
    report = run_checks(config, now=fixed_now)
    statuses = {result.status for result in report.results}

    assert Status.HEALTHY in statuses
    assert Status.OVERDUE in statuses
    assert Status.MISSING in statuses
    assert Status.SUSPICIOUS_SIZE in statuses
    assert Status.INTEGRITY_FAILED in statuses
    assert report.exit_code == 1

    multiple = next(result for result in report.results if result.job == "multiple-problems")
    assert len(multiple.reasons) == 3
    assert multiple.status is Status.OVERDUE

    corrupt = next(result for result in report.results if result.job == "corrupt-zip")
    assert corrupt.integrity_checked is True
    assert corrupt.integrity_ok is False


def test_demo_is_repeatable_and_contained(tmp_path, fixed_now):
    create_demo(tmp_path / "one", now=fixed_now)
    create_demo(tmp_path / "two", now=fixed_now)
    assert (tmp_path / "one" / "backupwatch-demo.yaml").exists()
    assert (tmp_path / "two" / "backupwatch-demo.yaml").exists()
    assert not any(path.suffix == ".db" for path in tmp_path.rglob("*"))
