"""Command-line interface for backupwatch."""

from __future__ import annotations

import argparse
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Sequence

from . import __version__
from .alerts import WebhookAlerter
from .checks import run_checks
from .config import AppConfig, load_config
from .demo import create_demo
from .errors import ConfigError, HistoryError
from .history import HistoryStore
from .models import RunReport, format_hours, human_bytes, iso_utc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="backupwatch",
        description=(
            "Read-only backup freshness monitor. It checks whether recent backup "
            "files exist and look plausible; it never creates, restores or deletes backups."
        ),
    )
    parser.add_argument("--version", action="version", version=f"backupwatch {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser(
        "check",
        help="check configured backup jobs",
        description="Run one monitoring pass over the configured jobs.",
    )
    check.add_argument("-c", "--config", help="path to the YAML configuration file")
    check.add_argument(
        "--format",
        choices=("table", "json"),
        default="table",
        help="output format (default: table)",
    )
    check.add_argument(
        "--demo",
        action="store_true",
        help="generate temporary local fixtures and check the built-in demo",
    )
    check.add_argument(
        "--webhook",
        action="store_true",
        help="opt in to the configured webhook even if alerts.webhook.enabled is false",
    )
    check.add_argument(
        "--no-history",
        action="store_true",
        help="skip writing the optional SQLite history for this run",
    )

    demo = subparsers.add_parser(
        "demo",
        help="write local demo fixtures and a demo config",
        description="Generate synthetic backup files and a matching YAML config.",
    )
    demo.add_argument(
        "--dir",
        default="backupwatch-demo",
        help="destination directory (default: ./backupwatch-demo)",
    )
    demo.add_argument("--force", action="store_true", help="write into a non-empty directory")
    return parser


def _cell(value: str, width: int, limit: int | None = None) -> str:
    if limit is not None and len(value) > limit:
        value = value[: max(0, limit - 3)] + "..."
    return value.ljust(width)


def format_table(report: RunReport) -> str:
    headers = ["JOB", "STATUS", "BACKEND", "MODIFIED_UTC", "AGE", "SIZE", "LATEST", "REASONS"]
    limits = [None, None, None, None, None, None, 70, 100]
    rows: list[list[str]] = []
    for result in report.results:
        latest = result.latest
        rows.append(
            [
                result.job,
                result.status.value,
                result.backend,
                "-" if latest is None else iso_utc(latest.modified_at),
                "-" if result.age_hours is None else format_hours(result.age_hours),
                "-" if latest is None else human_bytes(latest.size_bytes),
                "-" if latest is None else latest.location,
                "; ".join(result.reasons) if result.reasons else "-",
            ]
        )

    widths = [len(header) for header in headers]
    for row in rows:
        for index, value in enumerate(row):
            text = value
            limit = limits[index]
            if limit is not None and len(text) > limit:
                text = text[: max(0, limit - 3)] + "..."
            widths[index] = max(widths[index], len(text))

    lines = ["  ".join(_cell(header, widths[i]) for i, header in enumerate(headers)).rstrip()]
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        lines.append(
            "  ".join(_cell(value, widths[i], limits[i]) for i, value in enumerate(row)).rstrip()
        )
    return "\n".join(lines)


def _warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def _execute(
    config: AppConfig,
    args: argparse.Namespace,
    *,
    now: datetime | None,
    demo_mode: bool,
    demo_alerter: WebhookAlerter | None,
) -> RunReport:
    report = run_checks(config, now=now)

    if config.history.enabled and not args.no_history:
        try:
            HistoryStore(config.history.path).record(report)
        except HistoryError as exc:
            _warn(str(exc))

    alerter: WebhookAlerter | None = None
    if demo_mode:
        if args.webhook:
            _warn("webhook alerts are disabled in --demo mode")
        alerter = demo_alerter
        force = True
    elif config.webhook.enabled or args.webhook:
        alerter = WebhookAlerter(config.webhook)
        force = bool(args.webhook)

    if alerter is not None:
        outcome = alerter.maybe_send(report, force=force)
        if outcome.reason == "missing_url":
            _warn(
                "webhook enabled but its URL environment variable is not set; "
                "no alert was sent"
            )
        elif outcome.reason == "delivery_failed":
            _warn("webhook delivery failed; no retry was attempted")

    return report


def _print_report(report: RunReport, output_format: str) -> None:
    if output_format == "json":
        import json

        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(format_table(report))


def _run_check(
    args: argparse.Namespace,
    *,
    now: datetime | None,
    demo_alerter: WebhookAlerter | None,
) -> int:
    if args.demo:
        if args.config:
            print("error: --demo and --config cannot be used together", file=sys.stderr)
            return 2
        with tempfile.TemporaryDirectory(prefix="backupwatch-demo-") as tmp:
            try:
                config_path = create_demo(Path(tmp), now=now)
                config = load_config(config_path)
            except (ConfigError, OSError) as exc:
                print(f"error: could not build demo fixtures: {exc}", file=sys.stderr)
                return 2
            report = _execute(
                config,
                args,
                now=now,
                demo_mode=True,
                demo_alerter=demo_alerter,
            )
            _print_report(report, args.format)
            return report.exit_code

    if not args.config:
        print("error: --config is required unless --demo is used", file=sys.stderr)
        return 2
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = _execute(
        config,
        args,
        now=now,
        demo_mode=False,
        demo_alerter=None,
    )
    _print_report(report, args.format)
    return report.exit_code


def _run_demo_command(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve(strict=False)
    if target.exists():
        if not target.is_dir():
            print(f"error: demo destination is not a directory: {target}", file=sys.stderr)
            return 2
        if any(target.iterdir()) and not args.force:
            print(
                f"error: demo destination is not empty: {target} (use --force)",
                file=sys.stderr,
            )
            return 2
    try:
        config_path = create_demo(target)
    except OSError as exc:
        print(f"error: could not write demo fixtures: {exc}", file=sys.stderr)
        return 2

    print(f"Demo fixtures written to: {target}")
    print(f"Demo config: {config_path}")
    print(f"Run: backupwatch check --config \"{config_path}\"")
    print(f"JSON: backupwatch check --config \"{config_path}\" --format json")
    return 0


def _normalise_argv(argv: list[str]) -> list[str]:
    # Allow both `backupwatch check --config x` and `backupwatch --config x`.
    if argv and argv[0] in {"check", "demo", "-h", "--help", "--version"}:
        return argv
    return ["check", *argv]


def main(
    argv: Sequence[str] | None = None,
    *,
    now: datetime | None = None,
    demo_alerter: WebhookAlerter | None = None,
) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if not raw:
        build_parser().print_help()
        return 0
    parser = build_parser()
    args = parser.parse_args(_normalise_argv(raw))
    if args.command == "demo":
        return _run_demo_command(args)
    return _run_check(args, now=now, demo_alerter=demo_alerter)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
