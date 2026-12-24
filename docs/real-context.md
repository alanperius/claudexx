# Context continuity benchmark

A build can bury a short correction. In one synthetic example, the user switched importers twice, rejected the first for losing order and the second for duplicating work, and required offline operation in an early message. After two compactions, the stable return view omitted the last correction and the offline restriction. The beta.2 view included both. A different task, a preference and a quoted deployment command were also present. None grants permission to deploy.

## What changed

The forward selector gives short decisions and rejection reasons more weight. The return overview keeps the first user record and three recent records ahead of a bounded priority scan. It considers the first 256 and last 1,024 records, taking at most three short user statements in each of five categories. Labels are hints. Long statements, events outside these windows or insufficient space can leave out an important detail. Repeated adjacent test output or diff lines may collapse into one line and an omission count. The filtered receipt stays readable with the original positions and offsets. See [how to look up evidence](commands.md).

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

Use this revision's [runner](../tests/bench_real_context.py) and [fixture generator](../tests/continuity_cases.py) for all comparisons. Run from this candidate checkout. Set `TREE` to an absolute, clean checkout of each comparison version. Use the same frozen files across versions. The following POSIX example uses a temporary home. Keep the directory private and remove only its own outputs when finished.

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

Freeze the synthetic truth and scoring rules before any model calls. Randomize opaque IDs and the order of presentation. Use independent sessions with tools disabled and verify client events afterward. Give an independent reviewer only the anonymized answers, scenario key and rubric. Reveal versions and evidence visibility after grading. Use a maximum of 150 words. Score each answer out of 100.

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

### Model status

Authenticated comprehension remains unmeasured. GPT-6-Luna with low reasoning and Claude Haiku 5.5 with low effort were the planned targets. The Claude subscription was unavailable to the isolated client. The Codex preflight failed with a permission error before account, quota and model checks. A separate offline launch with account and model cache reads blocked also failed. This does not identify a fault in either agent or establish a requirement for users to start a server.

No authenticated user messages were submitted. No blind answer scores, provider token counts or inference charges were observed. The tables above quantify available evidence. They cannot establish better model answers.

## Resumo em português

A beta.2 deu prioridade a correções e restrições antigas na volta ao Claude. Em 24 históricos sintéticos por direção, o texto selecionado continha 240 de 240 identificadores em cada sentido. A versão 1.0.1 apresentou 192 na ida e 206 na volta. As mensagens preparadas para o Codex cresceram 27,8% em tokens estimados. Na volta, caíram 9,7%. Somando as duas direções, a diferença foi de 56 tokens estimados a mais em 48 mensagens.

Os clientes oficiais enviaram as oito entradas a provedores locais simulados. A verificação de login e permissões impediu a avaliação autenticada antes do primeiro turno. A capacidade dos modelos reais de usar essas evidências ainda precisa ser medida.
