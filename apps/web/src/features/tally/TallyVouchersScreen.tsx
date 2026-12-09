"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState, type FormEvent } from "react";
import { PeriodField } from "@/components/form/PeriodField";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { saveText } from "@/features/fees/data";
import { FeesGate } from "@/features/fees/parts";
import type { Locale } from "@/i18n/routing";
import { apiFieldErrors } from "@/lib/api-errors";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { todayInIndia } from "@/lib/days";
import { formatCount, formatDate, formatDateTime, formatInr } from "@/lib/format";
import { translateOr } from "@/lib/i18n-dynamic";
import { isConnectorOff } from "./data";
import {
  CONFIGURE,
  FINANCE_READ,
  REPORT,
  VOUCHER_KEYS,
  downloadExport,
  fieldId,
  previewExport,
  saveSettings,
  useLedgerCheck,
  useVoucherExports,
  useVoucherSettings,
  type PartyMode,
  type ReceiptMode,
  type SponsorParty,
  type VoucherPreview,
  type VoucherSettings,
} from "./vouchers-data";

/**
 * FM-03 (FR-TALLY-011..030): map Tally ledgers, download a voucher file for closed days, see
 * earlier files and compare balances with Tally. SchoolOS never writes to Tally: the accountant
 * imports the file in Tally (Gateway of Tally > Import > Vouchers). Every rule is the API's;
 * these permissions only decide which blocks the screen offers.
 */
export function TallyVouchersScreen() {
  const t = useTranslations("tally.vouchers");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = can([CONFIGURE, REPORT]);
  const settings = useVoucherSettings(me !== undefined && allowed);
  // Kept here: the mapping form starts again with each saved version.
  const [saved, setSaved] = useState(false);
  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
      />
      {me !== undefined && !allowed ? (
        <Alert tone="info" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      ) : (
        <FeesGate data={settings}>
          {(value) => (
            <>
              {value.format_verified ? null : (
                <Alert tone="info" title={t("unverifiedTitle")}>
                  {t("unverifiedBody")}
                </Alert>
              )}
              <MappingCard
                key={`${value.version}-${value.heads.length}`}
                settings={value}
                editable={can(CONFIGURE)}
                saved={saved}
                onSaved={setSaved}
              />
              {can(REPORT) ? <ExportCard configured={value.configured} /> : null}
              <HistoryCard />
              {can(FINANCE_READ) ? <CheckCard /> : null}
            </>
          )}
        </FeesGate>
      )}
    </div>
  );
}

// --- mapping ------------------------------------------------------------------------------------

function MappingCard({
  settings,
  editable,
  saved,
  onSaved: setSaved,
}: {
  settings: VoucherSettings;
  editable: boolean;
  saved: boolean;
  onSaved: (saved: boolean) => void;
}) {
  const t = useTranslations("tally.vouchers");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const [partyMode, setPartyMode] = useState<PartyMode>(settings.party_mode);
  const [includeDemand, setIncludeDemand] = useState(settings.include_demand);
  const [sponsorParty, setSponsorParty] = useState<SponsorParty>(settings.sponsor_party);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const tf = useTranslations("errors.field");
  // `mode_ledgers.cash`, `head_ledgers.<id>` … → the message for that field.
  const fields = new Map(apiFieldErrors(error).map((item) => [item.field, item.key]));
  const fieldError = (path: string) => {
    const key = fields.get(path);
    return key === undefined ? undefined : translateOr(tf, key, "invalid");
  };

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    // The whole mapping is replaced: a name whose block is not shown now (demand vouchers or
    // sponsors switched off) is sent back as it was, never wiped.
    const kept = (name: string, current: string | null) =>
      form.has(name) ? text(name) : (current ?? "");
    const modeLedgers: Partial<Record<ReceiptMode, string>> = {};
    for (const m of settings.modes) {
      const value = kept(`mode-${m.mode}`, m.ledger);
      if (value) modeLedgers[m.mode] = value;
    }
    const headLedgers: Record<string, string> = {};
    for (const h of settings.heads) {
      const value = kept(`head-${h.head_id}`, h.ledger);
      if (value) headLedgers[h.head_id] = value;
    }
    const sponsorLedgers: Record<string, string> = {};
    for (const s of settings.sponsors) {
      const value = kept(`sponsor-${s.sponsor_id}`, s.ledger);
      if (value) sponsorLedgers[s.sponsor_id] = value;
    }
    setPending(true);
    setError(undefined);
    setSaved(false);
    saveSettings(
      api,
      {
        party_mode: partyMode,
        receivable_ledger: text("receivable_ledger"),
        mode_ledgers: modeLedgers,
        head_ledgers: headLedgers,
        other_income_ledger: kept("other_income_ledger", settings.other_income_ledger) || null,
        include_demand: includeDemand,
        company: text("company") || null,
        sponsor_party: sponsorParty,
        sponsor_ledgers: sponsorLedgers,
      },
      settings.version,
    )
      .then(async () => {
        setSaved(true);
        await queryClient.invalidateQueries({ queryKey: VOUCHER_KEYS.all });
      })
      .catch((failure: unknown) => setError(failure))
      .finally(() => setPending(false));
  };

  return (
    <Card title={t("mapping.title")} description={t("mapping.description")}>
      <form
        onSubmit={submit}
        onChange={() => setSaved(false)}
        className="space-y-4"
        aria-describedby="tally-voucher-mapping-hint"
      >
        <p id="tally-voucher-mapping-hint" className="text-sm text-ink-muted">
          {settings.configured ? t("mapping.exactNames") : t("mapping.notSaved")}
        </p>
        <fieldset disabled={!editable || pending} className="grid gap-4 md:grid-cols-2">
          <SelectField
            label={t("mapping.partyMode")}
            hint={
              partyMode === "student"
                ? settings.links_available
                  ? t("mapping.partyStudentHint")
                  : t("mapping.partyStudentNoLinksHint")
                : t("mapping.partyReceivableHint")
            }
            value={partyMode}
            options={[
              { value: "student", label: t("mapping.partyStudent") },
              { value: "receivable", label: t("mapping.partyReceivable") },
            ]}
            onChange={(e) =>
              setPartyMode(e.target.value === "receivable" ? "receivable" : "student")
            }
          />
          <TextField
            label={t("mapping.receivable")}
            name="receivable_ledger"
            id={fieldId("receivable_ledger")}
            error={fieldError("receivable_ledger")}
            defaultValue={settings.receivable_ledger}
            required
            maxLength={100}
            autoComplete="off"
          />
          {settings.modes.map((m) => (
            <TextField
              key={m.mode}
              label={t("mapping.modeLedger", { mode: t(`modes.${m.mode}`) })}
              name={`mode-${m.mode}`}
              id={fieldId(`mode_ledgers.${m.mode}`)}
              error={fieldError(`mode_ledgers.${m.mode}`)}
              defaultValue={m.ledger ?? ""}
              maxLength={100}
              autoComplete="off"
            />
          ))}
          <TextField
            label={t("mapping.company")}
            hint={t("mapping.companyHint")}
            name="company"
            id={fieldId("company")}
            error={fieldError("company")}
            defaultValue={settings.company ?? ""}
            maxLength={100}
            autoComplete="off"
          />
        </fieldset>
        <fieldset disabled={!editable || pending} className="space-y-3">
          <label className="flex items-start gap-2">
            <input
              type="checkbox"
              className="mt-1 size-4 accent-primary"
              checked={includeDemand}
              onChange={(e) => setIncludeDemand(e.target.checked)}
            />
            <span>
              {t("mapping.includeDemand")}
              <span className="block text-sm text-ink-muted">{t("mapping.includeDemandHint")}</span>
            </span>
          </label>
          {includeDemand ? (
            <div className="grid gap-4 md:grid-cols-2">
              {settings.heads.map((h) => (
                <TextField
                  key={h.head_id}
                  label={t("mapping.headLedger", { head: `${h.code} ${h.name}` })}
                  name={`head-${h.head_id}`}
                  id={fieldId(`head_ledgers.${h.head_id}`)}
                  error={fieldError(`head_ledgers.${h.head_id}`)}
                  defaultValue={h.ledger ?? ""}
                  maxLength={100}
                  autoComplete="off"
                />
              ))}
              <TextField
                label={t("mapping.otherIncome")}
                name="other_income_ledger"
                id={fieldId("other_income_ledger")}
                error={fieldError("other_income_ledger")}
                defaultValue={settings.other_income_ledger ?? ""}
                maxLength={100}
                autoComplete="off"
              />
            </div>
          ) : null}
        </fieldset>
        {settings.sponsors.length > 0 ? (
          <fieldset disabled={!editable || pending} className="space-y-3">
            <legend className="text-sm font-semibold text-ink">{t("sponsors.title")}</legend>
            <SelectField
              label={t("sponsors.party")}
              hint={
                sponsorParty === "sponsor" ? t("sponsors.sponsorHint") : t("sponsors.studentHint")
              }
              value={sponsorParty}
              options={[
                { value: "sponsor", label: t("sponsors.partySponsor") },
                { value: "student", label: t("sponsors.partyStudent") },
              ]}
              onChange={(e) =>
                setSponsorParty(e.target.value === "student" ? "student" : "sponsor")
              }
              className="max-w-md"
            />
            {sponsorParty === "sponsor" ? (
              <div className="grid gap-4 md:grid-cols-2">
                {settings.sponsors.map((s) => (
                  <TextField
                    key={s.sponsor_id}
                    label={t("sponsors.ledger", { sponsor: s.name })}
                    hint={t("sponsors.ledgerHint", { name: s.default_ledger })}
                    name={`sponsor-${s.sponsor_id}`}
                    id={fieldId(`sponsor_ledgers.${s.sponsor_id}`)}
                    error={fieldError(`sponsor_ledgers.${s.sponsor_id}`)}
                    defaultValue={s.ledger ?? ""}
                    placeholder={s.default_ledger}
                    maxLength={100}
                    autoComplete="off"
                  />
                ))}
              </div>
            ) : null}
          </fieldset>
        ) : null}
        {error !== undefined ? <ApiErrorAlert error={error} namespace="tally" /> : null}
        {saved ? (
          <p role="status" className="text-sm text-ink">
            {t("mapping.saved")}
          </p>
        ) : null}
        {editable ? (
          <Button type="submit" loading={pending} disabled={pending}>
            {pending ? t("mapping.saving") : t("mapping.save")}
          </Button>
        ) : (
          <p className="text-sm text-ink-muted">{t("mapping.readOnly")}</p>
        )}
      </form>
    </Card>
  );
}

// --- export -------------------------------------------------------------------------------------

function ExportCard({ configured }: { configured: boolean }) {
  const t = useTranslations("tally.vouchers");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [includeExported, setIncludeExported] = useState(false);
  const [answer, setAnswer] = useState<{ for: string; preview: VoucherPreview } | null>(null);
  const [busy, setBusy] = useState<"preview" | "download" | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const [done, setDone] = useState(false);
  const request = { period_from: from, period_to: to || from, include_exported: includeExported };
  // Only the check of the dates shown now: a slow answer for dates changed meanwhile would
  // otherwise offer a file for days nobody checked.
  const asked = JSON.stringify(request);
  const preview = answer?.for === asked ? answer.preview : null;

  const check = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy("preview");
    setError(undefined);
    setDone(false);
    previewExport(api, request)
      .then((out) => setAnswer({ for: asked, preview: out }))
      .catch((failure: unknown) => setError(failure))
      .finally(() => setBusy(null));
  };
  const download = () => {
    setBusy("download");
    setError(undefined);
    downloadExport(api, request)
      .then(async ({ name, text }) => {
        saveText(name, text, "application/xml;charset=utf-8");
        setDone(true);
        setAnswer(null);
        // The files list, and the ledger check (it counts vouchers not exported yet).
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: VOUCHER_KEYS.exports }),
          queryClient.invalidateQueries({ queryKey: VOUCHER_KEYS.check }),
        ]);
      })
      .catch((failure: unknown) => setError(failure))
      .finally(() => setBusy(null));
  };
  const count = (n: number) => formatCount(n, locale) ?? String(n);

  return (
    <Card title={t("export.title")} description={t("export.description")}>
      {!configured ? (
        <Alert tone="info" title={t("export.notConfiguredTitle")}>
          {t("export.notConfiguredBody")}
        </Alert>
      ) : null}
      <form onSubmit={check} className="mt-4 flex flex-wrap items-end gap-4">
        <PeriodField
          legend={t("export.period")}
          fromLabel={t("export.from")}
          toLabel={t("export.to")}
          today={todayInIndia()}
          value={{ from, to }}
          onValueChange={(period) => {
            setFrom(period.from);
            setTo(period.to);
          }}
        />
        <label className="flex items-center gap-2 pb-2">
          <input
            type="checkbox"
            className="size-4 accent-primary"
            checked={includeExported}
            onChange={(e) => {
              setIncludeExported(e.target.checked);
            }}
          />
          {t("export.includeExported")}
        </label>
        <Button
          type="submit"
          variant="secondary"
          loading={busy === "preview"}
          // Without a first day the API can only refuse the check (422).
          disabled={busy !== null || !from}
        >
          {t("export.check")}
        </Button>
      </form>
      {preview ? (
        <div className="mt-4 space-y-3" aria-live="polite">
          <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
            {preview.by_kind
              .filter((k) => k.count > 0)
              .map((k) => (
                <div key={k.kind} className="flex justify-between gap-4">
                  <dt>{t(`kinds.${k.kind}`)}</dt>
                  <dd className="num">
                    {t("export.newOf", { new: count(k.new), all: count(k.count) })}
                  </dd>
                </div>
              ))}
            <div className="flex justify-between gap-4">
              <dt>{t("export.cashIn")}</dt>
              <dd className="num">{formatInr(preview.cash_in, locale)}</dd>
            </div>
            <div className="flex justify-between gap-4">
              <dt>{t("export.cashOut")}</dt>
              <dd className="num">{formatInr(preview.cash_out, locale)}</dd>
            </div>
          </dl>
          {preview.vouchers === 0 ? <p className="text-sm">{t("export.empty")}</p> : null}
          {preview.open_days.length > 0 ? (
            <Alert tone="warning" title={t("export.openDaysTitle")}>
              {t("export.openDaysBody", {
                days: preview.open_days.map((d) => formatDate(d) ?? d).join(", "),
              })}
            </Alert>
          ) : null}
          {preview.missing.length > 0 ? (
            <Alert tone="warning" title={t("export.missingTitle")}>
              <ul className="list-disc pl-5">
                {preview.missing.map((m) => (
                  <li key={m.field}>
                    <a className="underline" href={`#${fieldId(m.field)}`}>
                      {m.field.startsWith("mode_ledgers.")
                        ? t("mapping.modeLedger", {
                            mode: t(
                              `modes.${m.field.slice("mode_ledgers.".length) as ReceiptMode}`,
                            ),
                          })
                        : m.label}
                    </a>
                  </li>
                ))}
              </ul>
            </Alert>
          ) : null}
          {preview.students_on_receivable > 0 ? (
            <p className="text-sm text-ink-muted">
              {t("export.onReceivable", { count: preview.students_on_receivable })}
            </p>
          ) : null}
          {preview.sponsor_vouchers > 0 ? (
            <p className="text-sm text-ink-muted">
              {t("export.onSponsor", { count: preview.sponsor_vouchers })}
            </p>
          ) : null}
          {preview.already_exported > 0 && !includeExported ? (
            <p className="text-sm text-ink-muted">
              {t("export.alreadyExported", { count: preview.already_exported })}
            </p>
          ) : null}
          <Button
            onClick={download}
            loading={busy === "download"}
            disabled={!preview.ready || busy !== null}
          >
            {t("export.download")}
          </Button>
          <p className="text-sm text-ink-muted">{t("export.importHint")}</p>
        </div>
      ) : null}
      {done ? (
        <p role="status" className="mt-4 text-sm">
          {t("export.done")}
        </p>
      ) : null}
      {error !== undefined ? (
        <ApiErrorAlert error={error} namespace="tally" className="mt-4" />
      ) : null}
    </Card>
  );
}

// --- history ------------------------------------------------------------------------------------

function HistoryCard() {
  const t = useTranslations("tally.vouchers");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const exports = useVoucherExports(can([REPORT, FINANCE_READ]));
  if (!can([REPORT, FINANCE_READ])) return null;
  return (
    <Card title={t("history.title")}>
      {exports.status === "loading" ? <LoadingState label={t("history.loading")} /> : null}
      {exports.status === "ready" && exports.data.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("history.empty")}</p>
      ) : null}
      {exports.status === "ready" && exports.data.length > 0 ? (
        <TableScroll label={t("history.title")}>
          <Table>
            <THead>
              <Tr>
                <Th>{t("history.period")}</Th>
                <Th className="text-right">{t("history.vouchers")}</Th>
                <Th className="text-right">{t("history.net")}</Th>
                <Th>{t("history.by")}</Th>
              </Tr>
            </THead>
            <TBody>
              {exports.data.map((x) => (
                <Tr key={x.id}>
                  <Td>
                    {formatDate(x.period_from)} – {formatDate(x.period_to)}
                    {x.include_exported ? (
                      <span className="block text-xs text-ink-muted">{t("history.repeat")}</span>
                    ) : null}
                  </Td>
                  <Td className="num text-right">
                    {t("export.newOf", {
                      new: formatCount(x.new_vouchers, locale) ?? "",
                      all: formatCount(x.vouchers, locale) ?? "",
                    })}
                  </Td>
                  <Td className="num text-right">{formatInr(x.cash_total, locale)}</Td>
                  <Td>
                    {x.created_by_name ?? "—"}
                    <span className="block text-xs text-ink-muted">
                      {formatDateTime(x.created_at)}
                    </span>
                  </Td>
                </Tr>
              ))}
            </TBody>
          </Table>
        </TableScroll>
      ) : null}
      {exports.status === "error" || exports.status === "unavailable" ? (
        <p className="text-sm text-ink-muted">{t("history.loadError")}</p>
      ) : null}
    </Card>
  );
}

// --- ledger-vs-Tally check ----------------------------------------------------------------------

function CheckCard() {
  const t = useTranslations("tally.vouchers");
  const locale = useLocale() as Locale;
  const check = useLedgerCheck(true);
  return (
    <Card title={t("check.title")} description={t("check.description")}>
      {check.status === "loading" ? <LoadingState label={t("check.loading")} /> : null}
      {isConnectorOff(check) ? <p className="text-sm text-ink-muted">{t("check.off")}</p> : null}
      {check.status === "ready" && check.data.as_of === null ? (
        <p className="text-sm text-ink-muted">{t("check.noSync")}</p>
      ) : null}
      {check.status === "ready" && check.data.as_of !== null ? (
        <div className="space-y-3">
          <p className="text-sm">
            {t("check.summary", {
              asOf: formatDate(check.data.as_of) ?? check.data.as_of,
              compared: check.data.compared,
              differing: check.data.differing,
            })}
          </p>
          {check.data.not_exported > 0 ? (
            <p className="text-sm text-ink-muted">
              {t("check.notExported", { count: check.data.not_exported })}
            </p>
          ) : null}
          {check.data.sponsor_party === "sponsor" && Number(check.data.sponsor_share) !== 0 ? (
            <p className="text-sm text-ink-muted" data-testid="check-sponsor-share">
              {t("check.sponsorShare", {
                amount: formatInr(check.data.sponsor_share, locale) ?? check.data.sponsor_share,
                count: check.data.sponsor_ledgers,
              })}
            </p>
          ) : null}
          {check.data.sponsor_party === "student" ? (
            <p className="text-sm text-ink-muted">{t("check.sponsorOnFamily")}</p>
          ) : null}
          {check.data.rows.length > 0 ? (
            <TableScroll label={t("check.title")}>
              <Table>
                <THead>
                  <Tr>
                    <Th>{t("check.ledger")}</Th>
                    <Th className="text-right">{t("check.tally")}</Th>
                    <Th className="text-right">{t("check.schoolos")}</Th>
                    <Th className="text-right">{t("check.difference")}</Th>
                  </Tr>
                </THead>
                <TBody>
                  {check.data.rows.map((r) => (
                    <Tr key={`${r.kind}:${r.ledger_name}`}>
                      <Td>
                        {r.ledger_name}
                        <span className="block text-xs text-ink-muted">
                          {t(`check.kinds.${r.kind}`)}
                        </span>
                        <span className="block text-xs text-ink-muted">
                          {t(`check.states.${r.state}`)}
                        </span>
                      </Td>
                      <Td className="num text-right">
                        {r.tally_balance === null ? "—" : formatInr(r.tally_balance, locale)}
                      </Td>
                      <Td className="num text-right">
                        {r.schoolos_balance === null ? "—" : formatInr(r.schoolos_balance, locale)}
                      </Td>
                      <Td className="num text-right">{formatInr(r.difference, locale)}</Td>
                    </Tr>
                  ))}
                </TBody>
              </Table>
            </TableScroll>
          ) : (
            <p className="text-sm">{t("check.allMatch")}</p>
          )}
        </div>
      ) : null}
    </Card>
  );
}
