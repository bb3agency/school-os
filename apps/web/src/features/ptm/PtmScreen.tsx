"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Link, useRouter } from "@/i18n/navigation";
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
            <TextField
              label={t("date")}
              name="held_on"
              type="date"
              error={errors.held_on}
              required
            />
            <TextField
              label={t("slotMinutes")}
              name="slot_minutes"
              type="number"
              inputMode="numeric"
              min={5}
              max={60}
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
          <fieldset className="space-y-2" aria-describedby="ptm-sections-hint">
            <legend className="text-sm font-semibold text-ink">{t("sections")}</legend>
            <p id="ptm-sections-hint" className="text-sm text-ink-muted">
              {loading ? t("loadingSections") : t("sectionsHint")}
            </p>
            <div className="grid max-h-56 gap-2 overflow-y-auto sm:grid-cols-3">
              {sections.map((s) => (
                <label key={s.id} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    name="section_ids"
                    value={s.id}
                    className="size-4 accent-primary"
                  />
                  <span>{s.label}</span>
                </label>
              ))}
            </div>
            {errors.section_ids ? (
              <p className="text-sm text-danger-ink" role="alert">
                {errors.section_ids}
              </p>
            ) : null}
          </fieldset>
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
