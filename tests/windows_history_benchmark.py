"""Hosted NTFS archive pagination and controlled interruption benchmark."""

import argparse
from contextlib import redirect_stdout
import ctypes
from ctypes import wintypes
import hashlib
import io
import json
from pathlib import Path
import os
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

from bench_memory import SID, append_fixture
from codexp_cli import codexp, history, windows_files


SIZES_MB = (100, 500, 1000)
REPEATS = 7
INTERRUPTED = 79


class BenchmarkError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise BenchmarkError(message)


def peak_working_set():
    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    memory = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
    memory.argtypes = (wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD)
    memory.restype = wintypes.BOOL
    require(memory(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb),
            "The fixture could not measure peak working set.")
    return counters.PeakWorkingSetSize


def pages(archive, include_search):
    values = {}
    with history.read_archive(archive) as db:
        visible = db.execute("SELECT count(*) FROM records WHERE lane != 'other'").fetchone()[0]
        require(visible > 100, "The fixture did not produce enough history.")
        cases = [("first_page", 0, False, []), ("deep_page", visible - 35, False, []),
                 ("deep_reverse", visible - 35, True, [])]
        if include_search:
            cases.append(("ranked_search", 0, False, ["deterministic verification", "Fictitious records"]))
        for name, skip, reverse, terms in cases:
            options = SimpleNamespace(text=terms, words=[], file=None, all_branches=False, prior_context=False,
                                      reverse=reverse, rank=bool(terms), start=1, to=None, id=None, limit=8,
                                      skip=skip, budget=6000, any_term=True, offset=None, around=2)
            with redirect_stdout(io.StringIO()) as output:
                before = time.perf_counter_ns()
                require(codexp.print_history(db, options) == 0, "The history command failed.")
                elapsed = time.perf_counter_ns() - before
            data = output.getvalue().encode("utf-8")
            require(data.startswith(b"["), "No evidence was returned for the requested page.")
            values[name] = {"ms": elapsed / 1e6, "output_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    print(json.dumps({"pages": values, "peak_working_set_bytes": peak_working_set()}), flush=True)


def interrupt(profile, source, archive):
    prior = history.archive_report(archive, SID)

    def stop_before_commit(db, report, progress, exists):
        require(exists and db.in_transaction and report["preserved"] > prior["preserved"],
                "The fixture did not reach persistence of the appended history.")
        # Execute the normal metadata update, then exit before committing it.
        db.execute("UPDATE metadata SET data=?", (json.dumps(report, ensure_ascii=False),))
        os._exit(INTERRUPTED)

    with history.locked(archive.parent), patch.object(history, "save_report", side_effect=stop_before_commit):
        history.ingest(source, archive, SID, profile)
    raise BenchmarkError("The controlled interruption did not execute.")


class Benchmark:
    def __init__(self, base, candidate):
        self.variants = {"baseline": base, "candidate": candidate}

    def invoke(self, variant, arguments, expected=0):
        project = self.variants[variant]
        names = {"PATH", "SYSTEMROOT", "WINDIR", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                 "TEMP", "TMP", "TMPDIR", "SYSTEMDRIVE", "COMSPEC"}
        env = {key: value for key, value in os.environ.items() if key.upper() in names}
        env["CLAUDEXX_BENCH_REPOSITORY"] = str(project)
        env["PYTHONPATH"] = os.pathsep.join(map(str, (project / "plugins/claudexx", project / "tests")))
        result = subprocess.run([sys.executable, "-B", __file__, *map(str, arguments)], env=env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=160)
        require(result.returncode == expected, f"The {variant} {arguments[0]} fixture failed with code {result.returncode}.")
        return json.loads(result.stdout) if expected == 0 else None

    def compare(self, archive, nominal_mb):
        data = {variant: [] for variant in self.variants}
        arguments = ("--pages", archive, str(nominal_mb))
        for index in range(-1, REPEATS):
            order = ("candidate", "baseline") if index % 2 else ("baseline", "candidate")
            for variant in order:
                points = self.invoke(variant, arguments)
                if index >= 0:
                    data[variant].append(points)
        for name in data["baseline"][0]["pages"]:
            measurements = [[item["pages"][name] for item in points] for points in data.values()]
            require(len({(p["sha256"], p["output_bytes"]) for group in measurements for p in group}) == 1,
                    "The variants rendered different evidence.")
            summary = {}
            for variant, group in zip(data, measurements):
                times = [point["ms"] for point in group]
                summary[variant] = {"median_ms": round(median(times), 3), "min_ms": round(min(times), 3),
                                    "max_ms": round(max(times), 3),
                                    "median_process_peak_bytes": median(item["peak_working_set_bytes"] for item in data[variant])}
            print(json.dumps({"nominal_mb": nominal_mb, "case": name, **summary}), flush=True)

    def recover(self, profile, source, archive, prior, count, leaf):
        expected = archive_fingerprint(archive)
        _, previous = append_fixture(source, source.stat().st_size + 12_000_000, count, leaf)
        mark = "Only the retried fixture may preserve this marker."
        message = {"type": "user", "uuid": "synthetic-recovery-tail", "sessionId": SID,
                   "parentUuid": previous, "message": {"role": "user", "content": mark}}
        with source.open("ab") as file:
            file.write(json.dumps(message).encode("ascii") + b"\n")
        self.invoke("candidate", ("--interrupt", profile, source, archive), expected=INTERRUPTED)
        journal = archive.with_name(archive.name + "-journal")
        require(journal.is_file() and journal.stat().st_size > 512, "The interrupted reader left no sizable journal.")
        print(json.dumps({"case": "interruption_reached", "journal_bytes": journal.stat().st_size}), flush=True)
        try:
            history.archive_report(archive, SID)
        except sqlite3.OperationalError as exc:
            require(getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_READONLY_ROLLBACK,
                    "The read-only archive failed for a reason other than pending rollback.")
        else:
            raise BenchmarkError("The fixture did not leave a hot journal requiring rollback.")
        print("The read-only archive reported a pending SQLite rollback.", flush=True)
        before = time.perf_counter_ns()
        try:
            with history.locked(archive.parent):
                reconciled = history.ingest(None, archive, SID)
        except ValueError as exc:
            known_checks = {
                "The Windows file belongs to a different user.": "owner",
                "Expected a private access list.": "missing DACL",
                "A private Windows file must grant only its owner access.": "access list",
                "Unexpected access rule on a private Windows file.": "access rule",
                "Unexpected Windows file type, reparse point, or hard link.": "file type or link",
            }
            check = known_checks.get(str(exc), "unclassified")
            raise BenchmarkError(f"Windows pending archive recovery rejected the fixture ({check}).") from None
        recovery_ms = (time.perf_counter_ns() - before) / 1e6
        require(reconciled == prior, "Rollback did not restore the old checkpoint.")
        require(archive_fingerprint(archive) == expected, "Rollback did not restore the verified history.")
        require(not journal.exists(), "SQLite left a journal after rollback.")
        with history.locked(archive.parent):
            replayed = history.ingest(source, archive, SID, profile)
        require(replayed["preserved"] > prior["preserved"] and replayed["checkpoint"] == source.stat().st_size,
                "Retry did not archive the appended history.")
        with history.read_archive(archive) as db:
            rows = db.execute("SELECT * FROM records WHERE message_id=?", (message["uuid"],)).fetchall()
            require(len(rows) == 1 and history.row_text(rows[0]) == mark, "Retry did not preserve the new marker once.")
        print(json.dumps({"case": "hot_journal_rollback", "source_bytes_before": prior["source_bytes"],
                          "undo_ms": round(recovery_ms, 3), "old_checkpoint_restored": True,
                          "records_before": prior["preserved"], "records_after_retry": replayed["preserved"]}), flush=True)

    def run(self, recovery_only):
        for nominal_mb in (SIZES_MB[-1:] if recovery_only else SIZES_MB):
            with tempfile.TemporaryDirectory(prefix="claudexx-ntfs-benchmark-") as temporary:
                root = Path(temporary).resolve()
                profile = history.private_dir(root / "synthetic profile")
                project = history.private_dir(history.private_dir(profile / "projects") / "fixture")
                directory = history.private_dir(root / "synthetic archive")
                source = project / f"{SID}.jsonl"
                archive = directory / "history.sqlite3"
                windows_files.new_private_file(source)
                count, leaf = append_fixture(source, nominal_mb * 1_000_000)
                before = time.perf_counter_ns()
                with history.locked(directory):
                    prior = history.ingest(source, archive, SID, profile)
                elapsed = (time.perf_counter_ns() - before) / 1e6
                print(json.dumps({"case": "initial_import", "nominal_mb": nominal_mb, "baseline_ms": round(elapsed, 3),
                                  "archive_bytes": archive.stat().st_size, "records": prior["preserved"]}), flush=True)
                if not recovery_only:
                    self.compare(archive, nominal_mb)
                if nominal_mb == SIZES_MB[-1]:
                    self.recover(profile, source, archive, prior, count, leaf)


def archive_fingerprint(archive):
    digest = hashlib.sha256()
    with history.read_archive(archive) as db:
        for seq, row_digest in db.execute("SELECT seq,digest FROM records ORDER BY seq"):
            digest.update(f"{seq}:{row_digest}\n".encode("ascii"))
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--pages", nargs=2)
    modes.add_argument("--interrupt", nargs=3, type=Path)
    modes.add_argument("--compare", nargs=2, type=Path, metavar=("BASE", "CANDIDATE"))
    parser.add_argument("--recovery-only", action="store_true")
    args = parser.parse_args()
    require(sys.platform == "win32", "The NTFS benchmark requires native Windows.")
    require(Path(history.__file__).resolve().parents[2] == Path(os.environ["CLAUDEXX_BENCH_REPOSITORY"]).resolve() / "plugins",
            "The benchmark imported an unexpected package tree.")
    if args.pages:
        archive, nominal_mb = args.pages
        pages(Path(archive), int(nominal_mb) == SIZES_MB[0])
    elif args.interrupt:
        interrupt(*args.interrupt)
    else:
        Benchmark(*args.compare).run(args.recovery_only)


if __name__ == "__main__":
    try:
        main()
    except BenchmarkError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
    except (OSError, sqlite3.Error, subprocess.TimeoutExpired, ValueError, history.TransferError) as exc:
        print(f"The disposable benchmark could not complete ({type(exc).__name__}).", file=sys.stderr)
        raise SystemExit(1) from None
