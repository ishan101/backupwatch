from __future__ import annotations

import json
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
import yaml

from backupwatch.cli import main
from backupwatch.alerts import WebhookAlerter
from backupwatch.config import WebhookConfig

from .conftest import FIXED_NOW, write_backup


def _config_file(tmp_path, job, *, history=None, webhook=None) -> Path:
    config: dict = {"version": 1, "jobs": [job]}
    if history is not None:
        config["history"] = history
    if webhook is not None:
        config["alerts"] = {"webhook": webhook}
    path = tmp_path / "watch.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _local_job(path, **overrides):
    job = {
        "name": "job-one",
        "backend": "local",
        "path": str(path),
        "filename_glob": "backup-*.tar.gz",
        "max_age_hours": 24,
        "min_bytes": 10,
    }
    job.update(overrides)
    return job


def test_help_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    assert "backupwatch" in capsys.readouterr().out


def test_no_arguments_shows_help(capsys):
    assert main([]) == 0
    assert "usage: backupwatch" in capsys.readouterr().out


def test_demo_table_exit_one(capsys):
    code = main(["check", "--demo", "--format", "table"], now=FIXED_NOW)
    output = capsys.readouterr().out
    assert code == 1
    assert "healthy-archive" in output
    assert "overdue" in output
    assert "integrity_failed" in output
    assert "suspicious_size" in output


def test_demo_json_exit_one(capsys):
    code = main(["check", "--demo", "--format", "json"], now=FIXED_NOW)
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["tool"] == "backupwatch"
    assert payload["generated_at"] == "2026-12-06T12:00:00Z"
    assert payload["healthy"] is False
    assert payload["exit_code"] == 1
    assert len(payload["results"]) == 7
    statuses = {result["status"] for result in payload["results"]}
    assert {"healthy", "overdue", "missing", "suspicious_size", "integrity_failed"} <= statuses


def test_healthy_config_exits_zero(tmp_path, capsys):
    write_backup(tmp_path, "backup-new.tar.gz", size=100, modified_at=FIXED_NOW - timedelta(hours=1))
    config = _config_file(tmp_path, _local_job(tmp_path))
    assert main(["check", "--config", str(config)], now=FIXED_NOW) == 0
    assert "healthy" in capsys.readouterr().out


def test_default_check_command_normalisation(tmp_path, capsys):
    write_backup(tmp_path, "backup-new.tar.gz", size=100, modified_at=FIXED_NOW - timedelta(hours=1))
    config = _config_file(tmp_path, _local_job(tmp_path))
    code = main(["--config", str(config), "--format", "json"], now=FIXED_NOW)
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["healthy"] is True


def test_unhealthy_config_exits_one(tmp_path, capsys):
    write_backup(tmp_path, "backup-old.tar.gz", size=100, modified_at=FIXED_NOW - timedelta(hours=30))
    config = _config_file(tmp_path, _local_job(tmp_path, max_age_hours=24))
    assert main(["check", "--config", str(config), "--format", "json"], now=FIXED_NOW) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["results"][0]["status"] == "overdue"


def test_config_error_exits_two(tmp_path, capsys):
    config = tmp_path / "broken.yaml"
    config.write_text("jobs: [unclosed", encoding="utf-8")
    assert main(["check", "--config", str(config)]) == 2
    assert "invalid YAML" in capsys.readouterr().err


def test_missing_config_argument_exits_two(capsys):
    assert main(["check"]) == 2
    assert "required" in capsys.readouterr().err


def test_demo_with_config_exits_two(tmp_path, capsys):
    assert main(["check", "--demo", "--config", "x.yaml"]) == 2
    assert "cannot be used together" in capsys.readouterr().err


def test_check_error_exits_two(tmp_path, capsys):
    file_path = tmp_path / "not-a-directory"
    file_path.write_text("x", encoding="utf-8")
    config = _config_file(tmp_path, _local_job(file_path))
    assert main(["check", "--config", str(config)], now=FIXED_NOW) == 2
    assert "check_error" in capsys.readouterr().out


def test_history_is_written_only_when_enabled(tmp_path, capsys):
    write_backup(tmp_path, "backup-new.tar.gz", size=100, modified_at=FIXED_NOW - timedelta(hours=1))
    db_path = tmp_path / "state" / "history.db"
    config = _config_file(
        tmp_path,
        _local_job(tmp_path),
        history={"enabled": True, "path": str(db_path)},
    )
    assert main(["check", "--config", str(config)], now=FIXED_NOW) == 0
    assert db_path.exists()
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1

    assert main(["check", "--config", str(config), "--no-history"], now=FIXED_NOW) == 0
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1


def test_webhook_sent_for_unhealthy_run(tmp_path, capsys, monkeypatch):
    write_backup(tmp_path, "backup-old.tar.gz", size=100, modified_at=FIXED_NOW - timedelta(hours=30))
    config = _config_file(
        tmp_path,
        _local_job(tmp_path),
        webhook={
            "enabled": True,
            "url_env": "BACKUPWATCH_TEST_HOOK",
            "timeout_seconds": 2,
        },
    )
    monkeypatch.setenv("BACKUPWATCH_TEST_HOOK", "https://hooks.example.test/secret")
    calls = []

    class Response:
        def close(self):
            pass

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        return Response()

    monkeypatch.setattr("backupwatch.alerts.urllib.request.urlopen", fake_urlopen)
    assert main(["check", "--config", str(config)], now=FIXED_NOW) == 1
    assert len(calls) == 1
    assert calls[0][1] == 2.0


def test_webhook_not_sent_when_disabled(tmp_path, capsys, monkeypatch):
    write_backup(tmp_path, "backup-old.tar.gz", size=100, modified_at=FIXED_NOW - timedelta(hours=30))
    config = _config_file(tmp_path, _local_job(tmp_path))
    monkeypatch.setenv("BACKUPWATCH_WEBHOOK_URL", "https://hooks.example.test/secret")

    def must_not_run(*args, **kwargs):
        raise AssertionError("webhook should not be called")

    monkeypatch.setattr("backupwatch.alerts.urllib.request.urlopen", must_not_run)
    assert main(["check", "--config", str(config)], now=FIXED_NOW) == 1


def test_demo_never_sends_webhook(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("BACKUPWATCH_WEBHOOK_URL", "https://hooks.example.test/secret")

    def must_not_run(*args, **kwargs):
        raise AssertionError("demo must not send a real webhook")

    monkeypatch.setattr("backupwatch.alerts.urllib.request.urlopen", must_not_run)
    assert main(["check", "--demo", "--webhook"], now=FIXED_NOW) == 1
    assert "disabled in --demo mode" in capsys.readouterr().err


def test_demo_can_use_injected_mock_alerter(capsys, monkeypatch):
    monkeypatch.setenv("BACKUPWATCH_TEST_HOOK", "https://hooks.example.test/secret")
    calls = []

    class Response:
        def close(self):
            pass

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        return Response()

    alerter = WebhookAlerter(
        WebhookConfig(enabled=True, url_env="BACKUPWATCH_TEST_HOOK", timeout_seconds=1),
        opener=fake_urlopen,
    )
    code = main(
        ["check", "--demo", "--format", "json"],
        now=FIXED_NOW,
        demo_alerter=alerter,
    )
    assert code == 1
    assert len(calls) == 1
    capsys.readouterr()


def test_history_not_created_when_disabled(tmp_path, capsys):
    write_backup(tmp_path, "backup-new.tar.gz", size=100, modified_at=FIXED_NOW - timedelta(hours=1))
    config = _config_file(tmp_path, _local_job(tmp_path))
    assert main(["check", "--config", str(config)], now=FIXED_NOW) == 0
    assert not list(tmp_path.rglob("*.db"))


def test_demo_command_writes_files_and_requires_force(tmp_path, capsys):
    target = tmp_path / "demo-output"
    assert main(["demo", "--dir", str(target)]) == 0
    assert (target / "backupwatch-demo.yaml").exists()
    assert "Demo fixtures written" in capsys.readouterr().out

    assert main(["demo", "--dir", str(target)]) == 2
    assert "not empty" in capsys.readouterr().err

    assert main(["demo", "--dir", str(target), "--force"]) == 0
