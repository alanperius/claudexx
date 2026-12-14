const PLUGIN_ID = "claudexx@claudexx-marketplace";
const MODES = { light: "Light", standard: "Standard", deep: "Deep", max: "Maximum" };
const ALIAS_SOURCES = ["specified", "saved", "configured", "default"];
const COMMAND_NAME = /^[a-zA-Z_][a-zA-Z0-9_.-]*$/;
const UUID = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;

function display(text) {
  return { text, isTextDisplayOnly: true };
}

async function prepareTransfer($, payload) {
  const child = $.process.spawn({
    argv: [`${$.plugin.root}/bin/codexp`, "_mod-command"],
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
    if (typeof details.alias !== "string" || !COMMAND_NAME.test(details.alias) ||
        !ALIAS_SOURCES.includes(details.alias_source) || !ALIAS_SOURCES.includes(details.claude_alias_source) ||
        (details.claude_alias !== null && (typeof details.claude_alias !== "string" || !COMMAND_NAME.test(details.claude_alias))) ||
        !UUID.test(details.thread_id) || details.thread_id === sessionId || !Object.hasOwn(MODES, details.mode) ||
        typeof details.offer_return !== "boolean" || typeof details.copy !== "boolean" ||
        details.error) {
      return display(`Claudexx: ${typeof details.error === "string" ? details.error : "could not prepare the transfer."}`);
    }
    const command = `${details.alias} resume ${details.thread_id}`;
    const copied = await copyCommand($, command, details.copy);
    const clipboard = copied ? "Copied" : details.copy ? "Manual copy needed" : "Skipped";
    const nextStep = copied ? "Paste the command in another terminal tab and press Enter."
      : "Copy the command above, paste it in another terminal tab and press Enter.";
    return display([
      "✓ Claudexx — Transfer ready", "",
      `Context: ${MODES[details.mode]}`,
      `Codex: ${details.alias} (${details.alias_source})`,
      `Claude: ${details.claude_alias ?? "No resume alias"} (${details.claude_alias_source})`,
      `Return: ${details.offer_return ? "On demand via /to-claude" : "Not offered"}`,
      `Clipboard: ${clipboard}`, "", command, "", nextStep,
      "If Codex asks which working directory to use, choose Use session directory.",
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
    $.ui.status("Claudexx — Preparing return from Codex");
    const result = await $.process.run([`${$.plugin.root}/bin/codexp`, "_mod-return"], {
      cwd: $.plugin.root,
      stdin: JSON.stringify({ session_id: sessionId, command_args: event.args }),
      timeoutMs: 120000,
    });
    const details = JSON.parse(result.stdout);
    if (result.exitCode !== 0 || details.error) return display(`Claudexx: ${details.error || "could not prepare the return."}`);
    if (details.empty) return display("Claudexx — No new eligible Codex evidence.");
    if (!details.available) return display(`Claudexx — The Claude transcript is unavailable. The return remains available locally.\n\n${details.lookup}`);
    const copied = details.command && await copyCommand($, details.command, details.copy_return);
    return display([
      "✓ Claudexx — Return ready",
      ...(details.command ? ["", ...(copied ? ["Resume command copied."] : []), details.command]
        : ["", "Set the Claude alias to generate a shell command for a closed tab."]),
      "", "If the original Claude tab is open, submit this line there instead:", "", details.receipt,
    ].join("\n"));
  } catch {
    return display("Claudexx: could not prepare the linked return. Close the Codex session and retry.");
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

async function startSession($, event, next) {
  try {
    await $.command.register({
      name: "to-codex",
      description: "Prepare this Claude Code session to open in Codex",
      argumentHint: "[--codex-alias alias] [--claude-alias alias] [--deep | --standard | --light | --max]",
      isTerminalOnly: true,
    });
  } catch {
    $.ui.log("Claudexx could not register /to-codex. Check whether another component owns the name.");
  }
  try {
    await $.command.register({ name: "to-claude", description: "Prepare new evidence from a linked Codex session",
      argumentHint: "[Codex UUID] [--copy-return]", isTerminalOnly: true });
  } catch {
    $.ui.log("Claudexx could not register /to-claude. Check whether another component owns the name.");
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
  on("session.start", startSession);
  on("command.run", { command: "to-codex" }, runOwnedCommand).catch(commandFailed);
  on("command.run", { command: "claudexx:to-codex" }, runOwnedCommand).catch(commandFailed);
  on("command.run", { command: "to-claude" }, runOwnedCommand).catch(commandFailed);
}
