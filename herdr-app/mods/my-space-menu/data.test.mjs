import test from "node:test";
import assert from "node:assert/strict";
import { newGroup, moveTo, removeFrom, renameGroup, ungroup } from "./data.js";

const base = () => ({ groups: [{ id: "a", name: "A" }, { id: "b", name: "B" }], members: { s1: "a", s2: "a", s3: "b" } });

test("newGroup adds the group and moves the space into it", () => {
  const d = newGroup(base(), "c", "C", "s1");
  assert.deepEqual(d.groups.at(-1), { id: "c", name: "C" });
  assert.equal(d.members.s1, "c");
});

test("newGroup works on undefined data", () => {
  assert.deepEqual(newGroup(undefined, "c", "C", "s1"), { groups: [{ id: "c", name: "C" }], members: { s1: "c" } });
});

test("newGroup trims the name and ignores an empty name", () => {
  assert.equal(newGroup(base(), "c", "  C  ", "s1").groups.at(-1).name, "C");
  const d = base();
  assert.equal(newGroup(d, "c", "   ", "s1"), d);
});

test("moveTo sets the member", () => {
  assert.equal(moveTo(base(), "s1", "b").members.s1, "b");
  assert.equal(moveTo(undefined, "s1", "b").members.s1, "b");
});

test("removeFrom marks the space ungrouped", () => {
  const d = removeFrom(base(), "s1");
  assert.equal(d.members.s1, "none");
  assert.equal(d.members.s2, "a");
  assert.equal(removeFrom(undefined, "s4").members.s4, "none");
});

test("renameGroup renames by id and trims", () => {
  const d = renameGroup(base(), "a", " Z ");
  assert.deepEqual(d.groups, [{ id: "a", name: "Z" }, { id: "b", name: "B" }]);
});

test("renameGroup ignores an empty name", () => {
  const d = base();
  assert.equal(renameGroup(d, "a", ""), d);
});

test("ungroup removes the group and its members", () => {
  const d = ungroup(base(), "a");
  assert.deepEqual(d, { groups: [{ id: "b", name: "B" }], members: { s3: "b" } });
});

test("functions do not change the input", () => {
  const d = base();
  const copy = structuredClone(d);
  newGroup(d, "c", "C", "s1");
  moveTo(d, "s1", "b");
  removeFrom(d, "s1");
  renameGroup(d, "a", "Z");
  ungroup(d, "a");
  assert.deepEqual(d, copy);
});
