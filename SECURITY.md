# Security Policy

## Supported versions

This is a 0.1.x project. Security fixes are applied to the latest release on
the default branch.

## Reporting a vulnerability

Please use GitHub's private security advisory feature for the repository rather
than opening a public issue. Include the affected version, a minimal
reproduction, and any security impact you have identified. Do not include real
credentials, backup contents or production URLs.

## Security model

- backupwatch is read-only monitoring software. It never creates, restores,
  modifies or deletes backups. The optional SQLite history and webhook alert
  are the only writes it performs, and both are explicitly configured by the
  operator.
- AWS access uses the standard boto3 credential chain. Credentials are never
  copied into config, output, history or alerts by backupwatch.
- SFTP connections always verify host keys against a configured known_hosts file
  using `paramiko.RejectPolicy`. Unknown hosts are not auto-accepted. SSH agent
  authentication or an explicit private key file is supported. Password
  authentication is intentionally not implemented.
- Webhook URLs are read from an environment variable and are never logged.
  Delivery is a single bounded-timeout POST with no retry loop. Payloads contain
  job names, statuses, sizes, ages and reasons, not credentials or file bodies.
- Errors are sanitised to remove URLs and common credential patterns before
  display.
- ZIP integrity checks open local archives read-only and enforce configurable
  member, uncompressed-size and archive-size limits. They are not a sandbox for
  hostile archives: only enable them for files from sources you trust.
- Configuration may contain internal hostnames and paths. Treat it as
  infrastructure metadata and avoid committing real production configs.

## Out of scope

- Proving that a backup can be restored.
- Malware scanning, encryption validation or application-level backup
  verification.
- Protecting a host that is already compromised.
