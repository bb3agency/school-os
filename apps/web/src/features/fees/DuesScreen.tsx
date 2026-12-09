"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useCallback, useMemo, useState, type FormEvent } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { FilterToolbar } from "@/components/form/FilterToolbar";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import type { FilterChip } from "@/components/ui/FilterChips";
import { SearchInput } from "@/components/ui/Input";
import { Menu, type MenuEntry } from "@/components/ui/Menu";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { SelectField } from "@/components/ui/Select";
import { FeeRemindersDialog, useCanSendFeeReminders } from "@/features/messaging/FeeReminders";
import type { FeeReminderSelection } from "@/features/messaging/data";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount, formatDate, formatInr } from "@/lib/format";
import { printPage } from "@/lib/print-page";
import { useUrlFilters } from "@/lib/use-url-filters";
import { UUID_PATTERN } from "@/lib/validation";
import { FINANCE_READ, KEYS, REPORT, isFeesOff } from "./data";
import {
  DUES_ORDERS,
  FOLLOWUP_FILTERS,
  isDuesOrder,
  isFollowupFilter,
  narrowDues,
  type DuesRow,
} from "./dues-list";
import { Amount, FeesGate, NoAccess } from "./parts";
import { DueSlipsDialog, slipsHref } from "./DueSlips";
import { FollowupDialog, promiseTone } from "./FollowupPanel";
import { FOLLOWUP_RECORD } from "./followups";
import { mapLoadable, useCsvDownload } from "./report-parts";

/**
 * FM-01 (FR-FEE-031/032): every open account of the current and earlier years, one row per
 * account with its year (`academic_year_label`, `earlier_year`), and the arrears tiles.
 */
const DUES_PAGE = 50;
const DUES_FILTERS = ["class", "years", "followup", "order"] as const;

type DuesQuery = { class_id?: string; arrears_only?: boolean };

/** This year's accounts of a selection: payment links never carry earlier years. */
function thisYear(rows: readonly DuesRow[]): string[] {
  return rows.filter((row) => !row.earlier_year).map((row) => row.account_id);
}

/**
 * Dues list (FR-FEE-020, FR-FEE-031): accounts with overdue amounts, oldest first, earlier
 * years included with a year column and an "earlier years only" filter; CSV with step-up.
 * A reminder about an earlier-year row needs the dialog's explicit "Include earlier-year
 * dues" option (FR-FEE-035; the API answers 422 `earlier_year` otherwise and the dialog says
 * so); payment links cover this year's accounts only (FR-FEE-034, FR-FEE-039).
 */
export function DuesScreen() {
  const t = useTranslations("fees.dues");
  const tn = useTranslations("school.nav");
  const tc = useTranslations("common");
  const tu = useTranslations("ui");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = can(FINANCE_READ);
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  // Class, years, follow-up and order are ids and fixed words: the address and saved views may
  // hold them. The name typed into the search stays on this page (SEC-008).
  const url = useUrlFilters(DUES_FILTERS);
  const classId = UUID_PATTERN.test(url.values.class ?? "") ? (url.values.class ?? "") : "";
  const years = url.values.years === "arrears" ? "arrears" : "";
  const followup = isFollowupFilter(url.values.followup) ? url.values.followup : undefined;
  const order = isDuesOrder(url.values.order) ? url.values.order : "oldest";
  const [text, setText] = useState("");
  const [pageState, setPage] = useState({ of: "", index: 0 });
  function set(values: Partial<Record<(typeof DUES_FILTERS)[number], string>>) {
    url.set({ ...url.values, ...values });
  }
  const query: DuesQuery = {
    ...(classId ? { class_id: classId } : {}),
    ...(years === "arrears" ? { arrears_only: true } : {}),
  };
  // FR-MSG-025 / FR-MSG-027: reminders and payment links for one row, the rows chosen on the
  // visible page, or everyone in the list.
  const canRemind = useCanSendFeeReminders();
  const [remind, setRemind] = useState<FeeReminderSelection | null>(null);
  const [remindOpen, setRemindOpen] = useState(false);
  const openReminders = useCallback((selection: FeeReminderSelection) => {
    setRemind(selection);
    setRemindOpen(true);
  }, []);
  // FM-09 (FR-FEE-264): log a follow-up for one row.
  const tfu = useTranslations("fees.followups");
  const [slipsOpen, setSlipsOpen] = useState(false);
  const canFollowUp = can(FOLLOWUP_RECORD);
  const [followRow, setFollowRow] = useState<DuesRow | null>(null);
  const [followOpen, setFollowOpen] = useState(false);
  const openFollowup = useCallback((row: DuesRow) => {
    setFollowRow(row);
    setFollowOpen(true);
  }, []);
  const classes = useApiQuery(
    KEYS.classes,
    () => unwrap(api.GET("/api/v1/classes", { params: { query: { limit: 200 } } })),
    { enabled: me !== undefined && allowed },
  );
  const duesKey = [...KEYS.dues("", classId), years] as const;
  const dues = useApiQuery(
    duesKey,
    () => unwrap(api.GET("/api/v1/fees/dues", { params: { query } })),
    { enabled: me !== undefined && allowed },
  );
  const asOf = dues.status === "ready" ? dues.data.as_of : "";
  const noContactDays = (dues.status === "ready" && dues.data.followups?.no_contact_days) || 0;
  const all = dues.status === "ready" ? dues.data.rows : null;
  const shown = useMemo(
    () => (all ? narrowDues(all, { text, followup, order, asOf, noContactDays }) : []),
    [all, text, followup, order, asOf, noContactDays],
  );
  /** Narrowed here, not by the API: "everyone in this list" then names the accounts. */
  const narrowed = followup !== undefined || text.trim() !== "";
  const pageOf = [classId, years, followup, order, text].join("|");
  const page =
    pageState.of === pageOf
      ? Math.min(pageState.index, Math.max(0, Math.ceil(shown.length / DUES_PAGE) - 1))
      : 0;
  const pageRows = useMemo(
    () => shown.slice(page * DUES_PAGE, (page + 1) * DUES_PAGE),
    [shown, page],
  );
  // FR-QA5-166: the file holds the rows of the follow-up filter too. A typed name never goes to
  // the API in an address (SEC-008): the menu then says the file is without it.
  const csv = useCsvDownload(async () => ({
    name: "fee-dues.csv",
    text: await unwrap(
      api.GET("/api/v1/fees/dues.csv", {
        params: { query: { ...query, ...(followup ? { followup } : {}) } },
        parseAs: "text",
      }),
    ),
  }));
  const columns = useMemo<ColumnV2<DuesRow>[]>(
    () => [
      {
        key: "student",
        name: t("columns.student"),
        header: t("columns.student"),
        hideable: false,
        cell: (row) => (
          <>
            <Link
              href={`/fees/accounts/${row.account_id}`}
              className="font-semibold text-primary underline underline-offset-4"
            >
              {row.display_name ?? t("noName")}
            </Link>
            <span className="block font-mono text-xs whitespace-nowrap text-ink-muted">
              {row.admission_no}
            </span>
          </>
        ),
      },
      {
        key: "class",
        name: t("columns.class"),
        header: t("columns.class"),
        className: "whitespace-nowrap",
        cell: (row) => row.class_section,
      },
      {
        key: "overdue",
        name: t("columns.overdue"),
        header: t("columns.overdueInr"),
        numeric: true,
        stack: "aside",
        cell: (row) => (
          <Amount value={row.overdue} className="num font-semibold whitespace-nowrap" />
        ),
      },
      {
        key: "oldest",
        name: t("columns.oldest"),
        header: t("columns.oldest"),
        cell: (row) => (
          <span className="num whitespace-nowrap">{formatDate(row.oldest_due_on)}</span>
        ),
      },
      {
        // FM-09 (FR-FEE-257): the follow-up log's status of the row (dates and codes only).
        key: "followup",
        name: t("columns.followup"),
        header: t("columns.followup"),
        cell: (row) => (
          <span className="flex flex-col items-start gap-1">
            {row.paused_until ? (
              <Badge tone="warning">
                {tfu("pausedShort", { date: formatDate(row.paused_until) ?? "" })}
              </Badge>
            ) : null}
            {row.promise_status ? (
              <Badge tone={promiseTone(row.promise_status)}>
                {tfu(`promiseShort.${row.promise_status}`, {
                  date: formatDate(row.promised_by) ?? "",
                })}
              </Badge>
            ) : null}
            <span className="text-xs whitespace-nowrap text-ink-muted">
              {row.last_contact_on
                ? tfu("contacted", { date: formatDate(row.last_contact_on) ?? "" })
                : tfu("noContact")}
            </span>
          </span>
        ),
      },
      {
        key: "lastPayment",
        name: t("columns.lastPayment"),
        header: t("columns.lastPayment"),
        cell: (row) => (
          <span className="num whitespace-nowrap">{formatDate(row.last_payment_on) ?? "—"}</span>
        ),
      },
      {
        key: "year",
        name: t("columns.year"),
        header: t("columns.year"),
        cell: (row) => (
          <span className="whitespace-nowrap">
            {row.academic_year_label ?? "—"}
            {row.earlier_year ? (
              <span className="block text-xs text-ink-muted">{t("earlierYear")}</span>
            ) : null}
          </span>
        ),
      },
      ...(canRemind || canFollowUp
        ? [
            {
              key: "actions",
              name: t("columns.actions"),
              header: <span className="sr-only">{t("columns.actions")}</span>,
              hideable: false,
              cell: (row: DuesRow) => {
                const name = row.display_name ?? t("noName");
                const one = (kind: "reminder" | "payment_link") =>
                  openReminders({ account_ids: [row.account_id], all_matching: false, kind });
                // An earlier-year row: a reminder with the explicit option only (FR-FEE-035),
                // never a payment link (earlier years are paid at the office, FR-FEE-039).
                const entries: MenuEntry[] = [
                  {
                    id: "slip",
                    label: t("printSlip"),
                    icon: "file" as const,
                    onSelect: () => printPage(slipsHref({ account_id: row.account_id })),
                  },
                  ...(canFollowUp
                    ? [
                        {
                          id: "followup",
                          label: tfu("log"),
                          icon: "file" as const,
                          onSelect: () => openFollowup(row),
                        },
                      ]
                    : []),
                  ...(canRemind
                    ? [
                        {
                          id: "remind",
                          label: t("sendReminder"),
                          icon: "megaphone" as const,
                          onSelect: () => one("reminder"),
                        },
                      ]
                    : []),
                  ...(row.earlier_year || !canRemind
                    ? []
                    : [
                        {
                          id: "pay-link",
                          label: t("sendPaymentLink"),
                          icon: "creditCard" as const,
                          onSelect: () => one("payment_link"),
                        },
                      ]),
                ];
                return (
                  <span className="relative z-[1] flex justify-end">
                    <Menu label={t("rowActions", { name })} align="end" entries={entries} />
                  </span>
                );
              },
            } satisfies ColumnV2<DuesRow>,
          ]
        : []),
    ],
    [t, tfu, canRemind, canFollowUp, openReminders, openFollowup],
  );
  const moreEntries: MenuEntry[] = [];
  if (allowed && dues.status === "ready") {
    moreEntries.push({
      id: "slips",
      label: t("printSlips"),
      icon: "file",
      onSelect: () => setSlipsOpen(true),
    });
  }
  if (allowed && can(REPORT)) {
    moreEntries.push({
      id: "csv",
      label: csv.pending ? tc("working") : text.trim() ? t("csvWithoutName") : t("csv"),
      icon: "file",
      disabled: csv.pending,
      onSelect: csv.run,
    });
  }
  if (allowed && canRemind && dues.status === "ready" && shown.length > 0) {
    moreEntries.push({
      id: "remind-all",
      label: t("remindAll"),
      icon: "megaphone",
      onSelect: () =>
        openReminders(
          // The API's "everyone matching" knows the class and nothing else of this page: with
          // any other filter on, the accounts in the list are named, so nobody else gets a
          // message.
          years === "arrears" || narrowed
            ? {
                account_ids: shown.map((row) => row.account_id),
                all_matching: false,
                kind: "reminder",
              }
            : classId
              ? { all_matching: true, class_id: classId, kind: "reminder" }
              : { all_matching: true, kind: "reminder" },
        ),
    });
  }
  // Payment links never carry earlier years (FR-FEE-039): nobody in that list gets one.
  if (
    allowed &&
    canRemind &&
    years !== "arrears" &&
    dues.status === "ready" &&
    thisYear(shown).length > 0
  ) {
    moreEntries.push({
      id: "pay-link-all",
      label: t("paymentLinkAll"),
      icon: "creditCard",
      onSelect: () =>
        openReminders(
          narrowed
            ? { account_ids: thisYear(shown), all_matching: false, kind: "payment_link" }
            : {
                all_matching: true,
                kind: "payment_link",
                ...(classId ? { class_id: classId } : {}),
              },
        ),
    });
  }
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
      actions={
        <>
          <ButtonLink href="/fees/promises" variant="secondary">
            {tfu("openPromises")}
          </ButtonLink>
          {moreEntries.length > 0 ? (
            <Menu
              label={tu("moreActions")}
              variant="button"
              trigger={tu("more")}
              align="end"
              entries={moreEntries}
            />
          ) : null}
        </>
      }
    />
  );
  if (me !== undefined && !allowed) {
    return (
      <div className="space-y-5">
        {header}
        <NoAccess />
      </div>
    );
  }
  const classOptions =
    classes.status === "ready"
      ? (Array.isArray(classes.data) ? classes.data : classes.data.data).map((k) => ({
          value: k.id,
          label: k.display_en,
        }))
      : [];
  const followupName = (one: (typeof FOLLOWUP_FILTERS)[number]) =>
    t(`followupFilters.${one}`, { days: noContactDays });
  const chips: FilterChip[] = [
    ...(classId
      ? [
          {
            id: "class",
            label: t("class"),
            value: classOptions.find((option) => option.value === classId)?.label ?? "",
          },
        ]
      : []),
    ...(years ? [{ id: "years", label: t("years"), value: t("arrearsOnly") }] : []),
    ...(followup
      ? [{ id: "followup", label: t("columns.followup"), value: followupName(followup) }]
      : []),
    ...(text.trim() ? [{ id: "text", label: t("find"), value: text.trim() }] : []),
  ];
  function clearAll() {
    url.set({ order: url.values.order ?? "" });
    setText("");
  }
  return (
    <div className="space-y-5">
      {header}
      <ApiErrorAlert error={csv.error} namespace="fees" />
      {isFeesOff(dues) ? (
        <FeesGate data={dues}>{() => null}</FeesGate>
      ) : (
        <>
          {dues.status === "ready" ? (
            <MetricRow
              label={t("totalsLabel")}
              unavailableLabel={tc("notAvailable")}
              items={[
                {
                  id: "total",
                  label: t("total"),
                  value: formatInr(dues.data.total_overdue, locale),
                  hint: t("studentsOwing", { count: dues.data.students }),
                },
                {
                  id: "arrears",
                  label: t("arrearsTotal"),
                  value: formatInr(dues.data.arrears_total, locale),
                  hint: t("arrearsStudents", { count: dues.data.arrears_students }),
                  href: "/fees/dues?years=arrears",
                },
                ...(dues.data.followups
                  ? [
                      {
                        id: "broken",
                        label: t("followupFilters.broken"),
                        value: formatCount(dues.data.followups.promises_broken, locale),
                        hint: tfu("countDue", {
                          count: dues.data.followups.promises_due,
                          soon: dues.data.followups.promises_due_soon,
                        }),
                        href: "/fees/dues?followup=broken",
                      },
                      {
                        id: "none",
                        label: t("followupFilters.none", {
                          days: dues.data.followups.no_contact_days,
                        }),
                        value: formatCount(dues.data.followups.no_contact, locale),
                        hint: tfu("countPaused", { count: dues.data.followups.paused }),
                        href: "/fees/dues?followup=none",
                      },
                    ]
                  : []),
              ]}
            />
          ) : null}
          <DataTableV2
            id="fees-dues"
            caption={t("listTitle")}
            columns={columns}
            captionHidden
            state={mapLoadable(dues, () => pageRows)}
            rowKey={(row) => row.account_id}
            toolbar={
              <FilterToolbar
                label={t("filterLabel")}
                onSubmit={(event: FormEvent) => event.preventDefault()}
                search={
                  <SearchInput
                    label={t("find")}
                    labelVisible
                    name="find"
                    autoComplete="off"
                    maxLength={100}
                    value={text}
                    onChange={(event) => setText(event.target.value)}
                    onClear={() => setText("")}
                    clearLabel={t("findClear")}
                  />
                }
                filters={
                  <>
                    <SelectField
                      name="class_id"
                      label={t("class")}
                      placeholder={t("allClasses")}
                      value={classId}
                      onChange={(e) => set({ class: e.target.value })}
                      options={classOptions}
                    />
                    <SelectField
                      name="followup"
                      label={t("columns.followup")}
                      placeholder={t("allFollowups")}
                      value={followup ?? ""}
                      onChange={(e) => set({ followup: e.target.value })}
                      options={FOLLOWUP_FILTERS.map((one) => ({
                        value: one,
                        label: followupName(one),
                      }))}
                    />
                    <SelectField
                      name="order"
                      label={t("order")}
                      value={order}
                      onChange={(e) => set({ order: e.target.value })}
                      options={DUES_ORDERS.map((one) => ({
                        value: one,
                        label: t(`orders.${one}`),
                      }))}
                    />
                  </>
                }
                more={
                  <SelectField
                    name="years"
                    label={t("years")}
                    placeholder={t("allYears")}
                    value={years}
                    onChange={(e) => set({ years: e.target.value })}
                    options={[{ value: "arrears", label: t("arrearsOnly") }]}
                  />
                }
                moreOpen={years !== ""}
                actions={null}
                activeCount={[classId, years, followup].filter(Boolean).length}
                views={{
                  listId: "fees.dues",
                  values: Object.fromEntries(
                    Object.entries({ class: classId, years, followup, order }).filter(
                      (entry): entry is [string, string] => Boolean(entry[1]),
                    ),
                  ),
                  onApply: (values) => url.set(values),
                }}
              />
            }
            chips={chips}
            onRemoveChip={(id) => (id === "text" ? setText("") : set({ [id]: "" }))}
            onClearFilters={clearAll}
            footer={
              shown.length > DUES_PAGE ? (
                <Pagination
                  label={t("pages")}
                  from={page * DUES_PAGE + 1}
                  to={page * DUES_PAGE + pageRows.length}
                  total={shown.length}
                  hasPrevious={page > 0}
                  hasNext={(page + 1) * DUES_PAGE < shown.length}
                  onPrevious={() => setPage({ of: pageOf, index: page - 1 })}
                  onNext={() => setPage({ of: pageOf, index: page + 1 })}
                />
              ) : undefined
            }
            emptyTitle={t("emptyTitle")}
            emptyBody={t("emptyBody")}
            noResultsTitle={t("noResultsTitle")}
            onRetry={() => void queryClient.invalidateQueries({ queryKey: duesKey })}
            stacked
            {...(canRemind
              ? {
                  selection: {
                    rowLabel: (row: DuesRow) =>
                      t("selectRow", { name: row.display_name ?? t("noName") }),
                    actions: (selected: readonly DuesRow[]) => (
                      <>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() =>
                            openReminders({
                              account_ids: selected.map((row) => row.account_id),
                              all_matching: false,
                              kind: "reminder",
                            })
                          }
                        >
                          {t("sendReminder")}
                        </Button>
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={thisYear(selected).length === 0}
                          onClick={() =>
                            openReminders({
                              account_ids: thisYear(selected),
                              all_matching: false,
                              kind: "payment_link",
                            })
                          }
                        >
                          {t("sendPaymentLink")}
                        </Button>
                      </>
                    ),
                  },
                }
              : {})}
          />
          <DueSlipsDialog
            open={slipsOpen}
            onOpenChange={setSlipsOpen}
            classes={classOptions}
            classId={classId}
            today={asOf}
          />
          {canRemind ? (
            <FeeRemindersDialog selection={remind} open={remindOpen} onOpenChange={setRemindOpen} />
          ) : null}
          {canFollowUp && followRow ? (
            <FollowupDialog
              key={followRow.account_id}
              accountId={followRow.account_id}
              studentName={followRow.display_name}
              open={followOpen}
              onOpenChange={setFollowOpen}
            />
          ) : null}
        </>
      )}
    </div>
  );
}
