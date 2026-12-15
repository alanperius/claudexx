# ![Claudexx — Switch agents. Keep your context.](docs/assets/github-banner.png)

**Move a coding task between Claude Code and OpenAI Codex without explaining it twice.** Claudexx links the two conversations you choose. Send selected context in either direction and keep working in the same tabs.

[![MIT license](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) · [Install both plugins](#installation) · [Quick start](#quick-start) · [Português do Brasil](README.pt-BR.md)

![Illustrated demo in two linked tabs. Claude Code chooses PostgreSQL. Codex recalls the choice and adds Prisma. In the original Claude tab, the user runs /to-claude, waits for the update notice, then asks what changed. Claude replies with the updated plan.](docs/assets/claudexx-demo.gif)

*Illustrated demo with linked tabs.* [Vertical video (20s)](docs/assets/claudexx-vertical.mp4) · [Landscape video (17.2s)](docs/assets/claudexx-demo.mp4)

## Why Claudexx?

- **Several sessions in the same directory?** Start the transfer in the conversation you want. Its session ID determines which conversation to use.
- **Switching mid-task?** Take the decision and the next step with you. When you return, send the new work back to the original conversation.
- **Working with a long thread?** Claudexx selects excerpts within a context budget. You can search the filtered local history for earlier details.

You decide when to transfer. Later transfers add eligible changes to the same linked session.

## Installation

The tested setup is macOS on Apple Silicon with Python 3.10+, Claude Code 2.1.347 with Mods enabled, and Codex CLI 0.177.4. The Claude plugin declares a minimum of 2.1.346. Install both plugins from [the official `main` channel](docs/install.md#install-the-plugins). Private repository access is required while that channel is private.

## Quick start

1. In the Claude conversation you want to move, send a first message and wait for the turn to finish. Run `/to-codex --claude-alias claude` if `claude` opens the same isolated profile. Otherwise substitute your existing profile alias.
2. Run the printed `codex resume <CODEX_UUID>` in another tab. If Codex asks, select **Use session directory** to retain the workspace.
3. After the Codex turn finishes, submit `$claudexx:to-claude` by itself. The command prepares a pending update for the linked conversation.

### Switching between open sessions

Back in the original Claude tab, run `/to-claude` and send your next message. When you send later changes via `/to-codex`, switch to the existing linked Codex tab if it is on the same local server. The added context is available on the next Codex turn. The earlier messages displayed in the tab may look the same.

### Resuming closed sessions

Use the printed `codex resume <CODEX_UUID>` if the Codex tab is closed. For a closed Claude tab, use the printed `<claude-alias> --resume <CLAUDE_UUID>` in the same profile with the Claude plugin enabled. Send your next message to receive the pending update. The helpers copy the resume command when the clipboard is available.

## Commands and context

| Command | What it does |
| --- | --- |
| `/to-codex` | Prepare the next transfer using the maximum available context budget. |
| `/claudexx:to-codex` | Use the namespaced Claude command if the short name is taken. |
| `$claudexx:to-claude` | Prepare a return from the linked Codex tab. Some hosts accept `$to-claude` or expand it in autocomplete. |
| `/to-claude` | Queue the update for the next message in the original Claude conversation. |
| `codexp sessions` / `codexp status` | Inspect local links and pending work with the standalone or packaged launcher. |

Use `--deep`, `--standard` or `--light` with `/to-codex` for a smaller selection. Pass `--claude-alias` and `--codex-alias` for existing shell commands. Claudexx saves them independently for the link. Add `--no-copy` to leave the clipboard alone. The [command reference](docs/commands.md) explains aliases, recovery and local history queries.

## Privacy and data retention

Claudexx stores eligible filtered history locally. Selected excerpts, file and Git metadata, and the results of later lookups can reach the receiving model. The archive can survive deletion of the original conversation or removal of the plugin. Use `codexp storage --details` to inspect it. Use [the cleanup preview](docs/commands.md#local-storage-and-retention) before removing eligible orphaned data. [Privacy and retention](docs/privacy.md)

## Compatibility and support

The open-tab flow uses linked local sessions. A permission prompt or an active turn may need your attention before transfer can continue. In Codex 0.177.4, **Hook stopped** is the host heading for the local return shortcut. Read the Claudexx result below it. The [compatibility notes](docs/development-validation.md) describe what was tested. The [troubleshooting guide](docs/troubleshooting.md) covers missing commands, trust and interrupted transfers.

[Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT license](LICENSE)

Claudexx is an independent project. Anthropic and OpenAI do not maintain, sponsor or endorse it. Claude Code and Codex identify compatible products.
