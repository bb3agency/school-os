"use client";

import type { Zod } from "@/lib/forms";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { DateField } from "@/components/form/DateField";
import { MoneyField } from "@/components/form/MoneyField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate, formatInr } from "@/lib/format";
import { BANK_NAMES } from "./counter-amounts";
import { FeesGate, ModeText, NoAccess, PrintLink, ReceiptStatusPill } from "./parts";
import {
  allocationSummary,
  GSTIN_PATTERN,
  PAN_PATTERN,
  recordSponsorPayment,
  SPONSOR_KEYS,
  SPONSOR_READERS,
  SPONSOR_TYPES,
  STATEMENT_READERS,
  toPaise,
  updateSponsor,
  useSponsor,
  useSponsorPayments,
  useSponsorships,
  useSponsorStatement,
  type Sponsor,
  type Sponsorship,
} from "./sponsors";
import { optionalCode, SponsorshipsTable, SponsorshipStatusPill } from "./SponsorsScreen";

const MODES = ["bank_transfer", "cheque", "upi_qr", "cash"] as const;
const INVALIDATE = [SPONSOR_KEYS.all, ["staff", "fees"] as const];
const money = (z: Zod) =>
  z
    .string()
    .trim()
    .regex(/^\d{1,11}(\.\d{1,2})?$/, { error: "invalidAmount" });

function EditSponsorDialog({ sponsor }: { sponsor: Sponsor }) {
  const t = useTranslations("fees.sponsors");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("edit")}
      triggerVariant="secondary"
      title={t("editTitle")}
      confirmLabel={t("save")}
      schema={(z) =>
        z.object({
          name: z.string().trim().min(2, { error: "tooShort" }).max(120, { error: "tooLong" }),
          sponsor_type: z.enum(SPONSOR_TYPES as [string, ...string[]]),
          pan: optionalCode(z, PAN_PATTERN, "invalidPan"),
          gstin: optionalCode(z, GSTIN_PATTERN, "invalidGstin"),
          active: z.enum(["yes", "no"]),
        })
      }
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input) =>
        updateSponsor(api, sponsor, {
          name: input.name,
          sponsor_type: input.sponsor_type as (typeof SPONSOR_TYPES)[number],
          pan: input.pan || null,
          gstin: input.gstin || null,
          active: input.active === "yes",
        })
      }
    >
      {(errors) => (
        <>
          <TextField
            name="name"
            label={t("name")}
            defaultValue={sponsor.name}
            maxLength={120}
            error={errors.name}
          />
          <SelectField
            name="sponsor_type"
            label={t("type")}
            defaultValue={sponsor.sponsor_type}
            error={errors.sponsor_type}
            options={SPONSOR_TYPES.map((v) => ({ value: v, label: t(`types.${v}`) }))}
          />
          <TextField
            name="pan"
            label={t("pan")}
            defaultValue={sponsor.pan ?? ""}
            maxLength={10}
            error={errors.pan}
          />
          <TextField
            name="gstin"
            label={t("gstin")}
            defaultValue={sponsor.gstin ?? ""}
            maxLength={15}
            error={errors.gstin}
          />
          <SelectField
            name="active"
            label={t("state")}
            defaultValue={sponsor.active ? "yes" : "no"}
            options={[
              { value: "yes", label: t("active") },
              { value: "no", label: t("inactive") },
            ]}
          />
        </>
      )}
    </ActionDialog>
  );
}

/** How the sponsor paid: only the chosen mode's own fields, so nothing is filled in twice. */
function PaidBy({ errors }: { errors: Record<string, string> }) {
  const t = useTranslations("fees.sponsors");
  const [mode, setMode] = useState<string>(MODES[0]);
  const unused = (...names: string[]) =>
    names.map((name) => <input key={name} type="hidden" name={name} value="" />);
  return (
    <>
      <SelectField
        name="mode"
        label={t("mode")}
        error={errors.mode}
        value={mode}
        onChange={(event) => setMode(event.target.value)}
        options={MODES.map((m) => ({ value: m, label: t(`modes.${m}`) }))}
      />
      {mode === "bank_transfer" ? (
        <TextField
          name="reference"
          label={t("reference")}
          hint={t("referenceHint")}
          maxLength={22}
          error={errors.reference}
        />
      ) : (
        unused("reference")
      )}
      {mode === "cheque" ? (
        <div className="grid gap-3 sm:grid-cols-3">
          <TextField
            name="cheque_number"
            label={t("chequeNumber")}
            inputMode="numeric"
            maxLength={6}
            error={errors.cheque_number}
          />
          <TextField
            name="bank_name"
            label={t("bankName")}
            list="sponsor-bank-names"
            maxLength={80}
            error={errors.bank_name}
          />
          <datalist id="sponsor-bank-names">
            {BANK_NAMES.map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
          <DateField name="cheque_date" label={t("chequeDate")} />
        </div>
      ) : (
        unused("cheque_number", "bank_name", "cheque_date")
      )}
      {mode === "upi_qr" ? (
        <TextField
          name="utr"
          label={t("utr")}
          hint={t("utrHint")}
          inputMode="numeric"
          maxLength={40}
          error={errors.utr}
        />
      ) : (
        unused("utr")
      )}
    </>
  );
}

/**
 * "Record sponsor payment" (FR-FEE-210..214): one remittance from the sponsor, written as one
 * receipt per student in the sponsor's name, dated today. Amounts per student are optional:
 * left empty, the payment goes to the oldest sponsored lines first.
 */
export function RecordPaymentDialog({
  sponsor,
  owing,
}: {
  sponsor: Sponsor;
  owing: readonly Sponsorship[];
}) {
  const t = useTranslations("fees.sponsors");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const rows = owing.filter((r) => (toPaise(r.outstanding) ?? 0) > 0);
  return (
    <ActionDialog
      triggerLabel={t("recordPayment")}
      triggerVariant="primary"
      triggerDisabled={!sponsor.active || rows.length === 0}
      title={t("recordTitle", { name: sponsor.name })}
      description={t("recordBody")}
      consequence={t("recordConsequence")}
      confirmLabel={t("recordPayment")}
      schema={(z) =>
        z
          .object({
            amount: money(z),
            mode: z.enum(MODES),
            reference: z.string().trim().max(22, { error: "tooLong" }),
            cheque_number: z.string().trim().max(6, { error: "tooLong" }),
            bank_name: z.string().trim().max(80, { error: "tooLong" }),
            cheque_date: z.string().trim(),
            utr: z.string().trim().max(40, { error: "tooLong" }),
            typed: z.record(z.string(), z.string()),
          })
          .superRefine((v, ctx) => {
            const s = allocationSummary(rows, v.typed);
            const any = Object.values(v.typed).some((x) => x.trim() !== "");
            if (any && (!s.valid || toPaise(s.total) !== toPaise(v.amount))) {
              ctx.addIssue({ code: "custom", path: ["amount"], message: "allocationsDoNotAddUp" });
            }
          })
      }
      extra={(form) => {
        const typed: Record<string, string> = {};
        for (const [k, v] of new FormData(form).entries()) {
          if (k.startsWith("alloc:")) typed[k.slice(6)] = String(v);
        }
        return { typed };
      }}
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input, key) => {
        const s = allocationSummary(rows, input.typed);
        return recordSponsorPayment(
          api,
          {
            sponsor_id: sponsor.id,
            amount: input.amount,
            mode: input.mode,
            mode_details: {
              reference: input.mode === "bank_transfer" ? input.reference || null : null,
              cheque_number: input.mode === "cheque" ? input.cheque_number || null : null,
              bank_name: input.mode === "cheque" ? input.bank_name || null : null,
              cheque_date: input.mode === "cheque" ? input.cheque_date || null : null,
            },
            utr: input.mode === "upi_qr" ? input.utr || null : null,
            allocations: s.allocations.length > 0 ? s.allocations : null,
          },
          key,
        );
      }}
    >
      {(errors) => (
        <>
          <MoneyField
            name="amount"
            label={t("amount")}
            error={errors.amount}
            hint={t("amountHint")}
          />
          <PaidBy errors={errors} />
          <fieldset className="space-y-2">
            <legend className="font-semibold">{t("perStudent")}</legend>
            <p className="text-sm text-ink-muted">{t("perStudentHint")}</p>
            {rows.map((r) => (
              <MoneyField
                key={r.id}
                name={`alloc:${r.id}`}
                label={`${r.student_name ?? "—"} · ${r.class_section ?? "—"}`}
                hint={t("owes", { amount: formatInr(r.outstanding, locale) ?? "" })}
              />
            ))}
          </fieldset>
        </>
      )}
    </ActionDialog>
  );
}

function StatementCard({ sponsor }: { sponsor: Sponsor }) {
  const t = useTranslations("fees.sponsors");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const statement = useSponsorStatement(sponsor.id);
  return (
    <FeesGate data={statement}>
      {(s) => (
        <div className="space-y-5">
          <MetricRow
            label={tc("keyNumbers")}
            unavailableLabel={tc("notAvailable")}
            items={[
              { id: "expected", label: t("expected"), value: formatInr(s.expected, locale) },
              { id: "received", label: t("received"), value: formatInr(s.received, locale) },
              {
                id: "outstanding",
                label: t("outstanding"),
                value: formatInr(s.outstanding, locale),
              },
            ]}
          />
          <Card
            title={t("statementTitle", { year: s.academic_year_label ?? "—" })}
            description={t("statementBody")}
            actions={
              <PrintLink
                path={`/api/v1/fees/sponsors/${sponsor.id}/statement/print`}
                label={t("printStatement")}
              />
            }
          >
            {s.students.length === 0 ? (
              <p>{t("statementEmpty")}</p>
            ) : (
              <TableScroll label={t("statementTitle", { year: s.academic_year_label ?? "—" })}>
                <Table>
                  <THead>
                    <Tr>
                      <Th>{t("student")}</Th>
                      <Th>{t("class")}</Th>
                      <Th numeric>{t("expected")}</Th>
                      <Th numeric>{t("received")}</Th>
                      <Th numeric>{t("outstanding")}</Th>
                      <Th>{t("state")}</Th>
                    </Tr>
                  </THead>
                  <TBody>
                    {s.students.map((x) => (
                      <Tr key={x.sponsorship_id}>
                        <Td>{x.student_name}</Td>
                        <Td>{x.class_section}</Td>
                        <Td numeric>{formatInr(x.expected, locale)}</Td>
                        <Td numeric>{formatInr(x.received, locale)}</Td>
                        <Td numeric>{formatInr(x.outstanding, locale)}</Td>
                        <Td>
                          <SponsorshipStatusPill status={x.status} />
                        </Td>
                      </Tr>
                    ))}
                  </TBody>
                </Table>
              </TableScroll>
            )}
          </Card>
        </div>
      )}
    </FeesGate>
  );
}

function PaymentsCard({ sponsor }: { sponsor: Sponsor }) {
  const t = useTranslations("fees.sponsors");
  const locale = useLocale() as Locale;
  const payments = useSponsorPayments(sponsor.id);
  return (
    <Card title={t("paymentsTitle")}>
      <FeesGate data={payments}>
        {(list) =>
          list.length === 0 ? (
            <p>{t("paymentsEmpty")}</p>
          ) : (
            <TableScroll label={t("paymentsTitle")}>
              <Table>
                <THead>
                  <Tr>
                    <Th>{t("date")}</Th>
                    <Th>{t("mode")}</Th>
                    <Th>{t("receipts")}</Th>
                    <Th numeric>{t("amount")}</Th>
                  </Tr>
                </THead>
                <TBody>
                  {list.map((p) => (
                    <Tr key={p.id}>
                      <Td className="num">{formatDate(p.payment_date)}</Td>
                      <Td>
                        <ModeText mode={p.mode} />
                      </Td>
                      <Td>
                        <ul className="space-y-1 text-sm">
                          {p.receipts.map((r) => (
                            <li key={r.receipt_id} className="flex flex-wrap items-center gap-2">
                              <Link href={`/fees/receipts/${r.receipt_id}`} className="num">
                                {r.receipt_number}
                              </Link>
                              <span>{r.student_name ?? "—"}</span>
                              <span className="num">{formatInr(r.amount, locale)}</span>
                              {r.status === "cancelled" ? (
                                <ReceiptStatusPill status={r.status} />
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      </Td>
                      <Td numeric>{formatInr(p.amount, locale)}</Td>
                    </Tr>
                  ))}
                </TBody>
              </Table>
            </TableScroll>
          )
        }
      </FeesGate>
    </Card>
  );
}

function Detail({ sponsor }: { sponsor: Sponsor }) {
  const t = useTranslations("fees.sponsors");
  const can = useStaffCan();
  const approved = useSponsorships("approved", sponsor.id);
  const all = useSponsorships("", sponsor.id);
  return (
    <div className="space-y-5">
      {!sponsor.active ? <Alert tone="info">{t("inactiveNote")}</Alert> : null}
      <div className="flex flex-wrap gap-2">
        {can("fee.collect") && approved.status === "ready" ? (
          <RecordPaymentDialog sponsor={sponsor} owing={approved.data} />
        ) : null}
        {can("fee.manage") ? <EditSponsorDialog sponsor={sponsor} /> : null}
      </div>
      {sponsor.contact ? (
        <p className="text-sm whitespace-pre-line">
          <span className="font-semibold">{t("contact")}:</span> {sponsor.contact}
        </p>
      ) : null}
      {STATEMENT_READERS.some((p) => can(p)) ? <StatementCard sponsor={sponsor} /> : null}
      <Card title={t("sponsorshipsTitle")} description={t("sponsorshipsBody")}>
        <FeesGate data={all}>
          {(list) =>
            list.length === 0 ? (
              <p>{t("sponsorshipsEmpty")}</p>
            ) : (
              <SponsorshipsTable rows={list} showStudent showSponsor={false} />
            )
          }
        </FeesGate>
      </Card>
      {["fee.collect", "finance.read", "fee.manage"].some((p) => can(p)) ? (
        <PaymentsCard sponsor={sponsor} />
      ) : null}
    </div>
  );
}

/** `/fees/sponsors/[sponsorId]` (FR-FEE-209..217): one sponsor's statement, payments and more. */
export function SponsorDetailScreen({ sponsorId }: { sponsorId: string }) {
  const t = useTranslations("fees.sponsors");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = SPONSOR_READERS.some((p) => can(p));
  const sponsor = useSponsor(sponsorId, me !== undefined && allowed);
  const name = sponsor.status === "ready" ? sponsor.data.name : t("sponsor");
  const header = (
    <PageHeader
      title={name}
      description={sponsor.status === "ready" ? t(`types.${sponsor.data.sponsor_type}`) : undefined}
      breadcrumb={[
        { label: tn("home"), href: "/" },
        { label: t("title"), href: "/fees/sponsors" },
        { label: name },
      ]}
    />
  );
  if (me === undefined) return header;
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <NoAccess />
      </div>
    );
  }
  return (
    <div className="space-y-5">
      {header}
      <FeesGate data={sponsor}>{(s) => <Detail sponsor={s} />}</FeesGate>
    </div>
  );
}
