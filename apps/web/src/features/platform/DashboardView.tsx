import type { PlatformDashboard } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { Card, cardClasses } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Icon, type IconName } from "@/components/ui/Icon";
import { IconTile } from "@/components/ui/IconTile";
import { PageHeader } from "@/components/ui/PageHeader";
import { ProgressRing } from "@/components/ui/ProgressRing";
import { KpiCard } from "@/components/ui/StatCard";
import { TickValue } from "@/components/ui/TickValue";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/cn";
import { formatCount, formatDate, formatInr } from "@/lib/format";
import { IncidentClockAlerts } from "./incidents/IncidentClockAlerts";

type Counts = Record<string, number> | null | undefined;

/** The platform dashboard KPIs, including `plan_limit_alerts` (D57). */
type DashboardKpis = PlatformDashboard;

function sum(counts: Counts): number | null {
  if (!counts) return null;
  return Object.values(counts).reduce((total, value) => total + value, 0);
}

interface Tile {
  key: string;
  label: string;
  value: string | null;
  comparison?: ReactNode;
  aside?: ReactNode;
  /** The list behind the number. */
  href?: string;
}

/** The four numbers an operator looks at first; the others stand in one strip under them. */
const LEAD = ["mrr", "active", "pastDue", "fleet"];

interface AttentionItem {
  key: string;
  icon: IconName;
  text: string;
  href: string;
  linkLabel: string;
}

/**
 * C14 dashboard (docs/16 §5.1). The API leaves a tile null when the operator lacks its read
 * permission; such tiles are not shown. Counts only, never student data. The "needs
 * attention" list is built from the same numbers (nothing is estimated) and links to the
 * filtered list that explains each one. Holders of `platform.incidents.read` also see the
 * incident clocks that are due soon or overdue (D49 part 2) above the tiles. Holders of
 * `platform.usage.read` see the schools at a plan limit this billing period (D57).
 */
export function DashboardView({
  kpis,
  notice,
  liveClocks,
}: {
  kpis: DashboardKpis | null;
  /** Shown under the page header, e.g. a load error. */
  notice?: ReactNode;
  /** The incident clocks as last asked (every minute), newer than the KPI snapshot (WP-05). */
  liveClocks?: DashboardKpis["incident_clocks"];
}) {
  const t = useTranslations("platform.dashboard");
  const tp = useTranslations("platform");
  const tc = useTranslations("common");
  const locale = useLocale();
  const count = (value: number | null | undefined) => formatCount(value, locale);

  const schools = kpis?.schools_by_status;
  const fleet = kpis?.fleet_by_status;
  const tickets = kpis?.open_tickets_by_priority;
  const planLimits = kpis?.plan_limit_alerts;
  // Shown only when the snapshot has the clocks (the operator may read incidents).
  const incidentClocks = kpis?.incident_clocks ? (liveClocks ?? kpis.incident_clocks) : null;
  const fleetTotal = sum(fleet);
  const cards: Tile[] = [];
  const add = (present: boolean, tile: Tile) => {
    if (kpis === null || present) cards.push(tile);
  };

  add(kpis?.mrr_inr != null, {
    key: "mrr",
    label: t("mrr"),
    value: formatInr(kpis?.mrr_inr, locale),
  });
  add(kpis?.arr_inr != null, {
    key: "arr",
    label: t("arr"),
    value: formatInr(kpis?.arr_inr, locale),
  });
  add(schools != null, {
    key: "active",
    href: "/platform/schools?status=active",
    label: t("activeSchools"),
    value: count(schools ? (schools.active ?? 0) : null),
    ...(schools
      ? {
          comparison: t("schoolsHint", {
            suspended: count(schools.suspended ?? 0) ?? "0",
            offboarding: count(schools.offboarding ?? 0) ?? "0",
          }),
        }
      : {}),
  });
  add(kpis?.schools_by_tier != null, {
    key: "tiers",
    label: t("dedicatedSchools"),
    value: count(kpis?.schools_by_tier ? (kpis.schools_by_tier.dedicated ?? 0) : null),
    ...(kpis?.schools_by_tier
      ? { comparison: t("sharedHint", { shared: count(kpis.schools_by_tier.shared ?? 0) ?? "0" }) }
      : {}),
  });
  add(kpis?.trials_running != null, {
    key: "trials",
    label: t("trials"),
    value: count(kpis?.trials_running),
    ...(kpis?.trials_ending_14d != null
      ? { comparison: t("trialsEndingHint", { count: kpis.trials_ending_14d }) }
      : {}),
  });
  add(kpis?.past_due_count != null, {
    key: "pastDue",
    href: "/platform/invoices?overdue=true",
    aside: (
      <IconTile
        icon="receipt"
        size="sm"
        tone={
          kpis?.past_due_count == null ? "neutral" : kpis.past_due_count > 0 ? "warning" : "success"
        }
        className="-my-1.5 -me-1"
      />
    ),
    label: t("pastDue"),
    value: count(kpis?.past_due_count),
    ...(kpis?.past_due_amount_inr != null
      ? {
          comparison: t("pastDueHint", {
            amount: formatInr(kpis.past_due_amount_inr, locale) ?? "",
            date: formatDate(kpis.oldest_overdue_due_date) ?? "—",
          }),
        }
      : {}),
  });
  add(fleet != null, {
    key: "fleet",
    href: "/platform/fleet",
    label: t("fleetHealth"),
    value: fleet
      ? t("fleetHealthShort", {
          healthy: count(fleet.healthy ?? 0) ?? "0",
          total: count(fleetTotal) ?? "0",
        })
      : null,
    ...(fleet
      ? {
          comparison: (
            <>
              <span>
                {t("fleetHealthValue", {
                  healthy: count(fleet.healthy ?? 0) ?? "0",
                  total: count(fleetTotal) ?? "0",
                })}
              </span>
              {kpis?.fleet_versions ? (
                <>
                  {" · "}
                  <span>
                    {t("versionsHint", { count: Object.keys(kpis.fleet_versions).length })}
                  </span>
                </>
              ) : null}
            </>
          ),
          ...(fleetTotal
            ? {
                aside: (
                  <ProgressRing
                    value={((fleet.healthy ?? 0) / fleetTotal) * 100}
                    label={t("fleetHealthyShare")}
                    size="sm"
                    color={3}
                    className="-my-2.5"
                  />
                ),
              }
            : {}),
        }
      : {}),
  });
  add(kpis?.ai_spend_mtd_inr != null, {
    key: "ai",
    label: t("aiSpend"),
    value: formatInr(kpis?.ai_spend_mtd_inr, locale),
  });
  add(tickets != null, {
    key: "tickets",
    href: "/platform/support",
    label: t("openTickets"),
    value: count(sum(tickets)),
    ...(kpis?.tickets_sla_breached != null
      ? { comparison: t("slaBreachedHint", { count: kpis.tickets_sla_breached }) }
      : {}),
  });

  // D57 (docs/16 §5.10): schools by their highest plan-limit crossing this billing period.
  add(planLimits != null, {
    key: "planLimits",
    href: "/platform/usage",
    label: t("planLimits"),
    value: count(planLimits ? (planLimits["100"] ?? 0) : null),
    ...(planLimits
      ? { comparison: t("planLimitsHint", { near: count(planLimits["80"] ?? 0) ?? "0" }) }
      : {}),
  });

  const lead = cards.filter((card) => LEAD.includes(card.key));
  const others = cards.filter((card) => !LEAD.includes(card.key));

  // Needs attention: only non-zero numbers the API returned.
  const attention: AttentionItem[] = [];
  if (kpis) {
    const unhealthy = fleet ? (fleet.degraded ?? 0) + (fleet.unreachable ?? 0) : 0;
    if (unhealthy > 0) {
      attention.push({
        key: "fleet",
        icon: "server",
        text: t("attention.fleet", { count: unhealthy }),
        href: fleet?.unreachable
          ? "/platform/fleet?status=unreachable"
          : "/platform/fleet?status=degraded",
        linkLabel: t("attention.openFleet"),
      });
    }
    if ((kpis.past_due_count ?? 0) > 0) {
      attention.push({
        key: "pastDue",
        icon: "receipt",
        text: t("attention.pastDue", { count: kpis.past_due_count ?? 0 }),
        // The invoices themselves: a suspended or closed school's are not among the
        // schools whose subscription is past due.
        href: "/platform/invoices?overdue=true",
        linkLabel: t("attention.openInvoices"),
      });
    }
    if ((kpis.tickets_sla_breached ?? 0) > 0) {
      attention.push({
        key: "sla",
        icon: "lifeBuoy",
        text: t("attention.sla", { count: kpis.tickets_sla_breached ?? 0 }),
        href: "/platform/support",
        linkLabel: t("attention.openSupport"),
      });
    }
    const atLimit = sum(planLimits) ?? 0;
    if (atLimit > 0) {
      attention.push({
        key: "planLimits",
        icon: "chart",
        text: t("attention.planLimits", { count: atLimit }),
        href: "/platform/usage",
        linkLabel: t("attention.openUsage"),
      });
    }
    if ((kpis.trials_ending_14d ?? 0) > 0) {
      attention.push({
        key: "trials",
        icon: "clock",
        text: t("attention.trials", { count: kpis.trials_ending_14d ?? 0 }),
        href: "/platform/schools?trial_ending=true",
        linkLabel: t("attention.openSchools"),
      });
    }
    if ((kpis.trials_ended ?? 0) > 0) {
      attention.push({
        key: "trialsEnded",
        icon: "clock",
        text: t("attention.trialsEnded", { count: kpis.trials_ended ?? 0 }),
        href: "/platform/schools?trial_ended=true",
        linkLabel: t("attention.openSchools"),
      });
    }
    if ((kpis.schools_without_subscription ?? 0) > 0) {
      attention.push({
        key: "noSubscription",
        icon: "receipt",
        text: t("attention.noSubscription", { count: kpis.schools_without_subscription ?? 0 }),
        href: "/platform/schools?no_subscription=true",
        linkLabel: t("attention.openSchools"),
      });
    }
    if ((schools?.provisioning ?? 0) > 0) {
      attention.push({
        key: "provisioning",
        icon: "building",
        text: t("attention.provisioning", { count: schools?.provisioning ?? 0 }),
        href: "/platform/schools?status=provisioning",
        linkLabel: t("attention.openSchools"),
      });
    }
    if ((schools?.suspended ?? 0) > 0) {
      attention.push({
        key: "suspended",
        icon: "lock",
        text: t("attention.suspended", { count: schools?.suspended ?? 0 }),
        href: "/platform/schools?status=suspended",
        linkLabel: t("attention.openSchools"),
      });
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader title={t("title")} description={t("description")} />
      {notice}
      {incidentClocks ? <IncidentClockAlerts clocks={incidentClocks} /> : null}
      <section aria-label={t("kpisLabel")} className="space-y-4">
        {cards.length === 0 ? (
          <Alert tone="info">{t("noTiles")}</Alert>
        ) : (
          <>
            {lead.length > 0 ? (
              <div
                className={cn(
                  // Phones: counts side by side, the revenue on a line of its own.
                  "flex flex-wrap gap-3 *:grow max-sm:*:basis-2/5 max-sm:*:first:basis-full sm:grid sm:grid-cols-2 sm:gap-4",
                  lead.length === 3 ? "xl:grid-cols-3" : lead.length > 3 ? "xl:grid-cols-4" : "",
                )}
              >
                {lead.map((card) => (
                  <KpiCard
                    key={card.key}
                    label={card.label}
                    value={card.value}
                    unavailableLabel={tc("notAvailable")}
                    comparison={card.comparison}
                    aside={card.aside}
                    {...(card.href ? { href: card.href, className: "card-link" } : {})}
                  />
                ))}
              </div>
            ) : null}
            {others.length > 0 ? (
              // One surface, hairlines between: they inform, they do not compete with the first row.
              <dl
                className={cn(
                  cardClasses({ padding: "none" }),
                  "grid grid-cols-2 overflow-hidden sm:grid-cols-3",
                  // One line of them on an office PC, however many the operator may read.
                  "xl:grid-flow-col xl:auto-cols-fr xl:grid-cols-none xl:grid-rows-[repeat(3,auto)]",
                )}
              >
                {others.map((card) => (
                  <div
                    key={card.key}
                    // Subgrid: label, number and note each share a line across the strip.
                    className="row-span-3 grid min-w-0 grid-rows-subgrid gap-y-0.5 p-4 shadow-[-1px_-1px_0_var(--color-border)]"
                  >
                    <dt className="text-sm text-ink-muted">
                      {card.href ? (
                        <Link
                          href={card.href}
                          className="underline-offset-4 hover:text-ink hover:underline"
                        >
                          {card.label}
                        </Link>
                      ) : (
                        card.label
                      )}
                    </dt>
                    <dd className="num text-lg font-semibold break-anywhere text-ink">
                      <TickValue value={card.value}>
                        {card.value ?? (
                          <>
                            <span aria-hidden="true">—</span>
                            <span className="sr-only">{tc("notAvailable")}</span>
                          </>
                        )}
                      </TickValue>
                    </dd>
                    {card.comparison ? (
                      <dd className="text-xs text-ink-subtle">{card.comparison}</dd>
                    ) : null}
                  </div>
                ))}
              </dl>
            ) : null}
          </>
        )}
      </section>
      {kpis ? (
        <Card title={t("attention.title")} description={t("attention.description")}>
          {attention.length === 0 ? (
            <EmptyState
              icon="checkCircle"
              title={t("attention.noneTitle")}
              body={t("attention.noneBody")}
            />
          ) : (
            <ul className="divide-y divide-border">
              {attention.map((item) => (
                <li
                  key={item.key}
                  className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0"
                >
                  <span className="flex min-w-0 items-center gap-3">
                    <IconTile icon={item.icon} tone="warning" size="sm" />
                    <span className="min-w-0 text-ink">{item.text}</span>
                  </span>
                  <Link
                    href={item.href}
                    className="inline-flex items-center gap-1 rounded-sm text-sm font-semibold text-primary underline-offset-4 hover:underline"
                  >
                    {item.linkLabel}
                    <Icon name="arrowRight" className="size-4" />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      ) : null}
      <Alert tone="info">{tp("noStudentData")}</Alert>
    </div>
  );
}
