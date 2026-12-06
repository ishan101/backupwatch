from __future__ import annotations

import stat
from datetime import timedelta
from types import SimpleNamespace

import paramiko
import pytest

from backupwatch.adapters.sftp import SFTPAdapter
from backupwatch.checks import check_job
from backupwatch.config import Job
from backupwatch.errors import BackendError
from backupwatch.models import Status

HOST = "backup.example.test"


class FakeSFTP:
    def __init__(self, attrs, listing_error: Exception | None):
        self.attrs = attrs
        self.listing_error = listing_error
        self.listed_path = None
        self.closed = False

    def listdir_attr(self, path):
        self.listed_path = path
        if self.listing_error:
            raise self.listing_error
        return self.attrs

    def close(self):
        self.closed = True


class FakeSSHClient:
    def __init__(self, attrs, listing_error):
        self.host_keys = paramiko.HostKeys()
        self.policy = None
        self.connected = False
        self.connect_kwargs = None
        self.closed = False
        self.sftp = FakeSFTP(attrs, listing_error)
        self.known_hosts_path = None
        self._log = lambda *args, **kwargs: None

    def load_host_keys(self, filename):
        self.known_hosts_path = filename
        self.host_keys.load(filename)

    def set_missing_host_key_policy(self, policy):
        self.policy = policy

    def connect(self, **kwargs):
        self.connect_kwargs = kwargs
        hostname = kwargs["hostname"]
        keys = self.host_keys.lookup(hostname)
        if not keys:
            self.policy.missing_host_key(self, hostname, paramiko.RSAKey.generate(1024))
        self.connected = True

    def open_sftp(self):
        assert self.connected
        return self.sftp

    def close(self):
        self.closed = True


def _sftp_job(tmp_path, known_hosts, **overrides) -> Job:
    values = dict(
        name="sftp-job",
        backend="sftp",
        host=HOST,
        port=22,
        username="backupwatch",
        path="/srv/backups",
        filename_glob="backup-*.tar.gz",
        max_age_hours=24,
        min_bytes=1,
        known_hosts=str(known_hosts),
        allow_agent=True,
    )
    values.update(overrides)
    return Job(**values)


def _write_known_hosts(path, host=HOST):
    key = paramiko.RSAKey.generate(2048)
    path.write_text(f"{host} {key.get_name()} {key.get_base64()}\n", encoding="utf-8")
    return key


def _factory(attrs=None, listing_error=None):
    holder = {}

    def factory():
        client = FakeSSHClient(attrs or [], listing_error)
        holder["client"] = client
        return client

    return factory, holder


def _attr(name, size, mtime, mode=None):
    return SimpleNamespace(
        filename=name,
        st_size=size,
        st_mtime=mtime,
        st_mode=stat.S_IFREG | 0o644 if mode is None else mode,
    )


def test_sftp_lists_files_and_verifies_host_key(tmp_path, fixed_now):
    known_hosts = tmp_path / "known_hosts"
    _write_known_hosts(known_hosts)
    old_ts = int((fixed_now - timedelta(hours=10)).timestamp())
    new_ts = int((fixed_now - timedelta(hours=1)).timestamp())
    attrs = [
        _attr("backup-old.tar.gz", 100, old_ts),
        _attr("backup-new.tar.gz", 200, new_ts),
        _attr("notes.txt", 10, new_ts),
        _attr("subdir", 0, new_ts, mode=stat.S_IFDIR | 0o755),
    ]
    factory, holder = _factory(attrs)
    job = _sftp_job(tmp_path, known_hosts)
    adapter = SFTPAdapter(job, ssh_client_factory=factory)

    candidates = adapter.list_files()
    assert {candidate.location for candidate in candidates} == {
        f"sftp://{HOST}/srv/backups/backup-old.tar.gz",
        f"sftp://{HOST}/srv/backups/backup-new.tar.gz",
    }
    assert all(candidate.modified_at.tzinfo is not None for candidate in candidates)

    client = holder["client"]
    assert isinstance(client.policy, paramiko.RejectPolicy)
    assert client.known_hosts_path == str(known_hosts)
    assert client.connected
    assert client.closed and client.sftp.closed
    assert client.connect_kwargs["hostname"] == HOST
    assert client.connect_kwargs["username"] == "backupwatch"
    assert client.connect_kwargs["allow_agent"] is True
    assert client.connect_kwargs["look_for_keys"] is False
    assert client.connect_kwargs["pkey"] is None

    result = check_job(job, now=fixed_now, adapter=adapter)
    assert result.status is Status.HEALTHY
    assert result.latest.location.endswith("backup-new.tar.gz")


def test_sftp_unknown_host_is_rejected_strictly(tmp_path, fixed_now):
    known_hosts = tmp_path / "known_hosts"
    _write_known_hosts(known_hosts, host="different.example.test")
    factory, holder = _factory([_attr("backup-one.tar.gz", 10, int(fixed_now.timestamp()))])
    job = _sftp_job(tmp_path, known_hosts)
    adapter = SFTPAdapter(job, ssh_client_factory=factory)

    with pytest.raises(BackendError, match="host-key verification failed"):
        adapter.list_files()
    assert holder["client"].connected is False
    assert holder["client"].closed is True


def test_sftp_refuses_to_connect_without_known_hosts(tmp_path, fixed_now):
    factory, holder = _factory()
    job = _sftp_job(tmp_path, tmp_path / "absent_known_hosts")
    adapter = SFTPAdapter(job, ssh_client_factory=factory)

    with pytest.raises(BackendError, match="known_hosts"):
        adapter.list_files()
    assert holder == {}


def test_sftp_explicit_key_file_is_passed(tmp_path, fixed_now):
    known_hosts = tmp_path / "known_hosts"
    _write_known_hosts(known_hosts)
    key = paramiko.RSAKey.generate(2048)
    key_path = tmp_path / "id_rsa"
    key.write_private_key_file(str(key_path))
    factory, holder = _factory([_attr("backup-one.tar.gz", 10, int(fixed_now.timestamp()))])
    job = _sftp_job(
        tmp_path,
        known_hosts,
        key_file=str(key_path),
        allow_agent=False,
    )
    SFTPAdapter(job, ssh_client_factory=factory).list_files()

    captured = holder["client"].connect_kwargs
    assert captured["pkey"] is not None
    assert captured["pkey"].get_name() == "ssh-rsa"
    assert captured["allow_agent"] is False


def test_sftp_missing_key_file_is_check_error(tmp_path, fixed_now):
    known_hosts = tmp_path / "known_hosts"
    _write_known_hosts(known_hosts)
    factory, _ = _factory()
    job = _sftp_job(tmp_path, known_hosts, key_file=str(tmp_path / "absent_key"))
    adapter = SFTPAdapter(job, ssh_client_factory=factory)
    result = check_job(job, now=fixed_now, adapter=adapter)
    assert result.status is Status.CHECK_ERROR
    assert "private key file does not exist" in result.reasons[0]


def test_sftp_permission_error_becomes_check_error(tmp_path, fixed_now):
    known_hosts = tmp_path / "known_hosts"
    _write_known_hosts(known_hosts)
    factory, _ = _factory(listing_error=PermissionError(13, "Permission denied"))
    job = _sftp_job(tmp_path, known_hosts)
    result = check_job(job, now=fixed_now, adapter=SFTPAdapter(job, ssh_client_factory=factory))
    assert result.status is Status.CHECK_ERROR
    assert "permission denied" in result.reasons[0].lower()


def test_sftp_missing_remote_path_is_missing(tmp_path, fixed_now):
    known_hosts = tmp_path / "known_hosts"
    _write_known_hosts(known_hosts)
    factory, _ = _factory(listing_error=FileNotFoundError(2, "No such file"))
    job = _sftp_job(tmp_path, known_hosts)
    result = check_job(job, now=fixed_now, adapter=SFTPAdapter(job, ssh_client_factory=factory))
    assert result.status is Status.MISSING


def test_sftp_other_oserror_is_check_error(tmp_path, fixed_now):
    known_hosts = tmp_path / "known_hosts"
    _write_known_hosts(known_hosts)
    factory, _ = _factory(listing_error=OSError(5, "Input/output error"))
    job = _sftp_job(tmp_path, known_hosts)
    result = check_job(job, now=fixed_now, adapter=SFTPAdapter(job, ssh_client_factory=factory))
    assert result.status is Status.CHECK_ERROR
    assert "cannot list SFTP path" in result.reasons[0]
