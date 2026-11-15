"use client";

import type { components } from "@schoolos/api-client";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";

export type AiDataHandling = components["schemas"]["DataHandlingOut"];
export const AI_DATA_KEY = ["staff", "knowledge", "data-handling"] as const;
const ALLOWED = ["kb.ask", "tenant.settings.manage"] as const;

/**
 * "How SchoolOS AI handles your data" (FR-KB-118..FR-KB-121; D89). Every fact on this page is
 * read from SchoolOS's configuration when the page loads: the AI provider and where it runs,
 * whether zero data retention is confirmed for this deployment ("Not confirmed" until it is),
 * whether the school's AI is on, what each AI feature sends and never sends, and how long
 * questions are kept. No claim here goes beyond what the configuration says.
 */
export function AiDataScreen() {
  const t = useTranslations("aiData");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = ALLOWED.some((p) => can(p));
  const facts = useQuery({
    queryKey: AI_DATA_KEY,
    queryFn: () => unwrap(api.GET("/api/v1/knowledge/data-handling")),
    enabled: allowed,
    retry: false,
  });

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
    />
  );
  if (!meLoaded || (allowed && facts.isPending)) {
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
        <Alert tone="info" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      </div>
    );
  }
  if (facts.isError || !facts.data) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="danger" title={tc("loadErrorTitle")}>
          {tc("loadErrorBody")}
        </Alert>
      </div>
    );
  }
  const f = facts.data;
  const confirmed = f.zero_data_retention === "confirmed";
  return (
    <div className="space-y-5">
      {header}
      {f.offline && f.offline_note ? <Alert tone="info">{f.offline_note}</Alert> : null}
      <Card title={t("whereTitle")}>
        <dl className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1">
            <dt className="text-sm text-ink-muted">{t("provider")}</dt>
            <dd className="font-semibold text-ink">{f.provider}</dd>
          </div>
          <div className="space-y-1">
            <dt className="text-sm text-ink-muted">{t("region")}</dt>
            <dd className="font-semibold text-ink">
              {f.model_region_label} <span className="num text-ink-muted">({f.model_region})</span>
            </dd>
            <dd className="text-sm text-ink-muted">
              {f.region_in_india ? t("inIndia") : t("notInIndia")}
            </dd>
          </div>
          <div className="space-y-1 sm:col-span-2">
            <dt className="text-sm text-ink-muted">{t("zdr")}</dt>
            <dd>
              <Pill variant={confirmed ? "done" : "review"}>
                {confirmed ? t("zdrConfirmed") : t("zdrNotConfirmed")}
              </Pill>
            </dd>
            <dd className="text-sm text-ink">{f.zero_data_retention_text}</dd>
          </div>
          <div className="space-y-1 sm:col-span-2">
            <dt className="text-sm text-ink-muted">{t("schoolSwitch")}</dt>
            <dd className="text-ink">{f.school_ai_enabled ? t("aiOn") : t("aiOff")}</dd>
          </div>
        </dl>
      </Card>
      <Card title={t("featuresTitle")}>
        <ul className="divide-y divide-border">
          {f.features.map((feature) => (
            <li key={feature.key} className="grid gap-3 py-4 md:grid-cols-2">
              <h3 className="font-semibold text-ink md:col-span-2">{feature.title}</h3>
              <div>
                <p className="text-sm font-semibold text-ink">{t("sends")}</p>
                <ul className="mt-1 list-disc space-y-1 ps-5 text-sm text-ink">
                  {feature.sends.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
              <div>
                <p className="text-sm font-semibold text-ink">{t("never")}</p>
                <ul className="mt-1 list-disc space-y-1 ps-5 text-sm text-ink">
                  {feature.never.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
            </li>
          ))}
        </ul>
      </Card>
      <Card title={t("alwaysTitle")}>
        <ul className="list-disc space-y-1 ps-5 text-ink">
          {f.always.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </Card>
      <Card title={t("retentionTitle")}>
        <ul className="list-disc space-y-1 ps-5 text-ink">
          {f.retention.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </Card>
      {can("compliance.manage") ? (
        <div className="flex flex-wrap items-center gap-3">
          <ButtonLink variant="secondary" href="/compliance/policies/templates">
            {t("policyLink")}
          </ButtonLink>
          <p className="text-sm text-ink-muted">{t("policyHint")}</p>
        </div>
      ) : null}
    </div>
  );
}
