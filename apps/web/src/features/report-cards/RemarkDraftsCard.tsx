"use client";

import type { TenantProfile } from "@schoolos/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { ifMatch } from "./data";

type Drafting = "off" | "phrase_bank" | "ai";
const CHOICES: readonly Drafting[] = ["off", "phrase_bank", "ai"];

/**
 * "Draft remarks" for report cards (ADR-0065; FR-RC-031): off by default; `phrase_bank` drafts
 * from the school's phrase bank only (no AI); `ai` also lets the AI rewrite each draft from the
 * child's own results and attendance band. Holders of `tenant.settings.manage` change it (a
 * recent MFA sign-in; 428 is handled globally); the API audits the value.
 */
export function RemarkDraftsCard({
  tenant,
  manage,
  tenantKey,
}: {
  tenant: TenantProfile;
  manage: boolean;
  tenantKey: readonly unknown[];
}) {
  const t = useTranslations("reportCards.draftSetting");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const current: Drafting = tenant.settings.remark_drafts ?? "off";

  async function save(value: Drafting) {
    setPending(true);
    setSaved(false);
    setError(undefined);
    try {
      await unwrap(
        api.PATCH("/api/v1/tenant", {
          headers: { "If-Match": ifMatch(tenant.version) },
          body: { remark_drafts: value },
        }),
      );
      setSaved(true);
      await queryClient.invalidateQueries({ queryKey: tenantKey });
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  return (
    <Card title={t("title")} description={t("description")}>
      <div className="space-y-4">
        <p className="text-sm">
          {t("current")} <strong>{t(`names.${current}`)}</strong>
        </p>
        <p className="text-sm text-ink-muted">{t(`hints.${current}`)}</p>
        {manage ? (
          <div className="flex flex-wrap gap-2">
            {CHOICES.filter((c) => c !== current).map((choice) => (
              <Button
                key={choice}
                variant="secondary"
                size="sm"
                disabled={pending}
                onClick={() => void save(choice)}
              >
                {pending ? tc("working") : t(`switchTo.${choice}`)}
              </Button>
            ))}
          </div>
        ) : null}
        <div role="status" aria-live="polite">
          {saved ? <p className="text-sm">{t("saved")}</p> : null}
        </div>
        <ApiErrorAlert error={error} />
      </div>
    </Card>
  );
}
