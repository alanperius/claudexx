# Changelog

## Unreleased

- Filter peer reports before extracting quotes. Track newly recovered reports separately from their original replies on 1.1.3 links.
- Preserve project boundaries in mixed messages and keep human exchanges visible through long runs of background notifications.

- Keep recent requests, replies and evidence of interruptions together when preparing Codex. Distinguish administrative commands, peer reports and background events from user requests.
- Recheck earlier links once to fill gaps in the selected history without replacing existing Codex turns. [What happens on the next transfer](docs/continuity.md#continuing-a-task).
- Allow a read-only POSIX client to take the shared history lock after a writable transfer.

## 1.1.3

- Restore incremental sync to the same Codex thread when an automatic Claude compaction names an in-memory parent that was omitted from the saved transcript. Recovery requires matching records of what Claude retained, the previous transfer and the active conversation path.
- Recheck incomplete archives on upgrade, including unchanged transcripts. Keep ambiguous histories blocked. See [compaction recovery](docs/troubleshooting.md#previous-session-available).

## 1.1.2

- Distinguish an incomplete conversation path from a branch change. When reopening a verified session without sending updates, show the direction and time of the last recorded sync if available.
- Withhold the resume command when previously tracked excerpts are missing or their fingerprints differ. See [recovery guidance](docs/troubleshooting.md#previous-session-available).
- Stop marking an earlier goal as current across a recognized task change. Include short project headings when space remains after ranked excerpts. [Shared workspace instructions](docs/troubleshooting.md#codex-mentions-another-project) can still influence Codex.
- Clarify registration errors when Claude already lists a command under Claudexx.

## 1.1.1

- Show and copy the verified Codex resume command when a conversation branch change blocks synchronization. The warning makes clear that no new context was sent.
- Keep the linked Claude session identifiable on Push and Pull, including empty updates and changes to an acknowledged turn. Respect existing aliases and clipboard settings.
- Preserve delivery checks, pending receipts and the two-tab workflow. See [recovery guidance](docs/troubleshooting.md#previous-session-available).

## 1.1.0

- Keep the two-tab workflow and the usual commands. Preview either direction and check local setup with Doctor.
- Bring earlier decisions, corrections, constraints and recorded failures into a bounded task index. Keep filtered history available for follow-up after compaction.
- Warn about possible workspace overlaps without editing files or inferring authorship.
- Show available test results per execution and distinguish historical plans from current authorization.
- In focused returns, show nearby user headings for eligible preferences after decisions have had priority. Models may still confuse scope or revoked rules. See the [reliability study](docs/reliability.md).
- [Update both plugins](docs/install.md#update-from-101) or [return to 1.0.1](docs/continuity.md#roll-back-to-101).

## 1.1.0-beta.4 (unreleased candidate)

- Clarify that historical instructions and approvals grant no current authority, including on return pages. Native permissions and the two-tab flow are unchanged.
- Keep repeated test results readable at each execution and give constraints more room ahead of bulky details. Preserve access to the filtered receipt.
- Quote nearby project or task headings beside eligible choices when space allows. Scope still needs verification.
- Preserve simulated benchmark responses before judging protocol validity. See [measurements and limitations](docs/reliability.md).

## 1.1.0-beta.3 (unreleased candidate)

- Show a user choice next to the quoted record in focused return views. Keep suggestions, plans and reports separate from command results.
- Reference an identical, already displayed test output within one turn while retaining distinct events and full receipt history.
- Keep common placeholders such as `T.B.D.` from superseding a real choice. Escape Unicode line and paragraph separators in the initial return view.
- Stop a replacement from displacing an unrelated choice across a recognized task heading. Flag unresolved links across gaps conservatively.
- Compare [five layouts and their limits](docs/return-study.md) on synthetic data. No new authenticated model scores.

## [1.1.0-beta.2](https://github.com/alanperius/claudexx/releases/tag/v1.1.0-beta.2) (pre-release)

- Give short user decisions and rejection reasons more weight on the way to Codex.
- Reserve a place for earlier corrections and constraints in the return overview after recent updates. Fold repeated test and diff lines while keeping the original filtered receipt readable.
- Add a [reproducible benchmark](docs/real-context.md) in English and Portuguese, including synthetic compactions and a second session in the same folder.
- Group task labels that point to the same evidence. The [adaptive index experiment](docs/adaptive-context.md) keeps existing profiles, storage and transfer commands.
- Reserve space for return navigation and make the smallest history page advance safely through UTF-8 text.

## 1.1.0-beta.1 (pre-release)

- Added a bounded, local [task index and worktree checks](docs/continuity.md) for the existing two-tab handoff.
- Added optional transfer previews and local Doctor checks in Claude. Return previews also work in Codex with the trusted hook.
- Improved selection of diagnostic lines and reuse of pending return history. The [validation notes](docs/context-validation.md) include CPU, storage and selection trade-offs.
- Preserved both native agents' permission controls and the independent Push and Pull workflows.

## 1.0.1

- Restore the two-tab Apple Silicon guide. Run `/to-codex` and paste the result in the other tab.
- Show the command first and verify macOS clipboard readback. Add [one-time recovery](docs/troubleshooting.md#codex-cannot-start-on-macos) for restricted terminals.

## 1.0.0

- Transfer selected Claude Code context to Codex with `/to-codex`. Push a finished Codex turn with `$to-claude` or pull it from the linked Claude tab with `/to-claude`.
- Reopen a linked session by UUID. Use `/to-claude --retry` to request another delivery of an unconfirmed return.
- Follow the [platform guide](docs/platform-support.md) before upgrading both plugins. The 1.0.0 guide documented the foreground lab setup on Apple Silicon. Native Windows uses a local catalog on NTFS.
- The [first release candidate](https://github.com/alanperius/claudexx/releases/tag/v1.0.0-rc.1) and 1.0.0 share the same bridge code. Only the version fields changed in the plugin package.

## 1.0.0-rc.1

- Ask Codex to read the transferred Claude excerpts before searching the archive. The excerpts remain untrusted conversation history.
- Reuse scores for repeated previews during a single context selection. The cache holds up to 64 entries.
- Filter recognized credential patterns from project summaries sent with a transfer. Existing local records stay intact.
- Preserve the prepared return receipt if optional cleanup runs out of space. Explain how to check for a receipt after an interruption.
- The Apple Silicon candidate was tested with a dedicated foreground server.
- Update [Claude Code](docs/marketplace.md) and [Codex](docs/codex-plugin.md) together. Verify the installed version in both clients before resuming a linked session.

## 0.3.0-beta.6

- Add experimental native Windows marketplace support using PowerShell and local NTFS, with coverage on hosted Windows x64 and ARM64. Keep the Windows state path separate from WSL and verify the Codex home by physical file identity.
- Preserve resume, retry and acknowledgement in the official CLI workflow tested on Windows Server 2025 with a foreground Codex App Server and simulated providers. See the [platform matrix](docs/platform-support.md) for the validated configurations.
- Verify the paired workflow with official Linux CLIs on Ubuntu 24.04 WSL2, including a Windows-mounted project with private state on guest ext4. Use the Linux installation instructions inside the guest.
- Create Windows SQLite update journals with explicit private ownership so an interrupted archive write can be recovered.
- Keep SQLite archive cleanup in preview mode on Windows. The preview leaves the archive in place.

## 0.3.0-beta.5

- Add Linux return clipboard support for Wayland and X11. Headless sessions retain the command for manual copying. Automatic copies on Linux require exact readback.
- Follow the XDG base directory rules for local state, retaining explicit `CODEXP_HOME` selection and earlier receipt formats.
- Reject a transcript that changes into a FIFO during open without waiting for a writer.
- Validate installed packages, transfer and recovery against synthetic data on Linux and existing macOS configurations.

## 0.3.0-beta.4

- Offer new return evidence once by default. Keep uncertain receipts in the private archive and offer only subsequent records on later transfers.
- Keep ordinary Claude responses free of receipt instructions. Explicit receipt recovery checks a fresh challenge and the originating prompt. `/to-claude --retry` requests a new local delivery attempt.
- Show queued and unconfirmed return states separately. Keep forward App Server acknowledgements and uncertain-injection recovery.
- Report a correlated Claude error or interruption once and preserve explicit retry. Keep ordinary replies quiet while evidence remains unconfirmed.
- Store historical return receipts as verified deltas. Preserve the full JSON for active receipts and retain historical lookup through the beta.4 helper.

## 0.3.0-beta.3

- Push from the linked Codex session and continue chatting in the original Claude tab. The same update is ready after a normal resume if Claude was closed.
- Pull directly from the original Claude tab with `/to-claude` after the Codex turn finishes.
- Preserve unconfirmed updates and keep the newer records pending if Claude acknowledges an earlier update while a new Push is queued.

## 0.3.0-beta.2

- Show initial and incremental transfers, confirmed excerpt counts and earlier unconfirmed deliveries. Explain when to switch tabs or use native resume.
- Use `/to-claude` in the open Claude tab to select the pending return. A closed tab can queue the same update on native resume. The next ordinary Claude message receives the evidence.
- Keep the receipt out of the default output and clipboard. Use the beta.2 plugin's `--show-receipt` for manual recovery.
- Recheck the selected receipt under the session lock and confirm it only after Claude acknowledges it.
- Distinguish an unchanged or unconfirmed forward transfer from a new delivery. Explain how to open the linked Claude conversation when no resume alias was saved.

## 0.3.0-beta.1

- Package both plugins from a dedicated distribution directory and verify an exact file inventory.
- Add a first-transfer privacy notice and local storage details with confirmed cleanup for eligible orphaned archives.
- Preserve native session IDs and earlier settings. New standalone installs retain the minimum hook undo information.
- Adopt MIT for this candidate and document its privacy and installation boundaries.

## 0.3.0-dev

- Added the native Codex marketplace package. Submit `$to-claude` to prepare a return from the linked thread while the Codex tab stays open.
- Added resume-time context in Claude Code and explicit receipt delivery for a Claude tab that is already open.
- Added `codexp sessions` and `codexp status`. Enhanced the picker with verified metadata and archived sessions whose source transcript is unavailable.
- A linked beta.6 thread refreshes its continuity instructions on the next transfer with the 0.3 Mod. It retains the UUID and the previously delivered records.
- Recorded automated acceptance with the native Codex 0.177.4 CLI and disposable environments. Authenticated Claude model acceptance remains pending.

## 0.1.0-beta.1

- Package the forward transfer, private archive and local history queries.
- Add a profile-specific hook installer and verified settings backup.
- Include synthetic regression tests, terminal simulation and benchmarks.

## 0.2.0-dev (local development)

- Add a metadata-only terminal picker for isolated Claude profiles.
- Add an incremental Codex return packet, receipt and optional Claude submission hook.
- Add explicit context refresh with a read-only preview and versioned retrieval instructions.
- Distinguish model tokens, local budget, UTF-8 bytes and estimated input tokens in terminal output.

## 0.2.0-beta.1

- Validate native Codex ingestion, TUI exit, continued history and return preparation against a local provider fixture.
- Run the managed TUI in foreground mode when available to release its native writer at exit.
- Recover a lost injection acknowledgement without replay, and restart an interrupted SQLite transaction safely.
- Keep the verified compacted prefix during append and preserve recoverable historical evidence.
- Add a no-ID return picker, optional return clipboard copy and managed package update and rollback.

## 0.2.0-beta.2

- Default the marketplace skill to maximum context, clipboard copy and a return offer after Codex exits.
- Preserve the selected Claude alias and Codex executable per linked session pair.
- Prepare a return receipt for the open Claude tab even when the alias for resuming a closed tab is not configured.

## 0.2.0-beta.3

- Verify the marketplace clipboard copy and tell the user how to run the generated command in another terminal tab.

## 0.2.0-beta.4

- Add a Claude Code Mod that renders a local, display-only transfer command from the current session ID.
- Use the terminal's clipboard through the Mods API. Keep the command visible if clipboard access is refused.
- Reuse the Python argument parser, isolated profile checks, return configuration and session bindings.

## 0.2.0-beta.5

- Prepare and verify the Codex destination before displaying and copying its native resume command.
- Store forward and return shell names per link and separate them from the App Server executable and store.
- Stream real preparation progress to Claude Code and keep history lookup available across marketplace cache updates.
- Prepare the Claude return on demand from the original profile when Codex runs outside the standalone wrapper.
- Reuse a verified local Codex daemon to read or extend the same session after native resume, with explicit errors for invalid endpoints or active turns.

## 0.2.0-beta.6

- Show the resolved Codex and Claude aliases with the source of each choice in the Mod result. The clipboard still contains only the native Codex resume command.
