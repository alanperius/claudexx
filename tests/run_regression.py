#!/usr/bin/env python3
"""Run the POSIX regression suite and reject unexpected skips in CI."""

from pathlib import Path
import sys
import unittest

MACOS_ONLY = {
    # These explicitly exercise the native macOS pasteboard contract.
    "test_marketplace.MarketplaceTest.test_bare_plugin_command_copies_max_and_offers_return_without_an_alias",
    "test_marketplace.MarketplaceTest.test_command_is_visible_when_clipboard_readback_does_not_match",
}


def main():
    directory = Path(__file__).resolve().parent
    tests = unittest.defaultTestLoader.discover(str(directory))
    result = unittest.TextTestRunner().run(tests)
    expected_skips = MACOS_ONLY if sys.platform.startswith("linux") else set()
    actual_skips = {test.id() for test, _ in result.skipped}
    if actual_skips != expected_skips:
        print(f"Unexpected skips: {sorted(actual_skips - expected_skips)}", file=sys.stderr)
        print(f"Missing expected skips: {sorted(expected_skips - actual_skips)}", file=sys.stderr)
        return 1
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
