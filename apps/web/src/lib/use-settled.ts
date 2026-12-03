import { useEffect, useState } from "react";

/** What is typed, once the typing pauses: one request for a word, not one for each letter. */
export function useSettled(value: string, pauseMs = 250): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), pauseMs);
    return () => window.clearTimeout(timer);
  }, [value, pauseMs]);
  // An emptied box shows the whole list at once.
  return value === "" ? "" : settled;
}
