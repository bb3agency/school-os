"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState, type FormEvent } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { Toggle } from "@/components/ui/Toggle";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useRouter } from "@/i18n/navigation";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { ADMISSIONS_KEYS, SETTINGS_MANAGE, ifMatch, seatsFromForm, validSeats } from "./data";
import { AdmissionsHeader, AdmissionsTabs, Loading, NoPermission } from "./parts";

const TENANT_KEY = ["staff", "tenant"] as const;

/**
 * The desk's school settings (ADR-0061; FR-ENQ-001, FR-ENQ-031): the switch
 * `admissions_enabled` (off by default) and the seats per class (`admission_seats`), saved with
 * `PATCH /tenant` (`tenant.settings.manage`, If-Match; the server may ask for MFA again). Only
 * what changed is sent. Turning the desk off keeps every enquiry already recorded.
 */
export function SettingsScreen() {
  const t = useTranslations("admissions.settings");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const router = useRouter();
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(SETTINGS_MANAGE);
  const tenant = useQuery({
    queryKey: TENANT_KEY,
    queryFn: () => unwrap(api.GET("/api/v1/tenant")),
    enabled: allowed,
    retry: false,
  });
  const classes = useQuery({
    queryKey: ["staff", "classes", "admissions-seats"],
    queryFn: () => unwrap(api.GET("/api/v1/classes", { params: { query: { limit: 200 } } })),
    enabled: allowed,
    retry: false,
  });
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const [invalid, setInvalid] = useState<string[]>([]);
  const [saved, setSaved] = useState(false);
  const [pending, setPending] = useState(false);

  const header = (
    <AdmissionsHeader
      title={t("title")}
      description={t("description")}
      crumbs={[{ label: t("title") }]}
    />
  );
  if (!meLoaded || (allowed && (tenant.isPending || classes.isPending))) {
    return (
      <div className="space-y-5">
        {header}
        <Loading />
      </div>
    );
  }
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <NoPermission />
      </div>
    );
  }
  if (!tenant.data || !classes.data) {
    return (
      <div className="space-y-5">
        {header}
        <ApiErrorAlert error={tenant.error ?? classes.error} />
      </div>
    );
  }
  const school = tenant.data;
  const current = school.settings.admissions_enabled ?? false;
  const seats: Record<string, number> = school.settings.admission_seats ?? {};
  const on = enabled ?? current;
  const list = classes.data.data.filter((c) => !c.archived_at);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const data = new FormData(event.currentTarget);
    const raw: Record<string, string> = {};
    for (const c of list) raw[c.code] = String(data.get(`seats-${c.code}`) ?? "");
    const bad = Object.entries(raw)
      .filter(([, value]) => !validSeats(value))
      .map(([code]) => code);
    setInvalid(bad);
    if (bad.length) return;
    const nextSeats = seatsFromForm(raw);
    const patch: Record<string, unknown> = {};
    if (on !== current) patch["admissions_enabled"] = on;
    if (JSON.stringify(nextSeats) !== JSON.stringify(seats)) patch["admission_seats"] = nextSeats;
    if (!Object.keys(patch).length) {
      setSaved(true);
      return;
    }
    setPending(true);
    setError(undefined);
    setSaved(false);
    try {
      await unwrap(
        api.PATCH("/api/v1/tenant", {
          headers: { "If-Match": ifMatch(school.version) },
          body: patch,
        }),
      );
      setSaved(true);
      setEnabled(null);
      await queryClient.invalidateQueries({ queryKey: TENANT_KEY });
      await queryClient.invalidateQueries({ queryKey: ADMISSIONS_KEYS.all });
      // The school shell hides the Admissions menu entries from the server's modules_hidden.
      if (patch["admissions_enabled"] !== undefined) router.refresh();
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-5">
      {header}
      <AdmissionsTabs active="settings" />
      <form noValidate onSubmit={(event) => void save(event)} className="space-y-5">
        <Card>
          <Toggle
            label={t("switch")}
            description={t("switchHint")}
            checked={on}
            onCheckedChange={setEnabled}
            labelFirst
          />
          {on !== current && !on ? (
            <p className="mt-3 text-sm text-warning-ink">{t("offWarning")}</p>
          ) : null}
        </Card>
        <Card>
          <h2 className="text-base font-semibold text-ink">{t("seatsTitle")}</h2>
          <p className="mt-1 text-sm text-ink-muted">{t("seatsHint")}</p>
          <div className="mt-4 grid gap-4 sm:grid-cols-3 lg:grid-cols-5">
            {list.map((c) => (
              <TextField
                key={c.id}
                label={c.display_en}
                name={`seats-${c.code}`}
                inputMode="numeric"
                maxLength={4}
                defaultValue={seats[c.code] ? String(seats[c.code]) : ""}
                error={invalid.includes(c.code) ? t("seatsInvalid") : undefined}
              />
            ))}
          </div>
        </Card>
        <Alert tone="info" title={t("privacyTitle")}>
          {t("privacyBody")}
        </Alert>
        <ApiErrorAlert error={error} namespace="admissions" />
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" disabled={pending}>
            {t("save")}
          </Button>
          {saved ? (
            <span role="status" className="text-sm text-ink-muted">
              {t("saved")}
            </span>
          ) : null}
        </div>
      </form>
    </div>
  );
}
