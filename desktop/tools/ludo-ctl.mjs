#!/usr/bin/env node
// ludo-ctl — drive a running Ludo window over the DevTools Protocol.
//
// Start Ludo with LUDO_DEBUG_PORT=9222 (or --remote-debugging-port=9222), then:
//
//   ludo-ctl state                    route, focus, busy reasons, build stamp
//   ludo-ctl press down down a        controller input, prints the new focus
//   ludo-ctl go /romm-sync-settings
//   ludo-ctl find "Save"              visible focusable elements matching text
//   ludo-ctl focus "Save" | activate "Save"
//   ludo-ctl wait [quietMs]           block until idle (RPCs, animations, focus)
//   ludo-ctl shot [file.png]          wait for idle, then screenshot
//   ludo-ctl call get_config          call a backend method; args parsed as JSON
//   ludo-ctl fake sync_status '{"hang":true}' | fake | unfake [method]
//   ludo-ctl logs [seconds]           captured console output (default 60s)
//   ludo-ctl blog [seconds] [--area BIOS] [--rpc get_config] [--level warning] [--grep text]
//                                     backend's structured log (debug.jsonl)
//   ludo-ctl dump                     backend state snapshot (secrets redacted)
//   ludo-ctl served ui/app/tiles.tsx "some new line"   stale-HMR check
//   ludo-ctl eval 'document.title'    anything else
//   ludo-ctl reload
//
// Options: --port N (default $LUDO_DEBUG_PORT or 9222), --host H (default
// 127.0.0.1), --json (raw JSON output). Exit code 1 on any error.

import { writeFileSync } from "node:fs";

const argv = process.argv.slice(2);
const opt = { port: process.env.LUDO_DEBUG_PORT || "9222", host: "127.0.0.1", json: false };
const rest = [];
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (a === "--port") opt.port = argv[++i];
  else if (a === "--host") opt.host = argv[++i];
  else if (a === "--json") opt.json = true;
  else if (["--area", "--rpc", "--level", "--grep", "--limit"].includes(a)) opt[a.slice(2)] = argv[++i];
  else rest.push(a);
}
const [cmd, ...args] = rest;

function die(msg) { console.error(`ludo-ctl: ${msg}`); process.exit(1); }
if (!cmd || cmd === "help" || cmd === "-h" || cmd === "--help") {
  console.log((await import("node:fs")).readFileSync(new URL(import.meta.url), "utf8")
    .split("\n").slice(1).filter((l) => l.startsWith("//")).map((l) => l.slice(3)).join("\n"));
  process.exit(0);
}

const jsonish = (s) => { try { return JSON.parse(s); } catch { return s; } };

// ── CDP plumbing ────────────────────────────────────────────────────────────
async function connect() {
  let targets;
  try {
    targets = await (await fetch(`http://${opt.host}:${opt.port}/json/list`)).json();
  } catch {
    die(`nothing listening on ${opt.host}:${opt.port} — start Ludo with LUDO_DEBUG_PORT=${opt.port}`);
  }
  const page = targets.find((t) => t.type === "page" && !t.url.startsWith("devtools://"));
  if (!page) die("no page target found");
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = () => rej(new Error("websocket failed")); });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    const p = pending.get(msg.id);
    if (!p) return;
    pending.delete(msg.id);
    msg.error ? p.rej(new Error(msg.error.message)) : p.res(msg.result);
  };
  const send = (method, params = {}) => new Promise((res, rej) => {
    pending.set(++id, { res, rej });
    ws.send(JSON.stringify({ id, method, params }));
  });
  return { send, close: () => ws.close() };
}

async function evaluate(cdp, expression) {
  const r = await cdp.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) {
    const d = r.exceptionDetails;
    throw new Error(d.exception?.description?.split("\n")[0] ?? d.text);
  }
  return r.result.value;
}

// Call window.__ludo.<fn>(...args) with JSON-safe arguments.
async function ludo(cdp, fn, ...fargs) {
  const ready = await evaluate(cdp, "!!window.__ludo");
  if (!ready) die("window.__ludo is missing — is this a debug run (LUDO_DEBUG_PORT or the dev server)?");
  return evaluate(cdp, `window.__ludo.${fn}(...${JSON.stringify(fargs)})`);
}

// ── output ──────────────────────────────────────────────────────────────────
function out(v) {
  if (v === undefined) return;
  if (opt.json || typeof v !== "object" || v === null) { console.log(typeof v === "string" ? v : JSON.stringify(v, null, 2)); return; }
  console.log(JSON.stringify(v, null, 2));
}
function fmtFocus(f) {
  if (!f) return "(nothing focused)";
  const name = f.navId ? `[${f.navId}] ` : "";
  return `${name}<${f.tag}> ${f.label ? `"${f.label}" ` : ""}${f.text ? `· ${f.text}` : ""}  @${f.rect.x},${f.rect.y} ${f.rect.w}x${f.rect.h}`;
}

// ── commands ────────────────────────────────────────────────────────────────
const cdp = await connect();
try {
  switch (cmd) {
    case "state": {
      const s = await ludo(cdp, "state");
      if (opt.json) { out(s); break; }
      console.log(`build   ${s.build.commit}${s.build.dirty ? "+dirty" : ""}  built ${s.build.builtAt}  loaded ${s.loadedAt}`);
      console.log(`route   ${s.route}`);
      console.log(`focus   ${fmtFocus(s.focus)}`);
      console.log(`busy    ${s.busy.length ? s.busy.join("; ") : "idle"}`);
      if (s.fakes.length) console.log(`fakes   ${s.fakes.join(", ")}`);
      for (const e of s.rpcErrors) console.log(`error   ${new Date(e.at).toISOString()} ${e.method}: ${e.error}`);
      break;
    }
    case "press": {
      if (!args.length) die("press what? e.g. press down a");
      const f = await ludo(cdp, "press", ...args);
      opt.json ? out(f) : console.log(fmtFocus(f));
      break;
    }
    case "go": out(await ludo(cdp, "go", args[0])); break;
    case "find": {
      const list = await ludo(cdp, "find", args.join(" "));
      opt.json ? out(list) : list.forEach((f, i) => console.log(`${i}  ${fmtFocus(f)}`));
      if (!list.length) process.exitCode = 1;
      break;
    }
    case "focus":
    case "activate": {
      const f = await ludo(cdp, cmd, args.join(" "));
      opt.json ? out(f) : console.log(fmtFocus(f));
      break;
    }
    case "wait": {
      const r = await ludo(cdp, "waitIdle", { quietMs: Number(args[0] ?? 300) });
      out(r);
      if (!r.idle) process.exitCode = 1;
      break;
    }
    case "shot": {
      const file = args[0] ?? "/tmp/ludo-shot.png";
      const w = await ludo(cdp, "waitIdle", {});
      if (!w.idle) console.error(`ludo-ctl: not idle after ${w.ms}ms (${w.busy.join("; ")}), shooting anyway`);
      const { data } = await cdp.send("Page.captureScreenshot", { format: "png" });
      writeFileSync(file, Buffer.from(data, "base64"));
      console.log(file);
      break;
    }
    case "call": out(await ludo(cdp, "call", args[0], ...args.slice(1).map(jsonish))); break;
    case "fake": out(await ludo(cdp, "fake", ...(args.length ? [args[0], jsonish(args[1] ?? "{}")] : []))); break;
    case "unfake": out(await ludo(cdp, "unfake", ...args)); break;
    case "logs": {
      const lines = await ludo(cdp, "logs", Number(args[0] ?? 60) * 1000);
      opt.json ? out(lines) : lines.forEach((l) => console.log(`${new Date(l.at).toISOString().slice(11, 23)} ${l.level.padEnd(9)} ${l.msg}`));
      break;
    }
    case "blog": {
      const since = Date.now() / 1000 - Number(args[0] ?? 300);
      const rows = await ludo(cdp, "call", "debug_log_tail", {
        since, limit: Number(opt.limit ?? 500), area: opt.area, rpc: opt.rpc, level: opt.level, grep: opt.grep,
      });
      if (opt.json) { out(rows); break; }
      for (const r of rows) {
        const tag = [r.area && `[${r.area}]`, r.rpc && `<${r.rpc}#${r.call}>`].filter(Boolean).join(" ");
        console.log(`${(r.time ?? "").slice(11)} ${(r.level ?? "").padEnd(7)} ${tag ? tag + " " : ""}${r.msg}`);
        if (r.exc) console.log(r.exc.replace(/^/gm, "    "));
      }
      break;
    }
    case "dump": out(await ludo(cdp, "call", "debug_dump_state")); break;
    case "served": {
      const r = await ludo(cdp, "served", args[0], args.slice(1).join(" "));
      out(r);
      if (!r.ok || !r.contains) process.exitCode = 1;
      break;
    }
    case "eval": out(await evaluate(cdp, args.join(" "))); break;
    case "reload": await cdp.send("Page.reload", {}); console.log("reloaded"); break;
    default: die(`unknown command "${cmd}" (try: ludo-ctl help)`);
  }
} catch (e) {
  console.error(`ludo-ctl: ${e.message}`);
  process.exitCode = 1;
} finally {
  cdp.close();
}
