"use client";

import { useOptimistic, useTransition } from "react";
import { useRouter } from "@/i18n/navigation";

/**
 * Filters that live in the page's address and apply as soon as they are chosen (docs/17 §4.3):
 * the control shows the new choice at once and the list follows, with no "Apply" to press.
 *
 * ```tsx
 * const { shown, apply } = useInstantFilters(filters, certificatesHref);
 * <SegmentedControl value={shown.status ?? ""} onValueChange={(v) => apply({ ...shown, status })} />
 * ```
 *
 * For one or two filters with a short list of choices. A form with several boxes keeps its
 * button, so a person who sets three filters waits for one list, not for three.
 */
export function useInstantFilters<T>(filters: T, href: (filters: T) => string) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [shown, show] = useOptimistic(filters);
  function apply(next: T) {
    startTransition(() => {
      show(next);
      // Replaced, not pushed: Back leaves the list instead of undoing one filter at a time.
      router.replace(href(next), { scroll: false });
    });
  }
  return { shown, apply, pending };
}
