"use client";

import { useTranslations } from "next-intl";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { ApiError, isTransientError } from "@/lib/bff/query";
import { formatDateTime } from "@/lib/format";
import { useOnline } from "@/lib/use-online";

/**
 * The parts of unsaved entry recovery shared by the entry grids (ADR-0078, lead decision D95;
 * docs/17 §4.1 "Entry recovery"): the offline line, the "unsaved entries" offer and the failed
 * save with Retry. English strings under `entryRecovery`.
 */

/** "You are offline" while `navigator.onLine` is false (FR-ATT-081, FR-MRK-062). */
export function OfflineNotice() {
  const t = useTranslations("entryRecovery");
  const online = useOnline();
  if (online) return null;
  return (
    <Alert tone="warning" title={t("offlineTitle")} live>
      {t("offlineBody")}
    </Alert>
  );
}

/**
 * A kept draft found when the screen opened: "You have unsaved entries from 10:42" with
 * Restore and Discard. Nothing is put back or sent until the person chooses (FR-MRK-061).
 */
export function DraftOffer({
  savedAt,
  count,
  onRestore,
  onDiscard,
}: {
  savedAt: number;
  count: number;
  onRestore: () => void;
  onDiscard: () => void;
}) {
  const t = useTranslations("entryRecovery");
  const time = formatDateTime(new Date(savedAt).toISOString()) ?? "";
  return (
    <Alert tone="info" title={t("offerTitle", { time })}>
      <p>{t("offerBody", { count })}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button onClick={onRestore}>{t("restore")}</Button>
        <Button variant="secondary" onClick={onDiscard}>
          {t("discard")}
        </Button>
      </div>
    </Alert>
  );
}

/**
 * The save did not reach the school (no network, a timeout, server trouble, rate limit):
 * the entries stay and Retry sends the same save again with the same Idempotency-Key, so a
 * save whose answer was lost is never recorded twice (FR-MRK-063). Other failures (a refusal
 * with a reason) are left to the screen's own error alert.
 */
export function isUnreachedSave(error: unknown): boolean {
  if (error === undefined || error === null) return false;
  // 409 idempotency_in_progress: the first try is still running at the school; retry later.
  if (error instanceof ApiError && error.code === "idempotency_in_progress") return true;
  return isTransientError(error);
}

export function SaveFailedAlert({
  onRetry,
  pending,
  kept,
}: {
  onRetry: () => void;
  pending: boolean;
  /** A copy is kept on this computer too (false: blocked storage, this page only). */
  kept: boolean;
}) {
  const t = useTranslations("entryRecovery");
  const online = useOnline();
  return (
    <Alert tone="danger" title={t("failedTitle")} live>
      <p>{online ? t("failedBodyUnreached") : t("failedBodyOffline")}</p>
      <p className="mt-1">{kept ? t("keptHere") : t("keptPageOnly")}</p>
      <div className="mt-3">
        <Button
          variant="secondary"
          onClick={onRetry}
          disabled={pending}
          aria-disabled={pending || undefined}
        >
          {pending ? t("retrying") : t("retry")}
        </Button>
      </div>
    </Alert>
  );
}
