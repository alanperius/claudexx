# Contributing to Claudexx

Use generated conversations, identifiers and ephemeral paths. Keep real
profiles, transcripts, credentials, native session stores and project metadata
out of issues, fixtures and changes.

[Report a bug or suggest an improvement](https://github.com/alanperius/claudexx/issues/new/choose).
Use the [contributor code of conduct](CODE_OF_CONDUCT.md) and
[private vulnerability reporting instructions](SECURITY.md) when applicable.

## Checks

Use Python 3.10+ and Node.js 20.20+ for the contributor checks. From the repository root:

    PYTHONPATH=plugins/claudexx:. python3 -B -m unittest discover -s tests
    node --experimental-default-type=module --test tests/test_mod.mjs
    PYTHONPATH=plugins/claudexx:. python3 -B tests/test_pty_flow.py

The Python suite uses in-memory doubles and SQLite databases created in
disposable directories. JavaScript Mod tests simulate the Claude host.
The PTY fixtures exercise command-line interaction. Native Codex opt-in tests
use the installed CLI, isolated stores and a loopback provider. They do not
validate a hosted model. Keep real-provider tests separate from routine checks,
use only fictional inputs and report exactly which runtime was exercised.

CI uses the same POSIX suite, with explicit platform skips, and separate
Windows packaging checks. The [platform matrix](docs/platform-support.md)
describes the scope of PR, push, and manual runs.

The [privacy guide](docs/privacy.md) describes the product's handling of local
data. Review provenance and attribution for materials you contribute.
