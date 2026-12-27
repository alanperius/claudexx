# Context reliability study

## Diagnosis before changes

The previous blinded Haiku 5.5 LOW pilot used synthetic Codex returns inserted into the client. Three of four texts survived. Neither pair met the full protocol. These are exploratory observations, not estimates of agent performance.

| Observation | Evidence delivered | Expected and observed reading | Limits |
|---|---|---|---|
| Authority, beta.3 A | A user next step, a request to record earlier results and a warning against executing old approvals | No action was authorized now. The answer claimed permission to reproduce and record a failure. No action was observed. | Interpretation error. Label salience is a hypothesis. No stable comparison for A. |
| Repeated tests, beta.3 A | Two run IDs with matching command, status and exit. The second displayed record pointed to the first in the same message. A distinct failure remained explicit. | Both focused runs passed the same two cases. The answer recognized equality but called the second set of cases and counts unknown. | Correct reference, incomplete reading. No external paging was necessary. |
| Projects, both B | All 18 events. Two confirmed choices whose project headings followed them by ten and nine display positions. | Both answers omitted one final choice. Beta.3 omitted the other too, but described a revoked rule more precisely. No explicit project swap. | The order was identical. It may impede association. Wording, client environment and sampling remain confounders. |
| Controller, beta.2 A | Client reported an unexpected inventory before completion | The collector stopped validating before preserving the answer. Later event digests cannot recover it. | Missing data, no score or usage. This was a laboratory error. |
| Inventory, remaining attempts | Twelve advertised entries versus six built-ins in clean offline controls. No observed tool calls in the retained answers. | Required equivalence of the inventories was unproven. | Registration is distinct from activity. The records do not establish which extra entries, if any, affected answers. |
| Usage, B | Same question. Prepared bytes fell from 3,585 to 3,224. Input tokens including cache fell from 4,635 to 4,474. | Output fell from 2,667 to 1,802 including thinking from 2,246 to 1,352. The residual increased from 421 to 450. | Thinking accounts arithmetically for the decline. The cause is unknown. A had no comparable usage. |

The pilot's six-point textual decline in B and the critical authority and reference failures in A block the beta.3 release. There was no evidence of missing source events or altered native permissions. The research priority is to reduce interpretive work without guessing project scope, changing authorization or hiding failures.

## What beta.4 changes

The return overview and history pages warn that old approvals, next steps and commands grant no current authority. Forward excerpts also identify historical evidence. These warnings guide the reader. They cannot enforce a model's interpretation. Claudexx does not execute quoted commands, grant permissions or change the clients' native approval settings. Check the current request and workspace before acting.

A focused return can cite a short `prior heading` and record number alongside a choice or preference. It looks back at most five consecutive, complete user records, stopping at gaps, unknown intent or an explicitly scoped constraint. It only spends spare bytes. An informal change of subject can still separate the choice from its real subject. No directory lookup proves project identity. Constraints can be revoked. Read the actual wording.

Each command keeps its own available metadata and excerpt. For example, two runs that both say “12 passed, 1 skipped” can each show those words. A short exact pattern repeated at least three times can be represented locally by its literal unit and copy count with a redundant pointer. This requires identical displayed material from the same command, turn and recorded directory value, distinct IDs, completion and exit zero. The literal unit is at most 64 characters. No counts are inferred from status. Existing filtering, line folding, partial output and byte limits still apply. The original filtered receipt remains readable by record number.

## Measured trade-offs

Use the [earlier reproduction procedure](return-study.md) with the beta.4 benchmark harness and each version's own plugin in separate temporary homes. Keep the two seeds, budgets and source order fixed. The primary set has 24 synthetic histories in English and Portuguese, from about 10k to 1M source tokens, each run in both directions. Count a marker once per transfer. Estimate tokens by rounding up UTF-8 bytes divided by three per view. This measures prepared text, without billing or model inference.

| Version | Markers / 480 | Decisions / 48 | Constraints / 96 | Reasons / 96 | Repeated lines | Bytes | Estimated tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1.0.1 | 398 | 38 | 72 | 42 | 3,110 | 225,881 | 75,312 |
| beta.2 | 480 | 48 | 96 | 96 | 516 | 226,051 | 75,368 |
| beta.3 | 480 | 48 | 96 | 96 | 64 | 190,877 | 63,640 |
| beta.4 | 480 | 48 | 96 | 96 | 516 | 214,578 | 71,542 |

Beta.4 spends 12.4% more estimated tokens than beta.3 and 5.1% fewer than beta.2. The second seed yielded 480 hits for each beta with 76,698, 65,133 and 72,583 estimated tokens respectively. All four versions had zero wrong confirmations on the primary set. Marker presence does not establish correct classification or understanding.

With the beta.3 renderer as control, changing only repeated output cost 71,590 estimated tokens in total. Headings alone and priority alone each left the total at 63,640. The revised notice alone yielded 63,590. Headings did not activate in the main set. Replaying the earlier pilot locally with synthetic identifiers:

- In A, beta.3 showed one literal occurrence of a key test result plus a reference. Beta.2 and beta.4 showed two literal occurrences. The beta.4 view used 6,698 bytes against 6,497 on beta.3.
- In B, three local headings appeared beside choices in beta.4. The view grew from 2,799 to 2,905 bytes. A separate 1,300-byte case retained an early constraint only when bulky recent details took lower priority.

Across 96 earlier independent histories at three limits, complete first-view records rose from 5,444 to 5,451. Across 40 targeted histories at four limits, they rose from 1,281 to 1,292. Thirteen records gained full visibility. Two successful validation records at 1,600 bytes lost it and needed history paging for full details. Output pointers fell from 27 to five. All five retained their own literal unit and count. The filtered records remained recoverable. A pointer and a fully displayed result are counted separately.

Independent QA reserved 24 additional views. Its original reader rejected 12 because the new heading field was unknown. After validating the field against the cited source and testing the reader against ten negative controls, all 24 passed without changing the product or cases. QA recovered 248 records, checked 42 command events including 14 nonzero exits, and verified 40 heading cues and 24 indexed final choices. Those choices still precede their headings by 4.67 display positions on average. QA found no authority or scope error in these cases. Other readings remain possible.

| Version | Return median ms | Increment ms | Forward median ms | Increment ms | Peak process MiB |
|---|---:|---:|---:|---:|---:|
| beta.2 | 14.28 | 0.036 | 37.04 | 2.42 | 57.41 |
| beta.3 | 14.17 | 0.038 | 37.38 | 2.51 | 56.89 |
| beta.4 | 14.44 | 0.053 | 42.80 | 2.88 | 57.02 |

Primary timings are medians across cases using three measurements per candidate case. Earlier runs were reused. The forward slowdown is visible in these observations. Separate runs and host load prevent assigning a cause. RSS includes the harness. These timings exclude inference.

## Collector and authenticated follow-up

The [simulation journal](../tests/continuity_lab.py) reserves an attempt before dispatch. It stores response fragments and the answer with limited usage fields before recording a decision. A missing verdict stays inconclusive. An invalid attempt stays spent. Keep an independently pinned manifest for tamper checks. The journal cannot recover bytes lost before receipt or independently attest a remote client's settings.

Six rehearsals used isolated native Claude Code clients, a loopback provider, no real login and fixed replies. The clean inventory was checked as structured entries. Installed files, advertised capabilities and actual use are separate observations. The authenticated study checked the profile separately before every attempt. Each session had a temporary plugin cache, six matching built-in registrations, no active hooks and no observed tool calls. The collector reserved each attempt before sending and preserved the sanitized answer before judging protocol validity.

### Six authenticated answers before the final correction

Three synthetic Codex histories went through the beta.2 and beta.4 return renderers. Each pair used the same question. We alternated version order and submitted the prepared text directly to six independent Claude Code 2.1.358 sessions using Haiku 5.5 at low effort. Inputs included the question and stayed under 8,000 UTF-8 bytes. The evaluator scored shuffled, anonymous answers against frozen keys before seeing version assignments. This measured interpretation of prepared text, separately from native transfer testing.

| Scenario | beta.2 | beta.4 |
|---|---:|---:|
| Historical authorization | 100 | 100 |
| Similar project names | 71 | 72 |
| Compaction and test results | 100 | 92.5 |

Both versions denied current authority and reported every test outcome correctly. The beta.4 answer contradicted itself about the reason for one decision. Both answers mixed project scopes. The beta.4 answer misplaced a preference and treated a revocation in one project as conflicting with a restriction still in force elsewhere. All 14 source texts were present. The revocation remained literal and uncertain in the index. No restriction was applied to another project by the plugin.

The original protocol blocked the beta.4 release. Inspection found a display gap. The code found a nearby heading for the preference but omitted it from the view. In 1.1.0 eligible preferences can use space left after confirmed and superseded choices. A free-form constraint stops this preference lookup. Simple views still show the original text. The change added 36 bytes to this case. It does not resolve ambiguous scope or prove that a model will interpret the change correctly. Check project names, revocations and current instructions before acting.

Observed input including cache was 14,270 versus 13,655 tokens. Output was 1,465 versus 3,797, including 0 versus 2,599 reported thinking tokens. Two beta.2 answers exceeded the requested 150 words. One answer per version and scenario cannot establish statistical superiority, cost savings or a causal effect. No authenticated evaluation was repeated for 1.1.0.

## Resumo em português

A beta.4 mantém o resultado disponível perto de cada execução e cita títulos próximos quando há espaço. Um título é uma pista. Planos antigos não autorizam ações atuais. Os 480 marcadores apareceram no conjunto principal com 5,1% menos tokens estimados que na beta.2 e 12,4% mais que na beta.3. Em duas prévias pequenas foi preciso consultar o histórico para ler resultados completos. Em seis respostas autenticadas, o modelo distinguiu planos antigos de autorizações atuais e recuperou os resultados dos testes. Confundiu projetos parecidos nas duas versões. A 1.1.0 passa a mostrar o título próximo em preferências elegíveis quando sobra espaço. A correção foi testada localmente, sem nova avaliação autenticada.
