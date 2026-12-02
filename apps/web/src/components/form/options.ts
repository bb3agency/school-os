import type { ReactNode } from "react";

/** One choice of a `Combobox` or `MultiSelect`. */
export interface ChoiceOption {
  value: string;
  label: string;
  /** A second, quieter text after the label ("1204 · 7-B"); searched too. */
  description?: string | undefined;
  /** Shown at the end of the row (a balance, a status); not searched. */
  meta?: ReactNode;
  /** Other words it can be found by (a code, an old name). */
  keywords?: string | undefined;
  disabled?: boolean | undefined;
}

/** At most this many rows are drawn; the list says how many more there are. */
export const MAX_SHOWN = 100;

const SPLIT = /[\s\-_/.,·()]+/;

export function foldText(text: string): string {
  return text.normalize("NFC").toLocaleLowerCase("en-IN");
}

/**
 * The options that contain every typed word, best first: the label starts with the text, then
 * words of the label do, then anything else; the list's own order breaks ties. Words, not
 * letters in order (`rankItems`): "sai" must not find "Srinivas Ali" in a list of people.
 */
export function matchOptions<T extends ChoiceOption>(options: readonly T[], query: string): T[] {
  const text = foldText(query.trim());
  if (!text) return [...options];
  const words = text.split(SPLIT).filter(Boolean);
  const starts: T[] = [];
  const wordStarts: T[] = [];
  const rest: T[] = [];
  for (const option of options) {
    const label = foldText(option.label);
    const all = `${label} ${foldText(option.description ?? "")} ${foldText(option.keywords ?? "")}`;
    if (!words.every((word) => all.includes(word))) continue;
    if (label.startsWith(text)) starts.push(option);
    else if (words.every((word) => label.split(SPLIT).some((part) => part.startsWith(word))))
      wordStarts.push(option);
    else rest.push(option);
  }
  return [...starts, ...wordStarts, ...rest];
}
