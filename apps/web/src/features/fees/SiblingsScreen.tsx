"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState, type FormEvent } from "react";
import * as z from "@/lib/zod";
import { MoneyField } from "@/components/form/MoneyField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { Toggle } from "@/components/ui/Toggle";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount, formatInr } from "@/lib/format";
import { KEYS, REASON_MAX, useHeads } from "./data";
import { FeesGate, NoAccess } from "./parts";
import {
  checkDraft,
  draftOf,
  endable,
  MAX_TIERS,
  POSITIONS,
  REPORT_READERS,
  requestable,
  requestSiblingConcessions,
  requestSiblingEnds,
  RULE_READERS,
  saveSiblingRule,
  SIBLING_KEYS,
  SUGGESTION_READERS,
  useSiblingReport,
  useSiblingRule,
  useSiblingSuggestions,
  type RuleDraft,
  type SiblingEnd,
  type SiblingRule,
  type SiblingSuggestion,
} from "./siblings";

const STATUS_PILL: Record<string, PillVariant> = {
  suggested: "progress",
  requested: "review",
  approved: "done",
  nothing_to_concede: "tag",
  order_unknown: "negative",
  end_requested: "review",
  nothing_to_reverse: "tag",
};
const INVALIDATE = [SIBLING_KEYS.all, KEYS.all] as const;

function StatusPill({ status }: { status: string }) {
  const t = useTranslations("fees.siblings.status");
  return <Pill variant={STATUS_PILL[status] ?? "tag"}>{t(status as "suggested")}</Pill>;
}

function useShare() {
  const t = useTranslations("fees.siblings");
  const locale = useLocale() as Locale;
  return (basis: string | null | undefined, value: string | null | undefined) =>
    !basis || !value
      ? "—"
      : basis === "percent"
        ? t("percentOf", { value: String(Number(value)) })
        : t("amountOf", { amount: formatInr(value, locale) ?? value });
}

function toggled(set: ReadonlySet<string>, id: string): Set<string> {
  const next = new Set(set);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  return next;
}

const reasonSchema = z.object({
  reason: z
    .string()
    .trim()
    .max(REASON_MAX, { error: "tooLong" })
    .refine((v) => v === "" || v.length >= 10, { error: "tooShort" }),
});

// --- suggestions (FR-FEE-228..235) ---------------------------------------------------------------

function SuggestionRows({
  rows,
  selected,
  onToggle,
  selectable,
}: {
  rows: readonly SiblingSuggestion[];
  selected: ReadonlySet<string>;
  onToggle: (id: string) => void;
  selectable: boolean;
}) {
  const t = useTranslations("fees.siblings");
  const locale = useLocale() as Locale;
  const share = useShare();
  return (
    <TableScroll label={t("suggestionsTitle")}>
      <Table>
        <caption className="sr-only">{t("suggestionsTitle")}</caption>
        <THead>
          <Tr>
            {selectable ? (
              <Th>
                <span className="sr-only">{t("choose")}</span>
              </Th>
            ) : null}
            <Th>{t("student")}</Th>
            <Th>{t("position")}</Th>
            <Th>{t("concession")}</Th>
            <Th numeric>{t("estimated")}</Th>
            <Th>{t("state")}</Th>
          </Tr>
        </THead>
        <TBody>
          {rows.map((r) => (
            <Tr key={r.account_id}>
              {selectable ? (
                <Td>
                  {r.status === "suggested" ? (
                    <input
                      type="checkbox"
                      className="size-5"
                      checked={selected.has(r.account_id)}
                      onChange={() => onToggle(r.account_id)}
                      aria-label={t("chooseStudent", { name: r.display_name ?? "—" })}
                    />
                  ) : null}
                </Td>
              ) : null}
              <Td>
                <Link href={`/fees/accounts/${r.account_id}`} className="font-semibold">
                  {r.display_name ?? "—"}
                </Link>
                <span className="block text-sm text-ink-muted">
                  {[r.admission_no, r.class_section].filter(Boolean).join(" · ")}
                </span>
              </Td>
              <Td>
                {r.position
                  ? t("positionOf", { position: r.position, size: r.family_size })
                  : t("positionUnknown")}
              </Td>
              <Td>{share(r.basis, r.value)}</Td>
              <Td numeric>{formatInr(r.estimated_amount, locale)}</Td>
              <Td>
                <StatusPill status={r.status} />
                {r.status === "requested" ? (
                  <Link href="/fees/approvals" className="block text-sm">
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

function EndRows({
  rows,
  selected,
  onToggle,
  selectable,
}: {
  rows: readonly SiblingEnd[];
  selected: ReadonlySet<string>;
  onToggle: (id: string) => void;
  selectable: boolean;
}) {
  const t = useTranslations("fees.siblings");
  const locale = useLocale() as Locale;
  return (
    <TableScroll label={t("endsTitle")}>
      <Table>
        <caption className="sr-only">{t("endsTitle")}</caption>
        <THead>
          <Tr>
            {selectable ? (
              <Th>
                <span className="sr-only">{t("choose")}</span>
              </Th>
            ) : null}
            <Th>{t("student")}</Th>
            <Th>{t("why")}</Th>
            <Th numeric>{t("approvedAmount")}</Th>
            <Th numeric>{t("reversible")}</Th>
            <Th>{t("state")}</Th>
          </Tr>
        </THead>
        <TBody>
          {rows.map((r) => (
            <Tr key={r.concession_id}>
              {selectable ? (
                <Td>
                  {r.status === "suggested" ? (
                    <input
                      type="checkbox"
                      className="size-5"
                      checked={selected.has(r.concession_id)}
                      onChange={() => onToggle(r.concession_id)}
                      aria-label={t("chooseStudent", { name: r.display_name ?? "—" })}
                    />
                  ) : null}
                </Td>
              ) : null}
              <Td>
                <Link href={`/fees/accounts/${r.account_id}`} className="font-semibold">
                  {r.display_name ?? "—"}
                </Link>
                <span className="block text-sm text-ink-muted">{r.class_section ?? ""}</span>
              </Td>
              <Td>
                {r.reason_code === "tier_changed" && r.position_now
                  ? t("whyTier", { then: r.position_then, now: r.position_now })
                  : t("whyLeft", { then: r.position_then })}
              </Td>
              <Td numeric>{formatInr(r.approved_amount, locale)}</Td>
              <Td numeric>{formatInr(r.reversible_amount, locale)}</Td>
              <Td>
                <StatusPill status={r.status} />
              </Td>
            </Tr>
          ))}
        </TBody>
      </Table>
    </TableScroll>
  );
}

function SuggestionsTab() {
  const t = useTranslations("fees.siblings");
  const can = useStaffCan();
  const api = useBffClient("staff");
  const data = useSiblingSuggestions();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [ends, setEnds] = useState<Set<string>>(new Set());
  const canRequest = can("fee.concession.request");
  const canEnd = can("fee.manage");
  return (
    <FeesGate data={data}>
      {(out) => {
        const open = requestable(out.suggestions);
        const chosen = open.filter((id) => selected.has(id));
        const endOpen = endable(out.ends);
        const endChosen = endOpen.filter((id) => ends.has(id));
        const year = out.academic_year_id ?? "";
        return (
          <div className="space-y-5">
            {!out.rule_enabled ? (
              <Alert tone="info" title={t("noRuleTitle")}>
                {t("noRuleBody")}
              </Alert>
            ) : null}
            <Card
              title={t("suggestionsTitle")}
              description={t("qualify", { count: out.suggested })}
              actions={
                canRequest && open.length > 0 ? (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() =>
                        setSelected(chosen.length === open.length ? new Set() : new Set(open))
                      }
                    >
                      {chosen.length === open.length ? t("clearAll") : t("chooseAll")}
                    </Button>
                    <ActionDialog
                      triggerLabel={t("requestN", { count: chosen.length })}
                      triggerVariant="primary"
                      triggerSize="sm"
                      triggerDisabled={chosen.length === 0}
                      title={t("requestTitle", { count: chosen.length })}
                      description={t("requestBody")}
                      consequence={t("requestConsequence")}
                      confirmLabel={t("requestN", { count: chosen.length })}
                      schema={reasonSchema}
                      invalidate={INVALIDATE}
                      errorNamespace="fees"
                      onSuccess={() => setSelected(new Set())}
                      submit={(input, key) =>
                        requestSiblingConcessions(api, year, chosen, input.reason || null, key)
                      }
                    >
                      {(errors) => (
                        <TextAreaField
                          name="reason"
                          label={t("reason")}
                          hint={t("reasonHint")}
                          error={errors.reason}
                          maxLength={REASON_MAX}
                          rows={2}
                        />
                      )}
                    </ActionDialog>
                  </div>
                ) : null
              }
            >
              {out.suggestions.length === 0 ? (
                <p>{t("suggestionsEmpty")}</p>
              ) : (
                <SuggestionRows
                  rows={out.suggestions}
                  selected={selected}
                  onToggle={(id) => setSelected((s) => toggled(s, id))}
                  selectable={canRequest}
                />
              )}
            </Card>
            {out.ends.length > 0 ? (
              <Card
                title={t("endsTitle")}
                description={t("endsBody")}
                actions={
                  canEnd && endOpen.length > 0 ? (
                    <ActionDialog
                      triggerLabel={t("endN", { count: endChosen.length })}
                      triggerVariant="secondary"
                      triggerSize="sm"
                      triggerDisabled={endChosen.length === 0}
                      title={t("endTitle", { count: endChosen.length })}
                      description={t("endBody")}
                      consequence={t("endConsequence")}
                      confirmLabel={t("endN", { count: endChosen.length })}
                      schema={reasonSchema}
                      invalidate={INVALIDATE}
                      errorNamespace="fees"
                      onSuccess={() => setEnds(new Set())}
                      submit={(input, key) =>
                        requestSiblingEnds(api, year, endChosen, input.reason || null, key)
                      }
                    >
                      {(errors) => (
                        <TextAreaField
                          name="reason"
                          label={t("reason")}
                          hint={t("reasonHint")}
                          error={errors.reason}
                          maxLength={REASON_MAX}
                          rows={2}
                        />
                      )}
                    </ActionDialog>
                  ) : null
                }
              >
                <EndRows
                  rows={out.ends}
                  selected={ends}
                  onToggle={(id) => setEnds((s) => toggled(s, id))}
                  selectable={canEnd}
                />
              </Card>
            ) : null}
          </div>
        );
      }}
    </FeesGate>
  );
}

// --- the rule (FR-FEE-226, FR-FEE-227) -----------------------------------------------------------

function RuleForm({
  rule,
  saved,
  onSaved: setSaved,
}: {
  rule: SiblingRule;
  /** Kept by the tab: the form starts again with each saved version. */
  saved: boolean;
  onSaved: (saved: boolean) => void;
}) {
  const t = useTranslations("fees.siblings");
  const can = useStaffCan();
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const heads = useHeads();
  const editable = can("fee.manage");
  const [draft, setDraft] = useState<RuleDraft>(() => draftOf(rule.configured ? rule : null));
  const [dirty, setDirty] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState<unknown>(undefined);
  const [pending, setPending] = useState(false);

  function change(next: Partial<RuleDraft>) {
    setDraft((d) => ({ ...d, ...next }));
    setDirty(true);
    setSaved(false);
  }

  function setTier(i: number, next: Partial<RuleDraft["tiers"][number]>) {
    change({ tiers: draft.tiers.map((x, j) => (j === i ? { ...x, ...next } : x)) });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (pending) return;
    const checked = checkDraft(draft);
    setErrors(checked.errors);
    setFailure(undefined);
    if (!checked.body) return;
    setPending(true);
    try {
      await saveSiblingRule(api, checked.body, rule.version ?? null);
      setDirty(false);
      setSaved(true);
      await queryClient.invalidateQueries({ queryKey: SIBLING_KEYS.all });
    } catch (error) {
      setFailure(error);
    } finally {
      setPending(false);
    }
  }

  const err = (key: string) =>
    errors[key] ? t(`errors.${errors[key]}` as "errors.valueInvalid") : undefined;

  return (
    <form onSubmit={save} className="space-y-5" noValidate>
      {editable && rule.examples.length > 0 ? (
        <Card title={t("examplesTitle")} description={t("examplesBody")}>
          <ul className="space-y-2">
            {rule.examples.map((ex) => (
              <li key={ex.key} className="flex flex-wrap items-center justify-between gap-3">
                <span>{ex.label}</span>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => change({ ...draftOf(ex), enabled: draft.enabled })}
                >
                  {t("useExample")}
                </Button>
              </li>
            ))}
          </ul>
        </Card>
      ) : null}
      <Card title={t("ruleTitle")} description={t("ruleBody")}>
        <fieldset disabled={!editable} className="space-y-5">
          <Toggle
            label={t("enabled")}
            description={t("enabledHint")}
            checked={draft.enabled}
            onCheckedChange={(v) => change({ enabled: v })}
            disabled={!editable}
          />
          <SelectField
            name="order_by"
            label={t("orderBy")}
            value={draft.orderBy}
            onChange={(e) => change({ orderBy: e.target.value as RuleDraft["orderBy"] })}
            options={[
              { value: "date_of_birth", label: t("orderDob") },
              { value: "admission_date", label: t("orderAdmission") },
            ]}
          />
          <fieldset
            className="space-y-2"
            aria-describedby={errors.heads ? "sib-heads-error" : undefined}
          >
            <legend className="font-semibold">{t("heads")}</legend>
            <FeesGate data={heads}>
              {(list) => (
                <ul className="grid gap-2 sm:grid-cols-2">
                  {list
                    .filter((h) => h.active)
                    .map((h) => (
                      <li key={h.id}>
                        <label className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            className="size-5"
                            checked={draft.headIds.includes(h.id)}
                            onChange={() =>
                              change({
                                headIds: draft.headIds.includes(h.id)
                                  ? draft.headIds.filter((x) => x !== h.id)
                                  : [...draft.headIds, h.id],
                              })
                            }
                          />
                          {h.name}
                        </label>
                      </li>
                    ))}
                </ul>
              )}
            </FeesGate>
            {errors.heads ? (
              <p id="sib-heads-error" className="text-sm text-danger">
                {err("heads")}
              </p>
            ) : null}
          </fieldset>
          <fieldset className="space-y-3">
            <legend className="font-semibold">{t("tiers")}</legend>
            {draft.tiers.map((tier, i) => (
              <div
                key={i}
                className="grid gap-3 sm:grid-cols-[repeat(3,minmax(0,1fr))_auto] sm:items-end"
              >
                <SelectField
                  name={`tier${i}_position`}
                  label={t("fromPosition")}
                  value={String(tier.fromPosition)}
                  onChange={(e) => setTier(i, { fromPosition: Number(e.target.value) })}
                  options={POSITIONS.map((p) => ({
                    value: String(p),
                    label: t("fromChild", { position: p }),
                  }))}
                />
                <SelectField
                  name={`tier${i}_basis`}
                  label={t("basis")}
                  value={tier.basis}
                  onChange={(e) => setTier(i, { basis: e.target.value as "percent" | "amount" })}
                  options={[
                    { value: "percent", label: t("basisPercent") },
                    { value: "amount", label: t("basisAmount") },
                  ]}
                />
                <TextField
                  name={`tier${i}_value`}
                  label={tier.basis === "percent" ? t("valuePercent") : t("valueAmount")}
                  inputMode="decimal"
                  value={tier.value}
                  onChange={(e) => setTier(i, { value: e.target.value })}
                  error={err(`tier${i}`)}
                />
                {draft.tiers.length > 1 ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => change({ tiers: draft.tiers.filter((_, j) => j !== i) })}
                  >
                    {t("removeTier")}
                  </Button>
                ) : null}
              </div>
            ))}
            {draft.tiers.length < MAX_TIERS ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={() =>
                  change({
                    tiers: [
                      ...draft.tiers,
                      {
                        fromPosition: Math.min(
                          10,
                          Math.max(...draft.tiers.map((x) => x.fromPosition)) + 1,
                        ),
                        basis: "percent",
                        value: "",
                      },
                    ],
                  })
                }
              >
                {t("addTier")}
              </Button>
            ) : null}
          </fieldset>
          <MoneyField
            name="cap"
            className="max-w-xl"
            label={t("cap")}
            hint={t("capHint")}
            value={draft.cap}
            onValueChange={(next) => change({ cap: next })}
            error={err("cap")}
          />
        </fieldset>
        {failure !== undefined ? (
          <ApiErrorAlert error={failure} namespace="fees" className="mt-4" />
        ) : null}
        {editable ? (
          <SaveBar dirty={dirty} savedLabel={saved ? t("saved") : undefined}>
            <Button type="submit" loading={pending}>
              {t("saveRule")}
            </Button>
          </SaveBar>
        ) : (
          <p className="mt-4 text-sm text-ink-muted">{t("readOnly")}</p>
        )}
      </Card>
    </form>
  );
}

function RuleTab() {
  const rule = useSiblingRule();
  const [saved, setSaved] = useState(false);
  return (
    <FeesGate data={rule}>
      {(r) => <RuleForm key={r.version ?? 0} rule={r} saved={saved} onSaved={setSaved} />}
    </FeesGate>
  );
}

// --- report (FR-FEE-238) -------------------------------------------------------------------------

function ReportTab() {
  const t = useTranslations("fees.siblings");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const report = useSiblingReport();
  return (
    <FeesGate data={report}>
      {(r) => (
        <div className="space-y-5">
          <MetricRow
            label={tc("keyNumbers")}
            unavailableLabel={tc("notAvailable")}
            items={[
              {
                id: "totalApproved",
                label: t("totalApproved"),
                value: formatInr(r.total_approved, locale),
              },
              {
                id: "totalReversed",
                label: t("totalReversed"),
                value: formatInr(r.total_reversed, locale),
              },
              { id: "netCost", label: t("netCost"), value: formatInr(r.total_net_cost, locale) },
            ]}
          />
          <Card
            title={t("reportTitle", { year: r.academic_year_label ?? "—" })}
            description={t("reportBody", {
              count: r.by_hand_approved,
              amount: formatInr(r.by_hand_amount, locale) ?? "",
            })}
          >
            <TableScroll label={t("reportTitle", { year: r.academic_year_label ?? "—" })}>
              <Table>
                <THead>
                  <Tr>
                    <Th>{t("position")}</Th>
                    <Th numeric>{t("requests")}</Th>
                    <Th numeric>{t("pendingCount")}</Th>
                    <Th numeric>{t("approvedCount")}</Th>
                    <Th numeric>{t("approvedAmount")}</Th>
                    <Th numeric>{t("reversedAmount")}</Th>
                    <Th numeric>{t("netCost")}</Th>
                  </Tr>
                </THead>
                <TBody>
                  {r.rows.map((x) => (
                    <Tr key={x.position}>
                      <Td>{t("childN", { position: x.position })}</Td>
                      <Td numeric>{formatCount(x.requests, locale)}</Td>
                      <Td numeric>{formatCount(x.pending, locale)}</Td>
                      <Td numeric>{formatCount(x.approved, locale)}</Td>
                      <Td numeric>{formatInr(x.approved_amount, locale)}</Td>
                      <Td numeric>{formatInr(x.reversed_amount, locale)}</Td>
                      <Td numeric>{formatInr(x.net_cost, locale)}</Td>
                    </Tr>
                  ))}
                </TBody>
              </Table>
            </TableScroll>
          </Card>
        </div>
      )}
    </FeesGate>
  );
}

/**
 * `/fees/siblings` (FR-FEE-226..245): who qualifies for a sibling concession under the school's
 * rule (ask for them in one go; each is approved one by one in Fee approvals), concessions to
 * end because a sibling left, the rule itself and what it costs the school.
 */
export function SiblingsScreen() {
  const t = useTranslations("fees.siblings");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
    />
  );
  if (me === undefined) return header;
  if (!RULE_READERS.some((p) => can(p))) {
    return (
      <div className="space-y-5">
        {header}
        <NoAccess />
      </div>
    );
  }
  const items = [
    ...(SUGGESTION_READERS.some((p) => can(p))
      ? [{ id: "suggestions", label: t("tabSuggestions"), panel: <SuggestionsTab /> }]
      : []),
    { id: "rule", label: t("tabRule"), panel: <RuleTab /> },
    ...(REPORT_READERS.some((p) => can(p))
      ? [{ id: "report", label: t("tabReport"), panel: <ReportTab /> }]
      : []),
  ];
  return (
    <div className="space-y-5">
      {header}
      <Alert tone="info">{t("note")}</Alert>
      <Tabs label={t("tabsLabel")} items={items} />
    </div>
  );
}
