"use client";

import type { ApiClient, Subscription } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Value } from "@/components/ui/Value";
import { subscriptionTone } from "@/features/status";
import { Link } from "@/i18n/navigation";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatCount, formatDate, formatDateTime, formatInr, formatLastDay } from "@/lib/format";
import {
  PK,
  readyOr,
  useAiBundles,
  useCan,
  useOperatorAccess,
  usePlanDirectory,
  useSchoolDirectory,
} from "../data";
import { OperatorAccessError } from "../OperatorAccessError";
import { SubscriptionActions } from "../SubscriptionActions";
import { CreateDraftInvoice } from "./CreateDraftInvoice";

export const SUBSCRIPTIONS_READ = "platform.subscriptions.read";

/** Under PK.subscriptions, so every subscription action's invalidation refreshes it too. */
export const subscriptionKey = (id: string) => [...PK.subscriptions, "detail", id] as const;

export function fetchSubscription(api: ApiClient, id: string): Promise<Subscription> {
  return unwrap(
    api.GET("/api/v1/platform/subscriptions/{sub_id}", { params: { path: { sub_id: id } } }),
  );
}

/**
 * One subscription (wave F15; FR-PLT-120..121; docs/16 §5.7, §8.1
 * `GET /platform/subscriptions/{sub_id}`): plan and the plan from the next period, status,
 * current period, trial end, the past-due and grace dates, cancellation, the negotiated price
 * with its reason and the AI answer bundle, with the same actions as the list
 * (`platform.subscriptions.manage`, step-up). Links to the school, its invoices and its audit
 * events, each only for an operator who can read them. Control-plane data only.
 *
 * Asked for only once the operator's permissions are known and include
 * `platform.subscriptions.read`; otherwise the page says so and calls nothing.
 */
export function SubscriptionDetailScreen({ subscriptionId }: { subscriptionId: string }) {
  const t = useTranslations("platform.subscriptions");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const api = useBffClient("operator");
  const access = useOperatorAccess();
  const me = access.me;
  const allowed = Boolean(me?.permissions.includes(SUBSCRIPTIONS_READ));
  const sub = useApiQuery(
    subscriptionKey(subscriptionId),
    () => fetchSubscription(api, subscriptionId),
    { enabled: allowed },
  );
  const crumbs = [
    { label: tn("dashboard"), href: "/platform" },
    { label: t("title"), href: "/platform/subscriptions" },
    { label: t("detailTitle") },
  ];

  if (me && !allowed) {
    return (
      <div className="space-y-6">
        <PageHeader breadcrumb={crumbs} title={t("detailTitle")} />
        <Alert tone="info" title={t("detailNoPermissionTitle")}>
          {t("detailNoPermissionBody")}
        </Alert>
      </div>
    );
  }
  if (access.failed) {
    return <OperatorAccessError access={access} title={t("detailTitle")} breadcrumb={crumbs} />;
  }
  if (!me || sub.status === "loading") return <LoadingState label={tc("loading")} />;
  if (sub.status !== "ready") {
    const notFound = sub.status === "error" && sub.reason === "not_found";
    return (
      <div className="space-y-6">
        <PageHeader breadcrumb={crumbs} title={t("detailTitle")} />
        <Alert
          tone={notFound ? "warning" : "danger"}
          title={notFound ? t("detailNotFoundTitle") : tc("loadErrorTitle")}
        >
          {notFound
            ? t("detailNotFoundBody")
            : sub.status === "error" && sub.reason
              ? te(`load.${sub.reason}`)
              : tc("loadErrorBody")}
        </Alert>
        <Link href="/platform/subscriptions" className={buttonClasses("secondary")}>
          {t("backToSubscriptions")}
        </Link>
      </div>
    );
  }
  return <SubscriptionDetail sub={sub.data} />;
}

function SubscriptionDetail({ sub }: { sub: Subscription }) {
  const t = useTranslations("platform.subscriptions");
  const tn = useTranslations("platform.nav");
  const tsub = useTranslations("status.subscription");
  const locale = useLocale();
  const can = useCan();
  const { nameOf: schoolName } = useSchoolDirectory();
  const { nameOf: planName } = usePlanDirectory();
  const bundles = readyOr(useAiBundles(), []);
  const school = schoolName(sub.tenant_id);
  const bundle = sub.ai_bundle_id ? bundles.find((row) => row.id === sub.ai_bundle_id) : null;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t("detailEyebrow")}
        breadcrumb={[
          { label: tn("dashboard"), href: "/platform" },
          { label: t("title"), href: "/platform/subscriptions" },
          { label: school },
        ]}
        title={school}
        description={t("detailDescription", { plan: planName(sub.plan_id) })}
        badge={<Badge tone={subscriptionTone[sub.status]}>{tsub(sub.status)}</Badge>}
        actions={
          <>
            <CreateDraftInvoice subscription={sub} label={school} />
            <SubscriptionActions subscription={sub} label={school} />
          </>
        }
      />
      {sub.status === "past_due" ? (
        <Alert tone="warning" title={t("pastDueTitle")}>
          {t("pastDueBody", {
            since: formatDate(sub.past_due_since) ?? "",
            grace: formatDate(sub.grace_ends_on) ?? "",
          })}
        </Alert>
      ) : null}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title={t("detailPlanTitle")}>
          <dl className="grid grid-cols-label-value gap-x-4 gap-y-3 text-sm">
            <dt className="text-ink-muted">{t("colPlan")}</dt>
            <dd>{planName(sub.plan_id)}</dd>
            <dt className="text-ink-muted">{t("pendingPlan")}</dt>
            <dd>
              <Value>{sub.pending_plan_id ? planName(sub.pending_plan_id) : null}</Value>
            </dd>
            <dt className="text-ink-muted">{t("priceOverride")}</dt>
            <dd className="num">
              <Value>{formatInr(sub.price_override_inr, locale)}</Value>
            </dd>
            {sub.override_reason ? (
              <>
                <dt className="text-ink-muted">{t("overrideReason")}</dt>
                <dd className="max-w-prose break-words">{sub.override_reason}</dd>
              </>
            ) : null}
            <dt className="text-ink-muted">{t("colAiBundle")}</dt>
            <dd>
              {!sub.ai_bundle_id ? (
                <span className="text-ink-muted">{t("noAiBundle")}</span>
              ) : (
                <span className="flex flex-col">
                  <span>
                    {bundle
                      ? t("aiBundleValue", {
                          name: bundle.name,
                          answers: formatCount(bundle.included_answers, locale) ?? "",
                        })
                      : sub.ai_bundle_id.slice(0, 8)}
                  </span>
                  <span className="text-xs text-ink-muted">
                    {t("aiBundleFrom", { date: formatDate(sub.ai_bundle_from) ?? "" })}
                  </span>
                </span>
              )}
            </dd>
          </dl>
        </Card>
        <Card title={t("detailDatesTitle")}>
          <dl className="grid grid-cols-label-value gap-x-4 gap-y-3 text-sm">
            <dt className="text-ink-muted">{t("colPeriod")}</dt>
            <dd className="num">
              {formatDate(sub.current_period_start)} – {formatLastDay(sub.current_period_end)}
            </dd>
            {sub.status === "trial" ? (
              // FR-WALK-010: the date stays stored after the trial; a paid school has no trial end.
              <>
                <dt className="text-ink-muted">{t("colTrialEnds")}</dt>
                <dd className="num">
                  <Value>{formatDate(sub.trial_ends_at)}</Value>
                </dd>
              </>
            ) : null}
            <dt className="text-ink-muted">{t("pastDueSince")}</dt>
            <dd className="num">
              <Value>{formatDate(sub.past_due_since)}</Value>
            </dd>
            <dt className="text-ink-muted">{t("graceEndsOn")}</dt>
            <dd className="num">
              <Value>{formatDate(sub.grace_ends_on)}</Value>
            </dd>
            <dt className="text-ink-muted">{t("cancellation")}</dt>
            <dd>
              {sub.cancelled_at ? (
                <span className="num">
                  {t("cancelledAt", { when: formatDateTime(sub.cancelled_at) ?? "" })}
                </span>
              ) : sub.cancel_at_period_end ? (
                t("cancelsAtPeriodEnd")
              ) : (
                <Value>{null}</Value>
              )}
            </dd>
          </dl>
        </Card>
      </div>
      <nav aria-label={t("detailLinksLabel")} className="flex flex-wrap gap-3">
        {can("platform.tenants.read") ? (
          <Link
            href={`/platform/schools/${sub.tenant_id}?tab=subscription`}
            className={buttonClasses("secondary")}
          >
            {t("openSchool")}
          </Link>
        ) : null}
        {can("platform.invoices.read") ? (
          <Link
            href={`/platform/invoices?school=${sub.tenant_id}`}
            className={buttonClasses("secondary")}
          >
            {t("openInvoices")}
          </Link>
        ) : null}
        {can("platform.audit.read") ? (
          <Link
            href={`/platform/audit?school=${sub.tenant_id}`}
            className={buttonClasses("secondary")}
          >
            {t("openAudit")}
          </Link>
        ) : null}
      </nav>
    </div>
  );
}
