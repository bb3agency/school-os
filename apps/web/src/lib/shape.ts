/**
 * Checks for the small records a screen keeps on this device (unsent attendance, marks not saved
 * yet; ADR-0078), without zod: the attendance and marks screens are opened every morning, and the
 * validation library alone is 34 KB of their first load (FR-SHW-061). Forms use zod
 * (`lib/validation`); anything richer than these rules wants zod too.
 *
 * As strict as the zod schemas they replace: a value of another type, a text that does not match
 * and a number that is not finite are refused, and keys nobody named are dropped.
 * `lib/shape.test.ts` runs both on the same values.
 */

/** Returns the value (rebuilt, without unknown keys) or throws `Refused`. */
export type Check<T> = (value: unknown) => T;

class Refused extends Error {}

function refuse(): never {
  throw new Refused("refused");
}

export const text =
  (pattern?: RegExp, max = Infinity, min = 0): Check<string> =>
  (value) =>
    typeof value === "string" &&
    value.length <= max &&
    value.length >= min &&
    (!pattern || pattern.test(value))
      ? value
      : refuse();

export const finite: Check<number> = (value) =>
  typeof value === "number" && Number.isFinite(value) ? value : refuse();

/** A whole number from 0. */
export const count: Check<number> = (value) =>
  Number.isSafeInteger(value) && (value as number) >= 0 ? (value as number) : refuse();

/** A whole number from 1. */
export const positive: Check<number> = (value) => (count(value) > 0 ? (value as number) : refuse());

export const flag: Check<boolean> = (value) => (typeof value === "boolean" ? value : refuse());

export const oneOf =
  <T extends string | number>(...allowed: readonly T[]): Check<T> =>
  (value) =>
    (allowed as readonly unknown[]).includes(value) ? (value as T) : refuse();

export const anything: Check<unknown> = (value) => value;

export const list =
  <T>(item: Check<T>, min: number, max: number): Check<T[]> =>
  (value) =>
    Array.isArray(value) && value.length >= min && value.length <= max
      ? value.map((entry) => item(entry))
      : refuse();

function entries(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : refuse();
}

/** Any number of keys, each of which must match. */
export const record =
  <T>(key: RegExp, item: Check<T>): Check<Record<string, T>> =>
  (value) =>
    Object.fromEntries(
      Object.entries(entries(value)).map(([name, entry]) => [
        key.test(name) ? name : refuse(),
        item(entry),
      ]),
    );

/** Exactly these keys; others are dropped. */
export const fields =
  <T extends object>(checks: { [K in keyof T]: Check<T[K]> }): Check<T> =>
  (value) => {
    const given = entries(value);
    const out: Partial<T> = {};
    for (const name of Object.keys(checks) as (keyof T & string)[]) {
      out[name] = checks[name](given[name]);
    }
    return out as T;
  };

/** What reads a kept record: one of these shapes, or a zod schema. */
export interface Shape<T> {
  safeParse: (value: unknown) => { success: true; data: T } | { success: false };
}

export function shape<T>(check: Check<T>): Shape<T> {
  return {
    safeParse(value) {
      try {
        return { success: true, data: check(value) };
      } catch (error) {
        if (error instanceof Refused) return { success: false };
        throw error;
      }
    },
  };
}
