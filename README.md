# backupwatch

**Read-only backup freshness monitoring for local folders, Amazon S3 and SFTP.**

backupwatch answers a deliberately narrow question: *is there a recent, plausibly
sized backup file in the place I expect?* It lists backup locations, selects the
newest matching file, compares its age and size with thresholds, and reports a
status. It is a monitoring tool, not backup or recovery software.

**Freshness is not proof of restorability.** A file can be recent, the right size,
and still be corrupt or unusable. backupwatch never restores anything and does not
verify application-level contents. The optional local ZIP check only validates ZIP
structure and CRCs with `ZipFile.testzip`; it is not a restore test.

backupwatch never creates, mutates, moves or deletes backup files.

## Features

- Named YAML jobs backed by `local`, `s3` or `sftp`.
- Newest matching file selection by modification time, UTC everywhere.
- Freshness, minimum-size and optional baseline-size checks.
- All applicable findings are retained, even when one status is primary.
- Optional local SQLite run history.
- Optional generic webhook alert for unhealthy runs.
- Optional read-only ZIP integrity check for local archives, with resource limits.
- Table or JSON output and meaningful exit codes.
- Strict SFTP host-key verification and no credential logging.
- Built-in local demo with synthetic healthy and unhealthy fixtures.

## Statuses

| Status | Meaning |
| --- | --- |
| `healthy` | A matching file exists, is within `max_age_hours`, and meets size checks. |
| `overdue` | The newest matching file is older than `max_age_hours`. |
| `suspicious_size` | The newest file is below `min_bytes` or below `baseline_bytes`. |
| `missing` | The backup location is absent, or no file matches `filename_glob`. |
| `check_error` | The location could not be checked (unavailable service, permissions, bad credentials, malformed config at runtime, etc.). |
| `integrity_failed` | The optional ZIP check found a corrupt archive or a resource limit was exceeded. This is an unhealthy result, not an operational error. |

When several findings apply, `reasons` contains all of them. The primary `status`
uses this precedence: `check_error` > `missing` > `integrity_failed` > `overdue`
> `suspicious_size` > `healthy`. For example, an old, undersized file is reported
as `overdue` with both reasons in the output.

## Install

Requires Python 3.11+.

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell
.venv\Scripts\Activate.ps1

python -m pip install -e ".[dev]"
```

Run with an installed entry point:

```bash
backupwatch --help
backupwatch check --config example.yaml
```

or as a module:

```bash
python -m backupwatch check --config example.yaml
```

## Quick start

1. Copy `example.yaml` to a local config and replace the placeholder jobs.
2. Make the local fixture paths or remote locations match your environment.
3. Run:

```bash
backupwatch check --config backupwatch.yaml --format table
backupwatch check --config backupwatch.yaml --format json
```

Options can also be placed before the subcommand because `check` is the default:

```bash
backupwatch --config backupwatch.yaml --format json
```

### Demo

Generate temporary fixtures and run the full demo:

```bash
backupwatch check --demo --format table
backupwatch check --demo --format json
```

The demo covers healthy, overdue, missing, undersized, baseline drop, multiple
reasons, and a corrupt ZIP. It exits `1` because it intentionally contains
unhealthy jobs. Webhook delivery is disabled in demo mode.

To keep the generated fixtures and config:

```bash
backupwatch demo --dir backupwatch-demo
backupwatch check --config backupwatch-demo/backupwatch-demo.yaml
```

Generated demo directories and databases are gitignored. No fixtures are
committed to the repository.

## Configuration reference

`example.yaml` is the canonical example. Unknown configuration keys are rejected
to catch typos. Relative local paths, `history.path`, `known_hosts` and `key_file`
are resolved relative to the configuration file's directory.

### Top level

```yaml
version: 1                 # optional, currently only 1
jobs: [...]                # required, non-empty, unique names

history:
  enabled: false           # default false
  path: .backupwatch/history.db

alerts:
  webhook:
    enabled: false         # default false
    url_env: BACKUPWATCH_WEBHOOK_URL
    timeout_seconds: 10    # 0.1 - 60, one attempt per run
```

### Job fields

| Field | Required | Description |
| --- | --- | --- |
| `name` | yes | Unique job name (`A-Z`, `a-z`, `0-9`, `.`, `_`, `-`). |
| `backend` | yes | `local`, `s3` or `sftp`. |
| `filename_glob` | yes | Filename glob such as `nightly-*.tar.gz`. Must not contain path separators. `glob` and `pattern` are accepted aliases. |
| `max_age_hours` | yes | Maximum age of the newest matching file, in hours. |
| `min_bytes` | no | Minimum plausible size. Default `0`. |
| `baseline_bytes` | no | Optional expected-size baseline. A file smaller than this is `suspicious_size`. |
| `path` | local/sftp | Local directory, or remote directory for SFTP. |
| `bucket` | s3 | Bucket name. |
| `prefix` | no | S3 key prefix, default empty. |
| `region` | no | S3 region. |
| `endpoint_url` | no | Optional S3-compatible endpoint. |
| `host` | sftp | Server hostname. |
| `port` | no | SFTP port, default `22`. |
| `username` | sftp | SSH username. |
| `known_hosts` | no | Known-hosts file, default `~/.ssh/known_hosts`. |
| `key_file` | no | Explicit private key path. If omitted, the SSH agent is used when `allow_agent` is true. |
| `allow_agent` | no | Default `true`. If false, `key_file` is required. |
| `timeout_seconds` | no | SFTP connect timeout, default `15`. |
| `integrity` | no | Optional ZIP integrity settings, local backend only. |

`baseline_bytes` is a fixed expected floor, not a rolling statistical baseline.

### Local example

```yaml
version: 1
jobs:
  - name: nightly-db
    backend: local
    path: /srv/backups/nightly
    filename_glob: "db-*.dump.gz"
    max_age_hours: 26
    min_bytes: 10485760
    baseline_bytes: 5242880
```

The directory is listed non-recursively. Matching regular files are candidates;
the most recent modification time wins (ties are broken by path).

### S3 example

```yaml
jobs:
  - name: postgres-s3
    backend: s3
    bucket: example-backups
    prefix: backups/postgres/
    region: eu-west-1
    # endpoint_url: https://s3.example.internal
    filename_glob: "postgres-*.dump.gz"
    max_age_hours: 24
    min_bytes: 1073741824
```

S3 uses `ListObjectsV2` through the boto3 paginator, so prefixes with many keys
are listed page by page. AWS authentication uses the standard boto3 credential
chain (`AWS_PROFILE`, environment variables, instance role, SSO, etc.).
backupwatch does not read object bodies or log signed URLs. `NoSuchBucket`,
expired credentials, endpoint failures and `AccessDenied` appear as
`check_error`.

### SFTP example

```yaml
jobs:
  - name: files-sftp
    backend: sftp
    host: backup.example.internal
    port: 22
    username: backupwatch
    path: /srv/backups/files
    filename_glob: "files-*.tar.zst"
    max_age_hours: 48
    min_bytes: 1048576
    known_hosts: ~/.ssh/known_hosts
    allow_agent: true
    # key_file: ~/.ssh/backupwatch_ed25519
    timeout_seconds: 15
```

SFTP host keys are **always verified**. The adapter loads the configured
known_hosts file and installs `paramiko.RejectPolicy`; unknown or changed host
keys fail the check. There is no auto-accept option and no password
authentication. Authenticate with an SSH agent (`allow_agent: true`) or an
explicit unencrypted key file readable by the process. Passphrase prompting is
not supported.

The SFTP protocol returns a directory listing in one remote response; backupwatch
iterates that response. There is no server-side pagination primitive to use.

## Running checks and output

```bash
backupwatch check --config example.yaml --format table
backupwatch check --config example.yaml --format json
```

Table output contains job, primary status, backend, latest modification time
(UTC), age, size, location and joined reasons. Long location/reason cells are
truncated in the table; JSON contains the complete values.

JSON output has this shape:

```json
{
  "tool": "backupwatch",
  "generated_at": "2026-12-06T12:00:00Z",
  "healthy": false,
  "exit_code": 1,
  "counts": {"overdue": 1},
  "results": [
    {
      "job": "nightly-db",
      "backend": "local",
      "target": "/srv/backups/nightly",
      "status": "overdue",
      "healthy": false,
      "checked_at": "2026-12-06T12:00:00Z",
      "age_hours": 50.0,
      "max_age_hours": 24.0,
      "size_bytes": 5242880,
      "min_bytes": 1048576,
      "baseline_bytes": null,
      "latest": {
        "location": "/srv/backups/nightly/db-20261204.dump.gz",
        "size_bytes": 5242880,
        "modified_at": "2026-12-04T10:00:00Z"
      },
      "reasons": ["newest backup is 50.0h old (max_age_hours 24.0h)"],
      "integrity_checked": false,
      "integrity_ok": null
    }
  ]
}
```

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | All jobs are healthy. |
| `1` | At least one job is unhealthy (`overdue`, `suspicious_size`, `missing`, `integrity_failed`). |
| `2` | Configuration could not be loaded, or at least one job had a `check_error` (including a check that could not run). |

A webhook delivery failure or history write failure produces a warning but does
not change the check exit code. JSON output is still produced for `check_error`
results so a scheduler can inspect them.

## Optional SQLite history

History is disabled by default. Enable it with:

```yaml
history:
  enabled: true
  path: .backupwatch/history.db
```

Each run stores one `runs` row and one `job_results` row per job: UTC run time,
overall health, exit code, status, target, latest location, latest modification
time, size, age threshold, all reasons as JSON, and integrity state. The parent
directory is created automatically. Use `--no-history` to skip recording one
run. Database files are gitignored and are never created in demo mode (the demo
config disables history). backupwatch does not currently expose a history query
command; inspect the SQLite file with any SQLite client if needed.

## Optional webhook alerts

Alerts are opt-in twice: they must be enabled in config or requested with
`--webhook`, and the URL must be present in an environment variable. The URL is
never written to config or logs.

```yaml
alerts:
  webhook:
    enabled: true
    url_env: BACKUPWATCH_WEBHOOK_URL
    timeout_seconds: 10
```

```bash
export BACKUPWATCH_WEBHOOK_URL='https://alerts.example.internal/hooks/backupwatch'
backupwatch check --config backupwatch.yaml
```

`--webhook` enables the configured environment-variable alert for one run even
when `alerts.webhook.enabled` is false. One POST is attempted with a bounded
timeout and no retries. Alerts are sent only when the run is unhealthy. Payloads
contain the tool/version, UTC time, exit code, counts, and per-job status, age,
size and reasons. They never contain credentials, signed URLs or file contents.

Webhook alerts are disabled in `--demo` mode. Tests inject a mock transport and
exercise both the send and no-send paths.

## Optional ZIP integrity check

Only local ZIP archives are supported. Enable per job:

```yaml
jobs:
  - name: weekly-zip
    backend: local
    path: /srv/backups/weekly
    filename_glob: "weekly-*.zip"
    max_age_hours: 200
    integrity:
      enabled: true
      type: zip
      max_members: 10000
      max_uncompressed_bytes: 536870912
      max_archive_bytes: 268435456
```

The newest matching `.zip` is opened read-only, its archive size, member count
and declared uncompressed size are checked against the limits, then
`ZipFile.testzip()` validates every member's CRC. Nothing is extracted and no
temporary files are created.

Limits and caveats:

- A corrupt archive, bad CRC or exceeded limit gives `integrity_failed` (exit 1).
- If the newest matching file is not a `.zip`, the requested check cannot run and
  the result is `check_error` (exit 2).
- Limits are a guardrail against accidental resource use, not a security sandbox.
  Only enable integrity checks on archives from sources you trust. Decompression
  can still consume CPU and I/O.
- Encrypted ZIP members may be unsupported by `testzip`; that is reported as a
  failure.
- This does not test retrievability, restore procedures, database consistency,
  encryption correctness, or whether the backup contains the expected data.

## Limitations

- **Freshness does not prove restorability.** Always run separate restore tests
  and application-level validation.
- **Multi-part backups are treated as individual files.** `filename_glob` selects
  one newest file; backupwatch does not know how many parts a set should contain
  and does not guarantee that every part of a multi-part backup is present,
  complete or mutually consistent.
- **One newest file per job.** Older generations are not checked for retention
  policy; use one job per distinct backup stream if needed.
- **Local listing is non-recursive.** Use one job per directory.
- **SFTP directory listings are returned in a single response.** Very large
  remote directories may be slow or memory-heavy.
- **Remote interoperability was not tested against real services in this
  repository.** S3 and SFTP behavior is covered by mocked tests only; real
  endpoints, credential chains, host-key files and provider quirks must be
  verified in your environment.
- No email, Discord, Telegram or other chat integrations. The only alert channel
  is a generic webhook.
- No restore testing, backup creation, deletion or retention management.
- No daemon or scheduler is included. Run it from cron, systemd timers, Task
  Scheduler, CI, or your existing monitoring platform.
- History is local and unbounded; rotate or prune the SQLite file yourself if it
  grows large.
- Times are UTC. Host clock skew affects age calculations; keep NTP enabled.

## Security notes

- AWS uses the standard boto3 credential chain. backupwatch never stores AWS
  credentials in its config or history.
- SFTP host keys are verified against known_hosts with `RejectPolicy`. Unknown
  hosts are not accepted. SSH agent or an explicit key file is supported;
  password auth is not.
- Webhook URLs come from an environment variable, are never logged, and delivery
  errors are reported generically so provider responses cannot leak the URL.
- Error messages are sanitised to remove URLs and common credential patterns.
- Object/file contents are never read by freshness checks. The optional ZIP check
  reads archive data but never logs it.
- Treat configuration files as infrastructure metadata: they can contain internal
  hostnames and paths.

See [SECURITY.md](SECURITY.md) for the vulnerability reporting process.

## Development and tests

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pytest
```

Tests use temporary synthetic files, a fixed/injected clock, fake S3 paginators,
a fake SFTP client/server policy, and a mock webhook opener. They do not contact
AWS or SSH servers. Coverage includes:

- healthy, overdue, missing, undersized, baseline and multiple-reason jobs
- UTC timestamps and injected clocks
- permission/unavailable-service failures and exit codes
- SQLite history persistence and opt-out behavior
- strict SFTP host-key rejection and SSH agent/key-file selection
- mocked S3 pagination and filtering
- webhook send/no-send/timeout behavior
- optional ZIP integrity checks and resource limits
- demo generation and CLI table/JSON output

CI runs on Ubuntu with Python 3.11 (`pip install -e ".[dev]"`, then `pytest`).

## License

MIT. See [LICENSE](LICENSE).
