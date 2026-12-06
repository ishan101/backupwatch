"""Exception types used internally by backupwatch."""


class BackupwatchError(Exception):
    """Base class for expected backupwatch failures."""


class ConfigError(BackupwatchError):
    """The configuration file is missing, malformed, or invalid."""


class BackendError(BackupwatchError):
    """A backup location could not be listed or read."""


class NotFoundError(BackendError):
    """A local or remote backup location does not exist."""


class IntegrityError(BackupwatchError):
    """A local archive failed its optional integrity check, or could not be checked."""


class HistoryError(BackupwatchError):
    """The optional local SQLite history could not be read or written."""
