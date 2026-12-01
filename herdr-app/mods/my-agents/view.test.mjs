import test from "node:test";
import assert from "node:assert/strict";
import { cap, paneHeight } from "./view.js";

const grp = (id, n) => ({ id, label: id, members: Array.from({ length: n }, (_, i) => `${id}-${i}`) });
const run = (done, working, showAll = false) => cap([grp("sec-4", 4), grp("sec-3", done), grp("sec-2", working), grp("sec-1", 2)].filter((g) => g.members.length), 3, showAll);
const shownOf = (r, id) => r.groups.find((g) => g.id === id)?.members.length;

test("0 Done/Working: nothing hidden", () => {
  const r = run(0, 0);
  assert.equal(r.hidden, 0);
  assert.deepEqual(r.groups.map((g) => g.id), ["sec-4", "sec-1"]);
});

test("2 and 3 Done/Working fit", () => {
  assert.equal(run(2, 0).hidden, 0);
  assert.equal(run(0, 3).hidden, 0);
});

test("5 Done: 3 shown, 2 hidden, total kept", () => {
  const r = run(5, 0);
  assert.equal(shownOf(r, "sec-3"), 3);
  assert.equal(r.groups.find((g) => g.id === "sec-3").total, 5);
  assert.equal(r.hidden, 2);
});

test("Done 2 + Working 3: Working shows 1", () => {
  const r = run(2, 3);
  assert.equal(shownOf(r, "sec-3"), 2);
  assert.equal(shownOf(r, "sec-2"), 1);
  assert.equal(r.groups.find((g) => g.id === "sec-2").total, 3);
  assert.equal(r.hidden, 2);
});

test("Done 4 drops the Working header", () => {
  const r = run(4, 2);
  assert.equal(shownOf(r, "sec-3"), 3);
  assert.equal(shownOf(r, "sec-2"), undefined);
  assert.equal(r.hidden, 3);
});

test("showAll shows every agent and still reports hidden", () => {
  const r = run(2, 3, true);
  assert.equal(shownOf(r, "sec-3"), 2);
  assert.equal(shownOf(r, "sec-2"), 3);
  assert.equal(r.hidden, 2);
});

test("Needs you and Pinned are never capped", () => {
  const r = cap([grp("pinned", 5), grp("sec-4", 6)], 3, false);
  assert.deepEqual(r.groups.map((g) => g.members.length), [5, 6]);
  assert.equal(r.hidden, 0);
});

test("height adds up rows", () => {
  assert.equal(paneHeight({ headers: 2, rows: 0, fullRows: 3, subs: 1, overflow: 1 }), 41 + 60 + 132 + 26 + 26 + 14);
});

test("height clamps at 90 and 480", () => {
  assert.equal(paneHeight({}), 90);
  assert.equal(paneHeight({ headers: 5, fullRows: 20 }), 480);
  assert.equal(paneHeight({ empty: true }), 111);
});

test("showAll keeps a section the cap would drop", () => {
  const r = run(4, 2, true);
  assert.equal(shownOf(r, "sec-2"), 2);
  assert.equal(r.hidden, 3);
});
