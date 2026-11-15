"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { COMPLIANCE_READ, SAFETY_KEYS, fetchPolicyTemplates } from "./safety-data";

/**
 * Policy texts the school can start from (FR-KB-122..FR-KB-125; D89), such as "Use of AI
 * tools by staff". The facts in the text (the AI provider, its region, whether zero data
 * retention is confirmed, how long questions are kept) come from SchoolOS's configuration
 * now. Nothing is saved here: the office prints the text (or saves it as PDF), edits it if it
 * wants, and adds the PDF as a policy in the library.
 */
export function PolicyTemplatesScreen() {
  const t = useTranslations("policyTemplates");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const tco = useTranslations("compliance");
  const tp = useTranslations("compliancePolicies");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(COMPLIANCE_READ);
  const templates = useQuery({
    queryKey: SAFETY_KEYS.templates,
    queryFn: () => fetchPolicyTemplates(api),
    enabled: allowed,
    retry: false,
  });

  const header = (
    <div data-print="hide">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[
          { label: tn("home"), href: "/" },
          { label: tco("title"), href: "/compliance" },
          { label: tp("title"), href: "/compliance/policies" },
          { label: t("title") },
        ]}
      />
    </div>
  );
  if (!meLoaded || (allowed && templates.isPending)) {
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
        <Alert tone="info" title={tp("noPermissionTitle")}>
          {tp("noPermissionBody")}
        </Alert>
      </div>
    );
  }
  if (templates.isError || !templates.data) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="danger" title={tc("loadErrorTitle")}>
          {tc("loadErrorBody")}
        </Alert>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {header}
      <p className="max-w-3xl text-sm text-ink-muted" data-print="hide">
        {t("howTo")}
      </p>
      {templates.data.items.map((template) => (
        <article
          key={template.key}
          className="max-w-3xl space-y-4 rounded-lg border border-border bg-surface p-5 print:border-0 print:p-0"
          aria-labelledby={`template-${template.key}`}
        >
          <header className="space-y-1">
            <p className="text-sm text-ink-muted">{template.school_name}</p>
            <h2 id={`template-${template.key}`} className="text-xl font-semibold text-ink">
              {template.title}
            </h2>
            <p className="num text-sm text-ink-muted">
              {t("version", { version: template.version })}
            </p>
          </header>
          {template.sections.map((section) => (
            <section key={section.heading} className="space-y-1">
              <h3 className="font-semibold text-ink">{section.heading}</h3>
              <p className="text-ink">{section.text}</p>
            </section>
          ))}
          <div className="flex flex-wrap gap-3" data-print="hide">
            <Button variant="secondary" onClick={() => window.print()}>
              <Icon name="printer" className="size-4" />
              {t("print")}
            </Button>
          </div>
          <p className="text-sm text-ink-muted" data-print="hide">
            {t("factsNote")}
          </p>
        </article>
      ))}
    </div>
  );
}
