import { cn } from "@/lib/cn";
import { Icon, type IconName } from "./Icon";

/**
 * Colour means state (docs/17 §2): `neutral` names a thing, the rest say how it stands. The words
 * beside the tile always say the same, so a tile is never the only signal.
 */
export type IconTileTone = "neutral" | "accent" | "success" | "warning" | "danger" | "inverse";

const tones: Record<IconTileTone, string> = {
  neutral: "border-border bg-surface-muted text-ink-muted",
  accent: "border-info-border bg-accent-soft text-accent-strong",
  success: "border-positive-border bg-success-soft text-success-ink",
  warning: "border-warning-border/40 bg-warning-soft text-warning-ink",
  danger: "border-danger/25 bg-danger-soft text-danger",
  // On the near-black primary card.
  inverse: "border-transparent bg-white/15 text-on-action",
};

/**
 * The one frame for an icon that stands for a thing or a state: home work rows, task cards, KPI
 * corners, choosers. Decorative (`aria-hidden`). Not for buttons (`IconButton`) and not for every
 * heading: a tile on each section says nothing. Idea from Calevate's `iconTile`.
 *
 *   <IconTile icon="shieldCheck" tone={blockers > 0 ? "danger" : "success"} />
 */
export function IconTile({
  icon,
  tone = "neutral",
  size = "md",
  className,
}: {
  icon: IconName;
  tone?: IconTileTone;
  /** `sm` 32px (a KPI corner), `md` 40px (a row). */
  size?: "sm" | "md";
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      data-tone={tone}
      className={cn(
        "flex shrink-0 items-center justify-center rounded-lg border print:border-black print:bg-white print:text-black",
        size === "sm" ? "size-8" : "size-10",
        tones[tone],
        className,
      )}
    >
      <Icon name={icon} className={size === "sm" ? "size-4" : "size-5"} />
    </span>
  );
}
