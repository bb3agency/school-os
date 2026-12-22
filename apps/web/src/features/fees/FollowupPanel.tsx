"use client";

import type { Zod } from "@/lib/forms";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { DateField } from "@/components/form/DateField";
import { MoneyField } from "@/components/form/MoneyField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { TextAreaField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { useSchoolDays } from "@/features/school-calendar/days";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDate, formatInr } from "@/lib/format";
import {
  ACTIONS,
  followupBody,
  FOLLOWUP_KEYS,
  FOLLOWUP_RECORD,
  istDay,
  MAX_BACKDATE_DAYS,
  MAX_PAUSE_DAYS,
  MAX_PROMISE_DAYS,
  NOTE_MAX,
  OUTCOMES,
  PAUSE_REASONS,
  recordFollowup,
  useFollowupLog,
  type FollowupEntry,
  type FollowupLog,
} from "./followups";
import { FeesGate } from "./parts";

const INVALIDATE = [FOLLOWUP_KEYS.all, ["staff", "fees"] as const];
const date = (z: Zod) =>
  z
    .string()
    .trim()
    .refine((v) => v === "" || /^\d{4}-\d{2}-\d{2}$/.test(v), { error: "invalidDate" });

const schema = (z: Zod) =>
  z
    .object({
      action: z.string().min(1, { error: "chooseOption" }),
      outcome: z.string(),
      entry_on: date(z),
      promised_by: date(z),
      promised_amount: z
        .string()
        .trim()
        .regex(/^(\d{1,7}(\.\d{1,2})?)?$/, { error: "invalidAmount" }),
      pause_until: date(z),
      pause_reason: z.string(),
      corrects_id: z.string(),
      note: z.string().max(NOTE_MAX, { error: "tooLong" }),
    })
    .superRefine((v, ctx) => {
      if (v.outcome === "promised_to_pay" && v.promised_by === "") {
        ctx.addIssue({ code: "custom", path: ["promised_by"], message: "required" });
      }
      if (v.pause_until !== "" && v.pause_reason === "") {
        ctx.addIssue({ code: "custom", path: ["pause_reason"], message: "chooseOption" });
      }
      if (v.pause_until === "" && v.pause_reason !== "") {
        ctx.addIssue({ code: "custom", path: ["pause_until"], message: "required" });
      }
    });

/** What parents say most: "in three days", "next week", "in two weeks". */
const PROMISE_DAYS = [3, 7, 14] as const;

/** The limits written into the screen (FR-FEE-264; D16, RTE Act section 17). */
export function FollowupLimits() {
  const t = useTranslations("fees.followups");
  return (
    <Alert tone="info" title={t("limitsTitle")}>
      <p>{t("limitsBody")}</p>
    </Alert>
  );
}

function EntryFields({
  errors,
  correcting,
}: {
  errors: Record<string, string>;
  correcting: FollowupEntry | null;
}) {
  const t = useTranslations("fees.followups");
  const [outcome, setOutcome] = useState<string>(correcting?.outcome ?? "");
  const [promisedBy, setPromisedBy] = useState(correcting?.promised_by ?? "");
  // A promise for a holiday is a promise nobody can keep at the counter.
  const schoolDays = useSchoolDays();
  return (
    <>
      {correcting ? (
        <>
          <input type="hidden" name="corrects_id" value={correcting.id} />
          <Alert tone="warning">
            {t("correctingBody", { date: formatDate(correcting.entry_on) ?? "" })}
          </Alert>
        </>
      ) : (
        <input type="hidden" name="corrects_id" value="" />
      )}
      <SelectField
        name="action"
        label={t("action")}
        error={errors.action}
        defaultValue={correcting ? "record_only" : "call_made"}
        options={ACTIONS.map((a) => ({ value: a, label: t(`actions.${a}`) }))}
      />
      <SelectField
        name="outcome"
        label={t("outcome")}
        placeholder={t("noOutcome")}
        value={outcome}
        onChange={(e) => setOutcome(e.target.value)}
        error={errors.outcome}
        options={OUTCOMES.map((o) => ({ value: o, label: t(`outcomes.${o}`) }))}
      />
      {outcome === "hardship" ? (
        <p className="text-sm text-ink-muted">{t("hardshipHint")}</p>
      ) : null}
      {outcome === "promised_to_pay" ? (
        <fieldset className="space-y-3">
          <legend className="font-semibold">{t("promise")}</legend>
          <DateField
            name="promised_by"
            label={t("promisedBy")}
            hint={t("promisedByHint", { days: MAX_PROMISE_DAYS })}
            min={istDay()}
            max={istDay(MAX_PROMISE_DAYS)}
            value={promisedBy}
            onValueChange={setPromisedBy}
            error={errors.promised_by}
            {...schoolDays}
          />
          <div role="group" aria-label={t("promiseQuick")} className="flex flex-wrap gap-2">
            {PROMISE_DAYS.map((days) => (
              <Button
                key={days}
                variant="secondary"
                size="sm"
                aria-pressed={promisedBy === istDay(days)}
                onClick={() => setPromisedBy(istDay(days))}
              >
                {t("inDays", { days })}
              </Button>
            ))}
          </div>
          <MoneyField
            name="promised_amount"
            label={t("promisedAmount")}
            hint={t("promisedAmountHint")}
            defaultValue={correcting?.promised_amount ?? ""}
            error={errors.promised_amount}
          />
        </fieldset>
      ) : (
        <>
          <input type="hidden" name="promised_by" value="" />
          <input type="hidden" name="promised_amount" value="" />
        </>
      )}
      <TextAreaField
        name="note"
        label={t("note")}
        hint={t("noteHint", { max: NOTE_MAX })}
        maxLength={NOTE_MAX}
        rows={2}
        error={errors.note}
      />
      {/* Rare: another day than today, or a pause. Open when one of them needs a look. */}
      <details
        className="group rounded-lg"
        open={Boolean(errors.entry_on || errors.pause_until || errors.pause_reason) || undefined}
      >
        <summary className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 rounded-md text-sm font-semibold text-accent pointer-coarse:min-h-11">
          <Icon name="chevronRight" className="size-4 group-open:rotate-90" />
          {t("moreFields")}
        </summary>
        <div className="mt-3 space-y-4">
          <DateField
            name="entry_on"
            label={t("entryOn")}
            hint={t("entryOnHint", { days: MAX_BACKDATE_DAYS })}
            defaultValue={istDay()}
            min={istDay(-MAX_BACKDATE_DAYS)}
            max={istDay()}
            error={errors.entry_on}
          />
          <fieldset className="space-y-3">
            <legend className="font-semibold">{t("pause")}</legend>
            <p className="text-sm text-ink-muted">{t("pauseHint")}</p>
            <DateField
              name="pause_until"
              label={t("pauseUntil")}
              hint={t("pauseUntilHint", { days: MAX_PAUSE_DAYS })}
              min={istDay()}
              max={istDay(MAX_PAUSE_DAYS)}
              error={errors.pause_until}
            />
            <SelectField
              name="pause_reason"
              label={t("pauseReason")}
              placeholder={t("choosePauseReason")}
              error={errors.pause_reason}
              options={PAUSE_REASONS.map((r) => ({ value: r, label: t(`pauseReasons.${r}`) }))}
            />
          </fieldset>
        </div>
      </details>
    </>
  );
}

/**
 * "Log follow-up" (FR-FEE-246..248): what staff did, an outcome, a promise, a pause, a note. A
 * correction (``correcting``) is a new entry naming the one it replaces. Controlled when ``open``
 * is given (the dues list opens it from a row).
 */
export function FollowupDialog({
  accountId,
  studentName,
  correcting = null,
  open,
  onOpenChange,
}: {
  accountId: string;
  studentName?: string | null;
  correcting?: FollowupEntry | null;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const t = useTranslations("fees.followups");
  const api = useBffClient("staff");
  const controlled = open !== undefined;
  return (
    <ActionDialog
      {...(controlled ? { open, onOpenChange, triggerHidden: true } : {})}
      triggerLabel={correcting ? t("correct") : t("log")}
      triggerVariant={correcting ? "ghost" : "primary"}
      triggerSize={correcting ? "sm" : "md"}
      title={correcting ? t("correctTitle") : t("logTitle")}
      description={studentName ? t("logFor", { name: studentName }) : t("logBody")}
      confirmLabel={t("save")}
      schema={schema}
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input, key) => recordFollowup(api, accountId, followupBody(input), key)}
    >
      {(errors) => <EntryFields errors={errors} correcting={correcting} />}
    </ActionDialog>
  );
}

function LiftDialog({ accountId }: { accountId: string }) {
  const t = useTranslations("fees.followups");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("lift")}
      triggerVariant="secondary"
      title={t("liftTitle")}
      description={t("liftBody")}
      confirmLabel={t("lift")}
      schema={(z) => z.object({})}
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(_input, key) =>
        recordFollowup(api, accountId, { action: "record_only", lift_pause: true }, key)
      }
    />
  );
}

export function promiseTone(status: string): BadgeTone {
  return status === "broken" ? "danger" : status === "kept" ? "success" : "info";
}

function StateSummary({ log }: { log: FollowupLog }) {
  const t = useTranslations("fees.followups");
  const locale = useLocale() as Locale;
  const { paused, promise, last_contact_on } = log.state;
  return (
    <dl className="grid gap-3 sm:grid-cols-3">
      <div>
        <dt className="text-sm text-ink-muted">{t("reminders")}</dt>
        <dd className="font-semibold">
          {paused
            ? t("pausedUntil", {
                date: formatDate(paused.until) ?? "",
                reason: t(`pauseReasons.${paused.reason}`),
              })
            : t("notPaused")}
        </dd>
      </div>
      <div>
        <dt className="text-sm text-ink-muted">{t("promise")}</dt>
        <dd className="font-semibold">
          {promise ? (
            <span className="flex flex-wrap items-center gap-2">
              <span className="num">
                {t("promiseBy", { date: formatDate(promise.promised_by) ?? "" })}
                {promise.amount ? ` · ${formatInr(promise.amount, locale) ?? ""}` : ""}
              </span>
              <Badge tone={promiseTone(promise.status)}>
                {t(`promiseStatus.${promise.status}`)}
              </Badge>
            </span>
          ) : (
            t("noPromise")
          )}
        </dd>
      </div>
      <div>
        <dt className="text-sm text-ink-muted">{t("lastContact")}</dt>
        <dd className="num font-semibold">{formatDate(last_contact_on) ?? t("noContact")}</dd>
      </div>
    </dl>
  );
}

function History({ log }: { log: FollowupLog }) {
  const t = useTranslations("fees.followups");
  const locale = useLocale() as Locale;
  if (log.entries.length === 0) return <p>{t("empty")}</p>;
  return (
    <TableScroll label={t("historyCaption")}>
      <Table>
        <caption className="sr-only">{t("historyCaption")}</caption>
        <THead>
          <Tr>
            <Th>{t("columns.date")}</Th>
            <Th>{t("columns.action")}</Th>
            <Th>{t("columns.outcome")}</Th>
            <Th>{t("columns.promise")}</Th>
            <Th>{t("columns.pause")}</Th>
            <Th>{t("columns.note")}</Th>
            <Th>{t("columns.by")}</Th>
            {log.can_record ? (
              <Th>
                <span className="sr-only">{t("columns.actions")}</span>
              </Th>
            ) : null}
          </Tr>
        </THead>
        <TBody>
          {log.entries.map((e) => (
            <Tr key={e.id} className={e.corrected ? "text-ink-muted" : undefined}>
              <Td className="num whitespace-nowrap">{formatDate(e.entry_on)}</Td>
              <Td>
                {t(`actions.${e.action}`)}
                {e.corrected ? (
                  <span className="block text-xs font-semibold">{t("corrected")}</span>
                ) : null}
                {e.corrects_id ? <span className="block text-xs">{t("isCorrection")}</span> : null}
              </Td>
              <Td>{e.outcome ? t(`outcomes.${e.outcome}`) : "—"}</Td>
              <Td className="num whitespace-nowrap">
                {e.promised_by
                  ? `${formatDate(e.promised_by) ?? ""}${
                      e.promised_amount ? ` · ${formatInr(e.promised_amount, locale) ?? ""}` : ""
                    }`
                  : "—"}
              </Td>
              <Td>
                {e.pause_lifted
                  ? t("pauseLifted")
                  : e.pause_until
                    ? `${formatDate(e.pause_until) ?? ""} · ${e.pause_reason ? t(`pauseReasons.${e.pause_reason}`) : ""}`
                    : "—"}
              </Td>
              <Td className="max-w-64 break-words">
                {e.note ?? (e.has_note ? t("noteHidden") : "—")}
              </Td>
              <Td>{e.recorded_by_name ?? "—"}</Td>
              {log.can_record ? (
                <Td>
                  {e.corrected ? null : (
                    <FollowupDialog accountId={log.account_id} correcting={e} />
                  )}
                </Td>
              ) : null}
            </Tr>
          ))}
        </TBody>
      </Table>
    </TableScroll>
  );
}

/**
 * The "Follow-ups" tab of a student's fee account (FM-09; FR-FEE-250, FR-FEE-264): the pause in
 * force, the latest promise and its status, the last contact, "Log follow-up", "Lift pause" and
 * the history (corrections as new entries). Notes only for ``fee.followup.record``.
 */
export function FollowupPanel({ accountId }: { accountId: string }) {
  const t = useTranslations("fees.followups");
  const can = useStaffCan();
  const log = useFollowupLog(accountId);
  return (
    <div className="space-y-4">
      <FollowupLimits />
      <FeesGate data={log}>
        {(data) => (
          <div className="space-y-4">
            <StateSummary log={data} />
            {data.can_record && can(FOLLOWUP_RECORD) ? (
              <div className="flex flex-wrap gap-3">
                <FollowupDialog accountId={accountId} />
                {data.state.paused ? <LiftDialog accountId={accountId} /> : null}
              </div>
            ) : null}
            <h3 className="font-semibold">{t("history", { count: data.total })}</h3>
            <History log={data} />
          </div>
        )}
      </FeesGate>
    </div>
  );
}
