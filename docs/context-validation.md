# Context validation for the 1.1.0-beta.1 candidate

## Scope and reproducibility

Stable comparator [v1.0.1](https://github.com/alanperius/claudexx/releases/tag/v1.0.1) at `f011544c`. The two-tab guard changes in `c15167d8` leave the stable plugin unchanged. Local tests used synthetic conversations in temporary profiles on Apple Silicon, Python 3.12, Claude Code 2.1.347 and Codex CLI 0.178.0. No authenticated model turns were used. Tests do not establish parity with arbitrary wrappers or other client versions.

| Local exercise | Coverage | Limit |
| --- | --- | --- |
| Python regression, mocked JS host and PTY | Bindings, previews, selection, interruption, recovery, worktrees, rollback readers and 20 bidirectional cycles | Synthetic data and model responses |
| Native Claude and Codex | Clean profiles, first transfer, both preview directions, manual Claude `/compact`, Pull before and after, Push after | Native clients, local simulated provider, isolated transport |
| Two conversations in one folder | Retained the original Codex UUID and old evidence after a replacement decision. Excluded the sibling conversation | No claim about provider-generated summaries |
| Compaction and faults | Synthetic boundaries, branch lineage, missing or rewritten source, cyclic links, failed or uncertain injection and explicit recovery | Automatic compaction and Codex boundary handling lack authenticated end-to-end coverage |
| Workspace | Separate repositories and worktrees, non-Git folder, rename, symlink, real unmerged entries, substitution, partial status and ambiguous authorship | Informational sampling, no automatic reconciliation |

The [two-tab suite](../.github/workflows/two-tabs-macos.yml) checks automatic startup, the copied command, resume and return. The local compaction exercise uses the restricted-lab transport and leaves the system clipboard alone. Review the CI of the exact revision alongside these local results.

## Permissions

[Native matrix](../tests/permissions_matrix.py) compares an independent control with transferred sessions at first use and reuse. It checks applied approval and sandbox fields, permission profile, model, effort, provider and physical directory with dedicated homes and unchanged settings.

| Scenario | Before and after |
| --- | --- |
| Direct, alias, Zsh function and terminal wrapper analog | Matching controls on both phases, eight comparisons |
| Named permissions and legacy sandbox setting | Matching controls on both phases, four comparisons |
| Trusted and untrusted local project settings | Matching controls on both phases, four comparisons |
| Explicit profile | Two matching comparisons. Interactive resume from another directory reported low effort on both paths even though the profile requested medium |

The test never borrows real authentication. The Zsh wrapper is synthetic. The named profile used a read-only root. A stricter workspace-only control encountered nested sandbox restrictions before product code ran. Keep the original account, directory and native permission choices. Neither that result nor the effort observation identifies a terminal-specific cause.

## Selection quality

Run the candidate's [synthetic benchmark](../tests/bench_continuity.py) with `PYTHONPATH` pointing to one version's plugin at a time. Use an empty disposable home and temporary directory. Cases `quality`, `scale` and `pending` default to three repetitions. Use [bench_sqlite.py](../tests/bench_sqlite.py) separately with sizes `1 10 100 500 1000`. Keep large runs off paid runners. These are measurements of individual stages. Model comprehension and billed tokens are unmeasured.

The quality fixture uses 309,064 input bytes, 90 retained rows, 376,832 bytes of SQLite storage and the same 8,000-byte selection limit. It includes a test failure in a long log, a generated diff, two compaction boundaries, a competing conversation and 11 expected strings. The candidate includes its short reference index when it fits.

| Observed metric | 1.0.1 | Candidate |
| --- | ---: | ---: |
| Expected strings found | 7/11 | 11/11 |
| Missing strings | 4 | 0 |
| Repeated generated lines present | 28 | 2 |
| Duplicate row IDs / foreign canary hits | 0 / 0 | 0 / 0 |
| Excerpts selected | 7 | 10 |
| Selected bytes / estimated tokens | 1,268 / 423 | 1,566 / 522 |
| Median import plus selection in ms (range) | 15.95 (14.95–21.95) | 15.23 (13.98–15.34) |

Recovered additional evidence included the old preference, assistant suggestion, failing test and final test counts. Estimated size **increased by 99 tokens** while repeated generated lines decreased. Tests separately check English and Portuguese decisions, hypothetical examples and unsupported claims. A mention alone is insufficient to confirm a decision. A command exit code alone is insufficient to count successful tests.

## Storage and latency

Three local samples per size. Each cell gives the stable median followed by the candidate median. Parentheses show observed min–max wall seconds for import. Host load varied between runs. Archive sizes use decimal MB. Reopening identical input parsed zero new bytes in every run and still verified the source.

| Nominal MB | Initial import seconds | Reopen seconds | Append ~4 MB seconds | Selection seconds | Peak RSS MB | Initial archive MB, both |
| ---: | --- | --- | --- | --- | --- | ---: |
| 1 | 0.077 (0.026–0.086) → 0.209 (0.162–0.225) | 0.0014 → 0.0013 | 0.293 → 0.389 | 0.004 → 0.006 | 51.8 → 52.2 | 1.1 |
| 10 | 0.939 (0.291–1.001) → 1.315 (1.314–1.376) | 0.005 → 0.006 | 0.179 → 0.584 | 0.074 → 0.312 | 76.2 → 76.3 | 14.1 |
| 100 | 5.904 (5.068–12.780) → 9.835 (6.961–11.462) | 0.122 → 0.198 | 0.575 → 0.755 | 0.736 → 0.453 | 106.0 → 107.0 | 100.5 |
| 500 | 29.084 (24.015–49.451) → 27.167 (15.599–41.631) | 0.539 → 0.978 | 1.437 → 2.094 | 2.915 → 0.990 | 201.9 → 206.8 | 492.3 |
| 1,000 | 58.277 (30.527–124.984) → 50.880 (31.690–80.361) | 0.875 → 1.563 | 2.914 → 3.259 | 7.808 → 1.366 | 222.4 → 226.3 | 982.1 |

Small-input results were mixed. At 10 MB selection CPU time rose from 33 to 55 ms with 33 excerpts instead of six. At 1,000 MB selection CPU time fell from 2.748 to 0.582 seconds. Initial import CPU time was 20.61 and 20.90 seconds respectively. There is no uniform speedup. No extra lexical index was added.

Across 100 registered synthetic sources, ten concurrent workers and 100 increments, the median of per-run median latencies went from 30.58 ms (25.55–31.71) to 27.37 ms (27.21–28.57). Neither run set reported cross-session matches or duplicate IDs.

Preparing 1,000 successive revisions of a pending return took 89.21 s (84.79–93.17) and 23.81 s (18.99–35.48) respectively. Median preparation time over the last 100 fell from 76.17 to 20.12 ms. Shorter segment chains increased fixture storage from 683,334 to 1,189,210 bytes. The harness verifies seven historical receipts across each sequence. This is one growing return, distinct from 1,000 separate linked sessions.

## Cross-platform checks

Consult [Tests](../.github/workflows/tests.yml) for the per-revision POSIX matrix on both Mac architectures and Linux x64 and ARM64, package checks on Windows x64 and ARM64 and the manually dispatched WSL2 ext4 suite. The [Linux](../.github/workflows/native-linux.yml) and [Windows](../.github/workflows/windows-regression.yml) jobs exercise different runtime paths. A workflow definition alone establishes no result. See the [platform table](platform-support.md) for version-specific scope. Native Windows and WSL2 remain experimental. A hosted package check cannot qualify a physical terminal or account.
