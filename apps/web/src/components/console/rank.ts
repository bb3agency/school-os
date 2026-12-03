/*
 * Ranking for the command palette.
 *
 * Adapted from interior.dev (github.com/ddoemonn/interior @3148000), MIT License,
 * Copyright (c) 2026 ozzy; via the Calevate reference copy in
 * docs/design/reference/calevate/components/interior/command-palette.tsx. Full notice:
 * ./LICENSE-interior. Changes: typed for SchoolOS (strict, no `any`), NFC-normalised and
 * case-folded text so Telugu and accented labels match as typed. Since FR-FIT-133 a page matches by
 * words, not by its letters in order: "ravi" found "Retention and archive" that way, and Enter
 * opened it instead of the child.
 */

export interface RankItem {
  id: string;
  label: string;
  /** Extra text the query may match (a synonym, the group, a path). */
  keywords?: string;
}

function fold(text: string): string {
  return text.normalize("NFC").toLocaleLowerCase();
}

const WORDS = /[\s\-_/.:,()]+/;

/**
 * Score of `query` (already folded) in `text`; -1 when it does not match. Every word typed must
 * begin a word of the text ("cer reg" finds "Certificate registers"), never stand inside one: the
 * names of children do ("ali" in "personality").
 */
export function scoreOne(text: string, query: string): number {
  const folded = fold(text);
  const words = folded.split(WORDS).filter(Boolean);
  let total = folded.startsWith(query) ? 24 : 0;
  for (const part of query.split(WORDS).filter(Boolean)) {
    const at = words.findIndex((word) => word.startsWith(part));
    if (at < 0) return -1;
    total += 12 + (words[at] === part ? 6 : 0) - Math.min(at, 6);
  }
  return total;
}

/**
 * Items whose label (or, lower, label and keywords together) has every word of the query, best
 * first; the list order breaks ties. An empty query returns every item in order.
 */
export function rankItems<T extends RankItem>(items: readonly T[], query: string): T[] {
  const q = fold(query.trim());
  if (!q) return [...items];
  const scored: Array<{ item: T; score: number; order: number }> = [];
  items.forEach((item, order) => {
    const direct = scoreOne(item.label, q);
    const aliased = item.keywords ? scoreOne(`${item.label} ${item.keywords}`, q) : -1;
    if (direct < 0 && aliased < 0) return;
    // A page named so comes before one that is only also called so.
    const best = Math.max(direct < 0 ? direct : direct + 20, aliased);
    scored.push({ item, score: best - item.label.length * 0.05, order });
  });
  scored.sort((a, b) => b.score - a.score || a.order - b.order);
  return scored.map((entry) => entry.item);
}
