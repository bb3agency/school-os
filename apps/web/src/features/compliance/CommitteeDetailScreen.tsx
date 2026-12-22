"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { DateField } from "@/components/form/DateField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { todayInIndia } from "@/features/change-requests/dates";
import { useDocumentOptions, type LinkedDocument } from "@/features/documents/data";
import { Link, useRouter } from "@/i18n/navigation";
import { toLoadable, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { formList } from "@/lib/forms";
import * as z from "@/lib/zod";
import { CommitteeChips } from "./CommitteesScreen";
import {
  COMMITTEES_MANAGE,
  COMMITTEES_READ,
  COMMITTEE_KEYS,
  addMember,
  dissolveCommittee,
  fetchCommittee,
  fetchCommittees,
  recordMeeting,
  removeMember,
  sortMembers,
  updateCommittee,
  type CommitteeDetail,
  type CommitteeIssue,
  type CommitteeMeeting,
  type CommitteeMeetingDetail,
  type CommitteeMember,
  type CommitteesOverview,
  type MemberCategory,
} from "./committees-data";
import { committeeFormSchema, meetingFormSchema, memberFormSchema } from "./committees-schemas";

/** Rows offered for action points in the meeting form (the API takes up to 30). */
const ACTION_ROWS = 5;

function IssueText({ issue }: { issue: CommitteeIssue }) {
  const t = useTranslations("committees.issues");
  return (
    <>
      {t(issue.code as "too_few_members", {
        role: issue.role_label ?? "",
        category: issue.category ? t(`category.${issue.category}` as "category.parent") : "",
        needed: issue.needed ?? 0,
        have: issue.have ?? 0,
      })}
    </>
  );
}

function useDocOptions(linked?: LinkedDocument | null) {
  const t = useTranslations("compliance.form");
  return useDocumentOptions(
    { purpose: null, docType: null, status: "active" },
    linked,
    t("linkedDocument"),
  );
}

/** Add a member (FR-CMT-010..FR-CMT-012): staff from the school's members, others typed. */
function MemberDialog({
  committee,
  overview,
  onClose,
}: {
  committee: CommitteeDetail;
  overview: CommitteesOverview;
  onClose: () => void;
}) {
  const t = useTranslations("committees.memberForm");
  const tc = useTranslations("committees");
  const api = useBffClient("staff");
  const [category, setCategory] = useState<MemberCategory>("staff");
  const asks = committee.kind_info.composition.asks_gender;
  const seated = new Set(
    committee.members.filter((m) => m.status === "active").map((m) => m.membership_id),
  );
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={committee.display_name}
      confirmLabel={t("add")}
      schema={memberFormSchema}
      invalidate={[COMMITTEE_KEYS.committee(committee.id), COMMITTEE_KEYS.list]}
      errorNamespace="committees"
      errorSummary
      submit={(data, key) => addMember(api, committee.id, data, asks, key)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <Alert tone="info">{tc("adultsOnly")}</Alert>
          <SelectField
            label={t("category")}
            name="category"
            value={category}
            onChange={(e) => setCategory(e.target.value as MemberCategory)}
            options={(["staff", "parent", "external"] as const).map((c) => ({
              value: c,
              label: tc(`category.${c}`),
            }))}
            error={errors.category}
            required
          />
          {category === "staff" ? (
            <SelectField
              label={t("staff")}
              name="membership_id"
              defaultValue=""
              placeholder={t("chooseStaff")}
              options={overview.staff
                .filter((s) => !seated.has(s.membership_id))
                .map((s) => ({ value: s.membership_id, label: s.display_name }))}
              error={errors.membership_id}
              required
            />
          ) : (
            <>
              <TextField
                label={t("name")}
                hint={t("nameHint")}
                name="name"
                maxLength={120}
                minLength={2}
                autoComplete="off"
                error={errors.name}
                required
              />
              <TextField
                label={t("phone")}
                hint={t("phoneHint")}
                name="phone"
                type="tel"
                inputMode="tel"
                autoComplete="off"
                maxLength={20}
                error={errors.phone}
              />
            </>
          )}
          <SelectField
            label={t("role")}
            name="role"
            defaultValue=""
            placeholder={t("chooseRole")}
            options={overview.roles.map((r) => ({ value: r.key, label: r.label }))}
            error={errors.role}
            required
          />
          {asks ? (
            <SelectField
              label={t("woman")}
              hint={t("womanHint")}
              name="is_woman"
              defaultValue=""
              placeholder={t("notSaid")}
              options={[
                { value: "yes", label: t("yes") },
                { value: "no", label: t("no") },
              ]}
              error={errors.is_woman}
            />
          ) : null}
          <DateField
            label={t("fromOn")}
            name="from_on"
            max={overview.today}
            defaultValue={overview.today}
            error={errors.from_on}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/** Record a meeting (FR-CMT-019, FR-CMT-020). Confidential committees: a document only. */
function MeetingDialog({
  committee,
  today,
  onClose,
}: {
  committee: CommitteeDetail;
  today: string;
  onClose: (meeting?: CommitteeMeetingDetail) => void;
}) {
  const t = useTranslations("committees.meetingForm");
  const api = useBffClient("staff");
  const docs = useDocOptions();
  const confidential = committee.confidential;
  const active = sortMembers(committee.members).filter((m) => m.status === "active");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={committee.display_name}
      confirmLabel={t("record")}
      schema={meetingFormSchema}
      invalidate={[COMMITTEE_KEYS.committee(committee.id), COMMITTEE_KEYS.list]}
      errorNamespace="committees"
      errorSummary
      extra={(form) => ({
        attendee_ids: formList(form, "attendee_ids"),
        action_points: Array.from({ length: ACTION_ROWS }, (_, i) => ({
          text: formList(form, `action_text_${i}`)[0] ?? "",
          owner_member_id: formList(form, `action_owner_${i}`)[0] ?? "",
          due_on: formList(form, `action_due_${i}`)[0] ?? "",
          done: false,
        })),
      })}
      submit={(data, key) => recordMeeting(api, committee.id, data, confidential, key)}
      onSuccess={(meeting) => onClose(meeting)}
    >
      {(errors) => (
        <div className="space-y-4">
          <Alert tone={confidential ? "warning" : "info"}>
            {confidential ? t("confidentialNote") : t("privacyNote")}
          </Alert>
          <DateField
            label={t("heldOn")}
            name="held_on"
            min={committee.term_start}
            max={today}
            defaultValue={today}
            error={errors.held_on}
            required
          />
          <fieldset className="space-y-2">
            <legend className="text-sm font-semibold text-ink">{t("attendees")}</legend>
            {active.length === 0 ? (
              <p className="text-sm text-ink-muted">{t("noMembers")}</p>
            ) : (
              <div className="grid gap-2 sm:grid-cols-2">
                {active.map((m) => (
                  <label key={m.id} className="flex items-start gap-2 text-sm">
                    <input
                      type="checkbox"
                      name="attendee_ids"
                      value={m.id}
                      defaultChecked
                      className="mt-1 size-4 accent-primary"
                    />
                    <span className="break-words">
                      {m.display_name} · {m.role_label}
                    </span>
                  </label>
                ))}
              </div>
            )}
          </fieldset>
          {confidential ? null : (
            <TextAreaField
              label={t("minutes")}
              hint={t("minutesHint")}
              name="minutes_text"
              maxLength={10000}
              rows={6}
              error={errors.minutes_text}
            />
          )}
          <SelectField
            label={t("minutesDocument")}
            hint={
              docs.problem ??
              (confidential ? t("minutesDocumentConfidential") : t("minutesDocumentHint"))
            }
            name="minutes_document_id"
            defaultValue=""
            placeholder={docs.ready ? t("noDocument") : t("loading")}
            options={docs.options}
            error={errors.minutes_document_id}
          />
          {confidential ? null : (
            <fieldset className="space-y-3">
              <legend className="text-sm font-semibold text-ink">{t("actions")}</legend>
              <p className="text-sm text-ink-muted">{t("actionsHint")}</p>
              {Array.from({ length: ACTION_ROWS }, (_, i) => (
                <div key={i} className="grid gap-2 sm:grid-cols-[2fr_1fr_1fr]">
                  <TextField
                    label={t("actionText", { n: i + 1 })}
                    name={`action_text_${i}`}
                    maxLength={300}
                    autoComplete="off"
                    error={errors[`action_points.${i}.text`]}
                  />
                  <SelectField
                    label={t("actionOwner")}
                    name={`action_owner_${i}`}
                    defaultValue=""
                    placeholder={t("nobody")}
                    options={active.map((m) => ({ value: m.id, label: m.display_name ?? "" }))}
                  />
                  <DateField label={t("actionDue")} name={`action_due_${i}`} />
                </div>
              ))}
            </fieldset>
          )}
        </div>
      )}
    </ActionDialog>
  );
}

/** Change the committee's name, term or list document (FR-CMT-008). */
function EditDialog({ committee, onClose }: { committee: CommitteeDetail; onClose: () => void }) {
  const t = useTranslations("committees.form");
  const api = useBffClient("staff");
  const docs = useDocOptions(committee.list_document);
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("editTitle")}
      description={committee.display_name}
      confirmLabel={t("save")}
      schema={committeeFormSchema}
      invalidate={[COMMITTEE_KEYS.committee(committee.id), COMMITTEE_KEYS.list]}
      errorNamespace="committees"
      errorSummary
      unsavedStatus
      extra={() => ({ kind: committee.kind })}
      submit={(data) => updateCommittee(api, committee, data)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <TextField
            label={committee.kind === "other" ? t("nameRequired") : t("name")}
            name="name"
            maxLength={120}
            defaultValue={committee.name ?? ""}
            error={errors.name}
            required={committee.kind === "other"}
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <DateField
              label={t("termStart")}
              name="term_start"
              defaultValue={committee.term_start}
              error={errors.term_start}
              required
            />
            <DateField
              label={t("termEnd")}
              hint={
                committee.suggested_term_end
                  ? t("termEndSuggested", { date: formatDate(committee.suggested_term_end) ?? "" })
                  : t("termEndNone")
              }
              name="term_end"
              defaultValue={committee.term_end ?? ""}
              error={errors.term_end}
            />
          </div>
          <SelectField
            label={t("listDocument")}
            hint={docs.problem ?? t("listDocumentHint")}
            name="list_document_id"
            defaultValue={committee.list_document?.id ?? ""}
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
 * One committee (FC-05; FR-CMT-006..FR-CMT-023): its chips, composition gaps against the
 * catalogue's hints, members (current and past) and meetings. "Print composition" prints the
 * members list on A4 (the meetings and controls are left out of the print).
 */
export function CommitteeDetailScreen({ committeeId }: { committeeId: string }) {
  const t = useTranslations("committees");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const tco = useTranslations("compliance");
  const api = useBffClient("staff");
  const router = useRouter();
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(COMMITTEES_READ);
  const manage = can(COMMITTEES_MANAGE);
  const [dialog, setDialog] = useState<"member" | "meeting" | "edit" | "dissolve" | null>(null);
  const [leaving, setLeaving] = useState<CommitteeMember | null>(null);
  const detail = useQuery({
    queryKey: COMMITTEE_KEYS.committee(committeeId),
    queryFn: () => fetchCommittee(api, committeeId),
    enabled: allowed,
    retry: false,
  });
  const overview = useQuery({
    queryKey: COMMITTEE_KEYS.list,
    queryFn: () => fetchCommittees(api),
    enabled: allowed && manage,
    retry: false,
  });
  const c = detail.data;
  const active = c?.status === "active";

  const header = (
    <PageHeader
      title={c?.display_name ?? t("title")}
      description={c && c.name ? c.kind_label : undefined}
      breadcrumb={[
        { label: tn("home"), href: "/" },
        { label: tco("title"), href: "/compliance" },
        { label: t("title"), href: "/compliance/committees" },
        { label: c?.display_name ?? t("title") },
      ]}
      actions={
        c ? (
          <span className="flex flex-wrap gap-2" data-print="hide">
            {manage && active ? (
              <Button variant="primary" onClick={() => setDialog("meeting")}>
                {t("recordMeeting")}
              </Button>
            ) : null}
            <Button variant="secondary" onClick={() => window.print()}>
              <Icon name="printer" className="size-4" />
              {t("printComposition")}
            </Button>
          </span>
        ) : undefined
      }
    />
  );
  if (!meLoaded || (allowed && detail.isPending)) {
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
  if (!c) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="danger" title={t("notFoundTitle")}>
          {t("notFoundBody")}
        </Alert>
      </div>
    );
  }

  const members = sortMembers(c.members);
  const memberColumns: ColumnV2<CommitteeMember>[] = [
    {
      key: "name",
      stack: "title",
      header: t("colName"),
      cell: (m) => (
        <span className="flex flex-col gap-0.5">
          <span className="font-semibold break-words text-ink">{m.display_name ?? "—"}</span>
          {m.staff_active === false ? (
            <span className="text-xs text-ink-muted">{t("staffLeftSchool")}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "role",
      header: t("colRole"),
      cell: (m) => <span className="text-sm">{m.role_label}</span>,
    },
    {
      key: "category",
      header: t("colCategory"),
      cell: (m) => <span className="text-sm">{t(`category.${m.category}`)}</span>,
    },
  ];
  if (c.kind_info.composition.asks_gender) {
    memberColumns.push({
      key: "woman",
      header: t("colWoman"),
      cell: (m) => (
        <span className="text-sm">
          {m.is_woman === null ? t("notRecorded") : m.is_woman ? t("yes") : t("no")}
        </span>
      ),
    });
  }
  if (manage) {
    memberColumns.push({
      key: "phone",
      header: t("colPhone"),
      cell: (m) => <span className="num text-sm whitespace-nowrap">{m.phone ?? ""}</span>,
    });
  }
  memberColumns.push({
    key: "dates",
    header: t("colSince"),
    cell: (m) => (
      <span className="num text-sm whitespace-nowrap">
        {formatDate(m.from_on)}
        {m.left_on ? ` – ${formatDate(m.left_on)}` : ""}
      </span>
    ),
  });
  if (manage && active) {
    memberColumns.push({
      key: "actions",
      header: t("colActions"),
      cell: (m) =>
        m.status === "active" ? (
          <span data-print="hide">
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setLeaving(m)}
              aria-label={t("leftAria", { name: m.display_name ?? "" })}
            >
              {t("markLeft")}
            </Button>
          </span>
        ) : (
          <Pill variant="tag">{t("left")}</Pill>
        ),
    });
  }

  const meetingColumns: ColumnV2<CommitteeMeeting>[] = [
    {
      key: "date",
      stack: "title",
      header: t("colDate"),
      cell: (m) => (
        <Link
          href={`/compliance/committees/${c.id}/meetings/${m.id}`}
          className="num font-semibold whitespace-nowrap text-primary underline-offset-4 hover:underline"
        >
          {formatDate(m.held_on)}
        </Link>
      ),
    },
    {
      key: "attendees",
      header: t("colAttendees"),
      numeric: true,
      cell: (m) => <span className="num text-sm">{m.attendees_count}</span>,
    },
    {
      key: "minutes",
      header: t("colMinutes"),
      cell: (m) => (
        <span className="text-sm">
          {[
            m.has_minutes_text ? t("minutesTyped") : null,
            m.minutes_document ? (m.minutes_document.title ?? t("documentHidden")) : null,
          ]
            .filter(Boolean)
            .join(" · ") || t("noMinutes")}
        </span>
      ),
    },
    {
      key: "actions",
      header: t("colOpenActions"),
      numeric: true,
      cell: (m) => <span className="num text-sm">{m.open_actions}</span>,
    },
  ];

  return (
    <div className="space-y-5">
      {header}
      <section
        className="space-y-3 rounded-lg border border-border bg-surface p-4"
        data-print="card"
      >
        <CommitteeChips committee={c} />
        <dl className="grid gap-3 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-ink-muted">{t("term")}</dt>
            <dd className="num">
              {formatDate(c.term_start)}
              {c.term_end ? ` – ${formatDate(c.term_end)}` : ` · ${t("noEnd")}`}
            </dd>
          </div>
          <div>
            <dt className="text-ink-muted">{t("activeMembers")}</dt>
            <dd className="num">{c.active_members}</dd>
          </div>
          <div>
            <dt className="text-ink-muted">{t("listDocument")}</dt>
            <dd className="break-anywhere">
              {c.list_document ? (
                <Link
                  href={`/documents/${c.list_document.id}`}
                  className="text-primary underline-offset-4 hover:underline"
                >
                  {c.list_document.title ?? t("documentHidden")}
                </Link>
              ) : (
                t("noListDocument")
              )}
            </dd>
          </div>
        </dl>
        {manage && active ? (
          <div className="flex flex-wrap gap-2" data-print="hide">
            <Button size="sm" variant="secondary" onClick={() => setDialog("edit")}>
              {t("editTerm")}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setDialog("dissolve")}>
              {t("dissolve")}
            </Button>
          </div>
        ) : null}
        {!active ? <Alert tone="info">{t("dissolvedNote")}</Alert> : null}
      </section>
      {c.issues.length > 0 ? (
        <Alert tone="warning" title={t("issuesTitle")}>
          <ul className="list-disc space-y-1 ps-5">
            {c.issues.map((issue, i) => (
              <li key={`${issue.code}-${issue.role ?? ""}-${i}`}>
                <IssueText issue={issue} />
              </li>
            ))}
          </ul>
        </Alert>
      ) : null}
      {(c.returns ?? []).map((item) => (
        <div key={item.kind} data-print="hide">
          <Alert
            tone={item.state === "overdue" || item.state === "due_soon" ? "warning" : "info"}
            title={t("returnTitle", { name: item.label })}
          >
            <p>
              {item.next_due ? t("returnDue", { date: formatDate(item.next_due) ?? "" }) : null}{" "}
              {item.last_done_on
                ? t("returnLast", { date: formatDate(item.last_done_on) ?? "" })
                : t("returnNever")}
            </p>
            <p>{item.note}</p>
            <Link href="/compliance/checks" className="underline underline-offset-4">
              {t("returnLog")}
            </Link>
          </Alert>
        </div>
      ))}
      <details className="rounded-lg border border-border bg-surface p-4 text-sm" data-print="hide">
        <summary className="cursor-pointer font-semibold text-ink">{t("aboutKind")}</summary>
        <div className="mt-2 space-y-1 text-ink-muted">
          <p>{c.kind_info.note}</p>
          {c.kind_info.applies_note ? <p>{c.kind_info.applies_note}</p> : null}
          <p className="break-words">{t("sourceLine", { source: c.kind_info.source })}</p>
          {!c.kind_info.verified ? <p>{t("unverifiedShort")}</p> : null}
        </div>
      </details>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-ink">{t("membersTitle")}</h2>
        {manage && active ? (
          <span data-print="hide">
            <Button size="sm" variant="secondary" onClick={() => setDialog("member")}>
              {t("addMember")}
            </Button>
          </span>
        ) : null}
      </div>
      <p className="hidden text-sm print:block">
        {t("printedOn", { date: formatDate(todayInIndia()) ?? "" })}
      </p>
      <DataTableV2
        id="committee-members"
        stacked
        caption={t("membersTitle")}
        captionHidden
        columns={memberColumns}
        state={toLoadable({ ...detail, data: members })}
        rowKey={(m) => m.id}
        emptyTitle={t("membersEmptyTitle")}
        emptyBody={t("membersEmptyBody")}
        onRetry={() => void detail.refetch()}
      />
      <div data-print="hide" className="space-y-3">
        <DataTableV2
          toolbar={<h2 className="text-lg font-semibold text-ink">{t("meetingsTitle")}</h2>}
          id="committee-meetings"
          stacked
          caption={t("meetingsTitle")}
          captionHidden
          columns={meetingColumns}
          state={toLoadable({ ...detail, data: c.meetings })}
          rowKey={(m) => m.id}
          emptyTitle={t("meetingsEmptyTitle")}
          emptyBody={t("meetingsEmptyBody")}
          onRetry={() => void detail.refetch()}
        />
      </div>
      {dialog === "member" && overview.data ? (
        <MemberDialog committee={c} overview={overview.data} onClose={() => setDialog(null)} />
      ) : null}
      {dialog === "meeting" ? (
        <MeetingDialog
          committee={c}
          today={overview.data?.today ?? todayInIndia()}
          onClose={(meeting) => {
            setDialog(null);
            if (meeting) router.push(`/compliance/committees/${c.id}/meetings/${meeting.id}`);
          }}
        />
      ) : null}
      {dialog === "edit" ? <EditDialog committee={c} onClose={() => setDialog(null)} /> : null}
      <ActionDialog
        open={dialog === "dissolve"}
        onOpenChange={(open) => {
          if (!open) setDialog(null);
        }}
        title={t("dissolveDialog.title")}
        description={c.display_name}
        confirmLabel={t("dissolveDialog.confirm")}
        confirmVariant="danger"
        consequence={t("dissolveDialog.consequence")}
        schema={z.object({})}
        invalidate={[COMMITTEE_KEYS.committee(c.id), COMMITTEE_KEYS.list]}
        errorNamespace="committees"
        submit={() => dissolveCommittee(api, c)}
      />
      <ActionDialog
        open={leaving !== null}
        onOpenChange={(open) => {
          if (!open) setLeaving(null);
        }}
        title={t("leftDialog.title")}
        description={leaving ? `${leaving.display_name ?? ""} · ${leaving.role_label}` : ""}
        confirmLabel={t("leftDialog.confirm")}
        consequence={t("leftDialog.consequence")}
        schema={z.object({ left_on: z.string().optional() })}
        invalidate={[COMMITTEE_KEYS.committee(c.id), COMMITTEE_KEYS.list]}
        errorNamespace="committees"
        submit={(data) => {
          if (!leaving) return Promise.reject(new Error("no member"));
          return removeMember(api, leaving, data.left_on?.trim() ? data.left_on : null);
        }}
      >
        {(errors) => (
          <DateField
            label={t("leftDialog.leftOn")}
            name="left_on"
            defaultValue={todayInIndia()}
            error={errors.left_on}
          />
        )}
      </ActionDialog>
    </div>
  );
}
