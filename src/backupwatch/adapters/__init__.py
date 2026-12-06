"""Adapter construction."""

from __future__ import annotations

from ..config import Job
from .base import BackupAdapter, select_latest

__all__ = ["BackupAdapter", "build_adapter", "select_latest"]


def build_adapter(job: Job, **kwargs):
    """Build the adapter for a job. Tests may inject provider clients."""
    if job.backend == "local":
        from .local import LocalAdapter

        return LocalAdapter(job)
    if job.backend == "s3":
        from .s3 import S3Adapter

        return S3Adapter(
            job,
            session=kwargs.get("session"),
            client=kwargs.get("client"),
        )
    if job.backend == "sftp":
        from .sftp import SFTPAdapter

        return SFTPAdapter(job, ssh_client_factory=kwargs.get("ssh_client_factory"))
    raise ValueError(f"unsupported backend: {job.backend}")
