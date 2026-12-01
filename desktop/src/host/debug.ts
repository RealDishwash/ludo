// window.__ludo — a scripting surface for driving and inspecting the app.
//
// Loaded only when the shell runs with LUDO_DEBUG_PORT (main.cjs passes
// --ludo-debug, preload sets __ludoDebugFlag) or under the Vite dev server;
// main.tsx imports it dynamically, so a release build never runs it.
// tools/ludo-ctl.mjs calls into it over CDP, but it works the same typed into
// DevTools.
//
//   state()              route, focused element, in-flight RPCs, build stamp
//   press(...keys)       real controller input: up/down/left/right, a/b/x/y,
//                        start/select, lb/rb/lt/rt (through __rommGamepad)
//   go(route)            navigate, e.g. "/romm-sync-settings"
//   find(text)           focusable elements whose text contains `text`
//   focus(text) / activate(text)
//   waitIdle(opts)       resolves once no RPC, animation or focus move is
//                        pending for `quietMs`
//   call(method, ...a)   call a backend method directly
//   fake(method, spec)   override a backend method: {result}|{error}|
//                        {delayMs}|{hang:true}; fake() lists, unfake() clears
//   logs(sinceMs?)       captured console output and uncaught errors
//   served(path, text)   does the dev server's copy of a module contain text?
//                        (catches a stale HMR before trusting a screenshot)

import { callable, rpcDebug, type RpcFake } from "./rpc";
import { GamepadButtonId as B } from "./gamepad-buttons";
import { Navigation } from "./router";

declare const __LUDO_BUILD__: { commit: string; dirty: boolean; builtAt: string };

const BUTTONS: Record<string, number> = {
  a: B.OK, b: B.CANCEL, x: B.SECONDARY, y: B.OPTIONS,
  start: B.START, select: B.SELECT,
  lb: B.BUMPER_LEFT, rb: B.BUMPER_RIGHT, lt: B.TRIGGER_LEFT, rt: B.TRIGGER_RIGHT,
};
const DIRS = new Set(["up", "down", "left", "right"]);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// ── console capture ─────────────────────────────────────────────────────────
type LogLine = { at: number; level: string; msg: string };
const logBuf: LogLine[] = [];
function pushLog(level: string, parts: unknown[]) {
  const msg = parts.map((p) => {
    if (typeof p === "string") return p;
    if (p instanceof Error) return `${p.name}: ${p.message}\n${p.stack ?? ""}`;
    try { return JSON.stringify(p); } catch { return String(p); }
  }).join(" ");
  logBuf.push({ at: Date.now(), level, msg: msg.slice(0, 4000) });
  if (logBuf.length > 1000) logBuf.shift();
}
function captureConsole() {
  for (const level of ["log", "info", "warn", "error", "debug"] as const) {
    const orig = console[level].bind(console);
    console[level] = (...a: unknown[]) => { pushLog(level, a); orig(...a); };
  }
  window.addEventListener("error", (e) => pushLog("uncaught", [e.error ?? e.message]));
  window.addEventListener("unhandledrejection", (e) => pushLog("unhandled", [e.reason]));
}

// ── elements ────────────────────────────────────────────────────────────────
const FOCUSABLE = 'button, a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

function describe(el: Element | null) {
  if (!el || el === document.body) return null;
  const r = el.getBoundingClientRect();
  const text = ((el as HTMLElement).innerText ?? el.textContent ?? "").replace(/\s+/g, " ").trim();
  return {
    tag: el.tagName.toLowerCase(),
    navId: el.closest("[data-nav-id]")?.getAttribute("data-nav-id") ?? undefined,
    label: el.getAttribute("aria-label") ?? el.getAttribute("title") ?? undefined,
    text: text.slice(0, 120),
    rect: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) },
  };
}

function visible(el: Element) {
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && (el as HTMLElement).offsetParent !== null;
}

function matches(text: string) {
  const want = text.toLowerCase();
  return [...document.querySelectorAll(FOCUSABLE)].filter((el) => {
    if (!visible(el)) return false;
    const nav = el.closest("[data-nav-id]")?.getAttribute("data-nav-id") ?? "";
    const hay = `${nav} ${el.getAttribute("aria-label") ?? ""} ${(el as HTMLElement).innerText ?? ""}`;
    return hay.toLowerCase().includes(want);
  });
}

function pick(text: string) {
  const all = matches(text);
  if (!all.length) throw new Error(`no visible focusable element matches "${text}"`);
  // Prefer the tightest match: a button labelled "Save" over a row containing it.
  return all.sort((a, b) => ((a as HTMLElement).innerText?.length ?? 0) - ((b as HTMLElement).innerText?.length ?? 0))[0] as HTMLElement;
}

// ── idleness ────────────────────────────────────────────────────────────────
function busyReasons(): string[] {
  const why: string[] = [];
  for (const { method, since } of rpcDebug.inflight.values()) {
    why.push(`rpc ${method} (${Date.now() - since}ms)`);
  }
  for (const a of document.getAnimations()) {
    if (a.playState !== "running") continue;
    const t = a.effect?.getComputedTiming();
    if (!t || t.iterations === Infinity || t.endTime === Infinity) continue; // spinners, ambient loops
    why.push(`animation ${(a as any).animationName ?? (a as any).transitionProperty ?? a.id ?? "?"}`);
  }
  const pendingImg = [...document.images].filter((i) => !i.complete && visible(i)).length;
  if (pendingImg) why.push(`${pendingImg} image(s) loading`);
  return why;
}

let lastFocusChange = Date.now();
document.addEventListener("focusin", () => { lastFocusChange = Date.now(); }, true);

async function waitIdle(opts: { quietMs?: number; timeoutMs?: number; ignoreRpc?: string[] } = {}) {
  const quietMs = opts.quietMs ?? 300;
  const timeoutMs = opts.timeoutMs ?? 15000;
  const ignore = new Set(opts.ignoreRpc ?? []);
  const start = Date.now();
  let quietSince = 0;
  for (;;) {
    const why = busyReasons().filter((w) => !(w.startsWith("rpc ") && ignore.has(w.split(" ")[1])));
    if (Date.now() - lastFocusChange < 120) why.push("focus moving");
    const now = Date.now();
    if (why.length) quietSince = 0;
    else if (!quietSince) quietSince = now;
    if (quietSince && now - quietSince >= quietMs) return { idle: true, ms: now - start };
    if (now - start > timeoutMs) return { idle: false, ms: now - start, busy: why };
    await sleep(50);
  }
}

// ── input ───────────────────────────────────────────────────────────────────
async function press(...keys: string[]) {
  const pad = (window as any).__rommGamepad;
  if (!pad) throw new Error("__rommGamepad not installed yet");
  for (const raw of keys) {
    const k = raw.toLowerCase();
    if (DIRS.has(k)) {
      pad.direction(k);
      await sleep(40);
      pad.direction(null);
    } else if (k in BUTTONS) {
      pad.button(BUTTONS[k], true);
      await sleep(40);
      pad.button(BUTTONS[k], false);
    } else {
      throw new Error(`unknown key "${raw}" (use ${[...DIRS, ...Object.keys(BUTTONS)].join(", ")})`);
    }
    await sleep(110);
  }
  return describe(document.activeElement);
}

// ── fakes ───────────────────────────────────────────────────────────────────
function fake(method?: string, spec?: RpcFake) {
  if (method && spec) rpcDebug.fakes.set(method, spec);
  return Object.fromEntries(rpcDebug.fakes);
}
function unfake(method?: string) {
  if (method) rpcDebug.fakes.delete(method);
  else rpcDebug.fakes.clear();
  const held = [...rpcDebug.releases];
  rpcDebug.releases.clear();
  held.forEach((r) => r());
  return Object.fromEntries(rpcDebug.fakes);
}

// ── assembled ───────────────────────────────────────────────────────────────
export function installDebug() {
  captureConsole();
  const api = {
    build: __LUDO_BUILD__,
    loadedAt: new Date(performance.timeOrigin).toISOString(),
    state: () => ({
      build: __LUDO_BUILD__,
      loadedAt: new Date(performance.timeOrigin).toISOString(),
      route: window.location.pathname,
      focus: describe(document.activeElement),
      busy: busyReasons(),
      rpcErrors: rpcDebug.errors.slice(-10),
      fakes: Object.keys(Object.fromEntries(rpcDebug.fakes)),
      viewport: { w: innerWidth, h: innerHeight, dpr: devicePixelRatio },
    }),
    press,
    go: (route: string) => { Navigation.Navigate(route); return route; },
    find: (text: string) => matches(text).map(describe),
    focus: (text: string) => { const el = pick(text); el.focus(); el.scrollIntoView({ block: "nearest" }); return describe(el); },
    activate: async (text: string) => { const el = pick(text); el.focus(); await sleep(50); return press("a"); },
    waitIdle,
    call: (method: string, ...args: any[]) => callable<any[], any>(method)(...args),
    fake,
    unfake,
    logs: (sinceMs = 60000) => logBuf.filter((l) => l.at >= Date.now() - sinceMs),
    served: async (path: string, text: string) => {
      const abs = path.startsWith("/") ? path : `${__LUDO_ROOT__}/${path}`;
      const res = await fetch(`/@fs${abs}?t=${Date.now()}`);
      if (!res.ok) return { ok: false, status: res.status, note: "not under the Vite dev server?" };
      return { ok: true, contains: (await res.text()).includes(text) };
    },
  };
  (window as any).__ludo = api;
  console.info(`[ludo-debug] window.__ludo ready (${__LUDO_BUILD__.commit}${__LUDO_BUILD__.dirty ? "+dirty" : ""})`);
}

declare const __LUDO_ROOT__: string;
