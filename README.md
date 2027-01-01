# ![Claudexx — Switch agents. Keep your context.](docs/assets/github-banner.png)

**Already using Claude Code and Codex?** Keep your terminals, your sessions, and your workflow. Claudexx connects them.

When you hit a usage limit or want a different model, continue in the other agent with selected history from the same task. Switch back in the original tab when you’re ready.

[Releases](https://github.com/alanperius/claudexx/releases) · [![MIT license](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) · [Install both plugins](#installation) · [Quick start](#quick-start) · [Português do Brasil](README.pt-BR.md)

![With both tabs open, the user sends a plan from Claude to Codex, adds Prisma and waits for the turn to finish. In the original Claude tab, the user runs /to-claude and asks what changed. Claude keeps PostgreSQL and recommends Prisma for the data layer.](docs/assets/claudexx-demo.gif)

*Open tabs · illustrated demo.* [Vertical video (23s)](docs/assets/claudexx-vertical.mp4) · [Landscape video (20s)](docs/assets/claudexx-demo.mp4)

## Installation

Use Git and a maintained Python release. The bridge requires Python 3.10 or later. Current cross-platform tests use Claude Code 2.1.347 with Mods enabled and Codex CLI 0.178.0. See the [platform validation matrix](docs/platform-support.md). The Claude plugin requires 2.1.346 or newer.

On native Windows, use the [PowerShell setup](docs/install.md#native-windows-and-wsl2) and the [local catalog installation](docs/install.md#native-windows-powershell-installation).

On macOS, Linux and WSL2, install in a terminal configured for your separate Claude Code profile. For a new profile, first set `export CLAUDE_CONFIG_DIR="$HOME/.claude-claudexx"` and sign in when Claude Code asks. If you already use a profile alias, use it in place of `claude`.

```sh
claude plugin install claudexx --marketplace 'https://github.com/alanperius/claudexx.git#main'
codex plugin marketplace add https://github.com/alanperius/claudexx.git --ref main
codex plugin add claudexx@claudexx-local
```

The public marketplaces work over HTTPS without a GitHub account or SSH key. Sign in to Claude Code and Codex as usual to send model messages. Claudexx has no separate account or subscription. [Installation, updates and rollback](docs/install.md)

## Quick start

**Use two tabs on Apple Silicon.** Open Claude Code with your separate profile in the first tab. Leave the second tab at the shell prompt. The command from Claude starts Codex for you. Use the same account and Codex home in both tabs. [Mac setup and recovery](docs/install.md#two-tabs-on-apple-silicon) · [Windows alternative](docs/troubleshooting.md#windows-native-codex-cannot-attach-to-its-local-daemon)

In a fresh Claude tab, use the same profile alias or set the same `CLAUDE_CONFIG_DIR` before starting `claude`. Try a sample message like “Use SQLite for Maple. We still need to choose where to store the file. Wait for my decision.” Wait for Claude to finish.

1. In that Claude conversation, run `/to-codex`. To save a resume command, use `/to-codex --claude-alias claude` if `claude` opens that same profile. Otherwise substitute your profile alias.
2. Check for `Clipboard: Copied`. If you see another status, copy the command from Claude first. Paste it at the shell prompt in the second tab and press Enter. The default is `codex resume <CODEX_UUID>` with your ID already filled in. Choose **Use session directory** if prompted. Before using Push, run `/hooks` and review the Claudexx hook through the native trust screen.
3. In Codex, try `continue`. In this example, check that Codex recognizes the pending decision about the file location. A past approval in the transcript gives no new permission. If a detail is missing, [check the linked session and excerpts](docs/troubleshooting.md#codex-misses-a-detail-from-claude). Wait for the turn to finish before sending an update back.

| Scenario | Codex | Claude |
| --- | --- | --- |
| Both tabs open, **Push** | `$claudexx:to-claude` | Switch to the original tab and continue chatting. |
| Both tabs open, **Pull** | No command | Run `/to-claude` in the original tab and send your next message. |
| Claude closed | `$claudexx:to-claude` | Run the printed resume command, or open the linked conversation with the session picker. Then send your next message. |

### Switching between open sessions

[Watch Push from Codex (16-second GIF)](docs/assets/claudexx-demo-push.gif). Once Codex shows **Ready for your next message**, ask your question directly in the linked Claude tab. Push and Pull each take one transfer command. For Push, go straight to your next Claude message.

Claudexx offers each new return preview once by default, so normal replies can stay in the format you asked for. Unconfirmed updates remain available in the private archive. If you need the earlier context again, run `/to-claude --retry` in the linked tab. See [return recovery](docs/troubleshooting.md#recover-an-unconfirmed-claude-update).

To send new decisions to Codex, run `/to-codex` in Claude and switch back to the same Codex tab if it is still connected to the same local server. Send your next message there. Earlier messages on screen may look unchanged.

### Resuming closed sessions

- **Claude closed.** In the previously linked Codex session, wait for the turn to finish and submit `$claudexx:to-claude` by itself to prepare the return. In another terminal tab, run the displayed command, for example, `claude --resume <CLAUDE_UUID>`, using the linked profile with the plugin enabled. If there is no saved alias, open the linked conversation in Claude Code’s session picker. Resuming queues the update. Ask your question in the resumed conversation.
- **Codex closed.** Run `/to-codex` in the original Claude conversation to get the same resume line again. If you see **Previous session available**, you can reopen the verified session, but the latest Claude changes were **not sent**. [Check what happened](docs/troubleshooting.md#previous-session-available).

The plugins copy the resume command when the clipboard is available. The [closed-tab demo (25s)](docs/assets/claudexx-demo-codex-to-claude.gif) shows a linked profile with `claude` saved as the resume command.

## What carries over

- **Linked sessions.** Use the exact conversation you chose, even when several sessions share a project directory.
- **Incremental transfer.** Bring new decisions and eligible changes into the existing link.
- **Selective history.** Transfer excerpts within the destination’s budget and look up earlier details in the filtered local archive.

### What’s new in 1.1.0

Check the transfer first with `/to-codex --preview`. For the return, use `/to-claude --preview` in Claude or `$to-claude --preview` in Codex. Run `/to-codex --doctor` in Claude to diagnose local setup issues.

Claudexx highlights decisions, constraints, possible overlapping edits and recorded test results. A nearby project title is a clue. Models can still confuse similar projects or miss a change of rules. Check the original records before acting. Historical plans and approvals grant no current permission.

Upgrading from 1.1.3? Run `/to-codex` in the original conversation. A verified link can bring missing excerpts into the same Codex session. Check any pending approvals before acting.

[Update from 1.0.1 through 1.1.3](docs/install.md#update-from-101) · [Continuity and rollback](docs/continuity.md) · [Test results and limits](docs/reliability.md)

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

Claudexx stores eligible filtered history locally. Selected excerpts, file and Git metadata, and the results of later lookups can reach the receiving model. The archive can survive deletion of the original conversation or removal of the plugin. Transfer commands prepare context locally. Your next model turn can include that context and count toward the agent’s usual token usage. Use `codexp storage --details` to inspect local storage. Use [the cleanup preview](docs/commands.md#local-storage-and-retention) before removing eligible orphaned data. [Privacy and retention](docs/privacy.md)

## Compatibility and support

The open-tab flow uses linked local sessions. A permission prompt or an active turn may need your attention before transfer can continue. In Codex 0.177.4, **Hook stopped** is the host heading for the local return shortcut. Read the Claudexx result below it. The [compatibility notes](docs/development-validation.md) describe what was tested. The [troubleshooting guide](docs/troubleshooting.md) covers missing commands, trust and interrupted transfers.

[Report a bug or suggest an improvement](https://github.com/alanperius/claudexx/issues/new/choose) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT license](LICENSE)

Claudexx is an independent project. Anthropic and OpenAI do not maintain, sponsor or endorse it. Claude Code and Codex identify compatible products.
