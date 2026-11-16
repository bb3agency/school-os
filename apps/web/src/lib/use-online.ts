"use client";

import { useSyncExternalStore } from "react";

/**
 * Whether the browser says it is online (ADR-0078; FR-ATT-081, FR-MRK-062): `navigator.onLine`
 * with the `online` and `offline` events (Baseline Widely Available). `false` means surely
 * offline; `true` only means a network is there (the school may still not be reachable), so a
 * save is always tried and its failure handled on its own. The server render assumes online.
 */
function subscribe(onChange: () => void): () => void {
  window.addEventListener("online", onChange);
  window.addEventListener("offline", onChange);
  return () => {
    window.removeEventListener("online", onChange);
    window.removeEventListener("offline", onChange);
  };
}

function snapshot(): boolean {
  return typeof navigator === "undefined" || navigator.onLine !== false;
}

export function useOnline(): boolean {
  return useSyncExternalStore(subscribe, snapshot, () => true);
}
