"use client";

import type { Invoice, Plan, Subscription } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Button, buttonClasses } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Input";
import { Link } from "@/i18n/navigation";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatDate, formatInr } from "@/lib/format";
import { isoDate, requiredInt } from "@/lib/validation";
import * as z from "@/lib/zod";
import { PK, ifMatch, useCan, usePlanDirectory } from "../data";

const schema = z.object({ period_start: isoDate, version: requiredInt(1, 2_147_483_647) });
const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

const daysIn = (year: number, month: number) => new Date(Date.UTC(year, month, 0)).getUTCDate();
const iso = (year: number, month: number, day: number) =>
  `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;

export interface DraftPeriod {
  start: string;
  end: string;
  plan: Plan;
}

/**
 * The period a draft starting on `start` would bill, as the API works it out
 * (`platform.billing.create_draft`): one month or one year under the plan of that period (the
 * planned one from the next period on). The subscription's own periods keep its billing day
 * (31 Jan, 28 Feb, 31 Mar); any other start covers plain months. `undefined` until a whole date
 * is typed and the plan is known. The API decides again; what it made is shown afterwards.
 */
export function draftPeriod(
  sub: Pick<
    Subscription,
    "plan_id" | "pending_plan_id" | "current_period_start" | "current_period_end"
  >,
  plans: readonly Plan[],
  start: string,
): DraftPeriod | undefined {
  const typed = ISO_DAY.exec(start);
  const later = sub.pending_plan_id != null && start >= sub.current_period_end;
  const plan = plans.find((one) => one.id === (later ? sub.pending_plan_id : sub.plan_id));
  if (!typed || !plan) return undefined;
  const [year, month, day] = typed.slice(1).map(Number) as [number, number, number];
  if (month < 1 || month > 12 || day < 1 || day > daysIn(year, month)) return undefined;
  const months = year * 12 + (month - 1) + (plan.billing_period === "annual" ? 12 : 1);
  const [endYear, endMonth] = [Math.floor(months / 12), (months % 12) + 1];
  const billingDay = Math.max(
    Number(sub.current_period_start.slice(8)),
    Number(sub.current_period_end.slice(8)),
  );
  const own =
    start === sub.current_period_start ||
    start === sub.current_period_end ||
    day === Math.min(billingDay, daysIn(year, month));
  const endDay = Math.min(own ? billingDay : day, daysIn(endYear, endMonth));
  return { start, end: iso(endYear, endMonth, endDay), plan };
}

/** The live invoice that bills any day of the period already; the API refuses a second one. */
export function overlapping(
  invoices: readonly Invoice[],
  subscriptionId: string,
  period: DraftPeriod,
): Invoice | undefined {
  return invoices.find(
    (one) =>
      one.subscription_id === subscriptionId &&
      one.status !== "void" &&
      (one.period_start ?? "") < period.end &&
      (one.period_end ?? "") > period.start,
  );
}

/**
 * "Create a draft invoice" for one period of a subscription (FR-UX-ERR-005; `POST
 * /platform/invoices`, `platform.invoices.manage`, If-Match with the subscription's version).
 * The monthly run bills the current period by itself; a period in which a suspended school came
 * back is not in any run, and there was no screen for billing it by hand. The dialog says which
 * days, plan and price the draft will have, and whether an invoice covers them already. Nothing
 * is sent to the school until the draft is issued.
 */
export function CreateDraftInvoice({
  subscription,
  label,
}: {
  subscription: Subscription;
  label: string;
}) {
  const t = useTranslations("platform.subscriptions.draftInvoice");
  const tc = useTranslations("common");
  const ti = useTranslations("platform.invoices");
  const api = useBffClient("operator");
  const can = useCan();
  const locale = useLocale();
  const { plans, nameOf } = usePlanDirectory();
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState(subscription.current_period_start);
  const invoices = useApiQuery(
    [...PK.invoices, "covering", subscription.tenant_id],
    async () =>
      (
        await unwrap(
          api.GET("/api/v1/platform/invoices", {
            params: { query: { tenant_id: subscription.tenant_id, limit: 200 } },
          }),
        )
      ).data,
    { enabled: open && can("platform.invoices.read"), alwaysFresh: true },
  );
  // Trials and cancelled subscriptions are never invoiced (409 invalid_state).
  const billable = subscription.status !== "trial" && subscription.status !== "cancelled";
  if (!billable || !can("platform.invoices.manage")) return null;

  const period = draftPeriod(subscription, plans, start);
  const covered =
    period && invoices.status === "ready"
      ? overlapping(invoices.data, subscription.id, period)
      : undefined;
  const price = period
    ? formatInr(subscription.price_override_inr ?? period.plan.base_price_inr, locale)
    : null;

  return (
    <ActionDialog
      errorSummary
      triggerLabel={t("title")}
      triggerSize="sm"
      triggerDescription={label}
      onOpenChange={(now) => {
        if (now) setStart(subscription.current_period_start);
        setOpen(now);
      }}
      title={t("title")}
      description={t("body")}
      confirmLabel={t("confirm")}
      confirmDisabled={covered !== undefined}
      consequence={t("consequence")}
      schema={schema}
      invalidate={[PK.invoices, PK.subscriptions, PK.tenants, PK.dashboard]}
      submit={(data) =>
        unwrap(
          api.POST("/api/v1/platform/invoices", {
            params: { header: { "If-Match": ifMatch(data.version) } },
            body: { subscription_id: subscription.id, period_start: data.period_start },
          }),
        )
      }
      renderResult={(draft, close) => (
        <>
          <Alert tone="success" live title={t("doneTitle")}>
            {t("doneBody", {
              from: formatDate(draft.period_start) ?? "",
              to: formatDate(draft.period_end) ?? "",
              total: formatInr(draft.total_inr, locale) ?? "",
            })}
          </Alert>
          <div className="flex justify-end gap-3">
            <Button variant="secondary" onClick={close}>
              {tc("done")}
            </Button>
            <Link href={`/platform/invoices/${draft.id}`} className={buttonClasses("primary")}>
              {t("openDraft")}
            </Link>
          </div>
        </>
      )}
    >
      {(errors) => (
        <>
          <input type="hidden" name="version" defaultValue={subscription.version} />
          <TextField
            name="period_start"
            type="date"
            label={t("start")}
            hint={t("startHint")}
            value={start}
            onChange={(event) => setStart(event.target.value)}
            error={errors.period_start}
          />
          {period ? (
            <dl
              aria-live="polite"
              className="grid grid-cols-label-value gap-x-4 gap-y-2 rounded-lg border border-border bg-surface-muted p-4 text-sm"
            >
              <dt className="text-ink-muted">{ti("colPeriod")}</dt>
              <dd className="num font-semibold">
                {ti("periodValue", {
                  from: formatDate(period.start) ?? "",
                  to: formatDate(period.end) ?? "",
                })}
              </dd>
              <dt className="text-ink-muted">{t("plan")}</dt>
              <dd>{nameOf(period.plan.id)}</dd>
              <dt className="text-ink-muted">{t("price")}</dt>
              <dd className="num">{t("priceValue", { price: price ?? "" })}</dd>
            </dl>
          ) : null}
          {covered ? (
            <Alert tone="warning" live title={t("coveredTitle")}>
              {t("coveredBody", {
                number: covered.invoice_number ?? ti("draftNumber"),
                from: formatDate(covered.period_start) ?? "",
                to: formatDate(covered.period_end) ?? "",
              })}
            </Alert>
          ) : null}
        </>
      )}
    </ActionDialog>
  );
}
