// Which version of a multi-version game the page lists first and opens on.
// Plain functions, no imports, so the unit tests can load this file directly.

/** Settings ▸ Region order as ranks: lower-cased name → position. */
export function regionRanks(order: string[] | undefined | null): Record<string, number> {
  return Object.fromEntries((order || []).map((n, i) => [String(n).toLowerCase(), i]));
}

/** A version's rank: its best-ranked region ("USA, Europe" ranks as its better
 *  one). Regions missing from the order, and versions with none, go last. */
export function regionRank(region: string, ranks: Record<string, number>): number {
  const names = region.split(',').map((n) => n.trim().toLowerCase()).filter(Boolean);
  return Math.min(1e6, ...names.map((n) => ranks[n] ?? 1e5));
}

/** Siblings in region order. Stable, so equal ranks keep RomM's order. */
export function sortByRank<T>(items: T[], rank: (item: T) => number): T[] {
  return items.map((it, i) => [it, rank(it), i] as const)
    .sort((a, b) => a[1] - b[1] || a[2] - b[2]).map(([it]) => it);
}

/** The version the page opens on: the one last played (when it is still
 *  here), else the main one when it is here or nothing is, else the
 *  best-ranked version that is here. */
export function openingVersion(mainId: number, onDisk: number[], last: number,
  rank: (id: number) => number): number {
  if (last && onDisk.includes(last)) return last;
  if (!onDisk.length || onDisk.includes(mainId)) return mainId;
  return sortByRank(onDisk, rank)[0];
}
