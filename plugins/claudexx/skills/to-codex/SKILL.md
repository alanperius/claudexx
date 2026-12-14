---
name: to-codex
description: Transfer this conversation to a linked Codex tab or open it in a new terminal.
argument-hint: "[--deep | --standard | --light | --max] [--no-copy] [--no-offer-return] [--claude-command alias] [--codex-command executable]"
disable-model-invocation: true
---

The local UserPromptExpansion hook handles this command. If the expansion
reaches the model, say that the local hook was unavailable and stop.
