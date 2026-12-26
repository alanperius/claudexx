# Roadmap

The stable release is [1.0.1](https://github.com/alanperius/claudexx/releases/tag/v1.0.1). It keeps the two-tab workflow on Apple Silicon.

The [1.1.0-beta.2 pre-release](https://github.com/alanperius/claudexx/releases/tag/v1.1.0-beta.2) focuses on continuity between Claude Code and Codex. It adds evidence references, workspace warnings, focused excerpts, optional previews and local installation diagnostics. The [validation log](docs/development-validation.md) distinguishes local fixtures, native clients and hosted checks.

The [continuity benchmark](docs/real-context.md) checks which earlier constraints and corrections survive noisy output. The [exploratory model study](docs/real-context.md#authenticated-exploratory-results) separates missing evidence from errors interpreting the available text. Keep both published betas available for comparison.

The unpublished [beta.3 study](docs/return-study.md) tests how to present a correction beside its source and reduce repetitive test output. A future paired model study needs separate approval. Keep the published packages available for rollback.

Keep both agents' permissions, identities and independent return routes intact. Future changes that add a required manual process, extra terminal or configuration step need maintainer approval before publication.

[Report friction](https://github.com/alanperius/claudexx/issues/new/choose) with your platform, CLI versions and a fictional example.
