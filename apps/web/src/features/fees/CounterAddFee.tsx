"use client";

import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { SelectField } from "@/components/ui/Select";
import type { Locale } from "@/i18n/routing";
import { ApiError, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatInr } from "@/lib/format";
import { addonApi, ADDON_KEYS, type Addon } from "./addons";
import { KEYS, MANAGE, type Account } from "./data";

/**
 * From which instalment a fee is charged when it is added at the counter: the first one whose due
 * date is still ahead, else the fee's last (an ID card has one amount: that one).
 */
export function startInstalment(
  addon: Pick<Addon, "amounts">,
  lines: readonly Pick<Account["lines"][number], "instalment_no" | "due_on">[],
  today: string,
): number {
  const own = Object.keys(addon.amounts ?? {})
    .map(Number)
    .sort((a, b) => a - b);
  const ahead = new Set(
    lines.filter((l) => l.due_on !== null && l.due_on >= today).map((l) => l.instalment_no),
  );
  return own.find((no) => ahead.has(no)) ?? own.at(-1) ?? 1;
}

/**
 * "Add a fee" beside the dues (FR-FIT-056): a parent asks for an ID card, books or the bus while
 * standing at the counter. One of the school's add-on fees is charged to this student and is then
 * due like any other line. Only for people who set fees up (`fee.manage`); a wrong one is taken
 * off in Add-on fees, with a second person's approval.
 */
export function AddFeeButton({ account, today }: { account: Account; today: string }) {
  const t = useTranslations("fees.counter.addFee");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const api = useBffClient("staff");
  const allowed = can(MANAGE);
  const addons = useApiQuery(ADDON_KEYS.list, () => addonApi(api).list(), { enabled: allowed });
  const [chosen, setChosen] = useState("");
  if (!allowed || addons.status !== "ready") return null;
  const offered = addons.data.items.filter(
    (a) => a.active && a.academic_year_id === account.academic_year_id && a.amounts !== null,
  );
  if (offered.length === 0) return null;
  const addon = offered.find((a) => a.id === chosen) ?? offered[0];
  if (!addon) return null;
  const labels = new Map(account.lines.map((l) => [l.instalment_no, l.label]));
  const numbers = Object.keys(addon.amounts ?? {})
    .map(Number)
    .sort((a, b) => a - b);
  return (
    <ActionDialog
      triggerLabel={t("open")}
      triggerSize="sm"
      title={t("title", { name: account.display_name ?? "" })}
      description={t("body")}
      confirmLabel={t("confirm")}
      schema={z.object({
        addon_id: z.string().min(1, { error: "required" }),
        start_instalment: z.coerce.number().int().min(1),
      })}
      invalidate={[KEYS.all]}
      errorNamespace="fees"
      submit={async (input) => {
        const out = await addonApi(api).assign(input.addon_id, {
          student_ids: [account.student_id],
          start_instalment: input.start_instalment,
        });
        const skipped = out.skipped[0];
        if (skipped) {
          throw new ApiError(409, `addon_${skipped.reason}`);
        }
        return out;
      }}
    >
      {(errors) => (
        <>
          <SelectField
            name="addon_id"
            label={t("fee")}
            error={errors.addon_id}
            value={addon.id}
            onChange={(event) => setChosen(event.target.value)}
            options={offered.map((a) => ({
              value: a.id,
              label: `${a.label} · ${a.head_name} · ${formatInr(a.total, locale) ?? ""}`,
            }))}
          />
          {/* Keyed: another fee starts from its own instalment. */}
          <SelectField
            key={addon.id}
            name="start_instalment"
            label={t("from")}
            hint={t("fromHint")}
            error={errors.start_instalment}
            defaultValue={String(startInstalment(addon, account.lines, today))}
            options={numbers.map((no) => ({
              value: String(no),
              label: `${labels.get(no) ?? t("instalment", { no })} · ${
                formatInr(addon.amounts?.[String(no)] ?? null, locale) ?? ""
              }`,
            }))}
          />
        </>
      )}
    </ActionDialog>
  );
}
