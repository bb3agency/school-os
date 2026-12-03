/**
 * Classes for a native `<progress>`: the browser's own is a grey and green bar in Chrome and
 * something else in Firefox. Same track and fill as `JobProgress`; the element keeps its role,
 * value and name (CSP-safe, no style attribute). The number always stands beside it in words.
 */
export const progressClasses =
  "h-2 w-full appearance-none overflow-hidden rounded-full border-0 bg-chart-track " +
  "[&::-webkit-progress-bar]:bg-chart-track [&::-webkit-progress-value]:bg-accent " +
  "[&::-moz-progress-bar]:bg-accent";
