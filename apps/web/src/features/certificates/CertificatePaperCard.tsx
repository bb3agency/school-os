"use client";

import type { TenantProfile } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { useState } from "react";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField } from "@/components/ui/Select";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useApiForm } from "@/lib/forms";
import { CERT_KEYS, ifMatch, type CertificatePaper, type SerialNumber } from "./types";

const SMALL = ["a4", "half", "a5"] as const;
const DEFAULT_PAPER: CertificatePaper = {
  letterhead: "plain",
  top_mm: 45,
  bottom_mm: 10,
  small_paper: "a4",
};
const steps = (from: number, to: number) =>
  Array.from({ length: (to - from) / 5 + 1 }, (_, i) => from + i * 5);

const paperSchema = z.object({
  top_mm: z.string().transform(Number),
  bottom_mm: z.string().transform(Number),
  small_paper: z.enum(SMALL),
});

/**
 * What the school prints its certificates on (FR-FIT-021): plain paper with the name printed, or
 * its own printed letterhead with the top left empty; and the paper of the short certificates. It
 * is what the print view opens with, and can be changed there for one print.
 */
export function CertificatePaperCard(props: {
  tenant: TenantProfile;
  manage: boolean;
  tenantKey: readonly unknown[];
}) {
  const [saved, setSaved] = useState(false);
  return (
    <PaperForm
      key={JSON.stringify(props.tenant.settings.certificate_paper ?? {})}
      {...props}
      saved={saved}
      setSaved={setSaved}
    />
  );
}

function PaperForm({
  tenant,
  manage,
  tenantKey,
  saved,
  setSaved,
}: {
  tenant: TenantProfile;
  manage: boolean;
  tenantKey: readonly unknown[];
  saved: boolean;
  setSaved: (saved: boolean) => void;
}) {
  const t = useTranslations("certificates.paper");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const mine = { ...DEFAULT_PAPER, ...tenant.settings.certificate_paper };
  const [letterhead, setLetterhead] = useState(mine.letterhead);
  const form = useApiForm({
    schema: paperSchema,
    invalidate: [tenantKey],
    fieldMap: (field) => field.replace(/^certificate_paper\./, ""),
    submit: (data) => {
      setSaved(false);
      return unwrap(
        api.PATCH("/api/v1/tenant", {
          headers: { "If-Match": ifMatch(tenant.version) },
          body: { certificate_paper: { ...data, letterhead } },
        }),
      );
    },
    onSuccess: () => setSaved(true),
  });
  const printed = letterhead === "preprinted";
  if (!manage) {
    return (
      <Card title={t("title")} description={t("description")}>
        <p>{printed ? t("readPreprinted", { top: mine.top_mm ?? 45 }) : t("readPlain")}</p>
        <p>{t(`small.${mine.small_paper ?? "a4"}`)}</p>
      </Card>
    );
  }
  return (
    <form noValidate onSubmit={form.onSubmit}>
      <Card title={t("title")} description={t("description")}>
        <div className="space-y-4">
          <SegmentedControl
            name="letterhead"
            legend={t("letterhead")}
            legendVisible
            value={letterhead ?? "plain"}
            onValueChange={(value) =>
              setLetterhead(value === "preprinted" ? "preprinted" : "plain")
            }
            options={[
              { value: "plain", label: t("plain") },
              { value: "preprinted", label: t("preprinted") },
            ]}
            block="phone"
          />
          <p className="text-sm text-ink-muted">{printed ? t("preprintedHint") : t("plainHint")}</p>
          <div className={printed ? "grid gap-4 md:grid-cols-3" : "grid gap-4 md:grid-cols-2"}>
            <div className={printed ? undefined : "hidden"}>
              <SelectField
                name="top_mm"
                label={t("top")}
                hint={t("topHint")}
                defaultValue={String(mine.top_mm)}
                options={steps(0, 100).map((mm) => ({ value: String(mm), label: `${mm} mm` }))}
                error={form.errors.top_mm}
              />
            </div>
            <div className={printed ? undefined : "hidden"}>
              <SelectField
                name="bottom_mm"
                label={t("bottom")}
                defaultValue={String(mine.bottom_mm)}
                options={steps(0, 50).map((mm) => ({ value: String(mm), label: `${mm} mm` }))}
                error={form.errors.bottom_mm}
              />
            </div>
            <SelectField
              name="small_paper"
              label={t("smallLabel")}
              hint={t("smallHint")}
              defaultValue={mine.small_paper}
              options={SMALL.map((value) => ({ value, label: t(`small.${value}`) }))}
              error={form.errors.small_paper}
            />
          </div>
          <ApiErrorAlert error={form.error} />
          {saved ? (
            <Alert tone="success" live focusOnMount>
              {t("saved")}
            </Alert>
          ) : null}
          <Button type="submit" disabled={form.pending}>
            {form.pending ? tc("working") : t("save")}
          </Button>
        </div>
      </Card>
    </form>
  );
}

const startSchema = z.object({
  next_number: z
    .string()
    .trim()
    .min(1, { error: "required" })
    .regex(/^[1-9]\d{0,5}$/, { error: "invalidNumber" })
    .transform(Number),
});

/**
 * Carry on from the school's certificate book (FR-FIT-028): a school that starts with SchoolOS in
 * the middle of a year has already used numbers. Possible only until the first certificate of the
 * type is issued in the year; never lower than a start already set.
 */
export function SerialNumbersCard({ manage }: { manage: boolean }) {
  const t = useTranslations("certificates.serials");
  const tt = useTranslations("certificates.types");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const numbers = useApiQuery(CERT_KEYS.serials, () =>
    unwrap(api.GET("/api/v1/certificates/serial-numbers")),
  );
  const start = (item: SerialNumber) => (
    <ActionDialog
      triggerLabel={t("change")}
      triggerVariant="secondary"
      title={t("changeTitle", { type: tt(item.certificate_type) })}
      description={t("changeBody")}
      confirmLabel={t("confirm")}
      consequence={t("consequence")}
      stepUp
      schema={startSchema}
      invalidate={[CERT_KEYS.serials]}
      submit={(input) =>
        unwrap(
          api.PUT("/api/v1/certificates/serial-numbers/{certificate_type}", {
            params: { path: { certificate_type: item.certificate_type } },
            body: input,
          }),
        )
      }
    >
      {(errors) => (
        <TextField
          name="next_number"
          label={t("next")}
          hint={t("nextHint")}
          error={errors.next_number}
          inputMode="numeric"
          maxLength={6}
          autoComplete="off"
        />
      )}
    </ActionDialog>
  );
  return (
    <Card title={t("title")} description={t("description")}>
      {numbers.status === "loading" ? <LoadingState label={tc("loading")} /> : null}
      {numbers.status === "ready" ? (
        <ul className="divide-y divide-border">
          {numbers.data.map((item) => (
            <li
              key={item.certificate_type}
              className="flex flex-wrap items-center justify-between gap-3 py-3"
            >
              <span>
                <span className="block font-semibold">{tt(item.certificate_type)}</span>
                <span className="text-sm text-ink-muted">
                  {t("nextIs")} <span className="font-mono text-ink">{item.next_serial}</span>
                </span>
              </span>
              {manage && item.can_set_start ? (
                start(item)
              ) : (
                <span className="text-sm text-ink-muted">
                  {item.can_set_start ? null : t("started")}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : null}
      {numbers.status === "error" ? <p className="text-sm text-ink-muted">{t("noYear")}</p> : null}
    </Card>
  );
}
