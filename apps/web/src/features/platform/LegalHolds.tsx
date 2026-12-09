"use client";

import type { LegalHolds, Offboarding } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatCount, formatDateTime } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import { reason } from "@/lib/validation";
import { PK } from "./data";
import { ReasonField } from "./SubscriptionActions";

/**
 * Legal holds before deletion (FR-PLT-031..034; ADR-0059 follow-up; D88): operators see only how
 * many holds a school has in force, never a hold, student or reason. While any is in force the
 * deletion job waits, unless two operators approve an override with a reason.
 */

export const legalHoldsKey = (schoolId: string) => [...PK.tenant(schoolId), "legal-holds"] as const;

/** GET …/offboarding/legal-holds (platform.tenants.offboard). */
export function useLegalHolds(schoolId: string, enabled: boolean): Loadable<LegalHolds> {
  const api = useBffClient("operator");
  return useApiQuery(
    legalHoldsKey(schoolId),
    () =>
      unwrap(
        api.GET("/api/v1/platform/tenants/{tenant_id}/offboarding/legal-holds", {
          params: { path: { tenant_id: schoolId } },
        }),
      ),
    { enabled },
  );
}

/** The warning while holds are in force (null when none, unknown or not counted). */
export function LegalHoldsWarning({ holds }: { holds: Loadable<LegalHolds> }) {
  const t = useTranslations("platform.schoolDetail.legalHolds");
  const locale = useLocale();
  if (holds.status !== "ready") return null;
  const { active, available, blocks_deletion: blocks } = holds.data;
  if (!available) {
    return <Alert tone="info">{t("notCounted")}</Alert>;
  }
  if (!active) return null;
  const count = formatCount(active, locale) ?? String(active);
  return (
    <Alert tone={blocks ? "warning" : "info"} title={t("title", { count: active, shown: count })}>
      {blocks ? t("blocks") : t("overridden")}
    </Alert>
  );
}

/** FR-PLT-033: an override asked for and not approved before it expires (two-person TTL). */
export function overrideRequestLive(
  run: Pick<Offboarding, "hold_override_requested_at" | "hold_override_request_expires_at">,
  at: number = Date.now(),
): boolean {
  const expires = run.hold_override_request_expires_at;
  return run.hold_override_requested_at != null && expires != null && Date.parse(expires) > at;
}

const overrideSchema = z.object({ reason });
const INVALIDATE = [PK.tenants, PK.dashboard] as const;

/**
 * The two-person override (POST …/offboarding:hold-override, then …:approve by a different
 * operator), offered only before the deletion starts and while holds block it. Whoever asked may
 * take it back while it waits; an expired one is simply asked again (FR-PLT-142).
 */
export function HoldOverrideActions({
  schoolId,
  run,
  holds,
  meId,
}: {
  schoolId: string;
  run: Offboarding;
  holds: Loadable<LegalHolds>;
  meId: string | undefined;
}) {
  const t = useTranslations("platform.schoolDetail.legalHolds");
  const api = useBffClient("operator");
  const path = { tenant_id: schoolId };
  const invalidate = [...INVALIDATE, legalHoldsKey(schoolId)] as const;
  if (holds.status !== "ready" || !holds.data.blocks_deletion) return null;
  if (run.state !== "awaiting_export" && run.state !== "scheduled") return null;
  const expires = run.hold_override_request_expires_at ?? null;
  const live = overrideRequestLive(run);
  return (
    <>
      {!live ? (
        <ActionDialog
          triggerLabel={t("requestOverride")}
          triggerVariant="danger"
          title={t("requestOverrideTitle")}
          description={t("requestOverrideBody")}
          note={t("twoPersonNote")}
          confirmLabel={t("requestOverride")}
          confirmVariant="danger"
          schema={overrideSchema}
          invalidate={invalidate}
          submit={(input) =>
            unwrap(
              api.POST("/api/v1/platform/tenants/{tenant_id}/offboarding:hold-override", {
                params: { path },
                body: { reason: input.reason },
              }),
            )
          }
        >
          {(errors) => <ReasonField error={errors.reason} label={t("reason")} />}
        </ActionDialog>
      ) : null}
      {live && meId !== undefined && run.hold_override_requested_by !== meId ? (
        <ActionDialog
          triggerLabel={t("approveOverride")}
          triggerVariant="danger"
          title={t("approveOverrideTitle")}
          description={t("approveOverrideBody", {
            reason: run.hold_override_reason ?? "",
            count: run.hold_override_holds ?? 0,
          })}
          note={t("twoPersonNote")}
          confirmLabel={t("approveOverride")}
          confirmVariant="danger"
          stepUp
          schema={z.object({})}
          invalidate={invalidate}
          submit={() =>
            unwrap(
              api.POST("/api/v1/platform/tenants/{tenant_id}/offboarding:hold-override:approve", {
                params: { path },
                // The request on screen (FR-QA5-168): one asked again meanwhile answers 409.
                body: { requested_at: run.hold_override_requested_at ?? "" },
              }),
            )
          }
        />
      ) : null}
      {live && meId !== undefined && run.hold_override_requested_by === meId ? (
        <ActionDialog
          triggerLabel={t("withdrawOverride")}
          triggerVariant="secondary"
          title={t("withdrawOverrideTitle")}
          description={t("withdrawOverrideBody")}
          confirmLabel={t("withdrawOverride")}
          schema={z.object({})}
          invalidate={invalidate}
          submit={() =>
            unwrap(
              api.POST("/api/v1/platform/tenants/{tenant_id}/offboarding:hold-override:withdraw", {
                params: { path },
              }),
            )
          }
        />
      ) : null}
      {live ? (
        <p className="w-full text-sm text-ink-muted">
          {t("overridePending", { date: formatDateTime(expires) ?? "" })}
        </p>
      ) : null}
    </>
  );
}
