"""Optional local SQLite check history."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from .errors import HistoryError
from .models import RunReport, iso_utc

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at TEXT NOT NULL,
    healthy INTEGER NOT NULL,
    exit_code INTEGER NOT NULL,
    result_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS job_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    job TEXT NOT NULL,
    backend TEXT NOT NULL,
    status TEXT NOT NULL,
    target TEXT NOT NULL,
    latest_location TEXT,
    latest_modified_at TEXT,
    size_bytes INTEGER,
    age_hours REAL,
    max_age_hours REAL,
    reasons_json TEXT NOT NULL,
    integrity_checked INTEGER NOT NULL,
    integrity_ok INTEGER
);
CREATE INDEX IF NOT EXISTS idx_job_results_run_id ON job_results(run_id);
"""


class HistoryStore:
    """Stores runs in a local SQLite database. Disabled unless configured."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(self._connect()) as conn:
                conn.executescript(_SCHEMA)
                conn.commit()
        except (OSError, sqlite3.Error) as exc:
            raise HistoryError(f"cannot initialize history database: {exc}") from exc

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def record(self, report: RunReport) -> int:
        try:
            with closing(self._connect()) as conn:
                with conn:
                    cursor = conn.execute(
                        "INSERT INTO runs (run_at, healthy, exit_code, result_count) VALUES (?, ?, ?, ?)",
                        (
                            iso_utc(report.generated_at),
                            1 if report.healthy else 0,
                            report.exit_code,
                            len(report.results),
                        ),
                    )
                    run_id = int(cursor.lastrowid)
                    for result in report.results:
                        latest = result.latest
                        conn.execute(
                            """
                            INSERT INTO job_results (
                                run_id, job, backend, status, target, latest_location,
                                latest_modified_at, size_bytes, age_hours, max_age_hours,
                                reasons_json, integrity_checked, integrity_ok
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                run_id,
                                result.job,
                                result.backend,
                                result.status.value,
                                result.target,
                                None if latest is None else latest.location,
                                None if latest is None else iso_utc(latest.modified_at),
                                None if latest is None else latest.size_bytes,
                                result.age_hours,
                                result.max_age_hours,
                                json.dumps(result.reasons, ensure_ascii=False),
                                1 if result.integrity_checked else 0,
                                None if result.integrity_ok is None else (1 if result.integrity_ok else 0),
                            ),
                        )
                    return run_id
        except (OSError, sqlite3.Error) as exc:
            raise HistoryError(f"cannot write history database: {exc}") from exc

    def recent_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        if limit < 1:
            raise ValueError("limit must be positive")
        try:
            with closing(self._connect()) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
                return [dict(row) for row in rows]
        except (OSError, sqlite3.Error) as exc:
            raise HistoryError(f"cannot read history database: {exc}") from exc
