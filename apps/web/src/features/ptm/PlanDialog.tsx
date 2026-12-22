"use client";

import { useTranslations } from "next-intl";
import { DateField } from "@/components/form/DateField";
import { MultiSelect } from "@/components/form/MultiSelect";
import { NumberField } from "@/components/form/NumberField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import { useRouter } from "@/i18n/navigation";
import { useSchoolDays } from "@/features/school-calendar/days";
import { useBffClient } from "@/lib/bff/query";
import { formList } from "@/lib/forms";
import { PERIODS, PTM_KEYS, createEvent, useCurrentSections } from "./data";
import { planSchema } from "./schemas";

/** Plan a meeting (FR-PTM-002): title, term, date, time window, slot length and sections. */
export function PlanDialog({ onClose }: { onClose: () => void }) {
  const t = useTranslations("ptm.plan");
  const tp = useTranslations("ptm.periods");
  const api = useBffClient("staff");
  const router = useRouter();
  const { sections, loading } = useCurrentSections();
  const schoolDays = useSchoolDays();
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={t("description")}
      confirmLabel={t("confirm")}
      schema={planSchema}
      extra={(form) => ({ section_ids: formList(form, "section_ids") })}
      invalidate={[PTM_KEYS.events]}
      errorNamespace="ptm"
      errorSummary
      submit={(data, key) => createEvent(api, data, key)}
      onSuccess={(event) => {
        onClose();
        router.push(`/ptm/${event.id}`);
      }}
    >
      {(errors) => (
        <div className="space-y-4">
          <TextField
            label={t("name")}
            hint={t("nameHint")}
            name="title"
            maxLength={120}
            error={errors.title}
            required
          />
          <SelectField
            label={t("period")}
            name="period"
            defaultValue="T1"
            options={PERIODS.map((p) => ({ value: p, label: tp(p) }))}
            error={errors.period}
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <DateField
              label={t("date")}
              name="held_on"
              error={errors.held_on}
              required
              {...schoolDays}
            />
            <NumberField
              label={t("slotMinutes")}
              name="slot_minutes"
              min={5}
              max={60}
              step={5}
              defaultValue="10"
              error={errors.slot_minutes}
            />
            <TextField
              label={t("startsAt")}
              name="starts_at"
              type="time"
              defaultValue="10:00"
              error={errors.starts_at}
              required
            />
            <TextField
              label={t("endsAt")}
              name="ends_at"
              type="time"
              defaultValue="13:00"
              error={errors.ends_at}
              required
            />
          </div>
          <MultiSelect
            label={t("sections")}
            name="section_ids"
            hint={loading ? t("loadingSections") : t("sectionsHint")}
            options={sections.map((s) => ({ value: s.id, label: s.label }))}
            disabled={loading}
            error={errors.section_ids}
          />
          <p className="text-sm text-ink-muted">{t("noBooking")}</p>
        </div>
      )}
    </ActionDialog>
  );
}
