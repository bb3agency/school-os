"use client";

import { useEffect, useRef, type RefObject } from "react";

/**
 * True while the component is on the page. Long uploads (file, virus check, start) go on when
 * the person opens another screen; their result must not navigate them away from whatever they
 * are typing there (FR-UX-OFF-010).
 */
export function useMountedRef(): RefObject<boolean> {
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  return mounted;
}
