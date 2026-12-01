// Menu for a space row or a custom group header (opened by my-spaces).
// props { tab: "space" | "group", target: { id }, repos: [{ key, name }], grouped }:
// for a space, the other repo groups on its machine and whether it is in a group.
// ↑/↓ move, Enter runs, Esc closes.
// An item is [label, icon, action, mark]. Group edits write "space.groups".

import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { run, props, closeOverlay, openOverlay, theme, keys, spaces, panes, exec, shared, setShared } from "herdr";
import { newGroup, moveTo, removeFrom, renameGroup, ungroup } from "./data.js";

const KEY = "space.groups";
const save = (fn, ...a) => setShared(KEY, fn(shared(KEY), ...a));
const uid = () => globalThis.crypto?.randomUUID?.() ?? Date.now().toString(36) + Math.random().toString(36).slice(2, 8);

// Where a space is now: its first terminal's live folder, else where it was made.
function place(s) {
  const tabs = new Set((s.tabs ?? []).map((c) => c.id));
  return panes().find((p) => tabs.has(p.tab) && p.cwd)?.cwd || s.folder;
}

// A space's checkout: "main" (a repo's own), "linked" (a worktree), or null.
async function checkout(folder, on) {
  const top = await exec("git", ["rev-parse", "--show-toplevel"], { cwd: folder, on });
  const common = await exec("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], { cwd: folder, on });
  if (top.code !== 0 || common.code !== 0) return null;
  return common.stdout.trim() === `${top.stdout.trim()}/.git` ? "main" : "linked";
}

// The key bound to a command, for the hint on the right.
function shortcut(name, args) {
  const value = args && Object.values(args)[0];
  const k = keys().find((b) => b.section === "global" && (b.action === name || b.action === `${name}:${value}`));
  return k ? k.keys : "";
}

const wt = (id, action) => () => {
  openOverlay({ mod: "worktree", kind: "dialog", ...(action === "open" ? { width: 560, height: 480 } : { width: 440, height: 260 }), props: { space: id, action } });
};

export default class SpaceMenu extends View {
  init(_props, cx) {
    this.at = 0;
    this.git = null;
    this.edit = null; // "new" | "rename" while the name input shows
    this.input = InputState.new({ value: "" });
    this.input.on("submit", () => this.submit());
    this.handle = cx.focus_handle();
    this.handle.focus();
    const p = props();
    const space = p?.tab === "space" && spaces().find((s) => s.id === p.target?.id);
    const folder = space && place(space);
    if (folder)
      cx.spawn(async (cx) => {
        this.git = await checkout(folder, space.machine).catch(() => null);
        cx.notify();
      });
  }

  items() {
    const p = props() ?? {};
    const id = p.target?.id;
    const data = shared(KEY) ?? { groups: [], members: {} };
    if (p.tab === "group")
      return [
        ["Rename group", "square-pen", () => this.open("rename"), { edit: true }],
        ["Ungroup", "x", () => save(ungroup, id)],
      ];
    const cur = data.members[id];
    return [
      ["Rename", "square-pen", () => run("space.rename", { id }), { cmd: ["space.rename", { id }] }],
      ...(this.git ? [["New worktree", "git-branch", wt(id, "new")], ["Open worktree", "git-branch", wt(id, "open")]] : []),
      ...(this.git === "linked" ? [["Remove worktree", "git-branch", wt(id, "remove")]] : []),
      ...data.groups.map((g) => [`Move to ${g.name}`, "square", g.id === cur ? null : () => save(moveTo, id, g.id), { current: g.id === cur }]),
      ...(p.repos ?? []).map((r) => [`Move to ${r.name}`, "git-branch", () => save(moveTo, id, r.key)]),
      ["New group…", "plus", () => this.open("new"), { edit: true }],
      ...(p.grouped ? [["Remove from group", "x", () => save(removeFrom, id)]] : []),
      ["Close", "x", () => run("space.close", { id }), { cmd: ["space.close", { id }] }],
    ];
  }

  open(mode) {
    const p = props();
    const cur = mode === "rename" ? (shared(KEY)?.groups ?? []).find((g) => g.id === p.target?.id)?.name ?? "" : "";
    this.edit = mode;
    this.input.set_value(cur);
    if (cur) this.input.set_selected_range({ start: 0, end: cur.length });
    this.input.focus();
  }

  submit() {
    const p = props();
    const name = this.input.value();
    if (this.edit === "new") save(newGroup, uid(), name, p.target.id);
    else save(renameGroup, p.target.id, name);
    closeOverlay(p.overlay);
  }

  choose(i, cx) {
    const it = this.items()[i];
    if (!it?.[2]) return;
    if (it[3]?.edit) {
      it[2]();
      cx.notify();
      return;
    }
    closeOverlay(props()?.overlay);
    it[2]();
  }

  render(cx) {
    const t = theme();
    if (this.edit)
      return v_flex().id("sm-edit").track_focus(this.handle)
        .on_key_down((e, cx) => {
          if (e.key !== "escape") return;
          this.edit = null;
          this.handle.focus();
          cx.stop_propagation();
          cx.notify();
        })
        .w_full().min_h(0).p(10).gap(6).bg(t.popover).text_color(t.foreground)
        .child(div().px(2).text_size(11.5).text_color(t.dim).child(this.edit === "new" ? "Group name" : "New name"))
        .child(Input.new(this.input).h(36).px(10).rounded(9).border_1().border_color(t.accent).bg(t.background).text_size(12.8).text_color(t.foreground));
    const list = this.items();
    return v_flex()
      .id("menu")
      .track_focus(this.handle)
      .w_full()
      .min_h(0)
      .p(5)
      .bg(t.popover)
      .text_size(12.8)
      .on_key_down((e, cx) => {
        if (e.key === "down") this.at = (this.at + 1) % list.length;
        else if (e.key === "up") this.at = (this.at + list.length - 1) % list.length;
        else if (e.key === "enter") this.choose(this.at, cx);
        else if (e.key === "escape") closeOverlay(props().overlay);
        else return;
        cx.notify();
      })
      .children(
        list.map((it, i) =>
          v_flex()
            .when(i > 0 && it[0] === "Close", (el) => el.child(div().mx(7).my(4).h(1).bg(t.border)))
            .child(h_flex()
              .id(`mi-${i}`)
              .h(31)
              .px(8)
              .gap(9)
              .rounded(7)
              .items_center()
              .justify_between()
              .text_color(t.foreground)
              .when(i === this.at, (el) => el.bg(t.selected))
              .hover((s) => s.bg(t.hover))
              .on_click((_e, cx) => this.choose(i, cx))
              .child(svg(`mods/workspace-chrome/${it[1]}.svg`).size(14).flex_none().text_color(t.muted))
              .child(div().flex_1().min_w(0).truncate().child(it[0]))
              .child(div().text_size(11).text_color(t.dim).child(it[3]?.current ? "current" : it[3]?.cmd ? shortcut(...it[3].cmd) : ""))),
        ),
      );
  }
}
