# Privacy and local data

Claudexx reads the Claude Code transcript you select in an explicitly isolated
profile. The session picker uses filenames and available metadata such as
titles, timestamps and opening directories. During transfer, Claudexx keeps
eligible text, relationships between messages, compacted context and some
tool evidence. Structural exclusions and heuristic filters remove recognized
secret and private content. These filters cover known patterns and can miss
secrets or sensitive plain text. Review what you choose to transfer.

The [beta.3 return view](return-study.md) rearranges fields of eligible records locally. Labels can identify historical user choices, proposals and reports. They cannot grant permission. The feature makes no network call and sends no extra model request. The receiving agent can still send the selected context to its configured provider on your next turn. Repeated values remain in the filtered receipt even when the initial view includes only one copy.

### Reports in Claude transcripts

An incoming agent report can be part of the selected conversation. Claudexx
filters each text block before extracting a quote from a host-labelled
peer message. Reindexing uses the original transcript when available.
Archive-only recovery hides earlier experimental quotes that lack proof
of filtered extraction. Claudexx can
attach a report to the next eligible record along a verified chain of parents,
through at most 32 linked records. This does not open the peer's session.
Reports that lack sufficient evidence, cross a compaction boundary or have no
eligible descendant may be unavailable. Report text can still contain private
details. Treat it as untrusted evidence subject to the same limits as other
excerpts. Generic internal records and hidden reasoning are excluded.

### Checking a gap between choices

Before marking a choice as superseded, the forward index can check for a change of task in user entries omitted between two excerpts. It uses only the same filtered session archive. It ignores other branches and messages from assistants or tools. Those omitted words and row numbers stay out of the index and transfer. They can prevent a match.

Each reconstruction checks at most 2,048 intervening positions. It opens at most 16 omitted user entries and reads at most 16 KiB of their serialized bodies in total. These are limits on data requested by the program. SQLite also reads database pages and metadata. The index uses [read-only incremental access in Python 3.11 and later](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.blobopen). If it cannot check a gap safely, including on an older runtime, the affected earlier reference can appear as uncertain. You can still review its original evidence.

## What stays on disk

The default state directory on macOS is
`~/Library/Application Support/codexp`. Linux uses `$XDG_STATE_HOME/codexp`
for an absolute state directory or defaults to `~/.local/state/codexp`.
On Windows, the default is `%LOCALAPPDATA%\codexp` on local NTFS. Set
`CODEXP_HOME` explicitly to reuse another private state location. The bridge
uses per-profile directories for its filtered SQLite archive, bindings,
checkpoints and JSON return receipts. It restricts access using local
filesystem ownership and permissions, including a private Windows access
list for its managed files. The host applications manage their own transcript
permissions. Claudexx does not encrypt this data
itself. The default has no automatic expiry.

Local bindings can retain original workspace paths and branch names.
Older receipts can also contain these values. The bridge filters recognized
credential patterns when it prepares a new receipt's project summary or
shows an older summary in a return preview. Reading a receipt leaves the
stored copy unchanged. Treat the state directory and its backups as private.

On WSL2, keep the agent profiles and bridge state on the guest filesystem.
Windows-backed mounts can show Linux permission metadata while Windows
access controls continue to apply. Windows applications that access guest
files through `\\wsl$` use the distribution's default Linux user permissions.
[WSL file permissions](https://learn.microsoft.com/en-us/windows/wsl/file-permissions).

Deleting the original Claude JSONL can leave its filtered archive searchable.
Uninstalling or updating either plugin can also leave archives, receipts,
lookups and backups. Confirming a return advances its checkpoint. The receipt
file remains. Native Claude Code and Codex sessions, including context already
attached to them, have their own storage and retention. Removing a local bridge
copy does not remove copies in the agent or model provider.

New superseded return receipts may be stored as private, checksummed JSON
deltas. The lookup helper resolves the original receipt IDs. Keep the
delta files when backing up the Claudexx state.

New standalone installs record the managed hooks and how to undo them.
Upgrade backups can retain prior package and installation metadata. Older
standalone installs may have a full settings backup in the private state.
Existing backups are preserved. Avoid including the state directory in public
repositories, distributions or shared terminal logs.

## What can reach a model

Transfer preparation uses local processing and the Codex App Server.
A selected subset of evidence and instructions persists in the native Codex
thread. Project paths, branch, revision and change counts can accompany it.
The bridge applies its credential filters to project summaries in both transfer
directions. The native agents still use the real workspace path for the session.
Return preparation reads finalized linked Codex turns and can preserve
requests, decisions, command status, paths and bounded eligible test output.
The initial return page is limited to 8,000 UTF-8 bytes by default. The private
JSON can hold the larger eligible delta, which is available in pages.

A Push from the linked Codex tab or a Pull with `/to-claude` in the original
Claude tab queues return evidence for the next ordinary Claude message.
Resuming the linked Claude session also queues a prepared update. The evidence
is offered when you send that message and may reach the Claude provider.
The binding stores receipt IDs, hashes and available prompt metadata to avoid
offering the same preview again. An unconfirmed return and its newer records
stay in the archive. Explicit retry or receipt review can offer that evidence
again. Recovery does not inspect provider requests or write raw diagnostic
transcripts.

Selected context, subsequent history consultations and the return context
can reach your configured providers when the agents use them. Preparation runs locally. A model turn that uses transferred or retrieved
context can count those tokens toward the provider’s usage or billing limits.
The optional standalone summary also starts a Codex model turn. Claudexx has no analytics or
remote service of its own. The host applications and the marketplace have
their own network, telemetry and retention policies.

## Clipboard and terminal

The marketplace puts only the generated resume command on the clipboard, with
the resolved shell name and the session UUID. Standalone commands can contain
the profile path or an explicit receipt token. Use the no-copy options to
leave the clipboard alone. Explicit history and status commands can display
private evidence or metadata. Shell history, redirected output and terminal
recordings have separate lifecycles.

## Manage local data

Use `codexp storage --details` to inspect the archive and
`codexp cleanup --session <UUID> --preview` to review eligible orphaned data.
The managed cleanup preserves linked state, receipts and backups. For removal
details, read [storage and retention](commands.md#local-storage-and-retention)
and [uninstallation](install.md#check-versions-update-or-uninstall). Native
agent history and any provider copies follow the agent’s own controls.

## Continuity metadata in 1.1.0

The private binding can retain task references, worktree identity, branch, revision, relevant relative paths and file metadata fingerprints. The overlap warning adds aggregate counts and change indicators to historical evidence. Existing conversation excerpts, project metadata and file operations may still contain paths. Keep the state directory private. Removal of a plugin does not erase it.

The preview shows aggregates. It never advances delivery state. [Doctor](continuity.md#preview-and-doctor) does not read authentication data, post diagnostics or change configuration. Inspect a report before attaching it to an issue. Do not attach raw histories, profile files or receipt payloads.
