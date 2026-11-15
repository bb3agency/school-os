"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Link, useRouter } from "@/i18n/navigation";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import * as z from "@/lib/zod";
import {
  COMMITTEES_MANAGE,
  COMMITTEES_READ,
  COMMITTEE_KEYS,
  fetchMeeting,
  removeMeeting,
  saveMeetingActions,
  type CommitteeMeetingDetail,
} from "./committees-data";

/**
 * One committee meeting (FC-05; FR-CMT-021..FR-CMT-023): date, who attended, the minutes
 * (typed, or the signed document) and the action points. "Print minutes" prints this page on
 * A4; a manager ticks action points done here.
 */
export function CommitteeMeetingScreen({
  committeeId,
  meetingId,
}: {
  committeeId: string;
  meetingId: string;
}) {
  const t = useTranslations("committees.meeting");
  const tm = useTranslations("committees");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const tco = useTranslations("compliance");
  const api = useBffClient("staff");
  const router = useRouter();
  const queryClient = useQueryClient();
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(COMMITTEES_READ);
  const manage = can(COMMITTEES_MANAGE);
  const [removing, setRemoving] = useState(false);
  const meeting = useQuery({
    queryKey: COMMITTEE_KEYS.meeting(meetingId),
    queryFn: () => fetchMeeting(api, meetingId),
    enabled: allowed,
    retry: false,
  });
  const tick = useMutation({
    mutationFn: ({ current, index }: { current: CommitteeMeetingDetail; index: number }) =>
      saveMeetingActions(
        api,
        current,
        current.action_points.map((a, i) => (i === index ? { ...a, done: !a.done } : a)),
      ),
    onSuccess: (updated) => {
      queryClient.setQueryData(COMMITTEE_KEYS.meeting(meetingId), updated);
      void queryClient.invalidateQueries({ queryKey: COMMITTEE_KEYS.committee(committeeId) });
    },
  });
  const m = meeting.data;
  const editable = manage && m?.status === "recorded";

  const header = (
    <PageHeader
      title={m ? t("title", { date: formatDate(m.held_on) ?? "" }) : t("loadingTitle")}
      description={m?.committee_name}
      breadcrumb={[
        { label: tn("home"), href: "/" },
        { label: tco("title"), href: "/compliance" },
        { label: tm("title"), href: "/compliance/committees" },
        { label: m?.committee_name ?? tm("title"), href: `/compliance/committees/${committeeId}` },
        { label: m ? (formatDate(m.held_on) ?? "") : t("loadingTitle") },
      ]}
      actions={
        m ? (
          <span className="flex flex-wrap gap-2" data-print="hide">
            <Button variant="secondary" onClick={() => window.print()}>
              <Icon name="printer" className="size-4" />
              {t("print")}
            </Button>
            {editable ? (
              <Button variant="ghost" onClick={() => setRemoving(true)}>
                {t("remove")}
              </Button>
            ) : null}
          </span>
        ) : undefined
      }
    />
  );
  if (!meLoaded || (allowed && meeting.isPending)) {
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
        <Alert tone="info" title={tm("noPermissionTitle")}>
          {tm("noPermissionBody")}
        </Alert>
      </div>
    );
  }
  if (!m) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="danger" title={t("notFoundTitle")}>
          {t("notFoundBody")}
        </Alert>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {header}
      {m.status === "removed" ? <Alert tone="info">{t("removedNote")}</Alert> : null}
      {m.masked ? <Alert tone="warning">{t("maskedNote")}</Alert> : null}
      <article className="max-w-3xl space-y-5 rounded-lg border border-border bg-surface p-5 print:border-0 print:p-0">
        <header className="space-y-1">
          <p className="text-sm text-ink-muted">{m.committee_kind_label}</p>
          <h2 className="text-xl font-semibold text-ink">
            {t("heading", { committee: m.committee_name, date: formatDate(m.held_on) ?? "" })}
          </h2>
        </header>
        <section className="space-y-2" aria-labelledby="meeting-attendees">
          <h3 id="meeting-attendees" className="font-semibold text-ink">
            {t("attendees", { count: m.attendees_count })}
          </h3>
          {m.attendees.length === 0 ? (
            <p className="text-sm text-ink-muted">{t("noAttendees")}</p>
          ) : (
            <ul className="grid gap-1 text-sm sm:grid-cols-2">
              {m.attendees.map((a) => (
                <li key={a.member_id} className="break-words">
                  {a.display_name ?? "—"} · {a.role_label}
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="space-y-2" aria-labelledby="meeting-minutes">
          <h3 id="meeting-minutes" className="font-semibold text-ink">
            {t("minutes")}
          </h3>
          {m.minutes_text ? (
            <p className="text-sm break-words whitespace-pre-line text-ink">{m.minutes_text}</p>
          ) : null}
          {m.minutes_document ? (
            <p className="text-sm">
              {m.minutes_document.title ? (
                <Link
                  href={`/documents/${m.minutes_document.id}`}
                  className="break-anywhere text-primary underline-offset-4 hover:underline"
                >
                  {t("document", { title: m.minutes_document.title })}
                </Link>
              ) : (
                <span className="text-ink-muted">{t("documentHidden")}</span>
              )}
            </p>
          ) : null}
          {!m.minutes_text && !m.minutes_document ? (
            <p className="text-sm text-ink-muted">
              {m.confidential ? t("confidentialNoDocument") : t("noMinutes")}
            </p>
          ) : null}
        </section>
        {m.confidential ? null : (
          <section className="space-y-2" aria-labelledby="meeting-actions">
            <h3 id="meeting-actions" className="font-semibold text-ink">
              {t("actions")}
            </h3>
            {m.action_points.length === 0 ? (
              <p className="text-sm text-ink-muted">{t("noActions")}</p>
            ) : (
              <ul className="space-y-2 text-sm">
                {m.action_points.map((a, i) => (
                  <li key={`${i}-${a.text}`} className="flex items-start gap-2">
                    {editable ? (
                      <input
                        type="checkbox"
                        checked={a.done}
                        disabled={tick.isPending}
                        onChange={() => tick.mutate({ current: m, index: i })}
                        aria-label={t("tickAria", { text: a.text })}
                        className="mt-1 size-4 accent-primary"
                        data-print="hide"
                      />
                    ) : null}
                    <span className="break-words">
                      <span className={a.done ? "text-ink-muted line-through" : "text-ink"}>
                        {a.text}
                      </span>
                      <span className="block text-xs text-ink-muted">
                        {[
                          a.owner_name ? t("owner", { name: a.owner_name }) : null,
                          a.due_on ? t("due", { date: formatDate(a.due_on) ?? "" }) : null,
                          a.done ? t("done") : t("open"),
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {tick.error ? <ApiErrorAlert error={tick.error} namespace="committees" /> : null}
          </section>
        )}
        <p className="hidden text-sm print:block">
          {t("recordedBy", { name: m.recorded_by_name ?? "—" })}
        </p>
      </article>
      <ActionDialog
        open={removing}
        onOpenChange={(open) => {
          if (!open) setRemoving(false);
        }}
        title={t("removeDialog.title")}
        description={formatDate(m.held_on) ?? ""}
        confirmLabel={t("removeDialog.confirm")}
        confirmVariant="danger"
        consequence={t("removeDialog.consequence")}
        schema={z.object({})}
        invalidate={[COMMITTEE_KEYS.committee(committeeId), COMMITTEE_KEYS.list]}
        errorNamespace="committees"
        submit={() => removeMeeting(api, m)}
        onSuccess={() => router.push(`/compliance/committees/${committeeId}`)}
      />
    </div>
  );
}
