import type { OperatorMe } from "@schoolos/api-client";
import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";
import { StepUpHost } from "@/components/session/StepUpHost";
import { PlatformShell } from "@/components/shell/PlatformShell";
import { ClientMessages } from "@/i18n/ClientMessages";
import { uiLocale } from "@/i18n/languages";
import { apiGetAsSession, platformEnabled, requireOperator } from "@/server/session/rsc";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale: uiLocale(locale), namespace: "metadata" });
  return { title: { default: t("platformTitle"), template: t("pageTitle", { page: "%s" }) } };
}

/**
 * Control-plane panel (C14): needs an operator session from the operators' own
 * sign-in page (two-step always; ADR-0080). Switched off on dedicated hosts. The menu shows what the
 * operator's roles allow (GET /platform/me); the API checks every call regardless.
 */
export default async function PlatformLayout({ children }: { children: ReactNode }) {
  if (!platformEnabled()) notFound();
  const session = await requireOperator();
  const me = await apiGetAsSession<OperatorMe>("operator", "/api/v1/platform/me");
  // WP-04: the browser gets the operator console's message namespaces only.
  return (
    <ClientMessages scope="platform">
      <PlatformShell
        account={{ displayName: session.displayName, roles: me?.data?.roles ?? null }}
        permissions={me?.data?.permissions ?? null}
      >
        {/* A step-up keeps what the operator typed, such as the provision wizard (ADR-0018). */}
        <StepUpHost sessionKind="operator" />
        {children}
      </PlatformShell>
    </ClientMessages>
  );
}
