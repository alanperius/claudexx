# Installation and updates

## Install the plugins

Put Git, a maintained Python release, and both native CLIs on your `PATH`. The bridge requires Python 3.10 or later. Python 3.10 reached end-of-life in October 2026. For a new installation, use a version that still receives updates. [Python release status](https://devguide.python.org/versions/). The plugin
requires Claude Code 2.1.346 or newer. Current cross-platform tests use Claude Code
2.1.347 with Mods enabled and Codex CLI 0.178.0. Consult the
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

### Two tabs on Apple Silicon

If this is your first transfer, [install both plugins on macOS](#macos-linux-and-wsl2-installation)
and check their versions first. Then return here.

Open Claude Code with the separate profile you used for installation.
Your usual profile alias works if it selects that same `CLAUDE_CONFIG_DIR`.
Use the same Codex account and home in both tabs. If your Codex alias sets
`CODEX_HOME`, use that home for the transfer. Otherwise keep the default.

1. In Claude Code, finish a message and run `/to-codex`.
2. Check for `Clipboard: Copied`. For any other status, copy the command
   from Claude first. Paste it at the shell prompt in the other tab and
   press Enter. This starts Codex. The default is `codex resume <UUID>`
   with the actual ID already filled in.

You can close the Codex tab and paste the same line later. With both
tabs open, finish the Codex turn before sending another update from Claude.
If the clipboard could not be verified, copy the line from the output.
See [Mac recovery](troubleshooting.md#codex-cannot-start-on-macos)
if the CLI reports a startup error. Keep existing services and profiles intact.

### Native Windows and WSL2

For native Windows testing, use the marketplaces from PowerShell as a standard
user. Keep the Claude profile and Claudexx state on local NTFS. The default
bridge state is `$env:LOCALAPPDATA\codexp`. Run `python3 --version` and
`python.exe --version` in the terminal that launches the agents. Both must
resolve to Python 3.10 or later on PATH. The Windows tests use the standard
executable extensions in PATHEXT. If the clipboard is unavailable, use the
displayed resume command. See the [platform matrix](platform-support.md) for
the current Windows test coverage.

If Windows provides `python.exe` without `python3`, use a dedicated virtual
environment in a new directory from a working Python 3.10+ installation.
The tested setup placed both names in that environment and changed PATH only
in the terminal launching the agents.

```powershell
$bridgePython = Join-Path $env:LOCALAPPDATA 'claudexx-python'
python.exe -m venv --without-pip $bridgePython
$bridgePythonBin = Join-Path $bridgePython 'Scripts'
Copy-Item (Join-Path $bridgePythonBin 'python.exe') (Join-Path $bridgePythonBin 'python3.exe')
$env:PATH = "$bridgePythonBin;$env:PATH"
python3 --version
python.exe --version
```

In WSL2, follow the Linux steps inside the guest, using the Linux version of
both CLIs. Keep `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and `CODEXP_HOME` on the
guest filesystem, such as the distro's ext4 home. Claudexx refuses private
profiles or state on detected Windows-backed mounts such as `/mnt/c`. You
can keep a project on a Windows-mounted drive and use the Linux CLIs with
private state on guest ext4. See the [WSL2 validation](development-validation.md#030-beta6-candidate).

### Install from GitHub over HTTPS

Select a separate Claude Code profile before installing. Use the same profile
in every Claude tab and when resuming a linked conversation. If an alias
already selects your profile, use it for the Claude commands. Access to the
public GitHub repository requires no GitHub account or SSH key. Sign in to
each agent when you are ready to send model messages.

#### Native Windows PowerShell installation

Use a local catalog cloned over HTTPS for both CLIs. Direct Claude cloning
failed in the hosted Windows tests, while both local catalogs installed the
verified package. Use your existing isolated profile, or set a path for a
new one in PowerShell:

```powershell
$env:CLAUDE_CONFIG_DIR = Join-Path $HOME '.claude-claudexx'
```

For a first installation, choose a new local directory for the marketplace
checkout. Run these commands in the same terminal:

```powershell
$catalog = Join-Path $env:LOCALAPPDATA 'claudexx-market'
git -c core.autocrlf=false clone --single-branch --branch main --depth 1 https://github.com/alanperius/claudexx.git $catalog
claude plugin marketplace add $catalog
claude plugin install claudexx@claudexx-marketplace
codex plugin marketplace add $catalog
codex plugin add claudexx@claudexx-local
```

To update this local catalog, fetch its changes with
`git -C $catalog -c core.autocrlf=false pull --ff-only`. Then [update the
Claude plugin](marketplace.md#update-or-roll-back) and [reinstall the Codex
plugin from that catalog](codex-plugin.md#update-or-roll-back). The Git option
applies to the command where you set it.

#### macOS, Linux and WSL2 installation

For a new Claude profile, set its path in the terminal you use to install:

```sh
export CLAUDE_CONFIG_DIR="$HOME/.claude-claudexx"
```

```sh
claude plugin install claudexx --marketplace 'https://github.com/alanperius/claudexx.git#main'
codex plugin marketplace add https://github.com/alanperius/claudexx.git --ref main
codex plugin add claudexx@claudexx-local
```

Claude may report four unconfigured plugin options after installation. You
can leave them blank for the first transfer. A reviewed local checkout also
works as the marketplace source. Omit `--ref` for a local path.

### Start the first transfer

1. Open a fresh Claude tab in the selected profile, send an ordinary message
   and wait for the turn to finish. Run `/to-codex`. If the name is taken, use
   `/claudexx:to-codex` with the Claudexx Mod loaded.
2. Check the clipboard status. Copy the line yourself if needed, then paste
   it at the shell prompt in a second tab. If you already chose a
   [foreground setup on Windows](troubleshooting.md#windows-native-codex-cannot-attach-to-its-local-daemon),
   follow that setup's connection instructions.
   Choose **Use session directory** if prompted. Before using Push, run
   `/hooks` and review the Claudexx hook through the native trust screen.
   Return using [Push, Pull or resume](../README.md#quick-start).

### Check versions, update or uninstall

Run `claude plugin list` in the same profile and
`codex plugin list --marketplace claudexx-local`. Review the native commands
in fresh tabs after an update. For updates, removal and rollback from a plugin
marketplace, see the [Claude guide](marketplace.md#update-or-roll-back) and
[Codex guide](codex-plugin.md#update-or-roll-back).

### Update from 1.0.1

The same steps apply to 1.1.0 through 1.1.3. Upgrading to 1.1.4 keeps your existing links. If a history check stops an update, [reopen the verified session](troubleshooting.md#previous-session-available) and check what was last shared.

Finish active turns and check any uncertain return before updating. Keep your existing profiles, `CODEX_HOME` and Claudexx state. Close tabs that use the old plugin after saving your work. For both official Git marketplaces tracking `main`, use the same terminal commands you normally use for those profiles. Replace `claude` with your profile alias if applicable.

```sh
claude plugin marketplace update claudexx-marketplace
claude plugin update claudexx@claudexx-marketplace
claude plugin list
codex plugin marketplace upgrade claudexx-local
codex plugin list --marketplace claudexx-local
```

Check that both show `1.1.4`. Reopen the linked conversations in fresh tabs. Review the hook again if prompted. For a local checkout or a pinned branch, check the [Claude](marketplace.md#update-or-roll-back) and [Codex](codex-plugin.md#update-or-roll-back) instructions before changing sources. To [roll back both plugins](continuity.md#roll-back-to-101), preserve your history and pending returns. Avoid resending an uncertain update.

After updating from 1.1.3, resume the **original Claude conversation** in the same profile and run `/to-codex`. The first transfer may take longer while Claudexx checks the history. If the link and earlier delivery can be verified, it can append missing evidence to the same Codex thread. Wait for **Transfer ready**, check the UUID against the previous one, then paste the copied command in the second tab and type `continue`. If you see **Previous session available**, no new context was sent. See [Continuing a task](continuity.md#continuing-a-task).

### Checking a 1.1 candidate installation

The commands above track stable `main`. For a test installation, copy the **full 40-character commit SHA** from the reviewed candidate PR. Use a new directory and separate test profiles. Replace `REVIEWED_SHA` with that value in the checkout command below.

```sh
git clone --config core.autocrlf=false --config core.eol=lf --no-checkout https://github.com/alanperius/claudexx.git claudexx-candidate
git -C claudexx-candidate checkout --detach REVIEWED_SHA
git -C claudexx-candidate rev-parse HEAD
```

Compare the printed SHA with the one from the PR. Stop if they differ. From the same directory where you ran the clone command, register the checkout with both clients using the intended test profiles.

```sh
cd claudexx-candidate
claude plugin marketplace add "$PWD"
claude plugin install claudexx@claudexx-marketplace
codex plugin marketplace add "$PWD"
codex plugin add claudexx@claudexx-local
```

For the 1.1.4 release checkout, confirm that both plugin lists show `1.1.4` in fresh tabs. If you chose the [published beta.2](https://github.com/alanperius/claudexx/releases/tag/v1.1.0-beta.2), expect `1.1.0-beta.2` instead. Stop before transferring if the versions differ. Recheck hook trust when prompted. The optional `/to-codex --doctor` command works inside Claude without a standalone launcher. See [previews and rollback](continuity.md).

## Standalone installer

The two marketplaces use the same packaged Python bridge. The standalone installer below is an alternative for using the CLI and its managed Claude hooks.

Use Python 3.10+ and a Codex CLI executable on PATH. The standalone installer
was tested on Apple Silicon with Codex CLI 0.177.4. On Windows, use the
marketplaces. Choose a separate physical Claude Code profile that already has
a projects directory. The default profile and symbolic-link paths are excluded.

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
