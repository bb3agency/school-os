"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { DateField } from "@/components/form/DateField";
import { MultiSelect } from "@/components/form/MultiSelect";
import { NumberField } from "@/components/form/NumberField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Link, useRouter } from "@/i18n/navigation";
import { useSchoolDays } from "@/features/school-calendar/days";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formList } from "@/lib/forms";
import { formatDate } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import {
  PERIODS,
  PTM_KEYS,
  PTM_PERM,
  createEvent,
  formatSlot,
  planSchema,
  totals,
  useCurrentSections,
  usePtmEvents,
  type PtmEvent,
} from "./data";

/** Plan a meeting (FR-PTM-002): title, term, date, time window, slot length and sections. */
function PlanDialog({ onClose }: { onClose: () => void }) {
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

function items(state: Loadable<{ items: PtmEvent[] }>): Loadable<readonly PtmEvent[]> {
  return state.status === "ready" ? { status: "ready", data: state.data.items } : state;
}

/**
 * Parent-teacher meetings (wave F7; FR-PTM-005, FR-PTM-030): this year's meetings with the
 * sections you reach, how many families have a slot and how many came. The office plans a
 * meeting; class teachers see their own sections.
 */
export function PtmScreen() {
  const t = useTranslations("ptm");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const tp = useTranslations("ptm.periods");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(PTM_PERM.read);
  const manage = can(PTM_PERM.manage);
  const [planning, setPlanning] = useState(false);
  const events = usePtmEvents(allowed);

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
      actions={
        manage ? (
          <Button variant="primary" onClick={() => setPlanning(true)}>
            {t("planButton")}
          </Button>
        ) : undefined
      }
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <LoadingState label={tc("loading")} />
      </div>
    );
  }
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }

  const columns: ColumnV2<PtmEvent>[] = [
    {
      key: "meeting",
      stack: "title",
      header: t("colMeeting"),
      cell: (e) => (
        <Link
          href={`/ptm/${e.id}`}
          className="font-semibold break-words text-primary underline-offset-4 hover:underline"
        >
          {e.title}
        </Link>
      ),
    },
    {
      key: "when",
      header: t("colWhen"),
      cell: (e) => (
        <span className="num text-sm whitespace-nowrap">
          {formatDate(e.held_on)}, {formatSlot(e.starts_at)} – {formatSlot(e.ends_at)}
        </span>
      ),
    },
    { key: "period", header: t("colPeriod"), cell: (e) => tp(e.period as "T1") },
    {
      key: "families",
      header: t("colFamilies"),
      numeric: true,
      cell: (e) => {
        const sum = totals(e.sections);
        return (
          <span className="num text-sm whitespace-nowrap">
            {t("familiesValue", { slots: sum.slots, students: sum.students, came: sum.came })}
          </span>
        );
      },
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (e) =>
        e.status === "cancelled" ? (
          <Pill variant="tag">{t("status.cancelled")}</Pill>
        ) : (
          <Pill variant="progress">{t("status.planned")}</Pill>
        ),
    },
  ];

  return (
    <div className="space-y-5">
      {header}
      <DataTableV2
        id="ptm-events"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={items(events)}
        rowKey={(e) => e.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={manage ? t("emptyBodyManage") : t("emptyBody")}
      />
      {planning ? <PlanDialog onClose={() => setPlanning(false)} /> : null}
    </div>
  );
}
