/**
 * Reaching the backend from this shell.
 *
 * Decky's `callable` binds a name to a Python method on the plugin backend and
 * marshals positional args. The desktop backend mirrors that contract exactly,
 * so the call sites in the shared UI need no changes: POST /api/<method> with
 * {args: [...]}, reply {result} or {error}.
 *
 * Deliberately React-free and dependency-free, so the parts of this adapter
 * that only talk to the backend stay testable on their own.
 */
const RPC_BASE = "/api";

/**
 * Debug instrumentation (see debug.ts). In-flight calls are always counted —
 * a Map insert per call — so `waitIdle` can tell when the backend is quiet.
 * `fakes` only ever has entries while a debug session put them there.
 */
export type RpcFake = { result?: unknown; error?: string; delayMs?: number; hang?: boolean };
export const rpcDebug = {
  inflight: new Map<number, { method: string; since: number }>(),
  errors: [] as { method: string; error: string; at: number }[],
  fakes: new Map<string, RpcFake>(),
  // Called by debug.ts when fakes are cleared, to release hung calls.
  releases: new Set<() => void>(),
};
let _rpcSeq = 0;

async function _fakeReply(method: string, f: RpcFake, real: () => Promise<any>) {
  if (f.hang) {
    // Held until the fake is cleared, then answered for real.
    await new Promise<void>((r) => rpcDebug.releases.add(r));
    if (!rpcDebug.fakes.has(method)) return real();
  }
  if (f.delayMs) await new Promise((r) => setTimeout(r, f.delayMs));
  if (f.error !== undefined) throw new Error(f.error);
  if ("result" in f) return f.result;
  return real();
}

export function callable<A extends any[], R>(method: string) {
  const real = _callable<A, R>(method);
  return async (...args: A): Promise<R> => {
    const id = ++_rpcSeq;
    rpcDebug.inflight.set(id, { method, since: Date.now() });
    try {
      const f = rpcDebug.fakes.get(method);
      return f ? await _fakeReply(method, f, () => real(...args)) : await real(...args);
    } catch (e: any) {
      rpcDebug.errors.push({ method, error: String(e?.message ?? e), at: Date.now() });
      if (rpcDebug.errors.length > 50) rpcDebug.errors.shift();
      throw e;
    } finally {
      rpcDebug.inflight.delete(id);
    }
  };
}

function _callable<A extends any[], R>(method: string) {
  return async (...args: A): Promise<R> => {
    const res = await fetch(`${RPC_BASE}/${encodeURIComponent(method)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ args }),
    });
    if (!res.ok) {
      throw new Error(`${method}: HTTP ${res.status} ${res.statusText}`);
    }
    const payload = await res.json();
    if (payload && payload.error) throw new Error(String(payload.error));
    return payload.result as R;
  };
}

/**
 * Backend change nudges over one held-open request (see EventLog in
 * backend/server.py), shared by every subscriber in this window. `fn('*')`
 * after the channel recovers from an error or a backend restart, since nudges
 * may have been missed meanwhile. The request runs only while someone listens.
 */
const _eventSubs = new Set<(topic: string) => void>();
let _eventLoop = false;

async function _runEventLoop() {
  _eventLoop = true;
  let after = 0;
  let first = true;
  let broken = false;
  const emit = (t: string) => _eventSubs.forEach((fn) => { try { fn(t); } catch { /* not ours to fail */ } });
  while (_eventSubs.size) {
    try {
      const res = await fetch(`${RPC_BASE}/_events?after=${after}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const j = await res.json();
      const reset = !!j.reset || broken;
      after = Number(j.seq) || 0;
      broken = false;
      // The first answer replays whatever happened before we connected.
      if (first) { first = false; continue; }
      if (reset) { emit('*'); continue; }
      for (const t of j.topics || []) emit(String(t));
    } catch {
      broken = true;
      await new Promise((r) => setTimeout(r, 2000));
    }
  }
  _eventLoop = false;
}

export function subscribeEvents(fn: (topic: string) => void): () => void {
  _eventSubs.add(fn);
  if (!_eventLoop) _runEventLoop();
  return () => { _eventSubs.delete(fn); };
}
