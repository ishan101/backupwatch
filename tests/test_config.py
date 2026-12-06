from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from backupwatch.config import load_config, parse_config
from backupwatch.errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _minimal_job(**overrides):
    job = {
        "name": "job-one",
        "backend": "local",
        "path": "backups",
        "filename_glob": "backup-*.zip",
        "max_age_hours": 24,
    }
    job.update(overrides)
    return job


def _parse(tmp_path, **overrides):
    data = {"jobs": [_minimal_job(**overrides)]}
    return parse_config(data, base_dir=tmp_path)


def test_example_config_loads_all_backends():
    config = load_config(PROJECT_ROOT / "example.yaml")
    assert [job.name for job in config.jobs] == ["nightly-local", "postgres-s3", "files-sftp"]
    assert [job.backend for job in config.jobs] == ["local", "s3", "sftp"]
    assert config.jobs[1].bucket == "example-backups"
    assert config.jobs[2].known_hosts
    assert config.history.enabled is False
    assert config.webhook.enabled is False


def test_relative_paths_resolve_against_config_directory(tmp_path):
    config_file = tmp_path / "nested" / "watch.yaml"
    config_file.parent.mkdir()
    config_file.write_text(
        yaml.safe_dump(
            {
                "history": {"enabled": True, "path": "state/history.db"},
                "jobs": [_minimal_job(path="data/backups")],
            }
        ),
        encoding="utf-8",
    )
    config = load_config(config_file)
    assert config.jobs[0].path == str(tmp_path / "nested" / "data" / "backups")
    assert config.history.path == str(tmp_path / "nested" / "state" / "history.db")


def test_glob_alias_pattern_is_accepted(tmp_path):
    job = _minimal_job()
    job.pop("filename_glob")
    job["pattern"] = "*.tgz"
    config = parse_config({"jobs": [job]}, base_dir=tmp_path)
    assert config.jobs[0].filename_glob == "*.tgz"


def test_multiple_glob_aliases_are_rejected(tmp_path):
    job = _minimal_job(glob="*.zip")
    with pytest.raises(ConfigError, match="only one"):
        parse_config({"jobs": [job]}, base_dir=tmp_path)


def test_unknown_keys_are_rejected(tmp_path):
    job = _minimal_job(typo_field=True)
    with pytest.raises(ConfigError, match="unknown key"):
        parse_config({"jobs": [job]}, base_dir=tmp_path)


def test_duplicate_job_names_are_rejected(tmp_path):
    job = _minimal_job()
    with pytest.raises(ConfigError, match="unique"):
        parse_config({"jobs": [job, dict(job)]}, base_dir=tmp_path)


def test_invalid_backend_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="backend"):
        _parse(tmp_path, backend="ftp")


def test_filename_glob_must_not_be_a_path(tmp_path):
    with pytest.raises(ConfigError, match="filename glob"):
        _parse(tmp_path, filename_glob="nested/*.zip")


def test_integrity_is_local_only(tmp_path):
    with pytest.raises(ConfigError, match="local"):
        _parse(
            tmp_path,
            backend="s3",
            path=None,
            bucket="bucket",
            integrity={"enabled": True},
        )


def test_sftp_requires_agent_or_key(tmp_path):
    with pytest.raises(ConfigError, match="allow_agent"):
        _parse(
            tmp_path,
            backend="sftp",
            path="/backups",
            host="example.test",
            username="backup",
            allow_agent=False,
        )


def test_webhook_timeout_is_bounded(tmp_path):
    with pytest.raises(ConfigError, match="timeout_seconds"):
        parse_config(
            {
                "jobs": [_minimal_job()],
                "alerts": {"webhook": {"enabled": True, "timeout_seconds": 600}},
            },
            base_dir=tmp_path,
        )


def test_invalid_yaml_raises_config_error(tmp_path):
    config_file = tmp_path / "broken.yaml"
    config_file.write_text("jobs: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid YAML"):
        load_config(config_file)


def test_missing_config_file_raises_config_error(tmp_path):
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path / "absent.yaml")


def test_jobs_must_be_non_empty(tmp_path):
    with pytest.raises(ConfigError, match="non-empty"):
        parse_config({"jobs": []}, base_dir=tmp_path)
