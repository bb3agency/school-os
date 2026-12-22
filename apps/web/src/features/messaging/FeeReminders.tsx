"use client";

import type { Zod } from "@/lib/forms";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Value } from "@/components/ui/Value";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { ApiError, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { untilAnswered } from "@/lib/bff/until-answered";
import { formatCount, formatInr } from "@/lib/format";
import {
  SEND,
  isUnavailable,
  useMessagingSettings,
  type FeeMessageKind,
  type FeeReminderPreview,
  type FeeReminderSelection,
  type FeeRemindersSent,
} from "./data";

/** The reason codes a reminder preview can list, in the order they are shown. */
const ACCOUNT_REASONS = [
  "nothing_due",
  "below_minimum",
  "reminders_paused",
  "no_guardian",
] as const;
const GUARDIAN_REASONS = [
  "no_optin",
  "opted_out",
  "optin_for_other_number",
  "no_mobile_number",
  "already_sent",
] as const;

const NO_FIELDS = (z: Zod) => z.object({});

/**
 * True when the API refused rows of earlier academic years because the option was off
 * (422 `account_ids` `earlier_year`; FM-01, FR-FEE-035).
 */
export function isEarlierYearRefusal(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.status === 422 &&
    (error.problem.errors ?? []).some((e) => e.code === "earlier_year")
  );
}

/**
 * Whether this person may send fee reminders from the dues list here: `message.send` (the
 * dues list itself needs `finance.read`) and WhatsApp offered on this deployment (the settings
 * read answers 404 otherwise). The API checks both again.
 */
export function useCanSendFeeReminders(): boolean {
  const can = useStaffCan();
  const allowed = can(SEND);
  const settings = useMessagingSettings(allowed);
  return allowed && settings.status === "ready" && !isUnavailable(settings);
}

/** The strings that differ between a reminder and a payment link (FR-MSG-025, FR-MSG-027). */
function useKindText(kind: FeeMessageKind) {
  const reminder = useTranslations("messaging.feeReminders");
  const link = useTranslations("messaging.paymentLinks");
  return kind === "payment_link" ? link : reminder;
}

function Preview({ preview, kind }: { preview: FeeReminderPreview; kind: FeeMessageKind }) {
  const t = useTranslations("messaging.feeReminders");
  const tk = useKindText(kind);
  const ts = useTranslations("messaging.send");
  const tr = useTranslations("messaging.log.reasons");
  const locale = useLocale() as Locale;
  const count = (n: number) => formatCount(n, locale) ?? "0";
  const accounts = ACCOUNT_REASONS.filter((code) => (preview.skipped_accounts[code] ?? 0) > 0);
  const guardians = GUARDIAN_REASONS.filter((code) => (preview.skipped_guardians[code] ?? 0) > 0);
  const blocked = preview.blocked_reason;
  return (
    <section aria-label={tk("previewLabel")} className="space-y-4">
      <dl className="grid gap-3 sm:grid-cols-3">
        <div>
          <dt className="text-sm text-ink-muted">{t("recipients")}</dt>
          <dd className="num text-2xl font-semibold text-ink">
            <Value>{count(preview.recipients)}</Value>
          </dd>
        </div>
        <div>
          <dt className="text-sm text-ink-muted">{t("guardians")}</dt>
          <dd className="num text-2xl font-semibold text-ink">
            <Value>{count(preview.guardians)}</Value>
          </dd>
        </div>
        <div>
          <dt className="text-sm text-ink-muted">{t("cost")}</dt>
          <dd className="num text-2xl font-semibold text-ink">
            <Value>{formatInr(preview.estimated_cost_inr, locale)}</Value>
          </dd>
        </div>
      </dl>
      <p className="text-sm text-ink-muted">{ts("costNote")}</p>
      {accounts.length > 0 ? (
        <div className="space-y-1">
          <h3 className="text-sm font-semibold text-ink">{t("skippedStudents")}</h3>
          <ul className="space-y-1 text-sm text-ink">
            {accounts.map((code) => (
              <li key={code} className="flex justify-between gap-4">
                <span>{t(`accountReasons.${code}`)}</span>
                <span className="num">{count(preview.skipped_accounts[code] ?? 0)}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {guardians.length > 0 ? (
        <div className="space-y-1">
          <h3 className="text-sm font-semibold text-ink">{t("skippedGuardians")}</h3>
          <ul className="space-y-1 text-sm text-ink">
            {guardians.map((code) => (
              <li key={code} className="flex justify-between gap-4">
                <span>{code === "already_sent" ? tk("alreadySent") : tr(code)}</span>
                <span className="num">{count(preview.skipped_guardians[code] ?? 0)}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {blocked === "payments_not_connected" ? (
        <Alert tone="warning" title={ts("blockedTitle")}>
          {t("paymentsNotConnected")}{" "}
          <Link href="/settings/payments" className="underline underline-offset-4">
            {t("openPayments")}
          </Link>
        </Alert>
      ) : blocked ? (
        <Alert tone="warning" title={ts("blockedTitle")}>
          {tr.has(blocked as "no_optin") ? tr(blocked as "no_optin") : ts("blockedOther")}{" "}
          <Link href="/settings/whatsapp" className="underline underline-offset-4">
            {ts("openSettings")}
          </Link>
        </Alert>
      ) : preview.recipients === 0 ? (
        <p className="text-sm text-ink-muted">{tk("nobody")}</p>
      ) : null}
    </section>
  );
}

/**
 * "Send reminder" and "Send payment link" from the dues list (FR-MSG-025, FR-MSG-027; docs/17
 * §5.8): opened for one row, the rows chosen on the visible page, or for everyone matching the
 * list's filter; `selection.kind` says which. A payment link is the same fee message whose dues
 * page offers "Pay online"; it needs online payments connected. It asks the API who would get a
 * reminder (no state is kept on the server), shows the counts, who is left out and why and the
 * estimated Meta cost, then sends with the consequence line. One Idempotency-Key per dialog.
 *
 * FM-01 (FR-FEE-035; D84): a reminder may include earlier-year dues only when the clerk ticks
 * "Include earlier-year dues" (off for every new opening); each parent then gets one message
 * with the student's total overdue across years. Payment links never carry earlier years (those
 * are paid at the school office, FR-FEE-039), so the option is not offered for them.
 */
export function FeeRemindersDialog({
  selection,
  open,
  onOpenChange,
}: {
  selection: FeeReminderSelection | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("messaging.feeReminders");
  const kind: FeeMessageKind = selection?.kind ?? "reminder";
  const tk = useKindText(kind);
  const api = useBffClient("staff");
  // The option belongs to the selection it was ticked for: every new opening starts unticked.
  const [earlierFor, setEarlierFor] = useState<FeeReminderSelection | null>(null);
  const earlier = kind === "reminder" && selection !== null && earlierFor === selection;
  // The answer belongs to the selection and option it was asked for (each opening passes a
  // new selection).
  const [answer, setAnswer] = useState<{
    for: FeeReminderSelection;
    earlier: boolean;
    preview: FeeReminderPreview | null;
    error: unknown;
  } | null>(null);

  useEffect(() => {
    if (!open || !selection) return;
    let current = true;
    const body = { ...selection, include_earlier_years: earlier };
    unwrap(api.POST("/api/v1/fees/reminders/preview", { body }))
      .then((out) => {
        if (current) setAnswer({ for: selection, earlier, preview: out, error: undefined });
      })
      .catch((failure: unknown) => {
        if (current) setAnswer({ for: selection, earlier, preview: null, error: failure });
      });
    return () => {
      current = false;
    };
  }, [api, open, selection, earlier]);

  const mine =
    answer !== null && answer.for === selection && answer.earlier === earlier ? answer : null;
  const preview = mine?.preview ?? null;
  const error = mine?.error;

  const sendable = preview !== null && !preview.blocked_reason && preview.recipients > 0;
  const chosen = selection?.account_ids?.length ?? 0;

  return (
    <ActionDialog
      open={open}
      onOpenChange={onOpenChange}
      title={tk("title")}
      description={
        selection?.all_matching ? tk("descriptionAll") : tk("descriptionRows", { count: chosen })
      }
      confirmLabel={tk("confirm", { count: preview?.recipients ?? 0 })}
      confirmDisabled={!sendable}
      consequence={sendable ? tk("consequence") : undefined}
      schema={NO_FIELDS}
      errorNamespace="messaging"
      submit={(_, idempotencyKey) => {
        if (!selection || !preview) throw new Error("no preview");
        return untilAnswered(() =>
          unwrap(
            api.POST("/api/v1/fees/reminders", {
              headers: { "Idempotency-Key": idempotencyKey },
              body: {
                ...selection,
                include_earlier_years: earlier,
                preview_token: preview.preview_token,
              },
            }),
          ),
        );
      }}
      renderResult={(result: FeeRemindersSent, close) => (
        <>
          <Alert tone="success" live>
            {tk("queued", { count: result.queued })}
          </Alert>
          <div className="flex justify-end">
            <Button onClick={close}>{t("done")}</Button>
          </div>
        </>
      )}
    >
      {() => (
        <>
          {kind === "reminder" ? (
            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1 size-4 accent-primary"
                checked={earlier}
                onChange={(event) => setEarlierFor(event.target.checked ? selection : null)}
              />
              <span>
                {t("includeEarlier")}
                <span className="block text-ink-muted">{t("includeEarlierHint")}</span>
              </span>
            </label>
          ) : null}
          {isEarlierYearRefusal(error) ? (
            <Alert tone="warning" live title={t("earlierYearTitle")}>
              {kind === "reminder" ? t("earlierYearBody") : t("earlierYearLinkBody")}
            </Alert>
          ) : (
            <ApiErrorAlert error={error} namespace="messaging" />
          )}
          {preview ? (
            <Preview preview={preview} kind={kind} />
          ) : error === undefined ? (
            <p role="status" className="text-sm text-ink-muted">
              {t("checking")}
            </p>
          ) : null}
        </>
      )}
    </ActionDialog>
  );
}
