# Commands

| Action | Command |
| --- | --- |
| Prepare native Codex resume through the marketplace | `/to-codex` |
| Recover on a restricted Mac when Codex recommends `--no-daemon` | [`/to-codex --no-daemon`](troubleshooting.md#codex-cannot-start-on-macos) |
| Choose the shell names for this linked pair | `/to-codex --claude-alias my-profile --codex-alias team-codex` |
| Push a return to the next message in the linked Claude tab | `$to-claude` |
| Prepare the same return without copying | `$to-claude --no-copy` |
| Queue the linked Codex update for the next Claude message | `/to-claude` in the original Claude tab |
| Show the recovery receipt for an older plugin or manual recovery | `$claudexx:to-claude --show-receipt` with Codex plugin beta.2 or newer, or `/to-claude --show-receipt` with Claude plugin beta.2 or newer |
| Prepare a return from another Claude tab in the same profile | `/to-claude <Codex UUID>` |
| Transfer the current Claude conversation with the standalone installer | `/to-codex --max --copy` |
| Prepare the return when the Codex TUI exits with the standalone installer | `/to-codex --max --copy --offer-return` |
| Copy the resulting return command after exit | Add `--copy-return` to the previous slash command |
| Choose a source from the isolated profile | `codexp` |
| List local session metadata and search linked IDs or titles | `codexp sessions --search <term>` |
| Inspect one link by Claude or Codex ID, including pending work | `codexp status <uuid-or-unique-prefix>` |
| Choose a linked conversation to return | `codexp --to-claude` |
| Return an explicit Codex thread | `codexp --to-claude <codex-id> --claude-command <existing-alias>` |
| Preview a refresh | `codexp --resume-codex <codex-id> --refresh-context --preview` |
| Apply a refresh to that same thread | `codexp --resume-codex <codex-id> --refresh-context` |
| Preview a blocked delivery recovery | `codexp --resume-codex <codex-id> --recover-injection --preview` |
| Resume future transfers without replaying the uncertain batch | `codexp --resume-codex <codex-id> --recover-injection` |

With the marketplace, configure the existing aliases through the plugin options or pass `--codex-alias` and `--claude-alias`. The names are saved in the selected link. `--codex-command` selects an internal executable on `PATH` that supports App Server. When a Codex alias uses a separate store, set `--codex-home` on the first preparation. Progress flags `--quiet`, `--verbose` and `--timings` apply to preparation.

`--summarize` requests a read-only turn for standalone links. When the CLI opens a marketplace link, it keeps the shared daemon's permissions and skips the pre-launch summary. Ask for the summary after opening the session.

`sessions` and `status` use the selected isolated profile. Set `--profile-dir <physical-path>` if the CLI has no existing profile configuration. Both accept `--json`. `status` without an ID lists links and preserved archives. Source growth is a metadata signal and is verified at the next transfer. Opening location, last confirmed Codex working directory, and confirmed sync are reported separately. An archived source remains selectable even if preparation stopped before creating the first link. Titles and timestamps are shown when recorded by an agent or the bridge.

Push and Pull remain independent in the [return overview](continuity.md#reading-the-return-overview). Read test results alongside each run. If a record is cut short, follow the history hint before drawing conclusions.

## Reopen a linked tab

Use `/to-codex` in the original Claude conversation to retrieve the linked Codex command. Use `$to-claude` in Codex for the reverse direction, or `/to-claude` in Claude for Pull. Pull shows the Claude resume command when the alias is known. Add `--copy-return` to request copying it. Push copies by default unless you use `--no-copy`. Even without new evidence, the verified session can be reopened. A [divergence warning](troubleshooting.md#previous-session-available) means the new context was not synchronized.

## Additional commands in 1.1.0

| Action | Command |
| --- | --- |
| Inspect a forward selection offline | `/to-codex --preview` |
| Preview a return in Claude | `/to-claude --preview` |
| Preview a return with the trusted Codex hook | `$to-claude --preview` or `$claudexx:to-claude --preview` |
| Inspect the local installation | `/to-codex --doctor` in Claude, or `codexp doctor` in the shell |
| Produce a local diagnostic report | `codexp doctor --json` |

Preview and Doctor are optional. [Review what the figures mean](continuity.md#preview-and-doctor). Normal transfers count newly selected excerpts and show an estimate when text is prepared. Review the original evidence before acting on a task reference or workspace warning.

## Link the Claude and Codex tabs

In Claude, run `/to-codex` and paste the generated line into a second terminal tab. Use the [two-tab guide](install.md#two-tabs-on-apple-silicon) for macOS. After **Transfer ready**, try sending `continue` in Codex. This is a normal model turn and can count toward your usage. Once the turn finishes, choose how to send the update back.

| Scenario | Codex | Claude |
| --- | --- | --- |
| Both tabs open, Push | `$claudexx:to-claude` | Continue chatting in the original tab. |
| Both tabs open, Pull | No command | Run `/to-claude` in the original tab and send your next message. |
| Claude closed | `$claudexx:to-claude` | Run the printed resume command, or open the linked conversation with Claude’s session picker. Then send your next message. |

To send changes to Codex again, use `/to-codex` and switch back to the same Codex tab if it still uses the same local server. If it is closed, resume with the same UUID and connection as above.

The forward transfer reports excerpt counts. The return reports whether the next Claude message can use the pending update. When a previous delivery is uncertain, it is flagged separately. An open Codex tab connected to the same local server reads added evidence on the next turn. Its earlier displayed transcript may remain unchanged.

Run `/to-claude --retry` in the linked Claude tab to requeue the pending receipt explicitly. The next ordinary prompt receives a bounded preview, and the rest remains available through the **Full evidence** history lookup. A regular Push or Pull keeps earlier attempted evidence in the archive and queues only newer records. `codexp status` distinguishes a queued update from an unconfirmed delivery. See [return recovery](troubleshooting.md#recover-an-unconfirmed-claude-update) for explicit acknowledgement and history lookup.

With the legacy Claude-only integration, use `/to-claude` in the original
Claude tab once the Codex turn finishes. From another Claude tab in the same
profile, pass the Codex UUID to generate the resume command for the original
conversation. With the standalone launcher, `/to-codex --max --copy --offer-return`
starts the wrapper and prints the return instructions in tab B at exit.

## Keep the originating Claude tab open

Codex has no built-in `/to-claude` command. Its official `!` shell shortcut and skills are separate surfaces. The shortcut obeys the current sandbox and approval settings. It cannot release the codexp lock held by the TUI or delegate native writer ownership on its own.

A Codex TUI started through the legacy wrapper can hold the binding until exit. If the hook reports a busy binding in that case, finish the Codex turn and use `/exit`. The linked 0.3 workflow reads finalized turns while the Codex tab stays open. Use the resume command for your connection described above. Use the existing Claude alias from your shell when executing a resume command.

An official App Server `thread/unsubscribe` affects the connection that calls it. Unloading requires the last subscriber to leave and the idle grace period to pass, so a separate shell cannot use it to release a live TUI's writer. [Codex developer commands](https://learn.chatgpt.com/docs/developer-commands) · [Codex App Server](https://learn.chatgpt.com/docs/app-server)

## Local storage and retention

Use `codexp storage` or `codexp storage --details` to see the selected
profile's local state. With plugin-only installation, run the packaged
`plugins/claudexx/bin/codexp` from the reviewed checkout. On Windows, run
`python -I -B plugins/claudexx/bin/codexp.py storage --details --profile-dir <isolated-profile-path>`.
Outside the standalone installation, pass `--profile-dir <isolated-profile-path>`.
The detail view shows the last observed local state change, not the last time
the native model used it. Totals cover files immediately inside bridge session
directories. They exclude nested conversation directories, backups and agent
stores.

Preview an exact session with `codexp cleanup --session <UUID> --preview`
or a set with `codexp cleanup --older-than 90d --preview`. Rerun the same
filter with `--confirm <token>` in place of `--preview` to remove the listed
orphaned archives. On macOS and Linux, the token must still match both the
archive contents and metadata. Preview and confirmation read each eligible
archive, so they may take longer for large archives. Cleanup
preserves sessions that still have an original transcript, a binding, a
receipt or other files. The bridge cannot prove both native sessions are closed
for such data. It also refuses archives held by another transfer. Native
agent sessions, project files and backups have separate lifecycles.

On Windows, SQLite cleanup is preview-only. A transcript can reappear while
its directory is being scanned. Claudexx preserves the archive and keeps it
available in `storage --details`.
