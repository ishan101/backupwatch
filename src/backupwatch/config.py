"""YAML configuration loading and validation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .errors import ConfigError

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_BACKENDS = {"local", "s3", "sftp"}


@dataclass(frozen=True)
class IntegrityConfig:
    enabled: bool = False
    type: str = "zip"
    max_members: int = 10_000
    max_uncompressed_bytes: int = 512 * 1024 * 1024
    max_archive_bytes: int = 256 * 1024 * 1024


@dataclass(frozen=True)
class WebhookConfig:
    enabled: bool = False
    url_env: str = "BACKUPWATCH_WEBHOOK_URL"
    timeout_seconds: float = 10.0


@dataclass(frozen=True)
class HistoryConfig:
    enabled: bool = False
    path: str = "backupwatch-history.db"


@dataclass(frozen=True)
class Job:
    name: str
    backend: str
    filename_glob: str
    max_age_hours: float
    path: str | None = None
    bucket: str | None = None
    prefix: str = ""
    region: str | None = None
    endpoint_url: str | None = None
    host: str | None = None
    port: int = 22
    username: str | None = None
    known_hosts: str | None = None
    key_file: str | None = None
    allow_agent: bool = True
    timeout_seconds: float = 15.0
    min_bytes: int = 0
    baseline_bytes: int | None = None
    integrity: IntegrityConfig = field(default_factory=IntegrityConfig)

    @property
    def target(self) -> str:
        """A non-secret display target. Credentials are never included."""
        if self.backend == "local":
            return self.path or ""
        if self.backend == "s3":
            prefix = self.prefix.rstrip("/")
            return f"s3://{self.bucket}/{prefix}" if prefix else f"s3://{self.bucket}"
        if self.backend == "sftp":
            return f"sftp://{self.host}{self.path}"
        return self.backend


@dataclass(frozen=True)
class AppConfig:
    jobs: list[Job]
    history: HistoryConfig = field(default_factory=HistoryConfig)
    webhook: WebhookConfig = field(default_factory=WebhookConfig)
    source_path: str | None = None


def _fail(message: str) -> None:
    raise ConfigError(message)


def _as_mapping(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(f"{where} must be a mapping")
    return value


def _check_keys(mapping: dict[str, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(set(mapping) - allowed)
    if unknown:
        _fail(f"{where} has unknown key(s): {', '.join(unknown)}")


def _string(value: Any, where: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        _fail(f"{where} must be a string")
    value = value.strip()
    if not value and not allow_empty:
        _fail(f"{where} must not be empty")
    return value


def _number(value: Any, where: str, *, minimum: float | None = None, maximum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(f"{where} must be a number")
    result = float(value)
    if minimum is not None and result < minimum:
        _fail(f"{where} must be >= {minimum:g}")
    if maximum is not None and result > maximum:
        _fail(f"{where} must be <= {maximum:g}")
    return result


def _integer(value: Any, where: str, *, minimum: int | None = None, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(f"{where} must be an integer")
    if minimum is not None and value < minimum:
        _fail(f"{where} must be >= {minimum}")
    if maximum is not None and value > maximum:
        _fail(f"{where} must be <= {maximum}")
    return value


def _boolean(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        _fail(f"{where} must be true or false")
    return value


def _resolve_path(value: str, base_dir: Path) -> str:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    return str(path.resolve(strict=False))


def _parse_integrity(value: Any, where: str, backend: str) -> IntegrityConfig:
    mapping = _as_mapping(value, where)
    _check_keys(
        mapping,
        {"enabled", "type", "max_members", "max_uncompressed_bytes", "max_archive_bytes"},
        where,
    )
    enabled = _boolean(mapping.get("enabled", False), f"{where}.enabled")
    kind = _string(mapping.get("type", "zip"), f"{where}.type").lower()
    if kind != "zip":
        _fail(f"{where}.type must be 'zip' (the only supported integrity check)")
    if enabled and backend != "local":
        _fail(f"{where}.enabled is only supported for backend 'local'")
    return IntegrityConfig(
        enabled=enabled,
        type=kind,
        max_members=_integer(
            mapping.get("max_members", 10_000), f"{where}.max_members", minimum=1
        ),
        max_uncompressed_bytes=_integer(
            mapping.get("max_uncompressed_bytes", 512 * 1024 * 1024),
            f"{where}.max_uncompressed_bytes",
            minimum=1,
        ),
        max_archive_bytes=_integer(
            mapping.get("max_archive_bytes", 256 * 1024 * 1024),
            f"{where}.max_archive_bytes",
            minimum=1,
        ),
    )


def _parse_job(value: Any, index: int, base_dir: Path) -> Job:
    where = f"jobs[{index}]"
    mapping = _as_mapping(value, where)
    allowed = {
        "name",
        "backend",
        "path",
        "bucket",
        "prefix",
        "region",
        "endpoint_url",
        "filename_glob",
        "glob",
        "pattern",
        "max_age_hours",
        "min_bytes",
        "baseline_bytes",
        "host",
        "port",
        "username",
        "known_hosts",
        "key_file",
        "allow_agent",
        "timeout_seconds",
        "integrity",
    }
    _check_keys(mapping, allowed, where)

    name = _string(mapping.get("name"), f"{where}.name")
    if not _NAME_RE.match(name):
        _fail(f"{where}.name may contain only letters, digits, dots, underscores and hyphens")
    backend = _string(mapping.get("backend"), f"{where}.backend").lower()
    if backend not in _BACKENDS:
        _fail(f"{where}.backend must be one of: local, s3, sftp")

    glob_keys = [key for key in ("filename_glob", "glob", "pattern") if key in mapping]
    if not glob_keys:
        _fail(f"{where}.filename_glob is required")
    if len(glob_keys) > 1:
        _fail(f"{where} must use only one of filename_glob/glob/pattern")
    filename_glob = _string(mapping[glob_keys[0]], f"{where}.{glob_keys[0]}")
    if "/" in filename_glob or "\\" in filename_glob:
        _fail(f"{where}.{glob_keys[0]} must be a filename glob, not a path")

    max_age_hours = _number(mapping.get("max_age_hours"), f"{where}.max_age_hours", minimum=0.001)
    min_bytes = _integer(mapping.get("min_bytes", 0), f"{where}.min_bytes", minimum=0)
    baseline_bytes = mapping.get("baseline_bytes")
    if baseline_bytes is not None:
        baseline_bytes = _integer(baseline_bytes, f"{where}.baseline_bytes", minimum=0)

    integrity = _parse_integrity(mapping.get("integrity", {}), f"{where}.integrity", backend)

    common = dict(
        name=name,
        backend=backend,
        filename_glob=filename_glob,
        max_age_hours=max_age_hours,
        min_bytes=min_bytes,
        baseline_bytes=baseline_bytes,
        integrity=integrity,
    )

    if backend == "local":
        path = _resolve_path(_string(mapping.get("path"), f"{where}.path"), base_dir)
        return Job(path=path, **common)

    if backend == "s3":
        bucket = _string(mapping.get("bucket"), f"{where}.bucket")
        prefix = _string(mapping.get("prefix", ""), f"{where}.prefix", allow_empty=True)
        region = mapping.get("region")
        if region is not None:
            region = _string(region, f"{where}.region")
        endpoint_url = mapping.get("endpoint_url")
        if endpoint_url is not None:
            endpoint_url = _string(endpoint_url, f"{where}.endpoint_url")
        return Job(
            bucket=bucket,
            prefix=prefix,
            region=region,
            endpoint_url=endpoint_url,
            **common,
        )

    # sftp
    host = _string(mapping.get("host"), f"{where}.host")
    username = _string(mapping.get("username"), f"{where}.username")
    path = _string(mapping.get("path"), f"{where}.path")
    port = _integer(mapping.get("port", 22), f"{where}.port", minimum=1, maximum=65535)
    allow_agent = _boolean(mapping.get("allow_agent", True), f"{where}.allow_agent")
    key_file_raw = mapping.get("key_file")
    key_file = None
    if key_file_raw is not None:
        key_file = _resolve_path(_string(key_file_raw, f"{where}.key_file"), base_dir)
    if not allow_agent and key_file is None:
        _fail(f"{where} needs allow_agent: true or an explicit key_file")
    known_hosts = _resolve_path(
        _string(mapping.get("known_hosts", "~/.ssh/known_hosts"), f"{where}.known_hosts"),
        base_dir,
    )
    timeout_seconds = _number(
        mapping.get("timeout_seconds", 15.0),
        f"{where}.timeout_seconds",
        minimum=0.1,
        maximum=120.0,
    )
    return Job(
        host=host,
        port=port,
        username=username,
        path=path,
        known_hosts=known_hosts,
        key_file=key_file,
        allow_agent=allow_agent,
        timeout_seconds=timeout_seconds,
        **common,
    )


def _parse_history(value: Any, base_dir: Path) -> HistoryConfig:
    mapping = _as_mapping(value, "history")
    _check_keys(mapping, {"enabled", "path"}, "history")
    enabled = _boolean(mapping.get("enabled", False), "history.enabled")
    path = _resolve_path(_string(mapping.get("path", "backupwatch-history.db"), "history.path"), base_dir)
    return HistoryConfig(enabled=enabled, path=path)


def _parse_webhook(value: Any) -> WebhookConfig:
    mapping = _as_mapping(value, "alerts.webhook")
    _check_keys(mapping, {"enabled", "url_env", "timeout_seconds"}, "alerts.webhook")
    enabled = _boolean(mapping.get("enabled", False), "alerts.webhook.enabled")
    url_env = _string(mapping.get("url_env", "BACKUPWATCH_WEBHOOK_URL"), "alerts.webhook.url_env")
    if not _ENV_RE.match(url_env):
        _fail("alerts.webhook.url_env must be a valid environment variable name")
    timeout_seconds = _number(
        mapping.get("timeout_seconds", 10.0),
        "alerts.webhook.timeout_seconds",
        minimum=0.1,
        maximum=60.0,
    )
    return WebhookConfig(enabled=enabled, url_env=url_env, timeout_seconds=timeout_seconds)


def parse_config(data: Any, *, base_dir: Path | str | None = None, source_path: str | None = None) -> AppConfig:
    """Validate a decoded YAML mapping into an AppConfig."""
    base = Path(base_dir) if base_dir is not None else Path.cwd()
    mapping = _as_mapping(data, "configuration")
    _check_keys(mapping, {"version", "jobs", "history", "alerts"}, "configuration")

    if "version" in mapping and mapping["version"] not in (1, "1"):
        _fail("configuration.version must be 1")

    jobs_raw = mapping.get("jobs")
    if not isinstance(jobs_raw, list) or not jobs_raw:
        _fail("configuration.jobs must be a non-empty list")
    jobs = [_parse_job(item, index, base) for index, item in enumerate(jobs_raw)]
    names = [job.name for job in jobs]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        _fail(f"job names must be unique; duplicated: {', '.join(duplicates)}")

    history = _parse_history(mapping.get("history", {}), base)

    alerts_raw = mapping.get("alerts", {})
    alerts = _as_mapping(alerts_raw, "alerts")
    _check_keys(alerts, {"webhook"}, "alerts")
    webhook = _parse_webhook(alerts.get("webhook", {}))

    return AppConfig(jobs=jobs, history=history, webhook=webhook, source_path=source_path)


def load_config(path: str | Path) -> AppConfig:
    """Read and validate a YAML configuration file."""
    config_path = Path(path).expanduser()
    try:
        text = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read config file {config_path}: {exc.strerror or exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {config_path}: {exc}") from exc
    if data is None:
        raise ConfigError(f"config file {config_path} is empty")
    return parse_config(
        data,
        base_dir=config_path.parent,
        source_path=str(config_path.resolve(strict=False)),
    )
