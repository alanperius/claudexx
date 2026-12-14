# Installation and updates

The Claude and Codex marketplaces use the same packaged Python bridge. Follow the [paired plugin installation guide](codex-plugin.md) for installing, updating or removing the Codex component. The standalone installer below is an alternative for using the CLI and its managed Claude hooks.

Use Python 3.10+ and a Codex CLI executable on PATH. This candidate was tested on Apple Silicon with Codex CLI 0.177.4. Choose a separate physical Claude Code profile that already has a projects directory. The default profile and symbolic-link paths are excluded.

```sh
python3 -B install.py install --profile-dir "/Users/example/Claude Test Profile" \
  --workspace "/Users/example/Work" --bin-dir "/Users/example/Local Commands" \
  --with-return --claude-command existing-alias
```

The example opts into the return hooks. Put the launcher directory on PATH through your existing shell setup. The installer does not change shell startup files. The Claude command is stored for display and invoked only when you use the emitted line. Claude Code may require a new tab to discover the new skill and hooks.

Use the same profile and launcher paths with `update`, `rollback` or `uninstall`. Close sessions launched by codexp before replacing its package. An update replaces the verified managed package and skill, retaining the existing settings, launcher, configuration, receipts and archives. Rollback restores the prior managed package and skill from a verified private backup. A package update interrupted between replacements leaves a journal for `rollback`.

Uninstall removes the managed launcher, package, skill, and its own hooks. It preserves settings edited outside the install and retains private archives and backups. New installs track only the settings edits they own. Existing backups remain available.

An existing unmanaged launcher or hook is preserved. Upgrading a personal prototype that uses a different state layout requires a separate compatibility and activation review. These commands do not migrate that layout.

## Remove or recover local data

Uninstall removes the managed launcher and hooks. Refer to the
[storage commands](commands.md#local-storage-and-retention) for an inventory of
filtered archives and a preview for removing eligible orphans. This deliberately
keeps linked sessions, receipts and backups. The [privacy guide](privacy.md)
explains data that must be managed separately through each native agent.

If a confirmed cleanup was interrupted, run the storage detail view. It lists
the files preserved in private recovery. Keep those files available until you
verify which archive was restored. The cleanup command reports partial success
if it stops partway through a group.

## Build a plugin archive

From a clean checkout, run `python3 -B tools/build_plugin.py /path/to/claudexx.zip`.
The script uses the exact package inventory and preserves executable modes.
Both marketplaces load from `plugins/claudexx` in the reviewed checkout. The
standalone installer builds a separate zipapp with the backend and license.
