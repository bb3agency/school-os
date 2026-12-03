"use client";

import { useTranslations } from "next-intl";
import { DateField } from "@/components/form/DateField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { SelectField } from "@/components/ui/Select";
import { addDays } from "@/lib/days";
import { printPage } from "@/lib/print-page";
import * as z from "@/lib/zod";
import { printHref } from "./data";

/** How far ahead a slip may ask (config `dues_slip.max_days_ahead`). */
const MAX_DAYS_AHEAD = 120;

/** The print page of due slips: of a class, of one fee account, or of the whole school. */
export function slipsHref(of: { class_id?: string; account_id?: string; due_by?: string }): string {
  const query = new URLSearchParams(
    Object.entries(of).filter((one): one is [string, string] => Boolean(one[1])),
  ).toString();
  return printHref(`/api/v1/fees/dues/slips/print${query ? `?${query}` : ""}`);
}

/**
 * "Print fee due slips" (FR-FIT-050): the small papers sent home with the children before a term
 * falls due. Six to a sheet, a new sheet for each section, so each class teacher gets her own.
 */
export function DueSlipsDialog({
  open,
  onOpenChange,
  classes,
  classId,
  today,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  classes: readonly { value: string; label: string }[];
  /** The class the list is filtered by. */
  classId: string;
  today: string;
}) {
  const t = useTranslations("fees.dues");
  return (
    <ActionDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("slipsTitle")}
      description={t("slipsBody")}
      confirmLabel={t("slipsConfirm")}
      schema={z.object({
        class_id: z.string(),
        due_by: z.string().regex(/^\d{4}-\d{2}-\d{2}$/, { error: "invalidDate" }),
      })}
      invalidate={[]}
      errorNamespace="fees"
      submit={(input) => {
        printPage(slipsHref(input));
        return Promise.resolve(null);
      }}
    >
      {(errors) => (
        <>
          <SelectField
            name="class_id"
            label={t("class")}
            placeholder={t("allClasses")}
            defaultValue={classId}
            options={[...classes]}
          />
          <DateField
            name="due_by"
            label={t("slipsDueBy")}
            hint={t("slipsDueByHint")}
            defaultValue={today}
            min={today}
            max={today ? addDays(today, MAX_DAYS_AHEAD) : undefined}
            error={errors.due_by}
            className="max-w-60"
          />
        </>
      )}
    </ActionDialog>
  );
}
