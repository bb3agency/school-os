"use client";

import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { ButtonLink } from "@/components/ui/Button";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { TabNav, type TabNavItem } from "@/components/ui/TabNav";
import { ApiError } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import {
  ADMISSIONS_MANAGE,
  ADMISSIONS_READ,
  ADMISSIONS_REPORTS,
  RECEIPT_READERS,
  STUDENT_READ,
  SETTINGS_MANAGE,
  type FollowUpState,
  type Stage,
} from "./data";

export type AdmissionsTab = "register" | "today" | "board" | "reports" | "settings";

const STAGE_VARIANTS: Record<Stage, PillVariant> = {
  new: "progress",
  contacted: "progress",
  visit_scheduled: "date",
  visited: "tag",
  application: "tag",
  interaction_scheduled: "date",
  offered: "review",
  fee_paid: "review",
  admitted: "positive",
  closed_lost: "tag",
};

export function StagePill({ stage }: { stage: Stage }) {
  const t = useTranslations("admissions.stage");
  return <Pill variant={STAGE_VARIANTS[stage]}>{t(stage)}</Pill>;
}

export function FollowUpPill({ state }: { state: FollowUpState }) {
  const t = useTranslations("admissions.followUp");
  if (state === "none" || state === "upcoming") return null;
  return (
    <Pill
      variant={state === "overdue" ? "negative" : "review"}
      icon={state === "overdue" ? "alert" : null}
    >
      {t(state)}
    </Pill>
  );
}

/** The desk's tabs: each one only for those who may open it. */
export function AdmissionsTabs({ active }: { active: AdmissionsTab }) {
  const t = useTranslations("admissions.tabs");
  const can = useStaffCan();
  const items: TabNavItem[] = [];
  if (can(ADMISSIONS_READ)) {
    items.push(
      { id: "register", href: "/admissions", label: t("register") },
      { id: "today", href: "/admissions/today", label: t("today") },
      { id: "board", href: "/admissions/board", label: t("board") },
    );
  }
  if (can(ADMISSIONS_REPORTS))
    items.push({ id: "reports", href: "/admissions/reports", label: t("reports") });
  if (can(SETTINGS_MANAGE))
    items.push({ id: "settings", href: "/admissions/settings", label: t("settings") });
  if (items.length < 2) return null;
  return <TabNav label={t("label")} items={items} activeId={active} />;
}

export function AdmissionsHeader({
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
  const t = useTranslations("admissions");
  return (
    <PageHeader
      title={title}
      description={description}
      actions={actions}
      sticky={sticky}
      breadcrumb={[
        { label: tn("home"), href: "/" },
        ...(crumbs.length
          ? [{ label: t("title"), href: "/admissions" }, ...crumbs]
          : [{ label: t("title") }]),
      ]}
    />
  );
}

/** The desk is switched off (404 module_hidden): say so and point the settings holder at it. */
export function isHidden(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404 && error.code === "module_hidden";
}

export function HiddenNotice() {
  const t = useTranslations("admissions");
  const can = useStaffCan();
  return (
    <Alert tone="info" title={t("hiddenTitle")}>
      <p>{t("hiddenBody")}</p>
      {can(SETTINGS_MANAGE) ? (
        <p className="mt-2">
          <ButtonLink href="/admissions/settings" variant="secondary" size="sm">
            {t("hiddenAction")}
          </ButtonLink>
        </p>
      ) : null}
    </Alert>
  );
}

export function NoPermission() {
  const t = useTranslations("admissions");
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

export function useAdmissionsCan() {
  const can = useStaffCan();
  return {
    read: can(ADMISSIONS_READ),
    manage: can(ADMISSIONS_MANAGE),
    reports: can(ADMISSIONS_REPORTS),
    /** FR-ENQ-042: the admission fee receipt link only for roles that can open it. */
    receipt: can(RECEIPT_READERS),
    /** FR-ENQ-043: the student record link only for roles that can read students. */
    student: can(STUDENT_READ),
  };
}
