import { useTranslations } from "next-intl";
import { buttonClasses } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { cn } from "@/lib/cn";
import { PLAN_PRICES, rupees } from "./catalogue";
import { mailtoHref } from "./links";
import { WhatsAppLink } from "./WhatsAppLink";

export const PLANS = ["shared", "dedicated"] as const;
const POINTS = ["one", "two", "three", "four"] as const;

/**
 * The two plans (docs/16, ADR-0015, ADR-0038): Shared on a white card, Dedicated on the dark
 * card, each with the published starting price before GST and the one-time implementation and
 * data verification fee first (from `catalogue.ts`). `compact` for the home page teaser; the
 * pricing page adds who it is for and the "Talk to us" link.
 */
export function PlanCards({
  headingLevel = 2,
  compact = false,
  contactEmail = null,
  whatsappNumber = null,
}: {
  headingLevel?: 2 | 3;
  compact?: boolean;
  contactEmail?: string | null;
  whatsappNumber?: string | null;
}) {
  const t = useTranslations("marketing");
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return (
    <>
      {PLANS.map((plan) => {
        const dark = plan === "dedicated";
        return (
          <article
            key={plan}
            aria-labelledby={`plan-${plan}`}
            className={cn(
              "flex h-full flex-col rounded-2xl border p-6 md:p-8 print:break-inside-avoid",
              dark ? "mk-night border-transparent" : "border-border bg-surface shadow-card",
            )}
          >
            <Heading
              id={`plan-${plan}`}
              className={cn(
                "mk-title text-3xl font-normal md:text-4xl",
                dark ? "text-white" : "text-ink",
              )}
            >
              {t(`pricing.${plan}.name`)}
            </Heading>
            {/* The price first: it is what a school compares. Always from catalogue.ts. */}
            <p className={cn("num mt-4 text-3xl font-semibold", dark ? "text-white" : "text-ink")}>
              {t("pricing.price.monthly", { amount: rupees(PLAN_PRICES[plan].monthlyInr) })}
            </p>
            <p className={cn("num mt-1 text-sm", dark ? "mk-night-muted" : "text-ink-muted")}>
              {t("pricing.price.oneTime", { amount: rupees(PLAN_PRICES[plan].oneTimeFeeInr) })}
            </p>
            <p className={cn("text-sm", dark ? "mk-night-muted" : "text-ink-muted")}>
              {t("pricing.price.label")}
            </p>
            <p
              className={cn(
                "mt-6 border-t pt-6",
                dark ? "border-white/15" : "border-border",
                dark ? "mk-night-muted" : "text-ink-muted",
              )}
            >
              {t(`pricing.${plan}.summary`)}
            </p>
            {!compact ? (
              <p className={cn("mt-3", dark ? "text-white" : "text-ink")}>
                <span className="font-semibold">{t("pricing.forLabel")}: </span>
                {t(`pricing.${plan}.for`)}
              </p>
            ) : null}
            <ul className="mt-6 flex-1 space-y-3">
              {POINTS.map((point) => (
                <li key={point} className="flex gap-3">
                  <Icon
                    name="checkCircle"
                    className={cn("mt-0.5 size-5", dark ? "text-positive-border" : "text-success")}
                  />
                  <span className={dark ? "text-white" : "text-ink"}>
                    {t(`pricing.${plan}.points.${point}`)}
                  </span>
                </li>
              ))}
            </ul>
            {!compact && (contactEmail || whatsappNumber) ? (
              <div className="mt-8 flex flex-wrap gap-2">
                {contactEmail ? (
                  <a
                    href={mailtoHref(contactEmail)}
                    className={cn(buttonClasses(dark ? "inverse" : "primary", "md"), "mk-press")}
                  >
                    {t("cta.talk")}
                    <span className="sr-only">: {t(`pricing.${plan}.name`)}</span>
                  </a>
                ) : null}
                {whatsappNumber ? (
                  <WhatsAppLink
                    number={whatsappNumber}
                    variant={dark ? "inverse" : "secondary"}
                    size="md"
                    context={t(`pricing.${plan}.name`)}
                  />
                ) : null}
              </div>
            ) : null}
          </article>
        );
      })}
    </>
  );
}
