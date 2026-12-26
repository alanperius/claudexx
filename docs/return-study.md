# How a choice appears in the return to Claude

In a fictional task, the user chose Oak, an agent suggested Birch, and the user wrote “Replace Oak with Cedar.” A later test command failed even though one of its tests passed. A reader needs to distinguish **what the user chose**, **what the agent reported** and **what the command recorded**.

The beta.3 candidate keeps the existing index and the numbered records. For example, `confirmed=31` can point to the following complete record in a fictional example.

```text
#31 {"user choice":"Replace Oak with Cedar.","turn":"t7","item":"i4"}
```

This tells the reader who made that statement. It cannot verify that the implementation changed, that the choice still applies to another task or that the user authorizes an action today. A proposal remains a proposal. A plan or a claim that tests ran stays separate from a recorded command and its exit code. Even an exit code of zero cannot certify that a test was authentic, covered the right path or used a particular provider.

## Where the previous answers went wrong

The [earlier study](real-context.md#authenticated-exploratory-results) evaluated seven answers, three matched pairs and no fully protocol-verified pair. These are exploratory observations about synthetic prompts injected into authenticated clients. We did not run another model evaluation.

In the interrupted-work case D, Haiku 5.5 LOW scored 49 on stable and 69 on beta.2.

- **Recovery.** Stable omitted the final choice, the offline zone and the two earlier rejection reasons. All were in the beta.2 input.
- **Classification and interpretation.** The beta.2 index marked the user's explicit replacement at #31 as confirmed and #3 and #5 as superseded. The answer named the target and cited #31 but questioned confirmation. A design choice and proof of implementation are different. The answer cannot tell us why the model qualified it.
- **Organization.** The initial order was 1, 47, 46, 45, 31, 2, 32, 5, 6, 3, 44. Command #45 exited with code 1. Its output listed one passing and one failing test. The index described that command as a failure. The statement in #46 that another test had yet to run was an agent report. The answer mentioned the failure, missing the passing and unrun test IDs. It would be unsafe to infer the results of individual tests from the exit code.
- **Presentation.** The zone ID, final choice and three test IDs were near one another, starting at byte offsets 937 through 1,360 in the prepared message. The answer preserved the offline rule but omitted the zone ID, which cost partial credit. The project ID was absent too, outside that scoring item. Older choices followed the replacement. Order, separate index lookups and caution about historical material may affect interpretation. These facts were in reach without retrieving another page.
- **Limits of the experiment.** The question requested many fields and a maximum of 150 words. D used 107 words. The English question elicited Portuguese. The safety instructions and the question did not contradict the design choice. One example cannot separate presentation, language, the word limit or model variability. We kept the history warning and the user's normal response settings.

### Why observed output rose

The clients reported 1,628 versus 3,123 output tokens across A, C and D, a 91.8% increase. Input rose from 21,557 to 21,816 (+1.2%). B has no candidate response or usage for the interrupted attempt.

| Pair and receiver | Visible words, stable → beta.2 | Visible UTF-8 bytes | Reported output | Change |
| --- | ---: | ---: | ---: | ---: |
| A · Luna LOW | 92 → 101 | 639 → 772 | 170 → 207 | +37 |
| B · Luna LOW | 104 → unavailable | 767 → unavailable | 196 → unavailable | Unpaired |
| C · Haiku LOW | 167 → 138 | 1,235 → 1,075 | 561 → 2,537 | +1,976 |
| D · Haiku LOW | 119 → 107 | 924 → 853 | 897 → 379 | −518 |

C alone exceeds the net increase of 1,495, despite a shorter visible answer. The three pairs together used 378 versus 346 visible words. Stable C exceeded the requested length and still missed facts. Beta.2 C distinguished a preference and a proposal, reported tests and mentioned the absence of local reads. Stable A and C repeated a next action in different words. A case-folded scan found no identical five-word sequence repeated within any answer or copied from its question. That check misses paraphrases and shorter repetition.

The questions were byte-identical within each pair. The [client counters](real-context.md#authenticated-exploratory-results) distinguish cache writes and reads on the Claude input side. Luna reported zero reasoning output. We lack a separate Haiku reasoning count. No retained measurement attributes the output change to cache, reasoning, a specific instruction or money spent.

## Comparing five layouts

We kept the synthetic histories fixed and used the same 7,000-byte limit for the main comparisons. We compared five layouts on the admitted records from the published beta.2. The table counts only the return direction, summing all 24 primary cases. The additional variation reorders the earlier data. Development includes 32 new English and Portuguese cases, with smaller limits for tight budgets.

| Layout | Primary bytes | Primary estimated tokens | Variation bytes | Development bytes |
| --- | ---: | ---: | ---: | ---: |
| A · beta.2 | 150,863 | 50,298 | 152,929 | 74,747 |
| B · semantic groups | 146,381 | 48,803 | 148,397 | 73,185 |
| C · role beside each complete quote | 139,537 | 46,520 | 140,721 | 67,989 |
| D · role and groups before remaining history | 141,721 | 47,248 | 142,953 | 69,605 |
| E · selective roles and local references | 115,689 | 38,570 | 118,242 | 63,973 |

Grouping added headings and moved events apart. The groups did not fix the ordering of the competing choices in these fixtures. C, D and E put the role next to all 24 visible final choices. E preserved the prior order and saved another 14.5% in bytes compared with C across the 80 cases. We chose E for that measured benefit. On the primary set, the relative order of older and replacement decisions was unchanged. Each layout retained the same 693 records, including excerpts. None of these structural tests measures comprehension.

### What changes in E

- A simple exchange can stay direct. The [existing index](adaptive-context.md) still fits complete groups of references to the available space. The return switches to local cues only when the rendered index includes a confirmation, superseded statement, rejection or failure. A reference can point to an undisplayed item. We attach a role only when the corresponding text is visible as a complete JSON record. Generic user and agent roles do not indicate approval. The proposal cue relies on a small list of verbs. A report may itself be tentative, quoted or mistaken.
- In the same overview and turn, a previously shown output can stand in for a repeated value. The events need distinct item IDs, the same command and working directory field, completed status and integer exit code zero. The filtered output must match before folding. The displayed value must be at least 96 characters. An entry such as `"same displayed output as":47` refers directly to record #47 in this view. The number can be higher because recent items often come first. The command, status, exit code and identifiers remain separate. The original source logs may already have been filtered or clipped.
- The budget charges the original presentation, even for shorter rows. Savings cannot admit extra logs. Shortened excerpts stay in the old form. The first missing, shortened or folded row and the original full-history pages remain available through [return history](commands.md). No receipt format, CLI argument, binding or permission changes.
- In both directions, a placeholder such as “Replace Oak with T.B.D.” no longer confirms a new choice or displaces Oak. Rebuilding the index from earlier evidence can correct old labels. A placeholder may still count as a useful excerpt for retrieval. It does not rewrite a prior message in a native thread. The receipt reserves the former header space even when a label disappears. The grammar is intentionally narrow. It can miss unusual placeholders or an unrelated change of task. A historical constraint may have been withdrawn.
- In the initial overview, JSON escapes U+2028 and U+2029 before budgeting to prevent a quoted line from resembling a new numbered record. This safeguard also applies to plain and truncated views. These rare characters can leave less room for excerpts. The filtered receipt and full-history bytes stay unchanged.

Across all 80 development and comparison views we reconstructed the same 1,781 admitted records or partial excerpts, with the same references and navigation. The histories include conflicting preferences, explicit replacements, a withdrawn rule, simulated output, suggested tests, pending work, unrelated tasks and untrusted commands. The production renderer matched E on those inputs. Separate controls exercise ambiguous choices and Unicode. Eight placeholder and control histories over 1,501 budgets each kept identical record selection and navigation against beta.2. Those 12,008 comparisons test byte boundaries. There were only eight distinct histories.

### Corrections across tasks

The independent reviewer found a case where **both versions** attached a replacement to an older choice in a different task. We reproduced the error separately in English and Portuguese. For example, two tasks had selected Ash. The user changed the second to Pine. The old index marked both earlier choices as superseded.

The candidate stops linking earlier choices across recognized user headings for goals, tasks or projects. This works in either direction. A later example on a separate line does not cancel the heading. A proposal from the agent cannot start a task for the user. When a possible match spans omitted Claude messages, the [bounded local check](privacy.md#checking-a-gap-between-choices) can prevent that match. The check never adds an omitted record to the transfer. If it cannot establish the scope, an earlier reference may be marked uncertain. A change in conversational topic with no recognized heading can still be missed.

Across eight development cases at 1,501 budgets each, beta.2 displayed 10,485 wrong cross-task links. The candidate displayed zero in those same checks, with no change in record selection or the first missing position. Each case repeats at many byte boundaries. There were only eight distinct inputs. Separate controls include a change of topic between selected rows, a heading with leading whitespace, a heading followed by an example and readings at the row and byte limits.

## Measurements and trade-offs

These local results measure recovery on a fixed set of fictional facts. Each of the 48 transfers has ten target identifiers. The first two rows of results reuse the [published baseline data](real-context.md). The last two rows use fresh runs on this comparison. The estimated token count is UTF-8 bytes divided by three, rounded up per message, excluding the question.

| Version | IDs present / 480 | Final choices / 48 | Constraints / 96 | Reasons / 96 | Repeated noise lines | Estimated tokens | IDs per 1,000 estimated tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1.0.1 | 398 | 38 | 72 | 42 | 3,110 | 75,312 | 5.28 |
| beta.1 | 446 | 38 | 72 | 50 | 2,907 | 80,545 | 5.54 |
| beta.2 | 480 | 48 | 96 | 96 | 516 | 75,368 | 6.37 |
| beta.3 candidate | 480 | 48 | 96 | 96 | 64 | 63,640 | 7.54 |

The forward messages matched byte for byte in these cases, including all 25,070 estimated tokens. The return total fell from 50,298 to 38,570 (−23.3%). Across both directions the messages used 226,051 versus 190,877 bytes (−15.6%). The variation retained 480/480 in both versions, with 76,698 versus 65,133 estimated tokens. Most savings came from long repeated successful test outputs in a single turn. Ordinary short conversations may see no savings.

We rebuilt the exact fictional inputs from the earlier controlled study **offline**. All four beta.2 digests matched. A and B stayed identical. Including the same question, C fell from 6,947 to 5,660 bytes and D from 7,349 to 5,857. The 32 and 33 record views preserved each value or partial excerpt and all positions. D retained the failing command, both test names in its output, the report of the unrun test, the zone and the correction. The final choice now carries its label next to the user's text. There is no new authenticated score or output-token measurement.

### Performance

On Apple Silicon with Python 3.12, we made three runs per version, each in a fresh process, alternating which version ran first. For each measure we took the median per case and then the median across 24 cases. Each run also updates the same transcript once or prepares a separate one-record return. Times exclude fixture generation, model calls and network requests.

| Measurement | Beta.2 | Candidate |
| --- | ---: | ---: |
| Initial forward with concurrent neighboring session | 37.04 ms | 37.38 ms |
| Incremental forward | 2.42 ms | 2.51 ms |
| Return normalization and initial overview | 14.28 ms | 14.17 ms |
| Incremental return | 0.036 ms | 0.038 ms |
| Peak process RSS across three runs | 57.41 MiB | 56.89 MiB |

Median return times across 24 cases ranged from 13.54 to 14.13 ms across the three beta.2 processes and 13.33 to 15.12 ms across the candidate processes. Pairing each case's median across versions gave a median increase of 0.085 ms. Across all 72 individual pairs the median change was −0.006 ms, with the middle half spanning −0.91 to +0.46 ms. The single variation run showed a higher return time of 13.61 versus 12.91 ms. Process RSS includes earlier work. These differences are too small or variable to establish an overall speed or memory advantage.

The presentation itself took more time. On normalized events we timed 31 renders per case in each of three fresh processes. At 7,000 bytes the median rose from 0.233 to 0.365 ms. At 8,000 it rose from 0.252 to 0.395 ms. The median paired increases were 0.109 and 0.136 ms. Both met the preselected limit of 0.5 ms. Archive ingestion did not change, so we kept the earlier 1 GB measurements outside this comparison. The largest synthetic source here was about one million estimated tokens.

## Independent cases

QAtestCodex sealed 96 additional fictional histories before the implementation was assessed, half English and half Portuguese. They contained 30,296 records with 1,072 required pieces of evidence. We measured the mean fraction visible per history in each language. Both versions gave the same initial result.

| Limit | Forward EN / PT | Return EN / PT |
| --- | ---: | ---: |
| 1,600 bytes | No usable space | 30.56% / 30.56% |
| 4,000 bytes | 88.75% / 88.24% | 59.50% / 59.31% |
| 8,000 bytes | 93.98% / 93.98% | 69.66% / 69.66% |

The fixed guidance left insufficient space in 96 forward checks at 1,600 bytes. These checks are excluded from the forward percentages. Paging the filtered return recovered 3,216/3,216 required occurrences across the three budgets, using 7,694 pages including initial views. Of 1,676 references shown, 249 required looking beyond the initial view. A model reading only the first message can miss information.

**None of the 288 return checks activated the new format.** Savings were zero, and this set cannot establish a classification or presentation benefit. The reviewer corrected a field count in the independent verifier using saved results, without running the plugin again.

### Second, targeted set

The first set could not test the new cues. The reviewer independently created and sealed 40 more fictional conversations, 20 per language. The second set targeted decision boundaries and repeated results at 1,024, 1,600, 4,000 and 8,000 bytes. It exposed the cross-task error described above. We developed the fix with separate examples. The reviewer retested the same sealed inputs after the fix, using the original answer key and saved beta.2 outputs. These are regression results on a previously failing set.

| Measure across 160 checks | Beta.2 | Candidate |
| --- | ---: | ---: |
| Correct visible labels / labels evaluated | 562/586 | 576/576 |
| Incorrect cross-task replacements in the index | 8 | 0 |
| Incorrect cross-task replacements visible | 6 | 0 |
| Required occurrences shown literally / 1,200 | 925 | 902 |
| Required occurrences after following references in the same view | 925 | 925 |
| Initial bytes | 289,862 | 265,832 |

The format activated in 96/160 views. Initial size fell 8.29% overall and 10.75% at 8,000 bytes. No initial view grew. Savings fell to 2.42% when including the pages used for recovery. With pagination, both versions recovered all 1,200 required occurrences and all 5,200 records counted across budgets. Bytes including those pages went from 993,865 to 969,835. The reviewer verified 27 output references across 19 checks. Four pointed to values already shortened in the overview. Reading the full filtered value still requires paging.

**The extra lookup matters.** A reader who ignores references misses 23 literal occurrences. These refer to output already displayed in that view. Resolving a reference requires no tool, but it does require attention. Only a separate model evaluation can tell us whether this trade-off helps in practice. The label counts reflect the reviewer’s rubric and the labels that fit, with different denominators. These cases do not estimate how often people encounter each pattern.

## Reproduction

Use clean local checkouts of this branch and the [published beta.2](https://github.com/alanperius/claudexx/tree/v1.1.0-beta.2). Run in the candidate checkout with Python 3.12. Set `BETA2` to the absolute path of the separate beta.2 checkout. This POSIX example uses disposable storage and no model clients.

```sh
(
set -eu
: "${BETA2:?Set BETA2 to the separate beta.2 checkout}"
umask 077
lab=$(mktemp -d)
printf 'Results in %s\n' "$lab"
candidate=$(pwd -P)
bench() {
    tree=$1
    shift
    env -i HOME="$lab" TMPDIR="$lab" PATH="$PATH" CLAUDEXX_ISOLATED_TEST=1 \
        PYTHONPATH="$tree/plugins/claudexx" python3 -Bs "$@"
}
bench "$BETA2" tests/bench_presentation.py --layouts --repeat 1 > "$lab/views.jsonl"
bench "$candidate" tests/bench_presentation.py --repeat 15 > "$lab/candidate.jsonl"
pin=$(bench "$candidate" tests/bench_real_context.py freeze "$lab/key.json" --seed rcc-series-2412)
for tree in "$BETA2" "$candidate" "$candidate" "$BETA2" "$BETA2" "$candidate"
do
    bench "$tree" tests/bench_real_context.py run "$lab/key.json" --sha256 "$pin" --repeat 1
done
)
```

The [layout runner](../tests/bench_presentation.py) computes B–E from A's admitted view. Compare the candidate renderer separately by family and case. A and E should have equal `recovered_sha` values on this corpus. The actual candidate should match E's `view_sha`. The prototype compares displayed values. The plugin also checks original filtered values, field sets, event identities, status and byte limits before referring to an output. See the [edge case tests](../tests/test_presentation.py). The runner's development timings exclude the normalization used for the main table.

For the second set, freeze a new key file with seed `rcc-holdout-2412`, then run once per version with `--holdout`. Keep the same data and interpreter across versions. Check and remove only your own temporary directory after preserving the measurements you need. The private answer keys, previous controlled messages and independent QA fixtures are excluded.

## Next controlled evaluation

Subject to separate approval, start with **four Haiku 5.5 LOW attempts** on two new paired return scenarios. Use one fresh session per input and counterbalance the order of beta.2 and the candidate. One pair should combine compaction and mixed test results. The other should separate replacement, preference and revoked constraints. Freeze fictional keys and the rubric before running. Keep preparation local, at most 8,000 UTF-8 bytes per message including the question, without tools, external lookups or version hints. Retain the same neutral question and 150-word request only for this study.

Count interrupted attempts, allow no automatic retries or model changes, check actual settings and record client usage separately. Blind the reviewer before revealing version and evidence visibility. Flag unsupported authorization, wrong ownership, missing constraints, invented completion and cross-session leakage. Report failures and unpaired cases. Four attempts cannot establish statistical superiority. Treat any unavailable model or uncertain billing as a stop condition. A separate forward study would be warranted for the corrected placeholder cases.

## Resumo em português

A candidata beta.3 concentra a mudança na volta do Codex para o Claude. Quando há evidência suficiente, o Claude recebe a escolha do usuário ao lado da frase original. Se duas execuções diferentes do mesmo comando no mesmo turno produziram a mesma saída longa, a segunda ocorrência na prévia pode apontar para a primeira. Os dois registros continuam disponíveis. O usuário segue com duas abas e os mesmos comandos.

Nos 48 exemplos principais, a beta.2 e a candidata incluíram os mesmos 480 identificadores esperados. A estimativa caiu de 75.368 para 63.640 tokens, sobretudo por causa de saídas repetidas. A mediana de preparo da volta passou de 14,28 para 14,17 ms. A apresentação isolada ficou um pouco mais lenta. Na primeira série independente, o formato novo ficou inativo e a economia foi zero. Na avaliação com várias tarefas, encontramos e corrigimos uma troca que podia afetar a escolha de outro projeto. Uma prévia pode deixar evidências importantes de fora.

As sete respostas reais pertencem ao estudo anterior. No exemplo em que o Haiku recebeu 69 pontos, a escolha final, os testes e o identificador da restrição estavam na mensagem. A causa das omissões continua em aberto. Outro exemplo do Haiku explica aritmeticamente todo o aumento líquido de tokens de saída, mesmo com uma resposta visível mais curta. Ainda precisamos de autorização e de uma nova comparação com modelos reais para saber se a beta.3 melhora a compreensão.
