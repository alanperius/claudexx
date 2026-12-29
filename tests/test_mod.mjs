import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { appendFileSync, chmodSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { register } from "../plugins/claudexx/hooks/register.js";

const root = fileURLToPath(new URL("../plugins/claudexx/", import.meta.url)).replace(/\/$/, "");
const pluginId = "claudexx@claudexx-marketplace";
const sid = "a0000000-0000-4000-8000-000000000001";
const destination = "b0000000-0000-4000-8000-000000000001";
const fakeServer = `
const fs = require('fs');
const rl = require('readline').createInterface({ input: process.stdin });
if (process.argv[2] !== 'app-server') process.exit(1);
const file = process.env.CODEX_HOME + '/fake-thread.json';
const thread = { id: '${destination}', status: { type: 'notLoaded' } };
rl.on('line', (line) => {
  const { id, method, params } = JSON.parse(line);
  if (id === undefined) return;
  let result = {};
  if (method === 'thread/start') result = { thread };
  if (method === 'config/read') result = { config: { model_context_window: 50000 } };
  if (method === 'thread/inject_items') fs.writeFileSync(file, JSON.stringify(params.items));
  if (method === 'thread/read' || method === 'thread/resume') {
    if (process.env.FIXTURE_UNVERIFIED || !fs.existsSync(file)) { console.log(JSON.stringify({ id, error: { message: 'Unavailable' } })); return; }
    result = { thread };
    if (method === 'thread/read' && fs.existsSync(process.env.CODEX_HOME + '/remove-after-read')) {
      fs.unlinkSync(file);
    }
  }
  console.log(JSON.stringify({ id, result }));
});
`;

function harness(t, opts = {}) {
  const tmp = realpathSync(mkdtempSync(join(tmpdir(), "claudexx-mod-test-")));
  t.after(() => rmSync(tmp, { recursive: true, force: true }));
  const home = join(tmp, "home");
  const profile = join(home, "isolated-profile");
  const folder = join(profile, "projects", "-one-opening-folder");
  mkdirSync(folder, { recursive: true });
  const fakeBin = join(tmp, "bin");
  mkdirSync(fakeBin);
  mkdirSync(join(home, "codex"));
  const fakeCodex = join(fakeBin, "codex");
  writeFileSync(fakeCodex, `#!${process.execPath}\n${fakeServer}`);
  chmodSync(fakeCodex, 0o700);
  const paths = Array.from({ length: 10 }, (_, index) => {
    const uuid = `a0000000-0000-4000-8000-${String(index + 1).padStart(12, "0")}`;
    const path = join(folder, uuid + ".jsonl");
    writeFileSync(path, JSON.stringify({ sessionId: uuid, type: "user", uuid: "start",
      message: { role: "user", content: `synthetic fixture ${index}` }, cwd: tmp }) + "\n");
    return path;
  });
  // The macOS backend verifies its own copy. Never touch the host pasteboard.
  const board = join(tmp, "clipboard");
  for (const [name, body] of [
    ["pbcopy", 'cat > "$MOD_CLIPBOARD"'],
    ["pbpaste", 'test "$MOD_ACCEPT" = yes && cat "$MOD_CLIPBOARD"'],
  ]) {
    writeFileSync(join(fakeBin, name), "#!/bin/sh\n" + body + "\n", { mode: 0o700 });
  }
  const hooks = [];
  const taps = { commands: [], process: [], copies: [], logs: [], statuses: [], next: 0 };
  const { sessionId = sid, transcript = paths[0], copy = "accept", configuredAlias, isHosted = false } = opts;
  const engine = {
    plugin: { root: opts.pluginRoot ?? root, name: "claudexx" },
    command: {
      register: async (config) => {
        if (opts.otherOwner && config.name === "to-codex") throw new Error("Synthetic collision");
        taps.commands.push(config);
      },
      list: async () => [
        { name: "to-codex", source: "plugin", plugin: opts.otherOwner ?? pluginId },
        { name: "claudexx:to-codex", source: "plugin", plugin: "claudexx" },
        { name: "to-claude", source: "plugin", plugin: pluginId },
      ],
    },
    session: {
      id: async () => sessionId,
      info: async () => ({ transcriptPath: transcript, isHosted, promptId: opts.promptId }),
    },
    settings: { read: async (query) => {
      assert.deepEqual(query, { key: "pluginConfigs" });
      return { [pluginId]: { options: { claude_alias: configuredAlias, codex_alias: opts.defaultCodexAlias } } };
    } },
    process: { run: async (argv, options) => {
      taps.process.push({ argv, options });
      return opts.returnResult ?? { exitCode: 0 };
    }, spawn: async function* (options) {
      const { argv } = options;
      taps.process.push({ argv, options });
      if (opts.nativeClipboard !== undefined) {
        yield { stream: "stdout", text: JSON.stringify({
          alias: "codex", alias_source: "default", claude_alias: null, claude_alias_source: "default",
          thread_id: destination, mode: "max", offer_return: true, copy: true,
          transfer: "initial", excerpt_count: 1, clipboard_copied: opts.nativeClipboard,
          no_daemon: opts.noDaemon,
        }) + "\n" };
        return { code: 0 };
      }
      const { status, stdout, error } = spawnSync(argv[0], argv.slice(1), {
        cwd: options.cwd, encoding: "utf8", input: options.input,
        env: {
          MOD_CLIPBOARD: board, MOD_ACCEPT: copy === "accept" ? "yes" : "no",
          HOME: home, PATH: [fakeBin, process.env.PATH ?? "/usr/bin:/bin"].join(":"),
          ...(opts.missingProfile ? {} : { CLAUDE_CONFIG_DIR: opts.invalidProfile ? join(home, ".claude") : profile }),
          CODEXP_HOME: join(home, "state"), CODEX_HOME: join(home, "codex"),
          ...(opts.unverified ? { FIXTURE_UNVERIFIED: "1" } : {}),
        },
        timeout: 5000,
      });
      if (error) throw error;
      if (process.platform === "darwin" && readdirSync(tmp).includes("clipboard")) {
        taps.copies.push({ text: readFileSync(board, "utf8"), surface: "native" });
        unlinkSync(board);
      }
      const cut = Math.floor(stdout.length / 2);
      yield { stream: "stdout", text: stdout.slice(0, cut) };
      yield { stream: "stdout", text: stdout.slice(cut) };
      return { code: status };
    } },
    ui: {
      copy: async (request) => {
        taps.copies.push(request);
        if (copy === "throw") throw new Error("Synthetic clipboard failure");
        return { isCopied: copy === "accept" };
      },
      log: (text) => taps.logs.push(text),
      status: (text) => taps.statuses.push(text),
    },
  };
  register((name, matcher, run) => {
    const hook = { name, matcher: run ? matcher : {}, run: run ?? matcher };
    hooks.push(hook);
    return { catch: (handler) => { hook.fail = handler; } };
  });
  const next = () => { taps.next++; };
  return {
    taps, hooks, paths, home,
    start: () => hooks.find((hook) => hook.name === "session.start").run(engine, {}, next),
    event: (name, value) => hooks.find((hook) => hook.name === name).run(engine, value, next),
    run: (command, args = "", origin = "composer") => {
      const hook = hooks.find((item) => item.name === "command.run" && item.matcher.command === command);
      return hook?.run(engine, { command, args, origin: { kind: origin } }, next);
    },
    fail: (command) => hooks.find((hook) => hook.matcher.command === command)
      .fail(engine, { command }, next),
  };
}

test("registers ordinary terminal commands with exact command matchers", async (t) => {
  const { start, run, taps, hooks } = harness(t);
  await start();
  assert.equal(taps.commands[0].name, "to-codex");
  assert.equal(taps.commands[0].isTerminalOnly, true);
  assert.equal(Object.hasOwn(taps.commands[0], "immediate"), false);
  assert.equal(taps.next, 1);
  assert.deepEqual(hooks.map((h) => h.name), ["session.start", "command.run", "command.run", "command.run", "turn.start", "turn.complete"]);
  assert.equal(await run("unrelated"), undefined);
  assert.equal(taps.process.length, 0);
});

test("reports only a matched main-conversation failure to the private backend", async (t) => {
  const promptId = "synthetic-prompt-id";
  const { event, taps, paths } = harness(t, { promptId });
  await event("turn.start", { turnId: "main" });
  await event("turn.start", { turnId: "subagent", agentId: "agent" });
  await event("turn.complete", { turnId: "subagent", agentId: "agent", reason: "error" });
  await event("turn.complete", { turnId: "older", reason: "aborted" });
  assert.equal(taps.process.length, 0);
  await event("turn.complete", { turnId: "main", reason: "aborted" });
  assert.equal(taps.process.length, 1);
  assert.equal(taps.process[0].argv[1], "_plugin-return-stop");
  assert.deepEqual(JSON.parse(taps.process[0].options.stdin), {
    hook_event_name: "Interrupt", session_id: sid, prompt_id: promptId, transcript_path: paths[0],
  });
  await event("turn.complete", { turnId: "main", reason: "error" });
  await event("turn.start", { turnId: "next" });
  await event("turn.complete", { turnId: "next", reason: "answer" });
  assert.equal(taps.process.length, 1);
});

test("passes Windows plugin paths to Python as one argument", async (t) => {
  const pluginRoot = String.raw`D:\Agent Tests\R&D résumé's cache`;
  const { event, run, taps } = harness(t, { pluginRoot, promptId: "synthetic-prompt" });
  await run("to-claude");
  await event("turn.start", { turnId: "main" });
  await event("turn.complete", { turnId: "main", reason: "aborted" });
  assert.deepEqual(taps.process.map(({ argv }) => argv), [
    ["python3", "-I", "-B", `${pluginRoot}/bin/codexp.py`, "_mod-return"],
    ["python3", "-I", "-B", `${pluginRoot}/bin/codexp.py`, "_plugin-return-stop"],
  ]);
});

test("a registration error with an existing Claudexx command does not imply another owner", async (t) => {
  const { start, run, taps } = harness(t, { otherOwner: pluginId });
  await start();
  assert.equal(taps.logs.length, 1);
  assert.match(taps.logs[0], /already lists/);
  assert.doesNotMatch(taps.logs[0], /another component/);
  assert.match((await run("to-codex", "--no-copy")).text, /Transfer ready/);
});

test("keeps a conflicting /to-codex owned by its original plugin", async (t) => {
  const { start, run, fail, taps } = harness(t, { otherOwner: "other-plugin" });
  await start();
  await run("to-codex");
  assert.deepEqual(taps.commands.map((command) => command.name), ["to-claude"]);
  assert.equal(taps.next, 2);
  assert.equal(taps.logs.length, 1);
  assert.match(taps.logs[0], /another component/);
  assert.equal(taps.process.length, 0);
  assert.equal(taps.copies.length, 0);
  assert.equal(await fail("to-codex"), undefined);
  assert.equal(taps.next, 3);
});

test("a host error for our own command stays local and leaves the clipboard untouched", async (t) => {
  const { fail, taps } = harness(t);
  const result = await fail("to-codex");
  assert.equal(result.isTextDisplayOnly, true);
  assert.match(result.text, /could not finish/);
  assert.equal(taps.next, 0);
  assert.equal(taps.copies.length, 0);
});

test("displays and copies exactly one launch command for the active UUID, among ten in one folder", async (t) => {
  const { run, taps } = harness(t, { configuredAlias: "synthetic-alias" });
  const answer = await run("to-codex");
  assert.deepEqual(Object.keys(answer).sort(), ["isTextDisplayOnly", "text"]);
  assert.equal(answer.isTextDisplayOnly, true);
  assert.equal(taps.next, 0);
  assert.equal(taps.process.length, 1);
  assert.deepEqual(taps.process[0].argv, [join(root, "bin/codexp"), "_mod-command"]);
  assert.equal(taps.copies.length, 1);
  const { text } = taps.copies[0];
  assert.equal(taps.copies[0].surface, process.platform === "darwin" ? "native" : "terminal");
  assert.equal(text.includes("\n"), false);
  assert.ok(answer.text.split("\n").includes(text));
  assert.deepEqual(answer.text.split("\n").slice(0, 6), [
    "✓ Claudexx — Transfer ready", "", "Context: Maximum", "Clipboard: Copied", "", text,
  ]);
  assert.match(answer.text, /Codex: codex \(default\)\nClaude: synthetic-alias \(configured\)\nReturn: On demand via \/to-claude/);
  assert.equal(text, `codex resume ${destination}`);
  assert.ok(taps.statuses.some((status) => status?.includes("Processing") || status?.includes("Ingesting")));
  assert.equal(taps.statuses.at(-1), undefined);
  assert.equal(answer.text.includes("synthetic fixture"), false);
});

for (const copy of ["deny", "throw"]) {
  test(`keeps the command visible when clipboard ${copy}`, async (t) => {
    const { run, taps } = harness(t, { copy });
    const { text } = await run("to-codex", "--claude-alias fictional-claude");
    assert.match(text, /Claude: fictional-claude \(specified\)/);
    assert.match(text, /Clipboard: Manual copy needed/);
    assert.match(text, /Copy the full line above/);
    assert.equal(taps.copies[0].text, `codex resume ${destination}`);
    assert.ok(text.split("\n").includes(taps.copies[0].text));
  });
}

test("uses the native clipboard result without asking the terminal to copy again", async (t) => {
  for (const nativeClipboard of [true, false]) {
    const { run, taps } = harness(t, { nativeClipboard });
    const { text } = await run("to-codex");
    assert.ok(text.includes(nativeClipboard ? "Clipboard: Copied" : "Clipboard: Manual copy needed"));
    assert.ok(text.split("\n").includes(`codex resume ${destination}`));
    assert.equal(taps.copies.length, 0);
  }
});

test("dispatches the namespaced command without next and keeps internal flags out of the resume command", async (t) => {
  const { run, taps } = harness(t, { configuredAlias: "unused-default" });
  const answer = await run("claudexx:to-codex", "--standard --no-copy --no-offer-return --claude-command custom --codex-alias team-codex --timings --quiet");
  assert.match(answer.text, /Context: Standard\nClipboard: Skipped/);
  assert.match(answer.text, /Copy the full line above/);
  assert.match(answer.text, /Codex: team-codex \(specified\)\nClaude: custom \(specified\)\nReturn: Not offered/);
  assert.ok(answer.text.split("\n").includes(`team-codex resume ${destination}`));
  assert.equal(answer.text.includes("--profile-dir"), false);
  assert.equal(answer.text.includes("unused-default"), false);
  assert.equal(taps.copies.length, 0);
  assert.equal(taps.process.length, 1);
  assert.equal(taps.next, 0);
});

test("reports independent alias resolution and preserves exactly the resume command", async (t) => {
  const { run, taps } = harness(t, { defaultCodexAlias: "market-codex", configuredAlias: "market-claude" });
  const cases = [
    ["", "market-codex", "configured", "market-claude", "configured"],
    ["--claude-alias fixture-claude", "market-codex", "saved", "fixture-claude", "specified"],
    ["", "market-codex", "saved", "fixture-claude", "saved"],
    ["--claude-alias fixture-claude", "market-codex", "saved", "fixture-claude", "specified"],
    ["--codex-alias fixture-codex", "fixture-codex", "specified", "fixture-claude", "saved"],
    ["--claude-alias other-claude", "fixture-codex", "saved", "other-claude", "specified"],
    ["", "fixture-codex", "saved", "other-claude", "saved"],
  ];
  for (const [args, codex, codexSource, claude, claudeSource] of cases) {
    const output = await run("to-codex", args);
    const lines = output.text.split("\n");
    assert.equal(JSON.parse(taps.process.at(-1).options.input).command_args, args);
    assert.ok(lines.includes(`Codex: ${codex} (${codexSource})`), output.text);
    assert.ok(lines.includes(`Claude: ${claude} (${claudeSource})`), output.text);
    assert.ok(lines.includes(`${codex} resume ${destination}`), output.text);
    assert.equal(taps.copies.at(-1).text, `${codex} resume ${destination}`);
  }
  const bad = await run("to-codex", "--codex-alias 'codex; arbitrary'");
  assert.match(bad.text, /single alias/);
  assert.equal(taps.copies.length, cases.length);
});

test("keeps Codex default when only the Claude alias is supplied in a new binding", async (t) => {
  const { run, taps } = harness(t);
  const first = await run("to-codex", "--claude-alias fixture-claude");
  assert.match(first.text, /Codex: codex \(default\)\nClaude: fixture-claude \(specified\)/);
  assert.equal(taps.copies[0].text, `codex resume ${destination}`);
  const reopened = await run("to-codex");
  assert.match(reopened.text, /Codex: codex \(saved\)\nClaude: fixture-claude \(saved\)/);
});

test("reports the transferred excerpts and labels an existing tab only conditionally", async (t) => {
  const { run, taps, home } = harness(t);
  const first = await run("to-codex", "--no-copy");
  assert.match(first.text, /Direction: Claude → Codex\nTransfer: Initial\nExcerpts transferred: 1/);
  assert.doesNotMatch(first.text, /Already open/);
  const path = JSON.parse(taps.process[0].options.input).transcript_path;
  appendFileSync(path, JSON.stringify({ sessionId: sid, type: "user", uuid: "delta", parentUuid: "start",
    message: { role: "user", content: "Unique follow-up: write the export once." } }) + "\n");
  const second = await run("to-codex", "");
  assert.match(second.text, /Transfer: Incremental\nNew excerpts: 1/);
  assert.match(second.text, /Already working in the linked Codex tab/);
  assert.match(second.text, /If you closed it, paste the command/);
  const third = await run("to-codex", "");
  assert.match(third.text, /^Claudexx — No new excerpts sent/);
  assert.match(third.text, /Transfer: Existing link\nNew excerpts: 0/);
  const clip = { text: `codex resume ${destination}`, surface: process.platform === "darwin" ? "native" : "terminal" };
  assert.deepEqual(taps.copies, [clip, clip]);
  const profiles = join(home, "state", "profiles");
  const [profile] = readdirSync(profiles);
  const binding = join(profiles, profile, "sessions", sid, "binding.json");
  const state = JSON.parse(readFileSync(binding));
  state.unverified_deliveries = [{ records: [], instructions_version: 3 }];
  writeFileSync(binding, JSON.stringify(state));
  const uncertain = await run("to-codex", "--no-copy");
  assert.match(uncertain.text, /^Claudexx — Previous transfer unconfirmed/);
  assert.match(uncertain.text, /New excerpts: 0\nWarning: a previous delivery is unconfirmed/);
});

test("omitting the return offer does not save an unused Claude configuration", async (t) => {
  const { run } = harness(t, { configuredAlias: "market-claude" });
  const noReturn = await run("to-codex", "--no-offer-return");
  assert.match(noReturn.text, /Claude: No resume alias \(default\)\nReturn: Not offered/);
  const reopened = await run("to-codex");
  assert.match(reopened.text, /Claude: market-claude \(configured\)/);
  const saved = await run("to-codex", "--no-offer-return");
  assert.match(saved.text, /Claude: market-claude \(saved\)\nReturn: Not offered/);
});

test("refuses to emit a resume command if App Server cannot re-read the destination", async (t) => {
  const { run, taps } = harness(t, { unverified: true });
  const answer = await run("to-codex");
  assert.match(answer.text, /thread\/read/);
  assert.equal(answer.text.includes("resume "), false);
  assert.equal(taps.copies.length, 0);
});

test("does not migrate a linked session to an incompatible Codex home", async (t) => {
  const { run, taps, home } = harness(t);
  assert.ok((await run("to-codex")).text.includes(`codex resume ${destination}`));
  const answer = await run("to-codex", `--codex-alias other --codex-home '${join(home, "unrelated store")}'`);
  assert.match(answer.text, /different Codex home/);
  assert.equal(taps.copies.length, 1);
});

test("does not run background, SDK or remote requests", async (t) => {
  const { run, taps } = harness(t, { isHosted: true });
  for (const origin of ["sdk", "plugin", "bridge", "task-notification"]) {
    assert.match((await run("to-codex", "", origin)).text, /run this command directly/);
  }
  assert.match((await run("to-codex")).text, /saved transcript on this machine/);
  assert.equal(taps.process.length, 0);
  assert.equal(taps.copies.length, 0);
});

test("shows the profile setup instruction from the bridge and stops before copying", async (t) => {
  const { run, taps } = harness(t, { missingProfile: true });
  const result = await run("to-codex");
  assert.match(result.text, /Set CLAUDE_CONFIG_DIR to a separate Claude Code profile/);
  assert.equal(result.isTextDisplayOnly, true);
  assert.equal(taps.copies.length, 0);
  assert.equal(taps.statuses.at(-1), undefined);
});

test("shows a structured return diagnostic from a nonzero process without copying", async (t) => {
  const message = "Return preparation was interrupted. In the linked Claude tab, run /to-claude again to check the update.";
  const { run, taps } = harness(t, { returnResult: { exitCode: 1, stdout: JSON.stringify({ error: message }) } });
  const result = await run("to-claude");
  assert.equal(result.text, `Claudexx: ${message}`);
  assert.equal(result.isTextDisplayOnly, true);
  assert.equal(taps.copies.length, 0);
  assert.equal(taps.statuses.at(-1), undefined);
});

test("rejects mismatched UUIDs, default profiles and conflicting flags without clipboard writes", async (t) => {
  const wrongSession = harness(t, { sessionId: "a0000000-0000-4000-8000-000000000002" });
  assert.match((await wrongSession.run("to-codex")).text, /UUID e ao perfil autorizados/);
  assert.equal(wrongSession.taps.copies.length, 0);
  const wrongProfile = harness(t, { invalidProfile: true });
  assert.match((await wrongProfile.run("to-codex")).text, /outside the authorized boundary/);
  assert.equal(wrongProfile.taps.copies.length, 0);
  const conflict = harness(t);
  assert.match((await conflict.run("to-codex", "--light --max")).text, /um modo/);
  assert.equal(conflict.taps.copies.length, 0);
});

test("recovery accepts only a boolean flag and builds one literal resume command", async (t) => {
  for (const noDaemon of [true, false, " --remote bad", null, 1]) {
    const { run, taps } = harness(t, { nativeClipboard: true, noDaemon });
    const { text } = await run("to-codex");
    if (typeof noDaemon === "boolean") {
      const expected = `codex${noDaemon ? " --no-daemon" : ""} resume ${destination}`;
      assert.deepEqual(text.split("\n").filter(line => line.includes(destination)), [expected]);
    } else {
      assert.ok(!text.includes(destination) && !text.includes("--remote"));
    }
    assert.equal(taps.copies.length, 0);
  }
});

test("recovery is per request, preserves aliases and never edits the binding's UUID", async (t) => {
  const { run, taps } = harness(t);
  const first = await run("to-codex", "--codex-alias team-codex");
  const plain = `team-codex resume ${destination}`;
  assert.ok(first.text.split("\n").includes(plain));
  const recovery = await run("to-codex", "--no-daemon");
  if (process.platform !== "darwin") {
    assert.ok(!recovery.text.includes(destination));
    assert.equal(taps.copies.length, 1);
    return;
  }
  const embedded = `team-codex --no-daemon resume ${destination}`;
  assert.ok(recovery.text.split("\n").includes(embedded));
  assert.match(recovery.text, /Finish the Codex turn/);
  assert.match((await run("to-codex", "--no-daemon --no-copy")).text, /Clipboard: Skipped/);
  assert.ok((await run("to-codex")).text.split("\n").includes(plain));
  assert.deepEqual(taps.copies.map(copy => copy.text), [plain, embedded, plain]);
});

test("preview and Doctor are local, display-only and leave no binding, thread or clipboard", async (t) => {
  const { run, taps, home } = harness(t);
  const initial = readdirSync(home, { recursive: true }).sort();
  const report = await run("to-codex", "--preview");
  assert.match(report.text, /Offline sample: 1 excerpts/);
  assert.match(report.text, /No context transferred/);
  assert.ok(report.isTextDisplayOnly);
  const doctor = await run("to-codex", "--doctor");
  assert.match(doctor.text, /Claudexx Doctor/);
  for (const result of [report, doctor]) {
    assert.ok(!result.text.includes(home));
    assert.ok(!result.text.includes("synthetic fixture"));
    assert.ok(!result.text.includes(sid));
  }
  assert.equal(taps.copies.length, 0);
  assert.equal(taps.next, 0);
  assert.deepEqual(readdirSync(home, { recursive: true }).sort(), initial);
  await run("to-codex", "--no-copy");
  const second = await run("to-codex", "--preview");
  assert.match(second.text, /Existing link/);
  assert.match(second.text, /New visible rows: 0/);
  assert.equal(taps.copies.length, 0);
});

test("a fork keeps the old verified resume line without forwarding or moving the link", async (t) => {
  const options = {};
  const { run, taps, paths, home } = harness(t, options);
  const command = "team-codex resume " + destination;
  forkRecord(paths[0], "first");
  assert.ok((await run("to-codex", "--codex-alias team-codex --no-copy")).text.includes(command));
  const profiles = join(home, "state", "profiles");
  const link = join(profiles, readdirSync(profiles)[0], "sessions", sid, "binding.json");
  const thread = join(home, "codex", "fake-thread.json");
  const saved = [link, thread].map(path => readFileSync(path));
  forkRecord(paths[0], "other");
  const { text } = await run("to-codex");
  assert.match(text, /active conversation branch changed/);
  assert.match(text, /Last recorded sync: Claude → Codex, [0-9-]+ [0-9:]+ UTC/);
  assert.match(text, /Check the project and last shared decision/);
  assert.match(text, /Previous session available/);
  assert.match(text, /No new context was sent/);
  assert.doesNotMatch(text, /Transfer ready|Fictional path/);
  assert.ok(text.split("\n").includes(command));
  assert.deepEqual(taps.copies.map(copy => copy.text), [command]);
  const again = await run("claudexx:to-codex", "--no-copy");
  assert.ok(again.text.split("\n").includes(command));
  assert.match(again.text, /Clipboard: Skipped/);
  assert.doesNotMatch((await run("to-codex", "--codex-alias unrelated")).text, / resume /);
  options.unverified = true;
  assert.doesNotMatch((await run("to-codex")).text, / resume /);
  assert.equal(taps.copies.length, 1);
  assert.deepEqual([link, thread].map(path => readFileSync(path)), saved);
});

function forkRecord(path, uuid) {
  appendFileSync(path, JSON.stringify({ sessionId: sid, type: "user", uuid, parentUuid: "start",
    message: { role: "user", content: "Fictional path " + uuid } }) + "\n");
}

test("linked metadata and a valid compaction keep the original destination and alias", async (t) => {
  const { run, paths, home } = harness(t);
  const initial = await run("to-codex", "--no-copy --claude-alias fixture-claude");
  assert.match(initial.text, /Transfer ready/);
  const rows = [
    { type: "user", isMeta: true, uuid: "reload", parentUuid: "start", message: { content: "plugin reload canary" } },
    { type: "system", subtype: "compact_boundary", uuid: "compact", logicalParentUuid: "reload" },
    { type: "user", uuid: "more", parentUuid: "compact", message: { content: "Goal: check the draft." } },
  ];
  for (const row of rows) appendFileSync(paths[0], JSON.stringify({ sessionId: sid, ...row }) + "\n");
  const { text } = await run("to-codex", "--no-copy");
  assert.match(text, /Transfer ready/);
  assert.match(text, /Claude: fixture-claude/);
  assert.ok(text.split("\n").includes("codex resume " + destination));
  const packet = readFileSync(join(home, "codex", "fake-thread.json"), "utf8");
  assert.match(packet, /Goal: check the draft/);
  assert.doesNotMatch(packet, /plugin reload canary|synthetic fixture/);
});

test("an automatic compact with a filtered tail sends the new path once to the same UUID", async (t) => {
  const { run, paths, home } = harness(t);
  const origin = JSON.parse(readFileSync(paths[0], "utf8"));
  writeFileSync(paths[0], JSON.stringify({ ...origin, parentUuid: null }) + "\n");
  const first = await run("to-codex", "--no-copy");
  assert.match(first.text, /Transfer ready/);
  const rows = [
    { type: "user", uuid: "h", parentUuid: "start", message: { content: "Project: Linden." } },
    { type: "user", uuid: "sibling", parentUuid: "h", message: { content: "Unrelated sibling fixture." } },
    { type: "assistant", uuid: "t", parentUuid: "h", message: { content: "Confirmed delta for Linden." } },
    { type: "system", uuid: "b", parentUuid: null, logicalParentUuid: "omitted", subtype: "compact_boundary",
      compactMetadata: { trigger: "auto",
        preservedSegment: { headUuid: "h", tailUuid: "t", anchorUuid: "a" },
        preservedMessages: { anchorUuid: "a", uuids: ["h", "sibling", "t"],
          allUuids: ["h", "sibling", "t", "omitted"] } } },
    { type: "user", uuid: "a", parentUuid: "b", isCompactSummary: true, message: { content: "Summary." } },
    { type: "user", uuid: "new", parentUuid: "a", message: { content: "Recent task: check the draft." } },
  ];
  for (const row of rows) appendFileSync(paths[0], JSON.stringify({ sessionId: sid, ...row }) + "\n");
  const thread = join(home, "codex", "fake-thread.json");
  const saved = readFileSync(thread);
  assert.match((await run("to-codex", "--preview")).text, /No context transferred/);
  assert.deepEqual(readFileSync(thread), saved);
  const update = await run("to-codex");
  assert.match(update.text, /Transfer ready/);
  assert.ok(update.text.split("\n").includes("codex resume " + destination));
  const packet = readFileSync(thread, "utf8");
  assert.match(packet, /Confirmed delta for Linden/);
  assert.match(packet, /Recent task: check the draft/);
  assert.doesNotMatch(packet, /Unrelated sibling fixture|synthetic fixture/);
  assert.match((await run("to-codex", "--no-copy")).text, /No new excerpts/);
  assert.equal(readFileSync(thread, "utf8"), packet);
});

test("a missing link blocks sync until the original path is proven, then sends only the delta", async (t) => {
  const { run, taps, paths, home } = harness(t);
  const append = (row) => appendFileSync(paths[0], JSON.stringify({ sessionId: sid, ...row }) + "\n");
  forkRecord(paths[0], "old");
  assert.match((await run("to-codex", "--no-copy")).text, /Transfer ready/);
  const profiles = join(home, "state", "profiles");
  const link = join(profiles, readdirSync(profiles)[0], "sessions", sid, "binding.json");
  const thread = join(home, "codex", "fake-thread.json");
  const before = [link, thread].map(path => readFileSync(path));
  append({ type: "system", subtype: "compact_boundary", uuid: "boundary", logicalParentUuid: "missing" });
  append({ type: "user", uuid: "fresh", parentUuid: "boundary",
    message: { content: "Goal: check the second checkpoint." } });
  const preview = await run("to-codex", "--preview");
  assert.match(preview.text, /Could not verify the conversation path/);
  assert.doesNotMatch(preview.text, / resume /);
  const blocked = await run("to-codex");
  assert.match(blocked.text, /Could not verify the conversation path/);
  assert.match(blocked.text, /No new context was sent/);
  assert.doesNotMatch(blocked.text, /branch changed|Transfer ready|second checkpoint/);
  assert.deepEqual(taps.copies.map(copy => copy.text), ["codex resume " + destination]);
  assert.deepEqual([link, thread].map(path => readFileSync(path)), before);

  // The missing parent appears as a metadata row without changing the leaf.
  append({ type: "system", uuid: "missing", parentUuid: "old" });
  const recovered = await run("to-codex", "--no-copy");
  assert.match(recovered.text, /Transfer ready/);
  assert.ok(recovered.text.split("\n").includes("codex resume " + destination));
  const delta = readFileSync(thread, "utf8");
  assert.match(delta, /second checkpoint/);
  assert.doesNotMatch(delta, /Fictional path old|synthetic fixture/);
  assert.match((await run("to-codex", "--no-copy")).text, /No new excerpts/);
  assert.equal(taps.copies.length, 1);
});

test("shared folder instructions never supply project evidence to the plugin", async (t) => {
  const { run, paths, home } = harness(t);
  const shared = join(home, "..");
  const instructions = join(shared, "AGENTS.md");
  writeFileSync(instructions, "Other fictional project: Marigold.");
  const messages = ["Goal: design Orchid.", "Decision: use Ash.", "Projeto: Orquídea",
    "Decidimos usar Cedro.", "ok", "ok", "ok", "ok", "ok"];
  let parentUuid = "start";
  for (const [i, content] of messages.entries()) {
    const uuid = "msg" + i;
    appendFileSync(paths[0], JSON.stringify({ sessionId: sid, type: "user", uuid, parentUuid,
      message: { content } }) + "\n");
    parentUuid = uuid;
  }
  assert.match((await run("to-codex", "--no-copy")).text, /Transfer ready/);
  const packet = JSON.parse(readFileSync(join(home, "codex", "fake-thread.json"), "utf8"));
  const text = packet.find(entry => entry.role === "assistant").content[0].text;
  assert.match(text, /task\/author unknown/);
  assert.match(text, /Goal: design Orchid[\s\S]+Projeto: Orquídea[\s\S]+Decidimos usar Cedro/);
  assert.doesNotMatch(text, /current=|Marigold|synthetic fixture 1/);
  assert.equal(readFileSync(instructions, "utf8"), "Other fictional project: Marigold.");
});

test("a changed delivery digest never authorizes a previous-session command", async (t) => {
  const { run, taps, paths, home } = harness(t);
  forkRecord(paths[0], "old");
  await run("to-codex", "--no-copy");
  const profiles = join(home, "state", "profiles");
  const path = join(profiles, readdirSync(profiles)[0], "sessions", sid, "binding.json");
  const link = JSON.parse(readFileSync(path));
  link.delivered["1"] = "0".repeat(64);
  writeFileSync(path, JSON.stringify(link));
  forkRecord(paths[0], "other");
  const { text } = await run("to-codex");
  assert.match(text, /tracked excerpts could not be verified/);
  assert.doesNotMatch(text, / resume |Previous session available|Transfer ready/);
  assert.equal(taps.copies.length, 0);
});

test("replaced history cannot offer the previous UUID", async (t) => {
  const { run, taps, paths } = harness(t, { copy: "deny" });
  await run("to-codex", "--no-copy");
  writeFileSync(paths[0], readFileSync(paths[0], "utf8").replace("fixture 0", "fixture 1"));
  const { text } = await run("to-codex");
  assert.match(text, /source no longer matches preserved history/);
  assert.doesNotMatch(text, / resume /);
  assert.equal(taps.copies.length, 0);
});

test("a verified fork keeps the previous UUID visible even if copying fails", async (t) => {
  const { run, taps, paths } = harness(t, { copy: "deny" });
  forkRecord(paths[0], "old");
  await run("to-codex", "--no-copy");
  forkRecord(paths[0], "new");
  const { text } = await run("to-codex");
  assert.match(text, /No new context was sent/);
  assert.match(text, /Clipboard: Manual copy needed/);
  assert.ok(text.split("\n").includes("codex resume " + destination));
  assert.equal(taps.copies.length, 1);
});

test("recovery requires the same home, task, profile, unique link and intact delivery state", async (t) => {
  const { run, taps, paths, home } = harness(t);
  forkRecord(paths[0], "old");
  await run("to-codex", "--no-copy");
  const profiles = join(home, "state", "profiles");
  const sessions = join(profiles, readdirSync(profiles)[0], "sessions");
  const binding = join(sessions, sid, "binding.json");
  const saved = JSON.parse(readFileSync(binding));
  forkRecord(paths[0], "new");
  assert.match((await run("to-codex", "--no-copy")).text, /Previous session available/);
  for (const change of [{ task_id: destination }, { origin_profile: home }, { thread_id: sid },
    { codex_home: join(home, "other") }, { pending_injection: { uncertain: true } }]) {
    writeFileSync(binding, JSON.stringify({ ...saved, ...change }));
    assert.doesNotMatch((await run("to-codex")).text, / resume /);
  }
  writeFileSync(binding, JSON.stringify(saved));
  const other = "c0000000-0000-4000-8000-000000000001";
  mkdirSync(join(sessions, other), { mode: 0o700 });
  writeFileSync(join(sessions, other, "binding.json"), JSON.stringify({ ...saved, uuid: other }), { mode: 0o600 });
  assert.doesNotMatch((await run("to-codex")).text, / resume /);
  assert.equal(taps.copies.length, 0);
});

test("Pull shows the linked Claude command even for an empty or divergent return and only copies on request", async (t) => {
  const command = "my-claude --resume " + destination;
  for (const extra of [{ empty: true }, { resume_only: true, error: "History changed" },
    { current_session: true, record_count: 2 }]) {
    for (const copy_return of [true, false]) {
      const response = { ...extra, command, claude_id: destination, copy_return };
      const { run, taps } = harness(t, { returnResult: { exitCode: extra.error ? 1 : 0, stdout: JSON.stringify(response) } });
      const { text } = await run("to-claude", destination);
      assert.ok(text.split("\n").includes(command));
      if (extra.error) assert.match(text, /History changed.*No new update was queued/);
      assert.deepEqual(taps.copies.map(copy => copy.text), copy_return ? [command] : []);
    }
  }
});

test("Pull never copies an unexpected command with another Claude ID", async (t) => {
  const response = { resume_only: true, error: "History changed", copy_return: true,
    claude_id: destination, command: "my-claude --resume " + sid };
  const { run, taps } = harness(t, { returnResult: { exitCode: 1, stdout: JSON.stringify(response) } });
  assert.doesNotMatch((await run("to-claude")).text, /--resume/);
  assert.equal(taps.copies.length, 0);
});

test("a session that disappears during the history check cannot be copied", async (t) => {
  const { run, taps, paths, home } = harness(t);
  forkRecord(paths[0], "old");
  assert.match((await run("to-codex", "--no-copy")).text, /Transfer ready/);
  forkRecord(paths[0], "new");
  writeFileSync(join(home, "codex", "remove-after-read"), "");
  const answer = await run("to-codex");
  assert.doesNotMatch(answer.text, /Previous session available| resume /);
  assert.equal(taps.copies.length, 0);
});
