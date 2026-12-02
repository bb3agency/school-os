import type * as z from "@/lib/zod";

/**
 * A schema for small forms of plain text fields, without shipping zod (about 50 KB): the sign-in
 * pages are the first thing a school loads on a slow line, and "Confirm it's you" is on every
 * page of the console (NFR-PERF-030). `useApiForm` uses only `safeParse` and the issues' path and
 * message, so that is all there is. Anything richer than these rules wants zod.
 */

export interface TextRule {
  /** Cut spaces at both ends. Never for passwords. */
  trim?: boolean;
  /** What the value must look like, and the `validation.*` key when it does not. */
  pattern?: readonly [RegExp, string];
}

type Values<K extends string> = Record<K, string>;

/**
 * Every field is required. `check` looks at all of them once each is filled in (two that must be
 * the same) and returns the fields that are wrong with their `validation.*` keys.
 */
export function textSchema<K extends string>(
  rules: Readonly<Record<K, TextRule>>,
  check?: (values: Values<NoInfer<K>>) => Partial<Values<NoInfer<K>>>,
): z.ZodType<Values<K>> {
  function safeParse(raw: unknown) {
    const given = (raw ?? {}) as Record<string, unknown>;
    const values = {} as Values<K>;
    const issues: { path: string[]; message: string }[] = [];
    for (const [name, rule] of Object.entries(rules) as [K, TextRule][]) {
      const text = typeof given[name] === "string" ? given[name] : "";
      const value = rule.trim ? text.trim() : text;
      values[name] = value;
      if (value === "") issues.push({ path: [name], message: "required" });
      else if (rule.pattern && !rule.pattern[0].test(value)) {
        issues.push({ path: [name], message: rule.pattern[1] });
      }
    }
    if (issues.length === 0 && check) {
      for (const [name, message] of Object.entries(check(values)) as [string, string][]) {
        issues.push({ path: [name], message });
      }
    }
    return issues.length > 0
      ? { success: false as const, error: { issues } }
      : { success: true as const, data: values };
  }
  return { safeParse } as unknown as z.ZodType<Values<K>>;
}

/** The six digits of an authenticator app. */
export const SIX_DIGITS: TextRule = { pattern: [/^\d{6}$/, "sixDigits"] };
