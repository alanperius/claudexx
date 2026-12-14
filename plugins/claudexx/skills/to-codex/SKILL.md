---
name: to-codex
description: Prepare a local transfer of the current Claude Code session to Codex.
argument-hint: "[--deep | --standard | --light | --max] [--no-copy] [--no-offer-return] [--claude-command alias] [--codex-command executable]"
disable-model-invocation: true
---

The local UserPromptExpansion hook handles this command. If the expansion
reaches the model, say that the local hook was unavailable and stop.
