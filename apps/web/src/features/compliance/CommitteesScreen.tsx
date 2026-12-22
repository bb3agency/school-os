"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { GuidanceNote } from "@/components/ui/GuidanceNote";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { DateField } from "@/components/form/DateField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { useDocumentOptions } from "@/features/documents/data";
import { Link, useRouter } from "@/i18n/navigation";
import { toLoadable, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import {
  COMMITTEES_MANAGE,
  COMMITTEES_READ,
  COMMITTEE_KEYS,
  createCommittee,
  fetchCommittees,
  kindsToSetUp,
  type CommitteeDetail,
  type CommitteeSummary,
  type CommitteesOverview,
  type CompositionState,
  type MeetingState,
  type TermState,
} from "./committees-data";
import { committeeFormSchema } from "./committees-schemas";

const COMPOSITION: Record<CompositionState, PillVariant> = {
  ok: "positive",
  incomplete: "negative",
  no_hints: "tag",
};
const MEETING: Record<MeetingState, PillVariant> = {
  overdue: "negative",
  due_soon: "progress",
  ok: "positive",
  none: "tag",
};
const TERM: Record<TermState, PillVariant> = {
  ended: "negative",
  ending: "progress",
  ok: "positive",
  open: "tag",
};

/** The three status chips of a committee (FR-CMT-017): composition, next meeting, term. */
export function CommitteeChips({ committee }: { committee: CommitteeSummary }) {
  const t = useTranslations("committees.chips");
  return (
    <span className="flex flex-wrap gap-1.5">
      <Pill
        variant={COMPOSITION[committee.composition_state]}
        icon={committee.composition_state === "incomplete" ? "alert" : null}
        wrap
      >
        {t(`composition.${committee.composition_state}`, { count: committee.issues_count })}
      </Pill>
      <Pill
        variant={MEETING[committee.meeting_state]}
        icon={committee.meeting_state === "overdue" ? "alert" : null}
        wrap
      >
        {t(`meeting.${committee.meeting_state}`, {
          date: committee.next_meeting_due ? (formatDate(committee.next_meeting_due) ?? "") : "",
        })}
      </Pill>
      <Pill variant={TERM[committee.term_state]} wrap>
        {t(`term.${committee.term_state}`, {
          date: committee.term_end ? (formatDate(committee.term_end) ?? "") : "",
        })}
      </Pill>
    </span>
  );
}

/** The "set up a committee" dialog (FR-CMT-007). */
function SetUpDialog({
  overview,
  kind: initialKind,
  onClose,
}: {
  overview: CommitteesOverview;
  kind: string;
  onClose: () => void;
}) {
  const t = useTranslations("committees.form");
  const api = useBffClient("staff");
  const router = useRouter();
  const [kind, setKind] = useState(initialKind);
  const options = kindsToSetUp(overview);
  const info = overview.kinds.find((k) => k.kind === kind);
  const docs = useDocumentOptions({ purpose: null, docType: null, status: "active" }, null, "");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={t("description")}
      confirmLabel={t("create")}
      schema={committeeFormSchema}
      invalidate={[COMMITTEE_KEYS.list]}
      errorNamespace="committees"
      errorSummary
      submit={(data, key) => createCommittee(api, data, key)}
      onSuccess={(created: CommitteeDetail) => {
        onClose();
        router.push(`/compliance/committees/${created.id}`);
      }}
    >
      {(errors) => (
        <div className="space-y-4">
          <SelectField
            label={t("kind")}
            name="kind"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            placeholder={t("choose")}
            options={options.map((k) => ({ value: k.kind, label: k.label }))}
            error={errors.kind}
            required
          />
          {info ? (
            <div className="space-y-1 text-sm text-ink-muted">
              <p>{info.note}</p>
              {info.applies_note ? <p>{info.applies_note}</p> : null}
              <p className="break-words">{t("source", { source: info.source })}</p>
            </div>
          ) : null}
          <TextField
            label={kind === "other" ? t("nameRequired") : t("name")}
            hint={kind === "other" ? undefined : t("nameHint")}
            name="name"
            maxLength={120}
            error={errors.name}
            required={kind === "other"}
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <DateField
              label={t("termStart")}
              name="term_start"
              defaultValue={overview.today}
              error={errors.term_start}
              required
            />
            <DateField
              label={t("termEnd")}
              hint={
                info?.term_months
                  ? t("termEndHint", { months: info.term_months })
                  : t("termEndNone")
              }
              name="term_end"
              error={errors.term_end}
            />
          </div>
          <SelectField
            label={t("listDocument")}
            hint={docs.problem ?? t("listDocumentHint")}
            name="list_document_id"
            defaultValue=""
            placeholder={docs.ready ? t("noDocument") : t("loading")}
            options={docs.options}
            error={errors.list_document_id}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/**
 * Committees register (FC-05; FR-CMT-005, FR-CMT-017): every committee with its composition,
 * next meeting and term chips, most urgent first, the kinds that apply to the school with no
 * committee yet, and past (dissolved) committees. Adults' names and roles only.
 */
export function CommitteesScreen() {
  const t = useTranslations("committees");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const tco = useTranslations("compliance");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(COMMITTEES_READ);
  const manage = can(COMMITTEES_MANAGE);
  const [setUp, setSetUp] = useState<string | null>(null);
  const overview = useQuery({
    queryKey: COMMITTEE_KEYS.list,
    queryFn: () => fetchCommittees(api),
    enabled: allowed,
    retry: false,
  });
  const data = overview.data;

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[
        { label: tn("home"), href: "/" },
        { label: tco("title"), href: "/compliance" },
        { label: t("title") },
      ]}
      actions={
        manage && data ? (
          <Button variant="primary" onClick={() => setSetUp("")}>
            {t("setUpButton")}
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

  const labels = new Map((data?.kinds ?? []).map((k) => [k.kind, k.label]));
  const columns: ColumnV2<CommitteeSummary>[] = [
    {
      key: "committee",
      stack: "title",
      header: t("colCommittee"),
      cell: (c) => (
        <span className="flex flex-col gap-0.5">
          <Link
            href={`/compliance/committees/${c.id}`}
            className="font-semibold break-words text-primary underline-offset-4 hover:underline"
          >
            {c.display_name}
          </Link>
          {c.name ? <span className="text-xs text-ink-muted">{c.kind_label}</span> : null}
        </span>
      ),
    },
    { key: "status", header: t("colStatus"), cell: (c) => <CommitteeChips committee={c} /> },
    {
      key: "members",
      header: t("colMembers"),
      numeric: true,
      cell: (c) => <span className="num text-sm">{c.active_members}</span>,
    },
    {
      key: "last",
      header: t("colLastMeeting"),
      cell: (c) =>
        c.last_meeting_on ? (
          <span className="num text-sm whitespace-nowrap">{formatDate(c.last_meeting_on)}</span>
        ) : (
          <span className="text-sm text-ink-muted">{t("noMeeting")}</span>
        ),
    },
  ];
  const dissolvedColumns: ColumnV2<CommitteeSummary>[] = [
    columns[0] as ColumnV2<CommitteeSummary>,
    {
      key: "term",
      header: t("colTerm"),
      cell: (c) => (
        <span className="num text-sm whitespace-nowrap">
          {formatDate(c.term_start)}
          {c.term_end ? ` – ${formatDate(c.term_end)}` : ""}
        </span>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      {header}
      {data ? (
        <MetricRow
          label={tc("keyNumbers")}
          unavailableLabel={tc("notAvailable")}
          items={[
            {
              id: "committees",
              label: t("counts.committees"),
              value: String(data.counts.committees),
            },
            {
              id: "incomplete",
              label: t("counts.incomplete"),
              value: String(data.counts.composition_incomplete),
            },
            {
              id: "meetingsDue",
              label: t("counts.meetingsDue"),
              value: String(data.counts.meetings_due),
            },
            {
              id: "termsEnding",
              label: t("counts.termsEnding"),
              value: String(data.counts.terms_ending),
            },
          ]}
        />
      ) : null}
      {data && data.missing_kinds.length > 0 ? (
        <section aria-labelledby="committees-missing" className="space-y-2">
          <h2 id="committees-missing" className="text-lg font-semibold text-ink">
            {t("missingTitle")}
          </h2>
          <p className="text-sm text-ink-muted">{t("missingBody")}</p>
          <ul className="divide-y divide-border rounded-lg border border-border bg-surface">
            {data.missing_kinds.map((kind) => (
              <li
                key={kind}
                className="flex flex-wrap items-center justify-between gap-2 px-4 py-2"
              >
                <span className="text-sm break-words text-ink">{labels.get(kind) ?? kind}</span>
                {manage ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => setSetUp(kind)}
                    aria-label={t("setUpAria", { name: labels.get(kind) ?? kind })}
                  >
                    {t("setUp")}
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      <DataTableV2
        id="compliance-committees"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={toLoadable({ ...overview, data: data?.items })}
        rowKey={(c) => c.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
        onRetry={() => void overview.refetch()}
      />
      {data && !data.verified ? (
        <GuidanceNote title={t("unverifiedTitle")}>{t("unverifiedBody")}</GuidanceNote>
      ) : null}
      {data && data.dissolved.length > 0 ? (
        <>
          <DataTableV2
            toolbar={<h2 className="text-lg font-semibold text-ink">{t("dissolvedTitle")}</h2>}
            id="compliance-committees-dissolved"
            stacked
            caption={t("dissolvedTitle")}
            captionHidden
            columns={dissolvedColumns}
            state={toLoadable({ ...overview, data: data.dissolved })}
            rowKey={(c) => c.id}
            emptyTitle=""
            emptyBody=""
            onRetry={() => void overview.refetch()}
          />
        </>
      ) : null}
      {setUp !== null && data ? (
        <SetUpDialog overview={data} kind={setUp} onClose={() => setSetUp(null)} />
      ) : null}
    </div>
  );
}
