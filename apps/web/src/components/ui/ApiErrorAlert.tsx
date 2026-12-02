"use client";

import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { describeApiError, existingDocumentId } from "@/lib/api-errors";
import { ApiError } from "@/lib/bff/query";
import { Alert } from "./Alert";

/**
 * Message namespaces that carry their own `<namespace>.errors.<code>.{title,body}` for the
 * problem codes of one feature (e.g. `changeRequests.errors.self_approval_forbidden`). Codes
 * without such a message fall back to `errors.api.*`.
 */
export type ErrorNamespace =
  | "findings"
  | "attendanceEligibility"
  | "examSchedule"
  | "changeRequests"
  | "certificates"
  | "breakGlass"
  | "notifications"
  | "exports"
  | "admin"
  | "school.users"
  | "academicStructure"
  | "schoolSettings"
  | "documents"
  | "ask"
  | "insights"
  | "ask.verified"
  | "ask.gaps"
  | "school.audit"
  | "circulars"
  | "tasks"
  | "notices"
  | "tally"
  | "fees"
  | "apaar"
  | "messaging"
  | "platform.announcements"
  | "platform.groups"
  | "platform.whatsappRelay"
  | "payments"
  | "platform.invoices.payments"
  | "platform.invoices.reminders"
  | "invoicePayments"
  | "consents"
  | "breaches"
  | "holds"
  | "platform.incidents"
  | "platform.drills"
  | "portalCalendar"
  | "privacy"
  | "disclosure"
  | "fees.taxCertificate"
  | "schoolCalendar"
  | "udiseFollowup"
  | "udise"
  | "fixLetters"
  | "compliance"
  | "complianceChecks"
  | "committees"
  | "compliancePolicies"
  | "myPolicies"
  | "admissions"
  | "hpc"
  | "subjects"
  | "wellbeing"
  | "wellbeingReferrals"
  | "reportCards.share"
  | "ptm"
  | "staffRegister";

type LooseTranslator = ((key: string) => string) & { has: (key: string) => boolean };

/**
 * Plain-language explanation of a failed BFF call (en/te), with the request id so support
 * can find it. Shows nothing when there is no error. While the page is leaving for sign-in
 * or step-up MFA (401/428) it says so instead of showing an error.
 */
export function ApiErrorAlert({
  error,
  className,
  namespace,
}: {
  error: unknown;
  className?: string;
  /**
   * Look the problem code up in this feature's messages first; with several, in order (e.g. an
   * admission that takes a fee: the desk's codes, then the fee counter's).
   */
  namespace?: ErrorNamespace | readonly ErrorNamespace[] | undefined;
}) {
  const t = useTranslations("errors.api");
  const root = useTranslations() as unknown as LooseTranslator;
  if (error === undefined || error === null) return null;
  // FR-DOC-012: a duplicate upload links to the file already in SchoolOS (only given when the
  // caller can open it).
  const existing = existingDocumentId(error);
  const openExisting = existing ? (
    <p className="mt-2">
      <Link href={`/documents/${existing}`} className="font-semibold text-primary underline">
        {t("openExistingFile")}
      </Link>
    </p>
  ) : null;
  const code = error instanceof ApiError ? error.code : undefined;
  const namespaces: readonly ErrorNamespace[] =
    namespace === undefined ? [] : typeof namespace === "string" ? [namespace] : namespace;
  const own = code
    ? namespaces
        .map((item) => `${item}.errors.${code}`)
        .find((key) => root.has(`${key}.title`) && root.has(`${key}.body`))
    : undefined;
  if (own && error instanceof ApiError) {
    const requestId = error.problem.request_id;
    return (
      <Alert tone="danger" live title={root(`${own}.title`)} className={className}>
        <p>{root(`${own}.body`)}</p>
        {openExisting}
        {typeof requestId === "string" ? (
          <p className="mt-1 text-xs">{t("reference", { id: requestId })}</p>
        ) : null}
      </Alert>
    );
  }
  const described = describeApiError(error);
  if (described.kind === "redirecting") {
    return (
      <Alert tone="info" live className={className}>
        {t("redirecting")}
      </Alert>
    );
  }
  if (described.kind === "unavailable") {
    return (
      <Alert tone="info" live className={className}>
        {t("unavailable")}
      </Alert>
    );
  }
  return (
    <Alert tone="danger" live title={t(`${described.key}.title`)} className={className}>
      <p>
        {described.key === "rate_limited" && described.retryAfter !== undefined
          ? t("rate_limited.bodyWait", { seconds: described.retryAfter })
          : t(`${described.key}.body`)}
      </p>
      {openExisting}
      {described.requestId ? (
        <p className="mt-1 text-xs">{t("reference", { id: described.requestId })}</p>
      ) : null}
    </Alert>
  );
}
