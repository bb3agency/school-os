"use client";

import type { AuditEvent } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { useRef, type ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { Button, ButtonLink } from "@/components/ui/Button";
import type { FilterChip } from "@/components/ui/FilterChips";
import { Icon } from "@/components/ui/Icon";
import { SearchInput, TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { Link } from "@/i18n/navigation";
import { formatDateTime } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import { auditFilterProblems, type AuditFilters } from "./audit-filters";
import { AuditExportButton } from "./AuditExportButton";
import {
  COMMON_ACTIONS,
  actionKey,
  formatSummary,
  isCommonAction,
  plainAction,
  plainRecord,
  recordHref,
} from "./audit-words";

const KNOWN_ACTORS = ["user", "system", "operator"] as const;
const FILTER_KEYS = ["action", "actor", "from", "to"] as const;
/** What the browser lets through: day-month-year or year-month-day, with "/", "-" or ".". */
const TYPED_DATE_PATTERN = "\\d{1,2}[\\/.\\-]\\d{1,2}[\\/.\\-]\\d{4}|\\d{4}[\\/.\\-]\\d{1,2}[\\/.\\-]\\d{1,2}";
type FilterKey = (typeof FILTER_KEYS)[number];

/**
 * The filters live in the URL (GET form), so removing a chip empties that field and submits
 * the form again: the same GET of this page the Apply button makes, without that filter.
 */
function submitWithout(form: HTMLFormElement | null, keys: readonly FilterKey[]) {
  if (!form) return;
  for (const key of keys) {
    const field = form.elements.namedItem(key);
    if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement) field.value = "";
  }
  form.requestSubmit();
}

/** What the event is about: a link where the person can open the record, else its short id. */
function RecordCell({
  type,
  id,
  permissions,
}: {
  type: string;
  id: string | null | undefined;
  permissions: readonly string[] | null;
}) {
  const href = recordHref(type, id, permissions);
  const name = plainRecord(type);
  return (
    <span className="text-sm" title={id ?? undefined}>
      {href ? (
        <Link href={href} className="underline underline-offset-2 hover:text-primary">
          {name}
        </Link>
      ) : (
        name
      )}
      {id ? (
        <span className="block font-mono text-xs text-ink-subtle">{id.slice(0, 8)}</span>
      ) : null}
    </span>
  );
}

/**
 * US-1001 / FR-AUD-005: audit viewer with a filter bar (a GET form: the filters live in the
 * URL, are shown again after filtering and as chips that remove one filter or all), the
 * integrity check and CSV export. A compact log: dense rows, mono timestamps.
 */
export function AuditView({
  events,
  filters = {},
  footer,
  permissions = null,
}: {
  events: Loadable<readonly AuditEvent[]>;
  filters?: AuditFilters;
  /** Under the table: the pager, when there is more than one page. */
  footer?: ReactNode;
  /** What the person may do; null while it is not known. */
  permissions?: readonly string[] | null;
}) {
  const t = useTranslations("school.audit");
  const tc = useTranslations("common");
  const formRef = useRef<HTMLFormElement>(null);
  // The keys come from a list (COMMON_ACTIONS); messages.test checks that each has its text.
  const loose = t as unknown as (key: string) => string;

  const actionName = (action: string) =>
    isCommonAction(action) ? loose(`actions.${actionKey(action)}`) : plainAction(action);

  const actor = (row: AuditEvent) => {
    const known = KNOWN_ACTORS.find((type) => type === row.actor_type);
    const label = known ? t(`actor.${known}`) : row.actor_type;
    if (!row.actor_id) return label;
    // FR-WALK-012: the staff member's name, else (an operator, someone who is gone) the short id.
    const text = row.actor_name ?? `${label} · ${row.actor_id.slice(0, 8)}`;
    // The filter needs the full ID, which the table does not show: link to the filter.
    const query: Record<string, string> = { actor: row.actor_id };
    if (filters.action) query.action = filters.action;
    if (filters.from) query.from = filters.from;
    if (filters.to) query.to = filters.to;
    return (
      <Link
        href={{ pathname: "/audit", query }}
        aria-label={t("filterByUser", { who: text })}
        className="whitespace-nowrap underline underline-offset-2 hover:text-primary"
      >
        {text}
      </Link>
    );
  };

  const columns: ColumnV2<AuditEvent>[] = [
    {
      key: "when",
      header: t("colWhen"),
      className: "whitespace-nowrap",
      cell: (row) => (
        <time dateTime={row.occurred_at} className="num font-mono text-xs text-ink-muted">
          <Value>{formatDateTime(row.occurred_at)}</Value>
        </time>
      ),
    },
    { key: "who", header: t("colWho"), cell: (row) => actor(row) },
    {
      key: "action",
      header: t("colAction"),
      cell: (row) => (
        <span className="text-sm font-semibold text-ink" title={row.action}>
          {actionName(row.action)}
        </span>
      ),
    },
    {
      key: "record",
      header: t("colRecord"),
      cell: (row) => (
        <RecordCell type={row.resource_type} id={row.resource_id} permissions={permissions} />
      ),
    },
    {
      key: "summary",
      header: t("colSummary"),
      stack: "wide",
      cell: (row) => (
        <span className="text-sm break-words text-ink-muted">
          <Value>{formatSummary(row.summary, { yes: t("yes"), no: t("no") })}</Value>
        </span>
      ),
    },
  ];

  const labels: Record<FilterKey, string> = {
    action: t("filterAction"),
    actor: t("filterUser"),
    from: t("filterFrom"),
    to: t("filterTo"),
  };
  // The filter holds a person's whole ID; the chip says who it is, as the rows below do.
  const personName = (id: string) =>
    (events.status === "ready"
      ? events.data.find((row) => row.actor_id === id)?.actor_name
      : null) ?? id;
  const chips: FilterChip[] = FILTER_KEYS.flatMap((key) => {
    const value = filters[key]?.trim();
    if (!value) return [];
    const said = key === "action" ? actionName(value) : key === "actor" ? personName(value) : value;
    return [{ id: key, label: labels[key], value: said }];
  });
  const active = chips.length > 0;
  // A link or bookmark may filter by an action that is not in the everyday list: it stays chosen.
  const chosen = filters.action?.trim();
  const actionOptions = [
    ...(chosen && !isCommonAction(chosen) ? [{ value: chosen, label: plainAction(chosen) }] : []),
    ...COMMON_ACTIONS.map((action) => ({ value: action, label: actionName(action) })),
  ];
  const problems = auditFilterProblems(filters);

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: t("home"), href: "/" }, { label: t("title") }]}
        actions={
          <>
            <ButtonLink href="/audit/verify" variant="secondary">
              <Icon name="shieldCheck" className="size-4" />
              {t("verify")}
            </ButtonLink>
            {problems.length === 0 ? <AuditExportButton filters={filters} /> : null}
          </>
        }
      />
      {problems.length > 0 ? (
        <Alert tone="warning" title={t("filterProblemTitle")}>
          {problems.map((field) => (
            <p key={field}>{t(`filterProblem.${field}`)}</p>
          ))}
        </Alert>
      ) : null}
      <DataTableV2
        id="audit"
        caption={t("title")}
        captionHidden
        columns={columns}
        state={events}
        rowKey={(row) => row.id}
        density="compact"
        stacked
        toolbar={
          <div className="w-full min-w-0">
            {/* GET form: filters live in the URL, work without JavaScript and can be bookmarked. */}
            {/* Keyed by them: Back, a person's link or a chip must not leave old values in the form. */}
            <form
              key={JSON.stringify([filters.action, filters.actor, filters.from, filters.to])}
              ref={formRef}
              method="get"
              role="search"
              aria-label={t("filtersTitle")}
              className="grid items-end gap-3 md:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_9rem_9rem_auto]"
            >
              <SelectField
                name="action"
                label={t("filterAction")}
                placeholder={t("filterActionAny")}
                defaultValue={filters.action ?? ""}
                options={actionOptions}
              />
              <SearchInput
                name="actor"
                icon="users"
                label={t("filterUser")}
                labelVisible
                placeholder={t("filterUserPlaceholder")}
                defaultValue={filters.actor ?? ""}
                autoComplete="off"
              />
              <TextField
                name="from"
                label={t("filterFrom")}
                inputMode="numeric"
                pattern={TYPED_DATE_PATTERN}
                placeholder="DD/MM/YYYY"
                defaultValue={filters.from ?? ""}
                autoComplete="off"
              />
              <TextField
                name="to"
                label={t("filterTo")}
                inputMode="numeric"
                pattern={TYPED_DATE_PATTERN}
                placeholder="DD/MM/YYYY"
                defaultValue={filters.to ?? ""}
                autoComplete="off"
              />
              <div className="flex flex-wrap gap-2">
                <Button type="submit">
                  <Icon name="filter" className="size-4" />
                  {tc("applyFilters")}
                </Button>
                {active ? (
                  <ButtonLink href="/audit" variant="ghost">
                    {t("clearFilters")}
                  </ButtonLink>
                ) : null}
              </div>
            </form>
            <p className="mt-2 text-xs text-ink-subtle">{tc("dateHint")}</p>
          </div>
        }
        chips={chips}
        onRemoveChip={(id) =>
          submitWithout(
            formRef.current,
            FILTER_KEYS.filter((key) => key === id),
          )
        }
        onClearFilters={() => submitWithout(formRef.current, FILTER_KEYS)}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
        footer={footer}
      />
    </div>
  );
}
