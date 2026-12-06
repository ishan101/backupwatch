# Changelog

All notable changes to this project are documented here.

## 0.1.0 - 2026-12-06

Initial release.

- Read-only freshness checks for local directories, Amazon S3 prefixes and SFTP directories.
- Named YAML jobs with filename globs, maximum age, minimum size and optional baseline size threshold.
- Statuses for healthy, overdue, suspicious size, missing and check errors, retaining every applicable reason.
- Optional local ZIP integrity checks using read-only `ZipFile.testzip`, with archive, member and uncompressed-size limits.
- Optional local SQLite check history and an opt-in generic webhook alert with a bounded timeout and no retries.
- Local demo fixture generator and `--demo` mode.
- Strict SFTP host-key verification through known_hosts and `paramiko.RejectPolicy`; SSH agent or explicit key file authentication.
- Table and JSON output, with exit codes 0, 1 and 2.
