"""Opt-in generic webhook alerts for unhealthy runs."""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from . import __version__
from .config import WebhookConfig
from .models import RunReport, iso_utc


@dataclass(frozen=True)
class AlertResult:
    sent: bool
    reason: str


class WebhookAlerter:
    """Posts one small JSON payload, once, with a bounded timeout.

    The webhook URL is read from an environment variable and is never logged.
    Delivery errors are collapsed to a generic reason so provider responses
    cannot leak the URL.
    """

    def __init__(
        self,
        config: WebhookConfig,
        *,
        environ: Mapping[str, str] | None = None,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        self.config = config
        self.environ = environ if environ is not None else os.environ
        self.opener = opener or urllib.request.urlopen

    def _payload(self, report: RunReport) -> dict[str, Any]:
        return {
            "source": "backupwatch",
            "version": __version__,
            "event": "unhealthy",
            "generated_at": iso_utc(report.generated_at),
            "exit_code": report.exit_code,
            "counts": report.counts,
            "jobs": [
                {
                    "job": result.job,
                    "backend": result.backend,
                    "status": result.status.value,
                    "age_hours": None if result.age_hours is None else round(result.age_hours, 3),
                    "size_bytes": None if result.latest is None else result.latest.size_bytes,
                    "reasons": list(result.reasons),
                }
                for result in report.results
            ],
        }

    def maybe_send(self, report: RunReport, *, force: bool = False) -> AlertResult:
        if not (self.config.enabled or force):
            return AlertResult(False, "disabled")
        if report.healthy:
            return AlertResult(False, "healthy")
        url = self.environ.get(self.config.url_env)
        if not url:
            return AlertResult(False, "missing_url")

        body = json.dumps(self._payload(report), ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "User-Agent": f"backupwatch/{__version__}",
            },
        )
        try:
            response = self.opener(request, timeout=self.config.timeout_seconds)
        except Exception:
            # Never retry, and never include the exception (which may contain the URL).
            return AlertResult(False, "delivery_failed")
        close = getattr(response, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
        return AlertResult(True, "sent")
