import test from "node:test";
import assert from "node:assert/strict";
import { homeKey, prune, layoutRows, dropAllowed, moveGroup } from "./groups.js";

const git = (repo, o = {}) => ({ name: repo, branch: "main", ahead: 0, behind: 0, repo, linked: false, ...o });
const item = (id, i, home, o = {}) => ({ w: { id, machine: o.machine ?? null, folder: "/x" }, i, home, g: o.g ?? home });
const ids = (rows) => rows.map((r) => r.w.id);

test("homeKey uses machine and folder", () => {
  assert.equal(homeKey({ machine: "m", folder: "/a" }), '["m","/a"]');
  assert.equal(homeKey({}), "[null,null]");
});

test("six spaces in one checkout form one repo group", () => {
  const h = git("dbt");
  const rows = layoutRows([0, 1, 2, 3, 4, 5].map((n) => item(`s${n}`, n, h)), undefined);
  assert.ok(rows.every((r) => r.group.kind === "repo" && r.group.name === "dbt"));
  assert.equal(rows.filter((r) => r.group.first).length, 1);
  assert.equal(rows.filter((r) => r.group.last).length, 1);
});

test("main checkout comes before worktrees", () => {
  const wt = git("dbt", { linked: true });
  const rows = layoutRows([item("a", 0, wt), item("b", 1, git("dbt")), item("c", 2, wt)], undefined);
  assert.deepEqual(ids(rows), ["b", "a", "c"]);
});

test("custom group across two repos", () => {
  const data = { groups: [{ id: "g1", name: "Work" }], members: { a: "g1", c: "g1" } };
  const rows = layoutRows([item("a", 0, git("A")), item("b", 1, git("A")), item("c", 2, git("B"))], data);
  assert.deepEqual(ids(rows), ["a", "c", "b"]);
  assert.equal(rows[0].group.key, "custom:g1");
  assert.equal(rows[1].group.key, "custom:g1");
  assert.equal(rows[0].group.name, "Work");
  assert.equal(rows[2].group, null);
});

test("repo group of one is not a group", () => {
  const data = { groups: [{ id: "g1", name: "W" }], members: { a: "g1" } };
  const rows = layoutRows([item("a", 0, git("A")), item("b", 1, git("A"))], data);
  assert.equal(rows[1].group, null);
});

test("missing group means ungrouped", () => {
  const data = { groups: [], members: { a: "g9" } };
  const rows = layoutRows([item("a", 0, null)], data);
  assert.equal(rows[0].group, null);
});

test('"none" takes a space out of its repo group', () => {
  const h = git("A");
  const rows = layoutRows([item("a", 0, h), item("b", 1, h), item("c", 2, h)], { groups: [], members: { b: "none" } });
  assert.equal(rows.find((r) => r.w.id === "b").group, null);
  assert.ok(rows.filter((r) => r.w.id !== "b").every((r) => r.group.key === "repo:A"));
});

test('"none" on one of two dissolves the repo group', () => {
  const h = git("A");
  const rows = layoutRows([item("a", 0, h), item("b", 1, h)], { groups: [], members: { a: "none" } });
  assert.ok(rows.every((r) => r.group === null));
});

test('"repo:" moves a space into another repo group', () => {
  const data = { groups: [], members: { a: "repo:B" } };
  const rows = layoutRows([item("a", 0, git("A", { name: "alpha" })), item("x", 1, git("A")), item("b", 2, git("B"))], data);
  assert.deepEqual(ids(rows), ["a", "b", "x"]);
  assert.ok(rows.slice(0, 2).every((r) => r.group.key === "repo:B" && r.group.name === "B"));
  assert.equal(rows[2].group, null);
});

test('"repo:" works for a space without a home', () => {
  const data = { groups: [], members: { a: "repo:B" } };
  const rows = layoutRows([item("a", 0, null), item("b", 1, git("B"))], data);
  assert.ok(rows.every((r) => r.group.key === "repo:B" && r.group.name === "B"));
});

test("space without folder is ungrouped", () => {
  const rows = layoutRows([{ w: { id: "a", machine: null }, i: 0, home: null, g: null }, item("b", 1, git("A"))], undefined);
  assert.equal(rows[0].group, null);
});

test("layoutRows keeps machine slots", () => {
  const wt = git("A", { linked: true });
  const list = [item("wtA", 0, wt), item("r1", 1, git("R"), { machine: "m" }), item("mainA", 2, git("A"))];
  const rows = layoutRows(list, undefined);
  rows.forEach((r, n) => assert.equal(r.w.machine, list[n].w.machine));
  assert.deepEqual(ids(rows), ["mainA", "r1", "wtA"]);
});

test("a late home joins its group once and stays", () => {
  const h = git("A");
  const run = (list) => layoutRows(list, undefined);
  const before = run([item("a", 0, h), item("c", 1, h), item("x", 2, null), item("b", 3, null)]);
  assert.deepEqual(ids(before), ["a", "c", "x", "b"]);
  assert.equal(before[3].group, null);
  const homes = { a: h, c: h, b: h, x: null };
  const withHome = (rows) => rows.map((r, i) => ({ w: r.w, i, home: homes[r.w.id], g: homes[r.w.id] }));
  const after = run(withHome(before));
  assert.deepEqual(ids(after), ["a", "c", "b", "x"]);
  assert.ok(after.slice(0, 3).every((r) => r.group.key === "repo:A"));
  assert.deepEqual(ids(run(withHome(after))), ids(after));
});

test("layoutRows is stable when run twice", () => {
  const wt = git("A", { linked: true });
  const list = [item("a", 0, wt), item("x", 1, null), item("b", 2, git("A")), item("y", 3, git("B")), item("c", 4, wt), item("z", 5, git("B"))];
  const once = layoutRows(list, undefined);
  const twice = layoutRows(once.map((r, i) => ({ w: r.w, i, home: list.find((l) => l.w.id === r.w.id).home, g: r.g })), undefined);
  assert.deepEqual(ids(twice), ids(once));
});

test("header branch only when shared", () => {
  const mk = (bs) => layoutRows(bs.map((b, n) => item(`s${n}`, n, git("A"), { g: git("A", { branch: b }) })), undefined)[0].group;
  assert.equal(mk(["feat/x", "feat/x"]).branch, "feat/x");
  assert.equal(mk(["feat/x", "feat/y"]).branch, undefined);
  assert.equal(mk(["main", "main"]).branch, undefined);
});

test("header counts only when shared", () => {
  const mk = (as) => layoutRows(as.map((a, n) => item(`s${n}`, n, git("A"), { g: git("A", { ahead: a }) })), undefined)[0].group;
  assert.equal(mk([2, 2]).ahead, 2);
  assert.equal(mk([2, 2]).behind, 0);
  assert.equal(mk([2, 3]).ahead, undefined);
  assert.equal(mk([2, 3]).behind, undefined);
});

const data = () => ({ groups: [{ id: "g1", name: "W" }, { id: "g2", name: "V" }], members: { a: "g1", b: "g1", r: "g2" } });
const all = new Set([null, "m"]);

test("prune removes closed spaces on ready machines", () => {
  const out = prune(data(), [{ id: "a" }, { id: "r" }], new Set([null, "m"]), all);
  assert.deepEqual(out.members, { a: "g1", r: "g2" });
});

test("prune keeps members on a machine that is not ready", () => {
  // r lives on "m", which is asleep: spaces() does not list it, and b is gone.
  assert.equal(prune(data(), [{ id: "a" }], new Set([null]), all), null);
});

test("prune removes empty groups", () => {
  const out = prune(data(), [{ id: "a" }, { id: "b" }], all, all);
  assert.deepEqual(out.groups, [{ id: "g1", name: "W" }]);
  assert.deepEqual(out.members, { a: "g1", b: "g1" });
});

test("prune keeps sentinel members of open spaces only", () => {
  const d = { groups: [{ id: "g1", name: "W" }], members: { a: "g1", b: "none", c: "repo:R", x: "none", y: "repo:R" } };
  const out = prune(d, [{ id: "b" }, { id: "c" }], all, all);
  assert.deepEqual(out, { groups: [], members: { b: "none", c: "repo:R" } });
});

test("prune does nothing before any machine is ready", () => {
  assert.equal(prune(data(), [], new Set(), all), null);
});

test("prune without allMachines is a no-op", () => {
  assert.equal(prune(data(), [{ id: "a" }], new Set([null])), null);
});

test("prune returns null when unchanged", () => {
  assert.equal(prune(data(), [{ id: "a" }, { id: "b" }, { id: "r" }], all, all), null);
  assert.equal(prune(undefined, [], all, all), null);
});

test("dropAllowed same group only", () => {
  const r = (key, machine = null) => ({ w: { machine }, group: key ? { key } : null });
  assert.equal(dropAllowed(r("custom:a"), r("custom:a")), true);
  assert.equal(dropAllowed(r(null), r(null)), true);
  assert.equal(dropAllowed(r("custom:a"), r("custom:b")), false);
  assert.equal(dropAllowed(r("custom:a"), r(null)), false);
  assert.equal(dropAllowed(r(null), r(null, "m")), false);
});

test("moveGroup before another space", () => {
  assert.deepEqual(moveGroup(["a", "b", "c", "d", "e"], ["b", "d"], "a"), ["b", "d", "a", "c", "e"]);
  assert.deepEqual(moveGroup(["a", "b", "c", "d"], ["a", "b"], "d"), ["c", "a", "b", "d"]);
});

test("moveGroup to end of machine section", () => {
  const mach = { a: null, b: null, c: "m", d: "m" };
  assert.deepEqual(moveGroup(["a", "b", "c", "d"], ["a"], null, (id) => mach[id]), ["b", "a", "c", "d"]);
  assert.deepEqual(moveGroup(["a", "b", "c", "d"], ["c"], null, (id) => mach[id]), ["a", "b", "d", "c"]);
  assert.deepEqual(moveGroup(["a", "b", "c"], ["a"], null), ["b", "c", "a"]);
  assert.deepEqual(moveGroup(["a", "c"], ["a"], null, (id) => mach[id]), ["a", "c"]);
});
