"""Measure the production archive with generated data in disposable SQLite files."""

import argparse
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

from bench_memory import SID, append_fixture
from codexp_cli import codexp, history
from codexp_cli.progress import Progress, peak_rss


def measured(operation):
    progress = Progress("max", quiet=True, stream=io.StringIO())
    clock = time.perf_counter()
    cpu = time.process_time()
    result = operation(progress)
    return result, {
        "wall_s": round(time.perf_counter() - clock, 4),
        "cpu_s": round(time.process_time() - cpu, 4),
        "stages_ms": {name: round(ns / 1e6, 2) for name, ns in progress.timers.items()},
        "parsed_bytes": progress.counts["scanned_bytes"],
        "verified_bytes": progress.counts["verified_bytes"],
    }


def run(size):
    with tempfile.TemporaryDirectory(prefix="codexp-sqlite-benchmark-") as directory:
        root = Path(directory).resolve()
        profile = root / "synthetic-profile"
        project = profile / "projects" / "-synthetic"
        project.mkdir(parents=True)
        source = project / f"{SID}.jsonl"
        archive = root / "disposable.sqlite3"
        source_root = source.parent
        assert source_root.is_relative_to(root) and not archive.exists()
        count, tail = append_fixture(source, size * 1_000_000)
        input_bytes = source.stat().st_size

        def import_transcript(progress):
            return history.ingest(source, archive, SID, profile, progress=progress)

        first, full = measured(import_transcript)
        initial_archive_bytes = archive.stat().st_size

        def select(progress):
            with history.read_archive(archive) as db:
                return codexp.sample(db, 100_000, set(), progress=progress)

        (_, excerpts, _), selection = measured(select)
        options = SimpleNamespace(text=["deterministic verification", "Fictitious records"], words=[],
                                  all_branches=False, prior_context=False, reverse=False, rank=True,
                                  start=1, to=None, id=None, limit=8, skip=0, budget=6000,
                                  file=None, any_term=True, offset=None, around=2)

        def query(_):
            with history.read_archive(archive) as db, contextlib.redirect_stdout(io.StringIO()):
                return codexp.print_history(db, options)

        _, query_stats = measured(query)
        repeated, reuse = measured(import_transcript)
        assert repeated == first and reuse["parsed_bytes"] == 0
        append_fixture(source, input_bytes + 4_000_000, count, tail)
        newest, incremental = measured(import_transcript)
        assert newest["preserved"] > first["preserved"]
        return {"nominal_mb": size, "input_bytes": input_bytes, "preserved": first["preserved"],
                "updated_preserved": newest["preserved"],
                "archive_bytes": initial_archive_bytes, "updated_archive_bytes": archive.stat().st_size,
                "peak_rss_bytes": peak_rss(), "initial": full, "reopen": reuse, "incremental": incremental,
                "selection": selection, "query": query_stats, "excerpts": len(excerpts)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sizes", type=int, nargs="+")
    parser.add_argument("--single", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.single:
        print(json.dumps(run(args.sizes[0])))
    else:
        for size in args.sizes:
            subprocess.run([sys.executable, "-B", __file__, "--single", str(size)], check=True)
