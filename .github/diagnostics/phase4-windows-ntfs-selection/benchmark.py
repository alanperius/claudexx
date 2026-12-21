"""Measure genuine selection in fresh workers against one read-only synthetic SQLite archive per corpus."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import stat
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parent
PACKAGES = {
    'baseline': '18fe885ddfec28c526f084ab3a4bbbac7cdfd0f1c88b6e983dd0410bb0a95a59',
    'candidate': 'c7122d1d4d62362385846e55fa2938d058fd364aec9ace6243e8c45bb67294b7',
}
FREE_FLOOR = {"smoke": 2 * 1024**3, "large": 8 * 1024**3}
ARCHIVE_CEILING = 3 * 1024**3
SQLITE_SIDECARS = ('-journal', '-wal', '-shm')
VARIANTS = ('baseline', 'candidate')
CORPORA = ('repeat', 'mixed', 'unique')


def fixture_imports():
    sys.path.insert(0, str(ROOT))
    import fixture_corpus
    import windows_support
    for module in (fixture_corpus, windows_support):
        assert Path(module.__file__).resolve(strict=True) == ROOT / (module.__name__ + '.py')
    return fixture_corpus, windows_support


def installed_members(variant, *, install):
    archive = ROOT / (variant + '.zip')
    assert file_digest(archive) == PACKAGES[variant]
    dest = ROOT / variant
    with zipfile.ZipFile(archive) as package:
        members = package.infolist()
        assert len(members) == len({member.filename.lower() for member in members}) == 32
        assert package.testzip() is None
        if install:
            dest.mkdir()
        paths = set()
        for member in members:
            name = PurePosixPath(member.filename)
            assert not member.is_dir() and not name.is_absolute() and '..' not in name.parts
            assert ':' not in member.filename and chr(92) not in member.filename
            assert stat.S_ISREG(member.external_attr >> 16)
            path = dest.joinpath(*name.parts)
            paths.add(path)
            expected = package.read(member)
            if install:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open('xb') as stream:
                    stream.write(expected)
            assert path.resolve(strict=True) == path and path.read_bytes() == expected
        assert {path for path in dest.rglob('*') if not path.is_dir()} == paths
    return dest


def load_runtime(variant):
    root = installed_members(variant, install=False)
    sys.path.insert(0, str(root))
    from codexp_cli import history, selection
    for module in (history, selection):
        assert Path(module.__file__).resolve(strict=True) == root / 'codexp_cli' / (module.__name__.split('.')[-1] + '.py')
    return history, selection


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def file_digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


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


def worker(variant, archive, budget, after, *, current, support):
    history, selection = load_runtime(variant)
    metrics = Metrics()
    assert archive.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
    with history.read_archive(archive) as connection:
        observed = CountedQueries(connection)
        start = time.perf_counter_ns()
        selected = selection.choose(observed, budget, set(), after=after, fingerprints=(),
                                    render=history.format_row, body_text=history.row_text,
                                    metrics=metrics)
        elapsed_ns = time.perf_counter_ns() - start
        peak_rss_bytes = support.process_peak(current)
        assert peak_rss_bytes > 0
    body, ids, charged = selected
    return {'elapsed_ns': elapsed_ns, 'peak_rss_bytes': peak_rss_bytes,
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


def run_pair(history, byte_target, corpus, pairs, floor):
    from fixture_corpus import SID
    if shutil.disk_usage(ROOT).free < floor:
        raise ValueError('insufficient-disk')
    assert not list((ROOT / 'temp').iterdir())
    reports = []
    with tempfile.TemporaryDirectory(prefix='synthetic-rank-', dir=ROOT / 'temp') as path:
        directory = Path(path)
        profile = history.private_dir(directory / 'profile')
        projects = history.private_dir(profile / 'projects')
        project = history.private_dir(projects / '-synthetic')
        source = project / f'{SID}.jsonl'
        archive = history.private_dir(directory / 'database') / 'archive.sqlite3'
        generate(source, byte_target, corpus)
        source_bytes = source.stat().st_size
        assert byte_target <= source_bytes < byte_target + 3_000_000
        ingested = history.ingest(source, archive, SID, profile)
        assert 0 < archive.stat().st_size <= ARCHIVE_CEILING
        with history.win.private_file(archive) as before_id:
            before = archive.stat()
            archive_digest = file_digest(archive)
        assert not any(archive.with_name(archive.name + suffix).exists() for suffix in SQLITE_SIDECARS)
        archive.chmod(stat.S_IREAD)
        rows = ingested['preserved']
        cases = (('initial', 100_000, 0), ('incremental', 8_000, max(0, rows - 250)))
        try:
            for case, budget, after in cases:
                samples = {variant: [] for variant in VARIANTS}
                orders = []
                for pair in range(pairs):
                    order = VARIANTS if pair % 2 == 0 else VARIANTS[::-1]
                    orders.append(order)
                    for variant in order:
                        command = [sys.executable, '-IB', __file__, '--worker', variant,
                                   str(archive), str(budget), str(after)]
                        completed = subprocess.run(command, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                                                   timeout=60, check=True, close_fds=True)
                        assert not completed.stderr and len(completed.stdout) < 8192
                        raw = completed.stdout
                        samples[variant].append(json.loads(raw))
                def semantics(sample):
                    return {key: value for key, value in sample.items() if key not in {'elapsed_ns', 'peak_rss_bytes'}}
                expected = semantics(samples[VARIANTS[0]][0])
                assert all(semantics(row) == expected for batch in samples.values() for row in batch), (corpus, case)
                assert expected['rows_selected'] > 0 and expected['charged_bytes'] <= budget, (corpus, case)
                reports.append({'corpus': corpus, 'case': case, 'nominal_bytes': byte_target,
                                  'source_bytes': source_bytes, 'archive_bytes': before.st_size, 'archive_rows': rows,
                                  'archive_digest': archive_digest, 'budget': budget, 'after': after, 'orders': orders,
                                  'semantic_parity': True, 'semantics': expected, 'samples': samples,
                                  'summary': {variant: {field: stats(batch, field) for field in ('elapsed_ns', 'peak_rss_bytes')}
                                              for variant, batch in samples.items()}})
            with history.win.private_file(archive) as final_id:
                final = archive.stat()
                assert final_id == before_id
                assert (final.st_size, final.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
                assert file_digest(archive) == archive_digest
            assert final.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
            assert not any(archive.with_name(archive.name + suffix).exists() for suffix in SQLITE_SIDECARS)
        finally:
            archive.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert not list((ROOT / 'temp').iterdir())
    for report in reports:
        print(json.dumps(report, sort_keys=True), flush=True)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--worker', nargs=4)
    mode.add_argument('--stage', choices=('smoke', 'large'))
    args = parser.parse_args()
    _, support = fixture_imports()
    current = support.native_machine()
    if args.worker:
        variant, archive, budget, after = args.worker
        assert variant in VARIANTS
        archive = Path(archive).resolve(strict=True)
        assert archive.is_relative_to(ROOT / 'temp') and archive.name == 'archive.sqlite3'
        print(json.dumps(worker(variant, archive, int(budget), int(after), current=current, support=support)))
        return
    floor = FREE_FLOOR[args.stage]
    available = shutil.disk_usage(ROOT).free
    print(json.dumps({"preflight": "ntfs-amd64-hosted", "stage": args.stage, "package_members_each": 32,
                      "free_bytes": available, "required_free_bytes": floor}), flush=True)
    if available < floor:
        raise ValueError("insufficient-disk")
    smoke_verified = ROOT / 'smoke-passed'
    if args.stage == 'large':
        assert smoke_verified.read_text() == 'complete\n'
    for variant in VARIANTS:
        installed_members(variant, install=args.stage == 'smoke')
    history, _ = load_runtime('baseline')
    target, pairs = (1_000_000, 1) if args.stage == 'smoke' else (1_000_000_000, 4)
    for corpus in CORPORA:
        run_pair(history, target, corpus, pairs, floor)
    if args.stage == 'smoke':
        with smoke_verified.open('x') as witness:
            witness.write('complete\n')
    print(json.dumps({'complete': args.stage, 'scratch_empty': True, 'children_reaped': True}), flush=True)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, AssertionError, RuntimeError, subprocess.SubprocessError) as error:
        label = "insufficient-disk" if str(error) == "insufficient-disk" else type(error).__name__
        print(json.dumps({'failure': label, 'errno': getattr(error, 'errno', None)}), flush=True)
        sys.exit(1)
