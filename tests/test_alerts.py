from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from backupwatch.alerts import WebhookAlerter
from backupwatch.config import WebhookConfig
from backupwatch.models import Candidate, CheckResult, RunReport, Status

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
URL = "https://hooks.example.test/backupwatch?token=super-secret"


class FakeResponse:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, request, timeout):
        self.calls.append((request, timeout))
        return FakeResponse()


def _report(status: Status = Status.OVERDUE) -> RunReport:
    latest = Candidate(
        location="/backups/backup-one.tar.gz",
        size_bytes=100,
        modified_at=NOW - timedelta(hours=30),
    )
    result = CheckResult(
        job="job-one",
        backend="local",
        target="/backups",
        status=status,
        reasons=["newest backup is 30.0h old (max_age_hours 24.0h)"],
        checked_at=NOW,
        latest=latest,
        age_hours=30.0,
        max_age_hours=24.0,
        min_bytes=10,
    )
    return RunReport(generated_at=NOW, results=[result])


def _config(enabled=True, timeout=5.0) -> WebhookConfig:
    return WebhookConfig(enabled=enabled, url_env="BACKUPWATCH_TEST_WEBHOOK", timeout_seconds=timeout)


def test_disabled_does_not_send():
    recorder = Recorder()
    alerter = WebhookAlerter(_config(enabled=False), environ={"BACKUPWATCH_TEST_WEBHOOK": URL}, opener=recorder)
    outcome = alerter.maybe_send(_report())
    assert outcome.sent is False
    assert outcome.reason == "disabled"
    assert recorder.calls == []


def test_enabled_but_missing_url_does_not_send():
    recorder = Recorder()
    alerter = WebhookAlerter(_config(), environ={}, opener=recorder)
    outcome = alerter.maybe_send(_report())
    assert outcome.sent is False
    assert outcome.reason == "missing_url"
    assert recorder.calls == []


def test_healthy_run_does_not_send():
    recorder = Recorder()
    alerter = WebhookAlerter(_config(), environ={"BACKUPWATCH_TEST_WEBHOOK": URL}, opener=recorder)
    outcome = alerter.maybe_send(_report(status=Status.HEALTHY))
    assert outcome.sent is False
    assert outcome.reason == "healthy"
    assert recorder.calls == []


def test_unhealthy_run_sends_one_post_with_bounded_timeout():
    recorder = Recorder()
    alerter = WebhookAlerter(_config(timeout=3.5), environ={"BACKUPWATCH_TEST_WEBHOOK": URL}, opener=recorder)
    outcome = alerter.maybe_send(_report())

    assert outcome.sent is True
    assert outcome.reason == "sent"
    assert len(recorder.calls) == 1
    request, timeout = recorder.calls[0]
    assert request.full_url == URL
    assert request.method == "POST"
    assert timeout == 3.5
    payload = json.loads(request.data.decode("utf-8"))
    assert payload["source"] == "backupwatch"
    assert payload["event"] == "unhealthy"
    assert payload["exit_code"] == 1
    assert payload["jobs"][0]["job"] == "job-one"
    assert payload["jobs"][0]["status"] == "overdue"
    assert "super-secret" not in json.dumps(payload)


def test_force_overrides_disabled_config():
    recorder = Recorder()
    alerter = WebhookAlerter(_config(enabled=False), environ={"BACKUPWATCH_TEST_WEBHOOK": URL}, opener=recorder)
    outcome = alerter.maybe_send(_report(), force=True)
    assert outcome.sent is True
    assert len(recorder.calls) == 1


def test_delivery_failure_is_generic_and_not_retried():
    calls = []

    def failing(request, timeout):
        calls.append((request, timeout))
        raise RuntimeError(f"could not reach {URL}")

    alerter = WebhookAlerter(_config(), environ={"BACKUPWATCH_TEST_WEBHOOK": URL}, opener=failing)
    outcome = alerter.maybe_send(_report())
    assert outcome.sent is False
    assert outcome.reason == "delivery_failed"
    assert len(calls) == 1
