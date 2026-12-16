"""Measure reuse of a checked NTFS directory handle in a synthetic return archive."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
from unittest.mock import patch
import uuid

from codexp_cli import bridge, history, windows_files as win


CLAUDE = str(uuid.UUID(int=101))
CODEX = str(uuid.UUID(int=102))
NAMESPACE = uuid.UUID(int=103)
SIZES = (100, 500, 1000, 5000)


def encoded(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('ascii')


def seed(root, size):
    payload = bytearray()
    known = {}
    prior = None
    for number in range(1, size + 1):
        receipt = str(uuid.uuid5(NAMESPACE, str(number)))
        row = {'kind': 'userMessage', 'text': f'Fictional marker {number:05d}. ' + 'ordinary data. ' * 14}
        if payload:
            payload.extend(b',')
        payload.extend(encoded(row))
        metadata = {'receipt': receipt, 'source': CLAUDE, 'task': CLAUDE, 'thread': CODEX,
                    'verified_projects': []}
        prefix, suffix = encoded(metadata | {'records': None}).split(b'"records":null', 1)
        checksum = hashlib.sha256(prefix + b'"records":[')
        checksum.update(payload)
        checksum.update(b']' + suffix)
        metadata['checksum'] = checksum.hexdigest()
        segment = bridge.delta_path(root, receipt)
        win.new_private_file(segment)
        segment.write_bytes(encoded({'packet': metadata, 'count': number, 'base': prior, 'suffix': [row]}))
        if number in SIZES:
            known[number] = (metadata, hashlib.sha256(b'[' + payload + b']').hexdigest())
        prior = receipt
    return known


def read_pinned(root, source, receipt, *, on_open=None):
    with win.pinned_directory(root) as (root_handle, _):
        if on_open:
            on_open()

        def read_delta(directory, segment_id):
            assert directory == root
            # The baseline also verifies the protected root before each individual read.
            win.require_private(root_handle, protected=True)
            with win.opened(bridge.delta_path(root, segment_id)) as (handle, _):
                win.require_private(handle)
                with win.binary_stream(handle) as stream:
                    return json.loads(stream.read().decode('utf-8'))

        with patch.object(bridge, 'read_delta', read_delta):
            return bridge.archived_packet(root, source, receipt)


def verify(value, metadata, rows, expected_digest):
    records = value['records']
    assert {key: data for key, data in value.items() if key != 'records'} == metadata
    assert len(records) == rows
    assert hashlib.sha256(encoded(records)).hexdigest() == expected_digest


def summary(values):
    return [round(statistics.median(values), 2), round(min(values), 2), round(max(values), 2)]


def compare(root, counts, trials):
    for number, (metadata, expected_digest) in counts.items():
        timings = {name: [] for name in ('per_file', 'pinned')}
        methods = {'per_file': bridge.archived_packet, 'pinned': read_pinned}
        # Verify initial comparability outside the recorded repetitions.
        for method in methods.values():
            verify(method(root, CLAUDE, metadata['receipt']), metadata, number, expected_digest)
        for index in range(trials):
            order = tuple(methods)
            if index % 2:
                order = tuple(reversed(order))
            for name in order:
                start = time.perf_counter_ns()
                value = methods[name](root, CLAUDE, metadata['receipt'])
                elapsed = time.perf_counter_ns() - start
                verify(value, metadata, number, expected_digest)
                timings[name].append(elapsed / 1e6)
        print(json.dumps({'segments': number, 'trials': trials,
                          **{name + '_ms': summary(values) for name, values in timings.items()}}), flush=True)


def check_directory_hold(root, sample):
    metadata, digest = sample

    def reject_rename():
        new = root.with_name('Synthetic rename target')
        assert not new.exists()
        try:
            root.rename(new)
        except PermissionError as error:
            assert error.winerror in {5, 32}
        else:
            new.rename(root)
            raise AssertionError('The pinned NTFS directory was renamed during archive access.')
        assert not new.exists()

    verify(read_pinned(root, CLAUDE, metadata['receipt'], on_open=reject_rename), metadata, SIZES[0], digest)
    # The same operation must be available after the reader exits.
    new = root.with_name('Synthetic rename target')
    root.rename(new)
    new.rename(root)
    print('Pinned directory rejects rename while open and releases on exit.', flush=True)


def check_segment_checks(root, sample):
    metadata, digest = sample
    oldest = bridge.delta_path(root, str(uuid.uuid5(NAMESPACE, '1')))
    alias = root / 'Synthetic link.json'
    os.link(oldest, alias)
    try:
        try:
            read_pinned(root, CLAUDE, metadata['receipt'])
        except ValueError:
            pass
        else:
            raise AssertionError('The pinned reader accepted a shared segment.')
    finally:
        alias.unlink()
    saved = oldest.read_bytes()
    assert saved.count(b'Fictional marker') == 1
    oldest.write_bytes(saved.replace(b'Fictional marker', b'Changed evidence'))
    try:
        try:
            read_pinned(root, CLAUDE, metadata['receipt'])
        except history.TransferError:
            pass
        else:
            raise AssertionError('The pinned reader accepted altered evidence.')
    finally:
        oldest.write_bytes(saved)
    verify(read_pinned(root, CLAUDE, metadata['receipt']), metadata, SIZES[0], digest)
    print('Pinned reader rejected a hard link and altered segment evidence.', flush=True)


def main(trials):
    assert sys.platform == 'win32' and 3 <= trials <= 9
    with tempfile.TemporaryDirectory(prefix='cx-return-chain-') as name:
        root = history.private_dir(Path(name).resolve(strict=True) / 'Synthetic receipt archive')
        counts = seed(root, SIZES[-1])
        check_directory_hold(root, counts[SIZES[0]])
        check_segment_checks(root, counts[SIZES[0]])
        compare(root, counts, trials)


if __name__ == '__main__':
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument('--trials', type=int, default=5)
    main(arguments.parse_args().trials)
