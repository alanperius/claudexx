#!/usr/bin/env python3
"""Opt-in installer and uninstaller for an isolated Claude Code profile."""

import argparse
import copy
import hashlib
import io
import json
from pathlib import Path
import os
import shlex
import sys
import zipfile
import uuid

SOURCE = Path(__file__).resolve().parent / "plugins" / "claudexx"
sys.path.insert(0, str(SOURCE))

from codexp_cli import bridge, history, package_files, platform_paths
EVENT = "UserPromptExpansion"
RETURN_EVENT = "UserPromptSubmit"
RETURN_CONFIRMATION = "Stop"


def unique_pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate JSON keys in settings.")
        result[key] = value
    return result


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique_pairs)


def atomic_bytes(path, data, *, new=False, mode=0o600):
    from tempfile import mkstemp

    descriptor, temporary = mkstemp(dir=path.parent, prefix=".codexp-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if new:
            os.link(temporary, path, follow_symlinks=False)
        else:
            os.replace(temporary, path)
        history.sync_dir(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def plain_file(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Unexpected file type or link at an installation destination.")
    if path.stat().st_uid != platform_paths.user_id():
        raise ValueError("An installation destination has another owner.")
    return path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def bundle():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        entry = "from codexp_cli.codexp import entry\nraise SystemExit(entry())\n"
        archive.writestr(zipfile.ZipInfo("__main__.py"), entry, compress_type=zipfile.ZIP_DEFLATED)
        for relative in package_files.BACKEND:
            archive.writestr(zipfile.ZipInfo(relative.as_posix()), package_files.read_member(SOURCE, relative),
                             compress_type=zipfile.ZIP_DEFLATED)
    return stream.getvalue()


def entries(settings, event_name=EVENT):
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("Unexpected hooks setting.")
    event = hooks.setdefault(event_name, [])
    if not isinstance(event, list):
        raise ValueError(f"Unexpected {event_name} setting.")
    return event


def formatted(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def installation(args):
    profile = history.require_profile(args.profile_dir)
    history.profile_projects(profile)
    if os.environ.get("CODEXP_HOME"):
        raise ValueError("Unset CODEXP_HOME before using this installer.")
    base = platform_paths.private_state()
    dest = platform_paths.authorized_path(args.bin_dir)
    workspace = platform_paths.authorized_path(args.workspace, home_allowed=True)
    if not workspace.is_dir():
        raise ValueError("Workspace directory does not exist.")
    if any(base.is_relative_to(path) or path.is_relative_to(base) for path in (profile, dest)):
        raise ValueError("Profile, bin and codexp state paths must be separate.")
    if dest.is_relative_to(profile):
        raise ValueError("Launcher must be outside the Claude profile.")
    paths = dict(launcher=dest / "codexp", package=base / "codexp.pyz",
                 skill=profile / "skills" / "to-codex" / "SKILL.md",
                 config=base / "config.json")
    for path in paths.values():
        platform_paths.authorized_path(path.parent)
    return profile, base, workspace, paths


def install(args):
    profile, base, workspace, paths = installation(args)
    settings = profile / "settings.json"
    manifest = base / "installation.json"
    if manifest.exists() or manifest.is_symlink():
        previous = decode(history.private(manifest).read_bytes())
        if (previous["profile"] == str(profile) and previous["workspace"] == str(workspace)
                and previous["paths"] == {key: str(path) for key, path in paths.items()}
                and previous["hashes"]["package"] == digest(bundle())
                and bool(previous.get("return_hook")) == args.with_return
                and previous.get("claude_command") == args.claude_command
                and all(digest(plain_file(path).read_bytes()) == previous["hashes"][key]
                        for key, path in paths.items())
                and all(value in entries(decode(plain_file(settings).read_bytes()), name)
                        for name, value in managed_hooks(previous))):
            print("This version is already installed.")
            return
        raise ValueError("A different installation exists. Review it before replacing anything.")
    if any(path.exists() or path.is_symlink() for path in paths.values()):
        raise ValueError("An installation file already exists. It was preserved.")
    if not platform_paths.authorized_path(settings.parent).is_dir():
        raise ValueError("Claude profile does not exist.")
    raw = plain_file(settings).read_bytes() if settings.exists() or settings.is_symlink() else None
    original = decode(raw) if raw is not None else {}
    if not isinstance(original, dict):
        raise ValueError("Unexpected settings document.")
    configured = copy.deepcopy(original)
    event = entries(configured)
    if any(isinstance(item, dict) and item.get("matcher") == "to-codex" for item in event):
        raise ValueError("An existing /to-codex hook was preserved.")
    executable = shlex.join([sys.executable, "-I", "-B", str(paths["package"])])
    hook = {"matcher": "to-codex", "hooks": [{
        "type": "command",
        "command": executable + " _hook --profile-dir " + shlex.quote(str(profile)),
        "timeout": 8, "onFailure": "block",
    }]}
    event.append(hook)
    return_hook = None
    stop_hook = None
    if args.with_return:
        return_hook = {"hooks": [{"type": "command",
                                 "command": executable + " _return-hook --profile-dir " + shlex.quote(str(profile)),
                                 "timeout": 5}]}
        receive = entries(configured, RETURN_EVENT)
        if return_hook in receive:
            raise ValueError("The exact return hook already exists and was preserved.")
        receive.append(return_hook)
        stop_hook = {"hooks": [{"type": "command",
                               "command": executable + " _return-stop --profile-dir " + shlex.quote(str(profile)),
                               "timeout": 5}]}
        stops = entries(configured, RETURN_CONFIRMATION)
        if stop_hook in stops:
            raise ValueError("The exact confirmation hook already exists and was preserved.")
        stops.append(stop_hook)
    new = formatted(configured)
    for path in paths.values():
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    history.private(base, directory=True)
    if args.claude_command:
        bridge.validate_command(args.claude_command)
    content = {
        "launcher": f'#!/bin/sh\nexec {executable} "$@"\n'.encode(),
        "package": bundle(), "skill": (SOURCE / "skills" / "to-codex" / "SKILL.md").read_bytes(),
        "config": formatted({"profile": str(profile), "workspace": str(workspace),
                             "claude_command": args.claude_command}),
    }
    settings_mode = plain_file(settings).stat().st_mode & 0o777 if raw is not None else 0o600
    original_hooks = original.get("hooks", {})
    original_events = [name for name, value in ((EVENT, hook), (RETURN_EVENT, return_hook),
                                                (RETURN_CONFIRMATION, stop_hook))
                       if value is not None and name in original_hooks]
    created = []
    attempted_settings = False
    try:
        for key, path in paths.items():
            atomic_bytes(path, content[key], new=True, mode=0o700 if key == "launcher" else 0o600)
            created.append(path)
        if raw is not None and plain_file(settings).read_bytes() != raw:
            raise ValueError("Claude settings changed during installation.")
        attempted_settings = True
        atomic_bytes(settings, new, new=raw is None, mode=settings_mode)
        receipt = {"profile": str(profile), "workspace": str(workspace),
                   "paths": {key: str(path) for key, path in paths.items()}, "hook": hook,
                   "return_hook": return_hook, "stop_hook": stop_hook, "claude_command": args.claude_command, "hashes": {key: digest(value) for key, value in content.items()},
                   "settings": digest(new), "before": digest(raw) if raw is not None else None,
                   "settings_undo": {"had_settings": raw is not None, "had_hooks": "hooks" in original,
                                     "existing_events": original_events}}
        atomic_bytes(manifest, formatted(receipt), new=True)
    except BaseException:
        if attempted_settings and settings.is_file() and not settings.is_symlink() and settings.read_bytes() == new:
            if raw is None:
                settings.unlink()
            else:
                atomic_bytes(settings, raw, mode=settings_mode)
        if not manifest.exists():
            for path in reversed(created):
                path.unlink()
        raise
    print("Installed codexp and the local /to-codex hook.")


def managed_hooks(receipt):
    yield EVENT, receipt["hook"]
    if receipt.get("return_hook"):
        yield RETURN_EVENT, receipt["return_hook"]
    if receipt.get("stop_hook"):
        yield RETURN_CONFIRMATION, receipt["stop_hook"]


def uninstall(args):
    profile, base, _, paths = installation(args)
    manifest = history.private(base / "installation.json")
    receipt = decode(manifest.read_bytes())
    if receipt["profile"] != str(profile) or receipt["paths"] != {key: str(path) for key, path in paths.items()}:
        raise ValueError("Installation identity does not match.")
    for key, path in paths.items():
        if digest(plain_file(path).read_bytes()) != receipt["hashes"][key]:
            raise ValueError("A managed file changed. Resolve it before uninstalling.")
    settings = plain_file(profile / "settings.json")
    original = settings.read_bytes()
    mode = settings.stat().st_mode & 0o777
    undo = receipt.get("settings_undo")
    text = None
    if undo is not None:
        edited = decode(original)
        hooks = edited.get("hooks")
        if not isinstance(hooks, dict):
            raise ValueError("Managed hooks are missing.")
        for name, hook in managed_hooks(receipt):
            event = hooks.get(name)
            if not isinstance(event, list) or event.count(hook) != 1:
                raise ValueError("An installed hook changed. Resolve it before uninstalling.")
            event.remove(hook)
            if not event and name not in undo["existing_events"]:
                del hooks[name]
        if not hooks and not undo["had_hooks"]:
            del edited["hooks"]
        if edited or undo["had_settings"]:
            text = formatted(edited)
    elif digest(original) == receipt["settings"]:
        if receipt["before"]:
            identity = receipt.get("settings_backup")
            backup = backup_root(base, identity) / "settings.json" if identity else base / "settings.before-install"
            text = history.private(backup).read_bytes()
            if digest(text) != receipt["before"]:
                raise ValueError("Backup verification failed.")
    else:
        edited = decode(original)
        for name, hook in managed_hooks(receipt):
            event = entries(edited, name)
            if event.count(hook) != 1:
                raise ValueError("An installed hook changed. Resolve it before uninstalling.")
            event.remove(hook)
        text = formatted(edited)
    if plain_file(settings).read_bytes() != original:
        raise ValueError("Claude settings changed during uninstall.")
    if text is None:
        settings.unlink()
    else:
        atomic_bytes(settings, text, mode=mode)
    for path in paths.values():
        path.unlink()
    manifest.unlink()
    print("Uninstalled codexp. Private history and any existing backups remain.")


UPDATABLE = ("package", "skill")


def backup_root(base, identity, *, create=False):
    key = history.session_id(identity)
    if create:
        return history.private_dir(history.private_dir(base / "backups") / key)
    parent = history.private(base / "backups", directory=True)
    return history.private(parent / key, directory=True)


def verified_backup(path, content):
    atomic_bytes(path, content, new=True)
    if history.private(path).read_bytes() != content:
        raise ValueError("Backup verification failed.")


def manifest_at(base, profile, paths):
    manifest = history.private(base / "installation.json")
    raw = manifest.read_bytes()
    receipt = decode(raw)
    if receipt["profile"] != str(profile) or receipt["paths"] != {key: str(path) for key, path in paths.items()}:
        raise ValueError("Installation identity does not match.")
    if not set(paths).issubset(receipt["hashes"]):
        raise ValueError("The installation receipt is missing a managed file.")
    return manifest, raw, receipt


def installed_content(profile, paths, receipt):
    for name, path in paths.items():
        if digest(plain_file(path).read_bytes()) != receipt["hashes"][name]:
            raise ValueError("A managed file changed. Resolve it before updating.")
    settings = decode(plain_file(profile / "settings.json").read_bytes())
    if any(entries(settings, name).count(hook) != 1 for name, hook in managed_hooks(receipt)):
        raise ValueError("An installed hook changed. Resolve it before updating.")


def restore_release(base, paths, manifest, current_raw, record):
    backup = backup_root(base, record["backup"])
    old_raw = history.private(backup / "installation.json").read_bytes()
    if digest(old_raw) != record["before_manifest"] or digest(current_raw) not in {
            record["before_manifest"], record["after_manifest"]}:
        raise ValueError("The installed release changed. Its rollback files were preserved.")
    previous = decode(old_raw)
    for name in UPDATABLE:
        content = history.private(backup / name).read_bytes()
        old_hash = previous["hashes"][name]
        if digest(content) != old_hash or digest(plain_file(paths[name]).read_bytes()) not in {
                old_hash, record["after_hashes"][name]}:
            raise ValueError("A managed file changed. Its rollback files were preserved.")
    for name in UPDATABLE:
        atomic_bytes(paths[name], history.private(backup / name).read_bytes())
    atomic_bytes(manifest, old_raw)


def update(args):
    profile, base, _, paths = installation(args)
    manifest, raw, receipt = manifest_at(base, profile, paths)
    installed_content(profile, paths, receipt)
    content = {"package": bundle(), "skill": (SOURCE / "skills" / "to-codex" / "SKILL.md").read_bytes()}
    hashes = {name: digest(value) for name, value in content.items()}
    if all(receipt["hashes"][name] == value for name, value in hashes.items()):
        print("The package is already current.")
        return
    identity = str(uuid.uuid4())
    backup = backup_root(base, identity, create=True)
    verified_backup(backup / "installation.json", raw)
    for name in UPDATABLE:
        verified_backup(backup / name, plain_file(paths[name]).read_bytes())
    previous = {"backup": identity, "before_manifest": digest(raw), "after_hashes": hashes}
    receipt["hashes"].update(hashes)
    receipt["previous_release"] = previous
    new_raw = formatted(receipt)
    journal = base / "update.pending.json"
    plan = {**previous, "after_manifest": digest(new_raw)}
    atomic_bytes(journal, formatted(plan), new=True)
    try:
        for name, data in content.items():
            atomic_bytes(paths[name], data)
        atomic_bytes(manifest, new_raw)
        installed_content(profile, paths, receipt)
    except BaseException:
        restore_release(base, paths, manifest, manifest.read_bytes(), plan)
        journal.unlink()
        raise
    journal.unlink()
    print("Updated the managed package and skill. The previous version is ready for rollback.")


def rollback(args):
    profile, base, _, paths = installation(args)
    manifest, raw, receipt = manifest_at(base, profile, paths)
    journal = base / "update.pending.json"
    if journal.exists() or journal.is_symlink():
        plan = decode(history.private(journal).read_bytes())
    else:
        installed_content(profile, paths, receipt)
        previous = receipt.get("previous_release")
        if not previous:
            raise ValueError("No previous managed release was recorded.")
        plan = {**previous, "after_manifest": digest(raw)}
        # Keep a durable recovery pointer even if this rollback is interrupted.
        atomic_bytes(journal, formatted(plan), new=True)
    restore_release(base, paths, manifest, raw, plan)
    journal.unlink()
    print("Restored the previous managed package and skill. Private archives remain in place.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = {"install": install, "uninstall": uninstall, "update": update, "rollback": rollback}
    parser.add_argument("action", choices=actions)
    parser.add_argument("--profile-dir", required=True, help="Physical path of an existing isolated Claude profile.")
    parser.add_argument("--workspace", default=str(Path.home()))
    parser.add_argument("--bin-dir", default=str(Path.home() / ".local" / "bin"))
    parser.add_argument("--claude-command", help="Existing local alias or command to print for returns.")
    parser.add_argument("--with-return", action="store_true",
                        help="Register the optional UserPromptSubmit and Stop return-receipt hooks.")
    args = parser.parse_args(argv)
    try:
        _, base, _, _ = installation(args)
        if args.action == "install":
            base.parent.mkdir(parents=True, exist_ok=True)
            history.private_dir(base)
        base = history.private(base, directory=True)
        with history.locked(base):
            journal = base / "update.pending.json"
            if args.action != "rollback" and (journal.exists() or journal.is_symlink()):
                raise ValueError("A package update was interrupted. Run rollback first.")
            actions[args.action](args)
        return 0
    except (ValueError, KeyError, OSError, history.TransferError) as exc:
        print(f"codexp installer: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
