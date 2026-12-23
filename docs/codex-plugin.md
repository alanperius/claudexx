# Codex plugin development

Claudexx uses the same local bridge for the Claude Code marketplace and the Codex plugin. The Codex package adds a skill and one `UserPromptSubmit` hook. It needs access to the same private Claudexx state as the Claude plugin. Install the same Claudexx version in Codex and Claude Code to push updates to an open Claude tab or queue them for the next resume. See the [CLI versions used in validation](development-validation.md) and the [coverage by platform](platform-support.md). See the [installation guide](install.md#install-the-plugins) for the official Git source.

From a reviewed local checkout, register the private local marketplace and install the Codex component:

```sh
codex plugin marketplace add /absolute/path/to/claudexx
codex plugin add claudexx@claudexx-local
```

For the Claude component in a development lab, install the checkout's marketplace in an isolated test profile so the plugin is also present on resume. Use your existing test-profile command in place of `my-claude-profile`. Start with a test profile without another copy of Claudexx enabled.

```sh
my-claude-profile plugin marketplace add /absolute/path/to/claudexx
my-claude-profile plugin install claudexx@claudexx-marketplace
```

For a one-session load from the checkout, pass the plugin subdirectory:

```sh
my-claude-profile --plugin-dir /absolute/path/to/claudexx/plugins/claudexx
```

Claude Code supports `--plugin-dir` for one session. Use a reviewed checkout for local acceptance. Account access still applies to private GitHub candidates. [Local marketplace installation](https://code.claude.com/docs/en/plugins/create-marketplace#add-the-marketplace-and-install-the-plugin) · [Claude Code plugin development](https://code.claude.com/docs/en/plugins/create#load-a-plugin-for-one-session)

On [Apple Silicon](install.md#two-tabs-on-apple-silicon), paste the command from Claude in the second tab. Review the Claudexx hook through Codex's native hook trust screen before using Push. Updates to a bundled hook can require a new review. [Codex hooks](https://learn.chatgpt.com/docs/hooks#plugin-bundled-hooks)

If an older link needs profile confirmation, run `/to-codex` in the original Claude conversation with the updated plugin. A validated link retains its UUID and archive.

For Pull, wait for the Codex turn to finish and run `/to-claude` directly in the original Claude tab. Send your next message after the update notice.

To prepare the return from Codex instead, especially when the Claude tab is closed, submit `$claudexx:to-claude` by itself after the turn finishes. Some hosts expand `$to-claude` to this name. If the suggestions menu is open, select the Claudexx entry with Tab. Check that the full command is still in the prompt, then press Enter to submit it. The hook prepares a receipt against finalized native turns and keeps the Codex tab open. In Codex 0.177.4 the terminal shows the result under the native **Hook stopped** notice because the hook ends the submission before a model request. This is separate from shell approval. Add `--no-copy` to keep the current clipboard.

The in-session hook has a short local deadline. Codex shows the preparation status and the resume command if an alias is available. The private return packet can include file and tool evidence from finalized turns. Live Git inspection is deferred to the receiving agent. For a return that exceeds the hook deadline, use the existing return from Claude or the standalone CLI after the Codex turn. A normal prompt passes through without reading the archive.

For Push with the original Claude tab open, wait for **Ready for your next message**, switch to that tab, and send an ordinary message. If it is closed, paste the generated `<claude-alias> --resume <UUID>` command in a shell whose profile has the Claude plugin installed and enabled, then send your next message. Without a saved alias, use Claude Code’s session picker to reopen the linked conversation. If the lab loaded the plugin for a single session, include `--plugin-dir /absolute/path/to/claudexx/plugins/claudexx` on that resume command to load the same checkout. The Claude plugin offers the pending preview to the next prompt. Unconfirmed evidence stays available for inspection or explicit retry, while subsequent transfers offer only newer records. See [return recovery](troubleshooting.md#recover-an-unconfirmed-claude-update). Choose one Claude tab for the conversation.

The command uses the recorded Claude alias. Set it with `/to-codex --claude-alias my-profile` when you need a terminal command for a closed tab. An open tab works without a resume alias. With the Codex beta.2 plugin or newer, `$claudexx:to-claude --show-receipt` displays the optional recovery receipt. The default result and clipboard use the short command. For Codex beta.1, request the full receipt from the original Claude tab using the beta.2 Claude plugin and `/to-claude --show-receipt`. When the Codex hook is disabled, use `/to-claude` in the original Claude tab after completing the Codex turn.

## Push demo

[Watch the 16-second Push demo](assets/claudexx-demo-push.gif). Both tabs stay open. After the Codex turn finishes, submit `$claudexx:to-claude` in Codex and ask an ordinary question in the linked Claude tab.

To render the demo locally, use Node.js with `@napi-rs/canvas@0.1.100`, FFmpeg, Space Grotesk Bold, DejaVu Sans Bold and DejaVu Sans Mono Bold. From the repository root, run `node scripts/render-push.cjs preview.gif` with an unused output filename.

## Update or roll back

Finish any active work in Codex tabs using the affected plugin and close those tabs before replacing its cached hook. Open a new tab after the update and review the hook if Codex asks.

For the official Git marketplace on `main`, refresh and check the installed
version:

```sh
codex plugin marketplace upgrade claudexx-local
codex plugin list --marketplace claudexx-local
```

Codex CLI 0.177.4 updates the installed plugin and its marketplace cache together.
Use `codex plugin add claudexx@claudexx-local` if the plugin is absent.
To uninstall it, run `codex plugin remove claudexx@claudexx-local`. The bridge
archives and links stay on disk. See [local data and retention](privacy.md).

For a marketplace registered to a local checkout, update the checkout to the
reviewed version first. Reinstall the plugin from the same catalog and verify
the active version:

```sh
codex plugin remove claudexx@claudexx-local
codex plugin add claudexx@claudexx-local
codex plugin list --marketplace claudexx-local
```

To change the marketplace source, review which plugins the catalog provides,
then remove and replace that registration. Set `previous_tag` to the verified
release tag for a version that supports your platform. For example, `v1.0.0-rc.1` uses
the same bridge code as 1.0.0. On Windows, switch the verified local
checkout to the selected tag and follow the local catalog instructions.

```sh
codex plugin remove claudexx@claudexx-local
codex plugin marketplace remove claudexx-local
codex plugin marketplace add https://github.com/alanperius/claudexx.git --ref "$previous_tag"
codex plugin add claudexx@claudexx-local
codex plugin list --marketplace claudexx-local
```

Verify the active version in the list. Use the same commands with `--ref main`
to return to the update channel. A verified local checkout of the release
also works in place of the Git URL. Retain the lookup helper and archives for
any receipt IDs you may need to recover from a newer version. Review hook
trust in a fresh Codex tab.
