"""Measure genuine selection in fresh workers against one read-only synthetic SQLite archive per corpus."""

import argparse
import errno
import hashlib
import json
from pathlib import Path
import os
import platform
import resource
import shutil
import socket
import stat
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
SCRATCH = Path('/scratch')
FREE_FLOOR = 6 * 1024**3
FILE_LIMIT = 2 * 1024**3
SIDECARS = ('-journal', '-wal', '-shm')
MEASUREMENTS = ('elapsed_ns', 'vmhwm_before_bytes', 'vmhwm_after_bytes', 'ru_maxrss_bytes')
VARIANTS = ('baseline', 'candidate')
CORPORA = ('repeat', 'mixed', 'unique')


def load_runtime(variant):
    root = Path('/') / variant
    sys.path.insert(0, str(root / 'plugins/claudexx'))
    from codexp_cli import history, selection
    for module in (history, selection):
        assert Path(module.__file__).resolve() == root / 'plugins/claudexx/codexp_cli' / (module.__name__.split('.')[-1] + '.py')
    return history, selection


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def file_digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


class CountedQueries:
    def __init__(self, connection):
        self.connection = connection
        self.body_selects = 0

    def execute(self, query, parameters):
        if query == 'SELECT * FROM records WHERE seq=?':
            self.body_selects += 1
        return self.connection.execute(query, parameters)


class Metrics:
    def __init__(self):
        self.counts = {}

    def add_time(self, name, nanoseconds):
        pass


def parse_vmhwm(status):
    readings = [line.partition(':')[2].split() for line in status.splitlines() if line.startswith('VmHWM:')]
    assert len(readings) == 1 and len(readings[0]) == 2, 'Expected one VmHWM field'
    count, unit = readings[0]
    assert unit == 'kB' and count.isascii() and count.isdecimal() and int(count) > 0
    return int(count) * 1024


def memory_snapshot():
    return {'vmhwm_bytes': parse_vmhwm(Path('/proc/self/status').read_text()),
            'ru_maxrss_bytes': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024}


def run_worker(arguments):
    command = [sys.executable, '-IB', __file__, *arguments]
    result = subprocess.run(command, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=60, check=True, close_fds=True)
    assert not result.stderr and 0 < len(result.stdout) < 8192
    return json.loads(result.stdout)


def memory_control():
    verify_network()
    low, high = 'ordinary', 'touched'
    padding = 48 * 1024**2
    results = {}
    for label, size in ((low, 0), (high, padding)):
        pages = bytearray(size)
        for index in range(0, size, resource.getpagesize()):
            pages[index] = 1
        results[label] = {'parent': memory_snapshot(), 'child': run_worker(['--memory-control-child'])}
        del pages
    variation = {role: {field: results[high][role][field] - results[low][role][field]
                        for field in ('vmhwm_bytes', 'ru_maxrss_bytes')} for role in ('parent', 'child')}
    distinguished = (variation['parent']['vmhwm_bytes'] >= padding // 2
                     and variation['child']['ru_maxrss_bytes'] >= padding // 2
                     and abs(variation['child']['vmhwm_bytes']) <= padding // 4)
    return {'memory_control': 'prior-peak-observed' if distinguished else 'inconclusive',
            'padding_bytes': padding, 'samples': results}


def worker(variant, archive, budget, after):
    history, selection = load_runtime(variant)
    metrics = Metrics()
    with history.read_archive(archive) as connection:
        observed = CountedQueries(connection)
        memory_before = memory_snapshot()
        start = time.perf_counter_ns()
        selected = selection.choose(observed, budget, set(), after=after, fingerprints=(),
                                    render=history.format_row, body_text=history.row_text,
                                    metrics=metrics)
        elapsed_ns = time.perf_counter_ns() - start
        memory_after = memory_snapshot()
    body, ids, charged = selected
    return {'elapsed_ns': elapsed_ns, 'vmhwm_before_bytes': memory_before['vmhwm_bytes'],
            'vmhwm_after_bytes': memory_after['vmhwm_bytes'], 'ru_maxrss_bytes': memory_after['ru_maxrss_bytes'],
            'output_digest': digest(selected), 'ordered_ids_digest': digest(ids),
            'rows_selected': len(ids), 'body_bytes': len(body.encode()), 'charged_bytes': charged,
            'body_selects': observed.body_selects, 'metrics': metrics.counts}


def stats(samples, field):
    values = [sample[field] for sample in samples]
    return {'median': statistics.median(values), 'min': min(values), 'max': max(values)}


def generate(source, byte_target, corpus):
    from fixture_corpus import append_fixture, append_diverse
    if corpus == 'repeat':
        append_fixture(source, byte_target)
    elif corpus == 'unique':
        append_diverse(source, byte_target)
    else:
        count, tail = append_diverse(source, byte_target // 2)
        append_fixture(source, byte_target, count, tail)


def run_pair(history, byte_target, corpus, pairs):
    from fixture_corpus import SID
    assert shutil.disk_usage(SCRATCH).free >= FREE_FLOOR, 'scratch capacity'
    assert not list((SCRATCH / 'temp').iterdir())
    reports = []
    with tempfile.TemporaryDirectory(prefix='synthetic-rank-', dir=SCRATCH / 'temp') as path:
        directory = Path(path)
        profile = directory / 'profile'
        project = profile / 'projects' / '-synthetic'
        project.mkdir(parents=True)
        source = project / f'{SID}.jsonl'
        archive = directory / 'archive.sqlite3'
        generate(source, byte_target, corpus)
        source_bytes = source.stat().st_size
        assert byte_target <= source_bytes < byte_target + 3_000_000
        ingested = history.ingest(source, archive, SID, profile)
        archive.chmod(0o400)
        before = archive_facts(archive)
        archive_digest = file_digest(archive)
        assert 0 < before[2] <= FILE_LIMIT and before[4] == 0o400
        require_no_sidecars(archive)
        rows = ingested['preserved']
        cases = (('initial', 100_000, 0), ('incremental', 8_000, max(0, rows - 250)))
        for case, budget, after in cases:
            samples = {variant: [] for variant in VARIANTS}
            orders = []
            for pair in range(pairs):
                order = VARIANTS if pair % 2 == 0 else VARIANTS[::-1]
                orders.append(order)
                for variant in order:
                    samples[variant].append(run_worker(['--worker', variant, str(archive), str(budget), str(after)]))
            def semantics(sample):
                return {key: value for key, value in sample.items() if key not in MEASUREMENTS}
            expected = semantics(samples[VARIANTS[0]][0])
            assert all(semantics(row) == expected for batch in samples.values() for row in batch), (corpus, case)
            assert expected['rows_selected'] > 0 and expected['charged_bytes'] <= budget, (corpus, case)
            reports.append({'corpus': corpus, 'case': case, 'nominal_bytes': byte_target,
                              'source_bytes': source_bytes, 'archive_bytes': before[2], 'archive_rows': rows,
                              'archive_digest': archive_digest, 'budget': budget, 'after': after, 'orders': orders,
                              'semantic_parity': True, 'semantics': expected, 'samples': samples,
                              'summary': {variant: {field: stats(batch, field) for field in MEASUREMENTS}
                                          for variant, batch in samples.items()}})
        assert archive_facts(archive) == before
        assert file_digest(archive) == archive_digest
        require_no_sidecars(archive)
    assert not list((SCRATCH / 'temp').iterdir())
    for report in reports:
        print(json.dumps(report, sort_keys=True), flush=True)


def archive_facts(archive):
    info = archive.lstat()
    assert stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, stat.S_IMODE(info.st_mode)


def require_no_sidecars(archive):
    assert not any(os.path.lexists(archive.with_name(archive.name + suffix)) for suffix in SIDECARS)


def require_fixture_environment():
    assert sys.platform == 'linux' and platform.machine() == 'aarch64'
    assert sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.optimize == 0
    assert os.geteuid() != 0 and os.getegid() != 0 and set(os.getgroups()) <= {os.getegid()}
    status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
    assert status['NoNewPrivs'].strip() == '1' and int(status['CapEff'], 16) == 0
    assert set(name for _, name in socket.if_nameindex()) == {'lo'}
    assert Path.home() == SCRATCH / 'home'
    assert all(os.statvfs(path).f_flag & os.ST_RDONLY for path in ('/', '/baseline', '/candidate', ROOT))
    assert not os.statvfs(SCRATCH).f_flag & os.ST_RDONLY


def verify_network():
    with socket.socket() as connection:
        connection.settimeout(1)
        try:
            connection.connect(('192.0.2.1', 9))
        except OSError as error:
            assert error.errno in {errno.ENETUNREACH, errno.EHOSTUNREACH}
        else:
            raise AssertionError('external route')


def main():
    require_fixture_environment()
    sys.path.insert(0, str(ROOT))
    import fixture_corpus
    assert Path(fixture_corpus.__file__).resolve(strict=True) == ROOT / 'fixture_corpus.py'
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--worker', nargs=4)
    mode.add_argument('--stage', choices=('smoke', 'large'))
    mode.add_argument('--memory-control', action='store_true')
    mode.add_argument('--memory-control-child', action='store_true')
    args = parser.parse_args()
    if args.memory_control:
        print(json.dumps(memory_control(), sort_keys=True))
        return
    if args.memory_control_child:
        print(json.dumps(memory_snapshot(), sort_keys=True))
        return
    if args.worker:
        variant, archive, budget, after = args.worker
        assert variant in VARIANTS
        archive = Path(archive).resolve(strict=True)
        assert archive.is_relative_to(SCRATCH / 'temp') and archive_facts(archive)[4] == 0o400
        print(json.dumps(worker(variant, archive, int(budget), int(after))))
        return
    verify_network()
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT, FILE_LIMIT))
    history, _ = load_runtime('baseline')
    print(json.dumps({'preflight': 'aarch64-offline-nonroot', 'stage': args.stage}), flush=True)
    target, pairs = (1_000_000, 1) if args.stage == 'smoke' else (1_000_000_000, 4)
    for corpus in CORPORA:
        run_pair(history, target, corpus, pairs)
    print(json.dumps({'complete': args.stage, 'scratch_empty': True, 'children_reaped': True}), flush=True)


if __name__ == '__main__':
    try:
        main()
    except (AssertionError, ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({'failure': type(error).__name__, 'errno': getattr(error, 'errno', None)}), flush=True)
        sys.exit(1)
