#!/usr/bin/env python3
"""Validate the relative inline links used by the project documentation."""

from collections import Counter
import html
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
LINK = re.compile(r"\]\(\s*(<[^>]+>|[^\s)]+)")


def content(path):
    fence = None
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        marker = FENCE.match(line)
        if marker:
            marks = marker[1]
            if fence is None:
                fence = marks
            elif marks[0] == fence[0] and len(marks) >= len(fence):
                fence = None
        elif fence is None:
            yield number, line


def anchors(path):
    counts = Counter()
    for _, line in content(path):
        heading = HEADING.match(line)
        if heading:
            slug = re.sub(r"[^\w -]", "", html.unescape(heading[1]).lower()).replace(" ", "-")
            occurrence = counts[slug]
            counts[slug] += 1
            yield f"{slug}-{occurrence}" if occurrence else slug


def check():
    documents = sorted(set(ROOT.glob("*.md")) | set((ROOT / "docs").rglob("*.md"))
                       | set((ROOT / ".github").rglob("*.md")))
    headings = {doc: set(anchors(doc)) for doc in documents}
    errors, count = [], 0
    for document in documents:
        for line_number, line in content(document):
            for match in LINK.finditer(line):
                link = urlsplit(match[1].strip("<>"))
                if link.scheme or link.netloc:
                    continue
                count += 1
                path = (document.parent / unquote(link.path)).resolve() if link.path else document
                if not path.is_relative_to(ROOT) or not path.exists():
                    errors.append(f"{document.relative_to(ROOT)}:{line_number}: missing target {match[1]}")
                elif link.fragment and path.suffix == ".md":
                    if path not in headings:
                        headings[path] = set(anchors(path))
                    if unquote(link.fragment) not in headings[path]:
                        errors.append(f"{document.relative_to(ROOT)}:{line_number}: missing anchor {match[1]}")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"{count} relative links verified across {len(documents)} Markdown files")


if __name__ == "__main__":
    check()
