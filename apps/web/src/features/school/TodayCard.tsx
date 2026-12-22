"use client";

import type { components } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { cardClasses } from "@/components/ui/Card";
import { Icon, type IconName } from "@/components/ui/Icon";
import { IconTile, type IconTileTone } from "@/components/ui/IconTile";
import { LinkPending } from "@/components/ui/LinkPending";
import { LoadFade } from "@/components/ui/LoadFade";
import { LoadingState } from "@/components/ui/LoadingState";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { formatCount, formatDate, formatInr } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";

export type Today = components["schemas"]["TodayOut"];

/** Ways of paying named beside the day's total; the rest is in the day book. */
const MODES_SHOWN = 2;

/** One question of the day and its answer: the whole row opens the screen behind it. */
function Row({
  icon,
  tone,
  question,
  answer,
  note,
  href,
}: {
  icon: IconName;
  tone: IconTileTone;
  question: string;
  answer: ReactNode;
  note?: ReactNode;
  /** Left out when the person cannot open that screen. */
  href?: string | undefined;
}) {
  const content = (
    <>
      <IconTile icon={icon} tone={tone} size="sm" className="mt-0.5" />
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-baseline justify-between gap-x-3">
          <span className="text-sm text-ink-muted">{question}</span>
          <span className="num text-base font-semibold text-ink">{answer}</span>
        </span>
        {note ? <span className="num block text-sm text-ink-muted">{note}</span> : null}
      </span>
      {href ? (
        <Icon name="chevronRight" className="mt-1.5 size-4 shrink-0 text-ink-subtle" />
      ) : (
        <span className="size-4 shrink-0" aria-hidden="true" />
      )}
    </>
  );
  const row = "flex h-full items-start gap-3 px-4 py-2.5 sm:px-5";
  return (
    <li className="border-t border-border">
      {href ? (
        <Link
          href={href}
          className={`pressable relative hover:bg-surface-hover focus-visible:bg-surface-hover ${row}`}
        >
          <LinkPending className="absolute inset-y-2 start-0 w-0.5 rounded-full bg-accent" />
          {content}
        </Link>
      ) : (
        <div className={row}>{content}</div>
      )}
    </li>
  );
}

/**
 * The school today (FR-FIT-124..127): what the owner asks each evening, on one phone screen and
 * without opening anything. How many children came, what came in, what is still to come, what waits
 * for me, what is late. Whole-school counts and totals only; every row opens the screen behind it
 * for those who may open it. Nothing is estimated: a part that does not apply is left out.
 */
export function TodayCard({
  today,
  can,
}: {
  today: Loadable<Today>;
  can: (permission: string | readonly string[]) => boolean;
}) {
  const t = useTranslations("school.home.today");
  const tc = useTranslations("common");
  return (
    <section aria-labelledby="home-today" className={cardClasses({ padding: "none" })}>
      <h2 id="home-today" className="px-4 py-3 text-base font-semibold text-ink sm:px-5">
        {t("title")}
      </h2>
      <LoadFade loading={today.status === "loading"}>
        {today.status === "loading" ? (
          <div className="px-4 py-3 sm:px-5">
            <LoadingState label={tc("loading")} variant="text" rows={6} />
          </div>
        ) : today.status === "ready" ? (
          <Rows today={today.data} can={can} />
        ) : (
          <p className="px-4 pb-4 text-sm text-ink-muted sm:px-5">{t("loadError")}</p>
        )}
      </LoadFade>
    </section>
  );
}

function Rows({
  today,
  can,
}: {
  today: Today;
  can: (permission: string | readonly string[]) => boolean;
}) {
  const t = useTranslations("school.home.today");
  const tm = useTranslations("fees.modes");
  const locale = useLocale() as Locale;
  const count = (value: number) => formatCount(value, locale) ?? String(value);
  // Whole rupees are read at a glance; paise stay when there are any.
  const money = (value: string) => formatInr(value, locale)?.replace(/\.00$/, "") ?? "—";
  const rows: ReactNode[] = [];

  const came = today.attendance;
  if (came && came.sections > 0) {
    const missing = came.sections_not_marked;
    // A class label stays on one line ("IX-A").
    const named = came.not_marked.map((label) => label.replaceAll("-", "\u2011")).join(", ");
    const more = missing - came.not_marked.length;
    rows.push(
      <Row
        key="attendance"
        icon="users"
        tone={missing > 0 ? "warning" : "success"}
        question={t("came")}
        answer={
          came.present === null || came.marked === null
            ? t("cameFew", { min: today.small_cell_min })
            : came.marked === 0
              ? t("cameNone")
              : t("cameValue", { present: count(came.present), marked: count(came.marked) })
        }
        note={
          missing === 0
            ? t("allMarked", { count: came.sections })
            : more > 0
              ? t("notMarkedMore", { count: missing, named, more })
              : t("notMarked", { count: missing, named })
        }
        href={
          can("completeness.read")
            ? "/completeness"
            : can("attendance.read")
              ? "/attendance"
              : undefined
        }
      />,
    );
  } else if (came) {
    rows.push(
      <Row
        key="attendance"
        icon="users"
        tone="neutral"
        question={t("came")}
        answer={t("noSchool")}
      />,
    );
  }

  const fees = today.fees;
  if (fees) {
    const modes = fees.by_mode
      .slice(0, MODES_SHOWN)
      .map((mode) =>
        t("mode", {
          mode:
            mode.mode === "upi_qr"
              ? t("upi")
              : tm.has(mode.mode as "cash")
                ? tm(mode.mode as "cash")
                : mode.mode,
          total: money(mode.total),
        }),
      )
      .join(", ");
    rows.push(
      <Row
        key="fees"
        icon="receipt"
        tone="neutral"
        question={t("cameIn")}
        answer={money(fees.net_total)}
        note={
          <>
            {fees.receipts === 0
              ? t("noReceipts")
              : modes
                ? t("receiptsModes", { count: fees.receipts, modes })
                : t("receipts", { count: fees.receipts })}
            {Number(fees.taken_back) > 0 ? (
              // FR-DDA-113: the ways of paying are what was taken; the total is net.
              <span className="block">{t("takenBack", { total: money(fees.taken_back) })}</span>
            ) : null}
          </>
        }
        href="/fees/daily"
      />,
      <Row
        key="dues"
        icon="chart"
        tone="neutral"
        question={t("overdue")}
        answer={money(fees.overdue)}
        note={
          <>
            {Number(fees.earlier_years_overdue) > 0 ? (
              <span className="block">
                {t("earlierYears", { total: money(fees.earlier_years_overdue) })}
              </span>
            ) : null}
            {t("owing", { count: fees.students_owing })}
          </>
        }
        href="/fees/dues"
      />,
    );
  }

  // What waits for this person's yes or no, all kinds in one row; the first kind is opened.
  const { corrections, certificates, fee_requests: requests } = today.waiting;
  const kinds = [
    { count: corrections, text: "corrections", href: "/change-requests" },
    { count: certificates, text: "certificates", href: "/certificates?status=pending" },
    { count: requests, text: "feeRequests", href: "/fees/approvals" },
  ] as const;
  if (kinds.some((kind) => kind.count !== null)) {
    const open = kinds.filter((kind) => (kind.count ?? 0) > 0);
    const total = open.reduce((sum, kind) => sum + (kind.count ?? 0), 0);
    rows.push(
      <Row
        key="waiting"
        icon="clipboard"
        tone={total > 0 ? "accent" : "success"}
        question={t("waiting")}
        answer={total > 0 ? count(total) : t("nothing")}
        note={
          total > 0
            ? open.map((kind) => t(kind.text, { count: kind.count ?? 0 })).join(", ")
            : undefined
        }
        href={open[0]?.href ?? "/change-requests"}
      />,
    );
  }

  const tasks = today.tasks;
  const next = today.next_deadline;
  if (tasks || next) {
    const late = tasks?.overdue ?? 0;
    const now = tasks?.due_today ?? 0;
    rows.push(
      <Row
        key="late"
        icon="calendar"
        tone={late > 0 ? "danger" : next || now > 0 ? "warning" : "success"}
        question={t("late")}
        answer={
          late > 0
            ? t("lateValue", { count: late })
            : now > 0
              ? t("dueToday", { count: now })
              : t("nothing")
        }
        note={
          next
            ? t("deadline", { label: next.label, date: formatDate(next.closes_on) ?? "" })
            : late > 0 && now > 0
              ? t("dueToday", { count: now })
              : undefined
        }
        // The page starts at the person's own tasks; a whole-school count opens all of them.
        href={
          late + now > 0 || !next
            ? tasks?.whole_school
              ? "/tasks?view=all"
              : "/tasks"
            : "/findings/calendar"
        }
      />,
    );
  }

  if (fees && fees.open_days > 0) {
    rows.push(
      <Row
        key="dayBook"
        icon="alert"
        tone="warning"
        question={t("dayBook")}
        answer={t("openDays", { count: fees.open_days })}
        note={t("openDaysNote")}
        href="/fees/daily"
      />,
    );
  }

  return <ul className="pb-1 lg:grid lg:grid-cols-2">{rows}</ul>;
}
