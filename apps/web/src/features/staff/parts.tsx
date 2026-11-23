"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { TabNav, type TabNavItem } from "@/components/ui/TabNav";
import { Toggle } from "@/components/ui/Toggle";
import { useRouter } from "@/i18n/navigation";
import { ApiError, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { STAFF_KEYS, STAFF_PERM, ifMatch, type SafetyState } from "./data";

export type StaffTab = "people" | "safety" | "trainings";

const TENANT_KEY = ["staff", "tenant"] as const;

const SAFETY_VARIANTS: Record<SafetyState, PillVariant> = {
  clear: "positive",
  due_soon: "review",
  lapsed: "negative",
  pending: "progress",
  adverse: "negative",
  missing: "tag",
};

/** A check's state, always in words (never colour alone). */
export function SafetyPill({ state }: { state: SafetyState }) {
  const t = useTranslations("staffRegister.state");
  const alert = state === "lapsed" || state === "adverse";
  return (
    <Pill variant={SAFETY_VARIANTS[state]} icon={alert ? "alert" : null}>
      {t(state)}
    </Pill>
  );
}

/** The register's tabs, each only for those who may open it. */
export function StaffTabs({ active }: { active: StaffTab }) {
  const t = useTranslations("staffRegister.tabs");
  const can = useStaffCan();
  const items: TabNavItem[] = [];
  if (can(STAFF_PERM.read))
    items.push({ id: "people", href: "/staff-register", label: t("people") });
  if (can(STAFF_PERM.safetyRead))
    items.push({ id: "safety", href: "/staff-register/safety", label: t("safety") });
  if (can(STAFF_PERM.read))
    items.push({ id: "trainings", href: "/staff-register/trainings", label: t("trainings") });
  if (items.length < 2) return null;
  return <TabNav label={t("label")} items={items} activeId={active} />;
}

export function StaffHeader({
  title,
  description,
  actions,
  crumbs = [],
  sticky = false,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  crumbs?: { label: string; href?: string }[];
  /** A record page (one person or enquiry): keep the header in view (docs/17 §5). */
  sticky?: boolean;
}) {
  const tn = useTranslations("school.nav");
  const t = useTranslations("staffRegister");
  return (
    <PageHeader
      title={title}
      description={description}
      actions={actions}
      sticky={sticky}
      breadcrumb={[
        { label: tn("home"), href: "/" },
        ...(crumbs.length
          ? [{ label: t("title"), href: "/staff-register" }, ...crumbs]
          : [{ label: t("title") }]),
      ]}
    />
  );
}

/** The register is switched off (404 module_hidden). */
export function isHidden(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404 && error.code === "module_hidden";
}

/** Switched off: say so; the settings holder may switch it on here (PATCH /tenant, If-Match). */
export function HiddenNotice() {
  const t = useTranslations("staffRegister.hidden");
  const can = useStaffCan();
  return (
    <div className="space-y-4">
      <Alert tone="info" title={t("title")}>
        {t("body")}
      </Alert>
      {can(STAFF_PERM.settings) ? <RegisterSwitch /> : null}
    </div>
  );
}

/**
 * The school's switch `staff_register_enabled` (FR-STF-001; PATCH /tenant, If-Match). After a
 * change the shell is rendered again (`router.refresh()`), so the register's menu entry appears
 * or goes without a reload (the layout reads `modules_hidden` on the server).
 */
export function RegisterSwitch() {
  const t = useTranslations("staffRegister.hidden");
  const api = useBffClient("staff");
  const router = useRouter();
  const queryClient = useQueryClient();
  const tenant = useQuery({
    queryKey: TENANT_KEY,
    queryFn: () => unwrap(api.GET("/api/v1/tenant")),
    retry: false,
  });
  const [error, setError] = useState<unknown>(undefined);
  const [pending, setPending] = useState(false);
  if (!tenant.data) return tenant.error ? <ApiErrorAlert error={tenant.error} /> : null;
  const school = tenant.data;
  async function toggle(next: boolean) {
    setPending(true);
    setError(undefined);
    try {
      await unwrap(
        api.PATCH("/api/v1/tenant", {
          headers: { "If-Match": ifMatch(school.version) },
          body: { staff_register_enabled: next },
        }),
      );
      await queryClient.invalidateQueries({ queryKey: TENANT_KEY });
      await queryClient.invalidateQueries({ queryKey: STAFF_KEYS.all });
      router.refresh();
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }
  return (
    <div className="space-y-3 rounded-lg border border-line bg-surface p-4">
      <Toggle
        label={t("switch")}
        description={t("switchHint")}
        checked={school.settings.staff_register_enabled ?? false}
        disabled={pending}
        onCheckedChange={(next) => void toggle(next)}
        labelFirst
      />
      <Alert tone="warning" title={t("privacyTitle")}>
        {t("privacyBody")}
      </Alert>
      <ApiErrorAlert error={error} namespace="staffRegister" />
    </div>
  );
}

export function NoPermission() {
  const t = useTranslations("staffRegister");
  return (
    <Alert tone="info" title={t("noPermissionTitle")}>
      {t("noPermissionBody")}
    </Alert>
  );
}

export function Loading() {
  const tc = useTranslations("common");
  return <LoadingState label={tc("loading")} />;
}

/** Loading, switched off, or failed: what to show instead of the page body (null: ready). */
export function QueryGate({
  query,
}: {
  query: { isPending: boolean; error: unknown; data?: unknown };
}): ReactNode {
  if (query.isPending) return <Loading />;
  if (isHidden(query.error)) return <HiddenNotice />;
  if (query.error || query.data === undefined) return <ApiErrorAlert error={query.error} />;
  return null;
}
