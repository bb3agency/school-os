"use client";

import type { components } from "@schoolos/api-client";
import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { SCHOOL_ACTIONS } from "@/components/shell/school-actions";
import { ButtonLink } from "@/components/ui/Button";
import { Card, cardClasses } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Icon, type IconName } from "@/components/ui/Icon";
import { IconTile, type IconTileTone } from "@/components/ui/IconTile";
import { Illustration } from "@/components/ui/Illustration";
import { LinkPending } from "@/components/ui/LinkPending";
import { LoadFade } from "@/components/ui/LoadFade";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { ProgressRing } from "@/components/ui/ProgressRing";
import { KpiCard } from "@/components/ui/StatCard";
import { Timeline, type TimelineItem } from "@/components/ui/Timeline";
import {
  COMPLIANCE_KEYS,
  fetchSummary as fetchComplianceSummary,
  type ComplianceSummary,
} from "@/features/compliance/data";
import { KEYS as FEE_KEYS, isFeesOff } from "@/features/fees/data";
import {
  GOLIVE_FRESH,
  GOLIVE_KEYS,
  GOLIVE_READ,
  fetchGoLive,
  isStepKey,
  nextStep,
  progressOf,
  type GoLive,
} from "@/features/golive/data";
import { IMPORTS_LIST_KEY, ImportStatusBadge, SourceName } from "@/features/imports/ImportsScreen";
import { dueState, TASKS_KEY, todayIst, type Task } from "@/features/circulars/due";
import { readinessApi } from "@/features/privacy/readiness-api";
import { READINESS_KEYS } from "@/features/readiness/data";
import { DQ_KEYS } from "@/features/findings/data";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { YearTurnNote } from "@/features/academic-structure/YearTurnNote";
import { ApiError, toLoadable, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffMeQuery } from "@/lib/bff/staff-me";
import { cn } from "@/lib/cn";
import { TodayCard, type Today } from "./TodayCard";
import { formatCount, formatDate, formatDateTime, formatInr, todayInWords } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";

type Schemas = components["schemas"];
type DqSummary = Schemas["SummaryOut"];
type ImportSummary = Schemas["ImportSummary"];

/** Permissions of the screens the home links to (authz/permissions.yaml; UX only). */
export const HOME_PERM = {
  findings: "dq.findings.read",
  changes: ["student.identity_change.request", "student.identity_change.approve"],
  imports: "import.run",
  ask: "kb.ask",
  addStudent: "student.create",
  attendance: "attendance.record",
  // A subject teacher enters the marks of their own subjects (ADR-0060).
  marks: ["marks.record", "marks.subject.record"],
  feeCollect: "fee.collect",
  feeRead: "finance.read",
  feeApprove: ["fee.concession.approve", "fee.receipt.cancel", "fee.refund.approve"],
  compliance: "compliance.read",
  goLive: GOLIVE_READ,
  // FR-FIT-124: the Today card (owner and principal).
  today: "brief.read",
  tasks: "task.read",
} as const;

/** Own tasks named on the home; the rest is on the Tasks page. */
const TASKS_SHOWN = 3;

/** Pending change requests are counted from one page; more than this reads "200+". */
const PENDING_PAGE = 200;
const RECENT_IMPORTS = 3;

type StepId = "import" | "checks";

/** KPI counts that a "Work waiting" row also gives in words. */
const REPEATED_BELOW = new Set(["blockers", "pending", "feeApprovals"]);

/**
 * Which "Today" the person gets (research report §2, §7.4). One page; the role only orders
 * the sections and picks the one primary action. Every section is still shown only with the
 * permission of the screen behind it.
 */
export type HomeRole = "office" | "accountant" | "teacher" | "principal";

/** System role keys (authz/roles.yaml) → the home variant; custom roles get the office home. */
export function homeRoleOf(roles: readonly string[] | null | undefined): HomeRole {
  const has = (...keys: string[]) => keys.some((key) => roles?.includes(key));
  if (has("principal", "owner")) return "principal";
  if (has("office_admin", "office_staff", "exam_coordinator")) return "office";
  if (has("accountant")) return "accountant";
  if (has("class_teacher", "teacher")) return "teacher";
  return "office";
}

export interface PendingCount {
  count: number;
  /** The API has more pending requests than one page holds. */
  more: boolean;
}

/** Today's money at the counter (GET /fees/status, then GET /fees/reports/daily). */
export interface FeesToday {
  date: string;
  receiptsTotal: string;
  netTotal: string;
  cashToHandOver: string;
  receiptCount: number;
  closed: boolean;
}

/** Portal readiness of the first readiness profile (GET /dq/profiles, /dq/readiness/{key}). */
export interface ReadinessToday {
  profileKey: string;
  label: string;
  ready: number;
  students: number;
}

export interface HomeData {
  /** Display name from GET /me, when it has loaded. */
  name: string | null;
  permissions: readonly string[] | null;
  /** Role keys from GET /me (orders the sections; never grants anything). */
  roles?: readonly string[] | null;
  /** GET /dq/summary (unresolved findings), only with dq.findings.read. */
  checks: Loadable<DqSummary> | null;
  /** GET /change-requests?status=pending, only with a change-request permission. */
  pending: Loadable<PendingCount> | null;
  /** GET /imports (newest first), only with import.run. */
  imports: Loadable<readonly ImportSummary[]> | null;
  /** Today's fee totals, only with finance.read while fees are on for the school. */
  fees?: Loadable<FeesToday> | null;
  /** Fee requests this person can decide, only for fee approvers while fees are on. */
  feeApprovals?: Loadable<number> | null;
  /** Readiness for the first portal profile, only for principals with dq.findings.read. */
  readiness?: Loadable<ReadinessToday | null> | null;
  /** FC-03: DPDP readiness items done (GET /privacy/readiness), principals with privacy.read. */
  dpdp?: Loadable<DpdpToday> | null;
  /** FC-01/FC-07: certificate counts (GET /compliance/summary), office and principal homes. */
  compliance?: Loadable<ComplianceSummary> | null;
  /** FR-FIT-124: the school today (GET /brief/today), owner and principal homes. */
  today?: Loadable<Today> | null;
  /** FR-FIT-130: the person's own open tasks, soonest due first (GET /tasks), other homes. */
  tasks?: Loadable<readonly Task[]> | null;
  /** FA-11: the go-live checklist (GET /go-live), office and principal homes with its permission. */
  goLive?: Loadable<GoLive> | null;
}

/** FC-03: DPDP readiness checklist items done of those that apply (not legal advice). */
export interface DpdpToday {
  done: number;
  applicable: number;
}

/** Pages the header's one primary action already opens, so the shortcuts never repeat them. */
const PRIMARY_HREFS: Record<HomeRole, readonly string[]> = {
  office: ["/students/new"],
  accountant: ["/fees/collect"],
  principal: ["/change-requests"],
  teacher: [],
};

/** Morning, afternoon or evening in India, whatever the PC's own time zone says. */
function partOfDay(now = new Date()): "morning" | "afternoon" | "evening" {
  const hour = Number(
    new Intl.DateTimeFormat("en-GB", {
      hour: "2-digit",
      hourCycle: "h23",
      timeZone: "Asia/Kolkata",
    }).format(now),
  );
  return hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening";
}

/** A number the API returned, or null ("—") while loading or when it failed. */
function numberOf(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function WorkCard({
  title,
  icon,
  tone = "neutral",
  loading,
  children,
  action,
}: {
  title: string;
  icon: IconName;
  /** How it stands: waiting (`warning`, `danger`, `accent`) or all clear (`success`). */
  tone?: IconTileTone;
  /** The row's numbers are still loading (the text fades in when they arrive). */
  loading: boolean;
  children: ReactNode;
  action: ReactNode;
}) {
  // One row of "Waiting for you" (report §7.4): icon, what it is, the numbers, one action.
  return (
    <li className="flex flex-wrap items-start gap-x-4 gap-y-3 px-4 py-4 sm:px-5">
      <IconTile icon={icon} tone={tone} />
      <div className="min-w-0 flex-[1_1_14rem] space-y-1.5 text-sm text-ink-muted">
        <h3 className="text-base font-semibold text-ink">{title}</h3>
        <LoadFade loading={loading} className="space-y-1.5">
          {children}
        </LoadFade>
      </div>
      <div className="shrink-0 max-sm:w-full max-sm:ps-14" data-print="hide">
        {action}
      </div>
    </li>
  );
}

/** A large tap target for a teacher's daily job (attendance, marks): icon, title, one line. */
function TaskLink({
  href,
  icon,
  title,
  body,
  primary = false,
}: {
  href: string;
  icon: IconName;
  title: string;
  body: string;
  primary?: boolean;
}) {
  return (
    <li className="min-w-0">
      <Link
        href={href}
        className={cn(
          "pressable relative flex h-full min-h-20 items-center gap-4 overflow-hidden rounded-xl border px-4 py-4 shadow-card sm:px-5",
          primary
            ? "border-action bg-action text-on-action hover:bg-action-hover"
            : "border-border bg-surface text-ink hover:bg-surface-hover",
        )}
      >
        <LinkPending className="absolute inset-x-0 bottom-0 h-0.5 bg-current" />
        <IconTile icon={icon} tone={primary ? "inverse" : "accent"} />
        <span className="min-w-0 flex-1">
          <span className="block text-base font-semibold">{title}</span>
          <span className={cn("block text-sm", primary ? "opacity-85" : "text-ink-muted")}>
            {body}
          </span>
        </span>
        <Icon name="arrowRight" className="size-5 shrink-0" />
      </Link>
    </li>
  );
}

/**
 * School home, "Today" (report §2, §7.4; FR-UI-050): a greeting that says how much is waiting, with
 * the role's one primary action, at most four KPI cards (each opens the list behind it), then "Work
 * waiting" beside the go-live progress and the person's own shortcuts, built only
 * from numbers existing endpoints return (dq summary, pending change requests, recent imports,
 * today's fee totals, fee approvals, portal readiness), each shown only to people who can open
 * that screen. The role (office clerk, accountant, teacher, principal) orders the sections and
 * picks the primary action; it never shows more. A school without imports gets the
 * getting-started steps. Nothing is estimated: a number that did not load shows "—".
 */
export function HomeView({ data }: { data: HomeData }) {
  const t = useTranslations("school.home");
  const tc = useTranslations("common");
  const tp = useTranslations("ui.palette");
  const locale = useLocale() as Locale;
  const role = homeRoleOf(data.roles);
  const count = (value: number | null) => (value === null ? null : formatCount(value, locale));
  const can = (permission: string | readonly string[]) => {
    if (!data.permissions) return false;
    const wanted = typeof permission === "string" ? [permission] : permission;
    return wanted.some((item) => data.permissions?.includes(item));
  };

  const summary = data.checks?.status === "ready" ? data.checks.data : null;
  const blockers = numberOf(summary?.blockers);
  const warnings = numberOf(summary?.warnings);
  const affected = numberOf(summary?.students_with_blockers);
  const pending = data.pending?.status === "ready" ? data.pending.data : null;
  const pendingText = pending
    ? `${count(pending.count) ?? pending.count}${pending.more ? "+" : ""}`
    : null;
  const imports = data.imports?.status === "ready" ? data.imports.data : null;
  const lastRun = summary?.last_run?.finished_at ?? null;
  const fees = data.fees?.status === "ready" ? data.fees.data : null;
  const feeApprovals = data.feeApprovals?.status === "ready" ? data.feeApprovals.data : null;
  const readiness = data.readiness?.status === "ready" ? data.readiness.data : null;
  const certificates = data.compliance?.status === "ready" ? data.compliance.data : null;
  const readinessPercent =
    readiness && readiness.students > 0
      ? // Multiply first: (23 / 40) * 100 is 57.49999… in floating point and rounded to 57.
        Math.round((readiness.ready * 100) / readiness.students)
      : null;

  // ---- KPI cards (at most four, in the role's order) ----
  // The whole card opens the list behind its number; the corner of a count says how it
  // stands. The colour never says more than the number: zero is all clear, a number is work,
  // unknown is neutral. Amounts have no state, so no tile.
  const corner = (icon: IconName, tone: IconTileTone) => ({
    className: "card-link max-sm:basis-2/5",
    aside: <IconTile icon={icon} tone={tone} size="sm" className="-my-1.5 -me-1 max-sm:hidden" />,
  });
  const tally = (value: number | null, waiting: IconTileTone): IconTileTone =>
    value === null ? "neutral" : value === 0 ? "success" : waiting;
  const kpi: Record<string, ReactNode> = {};
  if (data.checks) {
    kpi.blockers = (
      <KpiCard
        key="blockers"
        {...corner("shieldCheck", tally(blockers, "danger"))}
        href="/findings"
        label={t("kpi.blockers")}
        value={count(blockers)}
        unavailableLabel={tc("notAvailable")}
        comparison={t("kpi.blockersNote")}
      />
    );
    kpi.warnings = (
      <KpiCard
        key="warnings"
        {...corner("alert", tally(warnings, "warning"))}
        href="/findings"
        label={t("kpi.warnings")}
        value={count(warnings)}
        unavailableLabel={tc("notAvailable")}
        comparison={t("kpi.warningsNote")}
      />
    );
    kpi.affected = (
      <KpiCard
        key="affected"
        {...corner("users", tally(affected, "danger"))}
        href="/findings"
        label={t("kpi.studentsAffected")}
        value={count(affected)}
        unavailableLabel={tc("notAvailable")}
        comparison={t("kpi.studentsAffectedNote")}
      />
    );
  }
  if (data.pending) {
    kpi.pending = (
      <KpiCard
        key="pending"
        {...corner("clipboard", tally(pending?.count ?? null, "accent"))}
        href="/change-requests"
        label={t("changesWaiting")}
        value={pendingText}
        unavailableLabel={tc("notAvailable")}
        comparison={t("kpi.pendingNote")}
      />
    );
  }
  if (data.fees) {
    kpi.feesNet = (
      <KpiCard
        key="feesNet"
        className="card-link max-sm:basis-full"
        href="/fees/daily"
        label={t("kpi.feesToday")}
        value={fees ? formatInr(fees.netTotal, locale) : null}
        unavailableLabel={tc("notAvailable")}
        comparison={
          fees ? t("kpi.feesTodayNote", { count: fees.receiptCount }) : t("kpi.feesTodayEmpty")
        }
      />
    );
    kpi.feesCash = (
      <KpiCard
        key="feesCash"
        className="card-link max-sm:basis-full"
        href="/fees/daily"
        label={t("kpi.cashToHandOver")}
        value={fees ? formatInr(fees.cashToHandOver, locale) : null}
        unavailableLabel={tc("notAvailable")}
        comparison={t("kpi.cashToHandOverNote")}
      />
    );
  }
  if (data.feeApprovals) {
    kpi.feeApprovals = (
      <KpiCard
        key="feeApprovals"
        {...corner("clipboard", tally(feeApprovals, "accent"))}
        href="/fees/approvals"
        label={t("kpi.feeApprovals")}
        value={count(feeApprovals)}
        unavailableLabel={tc("notAvailable")}
        comparison={t("kpi.feeApprovalsNote")}
      />
    );
  }
  if (data.readiness && data.readiness.status !== "ready") {
    kpi.readiness = (
      <KpiCard
        key="readiness"
        className="card-link"
        href="/findings/readiness"
        label={t("kpi.readiness")}
        value={null}
        unavailableLabel={tc("notAvailable")}
      />
    );
  } else if (readiness) {
    kpi.readiness = (
      <KpiCard
        key="readiness"
        className="card-link"
        href={`/findings/readiness?profile=${readiness.profileKey}`}
        {...(readinessPercent === null
          ? {}
          : {
              aside: (
                <ProgressRing
                  value={readinessPercent}
                  label={t("kpi.readiness")}
                  size="sm"
                  showValue={false}
                  className="-my-2.5"
                />
              ),
            })}
        label={t("kpi.readiness")}
        value={readinessPercent === null ? null : `${count(readinessPercent)}%`}
        unavailableLabel={tc("notAvailable")}
        comparison={t("kpi.readinessNote", {
          profile: readiness.label,
          ready: count(readiness.ready) ?? "—",
          students: count(readiness.students) ?? "—",
        })}
      />
    );
  }
  if (data.dpdp) {
    const dpdp = data.dpdp.status === "ready" ? data.dpdp.data : null;
    kpi.dpdp = (
      <KpiCard
        key="dpdp"
        className="card-link"
        href="/privacy/readiness"
        label={t("kpi.dpdp")}
        value={dpdp ? t("kpi.dpdpValue", { done: dpdp.done, applicable: dpdp.applicable }) : null}
        unavailableLabel={tc("notAvailable")}
        comparison={t("kpi.dpdpNote")}
      />
    );
  }
  const KPI_ORDER: Record<HomeRole, readonly string[]> = {
    office: ["blockers", "warnings", "affected", "pending"],
    // With the Today card above them, the cards keep to what it does not say.
    principal: data.today
      ? ["readiness", "blockers", "dpdp", "warnings"]
      : ["readiness", "dpdp", "blockers", "pending", "feesNet", "feeApprovals", "warnings"],
    accountant: ["feesNet", "feesCash", "feeApprovals", "pending", "blockers"],
    teacher: ["blockers", "pending"],
  };
  const kpis = KPI_ORDER[role]
    .map((key) => kpi[key])
    .filter((card): card is NonNullable<ReactNode> => card !== undefined)
    .slice(0, 4);
  // One lonely count would only repeat the row under "Work waiting" that says the same.
  const onlyRepeats =
    kpis.length === 1 && KPI_ORDER[role].some((key) => kpi[key] && REPEATED_BELOW.has(key));

  // ---- Waiting for you ----
  const work: Record<string, ReactNode> = {};
  if (data.checks) {
    work.checks = (
      <WorkCard
        key="checks"
        title={t("checksToReview")}
        icon="shieldCheck"
        tone={summary === null ? "neutral" : blockers ? "danger" : warnings ? "warning" : "success"}
        loading={data.checks.status === "loading"}
        action={
          <ButtonLink href="/findings" size="sm" variant="secondary">
            {t("work.checksAction")}
            <Icon name="arrowRight" className="size-4" />
          </ButtonLink>
        }
      >
        {data.checks.status === "loading" ? (
          <LoadingState label={tc("loading")} variant="text" rows={2} />
        ) : null}
        {data.checks.status === "error" || data.checks.status === "unavailable" ? (
          <p>{t("work.loadError")}</p>
        ) : null}
        {summary ? (
          blockers === 0 && warnings === 0 ? (
            <p>{t("work.checksNone")}</p>
          ) : (
            <p>
              {t("work.checksBody", {
                blockers: count(blockers) ?? "—",
                warnings: count(warnings) ?? "—",
              })}
            </p>
          )
        ) : null}
        {summary ? (
          <p className="text-ink-subtle">
            {lastRun ? (
              <>
                {t("work.lastRunLabel")}{" "}
                <span className="num">{formatDateTime(lastRun) ?? ""}</span>
              </>
            ) : (
              t("work.neverRun")
            )}
          </p>
        ) : null}
      </WorkCard>
    );
  }
  if (data.pending) {
    work.changes = (
      <WorkCard
        key="changes"
        title={t("changesWaiting")}
        icon="clipboard"
        tone={tally(pending?.count ?? null, "accent")}
        loading={data.pending.status === "loading"}
        action={
          <ButtonLink href="/change-requests" size="sm" variant="secondary">
            {t("work.changesAction")}
            <Icon name="arrowRight" className="size-4" />
          </ButtonLink>
        }
      >
        {data.pending.status === "loading" ? (
          <LoadingState label={tc("loading")} variant="text" rows={2} />
        ) : null}
        {data.pending.status === "error" || data.pending.status === "unavailable" ? (
          <p>{t("work.loadError")}</p>
        ) : null}
        {pending ? (
          <p>
            {pending.count === 0
              ? t("work.changesNone")
              : t("work.changesBody", { count: pending.count, shown: pendingText ?? "" })}
          </p>
        ) : null}
        {pending ? <p className="text-ink-subtle">{t("work.changesNote")}</p> : null}
      </WorkCard>
    );
  }
  if (data.feeApprovals) {
    work.feeApprovals = (
      <WorkCard
        key="feeApprovals"
        title={t("work.feeApprovalsTitle")}
        icon="receipt"
        tone={tally(feeApprovals, "accent")}
        loading={data.feeApprovals.status === "loading"}
        action={
          <ButtonLink href="/fees/approvals" size="sm" variant="secondary">
            {t("work.feeApprovalsAction")}
            <Icon name="arrowRight" className="size-4" />
          </ButtonLink>
        }
      >
        {data.feeApprovals.status === "error" || data.feeApprovals.status === "unavailable" ? (
          <p>{t("work.loadError")}</p>
        ) : null}
        {feeApprovals !== null ? (
          <p>
            {feeApprovals === 0
              ? t("work.feeApprovalsNone")
              : t("work.feeApprovalsBody", { count: feeApprovals })}
          </p>
        ) : null}
      </WorkCard>
    );
  }
  if (data.fees) {
    work.dayClose = (
      <WorkCard
        key="dayClose"
        title={t("work.dayCloseTitle")}
        icon="calendar"
        tone={fees === null ? "neutral" : fees.closed ? "success" : "accent"}
        loading={data.fees.status === "loading"}
        action={
          <ButtonLink href="/fees/daily" size="sm" variant="secondary">
            {t("work.dayCloseAction")}
            <Icon name="arrowRight" className="size-4" />
          </ButtonLink>
        }
      >
        {data.fees.status === "error" || data.fees.status === "unavailable" ? (
          <p>{t("work.loadError")}</p>
        ) : null}
        {fees ? <p>{fees.closed ? t("work.dayClosed") : t("work.dayOpen")}</p> : null}
        {fees ? (
          <p className="text-ink-subtle">
            {t("work.receiptsTotalLabel")}{" "}
            <span className="num">{formatInr(fees.receiptsTotal, locale) ?? "—"}</span>
          </p>
        ) : null}
      </WorkCard>
    );
  }
  if (data.imports) {
    work.imports = (
      <WorkCard
        key="imports"
        title={t("recentImports")}
        icon="upload"
        loading={data.imports.status === "loading"}
        action={
          <ButtonLink href="/imports" size="sm" variant="secondary">
            {t("work.importsAction")}
            <Icon name="arrowRight" className="size-4" />
          </ButtonLink>
        }
      >
        {data.imports.status === "loading" ? (
          <LoadingState label={tc("loading")} variant="text" rows={2} />
        ) : null}
        {data.imports.status === "error" || data.imports.status === "unavailable" ? (
          <p>{t("work.loadError")}</p>
        ) : null}
        {imports && imports.length === 0 ? <p>{t("work.importsNone")}</p> : null}
        {imports && imports.length > 0 ? (
          <ul className="divide-y divide-border" aria-label={t("recentImports")}>
            {imports.slice(0, RECENT_IMPORTS).map((item) => (
              <li key={item.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                <Link
                  href={`/imports/${item.id}`}
                  className="font-semibold text-primary underline-offset-4 hover:underline"
                >
                  <SourceName source={item.source} />
                </Link>
                <ImportStatusBadge status={item.status} />
                <span className="num w-full text-xs text-ink-subtle">
                  {formatDateTime(item.created_at)}
                  {" · "}
                  {t("work.rows", { count: item.row_count })}
                </span>
              </li>
            ))}
          </ul>
        ) : null}
      </WorkCard>
    );
  }
  if (data.compliance) {
    // FC-01/FC-07: the school's own certificates, counts only (no names, no dates).
    work.compliance = (
      <WorkCard
        key="compliance"
        title={t("work.complianceTitle")}
        icon="building"
        tone={
          certificates === null
            ? "neutral"
            : certificates.expired > 0
              ? "danger"
              : certificates.expiring + certificates.missing > 0
                ? "warning"
                : "success"
        }
        loading={data.compliance.status === "loading"}
        action={
          <ButtonLink href="/compliance" size="sm" variant="secondary">
            {t("work.complianceAction")}
            <Icon name="arrowRight" className="size-4" />
          </ButtonLink>
        }
      >
        {data.compliance.status === "error" || data.compliance.status === "unavailable" ? (
          <p>{t("work.loadError")}</p>
        ) : null}
        {certificates ? (
          certificates.expired + certificates.expiring + certificates.missing === 0 ? (
            <p>{t("work.complianceNone")}</p>
          ) : (
            <p>
              {t("work.complianceBody", {
                expired: certificates.expired,
                expiring: certificates.expiring,
                missing: certificates.missing,
              })}
            </p>
          )
        ) : null}
        {certificates && (certificates.wellbeing_open ?? 0) > 0 ? (
          <p>{t("work.wellbeingOpen", { count: certificates.wellbeing_open ?? 0 })}</p>
        ) : null}
      </WorkCard>
    );
  }
  const ownTasks = data.tasks?.status === "ready" ? data.tasks.data : null;
  const day = todayIst();
  const lateTasks = ownTasks?.filter((task) => dueState(task, day) === "overdue").length ?? 0;
  // A person's own tasks stand above the counts: they are what somebody asked of them.
  let tasksRow: ReactNode = null;
  if (ownTasks && ownTasks.length > 0) {
    tasksRow = (
      <WorkCard
        key="tasks"
        title={t("work.tasksTitle")}
        icon="calendar"
        tone={lateTasks > 0 ? "danger" : "accent"}
        loading={false}
        action={
          <ButtonLink href="/tasks" size="sm" variant="secondary">
            {t("work.tasksAction")}
            <Icon name="arrowRight" className="size-4" />
          </ButtonLink>
        }
      >
        <ul className="divide-y divide-border" aria-label={t("work.tasksTitle")}>
          {ownTasks.slice(0, TASKS_SHOWN).map((task) => (
            <li key={task.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 py-1.5">
              <span className="min-w-0 break-words text-ink">{task.title}</span>
              <span
                className={cn(
                  "num text-xs",
                  dueState(task, day) === "overdue" ? "font-semibold text-danger" : "",
                )}
              >
                {t(dueState(task, day) === "overdue" ? "work.taskLate" : "work.taskDue", {
                  date: formatDate(task.due_on) ?? "",
                })}
              </span>
            </li>
          ))}
        </ul>
      </WorkCard>
    );
  }
  const WORK_ORDER: Record<HomeRole, readonly string[]> = {
    office: ["checks", "changes", "compliance", "imports", "feeApprovals", "dayClose"],
    principal: ["changes", "feeApprovals", "compliance", "checks", "dayClose", "imports"],
    accountant: ["dayClose", "feeApprovals", "changes", "checks", "imports"],
    teacher: ["changes", "checks", "imports"],
  };
  const workItems = WORK_ORDER[role]
    .map((key) => work[key])
    .filter((item): item is NonNullable<ReactNode> => item !== undefined);

  // ---- Teacher: the day's two jobs as large tap targets (report §2 teacher row) ----
  const tasks: ReactNode[] = [];
  if (role === "teacher") {
    if (can(HOME_PERM.attendance)) {
      tasks.push(
        <TaskLink
          key="attendance"
          href="/attendance"
          icon="check"
          title={t("teacher.attendanceTitle")}
          body={t("teacher.attendanceBody")}
          primary
        />,
      );
    }
    if (can(HOME_PERM.marks)) {
      tasks.push(
        <TaskLink
          key="marks"
          href="/marks"
          icon="chart"
          title={t("teacher.marksTitle")}
          body={t("teacher.marksBody")}
          primary={tasks.length === 0}
        />,
      );
    }
    if (can(HOME_PERM.ask)) {
      tasks.push(
        <TaskLink
          key="ask"
          href="/ask"
          icon="sparkles"
          title={t("askAction")}
          body={t("teacher.askBody")}
        />,
      );
    }
  }

  // ---- The one primary action per role ----
  const askLink = can(HOME_PERM.ask) ? (
    <ButtonLink key="ask" href="/ask" variant="secondary">
      <Icon name="sparkles" className="size-4" />
      {t("askAction")}
    </ButtonLink>
  ) : null;
  let primary: ReactNode = null;
  if (role === "accountant" && data.fees && can(HOME_PERM.feeCollect)) {
    primary = (
      <ButtonLink href="/fees/collect">
        <Icon name="receipt" className="size-4" />
        {t("primary.collectFees")}
      </ButtonLink>
    );
  } else if (role === "principal" && data.pending) {
    primary = (
      <ButtonLink href="/change-requests">
        <Icon name="clipboard" className="size-4" />
        {t("primary.reviewApprovals")}
      </ButtonLink>
    );
  } else if (role === "office" && can(HOME_PERM.addStudent)) {
    primary = (
      <ButtonLink href="/students/new">
        <Icon name="plus" className="size-4" />
        {t("primary.addStudent")}
      </ButtonLink>
    );
  }
  // Teachers' primary job is the first task card; the header keeps only Ask (secondary).
  const headerActions =
    role === "teacher" ? null : data.today ? (
      // Phones have Ask in the bottom bar; the first thing on the page is the day itself.
      <div className="max-md:hidden">{askLink}</div>
    ) : (
      <>
        {primary}
        {askLink}
      </>
    );

  // Getting started: shown until we know the school has imported records, to people who can do
  // it (office staff). It listed the structure and staff steps too, as "Start here", to an
  // auditor or exam coordinator who may do neither and when both were long done (FR-LIVE-006);
  // whoever does those steps reads the go-live checklist instead.
  // FA-11 (FR-ONB-019): those who can read the go-live checklist get its progress instead,
  // until every step that applies is done.
  const goLive = data.goLive?.status === "ready" ? data.goLive.data : null;
  const showGoLive = goLive !== null && !goLive.complete;
  // A school whose students came another way (the demo school, a migration) is not new either:
  // its records have been checked, or it has students on its readiness count (FR-QA5-086).
  const hasRecords =
    (readiness !== null && readiness.students > 0) ||
    (summary !== null &&
      summary !== undefined &&
      (summary.last_run !== null || summary.blockers + summary.warnings > 0));
  const isNew = (!imports || imports.length === 0) && !hasRecords;
  const stepList: ReadonlyArray<{ id: StepId; href: string; perm: string }> = [
    { id: "import", href: "/imports", perm: HOME_PERM.imports },
    { id: "checks", href: "/findings", perm: HOME_PERM.findings },
  ];
  const showSetup =
    !data.goLive && isNew && (role === "office" || role === "principal") && can(HOME_PERM.imports);
  const steps: TimelineItem[] = stepList.map((step, index): TimelineItem => ({
    id: step.id,
    status: index === 0 ? "current" : "pending",
    statusLabel: index === 0 ? t("steps.startHere") : t("steps.next"),
    title: can(step.perm) ? (
      <Link
        href={step.href}
        className="text-primary underline underline-offset-4 hover:no-underline"
      >
        {t(`steps.${step.id}.title`)}
      </Link>
    ) : (
      t(`steps.${step.id}.title`)
    ),
    body: t(`steps.${step.id}.body`),
  }));

  const nothing =
    data.permissions !== null &&
    workItems.length === 0 &&
    tasks.length === 0 &&
    !data.today &&
    !tasksRow &&
    !showSetup &&
    !showGoLive &&
    data.goLive?.status !== "loading";

  // How many rows have something to do, once every number is in (never a guess on the way).
  const settled = [
    data.checks,
    data.pending,
    data.feeApprovals,
    data.fees,
    data.compliance,
    data.tasks,
  ].every((part) => !part || part.status !== "loading");
  const waiting = [
    (blockers ?? 0) + (warnings ?? 0) > 0,
    (pending?.count ?? 0) > 0,
    (feeApprovals ?? 0) > 0,
    fees !== null && !fees.closed,
    (ownTasks?.length ?? 0) > 0,
    certificates !== null &&
      certificates.expired + certificates.expiring + certificates.missing > 0,
  ].filter(Boolean).length;
  const failed = [data.checks, data.pending, data.feeApprovals, data.fees, data.compliance].some(
    (part) => part && part.status !== "ready" && part.status !== "loading",
  );
  // The Today card says it all, and on a phone the line would push it down.
  const summaryLine = data.today
    ? undefined
    : data.name === null
      ? t("description")
      : (workItems.length === 0 && !tasksRow) || !settled || failed
        ? t("summary.plain")
        : t("summary.count", { count: waiting });

  // Things people start from here all day, each with the permission of its own page.
  const shortcuts =
    role === "teacher"
      ? []
      : SCHOOL_ACTIONS.filter(
          (action) =>
            can(action.permission) &&
            !action.feature &&
            !PRIMARY_HREFS[role].includes(action.href) &&
            // Ask is already a button at the top.
            action.href !== "/ask",
        ).slice(0, 5);
  const rail = showGoLive || shortcuts.length > 1;

  return (
    <div className="space-y-6">
      <PageHeader
        title={data.name ? t(`hello.${partOfDay()}`, { name: data.name }) : t("title")}
        eyebrow={data.name ? <span className="num">{todayInWords(locale)}</span> : t("eyebrow")}
        description={summaryLine}
        actions={headerActions}
      />
      {tasks.length > 0 ? (
        <section aria-labelledby="home-tasks" className="space-y-3">
          <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <h2 id="home-tasks" className="text-base font-semibold text-ink">
              {t("teacher.title")}
            </h2>
            <p className="text-sm text-ink-muted">{t("teacher.scopeNote")}</p>
          </div>
          <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{tasks}</ul>
        </section>
      ) : null}
      {data.today ? <TodayCard today={data.today} can={can} /> : null}
      {tasksRow ? <ul className={cardClasses({ padding: "none" })}>{tasksRow}</ul> : null}
      {kpis.length > 0 && !onlyRepeats ? (
        <section aria-label={t("kpi.label")}>
          <div
            className={cn(
              // Phones: two counts side by side, an amount on a line of its own, no holes.
              "flex flex-wrap gap-3 *:grow sm:grid sm:grid-cols-2 lg:gap-4",
              kpis.length === 3 ? "sm:grid-cols-3" : kpis.length > 3 ? "xl:grid-cols-4" : "",
            )}
          >
            {kpis}
          </div>
        </section>
      ) : null}
      <div
        className={cn(
          "grid items-start gap-6",
          rail && workItems.length > 0 && "xl:grid-cols-[minmax(0,1fr)_20rem]",
        )}
      >
        {workItems.length > 0 ? (
          <section aria-labelledby="home-work" className={cardClasses({ padding: "none" })}>
            <h2
              id="home-work"
              className="border-b border-border px-4 py-3 text-base font-semibold text-ink sm:px-5"
            >
              {t("work.title")}
            </h2>
            <ul className="divide-y divide-border">{workItems}</ul>
          </section>
        ) : null}
        {rail ? (
          <div
            className={cn(
              "grid min-w-0 items-start gap-6",
              // On its own it spreads out instead of standing in a narrow column.
              workItems.length === 0 && "lg:grid-cols-2",
            )}
          >
            {showGoLive ? <GoLiveCard goLive={goLive} /> : null}
            {shortcuts.length > 1 ? (
              <section
                aria-labelledby="home-shortcuts"
                className={cardClasses({ padding: "none" })}
                data-print="hide"
              >
                <h2
                  id="home-shortcuts"
                  className="px-4 pt-4 pb-1 text-base font-semibold text-ink sm:px-5"
                >
                  {t("shortcuts")}
                </h2>
                <ul className="px-2 pb-2">
                  {shortcuts.map((action) => (
                    <li key={action.id}>
                      <Link
                        href={action.href}
                        className="relative flex min-h-10 items-center gap-3 rounded-md px-2 py-1.5 text-sm text-ink hover:bg-surface-hover sm:px-3 pointer-coarse:min-h-11"
                      >
                        <LinkPending className="absolute inset-y-2 start-0 w-0.5 rounded-full bg-accent" />
                        <Icon name={action.icon} className="size-4.5 text-ink-muted" />
                        <span className="min-w-0 flex-1">{tp(action.labelKey)}</span>
                        <Icon name="chevronRight" className="size-4 text-ink-subtle" />
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
          </div>
        ) : null}
      </div>
      {showSetup ? (
        <Card title={t("gettingStartedTitle")} description={t("gettingStartedBody")}>
          <div className="flex flex-wrap items-center gap-x-10 gap-y-4">
            <Timeline items={steps} label={t("steps.label")} className="min-w-0 flex-[1_1_20rem]" />
            <Illustration name="records-almirah" className="w-64 max-lg:hidden" />
          </div>
        </Card>
      ) : null}
      {nothing ? (
        <EmptyState title={t("nothingTitle")} body={t("nothingBody")} illustration="all-done" />
      ) : null}
    </div>
  );
}

/** FA-11 (FR-ONB-019): the go-live progress on the home, with the next step and the link. */
function GoLiveCard({ goLive }: { goLive: GoLive }) {
  const t = useTranslations("goLive");
  const progress = progressOf(goLive);
  const next = nextStep(goLive);
  return (
    <Card
      title={t("home.title")}
      description={t("home.body", { done: progress.done, total: progress.total })}
    >
      <div className="flex items-center gap-4">
        <ProgressRing value={progress.percent} label={t("home.title")} />
        {next && isStepKey(next.key) ? (
          <p className="min-w-0 text-sm text-ink">
            {t("home.next", { step: t(`steps.${next.key}.title`) })}
          </p>
        ) : null}
      </div>
      <div className="mt-4" data-print="hide">
        <ButtonLink href="/go-live" variant="secondary" size="sm">
          <Icon name="checkCircle" className="size-4" />
          {t("home.action")}
        </ButtonLink>
      </div>
    </Card>
  );
}

/**
 * The home page. While the school is paused (or leaving) every other route refuses, so the cards
 * would each say "could not be loaded" under the banner that already says it and links to what
 * still works (`SuspendedBanner`): only the title stays, and nothing is asked (FR-WALK-009).
 */
export function HomeScreen() {
  const t = useTranslations("school.home");
  const me = useStaffMeQuery();
  const refused = me.error instanceof ApiError && me.error.code === "tenant_suspended";
  if (refused || (me.data?.tenant_status ?? "active") !== "active") {
    return <PageHeader title={t("title")} eyebrow={t("eyebrow")} />;
  }
  return <OpenHome />;
}

/** Loads what the home shows, each part only with the permission its screen needs. */
function OpenHome() {
  const api = useBffClient("staff");
  const me = useStaffMeQuery();
  const permissions = me.data?.permissions ?? null;
  const roles = me.data?.roles ?? null;
  const role = homeRoleOf(roles);
  const has = (permission: string | readonly string[]) => {
    const wanted = typeof permission === "string" ? [permission] : permission;
    return Boolean(permissions && wanted.some((item) => permissions.includes(item)));
  };
  const canChecks = has(HOME_PERM.findings);
  // FR-FIT-124: one call answers the day for the owner and the principal; their home does not ask
  // again for the corrections, the day book and the fee requests it already counts.
  const canToday = has(HOME_PERM.today) && role === "principal";
  const canChanges = has(HOME_PERM.changes) && !canToday;
  const canImports = has(HOME_PERM.imports);
  const canTasks = has(HOME_PERM.tasks) && !canToday;
  // Money and portal readiness only on the homes whose job they are (report §2).
  const canFees =
    has(HOME_PERM.feeRead) && !canToday && (role === "accountant" || role === "principal");
  const canFeeApprovals =
    has(HOME_PERM.feeApprove) && !canToday && (role === "accountant" || role === "principal");
  const canReadiness = canChecks && role === "principal";
  // FC-03: the DPDP readiness tile is the principal's and owner's (privacy.read).
  const canDpdp = has("privacy.read") && role === "principal";
  // FC-01/FC-07: certificate counts on the office and principal homes (compliance.read).
  const canCompliance = has(HOME_PERM.compliance) && (role === "office" || role === "principal");
  // FA-11: the go-live progress for those who set the school up (tenant.structure.manage).
  const canGoLive = has(HOME_PERM.goLive) && (role === "office" || role === "principal");

  const checks = useApiQuery(
    // Keys under the screens behind the numbers, so their writes refresh the home too.
    [...DQ_KEYS.summary, "home"],
    () => unwrap(api.GET("/api/v1/dq/summary")),
    { enabled: canChecks, alwaysFresh: true },
  );
  const schoolToday = useApiQuery(
    ["staff", "brief", "today"],
    () => unwrap(api.GET("/api/v1/brief/today")),
    { enabled: canToday, alwaysFresh: true },
  );
  const ownTasks = useApiQuery(
    [...TASKS_KEY, "home"],
    async () =>
      (
        await unwrap(
          api.GET("/api/v1/tasks", { params: { query: { view: "mine", limit: TASKS_SHOWN } } }),
        )
      ).data,
    { enabled: canTasks, alwaysFresh: true },
  );
  const pending = useApiQuery(
    ["staff", "change-requests", "home-pending"],
    async (): Promise<PendingCount> => {
      const result = await unwrap(
        api.GET("/api/v1/change-requests", {
          params: { query: { status: "pending", limit: PENDING_PAGE } },
        }),
      );
      return { count: result.data.length, more: Boolean(result.next_cursor) };
    },
    { enabled: canChanges, alwaysFresh: true },
  );
  const imports = useApiQuery(
    [...IMPORTS_LIST_KEY, "home"],
    async () =>
      (await unwrap(api.GET("/api/v1/imports", { params: { query: { limit: RECENT_IMPORTS } } })))
        .data,
    { enabled: canImports, alwaysFresh: true },
  );
  // Fees: the same queries (and keys) as the fee screens: status gives "today", then the day book.
  const feeStatus = useApiQuery(FEE_KEYS.status, () => unwrap(api.GET("/api/v1/fees/status")), {
    enabled: canFees || canFeeApprovals,
  });
  const feesOn = feeStatus.status === "ready" && feeStatus.data.enabled !== false;
  const today = feeStatus.status === "ready" ? feeStatus.data.today : "";
  const daily = useApiQuery(
    FEE_KEYS.daily(today),
    () => unwrap(api.GET("/api/v1/fees/reports/daily", { params: { query: { date: today } } })),
    { enabled: canFees && feesOn && today !== "" },
  );
  const approvals = useApiQuery(
    FEE_KEYS.approvals,
    () => unwrap(api.GET("/api/v1/fees/approvals")),
    { enabled: canFeeApprovals && feesOn },
  );
  // Readiness: the first profile with a readiness check, as on the readiness screen.
  const profiles = useApiQuery(DQ_KEYS.profiles, () => unwrap(api.GET("/api/v1/dq/profiles")), {
    enabled: canReadiness,
  });
  const firstProfile =
    profiles.status === "ready"
      ? (profiles.data.find((profile) => profile.readiness === true) ?? null)
      : null;
  const readinessSummary = useApiQuery(
    READINESS_KEYS.summary(firstProfile?.key ?? ""),
    () =>
      unwrap(
        api.GET("/api/v1/dq/readiness/{profile_key}", {
          params: { path: { profile_key: firstProfile?.key ?? "" } },
        }),
      ),
    { enabled: canReadiness && firstProfile !== null },
  );

  const dpdpQuery = useApiQuery(
    ["staff", "home", "dpdp"],
    async (): Promise<DpdpToday> => {
      const out = await readinessApi.readiness(api);
      return { done: out.done, applicable: out.applicable };
    },
    { enabled: canDpdp, alwaysFresh: true },
  );

  // Counted live: read again each time the home page opens (GOLIVE_FRESH).
  const goLive = toLoadable<GoLive>(
    useQuery<GoLive>({
      queryKey: GOLIVE_KEYS.checklist,
      queryFn: () => fetchGoLive(api),
      enabled: canGoLive,
      retry: false,
      ...GOLIVE_FRESH,
    }),
  );

  const complianceSummary = useApiQuery(
    COMPLIANCE_KEYS.summary,
    () => fetchComplianceSummary(api),
    { enabled: canCompliance },
  );

  // Fees switched off for the school (404 module_hidden) hide the fee sections entirely.
  const feesHidden = isFeesOff(feeStatus) || (feeStatus.status === "ready" && !feesOn);
  const fees: Loadable<FeesToday> | null =
    !canFees || feesHidden
      ? null
      : feeStatus.status !== "ready"
        ? feeStatus
        : daily.status !== "ready"
          ? daily
          : {
              status: "ready",
              data: {
                date: daily.data.date,
                receiptsTotal: daily.data.receipts_total,
                netTotal: daily.data.net_total,
                cashToHandOver: daily.data.cash_to_hand_over,
                receiptCount: daily.data.receipts.length,
                closed: daily.data.closed !== null,
              },
            };
  const feeApprovals: Loadable<number> | null =
    !canFeeApprovals || feesHidden
      ? null
      : feeStatus.status !== "ready"
        ? feeStatus
        : approvals.status !== "ready"
          ? approvals
          : { status: "ready", data: approvals.data.filter((item) => item.can_decide).length };
  const readiness: Loadable<ReadinessToday | null> | null = !canReadiness
    ? null
    : profiles.status !== "ready"
      ? profiles
      : firstProfile === null
        ? null
        : readinessSummary.status !== "ready"
          ? readinessSummary
          : {
              status: "ready",
              data: {
                profileKey: firstProfile.key,
                label: firstProfile.label_en,
                ready: readinessSummary.data.totals.ready,
                students: readinessSummary.data.totals.students,
              },
            };

  return (
    <div className="space-y-5">
      {canGoLive ? <YearTurnNote /> : null}
      <HomeView
        data={{
          name: me.data?.display_name?.trim() || null,
          permissions,
          roles,
          checks: canChecks ? checks : null,
          pending: canChanges ? pending : null,
          today: canToday ? schoolToday : null,
          tasks: canTasks ? ownTasks : null,
          imports: canImports ? imports : null,
          fees,
          feeApprovals,
          readiness,
          dpdp: canDpdp ? dpdpQuery : null,
          compliance: canCompliance ? complianceSummary : null,
          goLive: canGoLive ? goLive : null,
        }}
      />
    </div>
  );
}
