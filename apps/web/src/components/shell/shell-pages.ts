"use client";

import { createContext, useContext } from "react";
import type { IconName } from "@/components/ui/Icon";

/** A page of the console this person may open (already filtered by permission and feature). */
export interface ReachablePage {
  href: string;
  label: string;
  /** The group it stands in ("Fees"). */
  hint?: string;
  words?: string;
  icon?: IconName;
}

/** The pages the menu and the search offer, for screens that point elsewhere (Ask, FR-FIT-134). */
export const ShellPages = createContext<readonly ReachablePage[]>([]);

export function useShellPages(): readonly ReachablePage[] {
  return useContext(ShellPages);
}

const SPLIT = /[^\p{L}\p{N}]+/u;
/** Words of a question that say nothing about where its answer is kept. */
const EMPTY_WORDS = new Set(
  (
    "a an and any are as at be been but by can could did do does for from give has have he her " +
    "his how i if in is it its last list many me much my new no not of on or our pending please school " +
    "schools she show student students child children boy girl tell that the their them there " +
    "this today to us was we were what when where which who whom whose why will with year you"
  ).split(" "),
);

function words(text: string): string[] {
  return text
    .normalize("NFC")
    .toLocaleLowerCase()
    .split(SPLIT)
    .filter((word) => word.length > 1);
}

/** "dues" and "due", "certificates" and "certificate": the same word for finding a page. */
function same(a: string, b: string): boolean {
  if (a === b) return true;
  const [short, long] = a.length < b.length ? [a, b] : [b, a];
  return short.length >= 3 && (long === `${short}s` || long === `${short}es`);
}

/**
 * Pages that may hold the answer to a question, by its words (FR-FIT-134): at most `most`, the best
 * first. Plain matching of the words of each page, no AI: it runs when the AI found nothing.
 */
export function pagesForQuestion(
  pages: readonly ReachablePage[],
  question: string,
  most = 3,
): ReachablePage[] {
  const asked = [...new Set(words(question))].filter((word) => !EMPTY_WORDS.has(word));
  if (asked.length === 0) return [];
  return pages
    .map((page, order) => {
      const label = words(page.label);
      const more = words(page.words ?? "");
      let score = 0;
      for (const word of asked) {
        if (label.some((own) => same(own, word))) score += 3;
        else if (more.some((own) => same(own, word))) score += 2;
      }
      return { page, order, score };
    })
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score || a.order - b.order)
    .slice(0, most)
    .map((entry) => entry.page);
}
