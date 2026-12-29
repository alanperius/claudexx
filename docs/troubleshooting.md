# Troubleshooting

## Previous session available

If you closed Codex, run `/to-codex` again in the original Claude conversation. If a conversation branch changed, previously sent excerpts may no longer be on the active path. This refers to the conversation history, not a Git branch. Claudexx stops the update to avoid mixing the two histories.

**Could not verify the conversation path** means Claudexx could not trace the connection to previously tracked excerpts. A missing parent after compaction or a circular chain of message IDs can cause this warning. The warning alone cannot establish that you switched conversations. Keep the original transcript and binding. If the missing connection becomes available, `/to-codex` can verify it on the next transfer.

Starting in 1.1.3, the ordinary `/to-codex` command can recover one specific break after automatic compaction. Claude sometimes lists a final in-memory event that was never saved as a message. Claudexx checks both lists of retained IDs, the summary, the path to the root and the previous transfer before using the last verified event. It can recheck an archive already indexed by 1.1.2. Finish any active work, update both plugins and reopen the same conversations. Run `/to-codex` in the original Claude conversation. Check for **Transfer ready** and the new excerpt count. Recovery keeps the existing Codex UUID and the usual context budget.

If verification still fails, keep the files and the link intact. A preview of a transcript over 32 MiB reads the last indexed state and cannot perform the repair itself. Returning to 1.1.2 can bring back the warning because the older reader lacks this check.

When the previous link and destination still verify, the warning includes the original resume line. Paste that line at the shell prompt in the second tab. If copying failed or you used `--no-copy`, copy it manually. **Reopening does not synchronize the divergent messages.** Check the last shared decision before continuing. To continue syncing the original path, return to that conversation branch and run the transfer again.

**Last recorded sync** shows the last direction and UTC timestamp saved with the link, when available. A Codex → Claude sync tells you when an update went back to Claude. It says nothing about newer Claude messages reaching Codex. The timestamp cannot tell you which individual excerpts fit the transfer.

In the other direction, a changed or missing acknowledged Codex turn also stops the update. A verified Claude conversation can still be reopened with its saved alias and UUID. Without a known alias, use the displayed Claude ID to identify the conversation in the correct profile. An earlier pending return may still be offered on resume.

If the command is missing, do not paste stale clipboard contents or pick the newest session by folder. Check the original profile, Codex home, worktree and session. A replaced transcript, an unverified destination or an uncertain injection requires separate investigation. Keep the existing binding and history.

## Codex mentions another project

First check whether Claude reported **Transfer ready** or **Previous session available**. In the latter case the old Codex conversation still has its earlier context. In a shared workspace, Codex may also load [project instructions](https://developers.openai.com/codex/guides/agents-md/) for the working directory. Mentioning a project in those instructions does not identify it as the subject of your question.

Before acting, check the project and the last decision in the original conversation. For example, ask “For the Orchard project, what was the last decision in the transferred Claude excerpts? If it is missing, say so.” A reminder can clarify scope but cannot recover an unsent update. Keep existing project instructions and permissions in place.

## Plugin registration after an update

If registration fails but Claude still lists the command under Claudexx, restart Claude Code in the same profile to load the updated plugin. Check `/plugin` if errors persist. A registration warning and a conversation path warning concern separate checks. The `--claude-alias` option controls the return command and cannot repair a missing parent.

## Codex resumes an older task

Check the transfer result first. If it says **Transfer ready**, use the linked
thread in the same Codex home. When upgrading an earlier transfer, run
`/to-codex` once in the original conversation to make the new selection
available. Reopening the old UUID on its own cannot add missing evidence.
A later Codex turn may have changed the task. Background events can also be
incomplete. If an approval, operation or result is uncertain, verify it before
acting. Keep the existing sandbox and project instructions in place.

## Codex misses a detail from Claude

Check the Codex UUID against the one shown in the original Claude tab. Use the same Codex home. Several conversations can share a folder. If you have continued working in Claude since the transfer, run `/to-codex` in that same tab to send new material.

A transfer selects excerpts within a size limit. You can ask “What did we decide about the database in the Claude excerpts already in this chat?” If the answer still lacks a detail, review the original conversation. To search the filtered local archive, allow a history lookup for that topic. Keep passwords and other private values out of search terms. A missing answer alone does not tell you whether the excerpt was sent.

## Codex cannot start on macOS

If the Codex tab disconnected, finish any active work and reopen the same
UUID with the original copied line. Codex normally starts or reconnects its
own service. If a link is already open and working, keep using that tab.

If Codex specifically reports a background startup restriction and suggests
`--no-daemon`, go back to the original Claude conversation. In 1.0.1 and later, run
`/to-codex --no-daemon` and paste the new line as printed. Claudexx includes
the flag, your alias and the same UUID. The choice applies to this invocation.
Finish the Codex turn and use `/exit` before the next forward update if Codex
holds the writer. Run the same recovery command in Claude to continue.

An invalid endpoint or a mismatched home requires checking the account and
`CODEX_HOME` in both tabs. Leave existing processes and socket files alone.
The recovery command refuses a visible endpoint. If you used the 1.0.0
foreground instructions, finish active work in that session before changing
connections. [Why the lab behaved differently](architecture.md#native-resume-on-macos)

## Codex asks which working directory to use

When the terminal directory differs from the directory recorded in the session, Codex may ask which directory to use. Choose **Use session directory** or press Esc to use the recorded directory on Codex 0.177.4. The short `codex resume <UUID>` command leaves that choice with Codex. Users who want to make a standing choice can set the native `resume_cwd` preference. [Codex configuration sample](https://learn.chatgpt.com/docs/config-file/config-sample)

## Codex shows Hook stopped after preparing the return

Codex 0.177.4 uses this native heading when the trusted hook stops the shortcut before inference. **Claudexx — Transfer ready** confirms local preparation. The return remains pending until Claude acknowledges it. If the result reports a missing link, use `/to-codex` once from the original Claude conversation with the matching 0.3 plugin to register the profile. For an active or incomplete earlier turn, let it finish and submit the shortcut again.

## The Claude shortcut is missing

The skill and hooks must be available to the isolated Claude profile. Check version compatibility and open a fresh Claude tab if it still has the old definitions. If a different component owns `/to-codex`, use `/claudexx:to-codex` with the Claudexx Mod loaded. The standalone picker can select an existing transcript without calling Claude.

## Codex asks the model about the shortcut

Open `/hooks` and review the Claudexx hook, then submit `$claudexx:to-claude` by itself after the current turn. If you prefer to leave the hook disabled, run `/to-claude` in the original Claude tab instead. A new plugin version can require a new trust review. The Codex plugin beta.1 handles the plain shortcut. Use the Claude beta.2 plugin's `/to-claude --show-receipt` for recovery until you also update Codex to beta.2.

## A decision or test result seems to be missing in Claude

Check the record number in the [return overview](continuity.md#reading-the-return-overview). A repeated pattern can show its literal text and count. Each run remains separate. An exit code alone cannot establish which tests passed, failed or never ran. Use the history hint for missing details. Treat previous commands as evidence only.

Use the full-evidence command for the same receipt to see more filtered history. Some references can point outside the initial view. If the task changed or a constraint was withdrawn, check the later messages before acting. Avoid acknowledging a receipt just to inspect it.

If two tasks used the same name, look for a user heading between them. The index can preserve both historical choices. An earlier choice can appear uncertain when a [gap between excerpts](privacy.md#checking-a-gap-between-choices) is too large to inspect.

## Return waits or the receipt remains pending

Wait for the Codex turn to finish. For Push, confirm **Ready for your next message** in Codex and send an ordinary message in the original Claude tab. For Pull, run `/to-claude` in that tab and then send your message. Close and reopen the affected tab if it still has the old plugin loaded.

### Recover an unconfirmed Claude update

An interruption, authentication error, quota error or ordinary reply can leave an attempted return unconfirmed. New records can still be transferred. Claudexx keeps the full pending receipt and skips previously attempted records on ordinary prompts. If a concurrent update changed the selection, finish the transfer and try again.

If the host correlates a failure or interruption with that attempt, Claudexx can show a recovery notice on the next ordinary prompt. After an abrupt exit, use `codexp status` in the same profile to inspect unconfirmed returns.

Run `/to-claude --retry` in the linked Claude tab to requeue the pending receipt. Your next ordinary prompt receives a bounded preview. Use **Full evidence** in the recovery output to look up the remaining records. If you need to inspect or confirm it explicitly, use `/to-claude --show-receipt`, then submit the displayed recovery prompt in the linked Claude conversation. On hosts that report the same prompt ID at submission and completion, the recovery prompt can confirm the preview with a fresh challenge. To verify and acknowledge it locally, use the packaged CLI with `codexp return-history <Claude UUID> <receipt UUID> --ack` in the linked profile. Acknowledge only after verifying the evidence you want to confirm. Closing Codex is only needed if a legacy standalone wrapper is holding the binding.

After rollback to a version that cannot read archived return receipts, use
the lookup helper named in the original **Full evidence** command. The active
receipt remains available in the older JSON format. If the helper reports a
malformed receipt or segment, keep its files and avoid acknowledging the
update until you can inspect the evidence with a verified helper.

## Claudexx cannot verify the linked Codex home

Reopen the original Codex session with the `CODEX_HOME` used when you linked
it. If an alias selects a different home, return to the original alias and
try again after the turn finishes. An ephemeral session has no persistent
history. Use a saved Codex session for a new link. Claudexx keeps the existing
binding and its pending receipts when the reported history location does
not match.

## The App Server lost an injection acknowledgement

Preview recovery using `--recover-injection --preview` with the original Claude UUID or linked Codex UUID. Run again without `--preview` to unblock future transfers. The patch preserves the batch as unconfirmed and excludes it from later automatic injection. Its complete evidence remains accessible through `codexp history`. The installed App Server's item list does not expose raw injected context as an independently verifiable delivery receipt. The local recovery sends no request to Codex. Bindings created by pre-recovery code may lack the saved excerpt manifest and remain blocked for inspection.

## Claudexx reports full storage or denied local access

For full storage, free space where Claudexx keeps its state and try the command
again. For denied access or read-only storage, check access to the selected
Claude profile, Claudexx state and Codex home. Keep the existing binding and
its profile while you check them.

If return preparation was interrupted, run `/to-claude` again in the linked Claude tab
to check the update. That check can reuse the receipt if preparation finished
before the interruption. Use the [unconfirmed update instructions](#recover-an-unconfirmed-claude-update)
when you explicitly want to offer an earlier preview again.

## SQLite recovery or a replaced source

If a writer stops abruptly, rerun the writable transfer to let SQLite recover its own committed revision before ingesting. A history-only query keeps its read-only behavior. An unexpected transcript replacement, a changed prefix or a divergent native turn is checked against the prior binding. Where the source cannot be verified, the prior valid state remains available.

## Model window and token estimates

The CLI distinguishes known model window, local token budget, conservative UTF-8 input limit, actual prepared text bytes and estimated input tokens. JSON transport escapes are separate from prompt text. A resume with unknown occupied context uses a smaller additional ceiling. A provider may apply its own tokenizer and compaction policy.

## Codex says the thread has an active writer

Codex holds an exclusive native writer for a loaded thread. In CLI 0.177.4, the shared background server can retain this writer after a TUI exits. Marketplace transfers reuse the verified daemon of the selected Codex home. Finish any active turn before preparing new context or returning. When the CLI advertises `--no-daemon`, the standalone wrapper uses it for the TUI it starts so a normal exit releases its writer. Both paths use the CLI's usual sandbox and approvals. [Codex developer commands](https://learn.chatgpt.com/docs/developer-commands)

If Claudexx reports an invalid control socket or handshake, confirm which local `CODEX_HOME` the terminal command uses and check the matching Codex daemon status. Claudexx leaves the existing link and daemon in place so you can retry in the correct local environment.

## Cleanup stopped or a recovery archive was reported

Use `codexp storage --details` to see the selected profile and the preserved
recovery files. A cleanup confirmation is valid only for the archive versions
shown in its preview. A live source, active reader or changed state requires a
new preview. A recovery item marked as an extra link already refers to the
active archive. Review the paths before handling a retained item manually.


## GitHub asks for an SSH key

Use the full HTTPS commands in the [installation guide](install.md#install-from-github-over-https).
The repository is public. GitHub authentication and SSH are optional for
installation. If your existing marketplace points to SSH or to a local
checkout, follow the corresponding [Claude](marketplace.md#update-or-roll-back)
or [Codex](codex-plugin.md#update-or-roll-back) instructions before changing
its source.

## Linux says manual copy is needed

The command remains in the output when no clipboard is available or its
contents cannot be verified. Use the displayed command. On Wayland, install
both `wl-copy` and `wl-paste` if you want automatic copying. On X11,
`xclip` or `xsel` can use the clipboard selection. SSH and headless
sessions can use the command without a clipboard.

## WSL asks for guest storage

Run both Linux CLIs inside the same WSL distro. In that guest, check where
`CLAUDE_CONFIG_DIR`, `CODEX_HOME` and `CODEXP_HOME` point. Put the profiles and
bridge state under the guest home filesystem. Paths under `/mnt/c` can still
give both agents a project working directory. Drop any overrides for Codex or
Claudexx that point to Windows-backed data when setting up a fresh guest
installation. For an existing link, keep its original state and profiles for
recovery before choosing another location.

[Set up the Linux CLIs and an isolated profile](install.md#native-windows-and-wsl2).

## Windows reports a profile or permission error

Start both CLIs as the same standard Windows user. Use a Claude profile and
Claudexx state directory on local NTFS. If you already use `CODEX_HOME` or
`CODEXP_HOME`, set the same values in the terminals that use those stores.
For a stored link, preserve its original profile and choose that conversation
again. The transfer leaves the prior archive available when it cannot verify
a path or the local Codex endpoint.

The generated command can be copied manually when the Windows clipboard is
unavailable. The local archive inventory remains available through
[`storage --details`](commands.md#local-storage-and-retention).

## Windows native Codex cannot attach to its local daemon

Codex's managed daemon requires a non-elevated terminal that permits detached
child processes. Use the same `CODEX_HOME` in the Codex and Claude terminals.
For automatic attachment, the canonical socket address must fit within 108
bytes including its terminator. For a fresh setup, choose a short local
`CODEX_HOME` path. A junction to a longer path does not shorten the canonical
socket address.
For a foreground setup, keep a separate terminal running
`codex app-server --listen unix://` as the same standard user and with the
same `CODEX_HOME`. Use `codex --remote unix:// resume <UUID>` only for that
server you started. This command selects the socket explicitly and reports
an error if it cannot connect. For the managed daemon, use the short command
printed by Claudexx. The Windows Server and Windows 11 ARM64 session tests
used the foreground setup.
In the Windows Server fixture, the short `codex resume <UUID>` command loaded
the linked thread on the foreground server after only daemon auto-start was
disabled in the disposable config. The explicit command used the chosen
foreground endpoint with daemon auto-start left enabled. An invocation-only
feature override opened a recovery screen with Codex 0.178.0 in the hosted
fixtures. For an App Server you started yourself, use the explicit attachment
command above without changing daemon settings. [Earlier Windows attachment check](https://github.com/alanperius/claudexx/actions/runs/49695718995)

[Codex 0.178.0 daemon documentation](https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/app-server-daemon/README.md)

## A warning or missing preview in 1.1

Run `/to-codex --doctor` in the original Claude tab. If a cache or hook is missing, verify both installed versions, restart the affected tab after updating and check Codex hook trust. An interactive alias can work even if a subprocess cannot resolve it. Confirm the selected profile, Codex home and session directory. Do not change sandbox or approval rules to fix a missing command.

Review an overlap warning against your local Git diff. For a changed physical workspace, reopen the original worktree. A fresh preview of a large transcript may require a previously verified archive. Wait for a running Codex turn to finish before previewing a return. See [preview limits and recovery](continuity.md).
