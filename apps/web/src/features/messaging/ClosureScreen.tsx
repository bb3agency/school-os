"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { DateField } from "@/components/form/DateField";
import { MultiSelect } from "@/components/form/MultiSelect";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { TextAreaField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { addEntry, CALENDAR_MANAGE, SCHOOL_CALENDAR_KEYS } from "@/features/school-calendar/data";
import { useCurrentCalendar } from "@/features/school-calendar/days";
import { useSchoolStructure, useSectionOptions } from "@/features/students/StudentList";
import type { Locale } from "@/i18n/routing";
import { ApiError, newIdempotencyKey, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount, formatDate, formatDateTime, formatInr } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import { READ, hhmm, isUnavailable, reachesSectionsOnly } from "./data";
import {
  CLOSURE_REASONS,
  CLOSURE_SEND,
  NOTICE_TEXT_MAX,
  REACH_KEYS,
  previewClosure,
  previewReopening,
  sendClosure,
  sendReopening,
  useClosures,
  type Closure,
  type ClosureInput,
  type ClosurePreview,
  type ClosureReason,
  type ClosureReopening,
  type ClosureReopeningPreview,
} from "./reach-data";

/**
 * FP-02: the urgent closure message (FR-MSG-047..055; ADR-0043 amendment, lead decision D85).
 * The principal (``message.closure.send``, step-up MFA: the BFF asks for it) chooses the whole
 * school or sections, the dates and a reason from the list; the preview shows the exact English
 * text, who gets it and when it goes out (06:00-21:30 IST, also during quiet hours, never
 * outside that window). Recent closure messages and how many were sent are listed for everyone
 * with school-wide ``message.read``.
 *
 * FP-02 follow-up (FR-MSG-056..065; lead decision D86): the optional order text shown only on
 * the closure's parent page (the message's "See details" button), and one "school reopens"
 * message per closure, previewed and sent the same way (step-up, same window).
 */

const MAX_DAYS_AHEAD = 7;
/** The longest closure, both days counted (`closure.max_days`). */
const MAX_CLOSURE_DAYS = 7;

/** The dates a typed value must be in (a typed date ignores the picker's min and max). */
function outside(value: string, min: string, max: string): boolean {
  return value !== "" && (value < min || value > max);
}

function istToday(): string {
  // en-CA formats as YYYY-MM-DD; the school's calendar day is IST.
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}

function addDays(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/**
 * A closure called before noon is about today (a bandh or a rain holiday declared at 7 in the
 * morning), a later one about tomorrow (FR-FIT-086).
 */
export function firstClosedDay(now: Date = new Date()): string {
  const hour = Number(
    new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kolkata",
      hour: "2-digit",
      hour12: false,
    }).format(now),
  );
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(now);
  return hour < 12 ? today : addDays(today, 1);
}

/**
 * FR-QA5-165: the closure's days split into runs of days that no school-wide calendar entry
 * covers yet (entries of one scope never overlap, FR-CAL-006) and the days that are covered.
 * A class's own entry does not block a whole-school holiday.
 */
export function freeRuns(
  first: string,
  last: string,
  entries: readonly { starts_on: string; ends_on: string; class_id?: string | null }[],
): { runs: [string, string][]; taken: string[] } {
  const school = entries.filter((entry) => !entry.class_id);
  const runs: [string, string][] = [];
  const taken: string[] = [];
  for (let day = first; day <= last; day = addDays(day, 1)) {
    if (school.some((entry) => entry.starts_on <= day && day <= entry.ends_on)) {
      taken.push(day);
      continue;
    }
    const run = runs.at(-1);
    if (run && addDays(run[1], 1) === day) run[1] = day;
    else runs.push([day, day]);
  }
  return { runs, taken };
}

type InCalendar =
  { kind: "added"; marks: number; taken: string[] } | { kind: "already" } | { kind: "failed" };

function ClosureForm() {
  const t = useTranslations("messaging.closures");
  const tr = useTranslations("messaging.log.reasons");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const locale = useLocale() as Locale;
  const structure = useSchoolStructure();
  const sections = useSectionOptions(structure);
  const [today] = useState(istToday);
  const [wholeSchool, setWholeSchool] = useState(true);
  const [chosen, setChosen] = useState<Set<string>>(() => new Set());
  const [from, setFrom] = useState(() => firstClosedDay());
  const [to, setTo] = useState("");
  const [reason, setReason] = useState<ClosureReason>("weather");
  const [noticeText, setNoticeText] = useState("");
  // FR-FIT-085: the same days as a holiday in the school calendar. Without it the day stays a
  // working day: registers count it as "not marked" and percentages fall.
  const calendar = useCurrentCalendar(useStaffCan()(CALENDAR_MANAGE));
  const [addHoliday, setAddHoliday] = useState(true);
  const [inCalendar, setInCalendar] = useState<InCalendar | null>(null);
  const [preview, setPreview] = useState<{ input: ClosureInput; out: ClosurePreview } | null>(null);
  const [sent, setSent] = useState<Closure | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const confirmKey = useMemo(() => (preview ? newIdempotencyKey() : ""), [preview]);
  const count = (n: number | undefined) => formatCount(n ?? 0, locale) ?? "0";

  function changed() {
    setPreview(null);
    setSent(null);
    setInCalendar(null);
  }

  const input: ClosureInput = {
    whole_school: wholeSchool,
    ...(wholeSchool ? {} : { section_ids: [...chosen] }),
    closed_from: from,
    ...(to ? { closed_to: to } : {}),
    reason,
    ...(noticeText.trim() ? { notice_text: noticeText.trim() } : {}),
  };
  const lastFrom = addDays(today, MAX_DAYS_AHEAD);
  const fromWrong = outside(from, today, lastFrom);
  const firstTo = from || today;
  const lastTo = addDays(firstTo, MAX_CLOSURE_DAYS - 1);
  const toWrong = !fromWrong && outside(to, firstTo, lastTo);
  const between = (min: string, max: string) =>
    t("dateBetween", { min: formatDate(min) ?? min, max: formatDate(max) ?? max });
  const ready = from !== "" && !fromWrong && !toWrong && (wholeSchool || chosen.size > 0);

  const canAddHoliday =
    calendar !== null &&
    calendar.set_up &&
    wholeSchool &&
    from !== "" &&
    calendar.starts_on <= from &&
    (to || from) <= calendar.ends_on;

  /**
   * The closure is sent: put its days in the calendar too. Days that already have a school-wide
   * entry stay as they are and are named; the free days are added (FR-QA5-165).
   */
  async function addToCalendar(closure: Closure) {
    if (!calendar) return;
    const { runs, taken } = freeRuns(closure.closed_from, closure.closed_to, calendar.entries);
    let marks = 0;
    let added = 0;
    try {
      for (const [starts_on, ends_on] of runs) {
        try {
          const entry = await addEntry(
            api,
            calendar.academic_year_id,
            {
              kind: "holiday",
              name: t("calendarName", { reason: t(`reasons.${closure.reason as ClosureReason}`) }),
              starts_on,
              ends_on,
            },
            newIdempotencyKey(),
          );
          marks += entry.attendance_marks;
          added += 1;
        } catch (failure) {
          // The calendar changed since it was read: these days have an entry now.
          if (!(failure instanceof ApiError && failure.code === "calendar_overlap")) throw failure;
          for (let day = starts_on; day <= ends_on; day = addDays(day, 1)) taken.push(day);
        }
      }
      taken.sort();
      setInCalendar(added > 0 ? { kind: "added", marks, taken } : { kind: "already" });
    } catch {
      setInCalendar({ kind: "failed" });
    } finally {
      if (runs.length > 0)
        await queryClient.invalidateQueries({ queryKey: SCHOOL_CALENDAR_KEYS.all });
    }
  }

  async function check() {
    setPending(true);
    setError(undefined);
    try {
      setPreview({ input, out: await previewClosure(api, input) });
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  async function confirm() {
    if (!preview) return;
    setPending(true);
    setError(undefined);
    try {
      const out = await sendClosure(
        api,
        { ...preview.input, preview_token: preview.out.preview_token },
        confirmKey,
      );
      setSent(out);
      setPreview(null);
      if (canAddHoliday && addHoliday) await addToCalendar(out);
      await queryClient.invalidateQueries({ queryKey: REACH_KEYS.closures });
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  const p = preview?.out;
  return (
    <Card title={t("formTitle")} description={t("formDescription")}>
      <div className="space-y-4">
        {/* Not editable while the preview loads: it would be for the choices before the change. */}
        <div className="grid items-end gap-4 sm:grid-cols-[auto_minmax(0,1fr)]">
          <SegmentedControl
            legend={t("audience")}
            legendVisible
            value={wholeSchool ? "school" : "sections"}
            onValueChange={(value) => {
              setWholeSchool(value === "school");
              changed();
            }}
            options={(["school", "sections"] as const).map((value) => ({
              value,
              label: t(`audiences.${value}`),
              disabled: pending,
            }))}
          />
          {!wholeSchool ? (
            <MultiSelect
              label={t("sections")}
              placeholder={t("noSections")}
              options={sections}
              value={[...chosen]}
              disabled={pending}
              onValueChange={(ids) => {
                setChosen(new Set(ids));
                changed();
              }}
            />
          ) : null}
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <DateField
            label={t("from")}
            value={from}
            min={today}
            max={lastFrom}
            error={fromWrong ? between(today, lastFrom) : undefined}
            disabled={pending}
            required
            onValueChange={(day) => {
              setFrom(day);
              changed();
            }}
          />
          <DateField
            label={t("to")}
            hint={t("toHint")}
            value={to}
            min={firstTo}
            max={lastTo}
            error={toWrong ? between(firstTo, lastTo) : undefined}
            disabled={pending}
            onValueChange={(day) => {
              setTo(day);
              changed();
            }}
          />
          <SelectField
            label={t("reason")}
            disabled={pending}
            value={reason}
            onChange={(event) => {
              setReason(event.target.value as ClosureReason);
              changed();
            }}
            options={CLOSURE_REASONS.map((r) => ({ value: r, label: t(`reasons.${r}`) }))}
          />
        </div>
        <TextAreaField
          label={t("noticeText")}
          hint={t("noticeTextHint")}
          value={noticeText}
          disabled={pending}
          maxLength={NOTICE_TEXT_MAX}
          rows={4}
          onChange={(event) => {
            setNoticeText(event.target.value);
            changed();
          }}
        />
        {canAddHoliday ? (
          <label className="flex min-h-11 items-start gap-2 py-1.5 text-sm">
            <input
              type="checkbox"
              className="mt-0.5 size-4 shrink-0 accent-primary"
              checked={addHoliday}
              disabled={pending}
              onChange={(event) => setAddHoliday(event.target.checked)}
            />
            <span>
              {t("addHoliday")}
              <span className="block text-ink-muted">{t("addHolidayHint")}</span>
            </span>
          </label>
        ) : null}
        <Button
          variant="secondary"
          disabled={!ready || pending}
          aria-disabled={!ready || pending || undefined}
          onClick={() => void check()}
        >
          {t("check")}
        </Button>
        <ApiErrorAlert error={error} namespace="messaging" />
        {p ? (
          <div className="space-y-3 rounded-md border border-border p-4">
            <p className="font-semibold text-ink">{t("messageLabel")}</p>
            <blockquote className="border-s-4 border-border ps-3 text-ink">
              {p.message_en}
            </blockquote>
            <p className="text-sm text-ink-muted">{t("pageNote")}</p>
            <p className="text-ink">
              {t("recipients", {
                recipients: count(p.recipients),
                guardians: count(p.guardians),
              })}
            </p>
            {Object.keys(p.skipped).length > 0 ? (
              <ul className="space-y-1 text-sm text-ink-muted">
                {Object.entries(p.skipped).map(([code, n]) => (
                  <li key={code}>
                    {tr.has(code as "no_optin") ? tr(code as "no_optin") : tr("other")}:{" "}
                    <span className="num">{count(n)}</span>
                  </li>
                ))}
              </ul>
            ) : null}
            <p className="text-sm text-ink">
              {p.sends_at
                ? t("sendsAt", { when: formatDateTime(p.sends_at) ?? "" })
                : t("sendsNow")}{" "}
              {t("window", { start: hhmm(p.window_start), end: hhmm(p.window_end) })}
            </p>
            <p className="text-sm text-ink-muted">
              {t("cost", { cost: formatInr(p.estimated_cost_inr, locale) ?? "" })}
            </p>
            {p.recent_closures > 0 ? (
              <p className="text-sm text-ink-muted">{t("recent", { count: p.recent_closures })}</p>
            ) : null}
            {p.blocked_reason ? (
              <Alert tone="warning">
                {tr.has(p.blocked_reason as "no_optin")
                  ? tr(p.blocked_reason as "no_optin")
                  : t("blocked")}
              </Alert>
            ) : (
              <Button
                disabled={pending || p.recipients === 0}
                aria-disabled={pending || p.recipients === 0 || undefined}
                onClick={() => void confirm()}
              >
                {t("send", { count: p.recipients })}
              </Button>
            )}
          </div>
        ) : null}
        {sent ? (
          <Alert tone="success" live>
            {t("queued", { count: sent.queued })}{" "}
            {inCalendar?.kind === "added" ? t("calendarAdded", { marks: inCalendar.marks }) : null}
            {inCalendar?.kind === "added" && inCalendar.taken.length > 0
              ? ` ${t("calendarPartly", {
                  count: inCalendar.taken.length,
                  dates: inCalendar.taken.map((day) => formatDate(day) ?? day).join(", "),
                })}`
              : null}
            {inCalendar?.kind === "already" ? t("calendarAlready") : null}
          </Alert>
        ) : null}
        {inCalendar?.kind === "failed" ? (
          <Alert tone="warning" live>
            {t("calendarFailed")}
          </Alert>
        ) : null}
      </div>
    </Card>
  );
}

function ReopeningPanel({ closure, onClose }: { closure: Closure; onClose: () => void }) {
  const t = useTranslations("messaging.closures");
  const tr = useTranslations("messaging.log.reasons");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const locale = useLocale() as Locale;
  const [today] = useState(istToday);
  const [reopensOn, setReopensOn] = useState(() => {
    const next = addDays(closure.closed_to, 1);
    return next < today ? today : next;
  });
  // As the API: after the closure started, within a week from today and of its last day.
  const afterStart = addDays(closure.closed_from, 1);
  const firstReopen = afterStart > today ? afterStart : today;
  const ahead = addDays(today, MAX_DAYS_AHEAD);
  const weekAfter = addDays(closure.closed_to, 1 + MAX_DAYS_AHEAD);
  const lastReopen = weekAfter < ahead ? weekAfter : ahead;
  // No date is possible any more (an old closure): the API says so, not this field.
  const reopenWrong = firstReopen <= lastReopen && outside(reopensOn, firstReopen, lastReopen);
  const between = (min: string, max: string) =>
    t("dateBetween", { min: formatDate(min) ?? min, max: formatDate(max) ?? max });
  const [preview, setPreview] = useState<ClosureReopeningPreview | null>(null);
  const [sent, setSent] = useState<ClosureReopening | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const confirmKey = useMemo(() => (preview ? newIdempotencyKey() : ""), [preview]);
  const count = (n: number | undefined) => formatCount(n ?? 0, locale) ?? "0";

  async function check() {
    setPending(true);
    setError(undefined);
    setSent(null);
    try {
      setPreview(await previewReopening(api, closure.id, reopensOn));
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  async function confirm() {
    if (!preview) return;
    setPending(true);
    setError(undefined);
    try {
      const out = await sendReopening(
        api,
        closure.id,
        { reopens_on: preview.reopens_on, preview_token: preview.preview_token },
        confirmKey,
      );
      setSent(out);
      setPreview(null);
      await queryClient.invalidateQueries({ queryKey: REACH_KEYS.closures });
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  return (
    <Card title={t("reopen.title")} description={t("reopen.description")}>
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-3">
          <DateField
            label={t("reopen.date")}
            value={reopensOn}
            min={firstReopen}
            max={lastReopen}
            error={reopenWrong ? between(firstReopen, lastReopen) : undefined}
            disabled={pending}
            required
            onValueChange={(day) => {
              setReopensOn(day);
              setPreview(null);
            }}
          />
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            disabled={reopensOn === "" || reopenWrong || pending}
            aria-disabled={reopensOn === "" || reopenWrong || pending || undefined}
            onClick={() => void check()}
          >
            {t("reopen.check")}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            {t("reopen.cancel")}
          </Button>
        </div>
        <ApiErrorAlert error={error} namespace="messaging" />
        {preview ? (
          <div className="space-y-3 rounded-md border border-border p-4">
            <p className="font-semibold text-ink">{t("messageLabel")}</p>
            <blockquote className="border-s-4 border-border ps-3 text-ink">
              {preview.message_en}
            </blockquote>
            <p className="text-ink">
              {t("recipients", {
                recipients: count(preview.recipients),
                guardians: count(preview.guardians),
              })}
            </p>
            <p className="text-sm text-ink">
              {preview.sends_at
                ? t("sendsAt", { when: formatDateTime(preview.sends_at) ?? "" })
                : t("sendsNow")}{" "}
              {t("window", {
                start: hhmm(preview.window_start),
                end: hhmm(preview.window_end),
              })}
            </p>
            <p className="text-sm text-ink-muted">
              {t("cost", { cost: formatInr(preview.estimated_cost_inr, locale) ?? "" })}
            </p>
            {preview.blocked_reason ? (
              <Alert tone="warning">
                {tr.has(preview.blocked_reason as "no_optin")
                  ? tr(preview.blocked_reason as "no_optin")
                  : t("blocked")}
              </Alert>
            ) : (
              <Button
                disabled={pending || preview.recipients === 0}
                aria-disabled={pending || preview.recipients === 0 || undefined}
                onClick={() => void confirm()}
              >
                {t("send", { count: preview.recipients })}
              </Button>
            )}
          </div>
        ) : null}
        {sent ? (
          <Alert tone="success" live>
            {t("queued", { count: sent.queued })}
          </Alert>
        ) : null}
      </div>
    </Card>
  );
}

function RecentClosures({ onReopen }: { onReopen?: ((closure: Closure) => void) | undefined }) {
  const t = useTranslations("messaging.closures");
  const tm = useTranslations("messaging");
  const locale = useLocale() as Locale;
  const page = useClosures();
  if (page.status === "error" && (page.reason === "forbidden" || page.reason === "not_found")) {
    return null;
  }
  const count = (n: number | undefined) => formatCount(n ?? 0, locale) ?? "0";
  const rows: Loadable<readonly Closure[]> =
    page.status === "ready" ? { status: "ready", data: page.data.items } : page;
  const columns: ColumnV2<Closure>[] = [
    {
      key: "dates",
      header: t("columns.dates"),
      cell: (row) =>
        row.closed_from === row.closed_to
          ? formatDate(row.closed_from)
          : t("range", {
              from: formatDate(row.closed_from) ?? "",
              to: formatDate(row.closed_to) ?? "",
            }),
    },
    {
      key: "reason",
      header: t("columns.reason"),
      cell: (row) =>
        (CLOSURE_REASONS as readonly string[]).includes(row.reason)
          ? t(`reasons.${row.reason as ClosureReason}`)
          : row.reason,
    },
    {
      key: "audience",
      header: t("columns.audience"),
      cell: (row) =>
        row.whole_school
          ? t("audiences.school")
          : t("sectionCount", { count: row.section_ids.length }),
    },
    ...(["queued", "sent", "delivered", "read", "failed"] as const).map(
      (status): ColumnV2<Closure> => ({
        key: status,
        header: tm(`log.statuses.${status}`),
        numeric: true,
        cell: (row) => <Value>{count(row.counts[status])}</Value>,
      }),
    ),
    {
      key: "sentAt",
      header: t("columns.sentAt"),
      cell: (row) => formatDateTime(row.sent_at),
    },
    {
      key: "reopening",
      header: t("columns.reopening"),
      cell: (row) =>
        row.reopening ? (
          t("reopen.reopensOn", { date: formatDate(row.reopening.reopens_on) ?? "" })
        ) : onReopen ? (
          <Button variant="secondary" size="sm" onClick={() => onReopen(row)}>
            {t("reopen.action")}
          </Button>
        ) : (
          t("reopen.none")
        ),
    },
  ];
  return (
    <Card
      title={t("recentTitle")}
      description={
        page.status === "ready"
          ? t("uses", { count: page.data.uses, days: page.data.uses_window_days })
          : undefined
      }
    >
      <DataTableV2
        id="closures"
        caption={t("recentTitle")}
        columns={columns}
        state={rows}
        rowKey={(row) => row.id}
        stacked
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
    </Card>
  );
}

/** /messages/closures: send an urgent closure message and see the recent ones. */
export function ClosureScreen() {
  const t = useTranslations("messaging.closures");
  const tm = useTranslations("messaging");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  // The list is for the whole school (FR-PHN-008): a class teacher's grant covers their sections
  // only and the API would refuse it.
  const reader = me !== undefined && can(READ) && !reachesSectionsOnly(me.roles);
  const closures = useClosures(reader);
  const sender = can(CLOSURE_SEND);
  const [reopenFor, setReopenFor] = useState<Closure | null>(null);
  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[
          { label: tn("home"), href: "/" },
          { label: tm("logTitle"), href: "/messages" },
          { label: t("title") },
        ]}
      />
      {me !== undefined && !sender && !can(READ) ? (
        <EmptyState icon="lock" title={tm("noAccessTitle")} body={tm("noAccessBody")} />
      ) : isUnavailable(closures) ? (
        <EmptyState icon="search" title={t("unavailableTitle")} body={t("unavailableBody")} />
      ) : (
        <>
          {sender ? <ClosureForm /> : <Alert tone="info">{t("principalOnly")}</Alert>}
          {reader ? <RecentClosures onReopen={sender ? setReopenFor : undefined} /> : null}
          {sender && reopenFor ? (
            <ReopeningPanel
              key={reopenFor.id}
              closure={reopenFor}
              onClose={() => setReopenFor(null)}
            />
          ) : null}
        </>
      )}
    </div>
  );
}
