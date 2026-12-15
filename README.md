# ![Claudexx — Switch agents. Keep your context.](docs/assets/github-banner.png)

**Move a coding task between Claude Code and OpenAI Codex without explaining it twice.** Claudexx links the two conversations you choose. Send selected context in either direction and keep working in the same tabs.

[![MIT license](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) · [Install both plugins](#installation) · [Quick start](#quick-start) · [Português do Brasil](README.pt-BR.md)

![With both tabs open, the user sends a plan from Claude to Codex, adds Prisma and waits for the turn to finish. In the original Claude tab, the user runs /to-claude and asks what changed. Claude keeps PostgreSQL and recommends Prisma for the data layer.](docs/assets/claudexx-demo.gif)

*Open tabs · illustrated demo.* [Vertical video (23s)](docs/assets/claudexx-vertical.mp4) · [Landscape video (20s)](docs/assets/claudexx-demo.mp4)

[Codex → Claude Code → Codex (GIF, 25s)](docs/assets/claudexx-demo-codex-to-claude.gif) · Resume a previously linked conversation when the Claude tab is closed.

## Why Claudexx?

- **Several sessions in the same directory?** Start the transfer in the conversation you want. Its session ID determines which conversation to use.
- **Switching mid-task?** Take the decision and the next step with you. When you return, send the new work back to the original conversation.
- **Working with a long thread?** Claudexx selects excerpts within a context budget. You can search the filtered local history for earlier details.

You decide when to transfer. Later transfers add eligible changes to the same linked session.

## Installation

The tested setup is macOS on Apple Silicon with Python 3.10+, Claude Code 2.1.347 with Mods enabled, and Codex CLI 0.177.4. The Claude plugin declares a minimum of 2.1.346. Install both plugins from [the official `main` channel](docs/install.md#install-the-plugins).

## Quick start

With both plugins on **0.3.0-beta.4**, create the first link from Claude Code.

1. In the original Claude conversation, wait for the turn to finish and run `/to-codex`. To save a resume command, use `/to-codex --claude-alias claude` if `claude` opens that same profile. Otherwise substitute your profile alias.
2. Paste the displayed `codex resume <CODEX_UUID>` command in another terminal tab. If prompted, select **Use session directory**.
3. In Codex, ask to add Prisma to the plan and wait for the turn to finish. Choose how to return the update.

| Scenario | Codex | Claude |
| --- | --- | --- |
| Both tabs open, **Push** | `$claudexx:to-claude` | Switch to the original tab and continue chatting. |
| Both tabs open, **Pull** | No command | Run `/to-claude` in the original tab and send your next message. |
| Claude closed | `$claudexx:to-claude` | Run the printed resume command, or open the linked conversation with the session picker. Then send your next message. |

### Switching between open sessions

[Watch Push from Codex (16-second GIF)](docs/assets/claudexx-demo-push.gif). Once Codex shows **Ready for your next message**, ask your question directly in the linked Claude tab. You can skip `/to-claude`.

Claudexx offers each new return preview once by default, so normal replies can stay in the format you asked for. Unconfirmed updates remain available in the private archive. If you need the earlier context again, run `/to-claude --retry` in the linked tab. See [return recovery](docs/troubleshooting.md#recover-an-unconfirmed-claude-update).

To send new decisions to Codex, run `/to-codex` in Claude and switch back to the same Codex tab if it is still connected to the same local server. Ask your next question there. Earlier messages on screen may look unchanged.

### Resuming closed sessions

- **Claude closed.** In the previously linked Codex session, wait for the turn to finish and submit `$claudexx:to-claude` by itself to prepare the return. In another terminal tab, run the displayed command, for example, `claude --resume <CLAUDE_UUID>`, using the linked profile with the plugin enabled. If there is no saved alias, open the linked conversation in Claude Code’s session picker. Resuming queues the update. Ask your question in the resumed conversation.
- **Codex closed.** Use the `codex resume <CODEX_UUID>` command printed by `/to-codex`.

The plugins copy the resume command when the clipboard is available.

## Commands and context

| Command | What it does |
| --- | --- |
| `/to-codex` | Prepare the next transfer using the maximum available context budget. |
| `/claudexx:to-codex` | Use the namespaced Claude command if the short name is taken. |
| `$claudexx:to-claude` | Queue the next Claude message from Codex and print the resume command when an alias is available. Some hosts accept `$to-claude` or expand it in autocomplete. |
| `/to-claude` | Fetch the linked Codex update for the next message in the original Claude tab. |
| `codexp sessions` / `codexp status` | Inspect local links and pending work with the standalone or packaged launcher. |

Use `--deep`, `--standard` or `--light` with `/to-codex` for a smaller selection. Pass `--claude-alias` and `--codex-alias` for existing shell commands. Claudexx saves them independently for the link. Add `--no-copy` to leave the clipboard alone. The [command reference](docs/commands.md) explains aliases, recovery and local history queries.

## Privacy and data retention

Claudexx stores eligible filtered history locally. Selected excerpts, file and Git metadata, and the results of later lookups can reach the receiving model. The archive can survive deletion of the original conversation or removal of the plugin. Use `codexp storage --details` to inspect it. Use [the cleanup preview](docs/commands.md#local-storage-and-retention) before removing eligible orphaned data. [Privacy and retention](docs/privacy.md)

## Compatibility and support

The open-tab flow uses linked local sessions. A permission prompt or an active turn may need your attention before transfer can continue. In Codex 0.177.4, **Hook stopped** is the host heading for the local return shortcut. Read the Claudexx result below it. The [compatibility notes](docs/development-validation.md) describe what was tested. The [troubleshooting guide](docs/troubleshooting.md) covers missing commands, trust and interrupted transfers.

[Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT license](LICENSE)

Claudexx is an independent project. Anthropic and OpenAI do not maintain, sponsor or endorse it. Claude Code and Codex identify compatible products.
