"use client";

import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { MoneyField } from "@/components/form/MoneyField";
import { Input, TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import type { Locale } from "@/i18n/routing";
import { cn } from "@/lib/cn";
import { formatInr } from "@/lib/format";
import { fromPaise, toPaise, type DailyReport } from "./data";

export const HANDED_TO = ["bank", "management", "safe"] as const;

/** What the counted notes and coins come to, in paise; null when nothing was counted. */
export function countedPaise(
  notes: Readonly<Record<string, string>>,
  coins: string,
): number | null {
  const typed = Object.entries(notes).filter(([, count]) => count.trim() !== "");
  if (typed.length === 0 && coins.trim() === "") return null;
  return (
    typed.reduce((sum, [value, count]) => sum + Number(value) * 100 * (Number(count) || 0), 0) +
    (toPaise(coins || "0") ?? 0)
  );
}

/** The form's fields as the API's `cash_count`, or null when the drawer was not counted. */
export function cashCountOf(
  form: FormData,
): { notes: Record<string, number>; coins: string } | null {
  const notes: Record<string, string> = {};
  for (const [name, value] of form.entries()) {
    if (name.startsWith("note:")) notes[name.slice(5)] = String(value);
  }
  const coins = String(form.get("coins") ?? "");
  if (countedPaise(notes, coins) === null) return null;
  return {
    notes: Object.fromEntries(
      Object.entries(notes)
        .map(([value, count]) => [value, Number(count) || 0] as const)
        .filter(([, count]) => count > 0),
    ),
    coins: fromPaise(toPaise(coins || "0") ?? 0),
  };
}

/**
 * Counting the drawer at closing (FR-FIT-046): how many of each note, the coins, and at once
 * whether it agrees with the receipts. Optional: a school that counts on paper closes as before.
 */
export function CashCountFields({
  report,
  errors,
}: {
  report: Pick<DailyReport, "denominations" | "cash_to_hand_over">;
  errors: Record<string, string>;
}) {
  const t = useTranslations("fees.daily.drawer");
  const locale = useLocale() as Locale;
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [coins, setCoins] = useState("");
  const counted = countedPaise(notes, coins);
  const difference = counted === null ? null : counted - (toPaise(report.cash_to_hand_over) ?? 0);
  const money = (paise: number) => formatInr(fromPaise(paise), locale) ?? "";
  return (
    <fieldset className="space-y-3">
      <legend className="font-semibold">{t("title")}</legend>
      <p className="text-sm text-ink-muted">{t("hint")}</p>
      <div className="grid grid-cols-2 gap-x-6 gap-y-2">
        {(report.denominations ?? []).map((value) => (
          <label key={value} className="flex items-center justify-between gap-2 text-sm">
            <span className="num w-14 whitespace-nowrap">₹{value} ×</span>
            <Input
              name={`note:${value}`}
              aria-label={t("notes", { value })}
              inputMode="numeric"
              pattern="[0-9]*"
              maxLength={5}
              autoComplete="off"
              className="num min-w-0 flex-1"
              value={notes[String(value)] ?? ""}
              onChange={(event) =>
                setNotes((now) => ({
                  ...now,
                  [String(value)]: event.target.value.replace(/\D/g, ""),
                }))
              }
            />
          </label>
        ))}
      </div>
      <div className="grid grid-cols-2 items-end gap-x-6">
        <MoneyField
          name="coins"
          label={t("coins")}
          value={coins}
          onValueChange={setCoins}
          className="min-w-0"
        />
        <p role="status" className="min-h-10 min-w-0 text-sm">
          {counted === null || difference === null ? null : (
            <>
              {t("counted")} <span className="num font-semibold">{money(counted)}</span>
              <span className={cn("block", difference !== 0 && "font-semibold text-danger")}>
                {difference === 0
                  ? t("agrees")
                  : t(difference < 0 ? "short" : "over", { amount: money(Math.abs(difference)) })}
              </span>
            </>
          )}
        </p>
      </div>
      <SelectField
        name="handed_to"
        label={t("handedTo")}
        placeholder={t("notSaid")}
        options={HANDED_TO.map((v) => ({ value: v, label: t(`to.${v}`) }))}
      />
      <TextField
        name="note"
        label={t("note")}
        hint={difference ? t("noteNeeded") : undefined}
        error={errors.note}
        maxLength={200}
        autoComplete="off"
      />
    </fieldset>
  );
}

/** The counted drawer of a closed day, where the cash went and the note. */
export function CashCounted({ closed }: { closed: NonNullable<DailyReport["closed"]> }) {
  const t = useTranslations("fees.daily.drawer");
  const locale = useLocale() as Locale;
  if (!closed.cash_counted && !closed.handed_to && !closed.note) return null;
  const difference = toPaise(closed.cash_difference ?? "0") ?? 0;
  const notes = Object.entries(closed.cash_count?.notes ?? {})
    .sort(([a], [b]) => Number(b) - Number(a))
    .map(([value, count]) => `₹${value} × ${count}`);
  return (
    <div className="mt-1 space-y-0.5">
      {closed.cash_counted ? (
        <p className="num">
          {t("counted")} {formatInr(closed.cash_counted, locale)} ·{" "}
          {difference === 0
            ? t("agrees")
            : t(difference < 0 ? "short" : "over", {
                amount: formatInr(fromPaise(Math.abs(difference)), locale) ?? "",
              })}
          {notes.length ? <span className="block text-sm">{notes.join(", ")}</span> : null}
        </p>
      ) : null}
      {closed.handed_to ? <p>{t(`to.${closed.handed_to}`)}</p> : null}
      {closed.note ? <p className="break-words">{closed.note}</p> : null}
    </div>
  );
}
