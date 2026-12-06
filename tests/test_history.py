from __future__ import annotations

import json
import sqlite3
from datetime import timedelta

import pytest

from backupwatch.checks import check_job
from backupwatch.errors import HistoryError
from backupwatch.history import HistoryStore
from backupwatch.models import RunReport

from .conftest import make_local_job, write_backup


def _report(tmp_path, fixed_now, name="job-one"):
    write_backup(tmp_path, "backup-one.tar.gz", size=100, modified_at=fixed_now - timedelta(hours=2))
    job = make_local_job(tmp_path, name=name, min_bytes=10)
    result = check_job(job, now=fixed_now)
    return RunReport(generated_at=fixed_now, results=[result])


def test_history_persists_run_and_job_result(tmp_path, fixed_now):
    db_path = tmp_path / "state" / "history.db"
    report = _report(tmp_path, fixed_now)
    store = HistoryStore(db_path)
    run_id = store.record(report)

    assert db_path.exists()
    with sqlite3.connect(db_path) as conn:
        run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        job = conn.execute("SELECT * FROM job_results WHERE run_id = ?", (run_id,)).fetchone()

    assert run[1] == "2026-12-06T12:00:00Z"
    assert run[2] == 1
    assert run[3] == 0
    assert run[4] == 1
    assert job[2] == "job-one"
    assert job[4] == "healthy"
    assert job[8] == 100
    assert json.loads(job[11]) == []


def test_history_keeps_multiple_runs_in_order(tmp_path, fixed_now):
    store = HistoryStore(tmp_path / "history.db")
    store.record(_report(tmp_path, fixed_now, name="first"))
    store.record(_report(tmp_path, fixed_now, name="second"))

    runs = store.recent_runs()
    assert [run["id"] for run in runs] == [2, 1]
    assert store.recent_runs(limit=1)[0]["id"] == 2


def test_history_reasons_are_preserved(tmp_path, fixed_now):
    write_backup(tmp_path, "backup-old.tar.gz", size=100, modified_at=fixed_now - timedelta(hours=40))
    job = make_local_job(tmp_path, max_age_hours=24, min_bytes=1000)
    report = RunReport(generated_at=fixed_now, results=[check_job(job, now=fixed_now)])

    db_path = tmp_path / "history.db"
    HistoryStore(db_path).record(report)
    with sqlite3.connect(db_path) as conn:
        reasons = conn.execute("SELECT reasons_json FROM job_results").fetchone()[0]
    stored = json.loads(reasons)
    assert len(stored) == 2
    assert any("old" in reason for reason in stored)


def test_history_rejects_invalid_limit(tmp_path):
    store = HistoryStore(tmp_path / "history.db")
    with pytest.raises(ValueError):
        store.recent_runs(0)


def test_history_initialization_error(tmp_path):
    directory = tmp_path / "as-directory"
    directory.mkdir()
    with pytest.raises(HistoryError):
        HistoryStore(directory)
