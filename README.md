# Claudexx

Continue a Claude Code conversation in Codex and bring the progress back to the same conversation. Claudexx keeps a filtered local history so you can switch agents without starting over.

Claudexx is an independent project. Anthropic and OpenAI do not maintain, sponsor or endorse it. Claude Code and Codex identify compatible products.

[Português do Brasil](README.pt-BR.md) · [Privacy](docs/privacy.md) · [Commands](docs/commands.md)

## Requirements

- macOS with Python 3.10+ and both native CLIs available. Native acceptance used Apple Silicon and Codex CLI 0.177.4.
- Claude Code with Mods enabled. The slash command was exercised on Claude Code 2.1.346. Use an existing isolated Claude profile.
- Access to the selected GitHub marketplace. User approval of the Codex hook uses Codex's native trust screen.

## Quick start

1. Open a terminal using your isolated Claude profile. Install the plugin from the [Claude marketplace](docs/marketplace.md).
2. In the Claude conversation you want to move, use `/to-codex --claude-alias claude-work`. Substitute your existing shell alias when you want a ready-to-run return command. Paste the printed `codex resume <CODEX_UUID>` line into another terminal. If Codex asks, select **Use session directory** to retain that workspace.
3. For the reverse command, install the [Codex plugin](docs/codex-plugin.md). After the Codex turn, submit `$to-claude`. If the original Claude tab is open, switch to it, run `/to-claude`, then send your next message there. If it is closed, run the generated Claude resume command and send your next message.

When you transfer from Claude again, use the existing linked Codex tab if it is still connected to the same local server. Otherwise, use the resume command. The new evidence is available on the next Codex turn. The earlier messages in the interface may look the same.

An optional `--codex-alias codex-work` changes the emitted command for the link. Future transfers reuse the saved aliases and matching native session IDs. Pick from previously saved sessions with the CLI selector. See the [command and alias reference](docs/commands.md).

## Context and privacy

Claudexx separates the filtered archive on disk from the context selected for the destination. Repeated transfers add eligible evidence as the conversations progress. History queries can recover older context beyond the initial selection. Those queries, the selected excerpts, and some file and Git metadata can reach the configured model when an agent uses them.

The filtered archive can survive deletion of the original conversation, plugin removal and upgrades. Review the [privacy and retention guide](docs/privacy.md) before transferring private or third-party data. The [storage commands](docs/commands.md#local-storage-and-retention) list local data and provide a confirmation preview for removing eligible orphaned archives.

## Installation and support

The [installation guide](docs/install.md) covers the alternative standalone launcher, updates, rollback and removal. See [troubleshooting](docs/troubleshooting.md) for missing hooks, return receipts and workspace selection.

Authenticated Claude round trips and the macOS clipboard in both agents remain separate acceptance checks. See the [validation report](docs/development-validation.md) for the real CLI and simulated-provider evidence.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [Roadmap](ROADMAP.md) · [MIT license](LICENSE)
