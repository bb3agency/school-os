"use client";

import { useLocale, useTranslations } from "next-intl";

import { Alert } from "@/components/ui/Alert";
import type { Locale } from "@/i18n/routing";
import { formatDate, formatInr } from "@/lib/format";

import { useAccountAutopay } from "./autopay";

/**
 * FR-DDA-116, FR-DDA-217: a debit the parent's bank was already told of collects by itself. Cash
 * taken for the same fee then makes the parent pay twice (FR-FEE-190), so the clerk hears of it
 * first. `childName` names the sibling on the family counter.
 */
export function AutopayOnTheWay({
  accountId,
  childName,
}: {
  accountId: string;
  childName?: string;
}) {
  const t = useTranslations("fees.counter");
  const locale = useLocale() as Locale;
  const box = useAccountAutopay(accountId);
  const mandate = box.status === "ready" ? box.data.mandate : null;
  const next = mandate?.status === "active" || mandate?.status === "paused" ? mandate : null;
  const debit = next?.next_debit;
  if (debit?.status !== "notified") return null;
  return (
    <Alert
      tone="warning"
      title={childName ? t("autopayTitleFor", { name: childName }) : t("autopayTitle")}
    >
      {t("autopayBody", {
        amount: formatInr(debit.amount, locale) ?? "",
        date: formatDate(debit.on) ?? "",
      })}
    </Alert>
  );
}
