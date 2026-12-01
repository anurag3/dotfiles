// Pure cap and height rules for the Agents sidebar. No host imports: Node tests it.

const CAPPED = new Set(["sec-3", "sec-2"]);

// Done and Working share `limit` rows, in list order. A group keeps its full count
// in `total`; a capped group with no shown rows goes. `hidden` counts the rows cut,
// also when showAll lifts the cap, so the caller can offer "Show less".
export function cap(groups, limit, showAll) {
  let left = limit;
  let hidden = 0;
  const out = [];
  for (const g of groups) {
    const total = g.members.length;
    if (!CAPPED.has(g.id)) {
      out.push({ ...g, total });
      continue;
    }
    const shown = g.members.slice(0, left);
    left -= shown.length;
    hidden += total - shown.length;
    if (shown.length || showAll) out.push({ ...g, total, members: showAll ? g.members : shown });
  }
  return { groups: out, hidden };
}

const clamp = (n) => Math.min(480, Math.max(90, n));

// Content height in px: title bar, group headers, agent rows (`fullRows` are the
// 44px ones), sub-agent rows and the overflow row, plus bottom space.
export function paneHeight({ headers = 0, rows = 0, fullRows = 0, subs = 0, overflow = 0, empty = false }) {
  if (empty) return clamp(41 + 70);
  return clamp(41 + 30 * headers + 30 * rows + 44 * fullRows + 26 * subs + 26 * overflow + 14);
}
