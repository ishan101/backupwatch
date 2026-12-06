# Contributing

Thanks for considering a contribution. backupwatch is a small, focused
monitoring tool: changes should keep it read-only and conservative by default.

## Development setup

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pytest
```

The test suite does not require real AWS or SFTP services. S3 and SFTP
behaviour is exercised with injected fakes; if you add provider-specific
integration tests, keep them opt-in and never commit credentials.

## Guidelines

- Target Python 3.11+ and standard typing conventions used in the repository.
- Never add code that writes to, renames, deletes or restores backup data.
- Keep credentials, signed URLs, object bodies and file contents out of logs,
  errors and test fixtures.
- Do not weaken SFTP host-key verification. Unknown hosts must be rejected by
  default.
- Add tests for status precedence, UTC handling and failure paths.
- Update README/example.yaml/CHANGELOG when behaviour or configuration changes.
- Run `python -m pytest -q` before opening a pull request.

By contributing you agree that your contribution is licensed under the MIT
License.
