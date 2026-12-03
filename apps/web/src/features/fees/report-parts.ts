"use client";

import { useState } from "react";
import type { Loadable } from "@/lib/loadable";
import { saveText } from "./data";

/**
 * Download a CSV through the API client from a "More" menu item: a stale sign-in first gets
 * the step-up prompt, then the file is saved; nothing is kept in browser storage.
 */
export function useCsvDownload(load: () => Promise<{ name: string; text: string }>) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const run = () => {
    setPending(true);
    setError(undefined);
    load()
      .then(({ name, text }) => saveText(name, text))
      .catch((failure: unknown) => setError(failure))
      .finally(() => setPending(false));
  };
  return { pending, error, run };
}

export function mapLoadable<T, U>(value: Loadable<T>, map: (data: T) => U): Loadable<U> {
  return value.status === "ready" ? { status: "ready", data: map(value.data) } : value;
}
