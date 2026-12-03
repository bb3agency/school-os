"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";

export type FilterValues<K extends string> = Partial<Record<K, string>>;

function read<K extends string>(
  params: { get: (name: string) => string | null } | null,
  keys: readonly K[],
): FilterValues<K> {
  const out: FilterValues<K> = {};
  for (const key of keys) {
    const value = params?.get(key);
    if (value) out[key] = value;
  }
  return out;
}

/**
 * A list's filters in the page's address (docs/17 §4.6): after opening a row, Back shows the
 * same list, and the address can be sent to a colleague.
 *
 * Only ids, dates and fixed words belong in `keys`. A name, a phone number or anything else
 * typed about a person stays in the page's memory: addresses end up in the browser's history
 * and in access logs (SEC-008).
 *
 * `set` replaces the address without a new history entry and without asking the server for the
 * page again. `version` changes only when the address changed from outside (Back, the menu's
 * link to the plain list), so a form can start again then and not on its own searches.
 */
export function useUrlFilters<K extends string>(keys: readonly K[]) {
  const current = read(useSearchParams(), keys);
  const address = JSON.stringify(keys.map((key) => current[key] ?? ""));
  const [state, setState] = useState({ values: current, address, version: 0 });
  if (state.address !== address) {
    const same = JSON.stringify(keys.map((key) => state.values[key] ?? "")) === address;
    setState({
      values: same ? state.values : current,
      address,
      version: same ? state.version : state.version + 1,
    });
  }

  function set(values: FilterValues<K>) {
    const url = new URL(window.location.href);
    for (const key of keys) {
      const value = values[key];
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    if (url.href !== window.location.href) {
      window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
    }
    setState((now) => ({ ...now, values }));
  }

  return { values: state.values, set, version: state.version };
}
