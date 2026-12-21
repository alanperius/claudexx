"""Verify the complete capture and recalculate benchmark statistics."""

import argparse
import json
from pathlib import Path
import re
import statistics


CASES = (('initial', 100_000), ('incremental', 8_000))
CORPORA = ('repeat', 'mixed', 'unique')
VARIANTS = ('baseline', 'candidate')
MEASUREMENTS = ('elapsed_ns', 'vmhwm_before_bytes', 'vmhwm_after_bytes', 'ru_maxrss_bytes')


def verify(path, stage):
    messages = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    assert len(messages) == 8
    assert messages[0] == {'preflight': 'aarch64-offline-nonroot', 'stage': stage}
    assert messages[-1] == {'complete': stage, 'scratch_empty': True, 'children_reaped': True}
    nominal, pairs = (1_000_000, 1) if stage == 'smoke' else (1_000_000_000, 4)
    expected_order = [list(VARIANTS if index % 2 == 0 else VARIANTS[::-1]) for index in range(pairs)]
    reported = iter(messages[1:-1])
    result = []
    for corpus in CORPORA:
        previous_archive = None
        for case, budget in CASES:
            record = next(reported)
            assert (record['corpus'], record['case'], record['budget']) == (corpus, case, budget)
            assert record['nominal_bytes'] == nominal and record['orders'] == expected_order
            assert nominal <= record['source_bytes'] < nominal + 3_000_000
            assert record['semantic_parity'] is True
            archive = tuple(record[key] for key in ('archive_digest', 'archive_bytes', 'archive_rows'))
            assert re.fullmatch('[a-f0-9]{64}', archive[0]) and archive[1] > 0 and archive[2] > 0
            assert previous_archive is None or archive == previous_archive
            previous_archive = archive
            assert record['after'] == (0 if case == 'initial' else max(0, archive[2] - 250))
            semantics = record['semantics']
            assert all(re.fullmatch('[a-f0-9]{64}', semantics[key]) for key in ('output_digest', 'ordered_ids_digest'))
            assert 0 < semantics['rows_selected'] <= archive[2] and 0 < semantics['charged_bytes'] <= budget
            assert set(record['samples']) == set(VARIANTS)
            for variant in VARIANTS:
                sample = record['samples'][variant]
                assert len(sample) == pairs
                assert all({key: value for key, value in item.items() if key not in MEASUREMENTS} == semantics for item in sample)
                for field in MEASUREMENTS:
                    values = [item[field] for item in sample]
                    assert all(type(value) is int and value > 0 for value in values)
                    if field != 'elapsed_ns':
                        assert all(value % 1024 == 0 for value in values)
                    assert record['summary'][variant][field] == {
                        'median': statistics.median(values), 'min': min(values), 'max': max(values),
                    }
            result.append(record)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=('smoke', 'large'))
    parser.add_argument('capture', type=Path)
    args = parser.parse_args()
    for record in verify(args.capture, args.stage):
        start, end = [record['summary'][variant]['elapsed_ns']['median'] for variant in VARIANTS]
        worker_peak = [record['summary'][variant]['vmhwm_after_bytes']['median'] for variant in VARIANTS]
        print(f"{record['corpus']:>6} {record['case']:>11} {start/1e6:9.3f} → {end/1e6:9.3f} ms  "
              f"{(end/start-1)*100:6.1f}%  Δ VmHWM {(worker_peak[1]-worker_peak[0])/1024**2:+.2f} MiB")


if __name__ == '__main__':
    main()
