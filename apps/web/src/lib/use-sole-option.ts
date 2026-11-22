import { useEffect, useRef } from "react";

/**
 * FR-UX-SEL-001 (T2-1): a picker whose caller can reach exactly one option (a class teacher with
 * one section, a subject teacher with one allocated section) chooses it by itself, once, when
 * the options have loaded and nothing is chosen yet. With several options nothing is chosen:
 * the person picks. Only the first load counts, so a person who clears the choice keeps it
 * cleared and a later refetch never changes what they see.
 */
export function useSoleOption(
  ids: readonly string[],
  ready: boolean,
  value: string,
  choose: (id: string) => void,
): void {
  const settled = useRef(false);
  const only = ids.length === 1 ? ids[0] : undefined;
  useEffect(() => {
    if (settled.current || !ready) return;
    settled.current = true;
    if (value === "" && only !== undefined) choose(only);
  }, [ready, only, value, choose]);
}
