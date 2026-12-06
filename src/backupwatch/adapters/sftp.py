"""SFTP adapter with strict host-key verification."""

from __future__ import annotations

import fnmatch
import posixpath
import stat
from datetime import datetime
from pathlib import Path
from typing import Any

import paramiko

from ..config import Job
from ..errors import BackendError, NotFoundError
from ..models import UTC, Candidate, safe_error_text


class SFTPAdapter:
    """Lists files on an SFTP server.

    Unknown host keys are always rejected. The adapter loads a known_hosts file
    and installs ``paramiko.RejectPolicy``; it never uses AutoAddPolicy. The SFTP
    protocol returns a directory listing in one remote response, so entries are
    iterated after that single listing call (there is no server-side paging
    primitive in SFTP).
    """

    def __init__(self, job: Job, *, ssh_client_factory: Any | None = None) -> None:
        self.job = job
        self._ssh_client_factory = ssh_client_factory or paramiko.SSHClient

    def _load_private_key(self) -> Any | None:
        if not self.job.key_file:
            return None
        key_path = Path(self.job.key_file)
        if not key_path.is_file():
            raise BackendError(f"SFTP private key file does not exist: {key_path}")
        try:
            return paramiko.PKey.from_path(str(key_path))
        except Exception as exc:  # malformed/encrypted key; never include its contents
            raise BackendError(
                f"cannot load SFTP private key ({type(exc).__name__}); "
                "an unencrypted key readable by this process is required"
            ) from exc

    def list_files(self) -> list[Candidate]:
        known_hosts = Path(self.job.known_hosts or "")
        if not known_hosts.is_file():
            raise BackendError(
                f"SFTP known_hosts file not found ({known_hosts}); refusing to connect "
                "without host-key verification"
            )

        client = self._ssh_client_factory()
        sftp = None
        try:
            client.load_host_keys(str(known_hosts))
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
            pkey = self._load_private_key()
            client.connect(
                hostname=self.job.host,
                port=self.job.port,
                username=self.job.username,
                pkey=pkey,
                allow_agent=self.job.allow_agent,
                look_for_keys=False,
                timeout=self.job.timeout_seconds,
            )
            sftp = client.open_sftp()
            try:
                attrs = sftp.listdir_attr(self.job.path or ".")
            except OSError as exc:
                errno = getattr(exc, "errno", None)
                if errno == 2 or isinstance(exc, FileNotFoundError):
                    raise NotFoundError(
                        f"SFTP backup path does not exist: {self.job.path}"
                    ) from exc
                if errno == 13 or isinstance(exc, PermissionError):
                    raise BackendError(
                        f"permission denied listing SFTP path: {self.job.path}"
                    ) from exc
                raise BackendError(
                    f"cannot list SFTP path {self.job.path}: {safe_error_text(exc)}"
                ) from exc

            candidates: list[Candidate] = []
            for attr in attrs:
                name = attr.filename
                if name in (".", "..") or not fnmatch.fnmatchcase(name, self.job.filename_glob):
                    continue
                mode = getattr(attr, "st_mode", None)
                if mode is not None and not stat.S_ISREG(mode):
                    continue
                candidates.append(
                    Candidate(
                        location=f"sftp://{self.job.host}{posixpath.join(self.job.path or '.', name)}",
                        size_bytes=int(attr.st_size),
                        modified_at=datetime.fromtimestamp(int(attr.st_mtime), tz=UTC),
                    )
                )
            return candidates
        except (BackendError, NotFoundError):
            raise
        except paramiko.SSHException as exc:
            raise BackendError(f"SFTP connection or host-key verification failed: {safe_error_text(exc)}") from exc
        except OSError as exc:
            raise BackendError(f"SFTP connection failed: {safe_error_text(exc)}") from exc
        finally:
            if sftp is not None:
                try:
                    sftp.close()
                except Exception:
                    pass
            try:
                client.close()
            except Exception:
                pass
