"use client";

import type { Zod } from "@/lib/forms";
import type { components } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import { DateField } from "@/components/form/DateField";
import { MoneyField } from "@/components/form/MoneyField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatInr } from "@/lib/format";
import { REASON_MAX } from "./data";
import { FeesGate } from "./parts";
import {
  requestSponsorship,
  SPONSOR_KEYS,
  useAccountSponsorships,
  useSponsors,
  type Sponsor,
} from "./sponsors";
import { SponsorshipsTable } from "./SponsorsScreen";

type Account = components["schemas"]["AccountOut"];

const INVALIDATE = [SPONSOR_KEYS.all, ["staff", "fees"] as const];
const money = (z: Zod) =>
  z
    .string()
    .trim()
    .regex(/^\d{1,11}(\.\d{1,2})?$/, { error: "invalidAmount" });
const optionalDate = (z: Zod) =>
  z
    .string()
    .trim()
    .refine((v) => v === "" || /^\d{4}-\d{2}-\d{2}$/.test(v), { error: "invalidDate" });

/** The collectable fee heads of an account (never the late fee) a sponsorship may cover. */
export function sponsorableHeads(
  lines: readonly { head_id: string | null; head_name: string | null; collectable: boolean }[],
): { id: string; name: string }[] {
  const seen = new Map<string, string>();
  for (const l of lines) {
    if (l.collectable && l.head_id && !seen.has(l.head_id)) {
      seen.set(l.head_id, l.head_name ?? "—");
    }
  }
  return [...seen.entries()].map(([id, name]) => ({ id, name }));
}

function RequestDialog({ account, sponsors }: { account: Account; sponsors: readonly Sponsor[] }) {
  const t = useTranslations("fees.sponsors");
  const api = useBffClient("staff");
  const heads = sponsorableHeads(account.lines);
  return (
    <ActionDialog
      triggerLabel={t("request")}
      triggerVariant="primary"
      triggerDisabled={sponsors.length === 0}
      title={t("requestTitle")}
      description={t("requestBody")}
      consequence={t("requestConsequence")}
      confirmLabel={t("request")}
      schema={(z) =>
        z
          .object({
            sponsor_id: z.string().uuid({ error: "required" }),
            basis: z.enum(["percent", "amount"]),
            value: money(z),
            cap: z.string().trim(),
            starts_on: optionalDate(z),
            ends_on: optionalDate(z),
            reason: z
              .string()
              .trim()
              .min(10, { error: "reasonTooShort" })
              .max(REASON_MAX, { error: "tooLong" }),
            heads: z.array(z.string()),
          })
          .superRefine((v, ctx) => {
            if (v.basis === "percent" && Number(v.value) > 100) {
              ctx.addIssue({ code: "custom", path: ["value"], message: "invalidPercent" });
            }
            if (v.cap !== "" && !money(z).safeParse(v.cap).success) {
              ctx.addIssue({ code: "custom", path: ["cap"], message: "invalidAmount" });
            }
            if (v.starts_on && v.ends_on && v.ends_on < v.starts_on) {
              ctx.addIssue({ code: "custom", path: ["ends_on"], message: "endAfterStart" });
            }
          })
      }
      extra={(form) => ({ heads: new FormData(form).getAll("head").map(String) })}
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input, key) =>
        requestSponsorship(
          api,
          account.id,
          {
            sponsor_id: input.sponsor_id,
            basis: input.basis,
            value: input.value,
            cap: input.cap || null,
            starts_on: input.starts_on || null,
            ends_on: input.ends_on || null,
            head_ids: input.heads.length > 0 ? input.heads : null,
            reason: input.reason,
          },
          key,
        )
      }
    >
      {(errors) => (
        <>
          <SelectField
            name="sponsor_id"
            label={t("sponsor")}
            error={errors.sponsor_id}
            options={[
              { value: "", label: t("chooseSponsor") },
              ...sponsors.map((s) => ({ value: s.id, label: s.name })),
            ]}
          />
          <fieldset className="space-y-2">
            <legend className="font-semibold">{t("heads")}</legend>
            <p className="text-sm text-ink-muted">{t("headsHint")}</p>
            {heads.map((h) => (
              <label key={h.id} className="flex items-center gap-3">
                <input type="checkbox" name="head" value={h.id} className="size-5" />
                <span>{h.name}</span>
              </label>
            ))}
          </fieldset>
          <div className="grid gap-3 sm:grid-cols-2">
            <SelectField
              name="basis"
              label={t("basis")}
              error={errors.basis}
              options={[
                { value: "percent", label: t("basisPercent") },
                { value: "amount", label: t("basisAmount") },
              ]}
            />
            <TextField name="value" label={t("value")} inputMode="decimal" error={errors.value} />
          </div>
          <MoneyField name="cap" label={t("cap")} hint={t("capHint")} error={errors.cap} />
          <div className="grid gap-3 sm:grid-cols-2">
            <DateField
              name="starts_on"
              label={t("startsOn")}
              hint={t("windowHint")}
              error={errors.starts_on}
            />
            <DateField name="ends_on" label={t("endsOn")} error={errors.ends_on} />
          </div>
          <TextAreaField
            name="reason"
            label={t("reason")}
            maxLength={REASON_MAX}
            rows={3}
            error={errors.reason}
          />
        </>
      )}
    </ActionDialog>
  );
}

/**
 * The "Sponsorships" tab of a student's fee account (FR-FEE-203..209): who else pays this
 * student's fees. "Ask for a sponsorship" goes to a second person for approval; once approved,
 * the sponsor's share leaves the family's dues.
 */
export function SponsorshipPanel({ account }: { account: Account }) {
  const t = useTranslations("fees.sponsors");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const rows = useAccountSponsorships(account.id);
  const sponsors = useSponsors();
  const active = sponsors.status === "ready" ? sponsors.data.filter((s) => s.active) : [];
  const sponsored = account.totals.sponsored ?? "0.00";
  return (
    <div className="space-y-4">
      <Alert tone="info">{t("accountNote", { amount: formatInr(sponsored, locale) ?? "" })}</Alert>
      {can("fee.concession.request") && account.status === "open" ? (
        <div>
          <RequestDialog account={account} sponsors={active} />
          {sponsors.status === "ready" && active.length === 0 ? (
            <p className="mt-2 text-sm text-ink-muted">{t("noSponsors")}</p>
          ) : null}
        </div>
      ) : null}
      <FeesGate data={rows}>
        {(list) =>
          list.length === 0 ? (
            <p>{t("accountEmpty")}</p>
          ) : (
            <SponsorshipsTable rows={list} showStudent={false} showSponsor />
          )
        }
      </FeesGate>
    </div>
  );
}
