# Claude Code marketplace

Install Claudexx from its marketplace on `main` for the reviewed version. To test a different Git ref, select it in a disposable profile first. A branch pin affects future updates. If switching an existing catalog to a different branch, review the listed plugins before removing the old catalog and adding the new one. Use a maintained Python release that meets the [Python 3.10 minimum](install.md), a supported Claude Code terminal, an isolated profile and Codex CLI.

On native Windows, register the [local catalog cloned over HTTPS](install.md#native-windows-powershell-installation).
On macOS, Linux or WSL2, enter this command in your isolated Claude Code profile:

```text
/plugin install claudexx --marketplace https://github.com/alanperius/claudexx.git#main
```

On [Apple Silicon](install.md#foreground-app-server-on-apple-silicon), start the server in a dedicated tab first. In an interactive Claude Code terminal, use `/to-codex`. Claudexx processes the active Claude transcript, prepares the linked session in the local Codex App Server, and verifies that the destination exists. It then displays a single command of the form `codex resume <Codex UUID>` and asks the terminal to copy that line. For a first transfer or a closed destination, use the displayed command for a managed connection. If you started the foreground server described in the [installation guide](install.md#start-the-first-transfer), run `codex --remote unix:// resume <UUID>` with the displayed Codex UUID. For an already open linked Codex tab on the same local server, switch to that tab and continue after its current turn finishes. New evidence is available to the next turn. The transfer cannot determine whether a terminal tab is open. If Codex asks which working directory to use, choose **Use session directory**. If clipboard copy fails, read the UUID from the result.

The registered command requires Mods and runs when the current Claude turn finishes. The terminal status shows the current phase and real byte progress when available. Preparation uses the largest available context budget and performs no inference. Use `--deep`, `--standard` or `--light` for a smaller budget, `--no-copy` to keep the clipboard, and `--timings` or `--verbose` for additional output. The original namespaced skill and its guarded fallback remain available. The [standalone installer](install.md) retains its own wrapper and optional synthesis.

## Choose your commands

Use `/to-codex --codex-alias team-codex --claude-alias my-claude-profile` to select the shell names for this linked pair. The generated forward command is `team-codex resume <Codex UUID>`. Claudexx uses the explicit name first, then the saved link, the plugin option, and finally `codex` for the forward command. To generate a shell command for a closed tab, specify your existing profile alias or save `claude` if you set the matching `CLAUDE_CONFIG_DIR` in the resume terminal. Set **Codex alias for resume** and **Claude alias for return** in the plugin options to supply defaults.

The result shows each resolved alias with its source. `specified` means it was supplied in this invocation, even if it matches the saved alias. `saved` comes from this conversation's link, `configured` comes from plugin or local settings, and `default` is the application fallback. On a new link, `/to-codex --claude-alias my-claude-profile` can show `Codex: codex (default)` and `Claude: my-claude-profile (specified)`. The next bare `/to-codex` reports both as `saved`. The Claude Code input line may show only the slash command name. The Mod receives the arguments separately and renders the resolved settings in its own display-only result. [Claude Code Mods API](https://code.claude.com/docs/en/plugins/mods/api#add-a-command)

Your terminal resolves the names in the printed commands, including shell-only aliases. `--codex-command` selects the internal executable on `PATH` that supports App Server. `--claude-command` also accepts the existing Claude shell name. If your Codex alias selects another `CODEX_HOME`, set **Codex home for the selected alias** or pass `--codex-home` when creating the link. Claudexx prepares and verifies the thread in that store. An existing Codex thread remains attached to its original store when you change an alias. Claudexx cannot inspect a shell alias's implementation, so the existing alias must use the declared local store and configuration. Aliases that connect to remote Codex are outside this local flow.

## Return from Codex

After the Codex turn finishes, choose Push or Pull. For Push, submit `$claudexx:to-claude` in the linked Codex tab with its [hook trusted](codex-plugin.md). Return to the original Claude tab and send your next message. If the tab is closed, use the printed resume command or reopen the linked conversation with Claude’s session picker, then send your message. For Pull, switch directly to the original Claude tab, run `/to-claude` and send your next message. The standalone wrapper still offers return after a normal exit. See the [command reference](commands.md).

## Local data

The GitHub repository holds the plugin code and manifests. The bridge keeps its per-profile state outside the plugin cache. Codex receives a scoped command for the private lookup helper so retrieval works without a `codexp` command on `PATH`. The marketplace manages a small verified copy of that helper with the archive, so a cache update does not break history instructions already delivered to Codex. The plugin leaves existing archives and bindings in place, including the alias choices.

The [Codex plugin](codex-plugin.md) can prepare the same pending return from the linked Codex tab while it remains open.

## Compatibility and rollback

The package requires Claude Code 2.1.346 or newer. Check `/plugin` for the active Mods list if `/to-codex` is missing. If another component owns the short name, use `/claudexx:to-codex`. That command still requires the Claudexx Mod. Claude Code policy can disable Mods. Use the standalone selector to choose a saved session if you cannot use the Mod.

## Update or roll back

For a marketplace registered to a local Git checkout, update the checkout to
the reviewed version first. For either that local catalog or the official
Git marketplace, run these commands in the same isolated Claude profile:

```sh
claude plugin marketplace update claudexx-marketplace
claude plugin update claudexx@claudexx-marketplace
```

Open a new tab in that profile after updating. Use `claude plugin list` to check the installed version. To change the marketplace source, review the currently registered source and its plugins before removing the old catalog and adding the new one. Use `claude plugin uninstall claudexx@claudexx-marketplace` to remove the plugin from that profile. The [privacy guide](privacy.md) describes the local state retained after removal.

If you tested another build with the same version label, the Claude installer can reuse its versioned cache. To evaluate the final bits side by side, use a fresh isolated profile or start a new session with `--plugin-dir` pointing to `plugins/claudexx` in the verified final checkout. The session-only option keeps the existing marketplace installation available.

For a session-only rollback, set `previous_zip` to a verified release ZIP
that supports your platform. Run these commands in the same isolated profile.
The first lists the temporary plugin as `claudexx@inline`. The second starts
Claude Code with it for one session.

```sh
claude --plugin-dir "$previous_zip" plugin list
claude --plugin-dir "$previous_zip"
```

Claude Code uses that copy for the session and leaves the marketplace install
in place. If you already use a local Git checkout as your marketplace, you can
roll back that installation by checking out the verified older release in
that checkout and running the same `marketplace update` and `plugin update`
commands above. Run `claude plugin list` to confirm the installed version.
Switch the checkout back to your update branch and run both commands again
when you want to resume updates.

Use the same isolated profile for either rollback so the private archive and
bindings stay in the same location. Retain the lookup helper and all return
files needed for receipt IDs archived by a newer version.
