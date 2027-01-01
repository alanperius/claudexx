# Architecture

The Claude Code Mod verifies the selected source UUID and physical transcript
path, handles the transfer before inference, and returns a command. Automatic
copying uses the available clipboard interface. Only the resume command is copied.

The CLI streams JSONL, filters and indexes eligible evidence locally, preserves lineage and eligible prior compacted context, and retains per-excerpt fingerprints in a per-profile binding. An existing native thread ID is reused on successful imports. The marketplace Mod delegates preparation to the same Python CLI and displays the resume command only after it verifies the destination. App Server requests use JSON-RPC over local stdio or the native daemon's Unix WebSocket. The daemon transport validates the published socket, peer user and reported Codex home before exchanging context. An invalid existing endpoint fails closed. A retained pending marker blocks unsafe re-injection if the acknowledgement is uncertain. File locks prevent concurrent activity through codexp for that binding.

Before publishing an imported archive or advancing its checkpoint, the
bridge rereads and hashes the consumed bytes from the open transcript. An
in-place edit can keep the same size and filesystem timestamps. If the bytes
differ from what was parsed, the bridge aborts the write and preserves any
previous archive. A later transfer can retry. The native agent may still
append to its transcript independently of the bridge.

Managed private files must have a single filesystem link. On macOS and
Linux, the bridge checks the archive and any existing SQLite sidecar before
opening the database. If a link shares one file between two profile
directories, the bridge stops and preserves both directory entries.

The model window and local budget are in tokens. The local selection also uses a conservative UTF-8 byte limit. The displayed token estimate is approximately one token per three UTF-8 bytes and is intended for comparison. History queries use a separate byte budget. The model's own context management remains authoritative.


```mermaid
flowchart LR
    A["Selected Claude session"] --> B["Local filtering and archive"]
    B --> C["Linked Codex thread"]
    B -. "On-demand history" .-> C
    C --> D["Private return receipt"]
    D --> A
```

## Forward continuity

Claude transcript roles alone do not identify authors. During ingestion the
bridge filters text before parsing envelopes. It checks host origin fields
and classifies each content block. A human correction can share a record
with a command or tool output. Only its human text can establish a decision.
The stable archive row numbers and delivery fingerprints stay intact. The
presentation layer distinguishes prose, operation requests, results, notices,
interruptions, administrative events and quoted peer reports. Some older
transcripts lack origin fields. In that case classifications are conservative
but a plain message can still be ambiguous. A package name alone cannot
prove that a preceding word is a CLI alias. A matching command envelope,
built-in CLI name or explicitly supplied alias can identify administration.
Otherwise the selector keeps the command-shaped text and subsequent reply
separate from project requests. It never evaluates an alias in a shell.
A review attached to a verified command can arrive on its own. If an
alias becomes known between transfers, the selector rechecks the awaiting
command against the confirmed archive row before classifying a later reply.

The selector reserves recent human exchanges and the latest stopping evidence
before distributing the remaining byte allowance across older records. Tool
identifiers connect operations to results or notices where possible. A pointer
such as `17 -> 21` means subsequent assistant text in the same stretch of
conversation. It cannot certify that a question was answered. A known open
prompt can carry over into an incremental selection. Background replies have
a separate timeline. An intervening notice leaves the command state intact
and cannot displace the last reply to a human request. A short auxiliary index
still requires an explicit goal to mark it current. Working directories,
repository snapshots and headings alone cannot establish the active project.

On a complete lineage, the selector also checks the start of
each of the two latest user exchanges for a short operation and its result.
It checks the physical parent links, message and tool identifiers, workspace
and branch consistency. The private archive counts tool IDs across the
eligible transcript, including filtered lookup calls. A duplicate in an
older segment vetoes a match in the new segment. One assistant preamble
may intervene before the call. If the transfer runs in the middle of
this sequence, the selector can verify the earlier part against confirmed
receipts for the same thread.
This extra allocation uses the remaining budget after the higher priority
excerpts. The pair must fit together within the total allowance, even
when the ordinary log quota is smaller. An already confirmed half can be
referenced by row number. Ordinary ranking and interruption evidence remain
independent of this check. Older, larger and ambiguous results can still
require an explicit history lookup.

The bridge uses [App Server injection](https://developers.openai.com/codex/app-server/)
to append versioned developer guidance and a separate assistant message
quoting untrusted history. The historical text stays out of developer
instructions. Guidance tells Codex to reconcile later native work and respect
pending decisions. The client enforces its own permissions. The bridge never
runs a command from the quoted text. An acknowledgement establishes delivery.
Comprehension and retention after compaction require separate checks.

When upgrading a linked thread, the bridge verifies earlier markers before
offering missed recent evidence. The extra pass is bounded by the existing
incremental limit. New rows still participate in ordinary selection. Confirmed
and uncertain markers are both excluded from automatic replay. A 1.1.3
receipt covers the original row. A newly recovered review attached to
that row has a separate fingerprint over the filtered quote, source block,
host identity and projection version. Only the missing report is appended.
Unconfirmed report receipts stay separate from confirmed row receipts.
When only the quote is sent, the binding tracks the source row to verify
lineage on refresh. The command itself gets no delivery receipt and does
not enter the task index.
On POSIX a writable forward transfer establishes the lock used by later
read-only lookups.

## Session identity and transport

The profile's filesystem identity and the Claude UUID select a binding. The Codex UUID and task ID remain in that binding, along with forward and reverse checkpoints. The profile path selects a separate state directory per profile. Project and worktree inspection supplies a fresh snapshot where possible, and records the absence of a successful Git read. It does not assign local changes to an agent.

On Windows, Claudexx opens managed state on local NTFS and checks ownership
and access through file handles. Participating writers use a byte-range lock
and publish private files with an atomic rename. The linked transcript
remains an external input. The bridge validates its saved prefix before
appending evidence and preserves the earlier archive if verification fails.
The local App Server uses a protected Windows AF_UNIX endpoint. The bridge
verifies endpoint identity, peer identity and the reported Codex home before
using it.

The reverse path reads the exact native thread with App Server `thread/read` and pages `thread/turns/list` until the last acknowledged turn. It verifies the anchor and rechecks the head. It preserves textual user messages, plans and assistant replies, observed command status, bounded allowlisted test output, observed file-change paths and compaction markers. It omits free-form tool/MCP bodies, patches, images, hooks, reasoning and approval records. Bridge-originated envelopes, lookup results and exact duplicate returned text are suppressed. Informal paraphrases have no reliable agent provenance.

The packet is private and checksummed. The marketplace shell line contains the original Claude UUID. Push selects the exact pending receipt for the next prompt and for resume in the same binding write under the session lock. Pull from the original Claude tab checks an existing packet or collects from the linked native thread on demand. That hook rechecks the selection under lock and adds one bounded evidence page alongside the next ordinary prompt. The confirmed checkpoint advances after explicit local acknowledgement or after `Stop` returns the fresh recovery challenge for the same prompt and receipt. Unconfirmed attempts leave the receipt pending. Manual recovery supports an explicit receipt and `codexp return-history`. The legacy standalone wrapper can hold the bridge lock until its Codex terminal exits.

A refresh previews or appends evidence on the existing thread, plus new versioned instructions when needed. The preview uses the existing archive and does not append native context. Updates verify prior excerpt fingerprints. A missing injection acknowledgement stops retries for the binding to avoid an uncertain duplicate. Where a native thread is already in use, its occupancy can be unknown. Updates therefore have a smaller additional input ceiling and retain the model's native context management.

If the transcript supplies no authorized working directory, new Codex sessions start in a private per-session directory. Codex is resolved from PATH and inherits normal CLI preferences and its sandbox. Interactive shell aliases are only emitted for the caller to run.

## Codex plugin and session catalog

The Codex plugin passes the official hook's session and turn IDs to the shared Python bridge. It requires a unique link to that exact Codex home and verifies the physical Claude profile. It obtains evidence from finalized turns through the native App Server. It skips only the hook's own turn and stops if another turn is active or the checkpoint has changed. The hook has a short local deadline and leaves Git verification to the next agent. `continue: false` stops the transfer command before inference through Codex's normal hook UI.

A resume of the linked UUID queues the same receipt. Ordinary prompts receive an armed update. Slash commands and shell shortcuts keep it pending. If a newer Push arrives while Claude is responding, an acknowledgement of the older served packet advances the checkpoint only for that packet. The bridge verifies its full record prefix, retains the newer suffix under a fresh receipt, and publishes the new selectors with the checkpoint in one atomic binding write. For an ordinary Claude prompt, the hook records the receipt, checksum and available prompt ID before returning the preview. This is an attempt. A later prompt skips the attempted portion and can include newer records. The confirmed checkpoint and the archived evidence remain available for explicit recovery. A process killed before printing can leave a recorded attempt, so the retry is explicit. On rollback to an older plugin, its earlier replay rules apply.

The Claude hook contract exposes `additionalContext` and separate `Stop`, `StopFailure` and interruption events. A completed response alone does not identify what was sent. The Mod turn events expose turn IDs, and a laboratory `http.fetch` observer could see loopback requests, but observation of engine HTTP can be restricted by host policy and its envelope does not expose a turn ID. Claudexx does not inspect these requests. Explicit receipt recovery can accept the fresh challenge returned for the exact submitted prompt. A local explicit acknowledgement is also available. The retained receipt can be larger than the preview. See the [Claude hook contract](https://code.claude.com/docs/en/hooks#userpromptsubmit) and [Mod request reference](https://code.claude.com/docs/en/plugins/mods/reference#fields-on-claude-codes-own-httpfetch-requests).

Bridge protocol envelopes retain their provenance filters. An ordinary model reply can quote prior evidence and still be part of the conversation when transferred. Text similarity cannot distinguish that reply from a new decision reliably.

`StopFailure` and `Interrupt` describe a failed or stopped turn. Claude can emit either after transmitting context or beginning a response. The Mod correlates `turn.start` and `turn.complete` with the recorded main-conversation prompt to capture an error or abort for a single recovery notice. The receipt and checkpoint stay intact. Exiting the process can leave only an unconfirmed attempt, which remains visible in status. See the [failure and interruption hook contracts](https://code.claude.com/docs/en/hooks#stopfailure) and [Mod turn events](https://code.claude.com/docs/en/plugins/mods/events#follow-a-turn).

The [beta.3 return presentation](return-study.md) sits between receipt selection and the initial hook response. The index supplies only the labels and positions that fit the current view. JSON values stay quoted inside untrusted history. The renderer charges the ordinary representation before shortening a complete record. It can reuse a displayed command output within the same overview and turn. It never writes those display references into an archive or a checkpoint. Full history pages retain their previous representation and byte offsets.

An explicit user heading for a goal, task or project can end the range in which a replacement applies. Earlier choices retain their own references. The index does not infer a shared task from matching names. In the Claude archive, an omitted user message between two candidate choices can veto a match. The [bounded check](privacy.md#checking-a-gap-between-choices) cannot add a message to the selected evidence.

New cumulative receipts store immutable record suffixes on disk. A retained receipt ID reconstructs its exact checksummed packet through the receipt lookup helper. The bridge first durably publishes the delta and the active full JSON, then updates the binding. While preparing a later return, it can retire a redundant full JSON after reconstructing the archived copy and verifying the checksum. Live references retain the format required by older readers, and pre-existing standalone receipts keep their full JSON. Keep the receipt’s lookup helper available to open archived receipts after a plugin rollback. Collection still rereads unacknowledged turns to verify the evidence prefix before accepting new records.

Separately, a forward injection on the shared Codex App Server is visible to the next model turn in the same connected Codex TUI. A loaded thread or daemon does not identify a user's open terminal tab.

The catalog uses the selected profile's metadata index, safe filenames, file stats and private binding metadata. It distinguishes the original opening directory from the directory last confirmed by Codex. Both fields can be unavailable. A missing source transcript leaves an eligible archive discoverable by UUID. Listing reads neither transcript contents nor SQLite archives.

## Candidate recovery and lifecycle

A durable write-ahead record names the target thread, the source revision, exact excerpt fingerprints and the payload digest. A successful response commits the delivered watermark. A lost response retains the plan. Recovery verifies it against the archive and records the excerpts as unconfirmed, making them available on demand while suppressing any automatic replay. Codexp sends no native request during local recovery.

An incremental append across compactions can keep older lane classifications after proving it reaches the previous leaf through an unchanged prefix. An in-place source change or a divergent path still receives the full validation. SQLite may roll back a hot journal when writable ingestion resumes. It does not repair through the read-only history command.

### Automatic compaction recovery

Only a bound transfer with previously delivered evidence can restore a missing logical parent. An automatic boundary must have a null physical parent and an active summary as its direct child. The missing ID must end `preservedMessages.allUuids`. Filtering that inventory by IDs actually in this transcript must produce exactly `preservedMessages.uuids` in order. Those rows must immediately precede the boundary and match the head, tail and summary anchor in `preservedSegment`. Only ancestors reached from the retained tail become eligible. Siblings remain excluded.

This exceptional path rereads the source and checks both its saved prefix and its current digest. One unambiguous path must reach the root and account for all prior delivered and uncertain fingerprints. A second gap, a cycle, conflicting IDs, missing session identity, a partial prior checkpoint or insufficient evidence prevents recovery. The structural check stops at 250,000 identified nodes, 4,096 inventory entries or a line over 32 MiB.

The local archive records the verified classification and binding stamps separately from the native links. A later append reevaluates the graph, including late arrivals of the real logical parent. Older readers rebuild their own classification on normal ingestion. The source, delivery receipts, session IDs and native permissions are never rewritten to manufacture a link.

Codexp runs its own TUI in foreground mode when the native CLI supports that option, so a normal exit releases its writer before the optional return collector reads the conversation. Other Codex surfaces still own their native writers independently.

## Distribution boundary

Both catalogs point at a single plugin directory. The explicit distribution
inventory also drives the installable ZIP, the standalone zipapp and the private
lookup helper. The Git repository additionally contains tests, benchmarks and
documentation for contributors. Private user state is outside all of these paths.

## Native resume on macOS

Preparation uses a short-lived [stdio App Server](https://developers.openai.com/codex/app-server/)
when the selected Codex home has no control endpoint. When an endpoint exists,
Claudexx verifies the socket, peer and reported home before use. After checking
the persisted thread, the Mod builds a single line from a validated alias and
canonical UUID. On macOS, a successful copy requires exact bounded readback.
`--no-copy` skips both operations.

Pasting the line starts the [native CLI](https://developers.openai.com/codex/cli/reference/).
[Codex's default policy](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/features/src/lib.rs#L1297-L1301)
enables daemon startup. The [TUI](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/tui/src/startup_orchestration.rs#L731-L822)
decides whether to use that path. Settings and flags in a shell alias can
affect the decision. Claudexx never starts a detached service or restarts
an existing one.

The 1.0.0 lab added an outer sandbox around the entire test. A managed
startup check [failed during process identification](https://github.com/openai/codex/issues/69827).
The [native process check](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/app-server-daemon/src/backend/pid.rs#L821-L846)
uses `ps`. A separate Apple Silicon control reproduced a denied launch of
`/bin/ps` under the outer sandbox. The release guide then required the
lab's foreground setup for everyone. The original short command remained
in the plugin throughout. The [explicit recovery option](troubleshooting.md#codex-cannot-start-on-macos)
selects an embedded session for a restricted terminal. It leaves the
configured sandbox, approvals, authentication and saved command unchanged.

## Continuity in 1.1.0

The [task index](continuity.md) is a versioned, bounded view over selected, filtered evidence. The forward builder revisits indexed references with confirmed delivery fingerprints and combines them with this selection. It keeps up to four references per label and renders whole fields within the remaining budget, up to 512 bytes. State advances through the existing injection confirmation path. The return builder uses one-based positions in the receipt, indexing up to the last 256 records of the offered portion and marking partial views. A successful command alone cannot prove that tests passed.

The primary workspace stores a physical path, device and inode, birth time when available, bounded Git metadata and local metadata fingerprints. A new snapshot is compared before sending. Legacy links can validate their saved path but cannot prove a historical inode until a snapshot exists. The bridge inspects up to 128 relevant paths and bounds Git status output to 256,000 bytes. It avoids traversing file links and reading file contents for fingerprints. Git itself may inspect files to calculate status. Snapshots can miss edits, particularly outside Git or between observations.

A matching Claude Stop can separate observed edit intervals. Receipt acknowledgement remains a separate operation. Return revisions reuse prior segments in shorter chains, retaining checksums and the existing reader format. Filtering, indexing, selection, injection confirmation and provider usage are distinct stages.
