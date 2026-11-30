// Pure grouping and order rules for the Spaces sidebar. No host imports: Node tests it.

const EMPTY = { groups: [], members: {} };
const mach = (w) => w.machine ?? null;

export const homeKey = (s) => JSON.stringify([s.machine ?? null, s.folder ?? null]);

// `readyMachines`: names whose layout is "ready" (null: this computer). A closed
// space's machine is unknown here, so entries go only when every machine in
// `allMachines` is ready: a sleeping machine does not list its spaces.
export function prune(data, spaces, readyMachines, allMachines) {
  const { groups, members } = data ?? EMPTY;
  if (!readyMachines.size || !allMachines || ![...allMachines].every((m) => readyMachines.has(m))) return null;
  const open = new Set(spaces.map((s) => s.id));
  const kept = Object.fromEntries(Object.entries(members).filter(([id]) => open.has(id)));
  const used = new Set(Object.values(kept));
  const live = groups.filter((g) => used.has(g.id));
  if (Object.keys(kept).length === Object.keys(members).length && live.length === groups.length) return null;
  return { groups: live, members: kept };
}

const same = (xs) => xs.every((x) => x === xs[0]);

function header(key, kind, id, name, items) {
  const gs = items.map((r) => r.g);
  const all = gs.every(Boolean);
  const out = { key, kind, id, name };
  if (all && same(gs.map((g) => g.branch)) && !["main", "master"].includes(gs[0].branch)) out.branch = gs[0].branch;
  if (all && same(gs.map((g) => g.ahead)) && same(gs.map((g) => g.behind))) [out.ahead, out.behind] = [gs[0].ahead, gs[0].behind];
  return out;
}

// One machine's rows in target order: a group sits at its first space's spot,
// a repo group lists main checkouts before worktrees.
function arrange(items, { groups, members }) {
  const names = new Map(groups.map((g) => [g.id, g.name]));
  const keyOf = (r) => (names.has(members[r.w.id]) ? `custom:${members[r.w.id]}` : null);
  const repos = new Map();
  for (const r of items) if (!keyOf(r) && r.home?.repo) repos.set(r.home.repo, (repos.get(r.home.repo) ?? 0) + 1);
  const gkey = (r) => keyOf(r) ?? (repos.get(r.home?.repo) > 1 ? `repo:${r.home.repo}` : null);
  const out = [], done = new Set();
  for (const r of items) {
    const key = gkey(r);
    if (!key) { out.push({ w: r.w, i: r.i, g: r.g, group: null }); continue; }
    if (done.has(key)) continue;
    done.add(key);
    let mem = items.filter((m) => gkey(m) === key);
    const custom = key.startsWith("custom:");
    if (!custom) mem = [...mem.filter((m) => !m.home.linked), ...mem.filter((m) => m.home.linked)];
    const id = custom ? key.slice(7) : undefined;
    const head = header(key, custom ? "custom" : "repo", id, custom ? names.get(id) : mem[0].home.name, mem);
    mem.forEach((m, n) => out.push({ w: m.w, i: m.i, g: m.g, group: { ...head, first: n === 0, last: n === mem.length - 1 } }));
  }
  return out;
}

// `list`: { w, i, home, g }. Each machine keeps its own slots of the Herdr order.
export function layoutRows(list, data) {
  const out = new Array(list.length);
  for (const m of new Set(list.map((r) => mach(r.w)))) {
    const slots = list.flatMap((r, n) => (mach(r.w) === m ? [n] : []));
    arrange(slots.map((n) => list[n]), data ?? EMPTY).forEach((r, k) => (out[slots[k]] = r));
  }
  return out;
}

export const dropAllowed = (from, over) =>
  (from.group?.key ?? null) === (over.group?.key ?? null) && mach(from.w) === mach(over.w);

// `machineOf(id)` finds the end of a machine's section when `beforeId` is null.
export function moveGroup(order, members, beforeId, machineOf = () => null) {
  if (members.includes(beforeId)) return order;
  const moved = order.filter((id) => members.includes(id));
  const rest = order.filter((id) => !members.includes(id));
  let at = rest.indexOf(beforeId);
  if (at < 0) {
    const m = machineOf(moved[0]);
    const last = rest.findLastIndex((id) => machineOf(id) === m);
    if (last < 0) return order;
    at = last + 1;
  }
  return [...rest.slice(0, at), ...moved, ...rest.slice(at)];
}
