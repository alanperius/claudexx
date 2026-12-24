# Adaptive task references

This experiment targets the next beta. The [published beta.1](https://github.com/alanperius/claudexx/releases/tag/v1.1.0-beta.1) is unchanged. No extra service, model turn, configuration or user step is needed.

## Selection rule

Claudexx uses the evidence already selected for the transfer. It does not estimate complexity from transcript length. A long reply with no task signals can be direct. A short correction can need both the new choice and the choice it replaced.

| Situation | Presentation |
| --- | --- |
| Direct | Send excerpts without an index when there are no useful task labels or no whole group fits. |
| Compact | Share one pointer among labels with exactly the same ordered references. When space is tight, reserve the fields beta.1 could show before adding whole groups. |
| Full | Keep every distinct reference in the bounded index when it fits. Grouping still applies. History and receipt commands remain available for detail. |

The choice is made while packing fields. There is no separate complexity score. A new task, multiple decisions, rejections, failures, compacted history and file operations can add distinct pointers. The source index keeps up to four references per label. It cannot count all tasks or actual files. One change record can cover several paths. Previous deliveries contribute only through the existing verified history path. Return positions include the receipt offset. A partial receipt must retain its scope marker or omit the index.

Only positive integer references and fixed labels are rendered. Priority for spare space starts with partial scope, superseded choices, failures and confirmations. The prefix identifies the source and uncertainty. The local v1 packet, trust boundary, archive filter, excerpt selection, delivery checks and budgets are unchanged.

## Measurements

Seven local repetitions per version on Apple Silicon using Python 3.12. All versions used the same synthetic inputs and selector limit of 8,000 UTF-8 bytes. The sample estimate rounds bytes up at three bytes per token per conversation. It includes excerpts and any index and separator. It excludes the usual protocol header, developer instructions, workspace report and transport encoding. Provider billing and understanding were not measured.

| Forward selection | 1.0.1 | beta.1 | Experiment |
| --- | ---: | ---: | ---: |
| Mixed sample, expected phrases found | 7/11 | 11/11 | 11/11 |
| Mixed sample, estimated tokens | 423 | 522 | 499 |
| Mixed sample, index contribution | 0 | 94 | 71 |
| All 13 conversations, expected phrases found | 53/58 | 58/58 | 58/58 |
| Total bytes | 5,075 | 6,572 | 6,071 |
| Index bytes excluding separators | 0 | 2,045 | 1,544 |
| Total estimated tokens | 1,695 | 2,194 | 2,027 |
| Incorrect or missing confirmed and superseded pointers | No index | 0 / 0 | 0 / 0 |
| Median time for the suite in ms | 21.15 | 23.70 | 22.03 |
| Wall time range in ms | 16.37–42.33 | 20.60–61.53 | 19.96–277.56 |
| Median warm selection in µs | 62.68 | 215.06 | 167.77 |
| Median warm CPU in µs | 61.86 | 176.28 | 145.40 |

The seven original samples and six additional English and Portuguese cases include hypothetical changes, conflicting decisions, rejected approaches, tool failures, two tasks and multiple compactions. One mixed fixture uses a disposable on-disk archive. The other twelve use the in-memory adapter. Warm times average 50 selections of the two-task case per repetition. Wall time varied widely, including warm outliers of 9.38 ms and 5.45 ms in the two newer builds. These runs support a size benefit, without establishing a speedup.

Compared with beta.1, the experiment saved 167 estimated tokens (7.6%) and 501 index bytes (24.5%). The selected excerpt hashes and IDs matched in all 13 cases. The benchmark checked the displayed references against seven confirmations and five superseded references. Keeping just the latest pointer per label would drop one of each. The two plain exchanges remained at 45 and 32 tokens. The experiment still costs more than 1.0.1 overall.

An initial priority-only prototype displaced a goal at tight limits. Reserving beta.1 fields corrected that loss. A separate sweep replayed each of the 13 sets of references at every integer index budget from 0 to 512. Across 6,669 comparisons, the revised index retained every label and ordered list that beta.1 displayed. It fit extra labels in 1,140 cases. Of those, 583 included another confirmation, superseded choice, failure or constraint. These are repeated budget checks on the same fixtures.

The single explicit goal kept its pointer because it has a meaningful label, even when it is the only row. Its sample fell from 64 to 53 estimated tokens. A length-only rule would miss this distinction.

## Return path

The return tests count the initial page including its header, recovery command, separators and continuation when present. A six-record return fell from 980 to 933 bytes compared with beta.1. At 255, 256 and 257 records the 8,000-byte pages kept all 116 previously visible record IDs and added one. The 257-record test also uses an offset of 12. The fuller pages grew by 13–17 bytes. A smaller index can allow more evidence into a page.

Independent QA found a boundary case in the first prototype. A 90-record overview with a longer recovery command fit one more record but used 8,002 bytes. The fixed version reserves space for both the recovery command and continuation, as well as record numbers and line breaks. It used 7,892 bytes, keeping the same next position as beta.1. The minimum 500-byte history page also advances through long UTF-8 records instead of repeating an empty page. Three additional repetitions after the page fix reproduced the seven-run sample's selected excerpts, label sets and page sizes above. The timing table measures the forward path, unchanged by the return fix.

## Reproduction

Run [bench_adaptive.py](../tests/bench_adaptive.py) from this revision with separate, disposable home and temporary directories. Set `PYTHONPATH` to the absolute `plugins/claudexx` directory of each clean checkout in turn. Use [1.0.1](https://github.com/alanperius/claudexx/tree/v1.0.1), [beta.1](https://github.com/alanperius/claudexx/tree/v1.1.0-beta.1) and the experimental checkout. Run `python3 -Bs tests/bench_adaptive.py --repeat 7`. Check the selected IDs and excerpt digests, visible labels, omissions, errors and byte totals. [Regression tests](../tests/test_adaptive.py) cover shared pointers, malformed IDs, history carried forward, tight budgets and both sides of the 256-record boundary.

To revert this experiment, return to the published beta.1 checkout in the test profiles. It can read the same stored v1 packet. Follow the [stable rollback guide](continuity.md#roll-back-to-101) to return to 1.0.1.
