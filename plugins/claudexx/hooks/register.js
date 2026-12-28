const PLUGIN_ID = "claudexx@claudexx-marketplace";
const MODES = { light: "Light", standard: "Standard", deep: "Deep", max: "Maximum" };
const TRANSFERS = { initial: "Initial", incremental: "Incremental", reuse: "Existing link",
  "no-excerpts": "No new excerpts sent" };
const ALIAS_SOURCES = ["specified", "saved", "configured", "default"];
const COMMAND_NAME = /^[a-zA-Z_][a-zA-Z0-9_.-]*$/;
const UUID = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;

function display(text) {
  return { text, isTextDisplayOnly: true };
}

function backendArgs(root, action) {
  if (/^[A-Za-z]:[\\/]/.test(root)) {
    return ["python3", "-I", "-B", `${root}/bin/codexp.py`, action];
  }
  return [`${root}/bin/codexp`, action];
}

async function prepareTransfer($, payload) {
  const child = $.process.spawn({
    argv: backendArgs($.plugin.root, "_mod-command"),
    cwd: $.plugin.root,
    input: JSON.stringify(payload),
  });
  let buffer = "";
  let details;
  try {
    while (true) {
      const step = await child.next();
      if (step.done) {
        if (step.value?.code !== 0 && !details?.error) throw new Error("Preparation process failed");
        if (buffer || !details) throw new Error("Incomplete preparation result");
        return details;
      }
      const chunk = step.value;
      if (chunk.stream !== "stdout") continue;
      buffer += chunk.text;
      if (buffer.length > 262144) throw new Error("Oversized preparation response");
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        const event = JSON.parse(line);
        if (typeof event.progress === "string") {
          if (event.progress.startsWith("Privacy:")) $.ui.log(event.progress);
          else $.ui.status(`Claudexx — ${event.progress}`);
        } else {
          if (details) throw new Error("Duplicate preparation result");
          details = event;
        }
      }
    }
  } finally {
    await child.return();
  }
}

async function copyCommand($, text, enabled) {
  if (!enabled) return false;
  try {
    return (await $.ui.copy({ text, surface: "terminal" })).isCopied;
  } catch {
    return false;
  }
}

async function transfer($, event) {
  if (event.origin?.kind !== "composer") {
    return display("Claudexx: run this command directly in the terminal session you want to transfer.");
  }
  try {
    const info = await $.session.info();
    if (info.isHosted || info.isWorkspaceRemote || !info.transcriptPath) {
      return display("Claudexx: this command needs a saved transcript on this machine.");
    }
    const sessionId = await $.session.id();
    const configs = await $.settings.read({ key: "pluginConfigs" });
    const options = configs?.[PLUGIN_ID]?.options;
    $.ui.status("Claudexx — Preparing transfer");
    const details = await prepareTransfer($, {
      session_id: sessionId,
      transcript_path: info.transcriptPath,
      command_args: event.args,
      default_claude_command: options?.claude_alias || options?.claude_command,
      default_codex_alias: options?.codex_alias,
      default_codex_home: options?.codex_home,
    });
    if (typeof details.inspection === "string") return display(details.inspection);
    const resumeOnly = details.resume_only === true && typeof details.error === "string" && details.error.length > 0;
    if (typeof details.alias !== "string" || !COMMAND_NAME.test(details.alias) ||
        typeof details.thread_id !== "string" || !UUID.test(details.thread_id) || details.thread_id === sessionId ||
        typeof details.copy !== "boolean" ||
        (details.no_daemon !== undefined && typeof details.no_daemon !== "boolean") ||
        (details.resume_only !== undefined && !resumeOnly)) {
      return display(`Claudexx: ${typeof details.error === "string" ? details.error : "could not verify the session."}`);
    }
    if (!resumeOnly && (!ALIAS_SOURCES.includes(details.alias_source) || !ALIAS_SOURCES.includes(details.claude_alias_source) ||
        (details.claude_alias !== null && (typeof details.claude_alias !== "string" || !COMMAND_NAME.test(details.claude_alias))) ||
        !Object.hasOwn(MODES, details.mode) || typeof details.offer_return !== "boolean" ||
        !Object.hasOwn(TRANSFERS, details.transfer) || !Number.isSafeInteger(details.excerpt_count) ||
        details.excerpt_count < 0 ||
        details.error)) {
      return display(`Claudexx: ${typeof details.error === "string" ? details.error : "could not prepare the transfer."}`);
    }
    const flag = details.no_daemon ? " --no-daemon" : "";
    const command = `${details.alias}${flag} resume ${details.thread_id}`;
    const copied = details.copy && (typeof details.clipboard_copied === "boolean"
      ? details.clipboard_copied
      : await copyCommand($, command, true));
    const clipboard = copied ? "Copied" : details.copy ? "Manual copy needed" : "Skipped";
    if (resumeOnly) {
      return display([
        "Claudexx — Previous session available", details.error,
        "No new context was sent. This command reopens the previous Codex session.",
        `Last recorded sync: ${details.last_sync ?? "Unknown"}`,
        "Check the project and last shared decision before continuing.",
        `Clipboard: ${clipboard}`, "", command,
        ...(!copied ? ["", "Copy the full line above before pasting it."] : []),
      ].join("\n"));
    }
    let heading = "✓ Claudexx — Transfer ready";
    if (details.prior_delivery_uncertain) {
      heading = "Claudexx — Previous transfer unconfirmed";
    } else if (details.transfer === "reuse" || details.transfer === "no-excerpts") {
      heading = "Claudexx — No new excerpts sent";
    }
    return display([
      heading, "",
      `Context: ${MODES[details.mode]}`,
      `Clipboard: ${clipboard}`,
      "", command, "",
      ...(!copied ? ["Copy the full line above before pasting it."] : []),
      ...(details.no_daemon
        ? ["Finish the Codex turn and exit that session before sending more from Claude."]
        : details.transfer === "initial" ? ["Paste the command in a second terminal tab."]
        : ["Already working in the linked Codex tab? Continue there after the current turn.",
          "If you closed it, paste the command in a second terminal tab."]),
      "If Codex asks which working directory to use, choose Use session directory.",
      "",
      "Direction: Claude → Codex",
      `Transfer: ${TRANSFERS[details.transfer]}`,
      `${details.transfer === "initial" ? "Excerpts transferred" : "New excerpts"}: ${details.excerpt_count}`,
      ...(details.estimated_tokens > 0 ? ["Estimated context: ~" + details.estimated_tokens + " tokens"] : []),
      ...(details.workspace_notice ? [details.workspace_notice] : []),
      ...(details.prior_delivery_uncertain
        ? ["Warning: a previous delivery is unconfirmed. Its excerpts were not resent."] : []),
      ...(details.instructions_refreshed ? ["Continuity instructions refreshed."] : []),
      ...(details.transfer === "no-excerpts" ? ["Available evidence remains in the private history for lookup."] : []),
      `Codex: ${details.alias} (${details.alias_source})`,
      `Claude: ${details.claude_alias ?? "No resume alias"} (${details.claude_alias_source})`,
      `Return: ${details.offer_return ? "On demand via /to-claude" : "Not offered"}`,
      ...(details.summary ? ["", details.summary.trimEnd()] : []),
    ].join("\n"));
  } catch {
    return display("Claudexx: could not run the local transfer launcher. Check the installed plugin and isolated profile.");
  } finally {
    $.ui.status(undefined);
  }
}

async function returnToClaude($, event) {
  if (event.origin?.kind !== "composer") {
    return display("Claudexx: request the return directly in your Claude Code terminal.");
  }
  try {
    const sessionId = await $.session.id();
    const info = await $.session.info();
    if (info.isHosted || info.isWorkspaceRemote || !info.transcriptPath) {
      return display("Claudexx: this command needs a saved transcript on this machine.");
    }
    $.ui.status("Claudexx — Checking linked Codex updates");
    const result = await $.process.run(backendArgs($.plugin.root, "_mod-return"), {
      cwd: $.plugin.root,
      stdin: JSON.stringify({ session_id: sessionId, transcript_path: info.transcriptPath, command_args: event.args }),
      timeoutMs: 120000,
    });
    const details = JSON.parse(result.stdout);
    const resumeOnly = result.exitCode === 1 && details.resume_only === true && typeof details.error === "string";
    if (!resumeOnly && (result.exitCode !== 0 || details.error)) {
      return display(`Claudexx: ${details.error || "could not prepare the return."}`);
    }
    if (typeof details.inspection === "string") return display(details.inspection);
    const id = details.claude_id;
    const alias = typeof details.command === "string" ? details.command.split(" ")[0] : "";
    if (details.command && (typeof id !== "string" || !UUID.test(id) ||
        !COMMAND_NAME.test(alias) || details.command !== `${alias} --resume ${id}`)) {
      return display("Claudexx: could not verify the Claude resume command.");
    }
    const copied = details.command && await copyCommand($, details.command, details.copy_return === true);
    const resume = details.command
      ? ["", ...(details.copy_return
        ? [copied ? "Resume command copied." : "Clipboard unavailable. Copy the resume command manually."] : []),
        details.command]
      : typeof id === "string" && UUID.test(id) ? ["", `Claude session: ${id}`] : [];
    if (resumeOnly || details.empty) {
      const status = resumeOnly ? `Claudexx — ${details.error} No new update was queued.`
        : "Claudexx — No new eligible Codex evidence.";
      return display([status, ...resume].join("\n"));
    }
    return display([
      details.delivery_uncertain && !details.record_count ? "Claudexx — Earlier updates still unconfirmed"
        : details.current_session ? "✓ Claudexx — Updates ready for your next message" : "✓ Claudexx — Updates prepared for the linked conversation",
      "",
      `Codex evidence records: ${details.record_count}`,
      ...(details.record_count ? [details.current_session ? "Continue in this Claude conversation."
        : "Already open? Switch to the linked Claude tab."] : []),
      ...(details.delivery_interrupted ? ["The previous turn stopped. Run /to-claude --retry in the linked conversation to recover the update."]
        : details.delivery_uncertain ? ["Use /to-claude --retry in the linked conversation if you need to resend the earlier updates."] : []),
      ...resume,
      ...(!details.current_session && !details.command
        ? ["", "Session closed? Open the linked conversation with Claude Code's session picker.",
          "Set a resume alias with /to-codex --claude-alias in that conversation for future transfers."]
        : []),
      ...(details.receipt ? ["", "Recovery receipt:", details.receipt] : []),
    ].join("\n"));
  } catch {
    return display("Claudexx: could not check the linked return. Wait for the Codex turn to finish and retry.");
  } finally {
    $.ui.status(undefined);
  }
}

async function ownsCommand($, name) {
  try {
    const command = (await $.command.list()).find((entry) => entry.name === name);
    const owner = command?.source === "plugin" ? command.plugin : undefined;
    return typeof owner === "string" && (owner === $.plugin.name || owner.startsWith(`${$.plugin.name}@`));
  } catch {
    return false;
  }
}

async function registrationWarning($, name) {
  const hint = await ownsCommand($, name)
    ? "Claude already lists it under Claudexx. Restart Claude Code to load the updated plugin."
    : "Check whether another component owns the name.";
  $.ui.log(`Claudexx could not register /${name}. ${hint}`);
}

async function startSession($, event, next) {
  try {
    await $.command.register({
      name: "to-codex",
      description: "Transfer this conversation to a linked Codex tab or open it in a new terminal.",
      argumentHint: "[--codex-alias alias] [--claude-alias alias] [--deep | --standard | --light | --max] [--preview] or --doctor",
      isTerminalOnly: true,
    });
  } catch {
    await registrationWarning($, "to-codex");
  }
  try {
    await $.command.register({ name: "to-claude", description: "Receive the latest updates from your linked Codex session.",
      argumentHint: "[Codex UUID] [--copy-return] [--show-receipt] [--retry] [--preview]", isTerminalOnly: true });
  } catch {
    await registrationWarning($, "to-claude");
  }
  return next(event);
}

async function runOwnedCommand($, event, next) {
  if (!await ownsCommand($, event.command)) return next(event);
  return event.command === "to-claude" ? returnToClaude($, event) : transfer($, event);
}

async function commandFailed($, event, next) {
  if (next.called || !await ownsCommand($, event.command)) return next(event);
  return display("Claudexx: the local command could not finish. You can try it again.");
}

export function register(on) {
  let mainTurn;
  on("session.start", startSession);
  on("command.run", { command: "to-codex" }, runOwnedCommand).catch(commandFailed);
  on("command.run", { command: "claudexx:to-codex" }, runOwnedCommand).catch(commandFailed);
  on("command.run", { command: "to-claude" }, runOwnedCommand).catch(commandFailed);
  on("turn.start", async ($, event, next) => {
    if (!event.agentId) {
      const observed = { turnId: event.turnId };
      mainTurn = observed;
      try {
        const info = await $.session.info();
        if (event.turnId && info.promptId && info.transcriptPath && !info.isHosted && !info.isWorkspaceRemote) {
          Object.assign(observed, { promptId: info.promptId, transcript: info.transcriptPath,
            sessionId: await $.session.id() });
        }
      } catch {
        // A missing observation leaves delivery uncertain.
      }
    }
    return next(event);
  });
  on("turn.complete", async ($, event, next) => {
    if (event.agentId || !mainTurn || mainTurn.turnId !== event.turnId) return next(event);
    const observed = mainTurn;
    mainTurn = undefined;
    if (observed.promptId && (event.reason === "error" || event.reason === "aborted")) {
      try {
        if (observed.sessionId === await $.session.id()) {
          await $.process.run(backendArgs($.plugin.root, "_plugin-return-stop"), {
            cwd: $.plugin.root,
            stdin: JSON.stringify({ hook_event_name: event.reason === "error" ? "StopFailure" : "Interrupt",
              session_id: observed.sessionId, prompt_id: observed.promptId, transcript_path: observed.transcript }),
            timeoutMs: 2000,
          });
        }
      } catch {
        // Leave the pending receipt intact if local observation fails.
      }
    }
    return next(event);
  });
}
