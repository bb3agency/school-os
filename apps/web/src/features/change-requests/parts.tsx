import { useTranslations } from "next-intl";
import { Pill } from "@/components/ui/Badge";
import { todayInIndia } from "@/lib/days";
import { formatDate } from "@/lib/format";
import { changeRequestPill, type ChangeRequest, type ChangeRequestStatus } from "./types";

export const DAY_MS = 24 * 60 * 60 * 1000;

/** Workflow pill: waiting = review (violet), approved = done (teal), rejected = negative. */
export function ChangeRequestStatusBadge({
  status,
  size = "sm",
}: {
  status: ChangeRequestStatus;
  size?: "sm" | "md";
}) {
  const t = useTranslations("changeRequests.status");
  return (
    <Pill variant={changeRequestPill[status]} size={size}>
      {t(status)}
    </Pill>
  );
}

/** Calendar days in India from today to the day of `iso` (0 today, negative once passed). */
export function daysUntil(iso: string, now: number = Date.now()): number {
  const until = new Date(iso);
  if (until.getTime() <= now) return -1;
  const day = (at: Date) => Date.parse(`${todayInIndia(at)}T00:00:00Z`);
  return Math.round((day(until) - day(new Date(now))) / DAY_MS);
}

/** Field label in the reader's language. */
export function fieldLabel(request: ChangeRequest, locale: string): string {
  return locale === "te" && request.attribute_label_te
    ? request.attribute_label_te
    : request.attribute_label_en;
}

const GENDERS = ["female", "male", "transgender"] as const;

/** A value as the office reads it: dates DD/MM/YYYY, gender in words, masked stays masked. */
export function DisplayValue({
  value,
  masked,
  attributeKey,
}: {
  value: string | null;
  masked: boolean;
  attributeKey: string;
}) {
  const t = useTranslations("changeRequests");
  if (value === null || value === "") {
    return <span className="text-ink-muted">{t("noValue")}</span>;
  }
  if (masked) {
    return (
      <span>
        <span aria-hidden="true">{value}</span>
        <span className="sr-only">{t("maskedValue")}</span>
      </span>
    );
  }
  const gender = GENDERS.find((item) => item === value);
  if (attributeKey === "gender" && gender) return <>{t(`genderValues.${gender}`)}</>;
  return <>{/^\d{4}-\d{2}-\d{2}$/.test(value) ? formatDate(value) : value}</>;
}

/** "Old → new" on one line, with words for screen readers. */
export function ValueChange({ request }: { request: ChangeRequest }) {
  const t = useTranslations("changeRequests");
  return (
    <span className="flex flex-wrap items-baseline gap-x-2 font-mono text-sm">
      <span className="sr-only">{t("oldValue")}:</span>
      <DisplayValue
        value={request.old_value}
        masked={request.masked}
        attributeKey={request.attribute_key}
      />
      <span aria-hidden="true" className="text-ink-muted">
        →
      </span>
      <span className="sr-only">{t("newValue")}:</span>
      <strong className="font-semibold">
        <DisplayValue
          value={request.new_value}
          masked={request.masked}
          attributeKey={request.attribute_key}
        />
      </strong>
    </span>
  );
}

/** "Expires on 26/10/2026 (in 29 days)" or "Expired". */
export function ExpiryText({ request }: { request: ChangeRequest }) {
  const t = useTranslations("changeRequests");
  if (request.status !== "pending") return null;
  const days = daysUntil(request.expires_at);
  if (days < 0) return <span suppressHydrationWarning>{t("expiredNow")}</span>;
  return (
    <span suppressHydrationWarning>
      {t("expiresOn", { date: formatDate(request.expires_at) ?? "", days })}
    </span>
  );
}
