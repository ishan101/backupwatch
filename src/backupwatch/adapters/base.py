"""Adapter interface and shared selection logic."""

from __future__ import annotations

from typing import Protocol

from ..models import Candidate


class BackupAdapter(Protocol):
    def list_files(self) -> list[Candidate]:
        """Return candidate backup files. Must not mutate the source."""


def select_latest(candidates: list[Candidate]) -> Candidate | None:
    """Select the most recently modified candidate, with a stable tie-break."""
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item.modified_at, item.location))
