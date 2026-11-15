"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { searchStudents, studentLabel } from "@/features/promotions/data";
import { toLoadable, useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import {
  REFERRAL_MANAGE,
  WELLBEING_KEYS,
  createReferral,
  fetchReferralSettings,
  fetchReferrals,
  followUpFormSchema,
  referralFormSchema,
  saveReferralSettings,
  settingsFormSchema,
  updateReferral,
  type Referral,
  type ReferralSettings,
  type ReferralStatus,
  type Referrals,
} from "./wellbeing-data";

const STATUS_VARIANTS: Record<ReferralStatus, PillVariant> = {
  open: "review",
  followed_up: "progress",
  closed: "tag",
};

/** The principal switches the register on and designates the counsellor (recent MFA). */
function SettingsDialog({
  settings,
  onClose,
}: {
  settings: ReferralSettings;
  onClose: () => void;
}) {
  const t = useTranslations("wellbeingReferrals.settings");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={t("description")}
      confirmLabel={t("save")}
      consequence={t("consequence")}
      schema={settingsFormSchema}
      invalidate={[WELLBEING_KEYS.settings, WELLBEING_KEYS.referralsAll]}
      errorNamespace="wellbeingReferrals"
      errorSummary
      submit={(input) => saveReferralSettings(api, settings.version, input)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              name="enabled"
              defaultChecked={settings.enabled}
              className="mt-1 size-4 accent-primary"
            />
            <span>{t("enabled")}</span>
          </label>
          <SelectField
            label={t("counsellor")}
            hint={t("counsellorHint")}
            name="counsellor_membership_id"
            defaultValue={settings.counsellor?.membership_id ?? ""}
            placeholder={t("nobody")}
            options={settings.staff.map((m) => ({
              value: m.membership_id,
              label: m.display_name ?? m.membership_id,
            }))}
            error={errors.counsellor_membership_id}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/** Record a referral: find the student, choose the service, dates and a short note. */
function ReferralDialog({ data, onClose }: { data: Referrals; onClose: () => void }) {
  const t = useTranslations("wellbeingReferrals.form");
  const tr = useTranslations("wellbeingReferrals");
  const api = useBffClient("staff");
  const [query, setQuery] = useState("");
  const [student, setStudent] = useState<{ id: string; label: string } | null>(null);
  const search = useApiMutation((q: string) => searchStudents(api, q));
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={t("description")}
      confirmLabel={t("record")}
      schema={referralFormSchema}
      extra={() => ({ student_id: student?.id ?? "" })}
      invalidate={[WELLBEING_KEYS.referralsAll]}
      errorNamespace="wellbeingReferrals"
      errorSummary
      submit={(input, key) => createReferral(api, input, key)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <Alert tone="info">{tr("privacyNote")}</Alert>
          <div className="flex flex-wrap items-end gap-3">
            <TextField
              label={t("student")}
              hint={t("studentHint")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  if (query.trim().length >= 2) search.mutate(query.trim());
                }
              }}
              error={errors.student_id}
            />
            <Button
              type="button"
              variant="secondary"
              disabled={query.trim().length < 2}
              onClick={() => search.mutate(query.trim())}
            >
              {t("find")}
            </Button>
          </div>
          <ApiErrorAlert error={search.error} />
          {search.data ? (
            <ul className="space-y-1" aria-label={t("results")}>
              {search.data.map((row) => {
                const label = studentLabel(row) ?? row.id;
                return (
                  <li key={row.id} className="flex flex-wrap items-center gap-3 text-sm">
                    <span className="break-words">
                      {label}
                      {row.class_section ? ` · ${row.class_section}` : ""}
                    </span>
                    <Button
                      type="button"
                      size="sm"
                      variant={student?.id === row.id ? "primary" : "ghost"}
                      onClick={() => setStudent({ id: row.id, label })}
                      aria-pressed={student?.id === row.id}
                    >
                      {t("choose", { name: label })}
                    </Button>
                  </li>
                );
              })}
            </ul>
          ) : null}
          {student ? (
            <p className="text-sm font-semibold">{t("chosen", { name: student.label })}</p>
          ) : null}
          <SelectField
            label={t("service")}
            hint={t("serviceHint")}
            name="service_id"
            defaultValue=""
            placeholder={t("chooseService")}
            options={data.services.map((s) => ({
              value: s.id,
              label: `${s.name} (${s.kind_label})`,
            }))}
            error={errors.service_id}
            required
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField
              label={t("referredOn")}
              name="referred_on"
              type="date"
              max={data.today}
              defaultValue={data.today}
              error={errors.referred_on}
              required
            />
            <TextField
              label={t("followUpOn")}
              name="follow_up_on"
              type="date"
              min={data.today}
              error={errors.follow_up_on}
            />
          </div>
          <TextAreaField
            label={t("note")}
            hint={t("noteHint", { max: data.note_max_chars })}
            name="note"
            maxLength={data.note_max_chars}
            rows={2}
            error={errors.note}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/** Record a follow-up or close the referral. */
function FollowUpDialog({ referral, onClose }: { referral: Referral; onClose: () => void }) {
  const t = useTranslations("wellbeingReferrals.followUp");
  const ts = useTranslations("wellbeingReferrals.status");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={referral.student.display_name ?? ""}
      confirmLabel={t("save")}
      schema={followUpFormSchema}
      invalidate={[WELLBEING_KEYS.referralsAll]}
      errorNamespace="wellbeingReferrals"
      errorSummary
      submit={(input) => updateReferral(api, referral, input)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <SelectField
            label={t("status")}
            hint={t("statusHint")}
            name="status"
            defaultValue={referral.status}
            options={(["open", "followed_up", "closed"] as const).map((s) => ({
              value: s,
              label: ts(s),
            }))}
            error={errors.status}
          />
          <TextField
            label={t("followUpOn")}
            name="follow_up_on"
            type="date"
            min={referral.referred_on}
            defaultValue={referral.follow_up_on ?? ""}
            error={errors.follow_up_on}
          />
          <TextAreaField
            label={t("note")}
            hint={t("noteHint")}
            name="note"
            maxLength={200}
            rows={2}
            defaultValue={referral.note ?? ""}
            error={errors.note}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/**
 * The student wellbeing referral register (ADR-0062; FR-WEL-031..040): restricted, only the
 * principal and the designated counsellor, only while the school has switched it on. Every
 * opening of the list is audited. Never printed, messaged or exported from here.
 */
export function ReferralsScreen() {
  const t = useTranslations("wellbeingReferrals");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const tw = useTranslations("wellbeing");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(REFERRAL_MANAGE);
  const [openOnly, setOpenOnly] = useState(true);
  const [dialog, setDialog] = useState<
    { kind: "settings" } | { kind: "new" } | { kind: "follow"; row: Referral } | null
  >(null);
  const settings = useQuery({
    queryKey: WELLBEING_KEYS.settings,
    queryFn: () => fetchReferralSettings(api),
    enabled: allowed,
    retry: false,
  });
  const usable = settings.data?.can_use === true;
  const list = useQuery({
    queryKey: WELLBEING_KEYS.referrals(openOnly),
    queryFn: () => fetchReferrals(api, openOnly),
    enabled: allowed && usable,
    retry: false,
  });
  const data = list.data;

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[
        { label: tn("home"), href: "/" },
        { label: tw("title"), href: "/compliance/wellbeing" },
        { label: t("title") },
      ]}
      actions={
        allowed && settings.data ? (
          <span className="flex flex-wrap gap-2">
            {settings.data.can_change ? (
              <Button variant="secondary" onClick={() => setDialog({ kind: "settings" })}>
                {t("settingsButton")}
              </Button>
            ) : null}
            {usable && data ? (
              <Button variant="primary" onClick={() => setDialog({ kind: "new" })}>
                {t("newButton")}
              </Button>
            ) : null}
          </span>
        ) : undefined
      }
    />
  );
  if (!meLoaded || (allowed && settings.isPending)) {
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
  if (settings.isError || !settings.data) {
    return (
      <div className="space-y-5">
        {header}
        <ApiErrorAlert error={settings.error} namespace="wellbeingReferrals" />
      </div>
    );
  }
  const s = settings.data;

  const columns: ColumnV2<Referral>[] = [
    {
      key: "student",
      stack: "title",
      header: t("colStudent"),
      cell: (r) => (
        <span className="flex flex-col gap-0.5">
          <span className="font-semibold break-words text-ink">
            {r.student.display_name ?? t("outOfReach")}
          </span>
          <span className="text-xs text-ink-muted">
            {[r.student.admission_no, r.student.class_section].filter(Boolean).join(" · ")}
          </span>
        </span>
      ),
    },
    {
      key: "service",
      header: t("colService"),
      cell: (r) => (
        <span className="text-sm break-words">
          {r.service ? `${r.service.name} (${r.service.kind_label})` : ""}
        </span>
      ),
    },
    {
      key: "dates",
      header: t("colDates"),
      cell: (r) => (
        <span className="num flex flex-col text-sm whitespace-nowrap">
          <span>{t("referredOn", { date: formatDate(r.referred_on) ?? "" })}</span>
          {r.follow_up_on ? (
            <span className={r.follow_up_due ? "font-semibold text-danger-ink" : undefined}>
              {t("followUpOn", { date: formatDate(r.follow_up_on) ?? "" })}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (r) => (
        <span className="flex flex-col items-start gap-1">
          <Pill variant={STATUS_VARIANTS[r.status]}>{t(`status.${r.status}`)}</Pill>
          {r.follow_up_due ? (
            <Pill variant="negative" icon="alert">
              {t("due")}
            </Pill>
          ) : null}
        </span>
      ),
    },
    {
      key: "note",
      header: t("colNote"),
      cell: (r) => <span className="text-sm break-words">{r.note}</span>,
    },
    {
      key: "actions",
      header: t("colActions"),
      cell: (r) =>
        r.status === "closed" ? null : (
          <Button
            size="sm"
            variant={r.follow_up_due ? "primary" : "secondary"}
            onClick={() => setDialog({ kind: "follow", row: r })}
            aria-label={t("followAria", { name: r.student.display_name ?? "" })}
          >
            {t("followButton")}
          </Button>
        ),
    },
  ];

  return (
    <div className="space-y-5">
      {header}
      <Alert tone="info" title={t("restrictedTitle")}>
        {t("restrictedBody")}
      </Alert>
      <p className="text-sm text-ink-muted">
        {s.enabled
          ? t("onLine", { name: s.counsellor?.display_name ?? t("noCounsellor") })
          : t("offLine")}
      </p>
      {!s.enabled ? (
        <Alert tone="warning" title={t("offTitle")}>
          {s.can_change ? t("offBodyPrincipal") : t("offBody")}
        </Alert>
      ) : null}
      {s.enabled && !s.can_use ? (
        <Alert tone="warning" title={t("notDesignatedTitle")}>
          {t("notDesignatedBody")}
        </Alert>
      ) : null}
      {usable ? (
        <>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={openOnly}
              onChange={(e) => setOpenOnly(e.target.checked)}
              className="size-4 accent-primary"
            />
            <span>{t("openOnly")}</span>
          </label>
          {data ? (
            <p className="num text-sm">
              {t("counts", {
                open: data.counts.open,
                followedUp: data.counts.followed_up,
                due: data.counts.follow_up_due,
              })}
            </p>
          ) : null}
          <DataTableV2
            id="wellbeing-referrals"
            stacked
            caption={t("title")}
            captionHidden
            columns={columns}
            state={toLoadable({ ...list, data: data?.items })}
            rowKey={(r) => r.id}
            emptyTitle={t("emptyTitle")}
            emptyBody={t("emptyBody")}
            onRetry={() => void list.refetch()}
          />
          {data ? (
            <p className="text-sm text-ink-muted">
              {t("retention", { days: data.retention_days_after_leaving })}
            </p>
          ) : null}
        </>
      ) : null}
      {dialog?.kind === "settings" ? (
        <SettingsDialog settings={s} onClose={() => setDialog(null)} />
      ) : null}
      {dialog?.kind === "new" && data ? (
        <ReferralDialog data={data} onClose={() => setDialog(null)} />
      ) : null}
      {dialog?.kind === "follow" ? (
        <FollowUpDialog referral={dialog.row} onClose={() => setDialog(null)} />
      ) : null}
    </div>
  );
}
