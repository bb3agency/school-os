/**
 * Was the last thing the person did a pointer press or a key press? (docs/17 §5.5, FR-UI-041.)
 *
 * The frequency gate in code: someone who works from the keyboard presses the same keys hundreds
 * of times a day, so tab panels, pages, menus and the selected segment move only after a pointer
 * press and change at once after a key press. Until the first press it counts as the keyboard:
 * nothing moves on a page that has just loaded.
 */
let pointer = false;
let listening = false;

/** Starts listening (once for the page). Every hook that asks calls it from an effect. */
export function watchInput(): void {
  if (listening || typeof document === "undefined") return;
  listening = true;
  const options = { capture: true, passive: true } as const;
  document.addEventListener("pointerdown", () => (pointer = true), options);
  document.addEventListener("keydown", () => (pointer = false), options);
}

/** True when the last input was a mouse, pen or finger. */
export function usedPointer(): boolean {
  return pointer;
}
