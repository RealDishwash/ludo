// The version picker's order and opening choice (ui/app/versionOrder.ts).
import { test } from "node:test";
import assert from "node:assert/strict";
import { openingVersion, regionRank, regionRanks, sortByRank } from "../../ui/app/versionOrder.ts";

const ranks = regionRanks(["USA", "World", "Europe", "Japan", "France", "Germany"]);
const MAIN = 1, J = 2, F = 3, G = 4;
const region = { [MAIN]: "Europe", [J]: "Japan", [F]: "France", [G]: "Germany" };
const rank = (id) => regionRank(region[id] || "", ranks);

test("regions rank by Settings ▸ Region order, case-insensitively", () => {
  assert.equal(regionRank("japan", ranks), 3);
  assert.equal(regionRank("USA, Europe", ranks), 0, "a multi-region file takes its best region");
  assert.ok(regionRank("Korea", ranks) > regionRank("Germany", ranks), "unknown regions go last");
  assert.ok(regionRank("", ranks) > regionRank("Germany", ranks), "no region goes last");
});

test("siblings sort by region order, ties keep RomM's order", () => {
  assert.deepEqual(sortByRank([G, F, J], rank), [J, F, G]);
  const same = [{ id: "a", r: "Europe" }, { id: "b", r: "Europe" }];
  assert.deepEqual(sortByRank(same, (v) => regionRank(v.r, ranks)).map((v) => v.id), ["a", "b"]);
});

test("opens on the version last played, while it is still here", () => {
  assert.equal(openingVersion(MAIN, [MAIN, G], G, rank), G);
  assert.equal(openingVersion(MAIN, [MAIN], G, rank), MAIN, "a deleted last version is ignored");
});

test("otherwise on the main version when it is here or nothing is", () => {
  assert.equal(openingVersion(MAIN, [], 0, rank), MAIN);
  assert.equal(openingVersion(MAIN, [G, MAIN], 0, rank), MAIN);
});

test("otherwise on the best-ranked version that is here", () => {
  assert.equal(openingVersion(MAIN, [G, F], 0, rank), F);
  assert.equal(openingVersion(MAIN, [G, J, F], 0, rank), J);
});
