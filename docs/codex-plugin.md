# Codex plugin development

Claudexx uses the same local bridge for the Claude Code marketplace and the Codex plugin. The Codex package adds a skill and one `UserPromptSubmit` hook. It needs Codex CLI 0.177.4 and access to the same private Claudexx state as the Claude plugin. Install matching 0.3.0-beta.2 plugins for the short open-tab flow and context on the next message after resume.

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

Start a new Codex tab and review the Claudexx hook through Codex's native hook trust screen. Updates to a bundled hook can require a new review. [Codex hooks](https://learn.chatgpt.com/docs/hooks#plugin-bundled-hooks)

Run `/to-codex` in the original Claude conversation once with the 0.3 plugin to register the profile in the existing link. A second transfer is sufficient for a link made with beta.6. A validated link retains its UUID and archive.

In the linked Codex session, submit `$to-claude` by itself. The composer can expand it to `$claudexx:to-claude`; then submit the selected skill. The hook prepares a receipt against finalized native turns and keeps the Codex tab open. In Codex 0.177.4 the terminal shows the result under the native **Hook stopped** notice because the hook ends the submission before a model request. This is separate from shell approval. Add `--no-copy` to keep the current clipboard.

The in-session hook has a short local deadline. Codex renders the hook's final message after processing. It includes file and tool evidence from the finalized Codex turns and defers live Git inspection to the receiving agent. For a return that exceeds the hook deadline, use the existing return from Claude or the standalone CLI after the Codex turn. A normal prompt passes through without reading the archive.

If the original Claude tab is open, switch to it, run `/to-claude`, and send your next message. If it is closed, paste the generated `<claude-alias> --resume <UUID>` command in a shell whose profile has the beta.2 plugin installed and enabled, then send your next message. If the lab loaded the plugin for a single session, include `--plugin-dir /absolute/path/to/claudexx/plugins/claudexx` on that resume command to load the same checkout. The Claude plugin adds the pending evidence for the next turn. It confirms the receipt only after an acknowledgement. After an interruption or quota error, the same receipt remains available. Choose one Claude tab for the conversation.

The command uses the recorded Claude alias. Set it in an initial `/to-codex --claude-alias my-profile` when you need a terminal command for a closed tab. An open tab works without a resume alias. The full recovery receipt is available with `$to-claude --show-receipt` and is never part of the default result or clipboard. When the Codex hook is disabled, use `/to-claude` in the original Claude tab after completing the Codex turn.

## Update or roll back

When the registered checkout stays at the same path, update that checkout to the
reviewed version. Remove and add the Codex plugin to load the updated files and
review the hook through Codex's trust screen.

When switching to a different directory, repoint the marketplace as well. A
plugin reinstall alone still loads the path previously registered.

```sh
codex plugin remove claudexx@claudexx-local
codex plugin marketplace remove claudexx-local
codex plugin marketplace add /absolute/path/to/new-checkout
codex plugin add claudexx@claudexx-local
```

To return to the Claude beta.6, remove the Codex component and restore the known
beta.6 Claude plugin from its verified source. For a pending 0.3 return, request `--show-receipt`
before removing the newer plugin and submit the recovery receipt in the
original Claude tab. Beta.1 and beta.6 recognize the explicit receipt. Removal of the Codex plugin preserves the bridge archive and
its links.
