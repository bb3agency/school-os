"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type * as z from "@/lib/zod";
import {
  clearEntryDraft,
  readEntryDraft,
  writeEntryDraft,
  type DraftOwner,
  type EntryDraft,
} from "./entry-drafts";

export interface UseEntryDraft<T> {
  /** A kept draft waiting for the person's answer (Restore or Discard); null otherwise. */
  offer: EntryDraft<T> | null;
  /** Take the offered draft; the caller puts `data` back into its form. */
  restore: () => T | null;
  /** Throw the offered (or current) draft away. */
  discard: () => void;
  /** After a successful save: forget the draft. */
  clear: () => void;
  /** False when the device would not keep the last change (blocked or full storage). */
  kept: boolean;
}

/**
 * The shared hook behind unsaved entry recovery (ADR-0078, lead decision D95; FR-MRK-061).
 *
 * Reads this person's draft for `screen` and `scope` once, when the screen opens, and offers
 * it; nothing is sent or put back into the form until the person presses Restore. While the
 * offer is open the kept draft is left alone; after the answer every change of `data` is kept
 * (`dirty`) or the draft removed (nothing unsaved). `owner` null (GET /me not loaded) keeps
 * nothing. Mount the screen with a `key` per scope so a new scope reads its own draft.
 */
export function useEntryDraft<T>({
  screen,
  owner,
  scope,
  schema,
  data,
  dirty,
}: {
  screen: string;
  owner: DraftOwner | null;
  scope: readonly string[];
  schema: z.ZodType<T>;
  data: T;
  dirty: boolean;
}): UseEntryDraft<T> {
  const [offer, setOffer] = useState<EntryDraft<T> | null>(() =>
    owner ? readEntryDraft(screen, owner, scope, schema) : null,
  );
  const [kept, setKept] = useState(true);
  const scopeKey = scope.join(".");
  const tenant = owner?.tenant ?? null;
  const member = owner?.member ?? null;
  const schemaRef = useRef(schema);
  const scopeRef = useRef(scope);
  useEffect(() => {
    schemaRef.current = schema;
    scopeRef.current = scope;
  });

  useEffect(() => {
    if (offer || !tenant || !member) return;
    const who = { tenant, member };
    const parts = scopeRef.current;
    if (dirty) {
      const ok = writeEntryDraft(screen, who, parts, data, schemaRef.current);
      // Reported only on a change; the screen says once that no copy is kept on this computer.
      queueMicrotask(() => setKept(ok));
    } else {
      clearEntryDraft(screen, who, parts);
    }
  }, [data, dirty, offer, screen, scopeKey, tenant, member]);

  const restore = useCallback(() => {
    const taken = offer?.data ?? null;
    setOffer(null);
    return taken;
  }, [offer]);

  const discard = useCallback(() => {
    setOffer(null);
    if (tenant && member) clearEntryDraft(screen, { tenant, member }, scopeRef.current);
  }, [screen, tenant, member]);

  const clear = useCallback(() => {
    if (tenant && member) clearEntryDraft(screen, { tenant, member }, scopeRef.current);
  }, [screen, tenant, member]);

  return { offer, restore, discard, clear, kept };
}
