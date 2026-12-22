"use client";

import type { components } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatInr } from "@/lib/format";
import {
  financeableLines,
  FINANCING_KEYS,
  recordFinanced,
  useAccountFinanced,
  useFinancingSettings,
  usePartners,
  type Partner,
} from "./financing";
import { FinancedTable, istToday } from "./FinancingScreen";
import { FeesGate } from "./parts";

type Account = components["schemas"]["AccountOut"];
type DueLine = Account["lines"][number];

const lineKey = (l: { instalment_no: number; head_id: string | null }) =>
  `${l.instalment_no}|${l.head_id ?? ""}`;

function RecordDialog({ account, partners }: { account: Account; partners: readonly Partner[] }) {
  const t = useTranslations("fees.financing");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const lines = financeableLines<DueLine>(account.lines);
  const byKey = new Map(lines.map((l) => [lineKey(l), l]));
  return (
    <ActionDialog
      triggerLabel={t("record")}
      triggerVariant="primary"
      triggerDisabled={lines.length === 0 || partners.length === 0}
      title={t("recordTitle")}
      description={t("recordBody")}
      consequence={t("recordConsequence")}
      confirmLabel={t("record")}
      schema={(z) =>
        z.object({
          partner_id: z.string().uuid({ error: "required" }),
          partner_ref: z
            .string()
            .trim()
            .regex(/^([A-Za-z0-9][A-Za-z0-9/_.-]{0,39})?$/, { error: "invalidReference" }),
          lines: z.array(z.string()).min(1, { error: "chooseOption" }),
        })
      }
      extra={(form) => ({ lines: new FormData(form).getAll("line").map(String) })}
      invalidate={[FINANCING_KEYS.all]}
      errorNamespace="fees"
      submit={(input) =>
        recordFinanced(api, account.id, {
          partner_id: input.partner_id,
          partner_ref: input.partner_ref || null,
          allocations: input.lines.flatMap((key) => {
            const l = byKey.get(key);
            return l ? [{ instalment_no: l.instalment_no, head_id: l.head_id, amount: l.due }] : [];
          }),
        })
      }
    >
      {(errors) => (
        <>
          <SelectField
            name="partner_id"
            label={t("partner")}
            error={errors.partner_id}
            options={[
              { value: "", label: t("choosePartner") },
              ...partners.map((p) => ({ value: p.id, label: p.display_name })),
            ]}
          />
          <TextField
            name="partner_ref"
            label={t("partnerRef")}
            hint={t("partnerRefHint")}
            maxLength={40}
            error={errors.partner_ref}
          />
          <fieldset className="space-y-2">
            <legend className="font-semibold">{t("covers")}</legend>
            {lines.map((l) => (
              <label key={lineKey(l)} className="flex items-center gap-3">
                <input type="checkbox" name="line" value={lineKey(l)} className="size-5" />
                <span>
                  {l.label}: {l.head_name ?? t("lateFee")}{" "}
                  <span className="num">{formatInr(l.due, locale)}</span>
                </span>
              </label>
            ))}
            {errors.lines ? (
              <p className="text-sm text-danger-ink" role="alert">
                {t("chooseLines")}
              </p>
            ) : null}
          </fieldset>
        </>
      )}
    </ActionDialog>
  );
}

/**
 * The "Fee financing" tab of a student's fee account (ADR-0063; FR-FEE-163..166): the financed
 * payments of this account, "Record financed payment" (the partner and the lines it will
 * settle; nothing is posted until the partner settles), record the settlement, withdraw or
 * clawback. Hidden behind the school's switch for new records.
 */
export function FinancingPanel({ account }: { account: Account }) {
  const t = useTranslations("fees.financing");
  const can = useStaffCan();
  const settings = useFinancingSettings();
  const partners = usePartners();
  const rows = useAccountFinanced(account.id);
  const active = partners.status === "ready" ? partners.data.filter((p) => p.active) : [];
  const on = settings.status === "ready" && settings.data.enabled;
  return (
    <div className="space-y-4">
      <Alert tone="info">{t("partnerNote")}</Alert>
      {settings.status === "ready" && !on ? <p>{t("offAccount")}</p> : null}
      {on && can("fee.collect") && account.status === "open" ? (
        <div>
          <RecordDialog account={account} partners={active} />
          {active.length === 0 ? (
            <p className="mt-2 text-sm text-ink-muted">{t("noPartners")}</p>
          ) : null}
        </div>
      ) : null}
      <FeesGate data={rows}>
        {(list) =>
          list.length === 0 ? (
            <p>{t("accountEmpty")}</p>
          ) : (
            <FinancedTable rows={list} today={istToday()} showStudent={false} />
          )
        }
      </FeesGate>
    </div>
  );
}
