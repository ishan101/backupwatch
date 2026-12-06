"""Optional, read-only ZIP integrity verification."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

from .config import IntegrityConfig
from .errors import IntegrityError
from .models import human_bytes


@dataclass(frozen=True)
class ZipVerification:
    members: int
    uncompressed_bytes: int
    archive_bytes: int


def verify_zip(path: str, config: IntegrityConfig) -> ZipVerification:
    """Run ``ZipFile.testzip`` in read-only mode after enforcing size limits.

    This detects corrupt ZIP members and bad CRCs. It does not test that a
    backup can be restored, nor does it validate application-level contents.
    """
    archive = Path(path)
    try:
        archive_bytes = archive.stat().st_size
    except OSError as exc:
        raise IntegrityError(f"cannot stat ZIP archive: {exc.strerror or exc}") from exc

    if archive_bytes > config.max_archive_bytes:
        raise IntegrityError(
            f"archive is {human_bytes(archive_bytes)}, exceeding "
            f"max_archive_bytes {human_bytes(config.max_archive_bytes)}"
        )

    try:
        with zipfile.ZipFile(archive, mode="r") as zf:
            infos = zf.infolist()
            if len(infos) > config.max_members:
                raise IntegrityError(
                    f"archive has {len(infos)} members, exceeding "
                    f"max_members {config.max_members}"
                )
            total_uncompressed = sum(info.file_size for info in infos)
            if total_uncompressed > config.max_uncompressed_bytes:
                raise IntegrityError(
                    f"archive declares {human_bytes(total_uncompressed)} uncompressed, "
                    f"exceeding max_uncompressed_bytes {human_bytes(config.max_uncompressed_bytes)}"
                )
            bad_member = zf.testzip()
            if bad_member is not None:
                raise IntegrityError(f"CRC check failed for archive member {bad_member!r}")
            return ZipVerification(
                members=len(infos),
                uncompressed_bytes=total_uncompressed,
                archive_bytes=archive_bytes,
            )
    except IntegrityError:
        raise
    except zipfile.BadZipFile as exc:
        raise IntegrityError(f"not a valid ZIP archive: {exc}") from exc
    except (OSError, RuntimeError, NotImplementedError) as exc:
        raise IntegrityError(f"ZIP integrity check failed: {type(exc).__name__}: {exc}") from exc
