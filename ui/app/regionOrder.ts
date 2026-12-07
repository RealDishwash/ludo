import { getRegionOrder } from "./rpc";

// Settings ▸ Region order as the backend last described it, kept on the device.
// The backend's answer can take seconds: RomM's own order comes from the
// server, and the call waits behind whatever the backend is busy with (a
// library fetch, a restart). The pages paint this copy at once and take the
// fresh one when it comes; this device's own saves update it straight away.
const LS_KEY = 'romm:regionOrder';

export function cachedRegionOrder(): any | null {
  try { const raw = localStorage.getItem(LS_KEY); return raw ? JSON.parse(raw) : null; } catch { return null; }
}

function remember(r: any) {
  try { localStorage.setItem(LS_KEY, JSON.stringify(r)); } catch { /* ignore */ }
}

/** The backend's answer, remembered. A backend that hasn't reached RomM yet
 *  answers with no server order: the remembered one stands in for it. */
export async function loadRegionOrder(): Promise<any> {
  const r = await getRegionOrder();
  if (!r?.success) return r;
  const prev = cachedRegionOrder();
  if (!(r.server || []).length && (prev?.server || []).length) {
    r.server = prev.server;
    if (r.follow) r.order = [...prev.server, ...(r.order || []).filter((n: string) => !prev.server.includes(n))];
  }
  remember(r);
  return r;
}

/** A change saved from this device, reflected before the backend is asked again. */
export function rememberRegionOrderChange(patch: { follow?: boolean; order?: string[]; language?: string }) {
  const prev = cachedRegionOrder();
  if (!prev) return;
  remember({ ...prev, ...patch });
}
