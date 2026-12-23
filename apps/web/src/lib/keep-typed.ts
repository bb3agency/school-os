/**
 * FR-DDA-268: rows of a form that were read again (after a save, after the line came back, after
 * work elsewhere). A field the person changed from `base` stays as typed; every other field takes
 * what the school has now (`fresh`). Rows and fields not typed follow `fresh`. A field named in
 * `neverEmptied` cannot be saved empty, so an empty one takes what is stored.
 */
export function keepTyped<T extends object>(
  base: Readonly<Record<string, T>>,
  now: Readonly<Record<string, T>>,
  fresh: Readonly<Record<string, T>>,
  neverEmptied: readonly (keyof T)[] = [],
): Record<string, T> {
  return Object.fromEntries(
    Object.entries(fresh).map(([id, row]) => {
      const was = base[id];
      const typed = now[id];
      if (!was || !typed) return [id, row];
      const out = { ...row };
      for (const key of Object.keys(row) as (keyof T)[]) {
        if (typed[key] === "" && neverEmptied.includes(key)) continue;
        if (JSON.stringify(typed[key]) !== JSON.stringify(was[key])) out[key] = typed[key];
      }
      return [id, out];
    }),
  );
}
