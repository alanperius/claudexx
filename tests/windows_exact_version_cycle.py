"""Adapt the pinned x64 fixture to start with the actual beta.6 release tree."""

from pathlib import Path


path = Path("tests/windows_native_preflight.py")
source = path.read_text(encoding="utf-8")
old = '''    plugin = catalog / "plugins" / "claudexx"
    state = archived_state(work)
    for previous, version, expected in ((BASELINE, CANDIDATE, CANDIDATE_CACHE_DIGEST),
                                        (CANDIDATE, BASELINE, baseline_digest)):
        set_fixture_version(plugin, previous, version)
        if assert_package(plugin, plugin) != expected:
            raise AssertionError("The versioned fixture differs from the qualified distribution.")
'''
new = '''    plugin = catalog / "plugins" / "claudexx"
    state = archived_state(work)
    current = ROOT / "plugins" / "claudexx"
    if assert_package(plugin, current) != baseline_digest:
        raise AssertionError("The active lifecycle catalog did not begin with the exact candidate.")
    previous = work / "previous Windows distribution"
    shutil.copytree(ROOT / "windows-previous-package" / "plugins" / "claudexx", previous)
    # The earlier Windows development snapshot also uses beta.6 metadata.
    # A disposable older label forces the cache switch without modifying its runtime.
    set_fixture_version(previous, CANDIDATE, BASELINE)
    progress("The rollback catalog uses a version-labelled previous Windows development snapshot.")
    for expected_package, version in ((previous, BASELINE), (current, CANDIDATE)):
        for member in package_files.PLUGIN:
            (plugin / member).write_bytes(package_files.read_member(expected_package, member))
        expected = assert_package(plugin, expected_package)
'''
if source.count(old) != 1:
    raise SystemExit("The pinned lifecycle fixture no longer matches the expected version-cycle code.")
path.write_text(source.replace(old, new), encoding="utf-8")
