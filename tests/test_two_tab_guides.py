"""Catch the old Mac setup instructions. QA reviews the full first-use experience."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
GUIDES = (
    ("README.md", "## Quick start", "two tabs", "shell prompt"),
    ("README.pt-BR.md", "## Primeira transferência", "duas abas", "prompt do terminal"),
    ("docs/install.md", "### Two tabs on Apple Silicon", "two tabs", "shell prompt"),
)
MANUAL = re.compile(
    r"\bcodex\s+app-server\b|--listen\s+unix:|--remote\s+unix:|"
    r"\b(?:three|3) (?:terminal )?tabs\b|\bthird (?:terminal )?tab\b|"
    r"\b(?:three|3) (?:terminals|terminal windows)\b|\bthird terminal\b|"
    r"\b(?:três|3) (?:abas|terminais|janelas de terminal)\b|"
    r"\b(?:terceira aba|terceiro terminal|terceira janela de terminal)\b", re.I
)


def check_guide(document, heading, tabs, prompt):
    # Include the introductory installation steps, but keep the separate Windows
    # instructions and historical validation notes out of the Mac contract.
    before, found, following = document.partition(heading + "\n")
    if not found:
        raise ValueError(f"Missing first-use section {heading}")
    section = " ".join((heading + " " + re.split(r"(?m)^#{1,3} ", following, maxsplit=1)[0]).split())
    extra = re.findall(
        r"(?ms)^#{3,4} (?:macOS, Linux and WSL2 installation|Start the first transfer)\n(.*?)(?=^#{1,4} |\Z)",
        following,
    )
    if any(MANUAL.search(" ".join(block.split())) for block in (before, section, *extra)):
        raise ValueError("Review possible manual Mac startup or third-tab requirement")
    if tabs not in section.lower() or prompt not in section.lower():
        raise ValueError("Explain both tabs and where to paste the command")
    if not re.search(r"`/to-codex`.*`Clipboard: Copied`.*`codex resume <(?:CODEX_)?UUID>`", section):
        raise ValueError("Show the transfer, copy confirmation and short resume command in order")


class TwoTabGuides(unittest.TestCase):
    def test_first_use(self):
        for file, *spec in GUIDES:
            with self.subTest(file=file):
                check_guide((ROOT / file).read_text(encoding="utf-8"), *spec)

    def test_catches_regressions_even_when_the_short_command_remains(self):
        for file, heading, *terms in GUIDES:
            original = (ROOT / file).read_text(encoding="utf-8")
            for instruction in ("Run `codex app-server --listen unix://`.",
                                "Open a third terminal tab.", "Use uma terceira aba.",
                                "Open a third terminal.", "Abra um terceiro terminal.",
                                "Open three terminals.", "Abra três terminais.",
                                "Run `codex --remote unix:// resume <UUID>`."):
                with self.subTest(file=file, instruction=instruction):
                    altered = original.replace(heading + "\n", heading + "\n" + instruction + "\n", 1)
                    with self.assertRaisesRegex(ValueError, "manual Mac"):
                        check_guide(altered, heading, *terms)
