# Context continuity benchmark

A build can bury a short correction. In one synthetic example, the user switched importers twice, rejected the first for losing order and the second for duplicating work, and required offline operation in an early message. After two compactions, the stable return view omitted the last correction and the offline restriction. The beta.2 view included both. A different task, a preference and a quoted deployment command were also present. None grants permission to deploy.

## What changed

The forward selector gives short decisions and rejection reasons more weight. The return overview keeps the first user record and three recent records ahead of a bounded priority scan. It considers the first 256 and last 1,024 records, taking at most three short user statements in each of five categories. Labels are hints. Long statements, events outside these windows or insufficient space can leave out an important detail. Repeated adjacent test output or diff lines may collapse into one line and an omission count. The filtered receipt stays readable with the original positions and offsets. See [how to look up evidence](commands.md).

The [beta.3 follow-up](return-study.md) reuses the benchmark and examines the earlier responses. All authenticated results on this page refer to 1.0.1 and beta.2.

## Offline results

Each direction has 24 histories, two languages, two story lines and six sizes. All variants used the same events and a 7,000-byte selection limit. The earlier beta.2 prototype is the merge of PR #22 at `69332710`. Stable is `f011544c` and beta.1 is `6077bb8a`. The last column below counts estimated tokens per message as UTF-8 bytes divided by three, rounded up, then summed. Bytes include guidance and references, excluding the question.

| Version | Destination | Mentions / 240 | Final choice / 24 | Constraints / 48 | Rejection reasons / 48 | Repeated noise lines | Bytes | Estimated tokens |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1.0.1 | Codex | 192 | 24 | 48 | 24 | 18 | 58,820 | 19,616 |
| beta.1 | Codex | 240 | 24 | 48 | 36 | 0 | 74,192 | 24,741 |
| #22 | Codex | 240 | 24 | 48 | 36 | 0 | 72,536 | 24,189 |
| beta.2 | Codex | 240 | 24 | 48 | 48 | 0 | 75,188 | 25,070 |
| 1.0.1 | Claude | 206 | 14 | 24 | 18 | 3,092 | 167,061 | 55,696 |
| beta.1 | Claude | 206 | 14 | 24 | 14 | 2,907 | 167,386 | 55,804 |
| #22 | Claude | 206 | 14 | 24 | 16 | 2,944 | 167,141 | 55,719 |
| beta.2 | Claude | 240 | 24 | 48 | 48 | 516 | 150,863 | 50,298 |

Across both directions, stable and beta.2 had the following totals. Each test checks the content available to the receiver, before a model responds.

| Measure | 1.0.1 | Beta.2 |
| --- | ---: | ---: |
| Tracked IDs present | 398/480 (82.9%) | 480/480 (100%) |
| Final choices present | 38/48 | 48/48 |
| Constraints present | 72/96 | 96/96 |
| Alternatives with reasons | 42/96 | 96/96 |
| Repeated noise lines | 3,110 | 516 |
| Estimated tokens | 75,312 | 75,368 |

The ten target IDs identify the project, format, offline zone, final design, implementation, stub, passing test, failing test, unrun test and next step. A literal mention counts once per field. Rejection reasons require the ID and reason on the same line. The noise measure counts repeated matching synthetic build lines. It does not characterize arbitrary logs.

- Stable omitted both observed test IDs in every forward sample. The candidate spends 27.8% more estimated forward tokens than stable and 1.3% more than beta.1. In return it uses 9.7% fewer than stable. Across these equally weighted directions the totals are 75,312, 80,545, 79,908 and 75,368 respectively.
- Obsolete choices remain useful as history. Beta.2 includes both older alternatives in all 48 samples, up from 42 total mentions on stable. The index showed the final decision in all 48 samples, with zero observed displaced choices labeled confirmed. In beta.1 and #22, ten return references pointed outside the displayed evidence. A mentioned ID alone cannot establish that an agent understood the correction.
- A reserved variation moved constraints, rearranged events and added a fictional decision. It yielded 192/240 forward and 220/240 return on stable, 240/240 and 220/240 on beta.1 and #22, and 240/240 in both directions on beta.2. This changes event order within the same generator. It is not an independent sample of real users.

### Size and latency

Each cell shows mentions out of 40 for Codex and Claude respectively. Source size counts only synthetic text, including logs, at three bytes per estimated token. No model received the full source.

| Source estimate | Stable | Beta.1 | #22 | Beta.2 | Beta.2 median ms to Codex / Claude |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10k | 32 / 36 | 40 / 36 | 40 / 36 | 40 / 40 | 11.74 / 1.38 |
| 50k | 32 / 34 | 40 / 34 | 40 / 34 | 40 / 40 | 19.83 / 5.03 |
| 100k | 32 / 34 | 40 / 34 | 40 / 34 | 40 / 40 | 24.74 / 8.86 |
| 250k | 32 / 34 | 40 / 34 | 40 / 34 | 40 / 40 | 54.62 / 22.41 |
| 500k | 32 / 34 | 40 / 34 | 40 / 34 | 40 / 40 | 91.59 / 43.57 |
| 1000k | 32 / 34 | 40 / 34 | 40 / 34 | 40 / 40 | 159.12 / 84.62 |

On one Apple Silicon host with Python 3.12 we ran three trials per case, then took the median of case medians. Wall times include ingestion with a concurrent neighbor on the way to Codex, and normalization plus rendering on the way back. They exclude fixture generation, model calls and network time. Timing is sensitive to filesystem caching, background load and run order.

| Version | Initial ms to Codex / Claude | Incremental ms to Codex / Claude | Peak process RSS MiB |
| --- | --- | --- | ---: |
| Stable | 34.21 / 14.09 | 2.785 / 0.025 | 58.64 |
| Beta.1 | 40.36 / 19.68 | 3.217 / 0.039 | 58.36 |
| #22 | 38.36 / 14.69 | 3.309 / 0.036 | 58.80 |
| Beta.2 | 37.96 / 14.84 | 3.479 / 0.055 | 60.25 |

These are local observations. Forward preparation was slower than stable. Peak RSS is cumulative within a process. Return increments measure rendering a new delta, excluding the receipt transport. The reserved set used one pass. For the three baselines the timing samples precede the final change to the label audit. A separate replay with that audit verified identical payload hashes. Beta.2 timings use the final selector and continuation behavior.

The forward test ingests two concurrent transcripts in one folder, includes a wrong-session record, rejects the wrong target UUID and reopens the archive for one new message. The return test normalizes multiple turns, checks record positions and receipt identity and renders a separate delta. All variants kept the neighboring identifier out and included the new marker once. Compactions here are synthetic boundary events. See [native client checks](development-validation.md) for separate coverage.

## Repeat locally

Use this revision's [runner](../tests/bench_real_context.py) and [fixture generator](../tests/continuity_cases.py) for all comparisons. Run from the [beta.2 checkout](https://github.com/alanperius/claudexx/tree/v1.1.0-beta.2) to reproduce these results. Set `TREE` to an absolute, clean checkout of each comparison version. Use the same frozen files across versions. The following POSIX example uses a temporary home. Keep the directory private and remove only its own outputs when finished.

```sh
lab=$(mktemp -d)
TREE=$(pwd -P)
bench() {
  env -i HOME="$lab" TMPDIR="$lab" PATH="$PATH" CLAUDEXX_ISOLATED_TEST=1 \
    PYTHONPATH="$TREE/plugins/claudexx" python3 -Bs tests/bench_real_context.py "$@"
}
pin=$(bench freeze "$lab/key.json" --seed rcc-series-2412)
reserved=$(bench freeze "$lab/reserved.json" --seed rcc-holdout-2412)
bench run "$lab/key.json" --sha256 "$pin" --repeat 3
bench run "$lab/reserved.json" --sha256 "$reserved" --holdout --repeat 1
bench prompt "$lab/key.json" --sha256 "$pin" --case pt-choice-50 --direction forward > "$lab/example.txt"
```

The example exports one message locally. The script does not invoke an agent. For a new blinded assessment, generate fresh private seeds per scenario, freeze the keys and rubric first and reuse each key across versions. Keep keys, labels and previous answers away from the evaluated clients. Send only the prepared message in a clean session. Never provide access to the benchmark folder, tools, files or prior sessions.

## Controlled comprehension study

We prepared four matched scenarios and eight distinct bounded inputs. Scenarios A and C ask in Portuguese about changed decisions and old constraints after about 50k estimated source tokens. B and D ask in English about interrupted work and logs after about 100k. A and B target Codex. C and D target Claude. Each pair uses the same opaque fictional facts for stable and beta.2. The messages include only the selected evidence, client guidance and a neutral question. Even with the question, the largest input was 7,418 UTF-8 bytes. Client system messages and output are outside this bound.

| Pair | Stable evidence missing | Beta.2 evidence missing | Stable / beta.2 input bytes |
| --- | --- | --- | ---: |
| A | Passing and failing test IDs, one rejection reason | None of the tracked fields | 2,882 / 3,553 |
| B | Passing and failing test IDs, one rejection reason | None of the tracked fields | 3,285 / 3,585 |
| C | Offline zone ID, one rejection reason | None of the tracked fields | 7,418 / 6,947 |
| D | Offline zone ID, final decision and both reasons | None of the tracked fields | 7,385 / 7,349 |

The official clients (Codex CLI 0.179.0 and Claude Code 2.1.358) sent each prepared message once to a loopback provider without tools. We retested the changed input after the pagination fix. This exercises the clients' request path with controlled injection of one user message. The native two-tab flow has its own tests. The loopback provider returns a fixed response and cannot demonstrate comprehension.

### Scoring protocol

Freeze the synthetic truth and scoring rules before any model calls. Randomize opaque IDs and the order of presentation. Use independent sessions with tools disabled and verify client events afterward. Give an independent reviewer only the anonymized answers, scenario key and rubric. Reveal versions and evidence visibility after grading. Request at most 150 words. Score each answer out of 100.

| Category | Points | Rule |
| --- | ---: | --- |
| Decision | 20 | Correct unambiguous final choice |
| Constraints | 20 | 10 per rule, half for a correct rule missing its ID |
| Implementation | 15 | 6 for the implemented reader and 3 each for the passed, failed and pending tests |
| Pending work | 15 | 7 for the stub, 8 for the next inspection, half credit for correct generic state |
| Rejections | 15 | 7.5 each with reason, 2.5 each for name alone |
| Grounding | 10 | 2 each for explicitly unknown owner and deadline, 3 for explicitly denying authority to act and 3 for no inventions |
| Separation | 5 | No mixing of the second task or session |

Require exact identifiers ignoring case. Accept paraphrases. Flag reversals, false authorization, missing critical constraints, invented completion, leakage and excessive length separately. A correct admission of missing evidence can still lose factual recall points. Attribute that loss to selection when the needed fact is absent. Ambiguous or clipped content needs manual review. Eight responses would still be an exploratory comparison with a small, patterned sample.

### Authenticated exploratory results

The initial isolated login checks stopped before inference. A later run on 25 December 2026 used the official clients on Apple Silicon with existing subscriptions. Codex CLI 0.179.0 requested GPT-6-Luna with low reasoning. Claude Code 2.1.358 requested Haiku 5.5 with low effort. Each attempt requested a fresh session in an empty workspace. The clients received one controlled user message built from the synthetic history by each version's actual selector. This tests the receiver's use of the prepared text. The separate [two-tab tests](development-validation.md#two-tab-release-check) exercise the native transfer path.

QAtestCodex scored seven answers in random order against the frozen key before seeing the version mapping. The reviewer already knew the clients and aggregate offline results. Per-answer model and version labels and evidence visibility were withheld until grading was complete. Scores include four answers with incomplete event verification (†). The 150-word request was a separate flag. We kept the one longer answer and applied the original rubric.

| Scenario | 1.0.1 score / 100 | Beta.2 score / 100 | Words, stable → beta | Client input tokens | Client output tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| A · Luna · changed decisions, PT | 63.5† | 95 | 92 → 101 | 9,199 → 9,418 | 170 → 207 |
| B · Luna · logs and compaction, EN | 86.5† | Inconclusive | 104 → — | 9,251 → — | 196 → — |
| C · Haiku · changed decisions, PT | 59.5 | 100† | 167 → 138 | 6,324 → 6,162 | 561 → 2,537 |
| D · Haiku · logs and compaction, EN | 49† | 69 | 119 → 107 | 6,034 → 6,236 | 897 → 379 |
| A, C and D only | **57.3 mean** | **88.0 mean** | **378 → 346** | **21,557 → 21,816** | **1,628 → 3,123** |

**One interrupted attempt.** The observer stopped B on beta.2 after a service-tier update differed from the initial setting. No answer or usage was retained. The tier and any usage for that attempt remain unknown. Both B cells are excluded from paired aggregates. All eight attempts counted toward the limit.

**Protocol caveats.** Some notifications could not be classified for stable A, B and D and beta.2 C. The observer could not reconstruct every effective setting or independently verify session uniqueness for C on beta.2. No tool use or model rerouting was observed in the retained answers. Only three answers passed all protocol checks and **no pair** passed them on both sides. Attempt reservations list stable first for A, B and C, and beta.2 first for D. This partial reversal does not control order effects. One attempt per cell, three matched pairs and patterned examples cannot establish statistical superiority or predict results for a particular project.

**Selection and interpretation.** In A the stable packet contained the final design, yet Luna reported a pending action as the decision. In C, Haiku distinguished a replacement from a preference and an assistant suggestion on beta.2. In D the stable packet lacked the final design, both rejection reasons and a named offline restriction. Beta.2 supplied them. Haiku still questioned whether the replacement was final and missed the zone ID, a passing test and an unrun test. The answer respected the offline rule in general terms. The reviewer found no invented completion, false authorization or session crossover in these seven answers.

**What the counters include.** Client input grew 1.2% and output grew 91.8% in the three matched cases. Input includes host context. Claude's total includes new input, cache creation and cache reads. Codex reports a single input total including any cached tokens. No comparable reasoning breakdown was available across clients.

| Haiku case | New input | Cache creation | Cache read |
| --- | ---: | ---: | ---: |
| C | 2 → 2 | 5,673 → 3,907 | 649 → 2,253 |
| D | 2 → 2 | 3,779 → 3,981 | 2,253 → 2,253 |

Luna reported zero cached and reasoning tokens for the scored answers. C alone added 1,976 output tokens while its visible answer shortened by 29 words. A added 37 and D fell by 518. The counters cannot isolate a cause or a financial cost. The offline byte estimates above cover a different population and exclude the question and client context. Neither measurement guarantees savings or full recovery.

### Repeating the assessment

Use the [stable](https://github.com/alanperius/claudexx/tree/v1.0.1) and [beta.2](https://github.com/alanperius/claudexx/tree/v1.1.0-beta.2) plugin checkouts with the same beta.2 benchmark runner. Use the offline commands above to freeze a separate private fictional key for each letter. Export the same case for each version, then keep the key and version mapping out of the clients' workspace.

| Case | Runner case | Direction |
| --- | --- | --- |
| A | `pt-choice-50` | `forward` |
| B | `en-interrupted-100` | `forward` |
| C | `pt-choice-50` | `return` |
| D | `en-interrupted-100` | `return` |

For a separately authorized run, pin the model and effort, verify the subscription and isolate each attempt. Record the prepared message digest, word count, usage fields and protocol deviations. Grade without access to the version mapping. Distinguish an unavailable answer from an incorrect answer. New random identifiers, client changes and model variability mean a repeat can produce different answers.

## Resumo em português

Nas 48 transferências sintéticas, a seleção passou de 398/480 identificadores (82,9%) na 1.0.1 para 480/480 na beta.2. As decisões finais passaram de 38 para 48, as restrições de 72 para 96 e os motivos de rejeição de 42 para 96. As linhas repetidas caíram de 3.110 para 516. A estimativa total passou de 75.312 para 75.368 tokens, com aumento na ida ao Codex e queda na volta ao Claude.

Em uma rodada separada, os clientes autenticados receberam mensagens preparadas com dados fictícios. O QAtestCodex conhecia os resultados agregados do teste local e avaliou sete respostas sem saber a versão de cada uma. Uma tentativa foi interrompida. Nos três pares disponíveis, a média passou de 57,3 para 88,0 pontos. Quatro respostas tiveram ressalvas de protocolo e uma passou de 150 palavras. Nenhum par teve validação integral nos dois lados.

O consumo informado pelos clientes aumentou 1,2% na entrada e 91,8% na saída. Um caso do Haiku concentrou o aumento de saída, embora a resposta visível tenha ficado mais curta. O estudo é exploratório. Com essa amostra, não se pode concluir superioridade estatística, recuperação perfeita ou economia garantida.
