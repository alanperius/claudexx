# Development validation

## Continuing with one word

Use [synthetic transcripts](../tests/test_resume_evidence.py) and separate
profiles. Include recent questions, intervening operations, background
notifications, peer reports, a stopped monitor and a decision reserved for
the user. Test both a fresh transfer and a previously linked thread. Verify
the direction, unchanged native permissions, thread identity, older Codex
turns, no replay after a second transfer and the byte limit.

Run the [handoff regression cases](../tests/test_handoff_integrity.py)
with the [selection tests](../tests/test_resume_evidence.py). Check filtered
quotes in the archive and in the packet, mixed project headings, an
interrupted answer, an administrative command across two transfers and
long runs of notifications. A row receipt from 1.1.3 must allow its
previously missing review exactly once. Compare an incremental transfer
with a full rebuild and verify that unrelated duplicate attachment IDs
do not mask a duplicate on the evidence path.

Inspect the first local provider request after resume. Check that the retained
developer guidance precedes quoted assistant evidence and the only new user
input is `continue`. Never insert the answer key or a hint into the session.
Check whether the latest correction, supporting results and stopping point
are visible. Check linked history separately if a required fact is absent.

For a separately authorized model evaluation, freeze the expected actions
first. Compare blind responses from fresh sessions in two conditions. In one,
all essential facts are present and no tools are available. In the other,
a fact requires a read-only history lookup. Verify that it is absent from the
request and available through the tool. A request to supply the missing fact
does not demonstrate retrieval. Record tool availability, calls, results and
any unexpected events. Exclude invalid samples and report them separately.
If selection changes and now includes that fact, the local check demonstrates
delivery only. Do not assign a previous response to the new input.

### What the 1.1.4 comparison covered

Two fictional histories were each prepared by 1.1.3 and the reviewed
continuity change. Each of four fresh Codex evaluations received the
corresponding handoff and only the user prompt `continue`. An independent
reviewer compared the answers before learning which version produced each.
The reviewer preferred the revised handoff in both cases. One answer
recognized that an approval was still pending. The other recovered the
requested wording directly from the supplied evidence.

The revised selection already included the fact in the lookup scenario.
Neither case demonstrated autonomous retrieval. The answers omitted some
secondary details. This small, controlled comparison tested interpretation
of the prepared handoff, separate from the native two-tab check. It cannot
predict another model's behavior, guarantee continuity or establish typical
token savings.

## Version 1.1.0

Check the [two-tab release run](#two-tab-release-check) on the exact commit, both marketplace caches and rollback to 1.0.1. Focused returns prioritize choice headings before preference headings. Verify the budget, quoted text, numbering, boundaries and recovery independently of model answers. Treat wrong plugin labels, lost evidence, incorrect permissions and cross-session contamination as release blockers. Investigate an incorrect model answer against the actual packet and client events before assigning cause.

Run the [reliability checks](reliability.md) alongside the release checks below. The regression suite includes [historical authority and display tests](../tests/test_reliability.py) and [simulated collector failures](../tests/test_continuity_lab.py). Keep simulated, invalid and interrupted samples out of authenticated scoring. A clean client inventory is a calibration, not evidence about another profile.

## 1.1.0-beta.3 candidate

Keep the [two-tab release check](#two-tab-release-check), the existing permissions regression and the installed-cache rollback test. Use the [return study](return-study.md) for controlled comparisons against beta.2. Run `tests/run_regression.py` in the same disposable setup as the POSIX jobs. It discovers the [presentation tests](../tests/test_presentation.py) alongside the existing receipt and workspace checks.

A candidate must preserve the evidence in each admitted record. Review any change to the numbering, budget, first omitted record, handling of unknown intent or historical authority. Test mixed command results, distinct invocations, changed turns, retry and acknowledgement. Do not infer model comprehension from the selector or a simulated provider.

## 1.1.0-beta.2 pre-release

[The release check](https://github.com/alanperius/claudexx/actions/runs/51864332481) exercised `dc133df3` on macOS 26.7.3 ARM64. Both plugin caches matched the published ZIP. Native clients with a simulated provider covered automatic startup, the copied command, ten paired transfers, ten concurrent sessions and recovery. QAtestCodex reviewed both first-use guides and the installation instructions. The release notes clarified the shell prompt, manual copy if clipboard verification fails, the session directory and hook review before Push. The [authenticated study](real-context.md#authenticated-exploratory-results) measured a different path using prepared messages.

Run the [context continuity benchmark](real-context.md) in disposable profiles. It measures the selected material independently of an optional, blinded model assessment. Never put credentials, user conversations, answer keys or native session logs in a PR. Keep the two-tab workflow, permissions and marketplace rollback checks separate.

## 1.1.0-beta.1 candidate

See [context, permissions and compaction validation](context-validation.md). Run the existing two-tab regression before changing transfer UX. Investigate any extra manual startup or configuration requirement with independent evidence and obtain explicit maintainer approval before shipping it.

## Version 1.0.1 two-tab checks

The [Apple Silicon run](https://github.com/alanperius/claudexx/actions/runs/51327086082)
on macOS 26.7.3 and the [Intel run](https://github.com/alanperius/claudexx/actions/runs/51325126841)
on macOS 15.8.3 used Claude Code 2.1.347 and Codex CLI 0.178.0 in disposable
GitHub-hosted VMs. Both clients installed from a fresh local catalog at
`a2634794`. Both caches matched all 32 members of ZIP SHA-256
`123fcf3a6e3e158391e9edc823672d3149b1f885b2fa5ebe80d1bd7b6976a851`.

- With no running endpoint in the test home, the Claude tab ran
  `/to-codex`. The second terminal used the exact copied arguments
  `codex resume <UUID>`. The CLI started its own daemon. The test checked
  the new process identity, socket peer and original workspace permissions.
- Five Push and five Pull cycles transferred new evidence on the same
  link. Ten additional sessions held concurrent native subscriptions.
  Each retained its own marker and excluded the other nine.
- Both terminals closed. After interrupting the verified test daemon,
  reopening with the same line started a different process. The next
  request contained the original evidence and the last update. A new
  Pull returned the resumed turn and earlier history.
- A separate clean installation exercised the explicit `--no-daemon`
  recovery command under the additional lab sandbox. It reopened the
  session after an incremental update without a shared endpoint.
- Across both scenarios, each Mac verified eleven incremental clipboard
  replacements using unique sentinels. The tests checked seven client
  process groups for exit, the managed PID and endpoint for removal,
  and the temporary directory for open handles before cleanup.

Automated pseudoterminals exercised the official clients with synthetic
conversation data and local loopback providers. Private AppKit pasteboards
stood in for the general clipboard. The checks cover delivery to the
client and request contents. They do not measure hosted model behavior.
The ordinary Codex terminal used its native sandbox inside the disposable
VM. In the earlier foreground qualification, an extra sandbox surrounded
the managed startup probe, which failed during process identification.

## Version 1.0.0-rc.1

The [published candidate](https://github.com/alanperius/claudexx/releases/tag/v1.0.0-rc.1)
came from [8dd707d](https://github.com/alanperius/claudexx/commit/8dd707dd5c10899b248d5f3cb1f651c84d7a3a74).
Two clean builds and the public download produced ZIP SHA-256
`4ba3d901d359f655eb020091d6718c277596c22c92afaf5a359d5e60f6cf2678`.
The official CLIs, Claude Code 2.1.347 and Codex 0.178.0, used disposable
profiles and local test providers. These tests check transfer and recovery
behavior. Model responses were synthetic.

| Environment | Checks |
| --- | --- |
| macOS 15.8.3 on Apple Silicon | [Ten paired transfers and first request](https://github.com/alanperius/claudexx/actions/runs/51207995261) and [rate-limit recovery and rollback](https://github.com/alanperius/claudexx/actions/runs/51207995200) with a foreground server. |
| Ubuntu 22.04 | [x64](https://github.com/alanperius/claudexx/actions/runs/51207995420) and [ARM64](https://github.com/alanperius/claudexx/actions/runs/51207995212) paired transfers and recovery. [x64 rollback](https://github.com/alanperius/claudexx/actions/runs/51207995462) with a managed server. |
| Native Windows | [Server 2025 x64 and Windows 11 ARM64](https://github.com/alanperius/claudexx/actions/runs/51207995288) foreground transfers, resume, retry and reinstall. [Server x64 rollback](https://github.com/alanperius/claudexx/actions/runs/51210456059) with the same thread and a new receipt. |
| WSL2 | [Ubuntu guest](https://github.com/alanperius/claudexx/actions/runs/51207995156) with private state on ext4, a Windows-backed project and a separate beta.4 compatibility check. |

The Apple Silicon, Linux x64 and native Windows x64 rollback exercises
installed the published beta.6 and the candidate in turn, then repeated the
switch in the same profiles. They checked both active caches, confirmed a
pending receipt during rollback, reopened the linked Codex thread and
verified a fresh return after reinstalling the candidate. Claude return
hooks in those rollback exercises were simulated. The separate paired
tests ran both official clients.

## Phase 4 stabilization

The [first-question update](https://github.com/alanperius/claudexx/pull/15)
in [5327d4a](https://github.com/alanperius/claudexx/commit/5327d4aacbab58878f2051896cc3cf0943970805)
uses the same 32 package members as `d0a9f4be`. The two builds have the same
ZIP SHA-256, `d1e457d8ce7031c43dd43f377927ad993ef850aa55b6c8895a4d9bae7c798cc4`.
This development build still reports beta.6. In a local catalog test,
Claude Code retained the published package after an update to different
files with the same version. Use a fresh test profile when comparing builds
and check their files before drawing conclusions from the version string.

The [Apple Silicon run](https://github.com/alanperius/claudexx/actions/runs/51068957037)
on macOS 15.8.3 used Codex 0.178.0 and Claude Code 2.1.347. With a
foreground server in the test harness
and loopback providers, the CLIs completed ten Push/Pull round trips.
The first Codex request contained updated guidance, the selected Claude
excerpt and the new user message in that order. The ten receipts were distinct.
The synthetic credential marker was absent from those receipts and the
project summaries examined in the two providers' requests. The local
binding kept the original Git reference.

The [recovery and rollback run](https://github.com/alanperius/claudexx/actions/runs/51071887102)
used the same builds on macOS 15.8.3. After the Claude terminal closed,
a return to its session met a simulated HTTP 429. Claude Code reported
`StopFailure`. An explicit retry reused the pending receipt. After
acknowledgment, the next prompt received no new attachment.

In the second scenario, the official CLIs installed beta.5, the updated
package, beta.5 again and the updated package from a local catalog. Both
active caches matched at every step. The test invoked the installed Claude
launcher with simulated hook inputs. It acknowledged a pending return and
ran `/to-codex` again on the same thread while beta.5 was active.
After reinstallation, Codex reopened the thread, completed a new turn
and offered only the new record.
Both scenarios used a foreground server. Managed startup remains unverified
in this environment.

In a separate Mac test with fictional handoffs, the first answer from
GPT-6 Luna at low effort contained the expected project code in each of
two positive cases. In a third case, no code was present. The answer
reported insufficient context. The exact-phrase check rejected that
wording and the same answer was reviewed separately. These three samples
do not establish how often other sessions will recover a particular detail.

[Linux x64](https://github.com/alanperius/claudexx/actions/runs/51070687661)
and [Linux ARM64](https://github.com/alanperius/claudexx/actions/runs/51060981140)
each passed ten paired cycles. [Hosted Windows x64 and ARM64](https://github.com/alanperius/claudexx/actions/runs/51060981188)
passed ten foreground cycles each, resume, retry and reinstall.
[WSL2](https://github.com/alanperius/claudexx/actions/runs/51060981208)
passed ten ext4 cycles and two with Windows-backed workspaces. The distinct
migration test used native Codex and simulated Claude hooks.

A separate local test of `5327d4aa` ran in an ordinary interactive
terminal on a physical Windows 11 x64 desktop, build 26100. Codex 0.178.0
and Claude Code 2.1.347 used a disposable standard account and loopback
providers. Both active caches matched the updated package. The managed
connection passed ten Push/Pull round trips, closed-session resume,
explicit retry, reinstall and shutdown. The local report is private.

### Earlier Phase 4 package

The earlier tests of [PR #14](https://github.com/alanperius/claudexx/pull/14) used commit
[`b87664c`](https://github.com/alanperius/claudexx/commit/b87664c918bc57269e9e090b02a288d4c1e0afab).
The earlier PR head `ff5df6c5` has the same product tree and 32-file ZIP.
The [PR head matrix](https://github.com/alanperius/claudexx/actions/runs/50801881036)
passed nine jobs, with the optional benchmark skipped. The native integration
runs used disposable profiles and loopback providers.

- **Ubuntu 22.04 x64 and ARM64** each passed ten Push/Pull cycles through
  managed Codex. A separate local terminal HTTP 429 case with the
  `x-should-retry:false` header verified retry of the same receipt and advanced
  the checkpoint only after acknowledgement.
  [x64](https://github.com/alanperius/claudexx/actions/runs/50745309946) ·
  [ARM64](https://github.com/alanperius/claudexx/actions/runs/50759157122)
- **WSL2 Ubuntu 24.04 x64** passed ten managed cycles on guest ext4 and two
  with a Windows-mounted Git worktree and private state on guest ext4.
  A separate rollback to beta.4 used native Codex and simulated Claude hooks.
  [WSL2 result](https://github.com/alanperius/claudexx/actions/runs/50751420826)
- **Hosted Windows Server 2025 x64 and Windows 11 ARM64** each passed ten
  native cycles with a foreground Codex App Server, along with closed-session
  resume, retry and reinstall.
  [Hosted Windows result](https://github.com/alanperius/claudexx/actions/runs/50746251404)
- **Windows 11 x64 desktop, build 26100** passed a separate local test in a
  normal terminal under a disposable standard account. Official Codex 0.178.0
  and Claude Code 2.1.347 completed ten Push/Pull round trips through the
  managed App Server. The test verified both plugin caches, closed-session
  resume, explicit retry, reinstall and shutdown. The 32 files from
  `b87664c` matched the package at `ff5df6c5` in content and mode.
- **Apple Silicon macOS** passed a local embedded Codex resume, incremental
  retry and beta.4 rollback with native Codex 0.178.0 and simulated Claude
  hooks. Inside the hosted isolation fixture, managed startup stopped at
  process identity with `EPERM` on macOS 15, 26 and 27 using Codex 0.178.0,
  and on macOS 15 using Codex 0.179.0. Managed transfers and rollback remain
  pending for Phase 4 under this isolation.
  [0.178.0 on macOS 15](https://github.com/alanperius/claudexx/actions/runs/50799299406) ·
  [macOS 26](https://github.com/alanperius/claudexx/actions/runs/50762170095) ·
  [macOS 27](https://github.com/alanperius/claudexx/actions/runs/50773589214) ·
  [0.179.0 on macOS 15](https://github.com/alanperius/claudexx/actions/runs/50803362358)

A separate [macOS 26 probe](https://github.com/alanperius/claudexx/actions/runs/50776472731)
could query its own child with `/bin/ps` outside the test sandbox. Under
`sandbox-exec`, launching `ps` failed with `EPERM` while the native Darwin
identity check passed. The Codex logs identify the process identity stage
but do not pinpoint the failing operation within it.
[Codex compatibility report](https://github.com/openai/codex/issues/69827)

## 0.3.0-beta.6 candidate

### Windows 11 x64 desktop

An ordinary interactive terminal on a physical Windows 11 x64 desktop
(build 26100) ran Codex CLI 0.178.0 and Claude Code 2.1.347 in a disposable
standard-user account. The test verified attachment to the protected managed
App Server, ten native Push/Pull cycles with loopback providers, resume after
closing a session, explicit retry, reinstall and clean shutdown. Both plugin
caches matched the 32 expected files. The test used zero authenticated model turns.

The product tested was built from commit
[`c017254`](https://github.com/alanperius/claudexx/commit/c017254944a291038dabe6a31940f90c6dbba9a2).
The reviewed qualification helper verified the identity of the protected
Windows socket. The package and plugin Git subtree match the merge commit
[`01ff9d1`](https://github.com/alanperius/claudexx/commit/01ff9d1095d8a84acca463505d1dd94ebc58bdfe).

### Windows x64 catalog update and rollback

In a Windows 11 x64 service terminal under a disposable standard-user account,
Codex CLI 0.178.0 and Claude Code 2.1.347 installed from pinned local catalog
snapshots. The same catalog and profiles moved from beta.5 to beta.6 and back.
Each CLI reported the expected active version and matched all 28, 32, or 28
package files. The fixture changed the catalog contents in place and used zero
model prompts.

Claude refreshed the marketplace and updated the installed plugin in both
directions. The retired package members stayed intact alongside one
`.orphaned_at` marker. Codex reinstalled the plugin from the same catalog in
both directions. `codex plugin marketplace upgrade` returned a nonzero exit
code for the local catalog. Both profiles retained their synthetic settings
and bridge sentinels. The preceding desktop test covers the ordinary
terminal and managed App Server separately.

On Windows Server 2025 x64, official Claude Code 2.1.347 and Codex CLI 0.177.4
completed ten bidirectional cycles with loopback providers, using a fresh
standard-user profile and a foreground Codex App Server. The test verified
fresh evidence in the receiving provider requests, closed-tab resume by UUID,
explicit retry and local acknowledgement. Windows Server 2022 and 2025
also ran the NTFS and command regression suites. See the
[native Windows result](https://github.com/alanperius/claudexx/actions/runs/49686945087)
and the [Windows regression result](https://github.com/alanperius/claudexx/actions/runs/49686945057).

The hosted Windows 11 ARM64 job ran the 29 NTFS and PowerShell regression
tests with native ARM64 Python. It verified the ARM64 executable headers of
both official CLIs, installed the beta.6 package from a local catalog and
completed ten paired cycles with loopback providers and explicit foreground
App Server attachment. The fixture also checked closed-session recovery,
clipboard, and reinstall. [Windows ARM64 result](https://github.com/alanperius/claudexx/actions/runs/49694643531)

On hosted Windows Server 2025 x64 and Windows 11 ARM64 with Git configured
to convert line endings, the direct Codex HTTPS install started from the
public default branch before switching to the candidate ref. Twelve
installed files differed only in line endings. The direct Claude catalog
clone failed. Cloning the candidate ref first over anonymous HTTPS and
registering the verified local checkout installed all 32 exact package
files in both CLIs. A separate local Git fixture with LF rules on the
default branch verified the direct Codex path under the same CRLF settings.
It also verified Claude through a local catalog. These results cover the
candidate ref and the normalized test fixture. The public default-branch
install still requires verification after the normalization change lands.
[Windows marketplace results](https://github.com/alanperius/claudexx/actions/runs/49734498799)

The later exact package with malformed receipt handling repeated this
contrast on Windows Server 2025 x64 and Windows 11 ARM64. The hosted
fixtures ran the official CLIs in separate disposable standard-user
profiles. The one-command Claude install failed to clone with both the
forced-CRLF and command-scoped LF Git settings. With scoped LF settings,
Codex direct HTTPS produced the exact cache. Registering the local checkout
cloned over anonymous HTTPS produced all 32 matching files in both CLIs.
The normalized-default loopback Git fixture also passed. Direct installation
from the real public default branch still needs a post-merge check after LF
normalization. No fixture submitted a model prompt.
[Exact Windows marketplace results](https://github.com/alanperius/claudexx/actions/runs/49745098691)

A separate reinstall fixture removed and reinstalled both plugins after
closing the fixture sessions. The package digest, link and private SQLite
archive stayed identical.
[Windows reinstall result](https://github.com/alanperius/claudexx/actions/runs/49687821980)

A separate Windows Server 2025 x64 test interrupted a subprocess during an
incremental SQLite update to a synthetic 1 GB transcript. The private
rollback journal let SQLite restore the prior checkpoint and all 55,535
verified record fingerprints. Retrying preserved the appended marker once.
[Interrupted write recovery](https://github.com/alanperius/claudexx/actions/runs/49704122077)

Ubuntu 24.04 x64 on a WSL2 guest ran the beta.6 package through ten
bidirectional cycles with the official Linux binaries and simulated providers.
A separate step verified rollback and reinstall to beta.4 with native Codex
and simulated Claude hooks. The workspace and state were on guest ext4.
[WSL2 ext4 result](https://github.com/alanperius/claudexx/actions/runs/49696903934)

The same package passed two more cycles, one PUSH and one PULL, with the
project folder on a disposable Windows-backed DrvFS mount. Both agents ran
inside WSL2 and their profiles and bridge archive remained on guest ext4.
The separate permissions probe confirmed that the Linux mode could be `0700`
while the Windows access control list stayed unchanged. Keep private state on
the guest filesystem.
[Windows-mounted project result](https://github.com/alanperius/claudexx/actions/runs/49698344774)

The integrated stabilization candidate at `13405c5` repeated both WSL2
workspace cases. It rebuilt the exact ZIP and verified the expected Git file
modes. An isolated Codex 0.178.0 managed daemon started on guest ext4, accepted
a local Claudexx connection and stopped without an agent prompt. The storage
tests rejected eight Windows-backed private operations, including lock and
receipt writes. The two paired hosts ran inside the guest with simulated
providers. [Integrated WSL2 result](https://github.com/alanperius/claudexx/actions/runs/49721492731)


At candidate `74af40b`, ordinary `codex resume` reached the managed
Codex App Server in ten paired cycles each on hosted macOS 26 Apple
Silicon, standalone Linux x64, and Ubuntu 24.04 x64 inside WSL2. Each
suite included an embedded-server control. The loopback provider verified
a different process marker for that control and the managed process
marker for every paired request. The WSL2 suite also rebuilt the exact
ZIP and passed two more paired cycles with a Windows-mounted worktree
and private state on guest ext4.
[Managed macOS result](https://github.com/alanperius/claudexx/actions/runs/49725965805) ·
[Native Linux result](https://github.com/alanperius/claudexx/actions/runs/49725395133) ·
[Managed WSL2 result](https://github.com/alanperius/claudexx/actions/runs/49725629454)

The stabilized Ubuntu candidate ran the official Codex 0.178.0 and Claude
Code 2.1.347 binaries in Ubuntu 22.04 x64, Ubuntu 24.04 x64 and Ubuntu 24.04
ARM64 containers on matching hosted CPU architectures. Each container ran 134 Python tests,
skipped two macOS-only clipboard tests, rebuilt the same ZIP, and finished
ten paired Push/Pull cycles through ordinary managed resume. Simulated
providers accessible on loopback distinguished the managed process from an
embedded control. The storage suite verified that rewriting archive bytes
without changing metadata invalidates a cleanup confirmation, and that
source reappearance during verification preserves the archive.
[Ubuntu 22.04 x64 and 24.04 ARM64 results](https://github.com/alanperius/claudexx/actions/runs/49729138801) ·
[Ubuntu 24.04 x64 result](https://github.com/alanperius/claudexx/actions/runs/49730345669)

The same integrated runtime rebuilt an identical package on hosted Windows
Server 2025 x64 and Windows 11 ARM64. Each runner passed 33 transport and
NTFS fixtures plus ten bidirectional cycles with the native CLIs, local
providers and a foreground App Server. Each fixture also passed closed-tab
resume, explicit retry, acknowledgement and reinstall. The foreground test
does not validate managed startup or the Windows 11 x64 desktop.
[Native Windows retest](https://github.com/alanperius/claudexx/actions/runs/49729987376)

A separate Codex 0.178.0 routing probe on those two hosted Windows images
used an owned foreground server. The explicit local command loaded the
expected UUID, and an absent socket produced an error. Ordinary resume
changed the fixture's `tui` configuration and did not verify attachment to
that server. An invocation-only feature override opened a recovery screen.
The diagnostic failed its overall settings-preservation assertion. The
explicit route left the settings unchanged in that fixture. Neither run sent
terminal input or made a request to the loopback providers.
[Windows routing probe](https://github.com/alanperius/claudexx/actions/runs/49736985442)

The real Ubuntu 24.04 WSL2 guest rebuilt the same package and used ordinary
`codex resume` through the managed App Server in ten loopback cycles on
guest ext4. Two more cycles used a Windows-backed linked worktree with
private state on ext4. The guest regression suite also passed the beta.4
rollback and reinstall with native Codex and simulated Claude hooks.
[WSL2 retest](https://github.com/alanperius/claudexx/actions/runs/49729987639)

After the archive isolation changes, hosted macOS 26 Apple Silicon and
macOS 15 Intel each passed 139 Python tests and rebuilt the same package.
Each architecture passed ten Push/Pull cycles over the managed Codex App
Server with both official CLIs and simulated providers. Each also passed
the beta.4 rollback and reinstall fixture with native Codex and simulated
Claude hooks, preserving the linked thread and private archive.
[Native macOS retest](https://github.com/alanperius/claudexx/actions/runs/49733221667)

The candidate containing the malformed receipt handling rebuilt the same
32-file ZIP on hosted Windows Server 2025 x64, Windows 11 ARM64, macOS 26
Apple Silicon, macOS 15 Intel, Ubuntu 22.04 x64 and Ubuntu 24.04 ARM64.
Each ran ten paired cycles with the official CLIs and simulated providers.
Windows used the foreground App Server and verified closed-tab resume, retry
and reinstall. macOS and Ubuntu used ordinary resume through managed Codex.
[Windows](https://github.com/alanperius/claudexx/actions/runs/49740300903) ·
[macOS](https://github.com/alanperius/claudexx/actions/runs/49740304350) ·
[Ubuntu](https://github.com/alanperius/claudexx/actions/runs/49740512706)

Two hosted WSL2 runs on the same package passed ten managed guest ext4 cycles
and two with a Windows-mounted linked worktree. The ext4 runs verified one
copy of each fresh marker in the expected loopback model request and a visible
response. The second run used the default hook launcher and collected the
additional diagnostic counts after the prompt. Earlier, another run recorded
a matching pending receipt but did not find the expected marker in the
request's tagged evidence on the fifth PUSH. The checkpoint stayed pending;
the later passes leave that earlier omission unexplained. These tests use
simulated providers. The [separate Windows desktop result](#windows-11-x64-desktop)
records the physical beta.6 test.
[WSL2 failure](https://github.com/alanperius/claudexx/actions/runs/49741888380) ·
[WSL2 first pass](https://github.com/alanperius/claudexx/actions/runs/49743418234) ·
[WSL2 default-launcher control](https://github.com/alanperius/claudexx/actions/runs/49744087288)

A resize-only control on the native WSL2 terminal showed that the old screen
checks accepted redisplayed output from the previous transfer. The receipt,
clipboard, and loopback request counts stayed unchanged. The updated fixture
requires a fresh receipt for the linked thread and verifies both selectors
before it submits the ordinary message to Claude. One run with that guard
timed out before it submitted the message. The cause of the earlier failure
remains open.

The full retest checked the selected command in the live Codex composer on
ext4 as well. Ten managed guest ext4 cycles and two cycles with a mounted
linked worktree passed with the same package and simulated providers. Each
round verified fresh receipt state, one copy of the marker in the provider
request's transfer evidence, and no reinjection in the follow-up. Beta.4 rollback passed, eight private
Windows-backed operations were refused, and the Windows fixture DACL stayed
unchanged.
[Resize control](https://github.com/alanperius/claudexx/actions/runs/50697904436) ·
[Receipt timeout](https://github.com/alanperius/claudexx/actions/runs/50700050377) ·
[Full retest](https://github.com/alanperius/claudexx/actions/runs/50700695205)

On physical Apple Silicon, the published beta.4 launcher and the candidate
launcher alternated on the same linked return history with synthetic hook
input. A late acknowledgement of the old receipt advanced its checkpoint and
kept the newer suffix pending. The suffix attached once on a normal prompt.
Both launchers rendered the same retired receipt from its saved segments, and
a different profile could not acknowledge it. When a receipt or segment was
malformed, the candidate lookup returned a short error and preserved the
binding and files.

### Archive compatibility and scale

On physical Apple Silicon, the published beta.4 runtime and the stabilized
beta.6 candidate alternated access to one disposable SQLite archive. Beta.4
created it, beta.6 verified the unchanged prefix and appended a second batch,
then beta.4 read the archive without a transcript and appended a third batch.
Beta.6 reopened it again. The unchanged reopens parsed zero bytes. After the
last append, the archive held 1,155 distinct records. The ordered records,
links and source checkpoint matched a clean beta.6 rebuild from the same
transcript. This fixture uses synthetic transcripts and tests the SQLite
archive separately from marketplace lifecycle and the return receipt format.

An interleaved comparison on Apple Silicon used three fresh archives per
runtime and size, from 1 MB to 1 GB. In every trial, the published beta.4
and the candidate produced identical record counts, archive sizes, selected
excerpts and ranked search output. Unchanged reopens parsed zero bytes.

| Synthetic input | Beta.4 append median [min, max] | Candidate append median [min, max] |
| ---: | ---: | ---: |
| 1 MB | 69.3 [69.0, 73.9] ms | 73.4 [72.9, 76.9] ms |
| 10 MB | 77.3 [76.1, 78.5] ms | 79.7 [76.3, 84.0] ms |
| 100 MB | 106.8 [106.2, 173.8] ms | 143.1 [141.5, 147.8] ms |
| 500 MB | 255.4 [243.4, 256.7] ms | 421.8 [419.3, 486.5] ms |
| 1 GB | 426.2 [409.1, 486.4] ms | 861.7 [766.1, 1290.6] ms |

At 1 GB, both versions parsed the same 4,041,396 new bytes. The candidate
also rechecks the consumed source bytes before committing. A mismatch
at that check preserves the prior archive. Peak process
RSS medians were 230 MB and 232 MB, and both initial archives occupied
982,122,496 bytes. The timings measure local archive work on this host.

An earlier beta.6 build handled 5,000 consecutive simulated PUSH commands
in an offline Linux ARM64 container. The run without acknowledgements
retained all 5,000 ordered pending records, occupied 5.02 MB on disk and
used 40.25 MiB peak process RSS. The median of the final ten preparations
was 192 ms, compared with 12 ms when each update was explicitly confirmed.
The growing pending prefix is still verified before preparing new context.
Explicit retry recovered all pending records locally and prepared a bounded
7,936-byte preview. Preparation latency here excludes native transport and
model inference.

## 0.3.0-beta.4

On macOS Apple Silicon, ten cycles alternated Push and Pull with Claude Code
2.1.347 and Codex CLI 0.177.4 open in their original terminal tabs. Local
providers observed a fresh synthetic marker in each receiving request.
The Claude provider returned plain answers without receipt markers. The
beta.3 comparison attached the same packet again on the next prompt. The
beta.4 provider saw no second attachment, and the receipt remained pending.
New Claude updates reached the same Codex thread. Replies and provider
history were kept separate from bridge attachment counts.

An authenticated smoke test used Haiku 5.5 with Low effort, a fresh Claude
session and a synthetic Codex return. The answer contained the unique marker
without a receipt acknowledgement, although it did not follow the requested
single-value format. The attempt and packet remained pending without
advancing the checkpoint. This run used two Claude turns. Inspection of the
request body was limited to the separate local-provider tests.

The repeat-hook benchmark ran five prompts per version after the first
offer of a synthetic JSON receipt. On this host, medians and observed
min–max were:

| Receipt | Beta.3 time | Beta.4 time | Reattached bytes per prompt |
| --- | ---: | ---: | ---: |
| 1 MB | 4.36 ms (4.10–4.93) | 0.63 ms (0.39–1.34) | 2,378 → 0 |
| 100 MB | 208.17 ms (198.80–217.94) | 0.38 ms (0.36–0.91) | 8,150 → 0 |
| 500 MB | 1,170.27 ms (1,003.13–1,393.03) | 0.58 ms (0.31–1.55) | 8,152 → 0 |
| 1,000 MB | 2,394.53 ms (2,159.14–3,225.66) | 0.42 ms (0.40–0.87) | 8,152 → 0 |

The large-file results were independently measured in QA. Peak process RSS
for the 1,000 MB example was about 3.62 GB on beta.3 and 3.10 GB on beta.4,
including fixture construction and the first offer. The timings measure the
replay check, excluding initial collection, conversion, and model inference.
Dividing bytes by three gives a rough estimate of 793–2,718 avoided
duplicate tokens per prompt in these examples.

### Release-candidate reliability

The Claude 2.1.347 loopback tests exercised an authentication error, a rate
limit, a connection reset and an authentication error after a successful
tool round. A native Ctrl+C test stopped a response after the provider had
already received the context. The matched failure recorded one deferred
notice. The next ordinary prompt skipped the attempted context, and
`/to-claude --retry` requeued it. A separate process-kill test stopped the
hook after the attempt was written and before output reached the host.
The attempt stayed unconfirmed, a newer update could still be offered,
and explicit recovery kept both records.

The following disposable fixture added one roughly 1 KiB Codex record per
return without acknowledging the receipts. Disk values total the logical
bytes of the retained return files. The earlier snapshot kept each cumulative
receipt, while the release candidate stored superseded records as deltas.

| Returns | Pending packet | Retained before | Retained after |
| ---: | ---: | ---: | ---: |
| 10 | 11,660 B | 65,642 B | 37,785 B |
| 50 | 57,020 B | 1,461,922 B | 191,145 B |
| 100 | 113,722 B | 5,758,774 B | 382,850 B |
| 500 | 568,122 B | 142,354,774 B | 1,919,250 B |

At 500 returns the last-ten preparation median was about 22 ms before and
40–45 ms after. Peak process RSS was 95 MB before and 96–110 MB in
candidate runs, including fixture data. The fixture
pages one turn per RPC and excludes transport latency. Both versions
checked 125,750 pages cumulatively because they verify the still-unconfirmed
prefix from the last acknowledged turn. The pending packet used for retry
loaded in about 2 ms. The independent QA run reconstructed and verified
a retired receipt with 497 records in about 16 ms. Requeuing and attaching a retry took about 8 ms and
offered a 7,971-byte preview drawn from 500 available records. Older receipt
IDs resolved to their original checksums after retiring redundant copies.

The release candidate also passed an authenticated cycle with both plugins
on beta.4 and a fresh fictional conversation in each agent. After reviewing
the hook trust prompt in the disposable Codex installation, the test reused
the synthetic Claude seed and kept both tabs open for marker retrieval,
Push, Pull and the final Claude-to-Codex update. The two ordinary Claude
replies contained their expected markers without receipt acknowledgements.
Explicit retry recovered both markers, followed by local acknowledgement.
The test used four Haiku 5.5 Low turns. Raw request inspection remained
limited to the local-provider tests.

### Onboarding and sustained use

A fresh macOS profile installed both beta.4 plugins directly from the public
HTTPS marketplaces. Neither marketplace needed GitHub login or SSH. All 28
package files in each cache matched the release archive. A separate disposable
marketplace test exercised beta.3 → beta.4 upgrades, removal, reinstallation,
and switching back to the beta.3 tag. Codex updated the cached package with
`marketplace upgrade`. Claude needed `plugin update` after refreshing its
marketplace.

A follow-up synthetic run prepared one roughly 1 KiB Codex record per return
without acknowledging the receipts. We sampled the same run at three points:

| Returns | Pending packet | Retained disk bytes | Last-ten prepare median | Peak RSS |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 113,722 B | 382,850 B | 17.87 ms | 49 MB |
| 500 | 568,122 B | 1,919,250 B | 75.15 ms | 96 MB |
| 1,000 | 1,136,124 B | 3,839,755 B | 150.42 ms | 204 MB |

RSS includes the Python process and fixture that holds and serves synthetic
history. Times exclude native transport and model inference. Each collection
reread the unacknowledged prefix. In this one-turn-per-page fixture, 1,000
returns read 501,500 pages cumulatively. Retained bytes scaled with the
number of records in this run. The rising preparation time reflects the
growing prefix and does not establish a native latency limit. The fixture
kept all 1,000 records, checked that new previews attached once and found
no ordinary recovery notices. Explicit retry took about 21 ms and offered a
bounded 7,971-byte preview. The full pending history remained available locally.

## 0.3.0-beta.2

The authenticated acceptance used a session-local, instrumented Claude beta.2
candidate and the installed Codex beta.1 plugin on macOS Apple Silicon. Both synthetic conversations were
resumed at the start of the final attempt. From there, Claude retrieved the
marker written in Codex and acknowledged the return receipt. The same open
Codex tab retrieved a new marker written in Claude with no further resume. The
final answer contained all three markers. The unchanged transfer preserved the
delivery map, and there was no circular import in the records examined. The
earlier Codex turns were verified from persisted history. New turns were
verified with live and persisted evidence. Clipboard and visual display of the
resume line were outside this authenticated check.

The native Codex 0.177.4 harness kept the original TUI open across a reverse
transfer and a second forward transfer. It checked the loopback provider's
actual input: a newly randomized Claude marker was absent before transfer and
present once in the next request, alongside the prior Codex and Claude markers.
The recovery question did not include that marker. This checks next-turn
context; live rendering of earlier injected messages was outside the test.

The Codex plugin kept the same receipt when a return was repeated before
acknowledgement. Claude hooks were simulated for open and resumed tabs, with
no default exposure of the receipt. The native harness used a clipboard
substitute and no hosted inference for transfer preparation.

The ten-cycle fixture alternates Claude open-tab selection and resume, confirms
the exact pending receipt, then verifies that its evidence is excluded from
the next forward transfer. Separate tests cover lost acknowledgements and
temporary SQLite archives. Matching beta.2 components were tested in the
laboratory with a loopback provider and simulated Claude hook input.

## 0.3.0-dev

On Apple Silicon, the native Codex CLI 0.177.4 installed the local marketplace plugin and reviewed it through the native hook trust screen. An isolated PTY and deterministic loopback provider verified submit-time return with the Codex tab open, fail-closed behavior on a corrupt link, exact command bytes in a clipboard substitute and a normal request after a failed transfer. Returning and preparing context made zero provider requests. Claude hook input and acknowledgement were simulated.

A separate acceptance run created the link and private SQLite archive with beta.6, updated the same Codex thread to 0.3 and transferred only the new Claude evidence. Removing and reinstalling the Codex plugin kept the archive and binding unchanged. The beta.6 hook attached and confirmed a 0.3 return with its explicit receipt. A subsequent transfer on each version kept the same Codex UUID and the same receipt checkpoint. Authenticated Claude model turns and the macOS clipboard remain pending.

### SQLite benchmark

Apple Silicon, one observed run per version and size, synthetic input and newly created SQLite archives. Sizes and peak RSS are in decimal MB. Peak RSS covers all phases for each process. The ingestion path is unchanged, so the timings show observed variation between runs.

| Input | Import seconds beta.6 / 0.3 | Reopen seconds beta.6 / 0.3 | Append seconds beta.6 / 0.3 | Peak RSS MB beta.6 / 0.3 |
|---|---:|---:|---:|---:|
| 1 MB | 0.0222 / 0.0200 | 0.0009 / 0.0009 | 0.0744 / 0.0675 | 49.69 / 49.35 |
| 100 MB | 1.9081 / 1.5809 | 0.0406 / 0.0368 | 0.1124 / 0.1047 | 105.74 / 102.27 |
| 500 MB | 9.3896 / 8.1967 | 0.2035 / 0.1833 | 0.2766 / 0.2500 | 240.04 / 233.85 |
| 1,000 MB | 19.2664 / 16.3899 | 0.3776 / 0.3579 | 0.4772 / 0.4255 | 224.62 / 229.03 |

Both versions reopened unchanged sources without parsing new bytes. The first 1 GB import preserved 55,535 records in each version, occupying 982,122,496 bytes. The subsequent append verified the original prefix and parsed 4,041,396 new bytes. A separate 0.3 run confirmed 55,807 records and 983,703,552 archive bytes after the append. That run took 37.42 s for the initial import, 0.41 s for the unchanged reopen and 0.50 s for the append; filtering was the longest measured import stage. These runs show variability in elapsed import time.

## 0.2.0-beta.5 native resume

On macOS Apple Silicon, the native Codex 0.177.4 fixture opened the prepared UUID from another directory, once with the official command and once through a shell-only alias. The fixture used ten fictional Claude sessions in one directory and a temporary Codex home. A deterministic loopback provider verified that the selected conversation reached Codex, an unchanged transfer did not inject again, the next transfer appended new evidence once, and the previous Codex turn survived. Preparing the native thread made zero requests to that provider.

The test generated a return receipt after native `/exit`, checked its evidence and original Claude UUID, declined preparation during an active Codex turn, and retried on the same thread once that turn completed. The private history helper remained usable after the fixture's marketplace directory was moved. Separate tests reject an unexpected Unix endpoint, a refused upgrade and a daemon for a different Codex home without launching a second writer.

A regression test simulates a daemon holding the writer while the standalone CLI is asked to summarize a marketplace link. It checks that no temporary permission change is scheduled and the marketplace Mod can prepare the same UUID afterward. The native fixture also exercises this standalone-to-Mod sequence and recovery of a previously pending permission check in the shared daemon.

The JavaScript harness uses the actual Python preparation pipeline and a simulated Claude host and clipboard. Native Claude Code display and clipboard had been verified by the beta.4 probe. A beta.5 smoke test in the native Claude host and an installed marketplace update are pending. The native Codex tests connect only to disposable data and a loopback provider. They do not use a hosted model, personal data or an existing agent database.

The 1 GB synthetic SQLite fixture imported 1,000,000,103 bytes in 15.43 s and used 226.4 MB peak RSS. An unchanged reopen verified the prefix in 0.35 s and parsed zero bytes. An update verified the prefix and parsed only 4,041,396 new bytes in 0.42 s. These measurements cover history processing locally and exclude Codex inference.

## 0.2.0-beta.4 Claude Code Mod

Claude Code 2.1.346 validated the candidate manifest and hooks module. A session-only probe used the native Mods engine and synthetic data. The registered command and the namespaced skill both showed a normal command result in the interactive terminal. The native clipboard operation reported success. A classic expansion hook on the probe's namespaced skill would display a distinct blocking diagnostic if reached, so the normal result also checks the dispatch order. The probe handlers return display-only text and contain no model call.

The Mod integration tests run the real Python launch-command builder with synthetic transcripts. They cover ten sessions in one directory, scope validation, exact clipboard text, clipboard refusal, command collision and a failed native handler. Run them with `node --experimental-default-type=module --test tests/test_mod.mjs`. The 45 Python regression tests and the simulated PTY transfer and return also pass. Updating an installed marketplace copy and opening a user's live conversation with beta.4 are separate checks.

## 0.2.0-beta.1 native and synthetic transfer results

The candidate was tested on macOS Apple Silicon. All conversations and project fixtures were fictional. Production Codex 0.177.4 ran against a temporary home and a deterministic loopback Responses fixture. The test did not use an account, hosted inference, native credentials, project databases or existing agent data.

## Native, simulated and pending

| Scenario | Evidence |
| --- | --- |
| Codex start, resume and persisted context | Native App Server and TUI. A loopback provider captured decoded input after resume and confirmed the selected evidence reached the request. |
| Three round trips and two conversations in the same folder | Native Codex and SQLite, fictional Claude transcripts and synthetic Claude hook events. B was newer. Only A was sent. The same Codex thread retained its turns across three exits and reopens. |
| Claude return and receipt | The installed hook scripts received simulated events. They attached each new packet to the bound Claude UUID. A synthetic Stop acknowledged the packet. Quota failure left the receipt pending. |
| Optional clipboard | A fake clipboard executable verified that only the generated command was copied. |
| Refresh, preview and retained destination identity | Native App Server applied a refresh, a second preview found no new excerpt, and the next native request contained the new evidence once. |
| Ten sessions sharing one directory, separate profiles and worktrees | Synthetic fixtures and mocked Git data verify explicit selection and scope. |
| Archive interruption and recovery | A child process exited before commit on a disposable SQLite archive. Native SQLite recovered the hot journal and the next import applied the tail once. |
| Lost injection acknowledgement | The native item API did not expose raw injected evidence. Tests verified local recovery retains the evidence and never retries the uncertain batch. |
| Install, reinstall, update, rollback and uninstall | The packaged launcher and hooks ran in private temporary paths, including spaces. Tests checked idempotence, preservation of subsequent settings edits and real package-version replacement. |
| Native Claude, hosted inference, already-open real Claude tab and other operating systems | Pending. The original alias was unavailable from the automation shell. No native round trip with Claude or native login was performed. |

The default Codex TUI initially exposed a native writer conflict after exit. The CLI's documented foreground mode resolved it in these tests. The wrapper only adds it when supported by the installed version and leaves sandbox and approval configuration in effect. [Codex developer commands](https://learn.chatgpt.com/docs/developer-commands)

## SQLite throughput

Run `PYTHONPATH=plugins/claudexx:. python3 -B tests/bench_sqlite.py 1 10 100 500 1000`. It generates its own transcript and database in a new temporary directory per size. Each process exits to measure peak process RSS independently. Sizes are decimal and nominal. The table excludes transcript generation, agent operations and loading a hosted model.

| JSONL | Import | Parse | Filter | Normalize | SQLite batch and commit¹ | Reconstruct | Select | Query | Reopen | Append² | Peak RSS | Archive |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 MB | 0.019 s | 0.8 ms | 11 ms | 2 ms | 1.9 ms | 0.25 ms | 0.009 s | 0.002 s | 0.001 s | 0.063 s | 47 MB | 1.15 MB |
| 10 MB | 0.179 s | 8 ms | 118 ms | 20 ms | 13 ms | 12 ms | 0.047 s | 0.024 s | 0.005 s | 0.067 s | 72 MB | 14.1 MB |
| 100 MB | 1.45 s | 73 ms | 0.99 s | 165 ms | 104 ms | 66 ms | 0.373 s | 0.177 s | 0.034 s | 0.097 s | 100 MB | 100.5 MB |
| 500 MB | 7.25 s | 370 ms | 4.99 s | 0.82 s | 0.46 s | 0.37 s | 1.81 s | 0.87 s | 0.165 s | 0.226 s | 229 MB | 492 MB |
| 1 GB | 14.40 s | 0.73 s | 10.14 s | 1.62 s | 0.79 s | 0.66 s | 3.65 s | 1.73 s | 0.330 s | 0.392 s | 228 MB | 982 MB |

¹ Batch insert and index timing plus archive commit/publish. Reconstruction separately includes its own SQLite lane changes.
² About 4 MB following a verified original prefix. Reopen parsed zero bytes and verified the committed prefix.

The 1 GB append went from 3.57 s to 0.39 s, an 89% reduction. Reconstruction dropped from 3.04 s to 4 ms by retaining the already classified prefix when a new compaction extends the verified lineage. A fresh conversion of the same synthetic compacted history produced identical lanes and fingerprints. Full-import filtering remained the main cost. Selection and ranked retrieval still scan eligible evidence. The parser streams JSONL records and flushes bounded write batches. A single unusually long JSONL line must still fit in memory.

The earlier in-memory double measured about 7.34 s and 14.69 s for 500 MB and 1 GB, with peaks of 742 MB and 1.41 GB. SQLite measured about 229 MB and 228 MB. The memory difference primarily reflects where normalized bodies are held. These synthetic numbers do not estimate the memory or token use of a hosted model.

## Two-tab release check

The **Apple Silicon two tabs** workflow runs on pull requests and pushes to
`main`. To repeat the check on a chosen ref, select that workflow under
Actions, choose **Run workflow**, and verify the checked-out SHA. Use a
standard disposable GitHub-hosted arm64 runner. The harness interrupts its
own verified fixture daemon and must stay off personal Macs.

1. Check the SHA and package digest in the log. The job builds the ZIP
   from the checkout, verifies the distribution against Git and compares
   both installed caches with that ZIP. The clients use fresh homes, a
   private AppKit pasteboard and synthetic loopback providers.
2. Require the ordinary cold start. The test reads the actual clipboard
   bytes, starts the CLI with those arguments, checks the daemon identity
   and verifies the linked UUID and original permissions. It checks ten
   bidirectional cycles, ten concurrent subscriptions and both clients'
   settings. Reopening must recover the conversation after interruption.
3. Require the separate restricted-terminal recovery check. Confirm both
   profile checks, process cleanup and fixture removal. A failure before
   the clients start is inconclusive about product behavior. Preserve
   that result and investigate before retrying.
4. Follow the [independent review checklist](../CONTRIBUTING.md#two-tab-acceptance-on-apple-silicon)
   and record the evidence for the proposed release.

The private clipboard exercises the copied line without touching a user's
clipboard. The two terminal clients run under pseudoterminals. The checks
cover delivery and request contents using local providers. They make no
claim about a hosted model's answers.

## Apple Silicon runner selection

The required two-tab job uses the standard `macos-26` ARM64 image. PRs and manual runs execute the same native checks, followed by the POSIX suite. For an additional compatibility check, dispatch the workflow with the `xcode-27` image. Both choices verify the architecture and the corresponding macOS and Darwin versions. The workflow on the default branch must exist before a dispatch is available. Verify the selected branch, the checked-out SHA and the tested tree. A PR checks the proposed merge. A manual run checks the selected ref and cannot make a failed PR check pass.

If GitHub cancels a job before assigning a machine, check the job annotations and [GitHub Status](https://www.githubstatus.com/) before a limited, spaced retry. Preserve the cancelled result. It supplies no product evidence and does not change the setup for users.
