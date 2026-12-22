"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { LoadingState } from "@/components/ui/LoadingState";
import { FoldCard } from "@/components/ui/FoldCard";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Select, SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { LoadGate } from "@/features/subjects/LoadGate";
import { exportRefetchInterval, startDownload } from "@/features/exports/data";
import {
  DraftOffer,
  isUnreachedSave,
  OfflineNotice,
  SaveFailedAlert,
} from "@/features/sheets/EntryRecovery";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { pollHeaders } from "@/lib/bff/poll";
import { pollFailed, unwrap, useBffClient, ApiError } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { useIntentKey } from "@/lib/forms";
import { formatDate } from "@/lib/format";
import { useEntryDraft } from "@/lib/use-entry-draft";
import { NARROW_QUERY, useMediaQuery } from "@/lib/use-media-query";
import { UUID_PATTERN } from "@/lib/patterns";
import * as z from "@/lib/zod";
import {
  PTM_KEYS,
  PTM_PERM,
  cameOf,
  changedAttendance,
  changedSlots,
  formatSlot,
  hhmm,
  makeSlots,
  meetingOpen,
  previewCancellation,
  previewInvites,
  requestPack,
  saveAttendance,
  saveSlots,
  sendCancellation,
  sendInvites,
  totals,
  updateEvent,
  useInviteLog,
  usePtmEvent,
  usePtmSection,
  type Came,
  type CancellationPreview,
  type InvitePreview,
  type PtmEvent,
  type PtmPackFile,
  type PtmSection,
  type PtmStudent,
  firstProblem,
} from "./data";

// --- the section pack (FR-PTM-013..FR-PTM-017) -------------------------------------------------

function PackStatus({ exportId, onRestart }: { exportId: string; onRestart: () => void }) {
  const t = useTranslations("ptm.pack");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const file = useQuery({
    queryKey: PTM_KEYS.packFile(exportId),
    queryFn: (context) =>
      unwrap(
        api.GET("/api/v1/ptm-pack-files/{export_id}", {
          headers: pollHeaders(context),
          params: { path: { export_id: exportId } },
        }),
      ),
    refetchInterval: (query) =>
      exportRefetchInterval(
        query.state.data ? [query.state.data] : undefined,
        query.state.dataUpdateCount,
        pollFailed(query.state),
      ),
    refetchIntervalInBackground: false,
    retry: false,
  });

  async function download() {
    setPending(true);
    setError(undefined);
    try {
      const link = await unwrap(
        api.GET("/api/v1/ptm-pack-files/{export_id}/download-url", {
          params: { path: { export_id: exportId } },
        }),
      );
      startDownload(link.url);
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  const status = file.data?.status;
  if (file.isError || status === "failed" || status === "expired") {
    return (
      <span className="flex flex-wrap items-center gap-2 text-sm">
        <span role="status">{status === "expired" ? t("expired") : t("failed")}</span>
        <Button variant="secondary" size="sm" onClick={onRestart}>
          {t("again")}
        </Button>
      </span>
    );
  }
  if (status !== "ready") {
    return (
      <span role="status" className="text-sm text-ink-muted">
        {t("making")}
      </span>
    );
  }
  return (
    <span className="flex flex-col items-start gap-1">
      <Button
        variant="primary"
        size="sm"
        disabled={pending}
        loading={pending}
        onClick={() => void download()}
      >
        {pending ? tc("working") : t("download")}
      </Button>
      <ApiErrorAlert error={error} namespace="ptm" />
    </span>
  );
}

function PackButton({ ptmId, sectionId }: { ptmId: string; sectionId: string }) {
  const t = useTranslations("ptm.pack");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const intent = useIntentKey();
  const inFlight = useRef(false);
  const [file, setFile] = useState<PtmPackFile | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);

  async function make() {
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setError(undefined);
    try {
      const made = await requestPack(api, ptmId, sectionId, intent.next({ ptmId, sectionId }));
      intent.succeeded();
      setFile(made);
    } catch (failure) {
      intent.failed(failure);
      setError(failure);
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return (
    <span className="flex flex-col items-start gap-1">
      {file ? (
        <PackStatus exportId={file.export_id} onRestart={() => setFile(null)} />
      ) : (
        <Button
          variant="secondary"
          size="sm"
          disabled={pending}
          loading={pending}
          onClick={() => void make()}
        >
          {pending ? tc("working") : t("make")}
        </Button>
      )}
      <ApiErrorAlert error={error} namespace="ptm" />
    </span>
  );
}

// --- WhatsApp invitation (FR-PTM-020..FR-PTM-025) ----------------------------------------------

const BLOCKED = [
  "ptm_cancelled",
  "ptm_passed",
  "messaging_not_connected",
  "messaging_paused",
  "template_not_approved",
  "template_paused",
  "messaging_currency_not_inr",
] as const;
const REASONS = [
  "no_slot",
  "slot_passed",
  "left_section",
  "no_guardian",
  "no_optin",
  "opted_out",
  "optin_for_other_number",
  "no_mobile_number",
  "already_invited",
] as const;

function blockedKey(code: string): (typeof BLOCKED)[number] | "other" {
  return (BLOCKED as readonly string[]).includes(code)
    ? (code as (typeof BLOCKED)[number])
    : "other";
}

function reasonKey(code: string): (typeof REASONS)[number] | "other" {
  return (REASONS as readonly string[]).includes(code)
    ? (code as (typeof REASONS)[number])
    : "other";
}

function InviteDialog({ event, onClose }: { event: PtmEvent; onClose: () => void }) {
  const t = useTranslations("ptm.invite");
  const api = useBffClient("staff");
  const preview = useQuery({
    queryKey: [...PTM_KEYS.invites(event.id), "preview"],
    queryFn: () => previewInvites(api, event.id, null),
    gcTime: 0,
    retry: false,
  });
  const data: InvitePreview | undefined = preview.data;
  const blocked = data?.blocked_reason ?? null;
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={event.title}
      confirmLabel={t("confirm", { count: data?.recipients ?? 0 })}
      confirmDisabled={!data || blocked !== null || data.recipients === 0}
      consequence={t("consequence")}
      schema={z.object({})}
      invalidate={[PTM_KEYS.invites(event.id)]}
      errorNamespace="ptm"
      submit={(_, key) => {
        if (!data) throw new Error("preview missing");
        return sendInvites(api, event.id, data, null, key);
      }}
      onSuccess={onClose}
    >
      {() => {
        if (preview.isPending) return <LoadingState label={t("counting")} />;
        if (preview.isError || !data)
          return <ApiErrorAlert error={preview.error} namespace="ptm" />;
        const skipped = { ...data.skipped_students, ...data.skipped_guardians };
        return (
          <div className="space-y-3 text-sm">
            {blocked ? (
              <Alert tone="warning" title={t("blockedTitle")}>
                {t(`blocked.${blockedKey(blocked)}`)}
              </Alert>
            ) : null}
            <p>
              {t("summary", {
                recipients: data.recipients,
                guardians: data.guardians,
                students: data.students,
              })}
            </p>
            {Object.keys(skipped).length > 0 ? (
              <div>
                <p className="font-semibold">{t("leftOut")}</p>
                <ul className="list-disc pl-5">
                  {Object.entries(skipped).map(([reason, count]) => (
                    <li key={reason}>{t(`reasons.${reasonKey(reason)}`, { count })}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            <p className="text-ink-muted">{t("cost", { cost: data.estimated_cost_inr })}</p>
            <p className="text-ink-muted">{t("replies")}</p>
          </div>
        );
      }}
    </ActionDialog>
  );
}

function InvitePanel({ event, canSend }: { event: PtmEvent; canSend: boolean }) {
  const t = useTranslations("ptm.invite");
  const [open, setOpen] = useState(false);
  const log = useInviteLog(event.id, true);
  const sent = log.status === "ready" ? log.data : null;
  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">{t("panelTitle")}</h2>
          <p className="text-sm text-ink-muted">{t("panelBody")}</p>
        </div>
        {canSend && event.status === "planned" ? (
          <Button variant="secondary" onClick={() => setOpen(true)}>
            {t("open")}
          </Button>
        ) : null}
      </div>
      {sent ? (
        <p className="num text-sm" role="status">
          {sent.total === 0
            ? t("noneSent")
            : t("sentCounts", {
                total: sent.total,
                delivered: (sent.statuses.delivered ?? 0) + (sent.statuses.read ?? 0),
                failed: (sent.statuses.failed ?? 0) + (sent.statuses.skipped ?? 0),
              })}
        </p>
      ) : null}
      {open ? <InviteDialog event={event} onClose={() => setOpen(false)} /> : null}
    </Card>
  );
}

// --- wave F9: telling invited families that the meeting is cancelled (FR-PTM-031..038) ---------

const CANCEL_BLOCKED = [
  "ptm_not_cancelled",
  "ptm_passed",
  "messaging_not_connected",
  "messaging_paused",
  "template_not_approved",
  "template_paused",
  "messaging_currency_not_inr",
] as const;
const CANCEL_REASONS = [
  "left_section",
  "no_optin",
  "opted_out",
  "optin_for_other_number",
  "no_mobile_number",
  "already_told",
] as const;

function cancelBlockedKey(code: string): (typeof CANCEL_BLOCKED)[number] | "other" {
  return (CANCEL_BLOCKED as readonly string[]).includes(code)
    ? (code as (typeof CANCEL_BLOCKED)[number])
    : "other";
}

function cancelReasonKey(code: string): (typeof CANCEL_REASONS)[number] | "other" {
  return (CANCEL_REASONS as readonly string[]).includes(code)
    ? (code as (typeof CANCEL_REASONS)[number])
    : "other";
}

function CancellationDialog({ event, onClose }: { event: PtmEvent; onClose: () => void }) {
  const t = useTranslations("ptm.cancellationMessage");
  const api = useBffClient("staff");
  const preview = useQuery({
    queryKey: [...PTM_KEYS.cancellation(event.id), "preview"],
    queryFn: () => previewCancellation(api, event.id),
    gcTime: 0,
    retry: false,
  });
  const data: CancellationPreview | undefined = preview.data;
  const blocked = data?.blocked_reason ?? null;
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={event.title}
      confirmLabel={t("confirm", { count: data?.recipients ?? 0 })}
      confirmDisabled={!data || blocked !== null || data.recipients === 0}
      consequence={t("consequence")}
      schema={z.object({})}
      invalidate={[PTM_KEYS.cancellation(event.id)]}
      errorNamespace="ptm"
      submit={(_, key) => {
        if (!data) throw new Error("preview missing");
        return sendCancellation(api, event.id, data, key);
      }}
      onSuccess={onClose}
    >
      {() => {
        if (preview.isPending) return <LoadingState label={t("counting")} />;
        if (preview.isError || !data)
          return <ApiErrorAlert error={preview.error} namespace="ptm" />;
        return (
          <div className="space-y-3 text-sm">
            {blocked ? (
              <Alert tone="warning" title={t("blockedTitle")}>
                {t(`blocked.${cancelBlockedKey(blocked)}`)}
              </Alert>
            ) : null}
            <p>{t("summary", { recipients: data.recipients, invited: data.invited_families })}</p>
            {Object.keys(data.skipped_guardians).length > 0 ? (
              <div>
                <p className="font-semibold">{t("leftOut")}</p>
                <ul className="list-disc pl-5">
                  {Object.entries(data.skipped_guardians).map(([reason, count]) => (
                    <li key={reason}>{t(`reasons.${cancelReasonKey(reason)}`, { count })}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            <p className="text-ink-muted">{t("cost", { cost: data.estimated_cost_inr })}</p>
          </div>
        );
      }}
    </ActionDialog>
  );
}

/** Shown on a cancelled meeting to people who send messages: tell the families already invited. */
function CancellationPanel({ event }: { event: PtmEvent }) {
  const t = useTranslations("ptm.cancellationMessage");
  const [open, setOpen] = useState(false);
  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">{t("panelTitle")}</h2>
          <p className="text-sm text-ink-muted">{t("panelBody")}</p>
        </div>
        <Button variant="secondary" onClick={() => setOpen(true)}>
          {t("open")}
        </Button>
      </div>
      {open ? <CancellationDialog event={event} onClose={() => setOpen(false)} /> : null}
    </Card>
  );
}

// --- one section: slots and attendance (FR-PTM-008..FR-PTM-012) --------------------------------

/**
 * What the tick list keeps on this device (ADR-0078; FR-PHN-005): student ids and "yes", "no" or
 * "unset", never a name.
 */
const ticksDraftSchema = z.record(z.string().regex(UUID_PATTERN), z.enum(["unset", "yes", "no"]));

/** The two answers first; "Not marked" last, to take one back. */
const CAME_OPTIONS: readonly Came[] = ["yes", "no", "unset"];
type SaveKind = "slots" | "times" | "ticks";

/** The choices typed since `sent` went to the school (by student). */
function unsent<T>(now: Record<string, T>, sent: Record<string, T>): Record<string, T> {
  return Object.fromEntries(Object.entries(now).filter(([id, value]) => sent[id] !== value));
}

function SectionPanel({
  event,
  section,
  onUnsaved,
}: {
  event: PtmEvent;
  section: PtmSection;
  /** Whether times or ticks are not saved yet (false once saved or unmounted). */
  onUnsaved: (unsaved: boolean) => void;
}) {
  const t = useTranslations("ptm.section");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const intent = useIntentKey();
  const [times, setTimes] = useState<Record<string, string>>({});
  const [ticks, setTicks] = useState<Record<string, Came>>({});
  const [pending, setPending] = useState<SaveKind | null>(null);
  const [error, setError] = useState<{ kind: SaveKind; failure: unknown } | null>(null);
  const [saved, setSaved] = useState(false);
  const tr = useTranslations("entryRecovery");
  const narrow = useMediaQuery(NARROW_QUERY);
  const open = meetingOpen(event);
  const timeChanges = changedSlots(section.students, times);
  const tickChanges = changedAttendance(section.students, ticks);
  const slotOptions = section.slot_times.map((s) => ({ value: hhmm(s), label: formatSlot(s) }));
  const unsaved = timeChanges.length + tickChanges.length;
  useEffect(() => {
    onUnsaved(unsaved > 0);
  }, [onUnsaved, unsaved]);
  useEffect(() => () => onUnsaved(false), [onUnsaved]);
  useUnsavedChangesWarning(unsaved > 0, tr("leaveWarning"));
  // FR-PHN-005: a meeting lasts a morning and the phone closes the tab in between.
  const me = useStaffMe();
  const mine = useMemo(
    () =>
      Object.fromEntries(
        changedAttendance(section.students, ticks).map((entry) => [
          entry.student_id,
          ticks[entry.student_id] ?? "unset",
        ]),
      ),
    [section.students, ticks],
  );
  const draft = useEntryDraft({
    screen: "ptm",
    owner: me ? { tenant: me.tenant_id, member: me.membership_id } : null,
    scope: [event.id, section.section_id],
    schema: ticksDraftSchema,
    data: mine,
    dirty: tickChanges.length > 0,
  });
  // FR-PHN-004: the save did reach the school although its answer was lost: read again, what
  // was chosen is what is stored, so nothing is left to save.
  const arrived =
    (error?.kind === "ticks" && tickChanges.length === 0 && Object.keys(ticks).length > 0) ||
    (error?.kind === "times" && timeChanges.length === 0 && Object.keys(times).length > 0);
  const edited = () => {
    setSaved(false);
    setError(null);
  };

  async function run(kind: SaveKind, call: () => Promise<PtmSection>) {
    setPending(kind);
    edited();
    try {
      const out = await call();
      queryClient.setQueryData(PTM_KEYS.section(event.id, section.section_id), out);
      // FR-DDA-267: forget what was sent; a family changed while it was on its way stays.
      if (kind === "times") setTimes((now) => unsent(now, times));
      if (kind === "ticks") setTicks((now) => unsent(now, ticks));
      if (kind === "slots") intent.succeeded();
      setSaved(true);
      // The counts above the list; the save itself is done (a slow phone does not wait for them).
      void queryClient.invalidateQueries({ queryKey: PTM_KEYS.event(event.id) });
    } catch (failure) {
      if (kind === "slots") intent.failed(failure);
      setError({ kind, failure: firstProblem(failure) });
      // What was chosen stays (kept by student); the versions and slots are read again, also when
      // the answer was lost (the school may have saved).
      if (
        isUnreachedSave(failure) ||
        (failure instanceof ApiError && (failure.status === 409 || failure.status === 412))
      ) {
        void queryClient.invalidateQueries({
          queryKey: PTM_KEYS.section(event.id, section.section_id),
        });
      }
    } finally {
      setPending(null);
    }
  }

  const choose = (id: string, value: Came) => {
    edited();
    setTicks((prev) => ({ ...prev, [id]: value }));
  };
  const sendTimes = () =>
    run("times", () => saveSlots(api, event.id, section.section_id, timeChanges));
  const sendTicks = () =>
    run("ticks", () => saveAttendance(api, event.id, section.section_id, tickChanges));

  const columns: ColumnV2<PtmStudent>[] = [
    {
      key: "student",
      stack: "title",
      header: t("colStudent"),
      cell: (s) => {
        const child = (
          <span className="flex min-w-0 flex-col">
            <span className="font-semibold break-words">{s.full_name ?? t("noName")}</span>
            <span className="num text-xs text-ink-muted">
              {t("rollAdmission", { roll: s.roll_no ?? "-", admission: s.admission_no ?? "-" })}
            </span>
          </span>
        );
        if (!narrow) return child;
        // At the table on the day: whose turn it is, who comes, and the two answers under it.
        return (
          <span className="flex gap-3">
            <span className="num w-16 shrink-0 text-sm font-semibold">
              {s.starts_at ? formatSlot(s.starts_at) : t("noSlot")}
            </span>
            <span className="min-w-0">
              {child}
              <span className="block text-sm">
                {s.guardians.length === 0
                  ? t("noGuardian")
                  : s.guardians.map((g) => `${g.name} (${g.relationship})`).join(", ")}
              </span>
            </span>
          </span>
        );
      },
    },
    {
      key: "guardians",
      stack: "hidden",
      header: t("colGuardians"),
      cell: (s) =>
        s.guardians.length === 0 ? (
          <span className="text-sm text-ink-muted">{t("noGuardian")}</span>
        ) : (
          <span className="text-sm break-words">
            {s.guardians.map((g) => `${g.name} (${g.relationship})`).join(", ")}
          </span>
        ),
    },
    {
      key: "slot",
      stack: section.can_manage && event.status === "planned" ? "field" : "hidden",
      header: t("colSlot"),
      cell: (s) =>
        section.can_manage && event.status === "planned" ? (
          <Select
            aria-label={t("slotFor", { name: s.full_name ?? "-" })}
            value={times[s.student_id] ?? (s.starts_at ? hhmm(s.starts_at) : "")}
            placeholder={t("noSlot")}
            options={slotOptions}
            onChange={(e) => {
              edited();
              setTimes((prev) => ({ ...prev, [s.student_id]: e.target.value }));
            }}
          />
        ) : (
          <span className="num text-sm whitespace-nowrap">
            {s.starts_at ? formatSlot(s.starts_at) : t("noSlot")}
          </span>
        ),
    },
    {
      key: "came",
      stack: "actions",
      header: t("colCame"),
      cell: (s) =>
        section.can_mark && open && s.slot_id ? (
          // One tap or click per family; a list needed two and a scroll.
          <SegmentedControl
            legend={t("cameFor", { name: s.full_name ?? "-" })}
            name={`came-${s.student_id}`}
            size="sm"
            block={false}
            value={ticks[s.student_id] ?? cameOf(s.attended)}
            onValueChange={(value) => choose(s.student_id, value as Came)}
            options={CAME_OPTIONS.map((value) => ({ value, label: t(`came.${value}`) }))}
          />
        ) : (
          <span className="text-sm">{t(`came.${cameOf(s.attended)}`)}</span>
        ),
    },
  ];

  const withoutSlot = section.students.filter((s) => s.slot_id === null).length;
  return (
    <div className="space-y-4">
      {section.can_mark && !open && event.status === "planned" ? (
        <p className="text-sm text-ink-muted">
          {t("tickFromDay", { day: formatDate(event.held_on) ?? "" })}
        </p>
      ) : null}
      {section.can_mark && open ? <OfflineNotice /> : null}
      {draft.offer ? (
        <DraftOffer
          savedAt={draft.offer.savedAt}
          count={Object.keys(draft.offer.data).length}
          onRestore={() => {
            const kept = draft.restore();
            if (kept) setTicks(kept);
          }}
          onDiscard={draft.discard}
        />
      ) : null}
      <DataTableV2
        id="ptm-section"
        stacked
        caption={t("caption", { section: section.label })}
        captionHidden
        toolbar={
          <>
            {section.can_manage && event.status === "planned" ? (
              <Button
                variant={withoutSlot > 0 ? "primary" : "secondary"}
                size="sm"
                loading={pending === "slots"}
                disabled={pending !== null}
                onClick={() =>
                  void run("slots", () =>
                    makeSlots(
                      api,
                      event.id,
                      section.section_id,
                      false,
                      intent.next({ id: event.id, section: section.section_id }),
                    ),
                  )
                }
              >
                {pending === "slots" ? tc("working") : t("makeSlots", { count: withoutSlot })}
              </Button>
            ) : null}
            <PackButton ptmId={event.id} sectionId={section.section_id} />
          </>
        }
        columns={columns}
        state={{ status: "ready", data: section.students }}
        rowKey={(s) => s.student_id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      {saved || arrived ? (
        <Alert tone="success" live>
          {t("saved")}
        </Alert>
      ) : error && isUnreachedSave(error.failure) && error.kind !== "slots" ? (
        <SaveFailedAlert
          pending={pending !== null}
          kept={error.kind === "ticks" && draft.kept}
          onRetry={() => void (error.kind === "times" ? sendTimes() : sendTicks())}
        />
      ) : (
        <ApiErrorAlert error={error?.failure} namespace="ptm" />
      )}
      {unsaved > 0 ? (
        // Docked like every other save, so it is in reach from any family of the list.
        <SaveBar dirty placement="page">
          <Button
            variant="secondary"
            disabled={pending !== null}
            onClick={() => {
              setTimes({});
              setTicks({});
              edited();
            }}
          >
            {t("discard")}
          </Button>
          {timeChanges.length > 0 ? (
            <Button
              loading={pending === "times"}
              disabled={pending !== null}
              onClick={() => void sendTimes()}
            >
              {t("saveTimes")}
            </Button>
          ) : null}
          {tickChanges.length > 0 ? (
            <Button
              loading={pending === "ticks"}
              disabled={pending !== null}
              onClick={() => void sendTicks()}
            >
              {t("saveAttendance")}
            </Button>
          ) : null}
        </SaveBar>
      ) : null}
    </div>
  );
}

function SectionView({
  event,
  sectionId,
  onUnsaved,
}: {
  event: PtmEvent;
  sectionId: string;
  onUnsaved: (unsaved: boolean) => void;
}) {
  const section = usePtmSection(event.id, sectionId);
  // The kept ticks are read once when the list opens, for this person (GET /me first).
  const meLoaded = useStaffMe() !== undefined;
  return (
    <LoadGate data={section}>
      {(data) => (
        <SectionPanel
          key={`${sectionId}:${meLoaded}`}
          event={event}
          section={data}
          onUnsaved={onUnsaved}
        />
      )}
    </LoadGate>
  );
}

function CancelDialog({ event, onClose }: { event: PtmEvent; onClose: () => void }) {
  const t = useTranslations("ptm.cancel");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={event.title}
      confirmLabel={t("confirm")}
      confirmVariant="danger"
      consequence={t("consequence")}
      schema={z.object({})}
      invalidate={[PTM_KEYS.event(event.id), PTM_KEYS.events]}
      errorNamespace="ptm"
      submit={() => updateEvent(api, event, { status: "cancelled" })}
      onSuccess={onClose}
    />
  );
}

/** How far the meeting is, and section by section when there are several. */
function MeetingCounts({ event }: { event: PtmEvent }) {
  const t = useTranslations("ptm.counts");
  const tc = useTranslations("common");
  const sum = totals(event.sections);
  const missed = event.sections.reduce((total, s) => total + s.did_not_come, 0);
  return (
    <>
      <MetricRow
        label={t("label")}
        unavailableLabel={tc("notAvailable")}
        items={[
          {
            id: "slots",
            label: t("slots"),
            value: t("of", { count: sum.slots, total: sum.students }),
          },
          { id: "came", label: t("came"), value: String(sum.came) },
          { id: "missed", label: t("missed"), value: String(missed) },
        ]}
      />
      {event.sections.length > 1 ? (
        <FoldCard title={t("bySection")}>
          <TableScroll label={t("bySection")}>
            <Table density="compact">
              <THead>
                <Tr>
                  <Th>{t("section")}</Th>
                  <Th numeric>{t("slots")}</Th>
                  <Th numeric>{t("came")}</Th>
                  <Th numeric>{t("missed")}</Th>
                </Tr>
              </THead>
              <TBody>
                {event.sections.map((s) => (
                  <Tr key={s.section_id}>
                    <Td>{s.label}</Td>
                    <Td numeric>{t("of", { count: s.slots, total: s.students })}</Td>
                    <Td numeric>{s.came}</Td>
                    <Td numeric>{s.did_not_come}</Td>
                  </Tr>
                ))}
              </TBody>
            </Table>
          </TableScroll>
        </FoldCard>
      ) : null}
    </>
  );
}

/**
 * One parent-teacher meeting (wave F7; FR-PTM-009..FR-PTM-025, FR-PTM-030): pick a section to
 * make and move slots, tick who came from the meeting day and download the section's pack; the
 * office sends the WhatsApp invitation after its preview. Staff assign every slot.
 */
export function PtmMeetingScreen({ ptmId }: { ptmId: string }) {
  const t = useTranslations("ptm");
  const tn = useTranslations("school.nav");
  const tp = useTranslations("ptm.periods");
  const can = useStaffCan();
  const event = usePtmEvent(ptmId);
  const [chosen, setChosen] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const tr = useTranslations("entryRecovery");
  const [unsaved, setUnsaved] = useState(false);
  const onUnsaved = useCallback((value: boolean) => setUnsaved(value), []);
  const data = event.status === "ready" ? event.data : null;
  // FR-UX-SEL-001: one section opens by itself; with several the person picks (never the first).
  const sectionId =
    chosen || (data?.sections.length === 1 ? (data.sections[0]?.section_id ?? "") : "");

  return (
    <div className="space-y-5">
      <PageHeader
        title={data?.title ?? t("title")}
        description={
          data
            ? t("meetingDescription", {
                date: formatDate(data.held_on) ?? "",
                from: formatSlot(data.starts_at),
                to: formatSlot(data.ends_at),
                minutes: data.slot_minutes,
                period: tp(data.period as "T1"),
              })
            : undefined
        }
        badge={
          data?.status === "cancelled" ? <Pill variant="tag">{t("status.cancelled")}</Pill> : null
        }
        breadcrumb={[
          { label: tn("home"), href: "/" },
          { label: t("title"), href: "/ptm" },
          { label: data?.title ?? t("meeting") },
        ]}
        actions={
          data && can(PTM_PERM.manage) && data.status === "planned" ? (
            <Button variant="ghost" onClick={() => setCancelling(true)}>
              {t("cancel.open")}
            </Button>
          ) : undefined
        }
      />
      <LoadGate data={event}>
        {(e) => (
          <div className="space-y-5">
            <MeetingCounts event={e} />
            {/* From the meeting day on, who came is the work; inviting is over. */}
            {meetingOpen(e) ? null : <InvitePanel event={e} canSend={can(PTM_PERM.send)} />}
            {e.status === "cancelled" && can(PTM_PERM.send) ? (
              <CancellationPanel event={e} />
            ) : null}
            {e.sections.length > 1 ? (
              <SelectField
                label={t("chooseSection")}
                value={sectionId}
                placeholder={t("sectionPlaceholder")}
                options={e.sections.map((s) => ({ value: s.section_id, label: s.label }))}
                onChange={(ev) => {
                  // The picker is no link: ask before ticks or times not saved are dropped.
                  if (!unsaved || window.confirm(tr("switchWarning"))) setChosen(ev.target.value);
                }}
                className="max-w-xs"
              />
            ) : null}
            {sectionId ? (
              <SectionView event={e} sectionId={sectionId} onUnsaved={onUnsaved} />
            ) : null}
            {meetingOpen(e) ? <InvitePanel event={e} canSend={can(PTM_PERM.send)} /> : null}
            {cancelling ? <CancelDialog event={e} onClose={() => setCancelling(false)} /> : null}
          </div>
        )}
      </LoadGate>
    </div>
  );
}
