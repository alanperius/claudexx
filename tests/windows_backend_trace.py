"""Trace exception locations in a verified launcher inside the Windows test fixture."""

from collections import deque
from pathlib import Path
import re
import runpy
import sys


MODULES = ("bridge", "codexp", "delivery", "history", "platform_paths", "retrieval", "runtime",
           "selection", "storage", "transport", "windows_files", "windows_peer")
ERRORS = ("TransferError", "OSError", "PermissionError", "FileNotFoundError", "TimeoutError",
          "ValueError", "IntegrityError", "OperationalError")
SITE_PREFIX = "FIXTURE_EXCEPTION_SITE "


def parse_sites(output):
    module_names = "|".join(MODULES)
    error_names = "|".join(ERRORS)
    pattern = re.compile(rf"{SITE_PREFIX}((?:{module_names}):[1-9][0-9]{{0,5}}:(?:{error_names}))")
    sites = []
    for line in output.decode("utf-8", errors="replace").splitlines():
        if match := pattern.fullmatch(line):
            sites.append(match[1])
    return sites


def run(launcher):
    package = launcher.resolve(strict=True).parent.parent / "codexp_cli"
    modules = {str(package / f"{module}.py"): module for module in MODULES}
    sites = deque(maxlen=12)

    def trace(frame, event, details):
        module = modules.get(frame.f_code.co_filename)
        if module is None:
            return None
        if event == "call":
            frame.f_trace_lines = False
        if event == "exception" and details[0].__name__ in ERRORS:
            error = details[1]
            if not any(previous is error for previous, _ in sites):
                sites.append((error, f"{module}:{frame.f_lineno}:{details[0].__name__}"))
        return trace

    sys.argv[:] = [str(launcher), "_mod-command"]
    sys.settrace(trace)
    try:
        runpy.run_path(str(launcher), run_name="__main__")
    finally:
        sys.settrace(None)
        for _, site in sites:
            print(SITE_PREFIX + site, file=sys.stderr)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
