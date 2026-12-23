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

## Two-tab acceptance on Apple Silicon

Starting with 1.0.1, two tabs are a release requirement. A new user opens
Claude Code in the intended profile and runs `/to-codex`. In a second tab,
they paste the copied command at the shell prompt and press Enter. The default
line is `codex resume <UUID>`. The plugin supplies the UUID, selected alias
and any necessary arguments. The ordinary flow must work from a clean
installation without a running service, a third tab, a manual server command,
command edits or extra infrastructure settings.

Before merging, check the **Apple Silicon two tabs** run for the proposed
change. Before publishing, verify a passing run for the exact release commit.
Use the [native acceptance procedure](docs/development-validation.md#two-tab-release-check).
A skipped job, a runner that never started, or a passing embedded recovery
case alone leaves ordinary startup unverified.

An independent QA reviewer must follow the [English](README.md) and
[Portuguese](README.pt-BR.md) first-use steps and the [installation guide](docs/install.md)
for each release and for changes to installation or the transfer workflow.
Record the commit, test run, reviewer, discrepancies and resolution. Include
the profile, the shell prompt, clipboard failure, hook review, reopening,
Push and Pull. Preserve the native sandbox and permissions throughout.

Treat any new mandatory manual process, extra terminal, command edit or
configuration as a possible UX regression. Investigate it with a clean
native control and obtain independent evidence. A limitation seen only in
CI or an extra test sandbox cannot become a general setup requirement.
Document restricted environments separately. **Obtain explicit maintainer
approval before publishing any change that adds such a requirement.**
Record that decision in the release review. Passing CI alone cannot
authorize an exception.

## Verify a release ZIP

Use a clean checkout of the commit approved for the release. Set `approved_commit`
to the full reviewed Git SHA and `release_tag` to the expected version with its
`v` prefix. Set `release_zip` and `release_checksums` to the ZIP and its matching
`SHA256SUMS` file. Run this check on the candidate files and again on the files
downloaded after publication.

```sh
python3 -B tools/check_distribution.py \
  --commit "$approved_commit" --release-tag "$release_tag" \
  --archive "$release_zip" --sha256sums "$release_checksums"
```

The check compares the checkout's package files and catalogs to their committed
Git blobs and verifies their Git modes, including the executable launcher used
by marketplace installs. It checks the package version, rebuilds the ZIP twice, and compares
its exact bytes and SHA-256 with the supplied release files. The checksum file
should contain one entry naming that ZIP.

For the post-publication check, fetch the tag from the official repository in
an isolated clone and keep `approved_commit` set to the SHA previously reviewed.
Download the release ZIP and `SHA256SUMS` from GitHub Releases, then repeat the
command with `--require-tag`. The check resolves the fetched tag to a commit and
requires it to match both the approved SHA and the checkout, even when two
commits build identical ZIPs.
