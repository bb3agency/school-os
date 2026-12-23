"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { Combobox } from "@/components/form/Combobox";
import { FilterToolbar } from "@/components/form/FilterToolbar";
import { DateField } from "@/components/form/DateField";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary } from "@/components/ui/ErrorSummary";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { MetricRow } from "@/components/ui/MetricRow";
import { SelectField } from "@/components/ui/Select";
import { Toggle } from "@/components/ui/Toggle";
import { useSchoolDays } from "@/features/school-calendar/days";
import { useTypedFormWarning } from "@/features/sheets/unsaved";
import { Link } from "@/i18n/navigation";
import { toLoadable, useBffClient } from "@/lib/bff/query";
import { useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { useApiForm } from "@/lib/forms";
import {
  ADMISSIONS_KEYS,
  EMPTY_FILTERS,
  SOURCES,
  STAGES,
  createEnquiry,
  fetchOverview,
  searchEnquiries,
  type Enquiry,
  type EnquiryDetail,
  type Overview,
  type SearchFilters,
} from "./data";
import { enquirySchema } from "./schemas";
import {
  AdmissionsHeader,
  AdmissionsTabs,
  FollowUpPill,
  HiddenNotice,
  Loading,
  NoPermission,
  StagePill,
  isHidden,
  useAdmissionsCan,
} from "./parts";

const FIELDS = [
  "child_first_name",
  "class_id",
  "guardian_name",
  "phone",
  "source",
  "academic_year_id",
  "next_follow_up_on",
  "assigned_membership_id",
  "notes",
] as const;

const fieldId = (name: string) => `enquiry-${name.replaceAll("_", "-")}`;

/**
 * Fast entry (FR-ENQ-002..FR-ENQ-005, FR-ENQ-012, FR-ENQ-015): the office types an enquiry
 * while the family is at the counter or on the phone. Keyboard only: the first name has focus,
 * Tab moves through the fields, Enter saves; after saving the form is empty again with focus on
 * the first name, and any look-alike enquiry or current parent with the same phone is shown.
 */
function QuickEntry({ overview }: { overview: Overview }) {
  const t = useTranslations("admissions.entry");
  const ts = useTranslations("admissions.source");
  const api = useBffClient("staff");
  const first = useRef<HTMLInputElement>(null);
  const schoolDays = useSchoolDays();
  const [attempt, setAttempt] = useState(0);
  const [saved, setSaved] = useState<EnquiryDetail | null>(null);
  const [savedCount, setSavedCount] = useState(0);
  // The office starts typing at once (keyboard entry); not autoFocus, which a11y lint refuses.
  useEffect(() => first.current?.focus(), []);
  const tr = useTranslations("entryRecovery");
  // FR-DDA-513: a family at the desk is taken down here; a click elsewhere must not lose it.
  const typed = useTypedFormWarning(tr("leaveWarning"));
  const form = useApiForm({
    schema: enquirySchema,
    focusInvalid: false,
    onInvalid: () => setAttempt((n) => n + 1),
    invalidate: [ADMISSIONS_KEYS.all],
    submit: (data, key) => createEnquiry(api, data, key),
    onSuccess: (created, element) => {
      setSaved(created);
      setSavedCount((n) => n + 1);
      element.reset();
      typed.sent();
      first.current?.focus();
    },
  });
  const summary = FIELDS.flatMap((name) => {
    const message = form.errors[name];
    return message ? [{ fieldId: fieldId(name), message }] : [];
  });
  const classes = overview.classes.map((c) => ({
    value: c.class_id,
    label:
      c.remaining === null
        ? c.class_label
        : t("classWithSeats", { label: c.class_label, seats: c.remaining }),
  }));
  return (
    <Card>
      <h2 className="text-base font-semibold text-ink">{t("title")}</h2>
      <p className="mt-1 text-sm text-ink-muted">{t("description")}</p>
      <form
        noValidate
        onSubmit={form.onSubmit}
        onChange={typed.onChange}
        className="mt-4 space-y-4"
        aria-label={t("title")}
      >
        <ErrorSummary errors={summary} attempt={attempt} />
        <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <TextField
            ref={first}
            id={fieldId("child_first_name")}
            label={t("childFirstName")}
            name="child_first_name"
            maxLength={60}
            autoComplete="off"
            required
            error={form.errors.child_first_name}
          />
          <SelectField
            id={fieldId("class_id")}
            label={t("class")}
            name="class_id"
            placeholder={t("choose")}
            options={classes}
            required
            error={form.errors.class_id}
          />
          <TextField
            id={fieldId("guardian_name")}
            label={t("guardianName")}
            name="guardian_name"
            maxLength={120}
            autoComplete="off"
            required
            error={form.errors.guardian_name}
          />
          <TextField
            id={fieldId("phone")}
            label={t("phone")}
            hint={t("phoneHint")}
            name="phone"
            type="tel"
            inputMode="tel"
            maxLength={20}
            autoComplete="off"
            error={form.errors.phone}
          />
          <SelectField
            id={fieldId("source")}
            label={t("source")}
            name="source"
            placeholder={t("choose")}
            options={SOURCES.map((s) => ({ value: s, label: ts(s) }))}
            required
            error={form.errors.source}
          />
          <SelectField
            id={fieldId("academic_year_id")}
            label={t("year")}
            name="academic_year_id"
            defaultValue={overview.academic_year_id ?? ""}
            options={overview.years.map((y) => ({ value: y.id, label: y.label }))}
            required
            error={form.errors.academic_year_id}
          />
          <DateField
            id={fieldId("next_follow_up_on")}
            label={t("followUp")}
            name="next_follow_up_on"
            error={form.errors.next_follow_up_on}
            {...schoolDays}
          />
          <Combobox
            id={fieldId("assigned_membership_id")}
            label={t("assigned")}
            name="assigned_membership_id"
            placeholder={t("unassigned")}
            options={overview.staff.map((m) => ({
              value: m.membership_id,
              label: m.display_name ?? m.membership_id,
            }))}
            error={form.errors.assigned_membership_id}
          />
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          <TextAreaField
            id={fieldId("notes")}
            label={t("notes")}
            hint={t("notesHint")}
            name="notes"
            rows={2}
            maxLength={500}
            error={form.errors.notes}
          />
          <Toggle
            key={savedCount}
            name="whatsapp_agreed"
            label={t("whatsapp")}
            description={t("whatsappHint")}
          />
        </div>
        <ApiErrorAlert error={form.error} namespace="admissions" />
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" disabled={form.pending}>
            {t("save")}
          </Button>
          <span className="text-xs text-ink-muted">{t("keyboardHint")}</span>
        </div>
      </form>
      {saved ? <SavedNotice enquiry={saved} /> : null}
    </Card>
  );
}

function SavedNotice({ enquiry }: { enquiry: EnquiryDetail }) {
  const t = useTranslations("admissions.entry");
  return (
    <div className="mt-4 space-y-3" role="status">
      <Alert tone="success" title={t("savedTitle", { name: enquiry.child_first_name })}>
        <Link href={`/admissions/enquiries/${enquiry.id}`} className="text-primary underline">
          {t("openSaved")}
        </Link>
      </Alert>
      {enquiry.duplicates.length ? (
        <Alert tone="warning" title={t("duplicatesTitle", { count: enquiry.duplicates.length })}>
          <p>{t("duplicatesBody")}</p>
          <ul className="mt-2 list-disc ps-5">
            {enquiry.duplicates.map((d) => (
              <li key={d.id}>
                <Link href={`/admissions/enquiries/${d.id}`} className="text-primary underline">
                  {t("duplicateLine", {
                    name: d.child_first_name,
                    klass: d.class_label ?? "",
                    reason: d.reason,
                  })}
                </Link>
              </li>
            ))}
          </ul>
        </Alert>
      ) : null}
      {enquiry.siblings.length ? (
        <Alert tone="info" title={t("siblingTitle")}>
          <p>{t("siblingBody")}</p>
          <ul className="mt-2 list-disc ps-5">
            {enquiry.siblings.map((s) => (
              <li key={s.guardian_id}>
                {t("siblingLine", {
                  guardian: s.guardian_name ?? "",
                  children: s.children.map((c) => c.display_name ?? "").join(", "),
                })}
              </li>
            ))}
          </ul>
        </Alert>
      ) : null}
    </div>
  );
}

function Filters({
  overview,
  filters,
  onChange,
  today,
}: {
  overview: Overview;
  filters: SearchFilters;
  onChange: (next: SearchFilters) => void;
  today: boolean;
}) {
  const [formKey, setFormKey] = useState(0);
  const t = useTranslations("admissions.filters");
  const tst = useTranslations("admissions.stage");
  const ts = useTranslations("admissions.source");
  const url = viewOf(filters);
  return (
    <FilterToolbar
      label={t("label")}
      formKey={formKey}
      // Every choice applies at once; Enter in the search box has nothing left to do.
      onSubmit={(event) => event.preventDefault()}
      activeCount={Object.keys(url).length}
      search={
        <TextField
          label={t("search")}
          hint={t("searchHint")}
          name="q"
          type="search"
          maxLength={60}
          defaultValue={filters.query}
          autoComplete="off"
          onChange={(event) => onChange({ ...filters, query: event.target.value })}
        />
      }
      filters={
        <>
          <SelectField
            label={t("class")}
            name="class"
            value={filters.class_id ?? ""}
            placeholder={t("all")}
            options={overview.classes.map((c) => ({ value: c.class_id, label: c.class_label }))}
            onChange={(event) => onChange({ ...filters, class_id: event.target.value || null })}
          />
          <SelectField
            label={t("stage")}
            name="stage"
            value={filters.stage ?? ""}
            placeholder={t("all")}
            options={STAGES.map((s) => ({ value: s, label: tst(s) }))}
            onChange={(event) => onChange({ ...filters, stage: stageOf(event.target.value) })}
          />
          <SelectField
            label={t("source")}
            name="source"
            value={filters.source ?? ""}
            placeholder={t("all")}
            options={SOURCES.map((s) => ({ value: s, label: ts(s) }))}
            onChange={(event) => onChange({ ...filters, source: sourceOf(event.target.value) })}
          />
          {today ? (
            <SelectField
              label={t("due")}
              name="due"
              value={filters.due ?? "due"}
              options={[
                { value: "due", label: t("dueAll") },
                { value: "today", label: t("dueToday") },
                { value: "overdue", label: t("dueOverdue") },
              ]}
              onChange={(event) =>
                onChange({ ...filters, due: event.target.value as SearchFilters["due"] })
              }
            />
          ) : null}
        </>
      }
      actions={
        today ? null : (
          <span className="flex flex-col gap-1 text-sm">
            <label className="flex min-h-6 items-center gap-2 pointer-coarse:min-h-11">
              <input
                type="checkbox"
                className="size-4"
                checked={filters.mine}
                onChange={(event) => onChange({ ...filters, mine: event.target.checked })}
              />
              {t("mine")}
            </label>
            <label className="flex min-h-6 items-center gap-2 pointer-coarse:min-h-11">
              <input
                type="checkbox"
                className="size-4"
                checked={!filters.open_only}
                onChange={(event) => onChange({ ...filters, open_only: !event.target.checked })}
              />
              {t("includeClosed")}
            </label>
          </span>
        )
      }
      {...(today
        ? {}
        : {
            views: {
              listId: "admissions",
              values: url,
              onApply: (values) => {
                // A view replaces the filters, never the name or number being looked for.
                onChange({
                  ...EMPTY_FILTERS,
                  academic_year_id: filters.academic_year_id,
                  query: filters.query,
                  class_id: values.class_id ?? null,
                  stage: stageOf(values.stage),
                  source: sourceOf(values.source),
                  mine: values.mine === "1",
                  open_only: values.closed !== "1",
                });
                setFormKey((n) => n + 1);
              },
            },
          })}
    />
  );
}

const stageOf = (value: string | undefined): SearchFilters["stage"] =>
  STAGES.find((item) => item === value) ?? null;
const sourceOf = (value: string | undefined): SearchFilters["source"] =>
  SOURCES.find((item) => item === value) ?? null;

/** What a saved view keeps: classes and fixed words, never a name or a phone number (SEC-008). */
function viewOf(filters: SearchFilters): Record<string, string> {
  return {
    ...(filters.class_id ? { class_id: filters.class_id } : {}),
    ...(filters.stage ? { stage: filters.stage } : {}),
    ...(filters.source ? { source: filters.source } : {}),
    ...(filters.mine ? { mine: "1" } : {}),
    ...(filters.open_only ? {} : { closed: "1" }),
  };
}

/**
 * The enquiry register (FR-ENQ-011, FR-ENQ-016, FR-ENQ-019): fast entry at the top, the
 * counts, then every enquiry with filters. ``view="today"`` is "Follow-ups due": open enquiries
 * whose follow-up date is today or earlier, earliest first (the reminder notice opens it).
 */
export function RegisterScreen({ view = "register" }: { view?: "register" | "today" }) {
  const tc = useTranslations("common");
  const t = useTranslations("admissions");
  const tl = useTranslations("admissions.list");
  const api = useBffClient("staff");
  const access = useAdmissionsCan();
  const meLoaded = useStaffMe() !== undefined;
  const today = view === "today";
  const [filters, setFilters] = useState<SearchFilters>(
    today ? { ...EMPTY_FILTERS, due: "due" } : EMPTY_FILTERS,
  );
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1] ?? null;
  const overview = useQuery({
    queryKey: ADMISSIONS_KEYS.overview(null),
    queryFn: () => fetchOverview(api, null),
    enabled: access.read,
    retry: false,
  });
  const scoped = { ...filters, academic_year_id: filters.academic_year_id };
  const list = useQuery({
    queryKey: [...ADMISSIONS_KEYS.search(scoped), cursor],
    queryFn: () => searchEnquiries(api, scoped, cursor),
    enabled: access.read && overview.isSuccess,
    retry: false,
  });
  const change = (next: SearchFilters) => {
    setFilters(next);
    setCursors([null]);
  };

  const header = (
    <AdmissionsHeader
      title={today ? t("todayTitle") : t("title")}
      description={today ? t("todayDescription") : t("description")}
      crumbs={today ? [{ label: t("todayTitle") }] : []}
    />
  );
  if (!meLoaded || (access.read && overview.isPending)) {
    return (
      <div className="space-y-5">
        {header}
        <Loading />
      </div>
    );
  }
  if (!access.read) {
    return (
      <div className="space-y-5">
        {header}
        <AdmissionsTabs active="reports" />
        <NoPermission />
      </div>
    );
  }
  if (isHidden(overview.error) || !overview.data) {
    return (
      <div className="space-y-5">
        {header}
        {isHidden(overview.error) ? <HiddenNotice /> : <ApiErrorAlert error={overview.error} />}
      </div>
    );
  }
  const data = overview.data;
  const open = Object.entries(data.stage_counts)
    .filter(([stage]) => stage !== "admitted" && stage !== "closed_lost")
    .reduce((sum, [, n]) => sum + n, 0);
  const seats = data.classes.filter((c) => c.seats !== null);
  // The years come newest first: an index before the current one is a year not yet running.
  const at = data.years.findIndex((y) => y.id === data.academic_year_id);
  const laterYear = at >= 0 && at < data.years.findIndex((y) => y.is_current);
  // The list below holds every year's enquiries; these two counts are one year's and say which.
  const year = data.years.find((y) => y.id === data.academic_year_id)?.label;

  const columns: ColumnV2<Enquiry>[] = [
    {
      key: "child",
      stack: "title",
      header: tl("colChild"),
      cell: (e) => (
        <span className="flex flex-col gap-0.5">
          <Link
            href={`/admissions/enquiries/${e.id}`}
            className="inline-block min-h-6 font-semibold break-words text-primary underline-offset-4 after:absolute after:inset-0 hover:underline"
          >
            {e.child_first_name}
          </Link>
          <span className="text-xs text-ink-muted">
            {[e.class_label, e.year_label].filter(Boolean).join(" · ")}
          </span>
        </span>
      ),
    },
    {
      key: "guardian",
      header: tl("colGuardian"),
      cell: (e) => (
        <span className="flex flex-col gap-0.5 text-sm break-words">
          {e.guardian_name ?? tl("contactCleared")}
          {e.phone_last4 ? (
            <span className="num text-xs text-ink-muted">
              {tl("phoneEnding", { last4: e.phone_last4 })}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "source",
      header: tl("colSource"),
      cell: (e) => <span className="text-sm">{t(`source.${e.source}`)}</span>,
    },
    {
      key: "stage",
      header: tl("colStage"),
      cell: (e) => <StagePill stage={e.stage} />,
    },
    {
      key: "follow",
      header: tl("colFollowUp"),
      cell: (e) => (
        <span className="flex flex-col items-start gap-1">
          {e.next_follow_up_on ? (
            <span className="num text-sm whitespace-nowrap">{formatDate(e.next_follow_up_on)}</span>
          ) : (
            <span className="text-sm text-ink-muted">{tl("noFollowUp")}</span>
          )}
          <FollowUpPill state={e.follow_up_state} />
        </span>
      ),
    },
    {
      key: "assigned",
      header: tl("colAssigned"),
      cell: (e) => (
        <span className="text-sm break-words">
          {e.assigned?.display_name ?? <span className="text-ink-muted">{tl("unassigned")}</span>}
        </span>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      {header}
      <AdmissionsTabs active={today ? "today" : "register"} />
      <MetricRow
        label={tc("keyNumbers")}
        unavailableLabel={tc("notAvailable")}
        items={[
          {
            id: "dueToday",
            label: t("counts.dueToday"),
            value: String(data.due_today),
            ...(today ? {} : { href: "/admissions/today" }),
          },
          {
            id: "overdue",
            label: t("counts.overdue"),
            value: String(data.overdue),
            ...(today ? {} : { href: "/admissions/today" }),
          },
          {
            id: "open",
            label: year ? t("counts.openForYear", { year }) : t("counts.open"),
            value: String(open),
          },
          {
            id: "admitted",
            label: year ? t("counts.admittedForYear", { year }) : t("counts.admitted"),
            value: String(data.stage_counts["admitted"] ?? 0),
          },
        ]}
      />
      {seats.length ? (
        <p className="text-sm text-ink-muted">
          {t("seatsLine", {
            list: seats
              .map((c) => t("seatsItem", { label: c.class_label, remaining: c.remaining ?? 0 }))
              .join(" · "),
          })}
          {/* FR-DDA-242: before the promotion next year's classes hold only new admissions. */}
          {laterYear ? <span className="block">{t("seatsBeforePromotion")}</span> : null}
        </p>
      ) : null}
      {access.manage && !today ? <QuickEntry overview={data} /> : null}
      <DataTableV2
        id={today ? "admissions-today" : "admissions-register"}
        stacked
        caption={today ? t("todayTitle") : t("title")}
        captionHidden
        columns={columns}
        toolbar={<Filters overview={data} filters={filters} onChange={change} today={today} />}
        state={toLoadable({ ...list, data: list.data?.data })}
        rowKey={(e) => e.id}
        emptyTitle={today ? tl("emptyTodayTitle") : tl("emptyTitle")}
        emptyBody={today ? tl("emptyTodayBody") : tl("emptyBody")}
        onRetry={() => void list.refetch()}
      />
      {list.data ? (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className="text-ink-muted">{tl("total", { count: list.data.total })}</span>
          {cursors.length > 1 ? (
            <Button size="sm" variant="secondary" onClick={() => setCursors(cursors.slice(0, -1))}>
              {tl("previous")}
            </Button>
          ) : null}
          {list.data.next_cursor ? (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setCursors([...cursors, list.data?.next_cursor ?? null])}
            >
              {tl("next")}
            </Button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
