"""Core data models, status values and UTC helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable

UTC = timezone.utc

_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(password|passwd|secret|token|access[_-]?key|secret[_-]?key|signature)\s*[=:]\s*\S+"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bASIA[0-9A-Z]{16}\b"),
)
_URL_PATTERN = re.compile(r"\b(?:https?|sftp)://[^\s\"']+", re.IGNORECASE)


def as_utc(value: datetime) -> datetime:
    """Return an aware UTC datetime. Naive values are interpreted as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso_utc(value: datetime) -> str:
    return as_utc(value).isoformat().replace("+00:00", "Z")


def safe_error_text(exc: BaseException, limit: int = 300) -> str:
    """Produce a short, credential-free description of an error.

    Provider exceptions occasionally echo request URLs or credentials. We never
    need either for a monitoring result, so both are removed before display.
    """
    text = f"{type(exc).__name__}: {exc}"
    text = _URL_PATTERN.sub("<redacted-url>", text)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("<redacted-secret>", text)
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text


def human_bytes(value: int) -> str:
    if value < 1024:
        return f"{value} B"
    units = ("KiB", "MiB", "GiB", "TiB", "PiB")
    size = float(value)
    for unit in units:
        size /= 1024.0
        if size < 1024.0 or unit == units[-1]:
            return f"{size:.1f} {unit}"
    return f"{value} B"


def format_hours(value: float) -> str:
    return f"{value:.1f}h"


class Status(str, Enum):
    HEALTHY = "healthy"
    OVERDUE = "overdue"
    SUSPICIOUS_SIZE = "suspicious_size"
    MISSING = "missing"
    CHECK_ERROR = "check_error"
    # An optional local ZIP integrity check failed. This is a data problem, not
    # an operational check error, so it exits 1 rather than 2.
    INTEGRITY_FAILED = "integrity_failed"

    @property
    def is_healthy(self) -> bool:
        return self is Status.HEALTHY


# Lower index wins when one job has several applicable findings. All findings
# remain in CheckResult.reasons regardless of which status is primary.
STATUS_PRECEDENCE: tuple[Status, ...] = (
    Status.CHECK_ERROR,
    Status.MISSING,
    Status.INTEGRITY_FAILED,
    Status.OVERDUE,
    Status.SUSPICIOUS_SIZE,
    Status.HEALTHY,
)


def primary_status(statuses: Iterable[Status]) -> Status:
    found = set(statuses)
    for candidate in STATUS_PRECEDENCE:
        if candidate in found:
            return candidate
    return Status.HEALTHY


@dataclass(frozen=True)
class Candidate:
    """A backup file discovered by an adapter."""

    location: str
    size_bytes: int
    modified_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "modified_at", as_utc(self.modified_at))

    def age_hours(self, now: datetime) -> float:
        return (as_utc(now) - self.modified_at).total_seconds() / 3600.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "location": self.location,
            "size_bytes": self.size_bytes,
            "modified_at": iso_utc(self.modified_at),
        }


@dataclass
class CheckResult:
    job: str
    backend: str
    target: str
    status: Status
    reasons: list[str]
    checked_at: datetime
    latest: Candidate | None = None
    age_hours: float | None = None
    max_age_hours: float | None = None
    min_bytes: int | None = None
    baseline_bytes: int | None = None
    integrity_checked: bool = False
    integrity_ok: bool | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def healthy(self) -> bool:
        return self.status.is_healthy

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "job": self.job,
            "backend": self.backend,
            "target": self.target,
            "status": self.status.value,
            "healthy": self.healthy,
            "checked_at": iso_utc(self.checked_at),
            "age_hours": None if self.age_hours is None else round(self.age_hours, 3),
            "max_age_hours": self.max_age_hours,
            "size_bytes": None if self.latest is None else self.latest.size_bytes,
            "min_bytes": self.min_bytes,
            "baseline_bytes": self.baseline_bytes,
            "latest": None if self.latest is None else self.latest.to_dict(),
            "reasons": list(self.reasons),
            "integrity_checked": self.integrity_checked,
            "integrity_ok": self.integrity_ok,
        }
        if self.extra:
            payload["extra"] = dict(self.extra)
        return payload


@dataclass
class RunReport:
    generated_at: datetime
    results: list[CheckResult]

    @property
    def healthy(self) -> bool:
        return all(result.healthy for result in self.results)

    @property
    def has_check_error(self) -> bool:
        return any(result.status is Status.CHECK_ERROR for result in self.results)

    @property
    def exit_code(self) -> int:
        if self.has_check_error:
            return 2
        return 0 if self.healthy else 1

    @property
    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for result in self.results:
            counts[result.status.value] = counts.get(result.status.value, 0) + 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": "backupwatch",
            "generated_at": iso_utc(self.generated_at),
            "healthy": self.healthy,
            "exit_code": self.exit_code,
            "counts": self.counts,
            "results": [result.to_dict() for result in self.results],
        }
