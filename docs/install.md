# Installation and updates

## Install the plugins

Use macOS on Apple Silicon, Python 3.10+ and both native CLIs on your `PATH`. The tested versions are Claude Code 2.1.347 with Mods enabled and Codex CLI 0.177.4. The Claude plugin requires 2.1.346 or later. You need repository read access while the channel is private.

Open the Claude Code profile you use for Claudexx. For a new profile, set `CLAUDE_CONFIG_DIR` to a separate directory. If you set it with `export` in one terminal, repeat that setup in new terminals before running `claude --resume`. An existing profile alias can select it for you. The bridge needs a real transcript under that profile's `projects` directory. Send a message and wait for the turn to finish before the first transfer.

In the terminal configured for that profile, install the Claude plugin:

```sh
claude plugin install claudexx --marketplace alanperius/claudexx#main
```

In a terminal that uses the Codex configuration you want to use, install the companion:

```sh
codex plugin marketplace add git@github.com:alanperius/claudexx.git --ref main
codex plugin add claudexx@claudexx-local
```

The Git source above uses your existing GitHub SSH setup. You can also use an HTTPS Git URL or a verified local checkout of the official commit as the source for `codex plugin marketplace add`. With a local checkout, omit `--ref`. Start a new Codex tab, run `/hooks` and review the Claudexx hook through the native trust screen. Start a new Claude tab to load its commands. Follow the [two-tab quick start](../README.md#quick-start).

For version checks, run `claude plugin list` in the same profile and `codex plugin list --marketplace claudexx-local`. Review the native commands in the new tabs before transferring. For updates, removal and rollback from a plugin marketplace, see the [Claude guide](marketplace.md#update-or-roll-back) and [Codex guide](codex-plugin.md#update-or-roll-back).

## Standalone installer

The two marketplaces use the same packaged Python bridge. The standalone installer below is an alternative for using the CLI and its managed Claude hooks.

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
The script uses the exact package inventory and sets canonical file modes independent of the checkout's permissions. Rebuild with the same Python and compression library for a byte-for-byte comparison.
Both marketplaces load from `plugins/claudexx` in the reviewed checkout. The
standalone installer builds a separate zipapp with the backend and license.
