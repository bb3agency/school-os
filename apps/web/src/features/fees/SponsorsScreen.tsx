"use client";

import type { Zod } from "@/lib/forms";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount, formatInr } from "@/lib/format";
import { REASON_MAX } from "./data";
import { FeesGate, NoAccess } from "./parts";
import { useCsvDownload } from "./report-parts";
import {
  createSponsor,
  endSponsorship,
  GSTIN_PATTERN,
  PAN_PATTERN,
  SPONSOR_KEYS,
  SPONSOR_READERS,
  SPONSOR_TYPES,
  SPONSORSHIP_STATUSES,
  STATEMENT_READERS,
  useSponsors,
  useSponsorships,
  useUtilisation,
  type Sponsorship,
  type SponsorshipStatus,
} from "./sponsors";

const STATUS_PILL: Record<string, PillVariant> = {
  pending: "progress",
  approved: "done",
  ended: "tag",
  rejected: "negative",
  withdrawn: "tag",
};
const INVALIDATE = [SPONSOR_KEYS.all, ["staff", "fees"] as const];

export const optionalCode = (z: Zod, pattern: RegExp, error: string) =>
  z
    .string()
    .trim()
    .transform((v) => v.toUpperCase())
    .refine((v) => v === "" || pattern.test(v), { error });

export function SponsorshipStatusPill({ status }: { status: string }) {
  const t = useTranslations("fees.sponsors.status");
  return <Pill variant={STATUS_PILL[status] ?? "tag"}>{t(status as "pending")}</Pill>;
}

function AddSponsorDialog() {
  const t = useTranslations("fees.sponsors");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("add")}
      triggerVariant="primary"
      title={t("addTitle")}
      description={t("addBody")}
      confirmLabel={t("add")}
      schema={(z) =>
        z.object({
          name: z.string().trim().min(2, { error: "tooShort" }).max(120, { error: "tooLong" }),
          sponsor_type: z.enum(SPONSOR_TYPES as [string, ...string[]]),
          contact: z.string().trim().max(300, { error: "tooLong" }),
          pan: optionalCode(z, PAN_PATTERN, "invalidPan"),
          gstin: optionalCode(z, GSTIN_PATTERN, "invalidGstin"),
        })
      }
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input, key) =>
        createSponsor(
          api,
          {
            name: input.name,
            sponsor_type: input.sponsor_type as (typeof SPONSOR_TYPES)[number],
            contact: input.contact || null,
            pan: input.pan || null,
            gstin: input.gstin || null,
          },
          key,
        )
      }
    >
      {(errors) => (
        <>
          <TextField name="name" label={t("name")} maxLength={120} error={errors.name} />
          <SelectField
            name="sponsor_type"
            label={t("type")}
            error={errors.sponsor_type}
            options={SPONSOR_TYPES.map((v) => ({ value: v, label: t(`types.${v}`) }))}
          />
          <TextAreaField
            name="contact"
            label={t("contact")}
            hint={t("contactHint")}
            maxLength={300}
            rows={2}
            error={errors.contact}
          />
          <TextField name="pan" label={t("pan")} maxLength={10} error={errors.pan} />
          <TextField name="gstin" label={t("gstin")} maxLength={15} error={errors.gstin} />
        </>
      )}
    </ActionDialog>
  );
}

function SponsorsTab() {
  const t = useTranslations("fees.sponsors");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const rows = useSponsors();
  return (
    <Card
      title={t("listTitle")}
      description={t("listBody")}
      actions={can("fee.manage") ? <AddSponsorDialog /> : null}
    >
      <FeesGate data={rows}>
        {(list) =>
          list.length === 0 ? (
            <p>{t("empty")}</p>
          ) : (
            <TableScroll label={t("listTitle")}>
              <Table>
                <caption className="sr-only">{t("listTitle")}</caption>
                <THead>
                  <Tr>
                    <Th>{t("name")}</Th>
                    <Th>{t("type")}</Th>
                    <Th numeric>{t("studentsCovered")}</Th>
                    <Th>{t("state")}</Th>
                  </Tr>
                </THead>
                <TBody>
                  {list.map((s) => (
                    <Tr key={s.id}>
                      <Td>
                        <Link href={`/fees/sponsors/${s.id}`} className="font-semibold">
                          {s.name}
                        </Link>
                        {s.pan ? (
                          <span className="num block text-sm text-ink-muted">
                            {t("panShort", { pan: s.pan })}
                          </span>
                        ) : null}
                      </Td>
                      <Td>{t(`types.${s.sponsor_type}`)}</Td>
                      <Td numeric>{formatCount(s.students_covered, locale)}</Td>
                      <Td>
                        <Pill variant={s.active ? "done" : "tag"}>
                          {s.active ? t("active") : t("inactive")}
                        </Pill>
                      </Td>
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

export function EndSponsorshipDialog({ row }: { row: Sponsorship }) {
  const t = useTranslations("fees.sponsors");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("end")}
      triggerSize="sm"
      triggerVariant="secondary"
      triggerDescription={row.student_name ?? ""}
      title={t("endTitle")}
      description={t("endBody", { amount: formatInr(row.outstanding, locale) ?? "" })}
      consequence={t("endConsequence")}
      confirmLabel={t("end")}
      confirmVariant="danger"
      stepUp
      schema={(z) =>
        z.object({
          reason: z
            .string()
            .trim()
            .min(10, { error: "tooShort" })
            .max(REASON_MAX, { error: "tooLong" }),
        })
      }
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input) => endSponsorship(api, row, input.reason)}
    >
      {(errors) => (
        <TextAreaField
          name="reason"
          label={t("endReason")}
          error={errors.reason}
          maxLength={REASON_MAX}
          rows={3}
        />
      )}
    </ActionDialog>
  );
}

export function SponsorshipsTable({
  rows,
  showStudent,
  showSponsor,
}: {
  rows: readonly Sponsorship[];
  showStudent: boolean;
  showSponsor: boolean;
}) {
  const t = useTranslations("fees.sponsors");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  return (
    <TableScroll label={t("sponsorshipsTitle")}>
      <Table>
        <caption className="sr-only">{t("sponsorshipsTitle")}</caption>
        <THead>
          <Tr>
            {showStudent ? <Th>{t("student")}</Th> : null}
            {showSponsor ? <Th>{t("sponsor")}</Th> : null}
            <Th>{t("covers")}</Th>
            <Th numeric>{t("expected")}</Th>
            <Th numeric>{t("received")}</Th>
            <Th numeric>{t("outstanding")}</Th>
            <Th>{t("state")}</Th>
            <Th>
              <span className="sr-only">{t("actions")}</span>
            </Th>
          </Tr>
        </THead>
        <TBody>
          {rows.map((r) => (
            <Tr key={r.id}>
              {showStudent ? (
                <Td>
                  <Link href={`/fees/accounts/${r.account_id}`}>{r.student_name ?? "—"}</Link>
                  <span className="block text-sm text-ink-muted">
                    {[r.admission_no, r.class_section].filter(Boolean).join(" · ")}
                  </span>
                </Td>
              ) : null}
              {showSponsor ? (
                <Td>
                  <Link href={`/fees/sponsors/${r.sponsor_id}`}>{r.sponsor_name}</Link>
                </Td>
              ) : null}
              <Td>
                <span className="text-sm">
                  {r.basis === "percent"
                    ? t("percentOf", { value: String(Number(r.value)) })
                    : t("amountOf", { amount: formatInr(r.value, locale) ?? "" })}
                  {r.cap ? ` · ${t("capOf", { amount: formatInr(r.cap, locale) ?? "" })}` : ""}
                </span>
              </Td>
              <Td numeric>{formatInr(r.expected, locale)}</Td>
              <Td numeric>{formatInr(r.received, locale)}</Td>
              <Td numeric>{formatInr(r.outstanding, locale)}</Td>
              <Td>
                <SponsorshipStatusPill status={r.status} />
              </Td>
              <Td>
                {r.status === "approved" && can("fee.concession.approve") ? (
                  <EndSponsorshipDialog row={r} />
                ) : r.status === "pending" ? (
                  <Link href="/fees/approvals" className="text-sm">
                    {t("openApprovals")}
                  </Link>
                ) : null}
              </Td>
            </Tr>
          ))}
        </TBody>
      </Table>
    </TableScroll>
  );
}

function SponsorshipsTab() {
  const t = useTranslations("fees.sponsors");
  const [status, setStatus] = useState<SponsorshipStatus | "">("approved");
  const rows = useSponsorships(status);
  return (
    <Card title={t("sponsorshipsTitle")} description={t("sponsorshipsBody")}>
      <div className="space-y-4">
        <SelectField
          name="status"
          label={t("filter")}
          value={status}
          onChange={(e) => setStatus(e.target.value as SponsorshipStatus | "")}
          options={[
            ...SPONSORSHIP_STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) })),
            { value: "", label: t("allStatuses") },
          ]}
        />
        <FeesGate data={rows}>
          {(list) =>
            list.length === 0 ? (
              <p>{t("sponsorshipsEmpty")}</p>
            ) : (
              <SponsorshipsTable rows={list} showStudent showSponsor />
            )
          }
        </FeesGate>
      </div>
    </Card>
  );
}

function ReportTab() {
  const t = useTranslations("fees.sponsors");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const api = useBffClient("staff");
  const report = useUtilisation();
  const csv = useCsvDownload(async () => ({
    name: "fee-sponsors.csv",
    text: await unwrap(api.GET("/api/v1/fees/reports/sponsors.csv", { parseAs: "text" })),
  }));
  return (
    <FeesGate data={report}>
      {(r) => (
        <div className="space-y-5">
          <MetricRow
            label={tc("keyNumbers")}
            unavailableLabel={tc("notAvailable")}
            items={[
              { id: "expected", label: t("expected"), value: formatInr(r.expected, locale) },
              { id: "received", label: t("received"), value: formatInr(r.received, locale) },
              {
                id: "outstanding",
                label: t("outstanding"),
                value: formatInr(r.outstanding, locale),
              },
            ]}
          />
          <Card
            title={t("reportTitle", { year: r.academic_year_label ?? "—" })}
            description={t("reportBody")}
            actions={
              can("fee.report") && r.rows.length > 0 ? (
                <Button variant="secondary" disabled={csv.pending} onClick={csv.run}>
                  {csv.pending ? tc("working") : t("download")}
                </Button>
              ) : null
            }
          >
            <ApiErrorAlert error={csv.error} namespace="fees" className="mb-3" />
            {r.rows.length === 0 ? (
              <p>{t("reportEmpty")}</p>
            ) : (
              <TableScroll label={t("reportTitle", { year: r.academic_year_label ?? "—" })}>
                <Table>
                  <THead>
                    <Tr>
                      <Th>{t("sponsor")}</Th>
                      <Th numeric>{t("studentsCovered")}</Th>
                      <Th numeric>{t("expected")}</Th>
                      <Th numeric>{t("received")}</Th>
                      <Th numeric>{t("outstanding")}</Th>
                      <Th numeric>{t("utilisation")}</Th>
                    </Tr>
                  </THead>
                  <TBody>
                    {r.rows.map((x) => (
                      <Tr key={x.sponsor_id}>
                        <Td>
                          <Link href={`/fees/sponsors/${x.sponsor_id}`}>{x.sponsor_name}</Link>
                        </Td>
                        <Td numeric>{formatCount(x.students, locale)}</Td>
                        <Td numeric>{formatInr(x.expected, locale)}</Td>
                        <Td numeric>{formatInr(x.received, locale)}</Td>
                        <Td numeric>{formatInr(x.outstanding, locale)}</Td>
                        <Td numeric>{t("percent", { value: x.utilisation_percent })}</Td>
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

/**
 * `/fees/sponsors` (FM-11; FR-FEE-200..220): the school's sponsors, their sponsorships (end an
 * approved one; pending ones are decided in Fee approvals) and the utilisation report. A
 * sponsorship says who pays a fee line; the money still reaches the school's own counter or
 * bank and is receipted from the one receipt series.
 */
export function SponsorsScreen() {
  const t = useTranslations("fees.sponsors");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = SPONSOR_READERS.some((p) => can(p));
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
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
      <Alert tone="info">{t("note")}</Alert>
      <Tabs
        label={t("tabsLabel")}
        items={[
          { id: "sponsors", label: t("tabSponsors"), panel: <SponsorsTab /> },
          { id: "sponsorships", label: t("tabSponsorships"), panel: <SponsorshipsTab /> },
          ...(STATEMENT_READERS.some((p) => can(p))
            ? [{ id: "report", label: t("tabReport"), panel: <ReportTab /> }]
            : []),
        ]}
      />
    </div>
  );
}
