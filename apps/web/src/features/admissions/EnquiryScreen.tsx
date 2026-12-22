"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { DateField } from "@/components/form/DateField";
import { setInputValue } from "@/components/form/form-value";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { SelectField, type SelectOption } from "@/components/ui/Select";
import { Timeline, type TimelineItem } from "@/components/ui/Timeline";
import { Toggle } from "@/components/ui/Toggle";
import { Link } from "@/i18n/navigation";
import { useSchoolDays } from "@/features/school-calendar/days";
import type { Locale } from "@/i18n/routing";
import { ApiError, useBffClient } from "@/lib/bff/query";
import { cn } from "@/lib/cn";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { todayInIndia } from "@/lib/days";
import { formatDate, formatDateTime, formatInr } from "@/lib/format";
import * as z from "@/lib/zod";
import {
  ADMISSIONS_ADMIT,
  ADMISSIONS_KEYS,
  ADMIT_INVALIDATES,
  APPOINTMENT_STAGES,
  CALL_OUTCOMES,
  COUNTER_MODES,
  GENDERS,
  LOST_REASONS,
  MOVE_STAGES,
  RELATIONSHIPS,
  SOURCES,
  admit,
  fetchAdmitPreview,
  fetchEnquiry,
  fetchOverview,
  logCall,
  markDuplicate,
  moveStage,
  sendConfirmation,
  updateEnquiry,
  type AdmitResult,
  type EnquiryDetail,
  type Overview,
  type Stage,
} from "./data";
import { admitSchema, callSchema, enquirySchema, stageSchema } from "./schemas";
import {
  AdmissionsHeader,
  FollowUpPill,
  HiddenNotice,
  Loading,
  NoPermission,
  StagePill,
  isHidden,
  useAdmissionsCan,
} from "./parts";

type MessageStatus = "queued" | "skipped" | "sent" | "delivered" | "read" | "failed";
type Dialog = "edit" | "stage" | "call" | "confirm" | "admit" | { duplicateOf: string } | null;

/** `2026-11-20T04:30:00Z` → `2026-11-20T10:00` for a datetime-local field (IST). */
function istInput(value: string | null): string {
  if (!value) return "";
  const date = new Date(new Date(value).getTime() + 330 * 60_000);
  return date.toISOString().slice(0, 16);
}

function Detail({
  label,
  children,
  wide = false,
}: {
  label: string;
  children: React.ReactNode;
  wide?: boolean;
}) {
  return (
    <div className={cn("min-w-0", wide && "sm:col-span-2")}>
      <dt className="text-xs font-semibold text-ink-muted">{label}</dt>
      <dd className="mt-0.5 text-sm break-words text-ink">{children}</dd>
    </div>
  );
}

/**
 * The lists offer this year's classes, years and staff; an older enquiry can have one that is
 * no longer offered. Without its own option the box showed the first one, and saving any other
 * field changed the class or year, or took the enquiry away from its person.
 */
function withOwn(
  options: SelectOption[],
  value: string | null | undefined,
  label: string | null | undefined,
): SelectOption[] {
  return !value || options.some((option) => option.value === value)
    ? options
    : [{ value, label: label ?? "—" }, ...options];
}

function EditDialog({
  enquiry,
  overview,
  onClose,
}: {
  enquiry: EnquiryDetail;
  overview: Overview;
  onClose: () => void;
}) {
  const t = useTranslations("admissions.entry");
  const td = useTranslations("admissions.detail");
  const ts = useTranslations("admissions.source");
  const schoolDays = useSchoolDays();
  const api = useBffClient("staff");
  const assignedLeft =
    enquiry.assigned != null &&
    !overview.staff.some((m) => m.membership_id === enquiry.assigned?.membership_id);
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={td("editTitle", { name: enquiry.child_first_name })}
      description={td("editDescription")}
      confirmLabel={td("saveChanges")}
      schema={enquirySchema}
      invalidate={[ADMISSIONS_KEYS.all]}
      errorNamespace="admissions"
      errorSummary
      submit={(data) => updateEnquiry(api, enquiry, data)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            label={t("childFirstName")}
            name="child_first_name"
            maxLength={60}
            defaultValue={enquiry.child_first_name}
            required
            error={errors.child_first_name}
          />
          <SelectField
            label={t("class")}
            name="class_id"
            defaultValue={enquiry.class_id}
            options={withOwn(
              overview.classes.map((c) => ({ value: c.class_id, label: c.class_label })),
              enquiry.class_id,
              enquiry.class_label,
            )}
            required
            error={errors.class_id}
          />
          <TextField
            label={t("guardianName")}
            name="guardian_name"
            maxLength={120}
            defaultValue={enquiry.guardian_name ?? ""}
            required
            error={errors.guardian_name}
          />
          <TextField
            label={t("phone")}
            hint={td("phoneChangeHint")}
            name="phone"
            type="tel"
            maxLength={20}
            defaultValue={enquiry.phone ?? ""}
            error={errors.phone}
          />
          <SelectField
            label={t("source")}
            name="source"
            defaultValue={enquiry.source}
            options={SOURCES.map((s) => ({ value: s, label: ts(s) }))}
            required
            error={errors.source}
          />
          <SelectField
            label={t("year")}
            name="academic_year_id"
            defaultValue={enquiry.academic_year_id}
            options={withOwn(
              overview.years.map((y) => ({ value: y.id, label: y.label })),
              enquiry.academic_year_id,
              enquiry.year_label,
            )}
            required
            error={errors.academic_year_id}
          />
          <DateField
            label={t("followUp")}
            name="next_follow_up_on"
            defaultValue={enquiry.next_follow_up_on ?? ""}
            error={errors.next_follow_up_on}
            {...schoolDays}
          />
          <SelectField
            label={t("assigned")}
            name="assigned_membership_id"
            defaultValue={enquiry.assigned?.membership_id ?? ""}
            placeholder={t("unassigned")}
            options={withOwn(
              overview.staff.map((m) => ({
                value: m.membership_id,
                label: m.display_name ?? m.membership_id,
              })),
              enquiry.assigned?.membership_id,
              // Not among the people who can be chosen: they left, or no longer work here on
              // admissions. Kept as it is until someone else is chosen (FR-UX-ERR-008).
              t("assignedLeft", { name: enquiry.assigned?.display_name ?? t("assignedSomeone") }),
            )}
            hint={assignedLeft ? t("assignedLeftHint") : undefined}
            error={errors.assigned_membership_id}
          />
          <TextAreaField
            label={t("notes")}
            hint={t("notesHint")}
            name="notes"
            rows={3}
            maxLength={500}
            defaultValue={enquiry.notes ?? ""}
            error={errors.notes}
            className="sm:col-span-2"
          />
          <input
            type="hidden"
            name="sibling_guardian_id"
            value={enquiry.sibling_guardian_id ?? ""}
          />
          <div className="sm:col-span-2">
            <Toggle
              name="whatsapp_agreed"
              label={t("whatsapp")}
              description={t("whatsappHint")}
              defaultChecked={enquiry.whatsapp_agreed}
            />
          </div>
        </div>
      )}
    </ActionDialog>
  );
}

function StageDialog({ enquiry, onClose }: { enquiry: EnquiryDetail; onClose: () => void }) {
  const t = useTranslations("admissions.stageDialog");
  const tst = useTranslations("admissions.stage");
  const tl = useTranslations("admissions.lost");
  const schoolDays = useSchoolDays();
  const api = useBffClient("staff");
  const [stage, setStage] = useState<Stage>(
    enquiry.stage === "closed_lost" ? "contacted" : enquiry.stage,
  );
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title", { name: enquiry.child_first_name })}
      description={t("description")}
      confirmLabel={t("confirm")}
      schema={stageSchema}
      invalidate={[ADMISSIONS_KEYS.all]}
      errorNamespace="admissions"
      submit={(data) => moveStage(api, enquiry, data)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <SelectField
            label={t("stage")}
            name="stage"
            value={stage}
            onChange={(event) => setStage(event.target.value as Stage)}
            options={MOVE_STAGES.map((s) => ({ value: s, label: tst(s) }))}
            required
            error={errors.stage}
          />
          {APPOINTMENT_STAGES.includes(stage) ? (
            <TextField
              label={t("appointment")}
              hint={t("appointmentHint")}
              name="appointment_at"
              type="datetime-local"
              defaultValue={istInput(enquiry.appointment_at)}
              required
              error={errors.appointment_at}
            />
          ) : (
            <input type="hidden" name="appointment_at" value="" />
          )}
          {stage === "closed_lost" ? (
            <SelectField
              label={t("lostReason")}
              name="lost_reason"
              placeholder={t("choose")}
              options={LOST_REASONS.map((r) => ({ value: r, label: tl(r) }))}
              required
              error={errors.lost_reason}
            />
          ) : (
            <input type="hidden" name="lost_reason" value="" />
          )}
          {stage === "closed_lost" ? (
            <input type="hidden" name="next_follow_up_on" value="" />
          ) : (
            <DateField
              label={t("followUp")}
              name="next_follow_up_on"
              defaultValue={enquiry.next_follow_up_on ?? ""}
              error={errors.next_follow_up_on}
              {...schoolDays}
            />
          )}
          <TextAreaField
            label={t("note")}
            name="note"
            rows={2}
            maxLength={300}
            error={errors.note}
          />
        </div>
      )}
    </ActionDialog>
  );
}

function CallDialog({ enquiry, onClose }: { enquiry: EnquiryDetail; onClose: () => void }) {
  const t = useTranslations("admissions.callDialog");
  const to = useTranslations("admissions.outcome");
  const schoolDays = useSchoolDays();
  const api = useBffClient("staff");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title", { name: enquiry.child_first_name })}
      description={enquiry.phone ? t("description", { phone: enquiry.phone }) : t("noPhone")}
      confirmLabel={t("confirm")}
      schema={callSchema}
      invalidate={[ADMISSIONS_KEYS.all]}
      errorNamespace="admissions"
      submit={(data) => logCall(api, enquiry, data)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <SelectField
            label={t("outcome")}
            name="outcome"
            placeholder={t("choose")}
            options={CALL_OUTCOMES.map((o) => ({ value: o, label: to(o) }))}
            required
            error={errors.outcome}
          />
          <DateField
            label={t("followUp")}
            hint={t("followUpHint")}
            name="next_follow_up_on"
            error={errors.next_follow_up_on}
            {...schoolDays}
          />
          <TextAreaField
            label={t("note")}
            name="note"
            rows={2}
            maxLength={300}
            error={errors.note}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/**
 * FR-FIT-016: the person who enquired is nearly always the father or the mother, so choosing who
 * writes their name in the register's box too, for the office to check against the register. A
 * name typed there is never replaced; one put there by mistake goes when the choice changes.
 */
function nameTheParent(
  form: HTMLFormElement | null,
  who: string,
  preview: { guardian_name?: string | null; sibling?: { guardian_name: string | null } | null },
) {
  const name = preview.sibling?.guardian_name ?? preview.guardian_name ?? "";
  for (const parent of ["father", "mother"]) {
    const box = form?.elements.namedItem(`${parent}_name`);
    if (!(box instanceof HTMLInputElement) || !name) continue;
    if (parent === who && box.value.trim() === "") setInputValue(box, name);
    else if (parent !== who && box.value === name) setInputValue(box, "");
  }
}

function AdmitDialog({ enquiry, onClose }: { enquiry: EnquiryDetail; onClose: () => void }) {
  const t = useTranslations("admissions.admit");
  const tr = useTranslations("admissions.relationship");
  const tg = useTranslations("admissions.gender");
  const tm = useTranslations("admissions.mode");
  const api = useBffClient("staff");
  const locale = useLocale() as Locale;
  const [takeFee, setTakeFee] = useState(false);
  const [mode, setMode] = useState<string>("cash");
  const [today] = useState(todayInIndia);
  const tc = useTranslations("fees.counter");
  const tf = useTranslations("errors.field");
  const [result, setResult] = useState<AdmitResult | null>(null);
  const access = useAdmissionsCan();
  const preview = useQuery({
    queryKey: ADMISSIONS_KEYS.preview(enquiry.id),
    queryFn: () => fetchAdmitPreview(api, enquiry.id),
    retry: false,
  });
  const p = preview.data;
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title", { name: enquiry.child_first_name })}
      description={t("description")}
      confirmLabel={t("confirm")}
      confirmDisabled={!p}
      consequence={t("consequence")}
      schema={admitSchema}
      invalidate={ADMIT_INVALIDATES}
      // The fee is the counter's: its refusals (day closed, UTR used) have their own words.
      errorNamespace={["admissions", "fees"]}
      errorSummary
      submit={(data, key) => admit(api, enquiry, data, key)}
      onSuccess={(done) => setResult(done)}
      renderResult={(done, close) => (
        <div className="space-y-4">
          <Alert tone="success" title={t("doneTitle", { name: enquiry.child_first_name })}>
            {done.receipt_number && done.receipt_amount
              ? t("doneReceipt", {
                  number: done.receipt_number,
                  amount: formatInr(done.receipt_amount, locale) ?? "",
                })
              : t("doneBody")}
          </Alert>
          <div className="flex flex-wrap gap-2">
            {/* FR-ENQ-043: only for roles that can read the student record. */}
            {access.student ? (
              <ButtonLink href={`/students/${done.student_id}`} variant="primary">
                {t("openStudent")}
              </ButtonLink>
            ) : null}
            {/* FR-ENQ-029: the admission fee receipt, which leads on to the new fee account. */}
            {done.receipt_id && access.receipt ? (
              <ButtonLink href={`/fees/receipts/${done.receipt_id}`} variant="secondary">
                {t("openReceipt")}
              </ButtonLink>
            ) : null}
            <Button variant="secondary" onClick={close}>
              {t("close")}
            </Button>
          </div>
        </div>
      )}
    >
      {(errors) =>
        !p ? (
          preview.error ? (
            <ApiErrorAlert error={preview.error} namespace="admissions" />
          ) : (
            <Loading />
          )
        ) : (
          <div className="space-y-4">
            {result ? null : (
              <p className="text-sm text-ink-muted">
                {p.seats_remaining === null
                  ? t("noSeatLimit")
                  : t("seatsRemaining", { count: p.seats_remaining })}
              </p>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <TextField
                label={t("fullName")}
                hint={t("fullNameHint")}
                name="full_name"
                maxLength={120}
                defaultValue={enquiry.child_first_name}
                required
                error={errors.full_name}
                className="sm:col-span-2"
              />
              <TextField
                label={t("admissionNo")}
                hint={p.proposed_admission_no ? t("admissionNoHint") : t("admissionNoFirst")}
                name="admission_no"
                maxLength={32}
                defaultValue={p.proposed_admission_no ?? ""}
                required
                error={errors.admission_no}
              />
              <DateField
                label={t("admissionDate")}
                name="admission_date"
                defaultValue={today}
                required
                error={errors.admission_date}
              />
              <DateField label={t("dob")} name="date_of_birth" error={errors.date_of_birth} />
              <SelectField
                label={t("gender")}
                name="gender"
                placeholder={t("notGiven")}
                options={GENDERS.map((g) => ({ value: g, label: tg(g) }))}
                error={errors.gender}
              />
              <SelectField
                label={t("section")}
                name="section_id"
                placeholder={t("noSection")}
                options={p.sections.map((s) => ({ value: s.id, label: s.name }))}
                error={errors.section_id && takeFee ? tf("section_required") : errors.section_id}
              />
              <TextField label={t("rollNo")} name="roll_no" maxLength={16} error={errors.roll_no} />
              <SelectField
                label={t("relationship")}
                name="relationship"
                placeholder={t("chooseRelationship")}
                options={RELATIONSHIPS.map((r) => ({ value: r, label: tr(r) }))}
                required
                onChange={(event) =>
                  nameTheParent(event.currentTarget.form, event.currentTarget.value, p)
                }
                error={errors.relationship}
              />
            </div>
            {p.sibling ? (
              <Toggle
                name="link_sibling_guardian"
                label={t("linkSibling", { guardian: p.sibling.guardian_name ?? "" })}
                description={t("linkSiblingHint")}
                defaultChecked
              />
            ) : (
              <p className="text-sm text-ink-muted">
                {t("newGuardian", { guardian: p.guardian_name ?? "" })}
              </p>
            )}
            {/* FR-ENQ-041: the parents' names from the register, so the TC is not blocked. */}
            <fieldset className="space-y-3 rounded-md border border-border-soft p-3">
              <legend className="px-1 text-sm font-semibold text-ink">{t("parentsLegend")}</legend>
              <p className="text-xs text-ink-muted">{t("parentsHint")}</p>
              <div className="grid gap-3 sm:grid-cols-3">
                <TextField
                  label={t("fatherName")}
                  name="father_name"
                  maxLength={120}
                  autoComplete="off"
                  error={errors.father_name}
                />
                <TextField
                  label={t("motherName")}
                  name="mother_name"
                  maxLength={120}
                  autoComplete="off"
                  error={errors.mother_name}
                />
                <TextField
                  label={t("otherGuardianName")}
                  name="guardian_name"
                  maxLength={120}
                  autoComplete="off"
                  error={errors.guardian_name}
                />
              </div>
            </fieldset>
            {p.fees_on && p.can_collect_fee && p.plans.length ? (
              <fieldset className="space-y-3 rounded-md border border-border-soft p-3">
                <legend className="px-1 text-sm font-semibold text-ink">{t("feeLegend")}</legend>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    name="take_fee"
                    className="size-4"
                    checked={takeFee}
                    onChange={(event) => setTakeFee(event.target.checked)}
                  />
                  {t("takeFee")}
                </label>
                {takeFee ? (
                  <div className="grid gap-3 sm:grid-cols-3">
                    <SelectField
                      label={t("plan")}
                      name="plan_id"
                      options={p.plans.map((plan) => ({ value: plan.id, label: plan.name }))}
                      required
                      error={errors.plan_id}
                    />
                    <TextField
                      label={t("amount")}
                      name="amount"
                      inputMode="decimal"
                      maxLength={15}
                      required
                      error={errors.amount}
                    />
                    <SelectField
                      label={t("mode")}
                      name="mode"
                      value={mode}
                      onChange={(event) => setMode(event.target.value)}
                      options={COUNTER_MODES.map((m) => ({ value: m, label: tm(m) }))}
                      error={errors.mode}
                    />
                    {mode === "cheque" ? (
                      <>
                        <TextField
                          label={tc("chequeNumber")}
                          name="cheque_number"
                          inputMode="numeric"
                          maxLength={6}
                          error={errors.cheque_number ? tc("errors.chequeNumber") : undefined}
                        />
                        <TextField
                          label={tc("bankName")}
                          name="bank_name"
                          maxLength={80}
                          error={errors.bank_name}
                        />
                        <DateField
                          label={tc("chequeDate")}
                          name="cheque_date"
                          error={errors.cheque_date}
                        />
                      </>
                    ) : null}
                    {mode === "bank_transfer" ? (
                      <TextField
                        label={tc("reference")}
                        hint={tc("referenceHint")}
                        name="reference"
                        maxLength={22}
                        error={errors.reference ? tc("errors.reference") : undefined}
                        className="sm:col-span-2"
                      />
                    ) : null}
                    {mode === "upi_qr" ? (
                      <TextField
                        label={tc("utr")}
                        hint={tc("utrHint")}
                        name="utr"
                        inputMode="numeric"
                        maxLength={12}
                        autoComplete="off"
                        error={errors.utr ? tc("errors.utr") : undefined}
                        className="sm:col-span-2"
                      />
                    ) : null}
                  </div>
                ) : null}
                <p className="text-xs text-ink-muted">{t("feeHint")}</p>
              </fieldset>
            ) : p.fees_on ? (
              <p className="text-sm text-ink-muted">{t("feeElsewhere")}</p>
            ) : null}
          </div>
        )
      }
    </ActionDialog>
  );
}

/**
 * One enquiry (FR-ENQ-004..FR-ENQ-030): the family's details, the timeline, look-alike
 * enquiries and a sibling suggestion, and the next steps: log a call, move the stage, send the
 * WhatsApp appointment confirmation, admit.
 */
export function EnquiryScreen({ enquiryId }: { enquiryId: string }) {
  const t = useTranslations("admissions.detail");
  const ta = useTranslations("admissions");
  const tt = useTranslations("admissions.timeline");
  const tst = useTranslations("admissions.stage");
  const to = useTranslations("admissions.outcome");
  const tl = useTranslations("admissions.lost");
  const api = useBffClient("staff");
  const access = useAdmissionsCan();
  const canAdmit = useStaffCan()(ADMISSIONS_ADMIT);
  const meLoaded = useStaffMe() !== undefined;
  const [dialog, setDialog] = useState<Dialog>(null);
  const detail = useQuery({
    queryKey: ADMISSIONS_KEYS.enquiry(enquiryId),
    queryFn: () => fetchEnquiry(api, enquiryId),
    enabled: access.read,
    retry: false,
  });
  const overview = useQuery({
    queryKey: ADMISSIONS_KEYS.overview(null),
    queryFn: () => fetchOverview(api, null),
    enabled: access.read,
    retry: false,
  });
  const e = detail.data;
  const header = (
    <AdmissionsHeader
      title={e?.child_first_name ?? t("title")}
      crumbs={[{ label: e?.child_first_name ?? t("title") }]}
      sticky={Boolean(e)}
      actions={
        // A role may hold admissions.admit without admissions.manage (FR-UX-ERR-007).
        e && (access.manage || canAdmit) && e.stage !== "admitted" ? (
          <span className="flex flex-wrap gap-2">
            {access.manage ? (
              <>
                <Button variant="primary" onClick={() => setDialog("call")}>
                  {t("logCall")}
                </Button>
                <Button variant="secondary" onClick={() => setDialog("stage")}>
                  {t("moveStage")}
                </Button>
                <Button variant="secondary" onClick={() => setDialog("edit")}>
                  {t("edit")}
                </Button>
              </>
            ) : null}
            {canAdmit && e.stage !== "closed_lost" ? (
              <Button
                variant={access.manage ? "secondary" : "primary"}
                onClick={() => setDialog("admit")}
              >
                {t("admit")}
              </Button>
            ) : null}
          </span>
        ) : undefined
      }
    />
  );
  if (!meLoaded || (access.read && detail.isPending)) {
    return (
      <div className="space-y-5">
        {header}
        <Loading />
      </div>
    );
  }
  if (!access.read) {
    return (
      <div className="space-y-5">
        {header}
        <NoPermission />
      </div>
    );
  }
  if (isHidden(detail.error)) {
    return (
      <div className="space-y-5">
        {header}
        <HiddenNotice />
      </div>
    );
  }
  if (!e) {
    const missing = detail.error instanceof ApiError && detail.error.status === 404;
    return (
      <div className="space-y-5">
        {header}
        {missing ? (
          <Alert tone="warning" title={t("notFoundTitle")}>
            {t("notFoundBody")}
          </Alert>
        ) : (
          <ApiErrorAlert error={detail.error} />
        )}
      </div>
    );
  }

  const timeline: TimelineItem[] = e.timeline.map((ev) => ({
    id: ev.id,
    title:
      ev.kind === "stage_changed"
        ? tt("stageChanged", { to: ev.to_stage ? tst(ev.to_stage) : "" })
        : ev.kind === "call_logged"
          ? tt("callLogged", { outcome: ev.call_outcome ? to(ev.call_outcome) : "" })
          : tt(ev.kind),
    time: formatDateTime(ev.created_at) ?? undefined,
    body: (
      <>
        {ev.note ? <span className="block break-words">{ev.note}</span> : null}
        {ev.appointment_at ? (
          <span className="block">
            {t("appointmentOn", { at: formatDateTime(ev.appointment_at) ?? "" })}
          </span>
        ) : null}
        {ev.fields.length ? (
          <span className="block">{t("fieldsChanged", { count: ev.fields.length })}</span>
        ) : null}
        {ev.actor_name ? (
          <span className="block text-xs">{t("by", { name: ev.actor_name })}</span>
        ) : null}
      </>
    ),
    chips: ev.message_status ? (
      <Pill variant="tag">{tt(`message.${ev.message_status as MessageStatus}`)}</Pill>
    ) : undefined,
  }));

  return (
    <div className="space-y-5">
      {header}
      <div className="flex flex-wrap items-center gap-2">
        <StagePill stage={e.stage} />
        <FollowUpPill state={e.follow_up_state} />
        {e.lost_reason ? <span className="text-sm text-ink-muted">{tl(e.lost_reason)}</span> : null}
        {e.student_id && access.student ? (
          <Link href={`/students/${e.student_id}`} className="text-sm text-primary underline">
            {t("openStudent")}
          </Link>
        ) : null}
        {e.fee_receipt_id && access.receipt ? (
          <Link
            href={`/fees/receipts/${e.fee_receipt_id}`}
            className="text-sm text-primary underline"
          >
            {t("openReceipt")}
          </Link>
        ) : null}
      </div>
      {e.contact_cleared ? (
        <Alert tone="info" title={t("clearedTitle")}>
          {t("clearedBody")}
        </Alert>
      ) : null}
      <div className="grid gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          <Card>
            <h2 className="text-base font-semibold text-ink">{t("familyTitle")}</h2>
            <dl className="mt-3 grid gap-4 sm:grid-cols-2">
              <Detail label={t("child")}>
                {[e.child_first_name, e.class_label, e.year_label].filter(Boolean).join(" · ")}
              </Detail>
              <Detail label={t("guardian")}>{e.guardian_name ?? "—"}</Detail>
              <Detail label={t("phone")}>
                {e.phone ? (
                  <a href={`tel:${e.phone}`} className="num text-primary underline">
                    {e.phone}
                  </a>
                ) : (
                  "—"
                )}
              </Detail>
              <Detail label={t("source")}>{ta(`source.${e.source}`)}</Detail>
              <Detail label={t("assigned")}>{e.assigned?.display_name ?? t("unassigned")}</Detail>
              <Detail label={t("followUp")}>
                {e.next_follow_up_on ? formatDate(e.next_follow_up_on) : t("noFollowUp")}
              </Detail>
              <Detail label={t("appointment")}>
                {e.appointment_at
                  ? t("appointmentValue", {
                      kind: e.appointment_kind ?? "visit",
                      at: formatDateTime(e.appointment_at) ?? "",
                    })
                  : t("noAppointment")}
              </Detail>
              <Detail label={t("whatsapp")}>
                {e.whatsapp_agreed
                  ? t("whatsappAgreed", {
                      name: e.whatsapp_agreed_by_name ?? "",
                      date: formatDate(e.whatsapp_agreed_at) ?? "",
                    })
                  : t("whatsappNo")}
              </Detail>
              {e.notes ? (
                <Detail label={t("notes")} wide>
                  {e.notes}
                </Detail>
              ) : null}
            </dl>
            {access.manage && e.stage !== "admitted" ? (
              <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-border-soft pt-4">
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={!e.can_send_confirmation}
                  onClick={() => setDialog("confirm")}
                >
                  {t("sendConfirmation")}
                </Button>
                <span className="text-xs text-ink-muted">
                  {e.can_send_confirmation ? t("confirmationReady") : t("confirmationNotReady")}
                </span>
              </div>
            ) : null}
          </Card>
          <Card>
            <h2 className="text-base font-semibold text-ink">{t("timelineTitle")}</h2>
            <Timeline label={t("timelineTitle")} items={timeline} className="mt-4" />
          </Card>
        </div>
        <div className="space-y-5">
          <Card>
            <h2 className="text-base font-semibold text-ink">{t("duplicatesTitle")}</h2>
            {e.duplicates.length ? (
              <ul className="mt-3 space-y-3">
                {e.duplicates.map((d) => (
                  <li key={d.id} className="text-sm">
                    <Link
                      href={`/admissions/enquiries/${d.id}`}
                      className="font-semibold text-primary underline"
                    >
                      {d.child_first_name}
                    </Link>
                    <span className="block text-ink-muted">
                      {t("duplicateMeta", {
                        klass: d.class_label ?? "",
                        reason: d.reason,
                        date: formatDate(d.created_at) ?? "",
                      })}
                    </span>
                    {access.manage && e.stage !== "admitted" && e.stage !== "closed_lost" ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setDialog({ duplicateOf: d.id })}
                        aria-label={t("markDuplicateAria", { name: d.child_first_name })}
                      >
                        {t("markDuplicate")}
                      </Button>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-sm text-ink-muted">{t("noDuplicates")}</p>
            )}
          </Card>
          <Card>
            <h2 className="text-base font-semibold text-ink">{t("siblingTitle")}</h2>
            {e.siblings.length ? (
              <ul className="mt-3 space-y-3">
                {e.siblings.map((s) => (
                  <li key={s.guardian_id} className="text-sm">
                    <span className="font-semibold text-ink">{s.guardian_name}</span>
                    <span className="block text-ink-muted">
                      {s.children
                        .map((c) => [c.display_name, c.class_section].filter(Boolean).join(", "))
                        .join(" · ")}
                    </span>
                    {e.sibling_guardian_id === s.guardian_id ? (
                      <Pill variant="positive">{t("siblingLinked")}</Pill>
                    ) : access.manage && e.stage !== "admitted" ? (
                      <SiblingLink enquiry={e} guardianId={s.guardian_id} />
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-sm text-ink-muted">{t("noSibling")}</p>
            )}
          </Card>
        </div>
      </div>
      {dialog === "edit" && overview.data ? (
        <EditDialog enquiry={e} overview={overview.data} onClose={() => setDialog(null)} />
      ) : null}
      {dialog === "stage" ? <StageDialog enquiry={e} onClose={() => setDialog(null)} /> : null}
      {dialog === "call" ? <CallDialog enquiry={e} onClose={() => setDialog(null)} /> : null}
      {dialog === "admit" ? <AdmitDialog enquiry={e} onClose={() => setDialog(null)} /> : null}
      <ActionDialog
        open={dialog === "confirm"}
        onOpenChange={(open) => {
          if (!open) setDialog(null);
        }}
        title={t("confirmTitle")}
        description={t("confirmDescription", {
          at: formatDateTime(e.appointment_at) ?? "",
        })}
        confirmLabel={t("confirmSend")}
        consequence={t("confirmConsequence")}
        schema={z.object({})}
        invalidate={[ADMISSIONS_KEYS.all]}
        errorNamespace="admissions"
        submit={() => sendConfirmation(api, e)}
      />
      <ActionDialog
        open={typeof dialog === "object" && dialog !== null}
        onOpenChange={(open) => {
          if (!open) setDialog(null);
        }}
        title={t("duplicateTitle")}
        description={t("duplicateDescription")}
        confirmLabel={t("duplicateConfirm")}
        consequence={t("duplicateConsequence")}
        schema={z.object({})}
        invalidate={[ADMISSIONS_KEYS.all]}
        errorNamespace="admissions"
        submit={() =>
          typeof dialog === "object" && dialog !== null
            ? markDuplicate(api, e, dialog.duplicateOf)
            : Promise.reject(new Error("no enquiry"))
        }
      />
    </div>
  );
}

/** Confirm the sibling suggestion: saves the enquiry with the guardian (FR-ENQ-015). */
function SiblingLink({ enquiry, guardianId }: { enquiry: EnquiryDetail; guardianId: string }) {
  const t = useTranslations("admissions.detail");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("linkSibling")}
      triggerVariant="ghost"
      triggerSize="sm"
      title={t("linkSiblingTitle")}
      description={t("linkSiblingDescription")}
      confirmLabel={t("linkSiblingConfirm")}
      schema={z.object({})}
      invalidate={[ADMISSIONS_KEYS.all]}
      errorNamespace="admissions"
      submit={() =>
        updateEnquiry(api, enquiry, {
          academic_year_id: enquiry.academic_year_id,
          class_id: enquiry.class_id,
          child_first_name: enquiry.child_first_name,
          guardian_name: enquiry.guardian_name ?? "",
          phone: enquiry.phone,
          source: enquiry.source,
          assigned_membership_id: enquiry.assigned?.membership_id ?? null,
          next_follow_up_on: enquiry.next_follow_up_on,
          notes: enquiry.notes,
          whatsapp_agreed: enquiry.whatsapp_agreed,
          sibling_guardian_id: guardianId,
        })
      }
    />
  );
}
