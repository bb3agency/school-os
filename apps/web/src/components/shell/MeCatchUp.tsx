"use client";

import { useEffect } from "react";
import { useRouter } from "@/i18n/navigation";
import { useStaffMeQuery } from "@/lib/bff/staff-me";

/** Ask the layout again after this long, when its first try still did not get /me. */
export const CATCH_UP_AGAIN_MS = 10_000;
const CATCH_UP_TRIES = 3;

/**
 * FR-DDA-185: for the console's layout when the server could not read GET /me (the API was slow
 * or answered an error). The menu then holds only the entries that need no permission. When /me
 * answers in the browser, the layout is drawn again, which brings this person's own menu and the
 * school's switches without a reload (the page and what is typed on it stay).
 */
export function MeCatchUp(): null {
  const router = useRouter();
  const answered = useStaffMeQuery().data !== undefined;
  useEffect(() => {
    if (!answered) return;
    let tries = 1;
    router.refresh();
    const again = setInterval(() => {
      tries += 1;
      router.refresh();
      if (tries >= CATCH_UP_TRIES) clearInterval(again);
    }, CATCH_UP_AGAIN_MS);
    return () => clearInterval(again);
  }, [answered, router]);
  return null;
}
