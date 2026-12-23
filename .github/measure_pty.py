"""Instrument only the synthetic PTY fixture inside a disposable archive."""
from pathlib import Path
import hashlib

path = Path("tests/test_pty_flow.py")
assert hashlib.sha256(path.read_bytes()).hexdigest() == "a921b643c870b37a8243745ac080963982e795dd30d7c7fee28ab64ad5de80af"
source = path.read_text()


def once(old, new):
    global source
    assert source.count(old) == 1
    source = source.replace(old, new)


once("import contextlib", '''import time
entered = time.perf_counter()
import contextlib''')
once("from codexp_cli import codexp as c", '''base_loaded = time.perf_counter()
from codexp_cli import codexp as c
package_loaded = time.perf_counter()''')
once("    base=Path(os.environ", '''    times = dict(child=entered, harness=base_loaded, package=package_loaded, imports=time.perf_counter())
    original_enter, original_draw = c.Progress.__enter__, c.Progress.draw
    def enter(self):
        times.setdefault("progress", time.perf_counter())
        return original_enter(self)
    def draw(self):
        times.setdefault("drawing", time.perf_counter())
        result = original_draw(self)
        times.setdefault("flushed", time.perf_counter())
        return result
    c.Progress.__enter__, c.Progress.draw = enter, draw
    base=Path(os.environ''')
once("        first=c.main()", '''        times["main"] = time.perf_counter()
        try:
            first=c.main()
        finally:
            (base/"times").write_text(json.dumps(times))''')
once("    os.close(slave)", '''    spawned=time.perf_counter()
    first_data=None
    os.close(slave)''')
once('                    if first is None and b"Transfer"', '''                    if first_data is None:
                        first_data = time.perf_counter()
                    if first is None and b"Transfer"''')
once("    return bytes(output),first,resized", '''    times = json.loads((root/"times").read_text())
    times.update(popen_return=spawned, pty_read=first_data)
    print("CUMULATIVE_MS", "cancel" if abort else "transfer",
          {k:round((v-started)*1000,2) for k,v in times.items()},
          "transfer_seen", round(first*1000,2), flush=True)
    return bytes(output),first,resized''')
once('    print(json.dumps({"transfer":fixture(False),"cancellation":fixture(True)}))', '''    failed = False
    for abort in ([True, False] if sys.argv[1]=="reverse" else [False, True]):
        try:
            fixture(abort)
        except AssertionError:
            failed = True
            print("Assertion failed in", "cancel" if abort else "transfer", flush=True)
    raise SystemExit(int(failed))''')
assert 'assert first is not None and first < 1.0, first' in source
compile(source, str(path), "exec")
path.write_text(source)
