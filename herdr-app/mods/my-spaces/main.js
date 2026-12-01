// Workspace spaces: stable colored avatars, grouped by custom group or by the
// repo of the folder each was made in, and by machine when more than one is known. After a space's name, the repo
// its first terminal is in now, only where unusual: branch, ahead/behind. Agent state lives in the agents list, not here. Click to
// switch, right-click for its menu, drag to reorder. Click a group header to fold it, drag it to move the group.

import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { agents, spaces, machines, panes, run, openOverlay, exec, hc, theme, shared, setShared, watchFolder, window, layout } from "herdr";
import { homeKey, prune, layoutRows, dropAllowed, moveGroup } from "./groups.js";

function find(node, id) {
  if (node?.id === id) return node;
  for (const child of node?.children ?? []) {
    const found = find(child, id);
    if (found) return found;
  }
  return null;
}

// The sidebar's rail goes by its width, not a flag: dragging its edge narrows it too.
const narrow = () => (find(layout(), "sidebar")?.size?.px ?? Infinity) < 160;

// Where a space is now: its first terminal's live folder, else where it was made.
// `ps`: panes(), read once by the caller (each read copies every pane).
function place(s, ps) {
  const tabs = new Set((s.tabs ?? []).map((c) => c.id));
  return ps.find((p) => tabs.has(p.tab) && p.cwd)?.cwd || s.folder;
}
const RAIL_CELL = 32;
const railCell = (el) => h_flex().flex_none().justify_center().child(el);
const where = (s, ps) => JSON.stringify([s.machine ?? null, place(s, ps)]);
const clean = (s) => (s ?? "").replace(/^[^\p{L}\p{N}]+/u, "").trim();
const RANK = { blocked: 4, done: 3, working: 2, idle: 1 };
const base = (path) => path.replace(/\/+$/, "").split("/").pop();
// Changes made outside Herdr (an editor's save, a commit in another app): looked
// for this often, in repos the list shows, while the window is in front.
const FALLBACK = 60000;

// What a stored color name looks like on an avatar (the same in every mod
// that draws space avatars): one strong color per hue, light and dark alike.
const MARK = { ansi6: "#22a99a", ansi3: "#e3814f", ansi4: "#5b8def", ansi5: "#8b7cf6", ansi2: "#3fae6a", ansi1: "#d9649a" };

// A space speaks up only when something in it needs you.
export function glyph(status) {
  return status === "blocked" || status === "done" ? "●" : "·";
}

export function tone(t, status) {
  return t[status] ?? t.unknown;
}

export default class Spaces extends View {
  init(_props, cx) {
    this.git = {}; // where() -> { name, branch, ahead, behind, repo, linked }, null: not a repo
    this.checked = {}; // where() -> when it was last looked at
    this.unsure = new Set(); // where()s git couldn't answer for (a machine away)
    this.pending = new Set(); // where()s to look at next
    this.busy = {}; // pane -> an agent working or a program in front of its shell
    this.ready = {}; // machine -> its layout was readable at the last look
    this.at = {}; // space -> its where() at the last look
    this.watching = new Set(); // local repos' git folders
    // Spaces made while this runs wait (at most a moment) for their git, so a
    // worktree appears under its repo instead of jumping there.
    this.shown = new Set(spaces().map((s) => s.id));
    this.born = {};
    this.pressed = null;
    this.over = null;
    this.machines = [];
    this.machinesKnown = false; // the first `machine ls` answered: a sleeping machine is listed
    this.homeLast = {}; // homeKey() -> its last git info, kept while git is unsure
    this.reconnecting = JSON.parse(localStorage.getItem("machines.reconnecting") ?? "{}");
    for (const state of Object.values(this.reconnecting)) state.busy = false;
    this.folded = new Set(JSON.parse(localStorage.getItem("machines.folded") ?? "[]"));
    this.groupsFolded = new Set(); // group keys
    try {
      const keys = JSON.parse(localStorage.getItem("groups.folded") ?? "[]");
      if (Array.isArray(keys)) this.groupsFolded = new Set(keys);
    } catch {}
    this.refreshMachines(cx);
    cx.timer.every(15000, cx => this.refreshMachines(cx));
    // `git status` walks the whole tree, on another machine a process there:
    // only when its answer could have changed (see `due`).
    cx.timer.every(250, (cx) => this.checkNew(cx));
  }

  checkNew(cx) {
    const now = Date.now();
    const sp = spaces();
    for (const s of sp) if (!this.shown.has(s.id)) this.born[s.id] ??= now;
    const due = this.due(now, sp, panes());
    if (due.size) this.refreshGit(due, cx);
    if (sp.some((s) => !this.shown.has(s.id)) || this.orderingDue(now)) cx.notify();
  }

  // Places whose git could have changed: new ones (a new space, a cd), where a
  // command or an agent's turn just ended (a checkout, a commit, edits), those on
  // a machine that is back, and repos in view whose fallback is due.
  due(now, sp, ps) {
    // Moved there: what it knew of that place may be old.
    const at = {};
    for (const s of sp) at[s.id] = where(s, ps);
    const keys = new Set(Object.values(at).filter((k) => JSON.parse(k)[1]));
    // Where each space was made: its repo picks its group.
    for (const s of sp) if (s.folder) keys.add(homeKey(s));
    const due = new Set([...keys].filter((k) => !(k in this.git)));
    for (const [id, k] of Object.entries(at)) if (this.at[id] && this.at[id] !== k && keys.has(k)) due.add(k);
    this.at = at;
    const spaceOf = {};
    for (const s of sp) for (const t of s.tabs ?? []) spaceOf[t.id] = s;
    const busy = {};
    for (const p of ps) {
      if (!p.terminal || !spaceOf[p.tab]) continue;
      busy[p.pane] = p.status === "working" || !(p.program?.shell || p.program?.agent);
      if (this.busy[p.pane] && !busy[p.pane]) this.sameRepo(at[spaceOf[p.tab].id], keys).forEach((k) => due.add(k));
    }
    this.busy = busy;
    for (const m of machines()) {
      const ready = m.layout === "ready";
      if (ready && this.ready[m.name] === false) for (const k of keys) if (JSON.parse(k)[0] === m.name) due.add(k);
      this.ready[m.name] = ready;
    }
    if (window().active) {
      for (const k of keys) {
        const asks = this.git[k] || this.unsure.has(k);
        if (asks && !this.folded.has(JSON.parse(k)[0]) && now - (this.checked[k] ?? 0) > FALLBACK) due.add(k);
      }
    }
    return due;
  }

  // `key` and the other places in its repo (a commit there moves their ahead/behind).
  sameRepo(key, keys) {
    const repo = this.git[key]?.repo;
    return [key, ...(repo ? [...keys].filter((k) => this.git[k]?.repo === repo) : [])];
  }

  refreshMachines(cx) {
    cx.spawn(async cx => {
      try { const r = await hc(["machine", "ls", "--json"]); if (r.code === 0) { this.machines = (JSON.parse(r.stdout).machines ?? []).filter((m) => !m.temporary); this.machinesKnown = true; } } catch {}
      cx.notify();
    });
  }

  rebuilt(machine) {
    return machine?.state === "unreachable" && /^a different core answers there \("[^"]+"\)$/.test(machine.why ?? "");
  }

  reconnect(machine, cx) {
    const name = machine.name;
    if (this.reconnecting[name]?.busy) return;
    const state = this.reconnecting[name] ??= { machine, removed: false };
    state.busy = true;
    state.error = null;
    localStorage.setItem("machines.reconnecting", JSON.stringify(this.reconnecting));
    cx.notify();
    cx.spawn(async cx => {
      try {
        const ask = async args => {
          const r = await hc([...args, "--json"]);
          if (r.code !== 0) {
            let error;
            try { error = JSON.parse(r.stdout || r.stderr).error?.message; } catch {}
            throw new Error(error || r.stderr || r.stdout || "Couldn't connect.");
          }
        };
        if (!state.removed) {
          await ask(["machine", "rm", name]);
          state.removed = true;
          localStorage.setItem("machines.reconnecting", JSON.stringify(this.reconnecting));
        }
        const args = ["machine", "add"];
        if (machine.via) args.push("--via", machine.target);
        else args.push(machine.target);
        args.push("--name", name);
        if (machine.session) args.push("--session", machine.session);
        if (machine.temporary) args.push("--temp");
        await ask(args);
        this.folded.delete(name);
        localStorage.setItem("machines.folded", JSON.stringify([...this.folded]));
        delete this.reconnecting[name];
      } catch (e) {
        state.error = String(e.message ?? e);
        state.busy = false;
      }
      localStorage.setItem("machines.reconnecting", JSON.stringify(this.reconnecting));
      this.refreshMachines(cx);
      cx.notify();
    });
  }

  // One look at a time, each place once however often it was asked for meanwhile.
  refreshGit(keys, cx) {
    for (const k of keys) this.pending.add(k);
    if (this.refreshing) return;
    this.refreshing = true;
    cx.spawn(async (cx) => {
      while (this.pending.size) {
        const keys = [...this.pending];
        this.pending.clear();
        for (const key of keys) await this.check(key, cx);
      }
      const used = new Set(Object.values(this.git).filter(Boolean).map((g) => JSON.parse(g.repo)).filter(([on]) => !on).map(([, repo]) => repo));
      for (const repo of this.watching) if (!used.has(repo)) this.watching.delete(repo);
      this.refreshing = false;
      cx.notify();
    });
  }

  // One place's git: branch, ahead/behind, its repo.
  async check(key, cx) {
    const [on, cwd] = JSON.parse(key);
    this.checked[key] = Date.now();
    this.unsure.delete(key);
    try {
      // No optional locks: a status that touched the index would wake the watch again.
      // Writes nothing under .git (index lock, fsmonitor cookie): watch() would wake on it.
      const r = await exec("git", ["--no-optional-locks", "-c", "core.fsmonitor=false", "status", "--porcelain=v2", "--branch"], { cwd, on });
      if (r.code !== 0) {
        // Only git's own "no" is remembered as no repo; anything else is asked again.
        if (!/not a git repository/i.test(r.stderr)) this.unsure.add(key);
        this.git[key] = null;
        return;
      }
      // The repo's own .git folder names it; a worktree's top differs from it.
      const top = await exec("git", ["rev-parse", "--show-toplevel"], { cwd, on });
      const common = await exec("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], { cwd, on });
      const repo = common.stdout.trim();
      const name = repo.endsWith("/.git") ? base(repo.slice(0, -5)) : base(repo).replace(/\.git$/, "");
      const info = { name, branch: null, ahead: 0, behind: 0, repo: JSON.stringify([on, repo]), linked: repo !== `${top.stdout.trim()}/.git` };
      for (const line of r.stdout.split("\n")) {
        if (line.startsWith("# branch.head ")) info.branch = line.slice(14);
        else if (line.startsWith("# branch.ab ")) {
          const [a, b] = line.slice(12).split(" ");
          info.ahead = Math.abs(parseInt(a, 10)) || 0;
          info.behind = Math.abs(parseInt(b, 10)) || 0;
        }
      }
      this.git[key] = info;
      if (!on) this.watch(repo, cx);
    } catch {
      // Couldn't ask (the machine is away): keep what it showed, look again later.
      this.git[key] ??= null;
      this.unsure.add(key);
    }
  }

  watch(repo, cx) {
    if (this.watching.has(repo)) return;
    this.watching.add(repo);
    cx.spawn(async (cx) => {
      try {
        while (this.watching.has(repo)) {
          await watchFolder(repo);
          const mine = JSON.stringify([null, repo]);
          if (this.watching.has(repo)) this.refreshGit(Object.keys(this.git).filter((k) => this.git[k]?.repo === mine), cx);
        }
      } catch { this.watching.delete(repo); }
    });
  }

  // A popup is as tall as its items; height is only the most. `n` items of 31,
  // padding and a divider, or the name input at least.
  // Width fits the longest "Move to" label, at most 360.
  menu(tab, id, n, more) {
    const names = [...(shared("space.groups")?.groups ?? []).map(g => g.name), ...(more?.repos ?? []).map(r => r.name)];
    const width = Math.min(360, Math.max(200, 90 + 7.5 * Math.max(0, ...names.map(s => `Move to ${s}`.length))));
    openOverlay({ mod: "my-space-menu", kind: "popup", width, height: Math.min(420, Math.max(100, 19 + 31 * n)), props: { tab, target: { id }, ...more } });
  }

  // The dragged group's spaces on its machine, in order.
  dragged(p) {
    return (this.rows ?? []).filter(r => r.group?.key === p.group && (r.w.machine ?? null) === p.machine).map(r => r.w.id);
  }

  // Moves dragged group `p` before space `id`, or after it. Only the group's
  // machine's slots of the Herdr order change.
  dropGroup(p, id, after) {
    const ids = this.dragged(p);
    const sp = spaces();
    const machineOf = new Map(sp.map(s => [s.id, s.machine ?? null]));
    const order = sp.map(s => s.id);
    const mine = order.filter(x => machineOf.get(x) === p.machine);
    const rest = mine.filter(x => !ids.includes(x));
    const before = after ? rest[rest.indexOf(id) + 1] ?? null : id;
    const moved = moveGroup(mine, ids, before, x => machineOf.get(x));
    let k = 0;
    this.applyOrder(order.map(x => (machineOf.get(x) === p.machine ? moved[k++] : x)));
  }

  orderingDue(now) {
    return this.ordering && now - this.ordering.at >= 1000
      && this.ordering.machines.every(name => machines().some(m => m.name === name && m.layout === "ready"));
  }

  // Spaces in order, each group's spaces next to each other (see groups.js).
  ordered() {
    const sp = spaces(), ps = panes();
    const ready = (w) => this.shown.has(w.id) || (where(w, ps) in this.git && (!w.folder || homeKey(w) in this.git)) || Date.now() - (this.born[w.id] ??= Date.now()) > 1500;
    for (const w of sp) if (!this.shown.has(w.id) && ready(w)) this.shown.add(w.id);
    // A failed look (git unsure) keeps the space in its group instead of moving it out.
    const home = (k) => {
      if (this.git[k]) return (this.homeLast[k] = this.git[k]);
      return this.unsure.has(k) ? this.homeLast[k] ?? null : null;
    };
    const list = sp.map((w, i) => ({ w, i, home: home(homeKey(w)), g: this.git[where(w, ps)] ?? null }));
    this.rows = layoutRows(list, shared("space.groups"));
    this.applyOrder(this.rows.map(r => r.w.id));
    return this.rows.filter(r => this.shown.has(r.w.id));
  }

  // Moves spaces so Herdr's order is `target` (every space id, in order).
  applyOrder(target) {
    const sp = spaces();
    const machineOf = new Map(sp.map(w => [w.id, w.machine ?? null]));
    // Simulate the batch so later indexes include earlier moves. An attempted
    // write can lose a sync conflict: allow the echo to settle before retrying.
    const order = sp.map(w => w.id);
    const key = JSON.stringify([order, target, machines()]);
    if (order.every((id, i) => id === target[i])) {
      this.ordering = null;
    } else if (this.ordering?.key !== key || this.orderingDue(Date.now())) {
      const moved = new Set();
      this.ordering = { key, at: Date.now(), machines: [] };
      for (let i = 0; i < target.length; i++) {
        const from = order.indexOf(target[i]);
        if (from === i) continue;
        run("space.move", { id: target[i], index: i + 1 });
        moved.add(machineOf.get(target[i]));
        order.splice(i, 0, order.splice(from, 1)[0]);
      }
      this.ordering.machines = [...moved];
    }
  }

  // The rows, under a header per machine once one isn't this computer.
  grouped(t, collapsed) {
    const rows = this.ordered();
    // A header where a group starts; a folded group's rows go. The rail shows rows only.
    const draw = (list) => collapsed ? list.map(r => this.compact(r, t)) : list.flatMap((r, n) => {
      const key = r.group?.key;
      return [
        ...(key && key !== list[n - 1]?.group?.key ? [this.header(r, t)] : []),
        ...(key && this.groupsFolded.has(key) ? [] : [this.row(r, t)]),
      ];
    });
    const remote = [...new Set([...rows.map(r => r.w.machine).filter(Boolean), ...this.machines.map(m => m.name), ...Object.keys(this.reconnecting)])].sort();
    const loading = m => {
      const layout = machines().find(k => k.name === m)?.layout;
      return layout === "loading" || (!layout && this.machines.some(k => k.name === m && k.state === "connected"))
        || spaces().some(s => (s.machine ?? null) === m && !this.shown.has(s.id));
    };
    const loadingRow = m => h_flex().id(`machine-loading-${m ?? "local"}`).h(28).flex_none().px(collapsed ? 0 : 8).items_center().when(collapsed, el => el.justify_center()).text_size(12).text_color(t.dim).child(collapsed ? "…" : "Loading…");
    if (!remote.length) return loading(null) && !rows.length ? [loadingRow(null)] : draw(rows);
    const machineNames = [null, ...remote];
    return machineNames.flatMap((m) => {
      const mine = rows.filter((r) => (r.w.machine ?? null) === m);
      const repair = this.reconnecting[m];
      const machine = this.machines.find(k => k.name === m) ?? repair?.machine;
      const connected = !m || machine?.state === "connected";
      const rebuilt = this.rebuilt(machine) || !!repair;
      const folded = this.folded.has(m);
      const icon = svg(`mods/workspace-chrome/${m ? "server" : "monitor"}.svg`).size(13).flex_none();
      const badge = div().absolute().right(-3).bottom(-2).size(6).rounded(3).border_1().border_color(t.chrome).bg(connected ? t.ansi2 : t.dim);
      const head = h_flex().id(`machine-${m ?? "local"}`).h(26).flex_none().px(collapsed ? 0 : 8).gap(7).items_center().text_size(11).text_color(t.dim)
        .when(collapsed, el => el.mt(4).w(RAIL_CELL).justify_center().rounded(6).tooltip(m ? `${m} · ${connected ? "connected" : (machine?.state ?? "asleep").replace(/_/g, " ")}` : "This computer"))
        .cursor_pointer().hover(s => s.bg(t.hover))
        .on_click((_e, cx) => {
          folded ? this.folded.delete(m) : this.folded.add(m);
          localStorage.setItem("machines.folded", JSON.stringify([...this.folded]));
          cx.notify();
        })
        .when(!collapsed, el => el.child(icon))
        .when(collapsed, el => el.child(div().relative().flex_none().child(icon).when(Boolean(m), el => el.child(badge))))
        .when(!collapsed, el => el.child(div().flex_1().truncate().child(m ?? "This computer"))
          .when(!connected && !rebuilt, el => el.child(div().flex_none().child((machine?.state ?? "asleep").replace(/_/g, " "))))
          .when(rebuilt, el => el.child(h_flex().flex_none().gap(3).items_center()
            .child(div().max_w(140).truncate().child(repair?.error || "rebuilt ·"))
            .child(div().id(`machine-connect-${m}`).text_color(repair?.error ? t.blocked : t.muted)
              .hover(s => s.text_color(t.foreground))
              .tooltip(repair?.error || "This machine was rebuilt or replaced. Click to connect to the new one.")
              .on_click((_e, cx) => { cx.stop_propagation(); this.reconnect(machine, cx); })
              .child(repair?.busy ? "Connecting…" : "Connect"))))
          .when(connected, el => el.child(div().id(`machine-add-${m ?? "local"}`).flex_none().px(4).rounded(4).hover(s => s.bg(t.hover).text_color(t.foreground))
            .on_click((_e, cx) => { cx.stop_propagation(); run("space.new", { machine: m ?? "" }); }).child("+")))
          .child(div().size(6).rounded(3).flex_none().bg(connected ? t.ansi2 : t.dim))
          .child(svg(`mods/workspace-chrome/chevron-${folded ? "right" : "down"}.svg`).size(11).flex_none()));
      const empty = h_flex().id(`machine-new-${m ?? "local"}`).h(28).flex_none().px(collapsed ? 0 : 8).gap(7).items_center().rounded(7)
        .text_size(12).text_color(t.dim).hover(s => s.bg(t.hover).text_color(t.foreground))
        .on_click(() => run("space.new", { machine: m ?? "" }))
        .when(collapsed, el => el.w(RAIL_CELL).rounded(6).justify_center().tooltip(`New space on ${m ?? "this computer"}`)
          .child(h_flex().size(18).rounded(5).border_1().border_color(t.dim).items_center().justify_center()
            .child(svg("mods/workspace-chrome/plus.svg").size(10))))
        .when(!collapsed, el => el.child(svg("mods/workspace-chrome/plus.svg").size(12)).child("New space there"));
      if (!collapsed && rebuilt) return [head];
      const cell = collapsed ? railCell : (el) => el;
      return [cell(head), ...(folded ? [] : mine.length ? draw(mine) : [loading(m) ? loadingRow(m) : cell(empty)])];
    });
  }

  // Only what's unusual, after the name: "herdr \u00b7 spike \u21912 \u21931". The repo or
  // branch goes when the name already says it (a worktree is named after its branch),
  // and master/main go: nearly every space is on one. In a repo group, what its
  // header shows goes too.
  gitTail(g, name, t, group) {
    const head = group?.kind === "repo" ? group : {};
    const raw = g.branch ?? "detached";
    const same = (a) => a.toLowerCase() === name.toLowerCase();
    const branch = same(raw) || raw === "master" || raw === "main" || raw === head.branch ? "" : raw;
    const repo = same(g.name) || g.name === head.name ? "" : g.name;
    const counts = head.ahead === undefined;
    return this.tail([repo, branch].filter(Boolean).join(" \u00b7 "), counts ? g.ahead : 0, counts ? g.behind : 0, t);
  }

  tail(where, ahead, behind, t) {
    return h_flex()
      .flex_1()
      .min_w(0)
      .gap(5)
      .justify_end()
      .items_center()
      .text_size(11.5)
      .text_color(t.dim)
      .when(Boolean(where), (el) => el.child(div().min_w(0).truncate().child(where)))
      .when(ahead > 0, (el) => el.child(div().flex_none().text_color(t.ansi2).child(`\u2191${ahead}`)))
      .when(behind > 0, (el) => el.child(div().flex_none().text_color(t.ansi1).child(`\u2193${behind}`)));
  }

  // A group's header, drawn before row `r`, its first: fold chevron, name, and for
  // a repo group what all its spaces share. Click folds, drag moves the group.
  header(r, t) {
    const { group } = r;
    const m = r.w.machine ?? null;
    const hid = `group-${m ?? "local"}-${group.key}`;
    const folded = this.groupsFolded.has(group.key);
    const self = (p) => p?.group === group.key && p.machine === m;
    // Dragged down, a group goes after this one; up, before it.
    const members = this.dragged({ group: group.key, machine: m });
    const down = (p) => {
      const order = spaces().map(s => s.id);
      return order.indexOf(this.dragged(p)[0]) < order.indexOf(members[0]);
    };
    return h_flex().relative().id(hid).h(26).flex_none().px(8).gap(7).items_center().rounded(7).text_size(13).text_color(t.muted)
      .cursor_pointer().hover(s => s.bg(t.hover))
      .when(self(this.pressed) && this.over !== null, el => el.opacity(0.5))
      .when(this.pressed !== null && this.over === hid, el => el.child(div().absolute().left(0).right(0).h(2).bg(t.accent)
        .when(down(this.pressed), line => line.bottom(0))
        .when(!down(this.pressed), line => line.top(0))))
      .on_mouse_down("left", () => {
        this.pressed = { group: group.key, machine: m };
        this.over = null;
      })
      .on_mouse_move((_e, cx) => {
        // Only another group's drag, on the same machine; never a row's.
        const p = this.pressed;
        const over = p?.group && p.machine === m && !self(p) ? hid : null;
        if (p !== null && this.over !== over) {
          this.over = over;
          cx.notify();
        }
      })
      .on_mouse_up("left", (_e, cx) => {
        const p = this.pressed, over = this.over;
        this.pressed = null;
        this.over = null;
        if (p?.group && over === hid) {
          const after = down(p);
          this.dropGroup(p, after ? members.at(-1) : members[0], after);
        } else if (self(p)) {
          folded ? this.groupsFolded.delete(group.key) : this.groupsFolded.add(group.key);
          // Keys of groups that are gone are dropped.
          for (const k of this.groupsFolded) if (!(this.rows ?? []).some(x => x.group?.key === k)) this.groupsFolded.delete(k);
          localStorage.setItem("groups.folded", JSON.stringify([...this.groupsFolded]));
        }
        cx.notify();
      })
      .when(group.kind === "custom", el => el.on_mouse_down("right", () => this.menu("group", group.id, 2)))
      .child(svg(`mods/workspace-chrome/chevron-${folded ? "right" : "down"}.svg`).size(11).flex_none())
      .child(div().min_w(0).truncate().child(group.name))
      .child(group.kind === "repo" ? this.tail(group.branch ?? "", group.ahead ?? 0, group.behind ?? 0, t) : div().flex_1());
  }

  row({ w, i, g, group }, t) {
    const on = w.active;
    const p = this.pressed;
    const from = p?.group ? this.dragged(p)[0] : p;
    const fromIndex = from == null ? -1 : spaces().findIndex(s => s.id === from);
    const colors = shared("space.colors") ?? {};
    const color = colors[w.id] ?? "ansi6";
    const fill = color.startsWith("#") ? color : (MARK[color] ?? t[color]);
    const a = this.lead?.get(w.id);
    const desc = a ? clean(a.title) || a.program?.name : "";
    return v_flex()
      .relative()
      .id(`space-${w.id}`)
      .px(8)
      .when(Boolean(group), (el) => el.pl(22))
      .min_h(30)
      .when(Boolean(desc), (el) => el.py(5))
      .flex_none()
      .justify_center()
      .rounded(8)
      .when(on, (el) => el.bg(t.selected))
      .when(!on, (el) => el.hover((s) => s.bg(t.hover)))
      .when(this.pressed === w.id && this.over !== w.id, (el) => el.opacity(0.5))
      .when(this.pressed !== null && this.over === w.id && this.pressed !== w.id, (el) => el.child(
        div().absolute().left(0).right(0).h(2).bg(t.accent)
          .when(fromIndex < i, line => line.bottom(0))
          .when(fromIndex > i, line => line.top(0)),
      ))
      .on_mouse_down("left", () => {
        this.pressed = w.id;
        this.over = w.id;
      })
      .on_mouse_move((_e, cx) => {
        // Only within the same group and machine: membership changes go through the menu.
        // A group's drag drops only on an ungrouped row of its machine.
        const rows = this.rows ?? [];
        const source = rows.find(r => r.w.id === this.pressed), self = rows.find(r => r.w.id === w.id);
        const p = this.pressed;
        const over = p?.group ? (!group && (w.machine ?? null) === p.machine ? w.id : null)
          : source && self && dropAllowed(source, self) ? w.id : null;
        if (this.pressed !== null && this.over !== over) {
          this.over = over;
          cx.notify();
        }
      })
      .on_mouse_up("left", (_e, cx) => {
        const from = this.pressed;
        const over = this.over;
        this.pressed = null;
        this.over = null;
        if (from?.group) {
          if (over === w.id) this.dropGroup(from, w.id, fromIndex < i);
        } else if (from !== null && over === w.id && from !== w.id) {
          const index = spaces().findIndex(s => s.id === w.id);
          if (index !== -1) run("space.move", { id: from, index: index + 1 });
        } else if (from === w.id) run("space.select", { id: w.id });
        cx.notify();
      })
      .on_mouse_down("right", () => {
        // The other repo groups on its machine, as "Move to" targets.
        const at = new Map((this.rows ?? []).filter(r => r.group?.kind === "repo" && r.group.key !== group?.key && (r.w.machine ?? null) === (w.machine ?? null))
          .map(r => [r.group.key, { key: r.group.key, name: r.group.name }]));
        const repos = [...at.values()];
        this.menu("space", w.id, 7 + (shared("space.groups")?.groups?.length ?? 0) + repos.length, { repos, grouped: Boolean(group) });
      })
      .child(
        h_flex()
          .gap(9)
          .items_center()
          .child(h_flex().size(18).flex_none().rounded(5).bg(fill).items_center().justify_center().text_size(10.5).font_bold().text_color("#ffffff").child([...w.name][0]?.toUpperCase() ?? "?"))
          .child(div().min_w(0).whitespace_normal().text_color(t.foreground).child(w.name))
          .child(g ? this.gitTail(g, w.name, t, group) : div().flex_1()),
      )
      .when(Boolean(desc), (el) => el.child(div().pl(27).min_w(0).whitespace_normal().text_size(11.5).text_color(t.dim).child(desc)));
  }

  compact({ w, i }, t) {
    return railCell(h_flex()
      .id(`space-${w.id}`)
      .relative()
      .w(RAIL_CELL)
      .h(26)
      .rounded(6)
      .justify_center()
      .items_center()
      .when(w.active, (el) => el.bg(t.selected))
      .when(!w.active, (el) => el.hover((s) => s.bg(t.hover)))
      .on_click(() => run("space.select", { id: w.id }))
      .child(div().text_color(w.active ? t.foreground : t.muted).child(String(i + 1)))
      .child(div().absolute().right(5).text_color(tone(t, w.status)).child(glyph(w.status))));
  }

  render() {
    const t = theme();
    const collapsed = narrow();
    const palette = ["ansi6", "ansi3", "ansi4", "ansi5", "ansi2", "ansi1"];
    const sp = spaces();
    const ids = new Set(sp.map(p => p.id));
    const kept = Object.fromEntries(Object.entries(shared("space.colors") ?? {}).filter(([id]) => ids.has(id)));
    let changed = Object.keys(kept).length !== Object.keys(shared("space.colors") ?? {}).length;
    for (const p of sp) {
      if (kept[p.id] || p.name === "~") continue;
      const uses = c => Object.values(kept).filter(v => v === c).length;
      kept[p.id] = palette.reduce((best, c) => uses(c) < uses(best) ? c : best);
      changed = true;
    }
    if (changed) setShared("space.colors", kept);
    // Closed spaces leave their groups, but only once every machine lists its spaces.
    const ms = machines();
    const ready = new Set(ms.filter(m => m.layout === "ready").map(m => m.name));
    if (sp.length && !ms.some(m => m.name === null)) ready.add(null);
    const all = new Set([null, ...ms.map(m => m.name), ...this.machines.map(m => m.name), ...Object.keys(this.reconnecting), ...sp.map(s => s.machine ?? null)]);
    const groups = this.machinesKnown && prune(shared("space.groups"), sp, ready, all);
    if (groups) setShared("space.groups", groups);
    // Each space's most urgent agent: its title is the row's second line.
    this.lead = new Map();
    for (const a of agents()) if ((RANK[a.status] ?? 0) > (RANK[this.lead.get(a.space)?.status] ?? 0)) this.lead.set(a.space, a);
    return v_flex().size_full().min_h(0).bg(t.chrome).text_size(13)
      .child(h_flex().h(31).pl(16).pr(10).items_center().justify_between().text_size(11.5).text_color(t.dim)
        .when(collapsed, el => el.pl(0).pr(0).justify_center())
        .when(!collapsed, el => el.child("Spaces"))
        .child(div().id("space-new").size(26).flex_none().flex().items_center().justify_center().rounded(6).hover(s => s.bg(t.hover).text_color(t.foreground))
          .on_click(() => run("space.new")).child(svg("mods/workspace-chrome/plus.svg").size(14))))
      .child(v_flex().flex_1().min_h(0).px(collapsed ? 0 : 8).pb(14).overflow_y_scrollbar().mode("always")
        .on_mouse_up("left", (_e, cx) => { this.pressed = null; this.over = null; cx.notify(); })
        .children(this.grouped(t, collapsed)));
  }
}
