/** What the live crawl looks for in a screen's words (e2e/live-crawl.spec.ts; FR-QA5-075). */

const UNREADABLE: ReadonlyArray<readonly [RegExp, string]> = [
  [/\b(undefined|NaN|Invalid Date|Infinity)\b|\[object Object\]/, "a value that is not one"],
  [/(^|[\s:(])null([\s,.)]|$)/m, "a value that is not one"],
  [/MISSING_MESSAGE|\{[a-zA-Z]+(, (plural|select|number|date)[^}]*)?\}/, "a message left unfilled"],
  // A message key: words joined by dots with a capital inside (school.home.emptyText).
  [/(^|\s)[a-z][a-zA-Z]+(\.[a-zA-Z0-9_]+)+\.?[a-z]+[A-Z][a-zA-Z]*(\s|$)/, "a message key"],
  // A code from the API shown as it is (office_admin, not_started).
  [/(^|[\s(])[a-z]+(_[a-z]+)+([\s),.:]|$)/m, "a code instead of words"],
];

export function textProblems(text: string): string[] {
  return UNREADABLE.flatMap(([pattern, what]) => {
    const hit = pattern.exec(text);
    if (!hit) return [];
    const around = text.slice(Math.max(0, hit.index - 40), hit.index + hit[0].length + 40);
    return [`text: ${what}: "${around.replace(/\s+/g, " ").trim()}"`];
  });
}

/** Words squeezed into a ribbon: many lines of a few letters (runs in the browser). */
export function ribbonText(): string[] {
  const out: string[] = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node && out.length < 5; node = walker.nextNode()) {
    const text = (node.textContent ?? "").trim();
    const el = node.parentElement;
    if (text.length < 12 || !el || el.closest(".sr-only, [hidden], svg, script, style, option"))
      continue;
    // What a closed <details> holds is laid out where it would open, not shown.
    if (el.closest("details:not([open])") && !el.closest("summary")) continue;
    const s = getComputedStyle(el);
    if (s.visibility === "hidden" || s.clip.startsWith("rect(0")) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const lines = new Set(Array.from(range.getClientRects()).map((r) => Math.round(r.top))).size;
    const letters = text.length / Math.max(lines, 1);
    if ((lines >= 4 && letters < 7) || (lines >= 9 && letters < 13))
      out.push(`${lines} lines: "${text.slice(0, 60)}"`);
  }
  return out;
}

/** Pieces of text drawn on top of each other (runs in the browser; self-contained). */
export function overlappingText(): string[] {
  const scope =
    document.querySelector("dialog[open]") ?? document.querySelector("main") ?? document.body;
  type Box = { left: number; right: number; top: number; bottom: number };
  const pieces: Array<{ el: Element; r: Box; text: string }> = [];
  const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node && pieces.length < 1500; node = walker.nextNode()) {
    const text = (node.textContent ?? "").trim();
    const el = node.parentElement;
    if (!text || !el || el.closest(".sr-only, [hidden], svg, option, details:not([open])"))
      continue;
    const s = getComputedStyle(el);
    if (s.visibility === "hidden" || s.opacity === "0" || s.clip.startsWith("rect(0")) continue;
    // What is docked, sticky or an open menu lies over the page on purpose; what a scroll box
    // holds outside its own edges is not on screen.
    let layered = false;
    const edge: Box = { left: -1e6, right: 1e6, top: -1e6, bottom: 1e6 };
    for (let p: Element | null = el; p && p !== scope; p = p.parentElement) {
      const ps = getComputedStyle(p);
      if (/sticky|fixed/.test(ps.position) || ps.zIndex !== "auto") layered = true;
      if (!/(auto|scroll|hidden|clip)/.test(ps.overflowX + ps.overflowY)) continue;
      const box = p.getBoundingClientRect();
      edge.left = Math.max(edge.left, box.left);
      edge.right = Math.min(edge.right, box.right);
      edge.top = Math.max(edge.top, box.top);
      edge.bottom = Math.min(edge.bottom, box.bottom);
    }
    if (layered) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const line of Array.from(range.getClientRects())) {
      const r: Box = {
        left: Math.max(line.left, edge.left),
        right: Math.min(line.right, edge.right),
        top: Math.max(line.top, edge.top),
        bottom: Math.min(line.bottom, edge.bottom),
      };
      if (r.right - r.left > 2 && r.bottom - r.top > 2) pieces.push({ el, r, text });
    }
  }
  const out = new Set<string>();
  for (let i = 0; i < pieces.length && out.size < 5; i += 1) {
    for (let j = i + 1; j < pieces.length; j += 1) {
      const a = pieces[i];
      const b = pieces[j];
      if (!a || !b || a.el === b.el) continue;
      const x = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
      const y = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
      if (x > 3 && y > 0.45 * Math.min(a.r.bottom - a.r.top, b.r.bottom - b.r.top)) {
        out.add(`"${a.text.slice(0, 40)}" on "${b.text.slice(0, 40)}"`);
        break;
      }
    }
  }
  return [...out];
}
