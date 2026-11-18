"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { ButtonLink } from "@/components/ui/Button";
import { TENANT_SUSPENDED_EVENT } from "@/lib/bff/fetch";
import { ApiError } from "@/lib/bff/query";
import { STAFF_ME_KEY, useStaffMeQuery } from "@/lib/bff/staff-me";

export type SchoolStatus = "active" | "suspended" | "offboarding";

/** Roles that keep Plan & billing while the school is paused (16 §5.5, BR-08). */
const KEEPS_ACCESS = ["owner", "principal"];

/**
 * Suspended-school banner (FR-PLT-004, BR-08, 16 §5.5), driven by GET /me `tenant_status`.
 * The owner and principal still read /me and see what they can still do (Plan & billing);
 * everyone else gets 403 `tenant_suspended` from /me and every other route, so that code (or
 * the BFF client's TENANT_SUSPENDED_EVENT from any screen) also shows the banner. The server
 * layout passes the status it saw, so the banner is there from the first paint.
 */
export function SuspendedBanner({ initialStatus = "active" }: { initialStatus?: SchoolStatus }) {
  const t = useTranslations("suspended");
  const ta = useTranslations("admin.suspended");
  const queryClient = useQueryClient();
  const me = useStaffMeQuery();
  const [announced, setAnnounced] = useState(false);

  useEffect(() => {
    const onSuspended = () => {
      setAnnounced(true);
      // /me tells the owner and principal apart from other staff. A refused /me fires this
      // event itself while it is still being read: asking again then would cancel that read
      // and start another, in an endless loop of calls. The answer on its way is fresh.
      if (queryClient.isFetching({ queryKey: STAFF_ME_KEY }) > 0) return;
      void queryClient.invalidateQueries({ queryKey: STAFF_ME_KEY });
    };
    window.addEventListener(TENANT_SUSPENDED_EVENT, onSuspended);
    return () => window.removeEventListener(TENANT_SUSPENDED_EVENT, onSuspended);
  }, [queryClient]);

  const refused = me.error instanceof ApiError && me.error.code === "tenant_suspended";
  // A refused refetch keeps the last good /me as `data` (TanStack Query), which may still say
  // "active": the refusal is the newer answer, so that old /me no longer counts.
  const current = refused ? undefined : me.data;
  const status: SchoolStatus =
    current?.tenant_status ??
    (refused || announced
      ? initialStatus === "offboarding"
        ? "offboarding"
        : "suspended"
      : initialStatus);
  if (status === "active") return null;

  const keepsAccess = current?.roles.some((role) => KEEPS_ACCESS.includes(role)) ?? false;
  const canSeeBilling = current?.permissions.includes("tenant.billing.read") ?? false;
  // FR-ADM-001: the full data export stays open to its holders (the owner) while paused.
  const canExport = current?.permissions.includes("tenant.export_all") ?? false;
  const kind = status === "offboarding" ? "offboarding" : "suspended";

  return (
    <section aria-label={t("label")} className="mb-6" data-print="hide">
      {/* Calm warning tone: nothing is broken or lost, access is paused (the text says so). */}
      <Alert tone="warning" title={t(`${kind}.title`)}>
        <p>{keepsAccess ? t(`${kind}.leaderBody`) : t(`${kind}.staffBody`)}</p>
        <p className="mt-1">{t("nothingDeleted")}</p>
        {keepsAccess && (canSeeBilling || canExport) ? (
          <p className="mt-3 flex flex-wrap gap-3">
            {canSeeBilling ? (
              <ButtonLink href="/settings/billing" variant="secondary" size="sm">
                {t("billingLink")}
              </ButtonLink>
            ) : null}
            {canExport ? (
              <ButtonLink href="/settings/data-export" variant="secondary" size="sm">
                {ta("exportLink")}
              </ButtonLink>
            ) : null}
          </p>
        ) : null}
      </Alert>
    </section>
  );
}
