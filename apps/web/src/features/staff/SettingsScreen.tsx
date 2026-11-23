"use client";

import { useTranslations } from "next-intl";
import { PageHeader } from "@/components/ui/PageHeader";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { STAFF_PERM } from "./data";
import { Loading, NoPermission, RegisterSwitch } from "./parts";

/**
 * Where the school's settings holder turns the staff register on or off (FR-STF-001,
 * FR-STF-039; lead decision D103, PO to confirm). The register's own menu entry shows only while
 * the switch is on, and the owner holds no `staff.read` (ADR-0067 decision 6), so the switch has
 * its own entry for `tenant.settings.manage` holders, as the admissions desk and progress cards
 * do. Turning it off hides the register; what was recorded is kept.
 */
export function SettingsScreen() {
  const t = useTranslations("staffRegister.settings");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
    />
  );
  return (
    <div className="space-y-5">
      {header}
      {!meLoaded ? <Loading /> : can(STAFF_PERM.settings) ? <RegisterSwitch /> : <NoPermission />}
    </div>
  );
}
