"""Plugin backend entry point for hosts that launch Python directly."""

import os
from pathlib import Path
import sys


launcher = Path(__file__).resolve()
if sys.platform != "win32":
    launcher = launcher.with_suffix("")
sys.path.insert(0, str(launcher.parent.parent))
os.environ["PATH"] = os.pathsep.join((str(launcher.parent), os.environ.get("PATH") or os.defpath))

from codexp_cli.codexp import entry

raise SystemExit(entry(plugin_launcher=launcher))
