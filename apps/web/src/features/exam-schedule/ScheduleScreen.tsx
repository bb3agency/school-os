"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState, type FormEvent } from "react";
import { DateField } from "@/components/form/DateField";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { Input } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { Select } from "@/components/ui/Select";
import { useSchoolDays } from "@/features/school-calendar/days";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { Link, useRouter } from "@/i18n/navigation";
import { pollHeaders } from "@/lib/bff/poll";
import { newIdempotencyKey, useApiMutation, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatDate } from "@/lib/format";
import {
  EXAM_KEYS,
  cellKey,
  copyDates,
  dutyChartHref,
  examApi,
  gridCells,
  hallTicketsDownload,
  hallTicketsFile,
  hallTicketsHref,
  makePlan,
  requestHallTicketsPdf,
  saveSchedule,
  type Cell,
  type ExamSchedule,
  type ExamSession,
  type SessionKey,
} from "./data";

const printClass =
  "inline-flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-2 text-sm font-semibold text-ink hover:bg-surface-muted";

function PlanMaker({
  examId,
  session,
  onDone,
}: {
  examId: string;
  session: ExamSession;
  onDone: (planId: string) => void;
}) {
  const t = useTranslations("examSchedule.plan");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const rooms = useQuery({ queryKey: EXAM_KEYS.rooms, queryFn: () => examApi.rooms(api) });
  const [chosen, setChosen] = useState<string[]>([]);
  const make = useApiMutation(
    () => makePlan(api, examId, { sits_on: session.sits_on, session: session.session }, chosen),
    {
      // Duties in rooms the new plan leaves out are removed ("your duties", FR-EXM-036).
      invalidate: [EXAM_KEYS.schedule(examId), EXAM_KEYS.mine],
      onSuccess: (plan) => {
        // A remade plan keeps its id: without this the plan page shows the old seats from the
        // cache, and the next move or lock is refused with the old version.
        queryClient.setQueryData(EXAM_KEYS.plan(plan.id), plan);
        onDone(plan.id);
      },
    },
  );
  const active = (rooms.data?.items ?? []).filter((r) => r.active);
  const seats = active.filter((r) => chosen.includes(r.id)).reduce((n, r) => n + r.capacity, 0);
  return (
    <fieldset className="space-y-2 rounded-md border border-border p-3">
      <legend className="px-1 text-sm font-semibold">{t("roomsLegend")}</legend>
      {active.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("noRooms")}</p>
      ) : (
        <ul className="grid gap-2 sm:grid-cols-2">
          {active.map((r) => (
            <li key={r.id}>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 accent-primary"
                  checked={chosen.includes(r.id)}
                  onChange={(e) =>
                    setChosen((now) =>
                      e.target.checked ? [...now, r.id] : now.filter((x) => x !== r.id),
                    )
                  }
                />
                <span>
                  {r.name} ({t("seatsCount", { count: r.capacity })})
                </span>
              </label>
            </li>
          ))}
        </ul>
      )}
      <p className="text-sm text-ink-muted">{t("orderHint", { seats })}</p>
      <ApiErrorAlert error={make.error} namespace="examSchedule" />
      <Button
        variant="primary"
        size="sm"
        disabled={chosen.length === 0 || make.isPending}
        onClick={() => make.mutate(undefined)}
      >
        {session.plan_id ? t("remake") : t("make")}
      </Button>
    </fieldset>
  );
}

function HallTicketPdf({
  examId,
  sectionId,
  label,
}: {
  examId: string;
  sectionId: string;
  label: string;
}) {
  const t = useTranslations("examSchedule.tickets");
  const api = useBffClient("staff");
  const [fileId, setFileId] = useState<string | null>(null);
  const request = useApiMutation(
    () => requestHallTicketsPdf(api, examId, sectionId, newIdempotencyKey()),
    {
      onSuccess: (out) => setFileId(out.export_id),
    },
  );
  const file = useApiQuery(
    ["staff", "exam-schedule", "ticket-file", fileId],
    // The polls are passive (XB-07): a job that never ends must not keep an idle PC signed in.
    (context) => hallTicketsFile(api, fileId ?? "", pollHeaders(context)),
    {
      enabled: fileId !== null,
      refetchInterval: (data) =>
        data?.status === "queued" || data?.status === "running" ? 3000 : false,
    },
  );
  const download = useApiMutation(() => hallTicketsDownload(api, fileId ?? ""), {
    onSuccess: (out) => {
      window.location.assign(out.url);
    },
  });
  const making =
    request.isPending ||
    (fileId !== null &&
      (file.status === "loading" ||
        (file.status === "ready" &&
          (file.data.status === "queued" || file.data.status === "running"))));
  const status = file.status === "ready" ? file.data.status : undefined;
  // The file was asked for but its state cannot be read: the button comes back with the reason.
  const lost = fileId !== null && file.status === "error";
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      {status === "ready" ? (
        <Button size="sm" variant="secondary" onClick={() => download.mutate(undefined)}>
          {t("download")}
          <span className="sr-only">: {label}</span>
        </Button>
      ) : (
        <Button
          size="sm"
          variant="secondary"
          disabled={making}
          onClick={() => request.mutate(undefined)}
        >
          {making ? t("making") : t("makePdf")}
          <span className="sr-only">: {label}</span>
        </Button>
      )}
      {status === "failed" || lost ? (
        <span className="text-sm text-danger-ink">{t("failed")}</span>
      ) : null}
      <ApiErrorAlert error={request.error ?? download.error} namespace="examSchedule" />
    </span>
  );
}

function papersKey(schedule: ExamSchedule): string {
  return schedule.entries.map((e) => `${e.id}:${e.version}`).join(",");
}

function ScheduleGrid({
  schedule,
  savedWarnings,
  onSaved,
}: {
  schedule: ExamSchedule;
  /** Warnings of the last save here (the grid is remounted by it); null before one. */
  savedWarnings: number | null;
  onSaved: (warnings: number | null) => void;
}) {
  const t = useTranslations("examSchedule.grid");
  const ts = useTranslations("examSchedule.session");
  const tw = useTranslations("examSchedule.warning");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const [cells, setCells] = useState(() => gridCells(schedule));
  const saved = new Map(schedule.entries.map((e) => [cellKey(e.class_id, e.subject_id), e]));
  const save = useApiMutation(
    async () => {
      onSaved(null);
      return saveSchedule(api, schedule.exam_id, schedule.schedule_version, cells.values());
    },
    {
      onSuccess: (out) => {
        onSaved(out.warnings);
        queryClient.setQueryData(EXAM_KEYS.schedule(schedule.exam_id), out);
      },
    },
  );
  const edit = (key: string, change: Partial<Cell>) => {
    onSaved(null);
    setCells((now) => {
      const next = new Map(now);
      const cell = next.get(key);
      if (cell) next.set(key, { ...cell, ...change });
      return next;
    });
  };
  const manage = schedule.can_manage;
  const schoolDays = useSchoolDays();
  const tr = useTranslations("entryRecovery");
  const [copied, setCopied] = useState<{ count: number; from: string } | null>(null);
  const [unreadable, setUnreadable] = useState(false);
  const stored = gridCells(schedule);
  const dirty =
    manage &&
    [...cells].some(([key, cell]) => JSON.stringify(cell) !== JSON.stringify(stored.get(key)));
  useUnsavedChangesWarning(dirty, tr("leaveWarning"));
  const papers = [...cells.values()].filter((cell) => cell.sits_on).length;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // Text that is no date would count as "no paper" and take a saved one away.
    const wrong = [...new FormData(event.currentTarget)].some(
      ([name, value]) =>
        name.startsWith("date:") && value !== "" && !/^\d{4}-\d{2}-\d{2}$/.test(String(value)),
    );
    setUnreadable(wrong);
    if (!wrong && !save.isPending) save.mutate(undefined);
  }
  const sessionOptions = schedule.session_rules.map((r) => ({
    value: r.session,
    label: ts(r.session),
  }));
  return (
    <Card title={t("title")} description={manage ? t("descriptionManage") : t("description")}>
      {schedule.classes.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("noClasses")}</p>
      ) : (
        <form onSubmit={submit} noValidate className="space-y-6">
          {schedule.classes.map((klass) => (
            // From 1024px the table fits, so a date's calendar is not cut off by a scroll box.
            <div key={klass.class_id} className="overflow-x-auto lg:overflow-visible">
              {manage &&
              schedule.classes.length > 1 &&
              copyDates(cells, schedule, klass.class_id).copied > 0 ? (
                <Button
                  variant="ghost"
                  size="sm"
                  className="float-end"
                  onClick={() => {
                    const next = copyDates(cells, schedule, klass.class_id);
                    onSaved(null);
                    setCells(next.cells);
                    setCopied({ count: next.copied, from: klass.class_label });
                  }}
                >
                  <Icon name="copy" className="size-4" />
                  {t("copy")}
                  <span className="sr-only">: {klass.class_label}</span>
                </Button>
              ) : null}
              <table className="w-full min-w-[44rem] text-sm">
                <caption className="pb-2 text-left text-base font-semibold">
                  {klass.class_label}
                </caption>
                <thead>
                  <tr className="text-left text-ink-muted">
                    <th scope="col" className="py-1 pr-3">
                      {t("subject")}
                    </th>
                    <th scope="col" className="py-1 pr-3">
                      {t("date")}
                    </th>
                    <th scope="col" className="py-1 pr-3">
                      {t("session")}
                    </th>
                    <th scope="col" className="py-1 pr-3">
                      {t("startsAt")}
                    </th>
                    <th scope="col" className="py-1 pr-3">
                      {t("endsAt")}
                    </th>
                    <th scope="col" className="py-1">
                      {t("warnings")}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {klass.subjects.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="py-2 text-ink-muted">
                        {t("noSubjects")}
                      </td>
                    </tr>
                  ) : null}
                  {klass.subjects.map((subject) => {
                    const key = cellKey(klass.class_id, subject.id);
                    const cell = cells.get(key);
                    if (!cell) return null;
                    const label = `${klass.class_label} ${subject.name}`;
                    const warnings = saved.get(key)?.warnings ?? [];
                    return (
                      <tr key={key} className="border-t border-border align-top">
                        <th scope="row" className="py-2 pr-3 text-left font-semibold">
                          {subject.name}
                          {subject.retired ? (
                            <span className="mt-1 block space-y-1 font-normal">
                              <Pill variant="tag">{t("retired")}</Pill>
                              {manage ? (
                                <span className="block text-xs text-ink-muted">
                                  {t("retiredHint")}
                                </span>
                              ) : null}
                            </span>
                          ) : null}
                        </th>
                        <td className="py-2 pr-3">
                          <DateField
                            label={t("dateOf", { paper: label })}
                            className="w-40 [&_label]:sr-only"
                            name={`date:${key}`}
                            value={cell.sits_on}
                            disabled={!manage}
                            onValueChange={(day) => edit(key, { sits_on: day })}
                            {...schoolDays}
                          />
                        </td>
                        <td className="py-2 pr-3">
                          <Select
                            aria-label={t("sessionOf", { paper: label })}
                            value={cell.session}
                            disabled={!manage}
                            options={sessionOptions}
                            onChange={(e) => edit(key, { session: e.target.value as SessionKey })}
                          />
                        </td>
                        <td className="py-2 pr-3">
                          <Input
                            type="time"
                            aria-label={t("startsOf", { paper: label })}
                            value={cell.starts_at}
                            disabled={!manage}
                            onChange={(e) => edit(key, { starts_at: e.target.value })}
                          />
                        </td>
                        <td className="py-2 pr-3">
                          <Input
                            type="time"
                            aria-label={t("endsOf", { paper: label })}
                            value={cell.ends_at}
                            disabled={!manage}
                            onChange={(e) => edit(key, { ends_at: e.target.value })}
                          />
                        </td>
                        <td className="py-2">
                          <ul className="space-y-1">
                            {warnings.map((w) => (
                              <li key={w.code}>
                                <Pill variant={w.code === "clash" ? "negative" : "review"}>
                                  {tw(w.code)}
                                </Pill>
                                {w.code === "holiday" ? (
                                  <span className="ml-1 text-xs text-ink-muted">{w.detail}</span>
                                ) : null}
                              </li>
                            ))}
                          </ul>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ))}
          {manage ? (
            <>
              {copied ? (
                <p role="status" className="text-sm text-ink">
                  {t("copied", copied)}
                </p>
              ) : null}
              {unreadable ? (
                <Alert tone="danger" live>
                  {t("unreadable")}
                </Alert>
              ) : null}
              <ApiErrorAlert error={save.error} namespace="examSchedule" />
              {savedWarnings !== null ? (
                <p role="status" className="text-sm text-ink-muted">
                  {t("saved", { warnings: savedWarnings })}
                </p>
              ) : null}
              <SaveBar
                dirty={dirty}
                summary={
                  <span className="num font-semibold text-ink">
                    {t("papers", { count: papers })}
                  </span>
                }
              >
                <Button type="submit" disabled={save.isPending} loading={save.isPending}>
                  {t("save")}
                </Button>
              </SaveBar>
            </>
          ) : null}
        </form>
      )}
    </Card>
  );
}

/**
 * One exam's date sheet (class x subject: date, session, times, with clash and holiday
 * warnings), its sessions and seating plans, and the hall tickets per section (FR-EXM-002..
 * FR-EXM-031). Hall tickets never check fees (D16).
 */
export function ScheduleScreen({ examId }: { examId: string }) {
  const t = useTranslations("examSchedule");
  const ts = useTranslations("examSchedule.session");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const router = useRouter();
  const [planning, setPlanning] = useState<string | null>(null);
  const [savedWarnings, setSavedWarnings] = useState<number | null>(null);
  const schedule = useQuery({
    queryKey: EXAM_KEYS.schedule(examId),
    queryFn: () => examApi.schedule(api, examId),
    retry: false,
  });
  const data = schedule.data;
  const header = (
    <PageHeader
      title={data ? t("scheduleTitle", { exam: data.exam_name }) : t("title")}
      description={t("scheduleDescription")}
      breadcrumb={[
        { label: t("crumbHome"), href: "/" },
        { label: t("title"), href: "/exam-schedule" },
        { label: data?.exam_name ?? t("title") },
      ]}
      actions={
        data?.can_manage ? (
          <a
            href={dutyChartHref(examId)}
            target="_blank"
            rel="noopener noreferrer"
            className={printClass}
          >
            <Icon name="printer" className="size-4" />
            {t("printDutyChart")}
          </a>
        ) : undefined
      }
    />
  );
  if (schedule.isError) {
    return (
      <div className="space-y-5">
        {header}
        <ApiErrorAlert error={schedule.error} namespace="examSchedule" />
      </div>
    );
  }
  if (!data) {
    return (
      <div className="space-y-5">
        {header}
        <LoadingState label={tc("loading")} />
      </div>
    );
  }
  return (
    <div className="space-y-5">
      {header}
      {/* The date sheet of ten classes is long; what comes after it is one press away. */}
      <nav aria-label={t("onThisPage")} className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
        {(
          [
            ["date-sheet", t("grid.title")],
            ["sessions", t("sessionsTitle")],
            ["hall-tickets", t("tickets.title")],
          ] as const
        ).map(([id, label]) => (
          <a
            key={id}
            href={`#${id}`}
            className="inline-flex min-h-6 items-center font-semibold text-primary underline-offset-4 hover:underline pointer-coarse:min-h-11"
          >
            {label}
          </a>
        ))}
      </nav>
      {/* A saved schedule remounts the grid with the saved papers and their versions. */}
      <div id="date-sheet">
        <ScheduleGrid
          key={papersKey(data)}
          schedule={data}
          savedWarnings={savedWarnings}
          onSaved={setSavedWarnings}
        />
      </div>
      <div id="sessions">
        <Card title={t("sessionsTitle")} description={t("sessionsDescription")}>
          {data.sessions.length === 0 ? (
            <p className="text-sm text-ink-muted">{t("sessionsEmpty")}</p>
          ) : (
            <ul className="space-y-3">
              {data.sessions.map((s) => {
                const key = `${s.sits_on}:${s.session}`;
                return (
                  <li
                    key={key}
                    className="space-y-2 border-t border-border pt-3 first:border-0 first:pt-0"
                  >
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="font-semibold">
                        <span className="num">{formatDate(s.sits_on)}</span> {ts(s.session)}
                      </span>
                      <span className="text-sm text-ink-muted">
                        {t("sessionClasses", { count: s.classes })}
                      </span>
                      {s.plan_status ? (
                        <Pill variant={s.plan_status === "locked" ? "progress" : "tag"}>
                          {t(`planStatus.${s.plan_status}`)}
                        </Pill>
                      ) : null}
                      {s.plan_id && data.can_manage ? (
                        <Link
                          href={`/exam-schedule/plans/${s.plan_id}`}
                          className="text-sm font-semibold text-primary underline-offset-4 hover:underline"
                        >
                          {t("openPlan", { seated: s.seated })}
                        </Link>
                      ) : null}
                      {data.can_manage && s.plan_status !== "locked" ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          aria-expanded={planning === key}
                          onClick={() => setPlanning(planning === key ? null : key)}
                        >
                          {s.plan_id ? t("plan.remake") : t("plan.make")}
                        </Button>
                      ) : null}
                    </div>
                    {planning === key ? (
                      <PlanMaker
                        examId={examId}
                        session={s}
                        onDone={(id) => router.push(`/exam-schedule/plans/${id}`)}
                      />
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
      </div>
      <div id="hall-tickets">
        <Card title={t("tickets.title")} description={t("tickets.description")}>
          <p className="mb-4 text-sm text-ink-muted">
            <strong className="font-semibold text-ink">{t("feesTitle")}</strong>. {t("feesBody")}
          </p>
          <ul className="grid gap-x-8 gap-y-2 xl:grid-cols-2">
            {data.classes.flatMap((c) => c.sections).length === 0 ? (
              <li className="text-sm text-ink-muted">{t("tickets.noSections")}</li>
            ) : null}
            {data.classes.flatMap((c) =>
              c.sections.map((section) => (
                <li key={section.id} className="flex flex-wrap items-center gap-3">
                  <span className="min-w-32 font-semibold">{section.label}</span>
                  <a
                    href={hallTicketsHref(examId, section.id)}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={printClass}
                  >
                    <Icon name="printer" className="size-4" />
                    {t("tickets.print")}
                    <span className="sr-only">: {section.label}</span>
                  </a>
                  {/* Keyed by the papers: a PDF made before a date changed is not offered. */}
                  <HallTicketPdf
                    key={papersKey(data)}
                    examId={examId}
                    sectionId={section.id}
                    label={section.label}
                  />
                </li>
              )),
            )}
          </ul>
        </Card>
      </div>
    </div>
  );
}
