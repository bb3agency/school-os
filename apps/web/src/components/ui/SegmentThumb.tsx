/**
 * The white surface under the selected segment of a track (`SegmentedControl`, segmented `Tabs`).
 * Each selected item holds its own, so the server's HTML is already right; `useSlidingThumb`
 * (lib/use-feel.ts) slides it over from the previous choice. The track is `isolate` and the item
 * `relative`, so the thumb passes under every label, never over one.
 */
export function SegmentThumb() {
  return (
    <span
      aria-hidden="true"
      data-thumb=""
      className="absolute -inset-px -z-10 origin-top-left rounded-md border border-border bg-surface shadow-raised"
    />
  );
}
