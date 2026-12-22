"use client";

import type { TenantProfile } from "@schoolos/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useRef, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { useRouter } from "@/i18n/navigation";
import { ApiError, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { ifMatch } from "./data";

const FEES_STATUS_KEY = ["staff", "fees", "switch-status"] as const;
/** GET /fees/status answers holders of any of these (nav-access.test.ts checks the list). */
export const FEE_STATUS_READERS = [
  "finance.read",
  "fee.collect",
  "fee.manage",
  "fee.concession.request",
  "fee.concession.approve",
  "fee.receipt.cancel",
  "fee.refund.request",
  "fee.refund.approve",
  "fee.report",
  "fee.reconcile",
] as const;

/**
 * The school's own switch for fees and receipts (FR-FEE-001, FR-LIVE-003): `fees_enabled`, off
 * by default, saved with `PATCH /tenant` (`tenant.settings.manage`, If-Match; the API may ask
 * for a fresh MFA sign-in). Fees also need SchoolOS to have opened them for the school (the
 * operator's `fees.enabled` flag), so while the switch is on and the fee routes still answer 404
 * the card says who to ask. Turning fees off hides the screens and keeps every fee record.
 */
export function FeesSwitchCard({
  tenant,
  manage,
  tenantKey,
}: {
  tenant: TenantProfile;
  manage: boolean;
  tenantKey: readonly unknown[];
}) {
  const t = useTranslations("schoolSettings.feesSwitch");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const router = useRouter();
  const can = useStaffCan();
  const inFlight = useRef(false);
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const on = tenant.settings.fees_enabled ?? false;
  const status = useQuery({
    queryKey: [...FEES_STATUS_KEY, tenant.version],
    queryFn: () => unwrap(api.GET("/api/v1/fees/status")),
    // Asked only for people the route answers (FR-SHW-001): a teacher reads this page too.
    enabled: on && can(FEE_STATUS_READERS),
    retry: false,
  });
  // 404 module_hidden while the school's switch is on: SchoolOS has not opened fees yet. Any
  // other failure (403 for someone without fee access) says nothing about it.
  const waiting = on && status.error instanceof ApiError && status.error.status === 404;

  async function save() {
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setSaved(false);
    setError(undefined);
    try {
      await unwrap(
        api.PATCH("/api/v1/tenant", {
          headers: { "If-Match": ifMatch(tenant.version) },
          body: { fees_enabled: !on },
        }),
      );
      setSaved(true);
      await queryClient.invalidateQueries({ queryKey: tenantKey });
      // The Fees group of the menu is worked out on the server.
      router.refresh();
    } catch (failure) {
      setError(failure);
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return (
    <Card title={t("title")} description={t("description")}>
      <div className="space-y-3">
        <p className="text-sm">
          {t("current")} <strong>{on ? t("on") : t("off")}</strong>
        </p>
        {waiting ? (
          <Alert tone="warning" title={t("waitingTitle")}>
            {t("waitingBody")}
          </Alert>
        ) : null}
        {manage ? (
          <Button variant="secondary" size="sm" disabled={pending} onClick={() => void save()}>
            {pending ? tc("working") : on ? t("turnOff") : t("turnOn")}
          </Button>
        ) : null}
        {manage && on ? <p className="text-sm text-ink-muted">{t("offNote")}</p> : null}
        <div role="status" aria-live="polite">
          {saved ? <p className="text-sm">{on ? t("savedOn") : t("savedOff")}</p> : null}
        </div>
        <ApiErrorAlert error={error} />
      </div>
    </Card>
  );
}
