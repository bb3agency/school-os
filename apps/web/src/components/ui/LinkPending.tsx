"use client";

// Only the status hook: links themselves come from "@/i18n/navigation", which renders this Link.
// eslint-disable-next-line no-restricted-imports
import { useLinkStatus } from "next/link";
import { cn } from "@/lib/cn";

/**
 * "We are going there": a marker inside a `Link` while the next page is still on its way, so a
 * press on a slow connection is answered at once (docs/17 §5.5, FR-UI-043). It shows only after
 * 120ms (`.link-pending`), so on a fast connection nobody ever sees it, and it takes no room. The
 * place it stands in is the caller's: the bar the current page will have, or a line under a card.
 * Decorative: the browser and the page title tell a screen reader about the navigation.
 */
export function LinkPending({ className }: { className?: string }) {
  const { pending } = useLinkStatus();
  if (!pending) return null;
  return <span aria-hidden="true" data-link-pending="" className={cn("link-pending", className)} />;
}
