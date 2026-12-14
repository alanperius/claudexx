---
name: to-claude
description: Prepare a return to the linked Claude Code conversation. Invoke explicitly with $to-claude and submit the mention by itself.
---

The trusted Claudexx `UserPromptSubmit` hook handles a standalone `$to-claude` mention locally. If this skill reached a model turn, tell the user to check the hook in `/hooks` and submit the mention by itself. Do not query history, run a shell command, or prepare a return from the model.
