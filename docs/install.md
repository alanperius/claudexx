# Installation and updates

## Install the plugins

Use Git, Python 3.10+ and both native CLIs on your `PATH`. The plugin
requires Claude Code 2.1.346 or newer. The test versions are Claude Code
2.1.347 with Mods enabled and Codex CLI 0.177.4. Consult the
[platform matrix](platform-support.md) for the systems and workflows covered.

On macOS, the default state directory is
`~/Library/Application Support/codexp`. On Linux, it is
`$XDG_STATE_HOME/codexp` for an absolute `XDG_STATE_HOME`, or
`~/.local/state/codexp`. Set `CODEXP_HOME` explicitly to continue using
an existing state directory, including data previously stored under a
relative XDG path. The installer does not migrate state between directories.

Linux can use `wl-copy` and `wl-paste` on Wayland, or `xclip` or `xsel`
on X11. These commands are optional. If copying cannot be verified,
use the displayed resume command. Headless and SSH sessions work with the
same manual resume flow when no clipboard is available.

### Install from GitHub over HTTPS

Choose an existing, separate Claude Code profile or set one up for Claudexx.
For a new profile, run this in the terminal you will use for Claude:

```sh
export CLAUDE_CONFIG_DIR="$HOME/.claude-claudexx"
```

Open `claude` in that terminal and sign in if prompted. Repeat the export in new
Claude terminals, including the terminal where you run a resume command. If
you already have a shell alias that selects the profile, use it in place of
`claude`. The bridge reads the selected session in that profile's own
`projects` directory.

```sh
claude plugin install claudexx --marketplace 'https://github.com/alanperius/claudexx.git#main'
codex plugin marketplace add https://github.com/alanperius/claudexx.git --ref main
codex plugin add claudexx@claudexx-local
```

The public marketplaces work without a GitHub account or SSH key. The
agents use their usual sign-in and billing for model turns. Claude may report
four unconfigured plugin options after installation. You can leave them blank
for the first transfer. A reviewed local checkout also works as the Codex
marketplace source. Omit `--ref` for a local path.

### Start the first transfer

1. Open a fresh Codex tab, run `/hooks` and review the Claudexx hook through
   the native trust screen if you plan to use Push. Pull starts in Claude.
2. Open a fresh Claude tab in the selected profile, send an ordinary message
   and wait for the turn to finish. Run `/to-codex`. If the name is taken, use
   `/claudexx:to-codex` with the Claudexx Mod loaded.
3. Run the displayed resume command in another terminal. Choose **Use session
   directory** if Codex asks. Return using [Push, Pull or resume](../README.md#quick-start).

### Check versions, update or uninstall

Run `claude plugin list` in the same profile and
`codex plugin list --marketplace claudexx-local`. Review the native commands
in fresh tabs after an update. For updates, removal and rollback from a plugin
marketplace, see the [Claude guide](marketplace.md#update-or-roll-back) and
[Codex guide](codex-plugin.md#update-or-roll-back).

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
