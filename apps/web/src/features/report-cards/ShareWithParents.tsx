"use client";

import type { Zod } from "@/lib/forms";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Label } from "@/components/ui/Label";
import { Toggle } from "@/components/ui/Toggle";
import { Value } from "@/components/ui/Value";
import type { Locale } from "@/i18n/routing";
import { useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatCount, formatDate, formatInr } from "@/lib/format";
import { RC_PERM, type Batch } from "./data";
import {
  SHARE_GUARDIAN_REASONS,
  SHARE_KEYS,
  SHARE_PERM,
  makeParentLink,
  previewMessages,
  saveLinkSettings,
  sendMessages,
  useBatchShare,
  useCardShare,
  useLinkSettings,
  type BatchShare,
  type LinkSettings,
  type MessagesPreview,
  type MessagesSent,
  type ParentLink,
} from "./share-data";

const NO_FIELDS = (z: Zod) => z.object({});

/**
 * "Share with parents" on an approved batch (FR-PUB-017..FR-PUB-030; ADR-0046 amendment of
 * 2026-11-15; docs/17 §5.8). The principal turns report card links on or off for the school (off
 * by default; off withdraws every link). Anyone with `report_card.share` sees how many cards
 * have a live link and were opened (counts, no names) and sends "the report card is ready" on
 * WhatsApp to guardians who agreed to notices, after a preview with the Meta cost. Each card row
 * offers "Parent link" (see {@link CardLinkButton}) to copy one guardian's link.
 */
export function ParentSharePanel({ batch }: { batch: Batch }) {
  const t = useTranslations("reportCards.share");
  const can = useStaffCan();
  const canShare = can(SHARE_PERM);
  const canSwitch = can(RC_PERM.approve);
  const settings = useLinkSettings(canShare || canSwitch);
  const share = useBatchShare(batch.id, canShare);
  if (!canShare && !canSwitch) return null;
  return (
    <section
      aria-labelledby={`share-${batch.id}`}
      className="space-y-3 rounded-md border border-line p-4"
    >
      <h3 id={`share-${batch.id}`} className="font-semibold text-ink">
        {t("title")}
      </h3>
      {settings.status === "ready" && canSwitch ? <Switch settings={settings.data} /> : null}
      {settings.status === "ready" && !settings.data.enabled && !canSwitch ? (
        <p className="text-sm text-ink-muted">{t("offAsk")}</p>
      ) : null}
      {canShare && share.status === "ready" ? <ShareCounts share={share.data} /> : null}
      {canShare && share.status === "error" ? (
        <p className="text-sm text-ink-muted">{t("loadFailed")}</p>
      ) : null}
      {canShare && share.status === "ready" && share.data.shareable ? (
        <SendDialog batchId={batch.id} />
      ) : null}
    </section>
  );
}

function Switch({ settings }: { settings: LinkSettings }) {
  const t = useTranslations("reportCards.share");
  const api = useBffClient("staff");
  const save = useApiMutation(
    (enabled: boolean) => saveLinkSettings(api, enabled, settings.version),
    { invalidate: [SHARE_KEYS.settings, ["staff", "report-cards", "parent-links"]] },
  );
  return (
    <div className="space-y-2">
      <Toggle
        label={t("switchLabel")}
        description={t("switchHint", { days: settings.link_days })}
        checked={settings.enabled}
        disabled={save.isPending}
        onCheckedChange={(next) => save.mutate(next)}
        labelFirst
      />
      <ApiErrorAlert error={save.error} />
    </div>
  );
}

function ShareCounts({ share }: { share: BatchShare }) {
  const t = useTranslations("reportCards.share");
  if (share.blocked_reason === "links_off") {
    return (
      <Alert tone="info" title={t("offTitle")}>
        {t("offBody")}
      </Alert>
    );
  }
  if (share.blocked_reason === "not_approved") {
    return <p className="text-sm text-ink-muted">{t("notApproved")}</p>;
  }
  return (
    <p className="text-sm text-ink-muted">
      {t("counts", {
        withLink: share.cards_with_link,
        cards: share.cards,
        viewed: share.cards_viewed,
      })}
    </p>
  );
}

function Reasons({ counts }: { counts: Record<string, number> }) {
  const t = useTranslations("reportCards.share");
  const tr = useTranslations("messaging.log.reasons");
  const locale = useLocale() as Locale;
  const shown = SHARE_GUARDIAN_REASONS.filter((code) => (counts[code] ?? 0) > 0);
  if (shown.length === 0) return null;
  return (
    <div className="space-y-1">
      <h4 className="text-sm font-semibold text-ink">{t("skipped")}</h4>
      <ul className="space-y-1 text-sm text-ink">
        {shown.map((code) => (
          <li key={code} className="flex justify-between gap-4">
            <span>{code === "already_sent" ? t("alreadySent") : tr(code)}</span>
            <span className="num">{formatCount(counts[code] ?? 0, locale)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function PreviewBody({ preview }: { preview: MessagesPreview }) {
  const t = useTranslations("reportCards.share");
  const tr = useTranslations("messaging.log.reasons");
  const locale = useLocale() as Locale;
  const count = (n: number) => formatCount(n, locale) ?? "0";
  const cells: [string, string][] = [
    [t("students"), count(preview.students)],
    [t("recipients"), count(preview.recipients)],
    [t("cost"), formatInr(preview.estimated_cost_inr, locale) ?? "—"],
  ];
  const blocked = preview.blocked_reason;
  return (
    <section aria-label={t("previewLabel")} className="space-y-4">
      <dl className="grid gap-3 sm:grid-cols-3">
        {cells.map(([label, value]) => (
          <div key={label}>
            <dt className="text-sm text-ink-muted">{label}</dt>
            <dd className="num text-2xl font-semibold text-ink">
              <Value>{value}</Value>
            </dd>
          </div>
        ))}
      </dl>
      <p className="text-sm text-ink-muted">{t("costNote")}</p>
      <Reasons counts={preview.skipped_guardians} />
      {(preview.skipped_students.no_guardian ?? 0) > 0 ? (
        <p className="text-sm text-ink-muted">
          {t("noGuardian", { count: preview.skipped_students.no_guardian ?? 0 })}
        </p>
      ) : null}
      <div className="space-y-1">
        <h4 className="text-sm font-semibold text-ink">{t("wordingTitle")}</h4>
        <p className="rounded-md border border-border bg-surface-muted p-3 text-sm text-ink">
          {t("wording")}
        </p>
      </div>
      {blocked ? (
        <Alert tone="warning" title={t("blockedTitle")}>
          {blocked === "links_off" || blocked === "not_approved"
            ? t(blocked === "links_off" ? "offBody" : "notApproved")
            : tr.has(blocked as "no_optin")
              ? tr(blocked as "no_optin")
              : t("blockedOther")}
        </Alert>
      ) : preview.recipients === 0 ? (
        <p className="text-sm text-ink-muted">{t("nobody")}</p>
      ) : null}
    </section>
  );
}

function SendDialog({ batchId }: { batchId: string }) {
  const t = useTranslations("reportCards.share");
  const api = useBffClient("staff");
  const [open, setOpen] = useState(false);
  const [answer, setAnswer] = useState<{
    preview: MessagesPreview | null;
    error: unknown;
  } | null>(null);

  useEffect(() => {
    if (!open) return;
    let current = true;
    previewMessages(api, batchId)
      .then((out) => {
        if (current) setAnswer({ preview: out, error: undefined });
      })
      .catch((failure: unknown) => {
        if (current) setAnswer({ preview: null, error: failure });
      });
    return () => {
      current = false;
      setAnswer(null);
    };
  }, [api, open, batchId]);

  const preview = answer?.preview ?? null;
  const sendable = preview !== null && !preview.blocked_reason && preview.recipients > 0;
  return (
    <ActionDialog
      triggerLabel={t("send")}
      triggerVariant="secondary"
      open={open}
      onOpenChange={setOpen}
      title={t("sendTitle")}
      description={t("sendDescription")}
      confirmLabel={t("confirm", { count: preview?.recipients ?? 0 })}
      confirmDisabled={!sendable}
      consequence={sendable ? t("consequence") : undefined}
      schema={NO_FIELDS}
      errorNamespace="reportCards.share"
      invalidate={[SHARE_KEYS.batch(batchId)]}
      submit={(_, idempotencyKey) => {
        if (!preview) throw new Error("no preview");
        return sendMessages(api, batchId, preview.preview_token, idempotencyKey);
      }}
      renderResult={(result: MessagesSent, close) => (
        <>
          <Alert tone="success" live>
            {t("queued", { count: result.queued })}
          </Alert>
          <div className="flex justify-end">
            <Button onClick={close}>{t("done")}</Button>
          </div>
        </>
      )}
    >
      {() => (
        <>
          <ApiErrorAlert error={answer?.error} namespace="reportCards.share" />
          {preview ? (
            <PreviewBody preview={preview} />
          ) : answer?.error === undefined ? (
            <p role="status" className="text-sm text-ink-muted">
              {t("checking")}
            </p>
          ) : null}
        </>
      )}
    </ActionDialog>
  );
}

// --- one card: copy a guardian's link (FR-PUB-025) ----------------------------------------------

/**
 * "Parent link" on a card row: opens a dialog with the student's guardians; "Make link" creates
 * a new read-only link for that guardian (shown once, to copy and send or print). Each link
 * works for the school's configured days; generating the cards again withdraws it.
 */
export function CardLinkButton({ cardId, studentName }: { cardId: string; studentName: string }) {
  const t = useTranslations("reportCards.share");
  const can = useStaffCan();
  const [open, setOpen] = useState(false);
  if (!can(SHARE_PERM)) return null;
  return (
    <ActionDialog
      triggerLabel={t("cardLink")}
      triggerVariant="ghost"
      triggerSize="sm"
      triggerDescription={studentName}
      open={open}
      onOpenChange={setOpen}
      title={t("cardLinkTitle")}
      description={t("cardLinkDescription", { name: studentName })}
      confirmLabel={t("close")}
      confirmVariant="secondary"
      schema={NO_FIELDS}
      submit={() => Promise.resolve(null)}
    >
      {() => (open ? <CardLinks cardId={cardId} /> : null)}
    </ActionDialog>
  );
}

function CardLinks({ cardId }: { cardId: string }) {
  const t = useTranslations("reportCards.share");
  const api = useBffClient("staff");
  const card = useCardShare(cardId, true);
  const [made, setMade] = useState<{ guardianId: string; link: ParentLink } | null>(null);
  const make = useApiMutation(
    (guardianId: string) =>
      makeParentLink(api, cardId, guardianId).then((link) => ({ guardianId, link })),
    { invalidate: [SHARE_KEYS.card(cardId)], onSuccess: setMade },
  );
  if (card.status === "error") return <p className="text-sm text-ink-muted">{t("loadFailed")}</p>;
  if (card.status !== "ready") {
    return (
      <p role="status" className="text-sm text-ink-muted">
        {t("checking")}
      </p>
    );
  }
  const data = card.data;
  if (!data.shareable) {
    return (
      <Alert tone="info" title={t("blockedTitle")}>
        {data.blocked_reason === "links_off" ? t("offBody") : t("notApproved")}
      </Alert>
    );
  }
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-muted">
        {data.has_link ? (data.viewed ? t("cardViewed") : t("cardHasLink")) : t("cardNoLink")}
      </p>
      <ApiErrorAlert error={make.error} namespace="reportCards.share" />
      {data.guardians.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("noGuardians")}</p>
      ) : (
        <ul className="divide-y divide-line rounded-md border border-line">
          {data.guardians.map((g) => (
            <li key={g.guardian_id} className="space-y-3 px-4 py-3">
              <div className="flex flex-wrap items-center gap-3">
                <span className="min-w-0 flex-1 break-words">
                  {g.full_name}{" "}
                  <span className="text-sm text-ink-muted">
                    ({g.relationship}
                    {g.is_primary ? `, ${t("primary")}` : ""})
                  </span>
                </span>
                <Button
                  variant="secondary"
                  size="sm"
                  type="button"
                  onClick={() => make.mutate(g.guardian_id)}
                  disabled={make.isPending}
                  aria-label={t("makeLinkFor", { name: g.full_name })}
                >
                  {t("makeLink")}
                </Button>
              </div>
              {made?.guardianId === g.guardian_id ? <LinkOnce link={made.link} /> : null}
            </li>
          ))}
        </ul>
      )}
      <p className="text-sm text-ink-muted">{t("linkNote", { days: data.link_days })}</p>
    </div>
  );
}

function LinkOnce({ link }: { link: ParentLink }) {
  const t = useTranslations("reportCards.share");
  const id = useId();
  const [copied, setCopied] = useState<"idle" | "copied" | "failed">("idle");
  async function copy() {
    try {
      await navigator.clipboard.writeText(link.url);
      setCopied("copied");
    } catch {
      setCopied("failed");
    }
  }
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{t("linkLabel")}</Label>
      <div className="flex gap-2">
        <Input id={id} readOnly value={link.url} spellCheck={false} className="font-mono" />
        <Button type="button" variant="secondary" onClick={() => void copy()}>
          {t("copy")}
        </Button>
      </div>
      <p className="text-sm text-ink-muted" role="status">
        {copied === "copied"
          ? t("copied")
          : copied === "failed"
            ? t("copyFailed")
            : t("validUntil", { date: formatDate(link.expires_at) ?? "" })}
      </p>
    </div>
  );
}
