"""Validate the complete rehearsal capture and emit only synthetic records."""

import json
from pathlib import Path
import re
import sys
import uuid


ROOT = Path('/fixture')
PHASES = (
    ('beta4', '0.3.0-beta.4', 28, 1, 3), ('beta6', '0.3.0-beta.6', 32, 3, 5),
    ('rc', '1.0.0-rc.1', 32, 4, 6), ('stable', '1.0.0', 32, 6, 8),
    ('rc', '1.0.0-rc.1', 32, 7, 9), ('stable', '1.0.0', 32, 9, 11),
)


VERSIONS = {version: members for _, version, members, _, _ in PHASES}


def verify_vendor(vendor, version, members):
    assert set(vendor) == {'version', 'members', 'active_orphan_marker', 'retired'}
    assert vendor['version'] == version and type(vendor['members']) is int and vendor['members'] == members
    assert type(vendor['active_orphan_marker']) is bool
    retired = vendor['retired']
    assert set(retired) == set(VERSIONS) - {version}
    for previous, state in retired.items():
        if state == 'not-present':
            continue
        assert set(state) == {'orphan_marker', 'matching_members', 'observed_files'}
        assert type(state['orphan_marker']) is bool
        matching, observed = state['matching_members'], state['observed_files']
        assert type(matching) is int and 0 <= matching <= VERSIONS[previous]
        assert type(observed) is int and observed >= matching


def main(root, command_status):
    output, status = root / 'out.jsonl', root / 'status.log'
    assert output.stat().st_size <= 65_536 and status.stat().st_size <= 1024
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert all(type(row) is dict for row in records)
    stages = [row for row in records if 'phase' in row]
    if command_status:
        label = status.read_text().strip()
        print(json.dumps({'completed_phases': len(stages), 'error': label if re.fullmatch(
            r'(?:Failure|Failure class): [A-Za-z0-9-]{1,80}', label) else 'unclassified'}))
        raise SystemExit(1)
    assert not status.stat().st_size
    assert len(records) == 1 + 2 * len(PHASES)
    assert records[0] == {'codex_version': '0.178.0', 'claude_version': '2.1.347'}
    for number, (kind, version, members, receipts, accumulated) in enumerate(PHASES, 1):
        began, stage = records[2 * number - 1:2 * number + 1]
        assert began == {'begin_phase': number, 'snapshot': kind}
        assert set(stage) == {'phase', 'writer', 'vendors', 'verified_receipts', 'records_before_ack', 'acknowledged'}
        assert stage['phase'] == number and stage['writer'] == ('codex' if number % 2 else 'claude')
        assert stage['verified_receipts'] == receipts and stage['records_before_ack'] == accumulated
        assert stage['acknowledged'] is (number == len(PHASES))
        assert set(stage['vendors']) == {'codex', 'claude'}
        for vendor in stage['vendors'].values():
            verify_vendor(vendor, version, members)
    directory = root / 'market/receipt-fixture'
    binding = json.loads((directory / 'binding.json').read_text())
    assert binding['uuid'] == str(uuid.UUID(int=7001)) and binding['thread_id'] == str(uuid.UUID(int=7002))
    assert not set(binding) & {'return_pending', 'next_prompt_receipt', 'resume_receipt'}
    receipt = binding['return_checkpoint']['last_receipt']
    assert receipt == str(uuid.UUID(receipt))
    assert len(list(directory.glob('*.return-delta.json'))) == 9
    assert (directory / f'{receipt}.return-delta.json').is_file()
    for stage in stages:
        print(json.dumps(stage, sort_keys=True))
    print(json.dumps({'persisted_final_ack': True, 'historical_delta_count': 9}, sort_keys=True))


if __name__ == '__main__':
    try:
        main(ROOT, int(sys.argv[1]))
    except (AssertionError, KeyError, OSError, TypeError, ValueError):
        print('Rehearsal report rejected.', file=sys.stderr)
        raise SystemExit(1) from None
