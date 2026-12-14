# Architecture

The personal Claude Code hook verifies the source UUID and physical transcript path, blocks the expansion before inference, and returns a command. An explicitly requested copy uses the macOS clipboard and contains only the command.

The CLI streams JSONL, filters and indexes eligible evidence locally, preserves lineage and eligible prior compacted context, and retains per-excerpt fingerprints in a per-profile binding. An existing native thread ID is reused on successful imports. The marketplace Mod delegates preparation to the same Python CLI and displays the resume command only after it verifies the destination. App Server requests use JSON-RPC over local stdio or the native daemon's Unix WebSocket. The daemon transport validates the published socket, peer user and reported Codex home before exchanging context. An invalid existing endpoint fails closed. A retained pending marker blocks unsafe re-injection if the acknowledgement is uncertain. File locks prevent concurrent activity through codexp for that binding.

The model window and local budget are in tokens. The local selection also uses a conservative UTF-8 byte limit. The displayed token estimate is approximately one token per three UTF-8 bytes and is intended for comparison. History queries use a separate byte budget. The model's own context management remains authoritative.


```mermaid
flowchart LR
    A["Selected Claude session"] --> B["Local filtering and archive"]
    B --> C["Linked Codex thread"]
    B -. "On-demand history" .-> C
    C --> D["Private return receipt"]
    D --> A
```

## Session identity and transport

The profile's filesystem identity and the Claude UUID select a binding. The Codex UUID and task ID remain in that binding, along with forward and reverse checkpoints. The profile path selects a separate state directory per profile. Project and worktree inspection supplies a fresh snapshot where possible, and records the absence of a successful Git read. It does not assign local changes to an agent.

The reverse path reads the exact native thread with App Server `thread/read` and pages `thread/turns/list` until the last acknowledged turn. It verifies the anchor and rechecks the head. It preserves textual user messages, plans and assistant replies, observed command status, bounded allowlisted test output, observed file-change paths and compaction markers. It omits free-form tool/MCP bodies, patches, images, hooks, reasoning and approval records. Bridge-originated envelopes, lookup results and exact duplicate returned text are suppressed. Informal paraphrases have no reliable agent provenance.

The packet is private and checksummed. The emitted shell line contains an original Claude UUID and an opaque receipt, never the evidence. The opt-in `UserPromptSubmit` hook adds a bounded evidence page to the exact session. It records delivery separately from acknowledgement. Only a successful `Stop` carrying the matching response marker advances the checkpoint. A quota error, interruption or omitted marker leaves the receipt pending. The fallback reads the packet through `codexp return-history` and supports explicit acknowledgement. Unconfirmed packets and previously prepared copies are retained. The transfer reserves the lock while its Codex terminal is open. Close standalone instances of the same native thread before another transfer.

A refresh previews or appends evidence on the existing thread, plus new versioned instructions when needed. The preview uses the existing archive and does not append native context. Updates verify prior excerpt fingerprints. A missing injection acknowledgement stops retries for the binding to avoid an uncertain duplicate. Where a native thread is already in use, its occupancy can be unknown. Updates therefore have a smaller additional input ceiling and retain the model's native context management.

If the transcript supplies no authorized working directory, new Codex sessions start in a private per-session directory. Codex is resolved from PATH and inherits normal CLI preferences and its sandbox. Interactive shell aliases are only emitted for the caller to run.

## Codex plugin and session catalog

The Codex plugin passes the official hook's session and turn IDs to the shared Python bridge. It requires a unique link to that exact Codex home and verifies the physical Claude profile. It obtains evidence from finalized turns through the native App Server. It skips only the hook's own turn and stops if another turn is active or the checkpoint has changed. The hook has a short local deadline and leaves Git verification to the next agent. `continue: false` stops the transfer command before inference through Codex's normal hook UI.

An explicit return flags the pending receipt for Claude's `SessionStart` event when resuming the exact source session. For an open Claude tab, the printed receipt triggers the existing `UserPromptSubmit` path. Both paths use the same pending packet and the same `Stop` acknowledgement. The Codex tab can remain open while Claude incorporates the result.

The catalog uses the selected profile's metadata index, safe filenames, file stats and private binding metadata. It distinguishes the original opening directory from the directory last confirmed by Codex. Both fields can be unavailable. A missing source transcript leaves an eligible archive discoverable by UUID. Listing reads neither transcript contents nor SQLite archives.

## Candidate recovery and lifecycle

A durable write-ahead record names the target thread, the source revision, exact excerpt fingerprints and the payload digest. A successful response commits the delivered watermark. A lost response retains the plan. Recovery verifies it against the archive and records the excerpts as unconfirmed, making them available on demand while suppressing any automatic replay. Codexp sends no native request during local recovery.

An incremental append across compactions can keep older lane classifications after proving it reaches the previous leaf through an unchanged prefix. An in-place source change or a divergent path still receives the full validation. SQLite may roll back a hot journal when writable ingestion resumes. It does not repair through the read-only history command.

Codexp runs its own TUI in foreground mode when the native CLI supports that option, so a normal exit releases its writer before the optional return collector reads the conversation. Other Codex surfaces still own their native writers independently.

## Distribution boundary

Both catalogs point at a single plugin directory. The explicit distribution
inventory also drives the installable ZIP, the standalone zipapp and the private
lookup helper. The Git repository additionally contains tests, benchmarks and
documentation for contributors. Private user state is outside all of these paths.
