"""Check literal PowerShell arguments and the packaged Python entry point."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from codexp_cli import platform_paths

ROOT = Path(__file__).resolve().parents[1]


class WindowsCommand(unittest.TestCase):
    def test_native_script_launcher_with_literal_windows_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary).resolve() / "Release's $binary résumé"
            shutil.copytree(ROOT / "plugins" / "claudexx", package, ignore=shutil.ignore_patterns("__pycache__"))
            launcher = platform_paths.launcher_command(package / "bin" / "codexp.py")
            line = platform_paths.shell_command(launcher + ["--version"])
            result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", line],
                                    check=True, stdout=subprocess.PIPE, timeout=10, encoding="utf-8")
            version = (package / "codexp_cli" / "VERSION").read_text(encoding="utf-8").strip()
            self.assertEqual(result.stdout.strip(), version)

    def test_codex_hook_command_does_not_interpret_plugin_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary).resolve() / "Release's $binary résumé"
            shutil.copytree(ROOT / "plugins" / "claudexx", package, ignore=shutil.ignore_patterns("__pycache__"))
            config = json.loads((package / "hooks" / "codex.json").read_text(encoding="utf-8"))
            command = config["hooks"]["UserPromptSubmit"][0]["hooks"][0]["commandWindows"]
            env = {**os.environ, "PLUGIN_ROOT": str(package)}
            env.pop("PATHEXT", None)
            self.assertTrue(command.startswith("python.exe "))
            event = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "$claudexx:to-claude"})
            commands = {"PowerShell": ["pwsh", "-NoProfile", "-NonInteractive", "-Command", command],
                        "cmd": f'cmd.exe /D /S /C "{command}"'}
            for shell, invocation in commands.items():
                with self.subTest(shell=shell):
                    result = subprocess.check_output(invocation, input=event, encoding="ascii", env=env, timeout=25)
                    verdict = json.loads(result)
                    self.assertIs(verdict["continue"], False)
                    self.assertIn("UUID", verdict["systemMessage"])

    def test_quoting_preserves_literals_and_keeps_model_input_out_of_shell(self):
        with tempfile.TemporaryDirectory() as temporary:
            probe = Path(temporary).resolve() / "argv.py"
            probe.write_text("import json,sys; print(json.dumps(sys.argv[1:]))\n", encoding="utf-8")
            args = ["C:\\work\\Foo Bar\\résumé's notes", "C:\\work\\Bobby’s folder", "$(Get-Location); #", ""]
            line = platform_paths.shell_command([sys.executable, "-I", "-B", str(probe), *args])
            actual = subprocess.check_output(["pwsh", "-NoProfile", "-NonInteractive", "-Command", line],
                                             text=True, timeout=10)
            self.assertEqual(json.loads(actual), args)
            with self.assertRaises(ValueError):
                platform_paths.shell_command([sys.executable, "line\nbreak"])


    def test_scoped_state_path_reaches_the_child_without_changing_the_shell(self):
        state = r"C:\work\résumé's $state"
        line = platform_paths.shell_command(
            [sys.executable, "-I", "-c", "import json,os; print(json.dumps(os.environ.get('CODEXP_HOME')))"],
            state_home=state,
        )
        script = f"$env:CODEXP_HOME = 'old'; {line}; if ($env:CODEXP_HOME -ne 'old') {{ exit 1 }}"
        result = subprocess.check_output(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                                         text=True, timeout=10)
        self.assertEqual(json.loads(result), state)

    def test_native_discovery_ignores_batch_shims_and_the_working_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            installed = base / "bin"
            installed.mkdir()
            (installed / "codex.cmd").touch()
            (base / "codex.exe").touch()
            path = os.pathsep.join(map(str, (Path('.'), base, installed)))
            with patch.dict(os.environ, {"PATH": path}), patch.object(Path, "cwd", return_value=base):
                self.assertIsNone(platform_paths.native_executable("codex"))
                executable = installed / "codex.exe"
                executable.touch()
                self.assertEqual(platform_paths.native_executable("codex"), str(executable))


if __name__ == "__main__":
    unittest.main()
