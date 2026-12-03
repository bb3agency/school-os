import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { cardClasses } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { cn } from "@/lib/cn";

export type ChecklistState = "done" | "todo" | "off" | "locked";

export interface ChecklistItem {
  id: string;
  title: ReactNode;
  state: ChecklistState;
  /** The state in words, as a `Badge`; required, so it is never colour or an icon alone. */
  status: ReactNode;
  /** What was counted ("19 of 24 sections have a class teacher"). */
  detail?: ReactNode;
  /** What to do, or why nothing is to be done. */
  help?: ReactNode;
  /** One link or button that goes and does it. */
  action?: ReactNode;
}

/**
 * What is left to do, one line per step, with the first open step picked out. After the owner's
 * Calevate `checklist`, rewritten for SchoolOS.
 *
 * ```tsx
 * <Checklist label={t("steps")} items={items} />
 * ```
 *
 * The page counts ("2 of 6 steps done", `ProgressRing`); the list never works anything out.
 * For a job done in one go, in order, use `Steps`. `headingLevel` follows the page's headings.
 */
export function Checklist({
  label,
  labelledBy,
  items,
  headingLevel = 3,
}: {
  label?: string;
  labelledBy?: string;
  items: readonly ChecklistItem[];
  headingLevel?: 2 | 3 | 4;
}) {
  const t = useTranslations("formKit.checklist");
  const Heading = `h${headingLevel}` as const;
  const next = items.find((item) => item.state === "todo")?.id;
  return (
    <ol
      aria-label={label}
      aria-labelledby={labelledBy}
      className={cn(cardClasses({ padding: "none" }), "divide-y divide-border")}
    >
      {items.map((item) => (
        <li
          key={item.id}
          aria-current={item.id === next ? "step" : undefined}
          className={cn(
            "flex gap-3 p-4 first:rounded-t-xl last:rounded-b-xl",
            item.id === next && "bg-accent-soft",
          )}
        >
          <span
            aria-hidden="true"
            className={cn(
              "mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full",
              item.state === "done"
                ? "bg-accent text-on-accent"
                : item.state === "todo"
                  ? "border-2 border-border-control bg-surface"
                  : "bg-surface-sunken text-ink-muted",
            )}
          >
            {item.state === "todo" ? null : (
              <Icon
                name={item.state === "done" ? "check" : item.state === "off" ? "minus" : "lock"}
                className="size-3"
              />
            )}
          </span>
          {/* The action drops under the text when both do not fit, instead of squeezing it. */}
          <div className="flex min-w-0 flex-1 flex-wrap items-start justify-between gap-x-4 gap-y-2">
            <div className="min-w-0 flex-[1_1_20rem] space-y-1">
              {item.id === next ? (
                <p className="text-xs font-semibold text-accent-strong">{t("next")}</p>
              ) : null}
              <div className="flex flex-wrap items-center gap-2">
                <Heading className="min-w-0 font-semibold break-anywhere text-ink">
                  {item.title}
                </Heading>
                {item.status}
              </div>
              {item.detail ? <p className="num text-sm text-ink">{item.detail}</p> : null}
              {item.help ? <p className="text-sm text-ink-muted">{item.help}</p> : null}
            </div>
            {item.action}
          </div>
        </li>
      ))}
    </ol>
  );
}
