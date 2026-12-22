"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { GuidanceNote } from "@/components/ui/GuidanceNote";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { DateField } from "@/components/form/DateField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { Menu } from "@/components/ui/Menu";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Tabs } from "@/components/ui/Tabs";
import { useDocumentOptions } from "@/features/documents/data";
import { Link } from "@/i18n/navigation";
import { toLoadable, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import * as z from "@/lib/zod";
import { DatesPanel } from "./DatesPanel";
import { HistoryDrawer } from "./HistoryDrawer";
import {
  COMPLIANCE_KEYS,
  COMPLIANCE_MANAGE,
  COMPLIANCE_READ,
  fetchRegister,
  recordCertificate,
  removeCertificate,
  updateCertificate,
  type Certificate,
  type CertificateState,
  type Register,
  type RegisterRow,
} from "./data";
import { certificateFormSchema } from "./schemas";

const STATE_VARIANTS: Record<CertificateState, PillVariant> = {
  expired: "negative",
  missing: "review",
  expiring: "progress",
  valid: "positive",
  no_expiry: "tag",
};

export function StatePill({ state }: { state: CertificateState }) {
  const t = useTranslations("compliance.state");
  return (
    <Pill variant={STATE_VARIANTS[state]} icon={state === "expired" ? "alert" : null}>
      {t(state)}
    </Pill>
  );
}

/** `another`: a further paper of a kind the school holds already (FR-FIT-100). */
type Mode = "record" | "renew" | "edit" | "another";
interface Editing {
  mode: Mode;
  kind: string;
  certificate: Certificate | null;
}

/** The record / renew / correct dialog (FR-COMP-004, FR-COMP-005, FR-COMP-008). */
function CertificateDialog({
  register,
  editing,
  onClose,
}: {
  register: Register;
  editing: Editing;
  onClose: () => void;
}) {
  const t = useTranslations("compliance.form");
  const api = useBffClient("staff");
  const [kind, setKind] = useState(editing.kind);
  const cert = editing.mode === "edit" ? editing.certificate : null;
  // A renewal mostly comes from the same office, covers the same building and is looked after by
  // the same person: only the number, the dates and the copy are new (FR-FIT-101).
  const before = editing.mode === "renew" ? editing.certificate : cert;
  const held = register.rows.some((row) => row.kind === kind && row.certificate);
  const another = editing.mode === "another" || (editing.mode === "record" && held);
  const docs = useDocumentOptions(
    { purpose: null, docType: null, status: "active" },
    cert?.document,
    t("linkedDocument"),
  );
  const kindInfo = register.kinds.find((k) => k.kind === kind);
  const ownerOptions = (register.owners ?? []).map((o) => ({
    value: o.membership_id,
    label: o.display_name ?? o.membership_id,
  }));
  const name = editing.certificate?.kind_label ?? kindInfo?.label ?? kind;
  const titles = { record: "recordTitle", renew: "renewTitle", edit: "editTitle" } as const;
  const title =
    editing.mode === "another" ? t("anotherTitle", { name }) : t(titles[editing.mode], { name });
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={title}
      description={editing.mode === "renew" ? t("renewDescription") : t("description")}
      confirmLabel={t(editing.mode === "edit" ? "save" : "record")}
      schema={certificateFormSchema}
      invalidate={[COMPLIANCE_KEYS.all]}
      errorNamespace="compliance"
      errorSummary
      submit={(data, key) =>
        cert
          ? updateCertificate(api, cert, data)
          : recordCertificate(
              api,
              data,
              editing.mode === "renew" ? editing.certificate : null,
              key,
              another,
            )
      }
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          {editing.mode === "record" ? (
            <SelectField
              label={t("kind")}
              name="kind"
              value={kind}
              onChange={(e) => setKind(e.target.value)}
              placeholder={t("choose")}
              options={register.kinds
                .filter((k) => k.offered || k.kind === "other")
                .map((k) => ({
                  value: k.kind,
                  label: k.only_if ? t("kindOnlyIf", { label: k.label, when: k.only_if }) : k.label,
                }))}
              error={errors.kind}
              required
            />
          ) : (
            <input type="hidden" name="kind" value={kind} />
          )}
          {kindInfo ? (
            <p className="text-sm text-ink-muted">
              {t("issuedByHint", { authority: kindInfo.authority })}{" "}
              {kindInfo.typical_validity_months
                ? t("typicalValidity", { months: kindInfo.typical_validity_months })
                : t("typicalNoExpiry")}{" "}
              {kindInfo.note}
            </p>
          ) : null}
          {kind === "other" ? (
            <TextField
              label={t("label")}
              name="label"
              maxLength={120}
              minLength={3}
              defaultValue={cert?.label ?? editing.certificate?.label ?? ""}
              error={errors.label}
              required
            />
          ) : null}
          {another && kind !== "other" ? <Alert tone="info">{t("anotherNote")}</Alert> : null}
          <TextField
            label={t("covers")}
            hint={t("coversHint")}
            name="covers"
            maxLength={200}
            autoComplete="off"
            defaultValue={before?.covers ?? ""}
            error={errors.covers}
            required={another && kind !== "other"}
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField
              label={t("referenceNo")}
              name="reference_no"
              maxLength={80}
              autoComplete="off"
              defaultValue={cert?.reference_no ?? ""}
              error={errors.reference_no}
            />
            <TextField
              label={t("issuedBy")}
              name="issued_by"
              maxLength={200}
              defaultValue={before?.issued_by ?? ""}
              error={errors.issued_by}
            />
            <DateField
              label={t("validFrom")}
              name="valid_from"
              defaultValue={cert?.valid_from ?? ""}
              error={errors.valid_from}
            />
            <DateField
              label={t("validUntil")}
              hint={t("validUntilHint")}
              name="valid_until"
              defaultValue={cert?.valid_until ?? ""}
              error={errors.valid_until}
            />
          </div>
          <SelectField
            label={t("document")}
            hint={docs.problem ?? t("documentHint")}
            name="document_id"
            defaultValue={cert?.document?.id ?? ""}
            placeholder={docs.ready ? t("noDocument") : t("loading")}
            options={docs.options}
            error={errors.document_id}
          />
          <p className="text-sm">
            <a
              href="/documents/new"
              target="_blank"
              rel="noopener"
              className="text-primary underline-offset-4 hover:underline"
            >
              {t("uploadNow")}
            </a>
          </p>
          <SelectField
            label={t("owner")}
            hint={t("ownerHint")}
            name="owner_membership_id"
            defaultValue={cert || before?.owner?.active ? (before?.owner?.membership_id ?? "") : ""}
            placeholder={t("noOwner")}
            options={ownerOptions}
            error={errors.owner_membership_id}
          />
          <TextAreaField
            label={t("notes")}
            name="notes"
            maxLength={500}
            rows={3}
            defaultValue={cert?.notes ?? ""}
            error={errors.notes}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/**
 * When it ends. A fire or water certificate without a date is not one "without expiry": the date was
 * left out, and nobody is reminded (FR-FIT-101).
 */
function ValidUntil({ row, usuallyEnds }: { row: RegisterRow; usuallyEnds: boolean }) {
  const t = useTranslations("compliance");
  const cert = row.certificate;
  if (row.state === "no_expiry" && usuallyEnds) {
    return (
      <span className="flex flex-col items-start gap-1">
        <Pill variant="review">{t("noDate")}</Pill>
        <span className="text-sm text-ink-muted">{t("noDateHint")}</span>
      </span>
    );
  }
  return (
    <span className="flex flex-col items-start gap-1">
      <StatePill state={row.state} />
      {cert?.valid_until ? (
        <span className="num text-sm whitespace-nowrap">
          {formatDate(cert.valid_until)}
          {cert.days_left !== null && cert.days_left >= 0 && row.state === "expiring"
            ? ` · ${t("daysLeft", { days: cert.days_left })}`
            : null}
          {cert.days_left !== null && cert.days_left < 0
            ? ` · ${t("daysAgo", { days: -cert.days_left })}`
            : null}
        </span>
      ) : null}
      {cert?.apply_by && row.state === "expiring" ? (
        <span className="text-sm font-semibold text-ink">
          {t("applyBy", { date: formatDate(cert.apply_by) ?? cert.apply_by })}
        </span>
      ) : null}
    </span>
  );
}

/**
 * The school's compliance certificate register (FC-01; FR-COMP-001..FR-COMP-018): every
 * certificate the school is expected to hold for its boards, with its validity and who renews
 * it, most urgent first. The office records, renews and corrects them; reminders go out before
 * a certificate lapses. School-level facts only, no personal data.
 */
export function ComplianceScreen() {
  const t = useTranslations("compliance");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(COMPLIANCE_READ);
  const manage = can(COMPLIANCE_MANAGE);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [removing, setRemoving] = useState<Certificate | null>(null);
  const [history, setHistory] = useState<Certificate | null>(null);
  const register = useQuery({
    queryKey: COMPLIANCE_KEYS.register,
    queryFn: () => fetchRegister(api),
    enabled: allowed,
    retry: false,
  });

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
      actions={
        allowed ? (
          <span className="flex flex-wrap gap-2">
            {/* FC-07 / FO-12: the inspection packs build on this register. */}
            <ButtonLink href="/compliance/inspection" variant="secondary">
              {t("inspectionLink")}
            </ButtonLink>
            {manage && register.data ? (
              <Button
                variant="primary"
                onClick={() => setEditing({ mode: "record", kind: "", certificate: null })}
              >
                {t("recordButton")}
              </Button>
            ) : null}
          </span>
        ) : undefined
      }
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <LoadingState label={tc("loading")} />
      </div>
    );
  }
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }

  const data = register.data;
  const columns: ColumnV2<RegisterRow>[] = [
    {
      key: "certificate",
      stack: "title",
      header: t("colCertificate"),
      cell: (row) => (
        <span className="flex flex-col gap-0.5">
          <span className="font-semibold break-words text-ink">{row.kind_label}</span>
          {row.certificate?.covers ? (
            <span className="text-sm break-words text-ink">
              {t("coversLine", { covers: row.certificate.covers })}
            </span>
          ) : null}
          {row.certificate?.reference_no ? (
            <span className="text-xs break-anywhere text-ink-muted">
              {t("reference", { number: row.certificate.reference_no })}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "validity",
      header: t("colValidity"),
      cell: (row) => (
        <ValidUntil
          row={row}
          usuallyEnds={Boolean(
            data?.kinds.find((k) => k.kind === row.kind)?.typical_validity_months,
          )}
        />
      ),
    },
    {
      key: "owner",
      header: t("colOwner"),
      cell: (row) =>
        row.certificate?.owner ? (
          <span className="text-sm break-words">
            {row.certificate.owner.display_name ?? t("ownerLeft")}
            {row.certificate.owner.active ? null : (
              <span className="block text-xs text-ink-muted">{t("ownerInactive")}</span>
            )}
          </span>
        ) : (
          <span className="text-sm text-ink-muted">{t("noOwner")}</span>
        ),
    },
    {
      key: "copy",
      header: t("colCopy"),
      cell: (row) =>
        row.certificate?.document ? (
          <Link
            href={`/documents/${row.certificate.document.id}`}
            className="inline-flex min-h-6 items-center text-sm break-anywhere text-primary underline-offset-4 hover:underline"
          >
            {row.certificate.document.title ?? t("copyHidden")}
          </Link>
        ) : row.certificate ? (
          <span className="text-sm text-ink-muted">{t("noCopy")}</span>
        ) : null,
    },
  ];
  if (manage) {
    columns.push({
      key: "actions",
      header: t("colActions"),
      cell: (row) => {
        const cert = row.certificate;
        if (!cert) {
          return (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setEditing({ mode: "record", kind: row.kind, certificate: null })}
              aria-label={t("actions.recordAria", { name: row.kind_label })}
            >
              {t("actions.record")}
            </Button>
          );
        }
        const name = cert.covers ? `${row.kind_label}, ${cert.covers}` : row.kind_label;
        return (
          <span className="flex items-center gap-1.5">
            <Button
              size="sm"
              variant={
                row.state === "expired" || row.state === "expiring" ? "primary" : "secondary"
              }
              onClick={() => setEditing({ mode: "renew", kind: cert.kind, certificate: cert })}
              aria-label={t("actions.renewAria", { name })}
            >
              {t("actions.renew")}
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setEditing({ mode: "edit", kind: cert.kind, certificate: cert })}
              aria-label={t("actions.editAria", { name })}
            >
              {t("actions.edit")}
            </Button>
            <Menu
              label={t("actions.moreAria", { name })}
              align="end"
              entries={[
                ...(cert.kind === "other"
                  ? []
                  : [
                      {
                        id: "another",
                        label: t("actions.another"),
                        icon: "plus" as const,
                        onSelect: () =>
                          setEditing({ mode: "another", kind: cert.kind, certificate: cert }),
                      },
                    ]),
                {
                  id: "history",
                  label: t("actions.history"),
                  icon: "clock",
                  onSelect: () => setHistory(cert),
                },
                {
                  id: "remove",
                  label: t("actions.remove"),
                  danger: true,
                  onSelect: () => setRemoving(cert),
                },
              ]}
            />
          </span>
        );
      },
    });
  } else {
    columns.push({
      key: "actions",
      header: t("colActions"),
      cell: (row) =>
        row.certificate ? (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setHistory(row.certificate)}
            aria-label={t("actions.historyAria", { name: row.kind_label })}
          >
            {t("actions.history")}
          </Button>
        ) : null,
    });
  }

  return (
    <div className="space-y-5">
      {header}
      {data ? (
        <MetricRow
          label={tc("keyNumbers")}
          unavailableLabel={tc("notAvailable")}
          items={[
            { id: "expired", label: t("counts.expired"), value: String(data.counts.expired) },
            {
              id: "expiring",
              label: t("counts.expiring"),
              value: String(data.counts.expiring),
            },
            { id: "missing", label: t("counts.missing"), value: String(data.counts.missing) },
            {
              id: "valid",
              label: t("counts.valid"),
              value: String(data.counts.valid + data.counts.no_expiry),
            },
          ]}
        />
      ) : null}
      <Tabs
        label={t("tabsLabel")}
        items={[
          {
            id: "certificates",
            label: t("tabCertificates"),
            panel: (
              <div className="space-y-5">
                <DataTableV2
                  id="compliance-register"
                  stacked
                  caption={t("title")}
                  captionHidden
                  columns={columns}
                  state={toLoadable({ ...register, data: data?.rows })}
                  rowKey={(row) => row.certificate?.id ?? `missing-${row.kind}`}
                  emptyTitle={t("emptyTitle")}
                  emptyBody={t("emptyBody")}
                  onRetry={() => void register.refetch()}
                />
                {data && !data.verified ? (
                  <GuidanceNote title={t("unverifiedTitle")}>{t("unverifiedBody")}</GuidanceNote>
                ) : null}
              </div>
            ),
          },
          { id: "dates", label: t("tabDates"), panel: <DatesPanel /> },
        ]}
      />
      <HistoryDrawer certificate={history} onClose={() => setHistory(null)} />
      {editing && data ? (
        <CertificateDialog register={data} editing={editing} onClose={() => setEditing(null)} />
      ) : null}
      <ActionDialog
        open={removing !== null}
        onOpenChange={(open) => {
          if (!open) setRemoving(null);
        }}
        title={t("removeDialog.title")}
        description={removing?.kind_label}
        confirmLabel={t("removeDialog.confirm")}
        confirmVariant="danger"
        consequence={t("removeDialog.consequence")}
        schema={z.object({})}
        invalidate={[COMPLIANCE_KEYS.all]}
        errorNamespace="compliance"
        submit={() => {
          if (!removing) return Promise.reject(new Error("no certificate"));
          return removeCertificate(api, removing);
        }}
      />
    </div>
  );
}
