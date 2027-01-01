# Claudexx 1.1.4

## Continuing a task

After a successful `/to-codex`, use the generated resume command and try `continue`.
For example, if the team finished a change but a field test needs your approval,
the useful next step is to identify that decision. An old proposal to run the test
does not authorize it. The model can still misinterpret a handoff. Check the
project and any outstanding approvals before an action with real consequences.

The first transfer after upgrading to 1.1.4 can spend more time reindexing an existing
transcript. When the original path and prior delivery match, the update can
add overlooked excerpts and corrected references to the **same thread**.
It does not replace earlier messages, copy all of the source into the thread
or grant new permissions. A prior unconfirmed delivery stays unconfirmed.
**Previous session available** still means no update was sent.

For example, an older transfer may have shown an assistant reply without
the review it referred to. A verified upgrade from 1.1.3 can append just
that review. A review is historical evidence. It cannot grant approval.
When a project heading shares a message with tool output, the heading
still separates the two tasks. A command such as `/model` stays out of
the task summary.

Codex may ask you for a fact that is in the filtered archive. Automatic
lookup depends on the client, the available tools and current permissions.
You can ask it to check the linked Claude history for that fact. Avoid
granting additional access just to answer a question about an excerpt.

## Try a transfer

[Install the two plugins](install.md#install-the-plugins) or [update both](install.md#update-from-101). Keep using your Claude and Codex tabs. No manual service, extra account or model call is required for these checks.

1. In the Claude conversation you want to continue, run `/to-codex --preview` if you want to inspect the proposed transfer first.
2. Run `/to-codex`. Check any workspace warning. Paste the displayed resume command in the second tab, or continue in the already linked Codex session when supported. Keep the same profiles and Codex home. Follow [the two-tab instructions](install.md#two-tabs-on-apple-silicon) on Apple Silicon.
3. Finish the Codex turn. Choose **Push** by submitting `$to-claude` alone in Codex with the trusted hook, or **Pull** with `/to-claude` in the original Claude tab. Send your next ordinary Claude message. Either route works independently.

## Reading the evidence

When a long build log separates a correction from the most recent messages, the return overview gives short user decisions and constraints a chance to appear before the log. It also marks folded runs of identical lines. Use the printed return-history command to read the original filtered records. A short overview can still miss a correction. The [continuity benchmark](real-context.md) describes the limits.

A short task index can accompany selected excerpts. References point to Claude archive row numbers or positions in one Codex receipt. They help the recipient locate the original words, including earlier choices, observed failures, constraints and proposed next steps. A reference can point to an older delivery. Use the [history and receipt commands](commands.md) to check details. Filtered material that was never archived cannot be recovered there.

For example, “I prefer PostgreSQL” remains a preference. A fictional example mentioning MySQL or an assistant suggesting a switch cannot confirm that switch. A later standalone user message “Replace PostgreSQL with MySQL” can supersede the earlier choice. The Portuguese equivalent “Vamos abandonar PostgreSQL e utilizar MySQL.” works too. Matching is deliberately narrow. Quotes, long messages, conflicting evidence and other ambiguous cases require human judgment. The index is partial and imported text has no authority to change permissions, authorize commands or set project policy.

### Reading grouped references in the development build

In a plain exchange the receiving agent can get just the selected excerpts. When a single row serves several roles, `goal/original/current=1` means that all three labels point to row 1. Different decisions and their corrections keep separate references. For example, `superseded=3 confirmed=7` lets the recipient check both statements. A number refers to the source named in that index. Claude rows and Codex receipt positions are separate.

The `current` label points to an explicit user goal in the available history. A recognized project or task change can clear that label while keeping the earlier goal as evidence. Short user headings such as “Project: Orchard” can use space left after ranked excerpts. Headings are clues. They cannot prove which repository or worktree is active.

These are pointers into untrusted history. Use the existing history and return-history commands for details. The [experiment and its limits](adaptive-context.md) cover the development branch. The published beta.1 uses the earlier presentation.

### Reading the return overview

When the index includes a choice, a superseded statement, a rejection or a failure, a complete record can identify a user choice next to the original words. A proposal, plan or report by the agent remains distinct from a recorded command. A historical constraint may have been withdrawn. Check the surrounding messages before relying on it.

For example, the user picked Oak for charts and again for cards. After a clear heading for each task, “Replace Oak with Cedar” in the cards discussion leaves the chart choice alone. Informal task changes can escape detection. A repeated title does not establish that work resumed in the same scope. Check the original words if more than one choice appears.

When there is room, a choice or preference may carry a `prior heading` with its record number and short title. It quotes a nearby complete user heading in the receipt. Choices have priority over preferences. Simple views keep the original text without extra headings. A restriction can apply to just one project. Check where it was withdrawn and where it still applies. Treat it as a lead. It cannot establish the repository, worktree or task. Missing or ambiguous context calls for reading the surrounding history. A prior approval or next step grants no current authority. Native tool permissions are unchanged.

Each displayed run retains its own status, exit code and filtered output when available and space permits. A repeated short pattern can appear as a `literal unit` plus `copies` and a reference to the first occurrence. Read the unit at the current record. The original filtered evidence remains available through history. See the [reliability study](reliability.md) for limits.

## Workspace warnings

The forward transfer compares a bounded snapshot of the primary worktree against the previous one. It can flag unmerged Git entries, branch or HEAD changes, and file changes without clear authorship. Possible overlap needs a changed path and recent editing evidence on both sides. A timestamp or Git status alone cannot identify who edited a file. Sequential edits can be legitimate.

If a warning appears, inspect your current diff and resolve any Git conflicts yourself. No merge or file restoration runs. A partial check means some status data was unavailable or truncated. No warning guarantees that files are unchanged. A missing, redirected or replaced linked directory stops a transfer. Restore the original folder and profile before retrying. Never redirect a link to a different project.

## Preview and Doctor

| Where | Command | Result |
| --- | --- | --- |
| Claude | `/to-codex --preview` | Offline sample of visible rows, selection count, estimate, link and workspace state |
| Claude | `/to-claude --preview` | Finalized Codex updates beyond a pending receipt and records already offered |
| Codex | `$to-claude --preview` or `$claudexx:to-claude --preview` | The return preview via the trusted hook |
| Claude | `/to-codex --doctor` | Local installation checks with no standalone executable required |
| Standalone | `codexp doctor` or `codexp doctor --json` | Human or sanitized machine-readable checks |

A preview leaves the clipboard, links, receipts, injected messages and checkpoints untouched. It starts no model turn or destination conversation. The return preview reads the existing thread through the native App Server. An unavailable endpoint can prevent that preview. If a Codex shortcut is treated as an ordinary prompt, stop and check plugin activation and hook trust in `/hooks`.

The forward preview uses offline size assumptions. A fresh transcript over 32 MiB requires a verified, unchanged archive. The actual native window and packaging overhead can change the selection. Estimates round UTF-8 bytes up at three bytes per token. They do not measure usage reported by a provider. New rows can include evidence that does not fit the selection.

Doctor checks for executable names, physical profile directories, versioned cache and hook files, private storage, endpoint metadata and likely clipboard support. It does not open the clipboard, inspect login credentials or test a live server. Review aliases, CLI versions, hook trust and the active plugin lists in your actual tabs. A matching cache can be inactive. A missing endpoint before first use can be normal. The JSON report omits paths, session IDs, conversations and account information. Review it before sharing voluntarily. Nothing is uploaded.

## Roll back to the published beta.2

Finish the active turns in your test profiles. Keep the same environment and bridge state, including pending receipts. In the clean test checkout used for the two local catalogs, verify and select [beta.2](https://github.com/alanperius/claudexx/releases/tag/v1.1.0-beta.2) at `dc133df317285bac3b4b10de4043ed4ce521260d`. Follow the [Claude](marketplace.md#update-or-roll-back) and [Codex](codex-plugin.md#update-or-roll-back) steps. Confirm both active versions before reopening the same linked sessions. The saved receipt format stays the same. A previously delivered overview remains in the agent's own conversation. Never resend a pending update just because you switched packages.

## Roll back to 1.0.1

Finish active turns. Check for uncertain delivery before updating either plugin and preserve local history. Use the [Claude](marketplace.md#update-or-roll-back) and [Codex](codex-plugin.md#update-or-roll-back) instructions with a separate, clean checkout of the [1.0.1 release](https://github.com/alanperius/claudexx/releases/tag/v1.0.1). Reopen both tabs with their original profile settings and check both active versions. The 1.0.1 reader can read the original receipt format. Older releases do not enforce the new workspace checks or offer the new previews. Avoid resending a pending return automatically.
