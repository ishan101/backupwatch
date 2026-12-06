"""Local directory adapter."""

from __future__ import annotations

import fnmatch
import os
from datetime import datetime
from pathlib import Path

from ..config import Job
from ..errors import BackendError, NotFoundError
from ..models import UTC, Candidate, safe_error_text


class LocalAdapter:
    def __init__(self, job: Job) -> None:
        self.job = job

    def list_files(self) -> list[Candidate]:
        root = Path(self.job.path or "")
        if not root.exists():
            raise NotFoundError(f"backup path does not exist: {root}")
        if not root.is_dir():
            raise BackendError(f"backup path is not a directory: {root}")

        candidates: list[Candidate] = []
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    if not fnmatch.fnmatchcase(entry.name, self.job.filename_glob):
                        continue
                    try:
                        if not entry.is_file():
                            continue
                        stat = entry.stat()
                    except OSError as exc:
                        raise BackendError(
                            f"cannot inspect {root / entry.name}: {safe_error_text(exc)}"
                        ) from exc
                    candidates.append(
                        Candidate(
                            location=str(Path(entry.path)),
                            size_bytes=stat.st_size,
                            modified_at=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                        )
                    )
        except PermissionError as exc:
            raise BackendError(f"permission denied while listing local backup path: {root}") from exc
        except OSError as exc:
            raise BackendError(
                f"cannot list local backup path {root}: {safe_error_text(exc)}"
            ) from exc
        return candidates
