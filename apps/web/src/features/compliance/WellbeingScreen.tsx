"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button, ButtonLink, buttonClasses } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { StatCard } from "@/components/ui/StatCard";
import { toLoadable, useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { formList } from "@/lib/forms";
import * as z from "@/lib/zod";
import {
  COMPLIANCE_MANAGE,
  COMPLIANCE_READ,
  PRINT_HREFS,
  REFERRAL_MANAGE,
  WELLBEING_KEYS,
  addHelpline,
  addService,
  confirmDuty,
  confirmFormSchema,
  fetchWellbeing,
  markChecked,
  profileFormSchema,
  recordSession,
  removeService,
  removeSession,
  saveProfile,
  serviceFormSchema,
  sessionFormSchema,
  type Duty,
  type DutyState,
  type WellbeingOverview,
  type WellbeingService,
  type WellbeingSession,
} from "./wellbeing-data";

const STATE_VARIANTS: Record<DutyState, PillVariant> = {
  not_met: "negative",
  due_soon: "progress",
  met: "positive",
};

function DutyPill({ state }: { state: DutyState }) {
  const t = useTranslations("wellbeing.state");
  return (
    <Pill variant={STATE_VARIANTS[state]} icon={state === "not_met" ? "alert" : null}>
      {t(state)}
    </Pill>
  );
}

function PrintLink({ href, label }: { href: string; label: string }) {
  const t = useTranslations("wellbeing");
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={buttonClasses("secondary", "md")}
    >
      <Icon name="file" className="size-4" />
      {label}
      <span className="sr-only"> ({t("newTab")})</span>
    </a>
  );
}

/** Mental health policy, residential or not, the grievance contact (FR-WEL-006, FR-WEL-014). */
function ProfileDialog({ data, onClose }: { data: WellbeingOverview; onClose: () => void }) {
  const t = useTranslations("wellbeing.profile");
  const api = useBffClient("staff");
  const p = data.profile;
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={t("description")}
      confirmLabel={t("save")}
      schema={profileFormSchema}
      invalidate={[WELLBEING_KEYS.overview]}
      errorNamespace="wellbeing"
      errorSummary
      submit={(input) => saveProfile(api, p.version, input)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <SelectField
            label={t("policy")}
            hint={t("policyHint")}
            name="policy_id"
            defaultValue={p.policy?.id ?? ""}
            placeholder={t("noPolicy")}
            options={data.policies.map((x) => ({ value: x.id, label: x.title }))}
            error={errors.policy_id}
          />
          <SelectField
            label={t("grievance")}
            hint={t("grievanceHint")}
            name="grievance_membership_id"
            defaultValue={p.grievance_contact?.membership_id ?? ""}
            placeholder={t("nobody")}
            options={data.staff.map((m) => ({
              value: m.membership_id,
              label: m.display_name ?? m.membership_id,
            }))}
            error={errors.grievance_membership_id}
          />
          <SelectField
            label={t("residential")}
            hint={t("residentialHint")}
            name="residential"
            defaultValue={p.residential ? "yes" : "no"}
            options={[
              { value: "no", label: t("no") },
              { value: "yes", label: t("yes") },
            ]}
            error={errors.residential}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/** Add a counsellor, service, hospital or helpline (FR-WEL-007). */
function ServiceDialog({ data, onClose }: { data: WellbeingOverview; onClose: () => void }) {
  const t = useTranslations("wellbeing.service");
  const api = useBffClient("staff");
  const [kind, setKind] = useState("");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={t("description")}
      confirmLabel={t("add")}
      schema={serviceFormSchema}
      invalidate={[WELLBEING_KEYS.overview]}
      errorNamespace="wellbeing"
      errorSummary
      submit={(input, key) => addService(api, input, key)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <SelectField
            label={t("kind")}
            name="kind"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            placeholder={t("choose")}
            options={data.service_kinds.map((k) => ({ value: k.value, label: k.label }))}
            error={errors.kind}
            required
          />
          <TextField
            label={t("name")}
            hint={t("nameHint")}
            name="name"
            minLength={3}
            maxLength={120}
            error={errors.name}
            required
          />
          <TextField
            label={t("phone")}
            hint={t("phoneHint")}
            name="phone"
            inputMode="tel"
            autoComplete="off"
            maxLength={20}
            error={errors.phone}
            required={kind !== "in_house_counsellor" && kind !== "other" && kind !== ""}
          />
          {kind === "in_house_counsellor" ? (
            <SelectField
              label={t("member")}
              hint={t("memberHint")}
              name="membership_id"
              defaultValue=""
              placeholder={t("notStaff")}
              options={data.staff.map((m) => ({
                value: m.membership_id,
                label: m.display_name ?? m.membership_id,
              }))}
              error={errors.membership_id}
            />
          ) : null}
          <TextField
            label={t("verifiedOn")}
            hint={t("verifiedOnHint")}
            name="verified_on"
            type="date"
            max={data.today}
            defaultValue={data.today}
            error={errors.verified_on}
          />
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" name="display" className="mt-1 size-4 accent-primary" />
            <span>{t("display")}</span>
          </label>
        </div>
      )}
    </ActionDialog>
  );
}

/** Log a staff training or parent session (FR-WEL-011). */
function SessionDialog({
  data,
  audience,
  onClose,
}: {
  data: WellbeingOverview;
  audience: "staff" | "parents";
  onClose: () => void;
}) {
  const t = useTranslations("wellbeing.session");
  const api = useBffClient("staff");
  const [topic, setTopic] = useState(audience === "parents" ? "parent_sensitisation" : "");
  const staff = audience === "staff";
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={staff ? t("titleStaff") : t("titleParents")}
      description={staff ? t("descriptionStaff") : t("descriptionParents")}
      confirmLabel={t("record")}
      schema={sessionFormSchema}
      extra={(form) => ({
        audience,
        attendee_membership_ids: formList(form, "attendee_membership_ids"),
      })}
      invalidate={[WELLBEING_KEYS.overview]}
      errorNamespace="wellbeing"
      errorSummary
      submit={(input, key) => recordSession(api, input, key)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <SelectField
            label={t("topic")}
            name="topic"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder={t("choose")}
            options={data.topics.map((k) => ({ value: k.value, label: k.label }))}
            error={errors.topic}
            required
          />
          {topic === "other" ? (
            <TextField
              label={t("label")}
              name="label"
              minLength={3}
              maxLength={120}
              error={errors.label}
              required
            />
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField
              label={t("heldOn")}
              name="held_on"
              type="date"
              max={data.today}
              defaultValue={data.today}
              error={errors.held_on}
              required
            />
            <SelectField
              label={t("mode")}
              name="mode"
              defaultValue="in_person"
              options={[
                { value: "in_person", label: t("inPerson") },
                { value: "online", label: t("online") },
              ]}
              error={errors.mode}
            />
          </div>
          <TextField
            label={t("trainer")}
            hint={t("trainerHint")}
            name="trainer"
            minLength={3}
            maxLength={120}
            error={errors.trainer}
            required
          />
          {staff ? (
            <fieldset className="space-y-2" aria-describedby="wellbeing-attendees-hint">
              <legend className="text-sm font-semibold text-ink">{t("attendees")}</legend>
              <p id="wellbeing-attendees-hint" className="text-sm text-ink-muted">
                {t("attendeesHint")}
              </p>
              <div className="grid max-h-60 gap-2 overflow-y-auto sm:grid-cols-2">
                {data.staff.map((m) => (
                  <label key={m.membership_id} className="flex items-start gap-2 text-sm">
                    <input
                      type="checkbox"
                      name="attendee_membership_ids"
                      value={m.membership_id}
                      className="mt-1 size-4 accent-primary"
                    />
                    <span className="break-words">{m.display_name ?? m.membership_id}</span>
                  </label>
                ))}
              </div>
              {errors.attendee_membership_ids ? (
                <p className="text-sm text-danger-ink" role="alert">
                  {errors.attendee_membership_ids}
                </p>
              ) : null}
            </fieldset>
          ) : (
            <TextField
              label={t("parentsCount")}
              hint={t("parentsCountHint")}
              name="parents_count"
              inputMode="numeric"
              autoComplete="off"
              error={errors.parents_count}
            />
          )}
        </div>
      )}
    </ActionDialog>
  );
}

/** Confirm a duty SchoolOS cannot see (FR-WEL-016). */
function ConfirmDialog({
  duty,
  today,
  onClose,
}: {
  duty: Duty;
  today: string;
  onClose: () => void;
}) {
  const t = useTranslations("wellbeing.confirm");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={duty.label}
      confirmLabel={t("confirm")}
      schema={confirmFormSchema}
      invalidate={[WELLBEING_KEYS.overview]}
      errorNamespace="wellbeing"
      errorSummary
      submit={(input, key) => confirmDuty(api, duty.duty, input, key)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          {duty.note ? <p className="text-sm text-ink-muted">{duty.note}</p> : null}
          <TextField
            label={t("confirmedOn")}
            name="confirmed_on"
            type="date"
            max={today}
            defaultValue={today}
            error={errors.confirmed_on}
            required
          />
          <TextAreaField
            label={t("note")}
            hint={t("noteHint")}
            name="note"
            maxLength={300}
            rows={2}
            error={errors.note}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/**
 * "Student wellbeing guidelines" (Sukdeb Saha v. State of AP, 2025 INSC 893; FR-WEL-001..030):
 * each duty with its state and evidence, the counsellor and referral services, helplines,
 * staff training and parent sessions, and the print views for inspection. School-level only:
 * the per-student referral register is a separate restricted screen (ADR-0062).
 */
export function WellbeingScreen() {
  const t = useTranslations("wellbeing");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const tco = useTranslations("compliance");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(COMPLIANCE_READ);
  const manage = can(COMPLIANCE_MANAGE);
  const [dialog, setDialog] = useState<
    | { kind: "profile" }
    | { kind: "service" }
    | { kind: "session"; audience: "staff" | "parents" }
    | { kind: "confirm"; duty: Duty }
    | null
  >(null);
  const [removing, setRemoving] = useState<
    { kind: "service"; row: WellbeingService } | { kind: "session"; row: WellbeingSession } | null
  >(null);
  const overview = useQuery({
    queryKey: WELLBEING_KEYS.overview,
    queryFn: () => fetchWellbeing(api),
    enabled: allowed,
    retry: false,
  });
  const data = overview.data;
  const quick = useApiMutation(
    async (
      action:
        | { kind: "helpline"; name: string; phone: string }
        | { kind: "checked"; row: WellbeingService },
    ) => {
      if (!data) return;
      if (action.kind === "helpline") {
        await addHelpline(api, action, data.today, crypto.randomUUID());
      } else {
        await markChecked(api, action.row, data.today);
      }
      await queryClient.invalidateQueries({ queryKey: WELLBEING_KEYS.overview });
    },
  );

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
        allowed && data ? (
          <span className="flex flex-wrap gap-2">
            <PrintLink href={PRINT_HREFS.checklist} label={t("printChecklist")} />
            {can(REFERRAL_MANAGE) ? (
              <ButtonLink href="/compliance/wellbeing/referrals" variant="secondary">
                {t("referralsLink")}
              </ButtonLink>
            ) : null}
          </span>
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

  const dutyColumns: ColumnV2<Duty>[] = [
    {
      key: "duty",
      stack: "title",
      header: t("colDuty"),
      cell: (d) => (
        <span className="flex flex-col gap-0.5">
          <span className="font-semibold break-words text-ink">{d.label}</span>
          <span className="text-xs text-ink-muted">
            {t("guideline", { n: d.guideline })} · {t("fixBy", { who: d.fix_by })}
          </span>
        </span>
      ),
    },
    {
      key: "state",
      header: t("colState"),
      cell: (d) => (
        <span className="flex flex-col items-start gap-1">
          <DutyPill state={d.state} />
          {d.valid_until ? (
            <span className="num text-sm whitespace-nowrap">
              {t("until", { date: formatDate(d.valid_until) ?? "" })}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "evidence",
      header: t("colEvidence"),
      cell: (d) => <span className="text-sm break-words">{d.detail}</span>,
    },
  ];
  if (manage) {
    dutyColumns.push({
      key: "actions",
      header: t("colActions"),
      cell: (d) =>
        d.needs_confirmation ? (
          <Button
            size="sm"
            variant={d.state === "met" ? "secondary" : "primary"}
            onClick={() => setDialog({ kind: "confirm", duty: d })}
            aria-label={t("confirmAria", { name: d.label })}
          >
            {t("confirmButton")}
          </Button>
        ) : null,
    });
  }

  const serviceColumns: ColumnV2<WellbeingService>[] = [
    {
      key: "name",
      stack: "title",
      header: t("colService"),
      cell: (s) => (
        <span className="flex flex-col gap-0.5">
          <span className="font-semibold break-words text-ink">{s.name}</span>
          <span className="text-xs text-ink-muted">
            {s.kind_label}
            {s.counsellor?.display_name ? ` · ${s.counsellor.display_name}` : ""}
          </span>
        </span>
      ),
    },
    {
      key: "phone",
      header: t("colPhone"),
      cell: (s) => <span className="num text-sm whitespace-nowrap">{s.phone ?? ""}</span>,
    },
    {
      key: "checked",
      header: t("colChecked"),
      cell: (s) => (
        <span className="num text-sm whitespace-nowrap">
          {s.verified_on ? formatDate(s.verified_on) : t("notChecked")}
          {s.display ? ` · ${t("onNotice")}` : ""}
        </span>
      ),
    },
  ];
  if (manage) {
    serviceColumns.push({
      key: "actions",
      header: t("colActions"),
      cell: (s) => (
        <span className="flex flex-wrap gap-2">
          <Button
            size="sm"
            variant="secondary"
            disabled={quick.isPending}
            onClick={() => quick.mutate({ kind: "checked", row: s })}
            aria-label={t("checkedAria", { name: s.name })}
          >
            {t("checkedToday")}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setRemoving({ kind: "service", row: s })}
            aria-label={t("removeAria", { name: s.name })}
          >
            {t("remove")}
          </Button>
        </span>
      ),
    });
  }

  const sessionColumns: ColumnV2<WellbeingSession>[] = [
    {
      key: "date",
      header: t("colDate"),
      cell: (s) => <span className="num text-sm whitespace-nowrap">{formatDate(s.held_on)}</span>,
    },
    {
      key: "topic",
      stack: "title",
      header: t("colTopic"),
      cell: (s) => (
        <span className="flex flex-col gap-0.5">
          <span className="font-semibold break-words text-ink">{s.topic_label}</span>
          <span className="text-xs text-ink-muted">
            {s.audience === "staff" ? t("forStaff") : t("forParents")} · {s.trainer}
          </span>
        </span>
      ),
    },
    {
      key: "who",
      header: t("colAttended"),
      cell: (s) => (
        <span className="text-sm break-words">
          {s.audience === "staff"
            ? s.attendees
                .map((a) => a.display_name ?? "")
                .filter(Boolean)
                .join(", ") || t("people", { count: 0 })
            : t("people", { count: s.parents_count ?? 0 })}
        </span>
      ),
    },
  ];
  if (manage) {
    sessionColumns.push({
      key: "actions",
      header: t("colActions"),
      cell: (s) => (
        <Button
          size="sm"
          variant="ghost"
          onClick={() => setRemoving({ kind: "session", row: s })}
          aria-label={t("removeSessionAria", { date: formatDate(s.held_on) ?? "" })}
        >
          {t("remove")}
        </Button>
      ),
    });
  }

  const suggestions = data?.helplines.filter((h) => !h.added) ?? [];

  return (
    <div className="space-y-5">
      {header}
      {data ? (
        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <StatCard
            label={t("counts.notMet")}
            value={String(data.counts.not_met)}
            unavailableLabel=""
          />
          <StatCard
            label={t("counts.dueSoon")}
            value={String(data.counts.due_soon)}
            unavailableLabel=""
          />
          <StatCard
            label={t("counts.met", { total: data.counts.applicable })}
            value={String(data.counts.met)}
            unavailableLabel=""
          />
        </dl>
      ) : null}
      {data && !data.verified ? (
        <Alert tone="info" title={t("unverifiedTitle")}>
          {t("unverifiedBody")}
        </Alert>
      ) : null}
      {data ? (
        <section className="space-y-3" aria-labelledby="wellbeing-setup">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="wellbeing-setup" className="text-lg font-semibold text-ink">
              {t("setupTitle")}
            </h2>
            {manage ? (
              <Button variant="secondary" onClick={() => setDialog({ kind: "profile" })}>
                {t("editSetup")}
              </Button>
            ) : null}
          </div>
          <dl className="grid gap-2 text-sm sm:grid-cols-[14rem_1fr]">
            <dt className="text-ink-muted">{t("policy")}</dt>
            <dd className="break-words">
              {data.profile.policy
                ? t("policyLine", {
                    title: data.profile.policy.title,
                    date: formatDate(data.profile.policy.review_due) ?? "",
                  })
                : t("policyNone")}
            </dd>
            <dt className="text-ink-muted">{t("grievance")}</dt>
            <dd className="break-words">
              {data.profile.grievance_contact?.display_name ?? t("grievanceNone")}
            </dd>
            <dt className="text-ink-muted">{t("students")}</dt>
            <dd className="num">
              {t("studentsLine", { count: data.student_count, threshold: data.student_threshold })}
            </dd>
            <dt className="text-ink-muted">{t("training")}</dt>
            <dd className="num">
              {data.training.next_due
                ? t("trainingLine", {
                    count: data.training.sessions_last_year,
                    date: formatDate(data.training.next_due) ?? "",
                  })
                : t("trainingNone")}
            </dd>
          </dl>
          <div className="flex flex-wrap gap-2">
            <PrintLink href={PRINT_HREFS.template} label={t("printTemplate")} />
            <ButtonLink href="/compliance/policies" variant="ghost">
              {t("policiesLink")}
            </ButtonLink>
          </div>
        </section>
      ) : null}
      <h2 className="text-lg font-semibold text-ink">{t("dutiesTitle")}</h2>
      <DataTableV2
        id="wellbeing-duties"
        stacked
        caption={t("dutiesTitle")}
        captionHidden
        columns={dutyColumns}
        state={toLoadable({ ...overview, data: data?.duties })}
        rowKey={(d) => d.duty}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
        onRetry={() => void overview.refetch()}
      />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-ink">{t("servicesTitle")}</h2>
        <span className="flex flex-wrap gap-2">
          <PrintLink href={PRINT_HREFS.helplines} label={t("printNotice")} />
          {manage && data ? (
            <Button variant="secondary" onClick={() => setDialog({ kind: "service" })}>
              {t("addService")}
            </Button>
          ) : null}
        </span>
      </div>
      {manage && suggestions.length ? (
        <ul className="space-y-2" aria-label={t("suggestionsLabel")}>
          {suggestions.map((h) => (
            <li key={h.code} className="flex flex-wrap items-center gap-3 text-sm">
              <span className="break-words">
                {h.name} · <span className="num">{h.phone}</span>
                {h.verified ? "" : ` (${t("checkLocally")})`}
              </span>
              <Button
                size="sm"
                variant="secondary"
                disabled={quick.isPending}
                onClick={() => quick.mutate({ kind: "helpline", name: h.name, phone: h.phone })}
                aria-label={t("addHelplineAria", { name: h.name })}
              >
                {t("addHelpline")}
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      <ApiErrorAlert error={quick.error} namespace="wellbeing" />
      <DataTableV2
        id="wellbeing-services"
        stacked
        caption={t("servicesTitle")}
        captionHidden
        columns={serviceColumns}
        state={toLoadable({ ...overview, data: data?.services })}
        rowKey={(s) => s.id}
        emptyTitle={t("servicesEmptyTitle")}
        emptyBody={t("servicesEmptyBody")}
        onRetry={() => void overview.refetch()}
      />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-ink">{t("sessionsTitle")}</h2>
        {manage && data ? (
          <span className="flex flex-wrap gap-2">
            <Button
              variant="secondary"
              onClick={() => setDialog({ kind: "session", audience: "staff" })}
            >
              {t("logTraining")}
            </Button>
            <Button
              variant="secondary"
              onClick={() => setDialog({ kind: "session", audience: "parents" })}
            >
              {t("logParents")}
            </Button>
          </span>
        ) : null}
      </div>
      <DataTableV2
        id="wellbeing-sessions"
        stacked
        caption={t("sessionsTitle")}
        captionHidden
        columns={sessionColumns}
        state={toLoadable({ ...overview, data: data?.sessions })}
        rowKey={(s) => s.id}
        emptyTitle={t("sessionsEmptyTitle")}
        emptyBody={t("sessionsEmptyBody")}
        onRetry={() => void overview.refetch()}
      />
      {data && dialog?.kind === "profile" ? (
        <ProfileDialog data={data} onClose={() => setDialog(null)} />
      ) : null}
      {data && dialog?.kind === "service" ? (
        <ServiceDialog data={data} onClose={() => setDialog(null)} />
      ) : null}
      {data && dialog?.kind === "session" ? (
        <SessionDialog data={data} audience={dialog.audience} onClose={() => setDialog(null)} />
      ) : null}
      {data && dialog?.kind === "confirm" ? (
        <ConfirmDialog duty={dialog.duty} today={data.today} onClose={() => setDialog(null)} />
      ) : null}
      <ActionDialog
        open={removing !== null}
        onOpenChange={(open) => {
          if (!open) setRemoving(null);
        }}
        title={removing?.kind === "session" ? t("removeSession.title") : t("removeService.title")}
        description={
          removing?.kind === "service"
            ? removing.row.name
            : removing
              ? `${removing.row.topic_label} · ${formatDate(removing.row.held_on)}`
              : ""
        }
        confirmLabel={t("remove")}
        confirmVariant="danger"
        consequence={
          removing?.kind === "session"
            ? t("removeSession.consequence")
            : t("removeService.consequence")
        }
        schema={z.object({})}
        invalidate={[WELLBEING_KEYS.overview]}
        errorNamespace="wellbeing"
        submit={(): Promise<unknown> => {
          if (!removing) return Promise.reject(new Error("nothing chosen"));
          return removing.kind === "service"
            ? removeService(api, removing.row)
            : removeSession(api, removing.row);
        }}
      />
    </div>
  );
}
