"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { Fragment, lazy, Suspense, useState, type ReactNode } from "react";
import * as z from "@/lib/zod";
import { Alert } from "@/components/ui/Alert";
import { Avatar } from "@/components/ui/Avatar";
import { Badge, Pill } from "@/components/ui/Badge";
import { Button, type ButtonSize, type ButtonVariant } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Icon, type IconName } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/LoadingState";
import { Menu } from "@/components/ui/Menu";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { PageHeader } from "@/components/ui/PageHeader";
import { TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, THead, Th, Tr } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { Value } from "@/components/ui/Value";
import { StudentBoardCandidate } from "@/features/board-candidates/StudentBoardCandidate";
import type { AccountSummary } from "@/features/fees/data";
import { StudentFeeAccountsCard, useStudentFeeAccounts } from "@/features/fees/StudentFeeAccounts";
import { GuardianOptinsCard } from "@/features/messaging/GuardianOptins";
import { Link } from "@/i18n/navigation";
import { asList, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useDateInput } from "@/lib/date-format";
import { formatDate, formatList } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import type { Locale } from "@/i18n/routing";
import { containsFullAadhaar } from "./aadhaar";
import { toIsoDate } from "./dates";
import { GuardedTextField } from "./fields";
import { FormDialog } from "./FormDialog";
import { PERM, useStaffPermissions, type Permissions } from "./me";
import { BirthDateWords } from "./attribute-fields";
import { FillDetailsDialog } from "./FillDetails";
import {
  LoadGate,
  SourceChip,
  StudentStatusBadge,
  useAttributeIndex,
  useAttributes,
  useValueFormatter,
} from "./parts";
import { ProblemAlert, problemCode } from "./ProblemAlert";
import { SensitiveValue } from "./SensitiveValue";
import { sameValue, ValuesBySource, ValuesHistory } from "./SourceCompare";
import { EnrolmentsCard } from "./Enrolments";
import { penDigits } from "./StudentList";
import {
  GuardianDialog,
  RemoveGuardianDialog,
  StatusDialog,
  reloadOnConflict,
} from "./StudentEdit";
import {
  VALUE_SOURCES,
  isValueSource,
  type Attribute,
  type CanonicalValue,
  type Guardian,
  type SourceValue,
  type Student,
  type ValueSource,
} from "./types";

/**
 * The consents and timeline tabs (forms, charts) come after the record itself: most people open
 * this page to read the details, and it is the page opened most (NFR-PERF-030).
 */
const StudentConsentsPanel = lazy(() =>
  import("@/features/consents/StudentConsentsPanel").then((module) => ({
    default: module.StudentConsentsPanel,
  })),
);
const StudentInsights = lazy(() =>
  import("@/features/insights/StudentInsights").then((module) => ({
    default: module.StudentInsights,
  })),
);

function Later({ children }: { children: ReactNode }) {
  const tc = useTranslations("common");
  return <Suspense fallback={<LoadingState label={tc("loading")} />}>{children}</Suspense>;
}

export const studentKey = (id: string) => ["staff", "students", id] as const;

/** Who the change-request screens are for; others never get a link to them. */
const mayOpenChanges = (permissions: Permissions) =>
  permissions.has(PERM.requestChange) || permissions.has(PERM.approveChange);

/** Findings, change requests, certificates, APAAR consent and messages are other screens: link to them
    by URL (filtered to this student), from the header's "Go to" menu. */
export function relatedLinks(
  studentId: string,
  permissions: Permissions,
  t: (key: string) => string,
): { href: string; label: string; icon: IconName }[] {
  const q = `student_id=${encodeURIComponent(studentId)}`;
  return [
    ...(permissions.has(PERM.findingsRead)
      ? [{ href: `/findings?${q}`, label: t("findingsLink"), icon: "shieldCheck" as const }]
      : []),
    ...(mayOpenChanges(permissions)
      ? [
          {
            href: `/change-requests?${q}`,
            label: t("changeRequestsLink"),
            icon: "clipboard" as const,
          },
        ]
      : []),
    // US-1101: certificates are issued from the checked record, starting here.
    ...(permissions.has(PERM.certificateIssue)
      ? [
          {
            href: `/students/${encodeURIComponent(studentId)}/certificates/new`,
            label: t("issueCertificateLink"),
            icon: "plus" as const,
          },
        ]
      : []),
    ...(permissions.has(PERM.certificateRead) ||
    permissions.has(PERM.certificateIssue) ||
    permissions.has(PERM.certificateApprove)
      ? [{ href: `/certificates?${q}`, label: t("certificatesLink"), icon: "file" as const }]
      : []),
    // ADR-0039 (US-1901): the parent's APAAR consent decision and form.
    ...(permissions.has(PERM.apaarRead) || permissions.has(PERM.apaarRecord)
      ? [
          {
            href: `/apaar/students/${encodeURIComponent(studentId)}`,
            label: t("apaarConsentLink"),
            icon: "checkCircle" as const,
          },
        ]
      : []),
    // FR-MSG-017: a class teacher sees messages one student at a time; this is their way there.
    ...(permissions.has(PERM.messageRead)
      ? [{ href: `/messages?${q}`, label: t("messagesLink"), icon: "message" as const }]
      : []),
  ];
}

function canonicalState(canonical: CanonicalValue): "verified" | "provisional" | "unverified" {
  if (canonical.verified) return "verified";
  return canonical.provisional ? "provisional" : "unverified";
}

interface RowProps {
  student: Student;
  attributeKey: string;
  attribute: Attribute | undefined;
  label: string;
  permissions: Permissions;
  onVerify: (value: SourceValue, status: "verified" | "rejected") => void;
  verifying: string | null;
  /** "Change" (non-identity) or "Request a change" (identity field), when allowed. */
  action?: ReactNode;
}

/** Reading text in the sans face; codes people compare digit by digit (IDs, numbers) in mono. */
function valueFont(attribute: Attribute | undefined, key: string): string {
  if (attribute?.data_type === "date") return "num";
  const code =
    attribute?.data_type === "digits4" ||
    attribute?.data_type === "digits12" ||
    key === "admission_no" ||
    key === "udise_pen";
  return code ? "font-mono break-all" : "break-anywhere";
}

/**
 * One attribute: the value SchoolOS uses, and beside it only what the other sources add: a
 * different value in full, the sources that say the same as one line of chips.
 */
function AttributeRow({
  student,
  attributeKey,
  attribute,
  label,
  permissions,
  onVerify,
  verifying,
  action,
}: RowProps) {
  const t = useTranslations("students.detail");
  const ts = useTranslations("students");
  const locale = useLocale() as Locale;
  const format = useValueFormatter();
  const canonical = student.canonical[attributeKey];
  const values = (student.values[attributeKey] ?? []).filter((value) => value.current);
  const canReveal = permissions.has(PERM.readSensitive) && student.sensitive_revealable;
  const canVerify = permissions.has(PERM.updateNonIdentity) && attribute?.is_identity === false;
  const font = valueFont(attribute, attributeKey);

  const used = canonical?.source
    ? values.find((value) => value.source === canonical.source)
    : undefined;
  const others = values.filter((value) => value !== used);
  // "The same" only when both can be read here; a masked value is never compared.
  const same = others.filter(
    (value) =>
      canonical &&
      !canonical.masked &&
      !value.masked &&
      value.verification_status !== "rejected" &&
      !(canVerify && value.verification_status === "unverified") &&
      canonical.value !== null &&
      value.value !== null &&
      sameValue(value.value, canonical.value),
  );
  const listed = others.filter((value) => !same.includes(value));

  const shown = (value: string | null, masked: boolean, valueId?: string) =>
    masked ? (
      <SensitiveValue
        studentId={student.id}
        attributeKey={attributeKey}
        fieldLabel={label}
        valueId={valueId}
        canReveal={canReveal}
      />
    ) : (
      <span className={font}>
        <Value>{format(value, attribute)}</Value>
      </span>
    );

  const recorded = (value: SourceValue) =>
    [
      t("recordedOn", { date: formatDate(value.recorded_at) ?? "" }),
      ...(value.evidence_document_id ? [t("hasEvidence")] : []),
      ...(value.import_batch_id ? [t("fromImport")] : []),
    ].join(" · ");

  const verifyButtons = (value: SourceValue) =>
    canVerify && value.verification_status === "unverified" ? (
      <div className="flex flex-wrap gap-2" data-print="hide">
        <Button
          size="sm"
          variant="secondary"
          disabled={verifying === value.id}
          onClick={() => onVerify(value, "verified")}
        >
          {t("markVerified")}
          <span className="sr-only">
            : {label},{" "}
            {ts(`sources.${isValueSource(value.source) ? value.source : "manual_entry"}`)}
          </span>
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={verifying === value.id}
          onClick={() => onVerify(value, "rejected")}
        >
          {t("markRejected")}
          <span className="sr-only">: {label}</span>
        </Button>
      </div>
    ) : null;

  const conflicts = canonical?.conflicts.filter(isValueSource) ?? [];

  return (
    <tr id={fieldRowId(attributeKey)} className="scroll-mt-32 align-top">
      <th
        scope="row"
        className="px-4 py-3 text-left font-normal whitespace-normal text-ink-muted sm:w-52"
      >
        <span className="inline-flex items-start gap-1.5">
          {label}
          {attribute?.classification === "C3" ? (
            <>
              <Icon name="lock" className="mt-0.5 size-3.5 shrink-0" />
              <span className="sr-only">. {t("restrictedField")}</span>
            </>
          ) : null}
        </span>
        {action ? (
          <span className="mt-1 block" data-print="hide">
            {action}
          </span>
        ) : null}
      </th>
      <td className="px-4 py-3 sm:min-w-64">
        {canonical ? (
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-muted">
              <span className="text-base font-semibold text-ink">
                {shown(canonical.value, canonical.masked)}
              </span>
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                {canonical.source ? (
                  <SourceChip source={canonical.source} verification={canonicalState(canonical)} />
                ) : null}
                {canonical.provisional ? <Badge tone="warning">{t("provisional")}</Badge> : null}
                {used ? <span>{recorded(used)}</span> : null}
              </span>
            </div>
            {attributeKey === "dob" ? <BirthDateWords iso={canonical.value} /> : null}
            {conflicts.length > 0 ? (
              <Pill variant="negative" wrap>
                {t("conflicts", {
                  sources: formatList(
                    conflicts.map((source) => ts(`sourceShort.${source}`)),
                    locale,
                  ),
                })}
              </Pill>
            ) : null}
            {used ? verifyButtons(used) : null}
            {attribute?.data_type === "digits12" && !canonical.verified ? (
              // ADR-0037: an APAAR ID counts only once a person checked it.
              <p className="text-xs text-ink-muted">{t("apaarNotVerified")}</p>
            ) : null}
          </div>
        ) : (
          <Value>{null}</Value>
        )}
      </td>
      <td className="px-4 py-3">
        {others.length === 0 ? (
          <span className="text-ink-subtle max-sm:hidden">
            <Value>{null}</Value>
          </span>
        ) : (
          <ul className="space-y-2.5">
            {listed.map((value) => (
              <li key={value.id} className="space-y-1">
                {shown(value.value, value.masked, value.id)}
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted">
                  <SourceChip source={value.source} verification={value.verification_status} />
                  <span>{recorded(value)}</span>
                </div>
                {verifyButtons(value)}
              </li>
            ))}
            {same.length > 0 ? (
              <li className="flex flex-wrap items-center gap-1.5 text-xs text-ink-muted">
                <span>{t("sameIn")}</span>
                {same.map((value) => (
                  <SourceChip
                    key={value.id}
                    source={value.source}
                    verification={value.verification_status}
                  />
                ))}
              </li>
            ) : null}
          </ul>
        )}
      </td>
    </tr>
  );
}

const fieldRowId = (key: string) => `field-${key}`;

/** Fields whose sources disagree, named before the table: the reason most people look here. */
function DifferencesNotice({
  keys,
  label,
  findingsHref,
}: {
  keys: readonly string[];
  label: (key: string) => string;
  findingsHref: string | null;
}) {
  const t = useTranslations("students.detail");
  if (keys.length === 0) return null;
  return (
    <Alert tone="warning" title={t("differencesTitle", { count: keys.length })}>
      <ul className="flex flex-wrap gap-x-4 gap-y-1">
        {keys.map((key) => (
          <li key={key}>
            <a
              href={`#${fieldRowId(key)}`}
              className="inline-block min-h-6 font-semibold underline underline-offset-4"
            >
              {label(key)}
            </a>
          </li>
        ))}
      </ul>
      {findingsHref ? (
        <p className="mt-2" data-print="hide">
          <Link href={findingsHref} className="underline underline-offset-4">
            {t("differencesChecks")}
          </Link>
        </p>
      ) : null}
    </Alert>
  );
}

/* ------------------------------------------------------------------ record a value */

/** FR-STU-015: 12 digits, optionally grouped 4-4-4 by a space or hyphen (same rule as the API). */
const DIGITS12 = /^\d{4}[ -]?\d{4}[ -]?\d{4}$/;

function valueSchema(attribute: Attribute | undefined) {
  if (attribute?.data_type === "digits12") {
    // The typed APAAR ID (ADR-0037) is the one field where 12 digits are expected, so the
    // Aadhaar look-alike refusal does not apply to it; the API checks the same rule.
    return z
      .string()
      .trim()
      .min(1, { error: "required" })
      .refine((value) => DIGITS12.test(value), { error: "invalid" })
      .transform((value) => value.replace(/[ -]/g, ""));
  }
  const base = z
    .string()
    .trim()
    .min(1, { error: "required" })
    .max(1000, { error: "tooLong" })
    .refine((value) => !containsFullAadhaar(value), { error: "invalid" });
  if (attribute?.data_type === "date") {
    return base
      .refine((value) => toIsoDate(value) !== null, { error: "invalidDate" })
      .transform((value) => toIsoDate(value) ?? value);
  }
  if (attribute?.data_type === "digits4") {
    return base.refine((value) => /^\d{4}$/.test(value), { error: "invalid" });
  }
  if (attribute?.key === "udise_pen") {
    // FR-STU-017 (ADR-0039): 11 digits; spaces and hyphens are removed first, as the API does.
    return base
      .refine((value) => penDigits(value) !== null, { error: "penInvalid" })
      .transform((value) => penDigits(value) ?? value);
  }
  return base;
}

function recordSchema(attribute: Attribute | undefined) {
  return z.object({
    attribute_key: z.string().trim().min(1, { error: "chooseOption" }),
    source: z.enum(VALUE_SOURCES, { error: "chooseOption" }),
    value: valueSchema(attribute),
  });
}

function RecordValueDialog({
  student,
  attributes,
  initialKey = "",
  triggerLabel,
  triggerVariant,
  triggerSize,
  permissions,
}: {
  student: Student;
  attributes: readonly Attribute[];
  permissions: Permissions;
  /** Field chosen when the dialog opens (the row's "Change" button). */
  initialKey?: string;
  triggerLabel?: ReactNode;
  triggerVariant?: ButtonVariant;
  triggerSize?: ButtonSize;
}) {
  const t = useTranslations("students.record");
  const ts = useTranslations("students");
  const dates = useDateInput();
  const tc = useTranslations("common");
  const locale = useLocale();
  const api = useBffClient("staff");
  const [key, setKey] = useState(initialKey);
  const [raw, setRaw] = useState("");
  const usedFor = (name: string) => {
    const used = student.canonical[name]?.source;
    return used && isValueSource(used) ? used : null;
  };
  // "Change" on a value of the register or the office replaces that value (FR-QA5-033).
  const startSource = (name: string): string => {
    const used = attributes.find((item) => item.key === name)?.is_identity ? null : usedFor(name);
    return used === "admission_register" || used === "manual_entry" ? used : "";
  };
  const [source, setSource] = useState(startSource(initialKey));
  const format = useValueFormatter();
  const attribute = attributes.find((item) => item.key === key);
  const sources: readonly ValueSource[] = attribute?.allowed_sources
    ? VALUE_SOURCES.filter((source) => attribute.allowed_sources?.includes(source))
    : VALUE_SOURCES;

  const used = usedFor(key);
  const rank = (name: string) => {
    const position = attribute?.precedence.indexOf(name) ?? -1;
    return position < 0 ? Number.MAX_SAFE_INTEGER : position;
  };
  // Identity fields, the PEN and the APAAR ID go by what was checked, not by the order alone.
  const keptSource =
    attribute &&
    !attribute.is_identity &&
    attribute.data_type !== "digits12" &&
    attribute.key !== "udise_pen" &&
    used &&
    source &&
    rank(used) < rank(source)
      ? used
      : null;

  const valueError = (error: string | undefined) => {
    if (!error) return undefined;
    if (attribute?.data_type === "digits12") return t("digits12Invalid");
    if (containsFullAadhaar(raw)) return ts("aadhaarNotAllowed");
    if (attribute?.data_type === "date") return ts("dateInvalid", dates.hint("2012-03-14"));
    if (attribute?.data_type === "digits4") return t("digits4Invalid");
    return error;
  };

  return (
    <FormDialog
      triggerLabel={triggerLabel ?? t("open")}
      {...(triggerVariant ? { triggerVariant } : {})}
      {...(triggerSize ? { triggerSize } : {})}
      title={t("title")}
      description={t("description")}
      confirmLabel={t("submit")}
      problems="students.errors"
      problemAction={(error) =>
        problemCode(error) === "identity_change_required" ? (
          mayOpenChanges(permissions) ? (
            <Link
              href={`/change-requests?student_id=${encodeURIComponent(student.id)}`}
              className="font-semibold underline"
            >
              {t("goToChangeRequests")}
            </Link>
          ) : null
        ) : (
          reloadOnConflict([studentKey(student.id)])(error)
        )
      }
      schema={recordSchema(attribute)}
      onOpen={() => {
        setKey(initialKey);
        setSource(startSource(initialKey));
        setRaw("");
      }}
      // The lists show the village, the father and the number too.
      invalidate={[["staff", "students"]]}
      submit={(data, idempotencyKey) =>
        unwrap(
          api.POST("/api/v1/students/{student_id}/values", {
            params: { path: { student_id: student.id } },
            // If-Match: refuse to add a value on top of changes made since this page loaded.
            headers: { "Idempotency-Key": idempotencyKey, "If-Match": `"${student.version}"` },
            body: { attribute_key: data.attribute_key, source: data.source, value: data.value },
          }),
        )
      }
    >
      {(errors) => (
        <>
          <SelectField
            name="attribute_key"
            label={t("field")}
            placeholder={tc("chooseOne")}
            error={errors.attribute_key}
            value={key}
            onChange={(event) => {
              setKey(event.currentTarget.value);
              setSource(startSource(event.currentTarget.value));
              setRaw("");
            }}
            options={attributes.map((item) => ({
              value: item.key,
              label: locale === "te" && item.label_te ? item.label_te : item.label_en,
            }))}
          />
          <SelectField
            name="source"
            label={t("source")}
            hint={t("sourceHint")}
            error={errors.source}
            value={source}
            onChange={(event) => setSource(event.currentTarget.value)}
            placeholder={tc("chooseOne")}
            options={sources.map((value) => ({ value, label: ts(`sources.${value}`) }))}
          />
          {keptSource ? (
            <p role="status" className="text-sm text-ink">
              {t("otherStaysInUse", { source: ts(`sources.${keptSource}`) })}
            </p>
          ) : null}
          {attribute?.data_type === "enum" && attribute.allowed_values ? (
            <SelectField
              name="value"
              label={t("value")}
              placeholder={tc("chooseOne")}
              error={errors.value}
              options={attribute.allowed_values.map((value) => ({
                value,
                label: format(value, attribute) ?? value,
              }))}
            />
          ) : attribute?.data_type === "digits12" ? (
            // The APAAR ID (ADR-0037): 12 digits are expected here, so no Aadhaar paste guard.
            <TextField
              name="value"
              label={t("value")}
              hint={t("digits12Hint")}
              error={valueError(errors.value)}
              value={raw}
              onChange={(event) => setRaw(event.currentTarget.value)}
              autoComplete="off"
              maxLength={14}
              inputMode="numeric"
            />
          ) : (
            <GuardedTextField
              name="value"
              label={t("value")}
              hint={
                attribute?.data_type === "date"
                  ? ts("dateHint", dates.hint("2012-03-14"))
                  : attribute?.data_type === "digits4"
                    ? t("digits4Hint")
                    : key === "udise_pen"
                      ? t("penHint")
                      : undefined
              }
              error={valueError(errors.value)}
              value={raw}
              onChange={(event) => setRaw(event.currentTarget.value)}
              autoComplete="off"
              maxLength={attribute?.data_type === "digits4" ? 4 : 1000}
              inputMode={
                attribute?.data_type === "digits4" || attribute?.data_type === "date"
                  ? "numeric"
                  : undefined
              }
            />
          )}
          {attribute?.is_identity ? <Alert tone="info">{t("identityNote")}</Alert> : null}
        </>
      )}
    </FormDialog>
  );
}

/* ------------------------------------------------------------------ guardians */

/** "Grandmother" when the office wrote it, else Father, Mother or Guardian. */
function GuardianName({ row }: { row: Guardian }) {
  const t = useTranslations("students.guardians");
  const children = row.other_children ?? [];
  return (
    <span className="flex flex-col gap-1">
      <span className="flex flex-wrap items-center gap-2">
        <Avatar name={row.full_name} size="sm" decorative />
        {row.full_name}
        {row.is_primary ? <Badge tone="info">{t("primary")}</Badge> : null}
      </span>
      {children.length > 0 ? (
        // FR-FIT-007: brothers and sisters on record, one press away.
        <span className="text-sm text-ink-muted">
          {t("alsoParentOf")}{" "}
          {children.map((child, position) => (
            <Fragment key={child.student_id}>
              {position > 0 ? "; " : null}
              <Link
                href={`/students/${child.student_id}`}
                className="text-primary underline underline-offset-4"
              >
                {[child.display_name, child.class_section].filter(Boolean).join(", ")}
              </Link>
            </Fragment>
          ))}
        </span>
      ) : null}
    </span>
  );
}

function GuardiansCard({
  student,
  guardians,
  permissions,
}: {
  student: Student;
  guardians: Loadable<readonly Guardian[]>;
  permissions: Permissions;
}) {
  const t = useTranslations("students.guardians");
  const tc = useTranslations("common");
  const canReveal = permissions.has(PERM.readSensitive) && student.sensitive_revealable;
  const canEdit = permissions.has(PERM.updateNonIdentity);
  const relationship = (value: string) =>
    value === "father" || value === "mother" || value === "guardian"
      ? t(`relationship.${value}`)
      : value;

  const contact = (guardian: Guardian, kind: "phone" | "address") => {
    const present = kind === "phone" ? guardian.has_phone : guardian.has_address;
    const value = kind === "phone" ? guardian.phone : guardian.address;
    if (!present) return <Value>{null}</Value>;
    if (!guardian.masked) return <Value>{value}</Value>;
    return (
      <SensitiveValue
        studentId={student.id}
        attributeKey={kind === "phone" ? "guardian_phone" : "guardian_address"}
        guardianId={guardian.id}
        fieldLabel={t(kind === "phone" ? "phoneOf" : "addressOf", { name: guardian.full_name })}
        canReveal={canReveal}
      />
    );
  };

  const columns: ColumnV2<Guardian>[] = [
    {
      key: "name",
      header: t("colName"),
      cell: (row) => <GuardianName row={row} />,
    },
    {
      key: "relationship",
      header: t("colRelationship"),
      cell: (row) => row.relation_detail ?? relationship(row.relationship),
    },
    { key: "phone", header: t("colPhone"), cell: (row) => contact(row, "phone") },
    { key: "address", header: t("colAddress"), cell: (row) => contact(row, "address") },
    ...(canEdit
      ? [
          {
            key: "actions",
            header: <span className="sr-only">{tc("actions")}</span>,
            cell: (row: Guardian) => (
              <span className="flex flex-wrap gap-1" data-print="hide">
                <GuardianDialog studentId={student.id} guardian={row} />
                <RemoveGuardianDialog studentId={student.id} guardian={row} />
              </span>
            ),
          },
        ]
      : []),
  ];

  return (
    <Card
      title={t("title")}
      description={t("description")}
      actions={
        canEdit ? (
          <GuardianDialog
            studentId={student.id}
            hasMainContact={
              guardians.status === "ready" && guardians.data.some((row) => row.is_primary)
            }
            parents={{
              father_name: student.canonical.father_name?.value ?? undefined,
              mother_name: student.canonical.mother_name?.value ?? undefined,
            }}
          />
        ) : null
      }
    >
      <DataTableV2
        caption={t("title")}
        captionHidden
        columns={columns}
        state={guardians}
        rowKey={(row) => row.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
    </Card>
  );
}

/* ------------------------------------------------------------------ the page */

export interface StudentDetailViewProps {
  student: Loadable<Student>;
  attributes: Loadable<readonly Attribute[]>;
  guardians: Loadable<readonly Guardian[]>;
  permissions: Permissions;
  /** FR-FEE-281: the student's fee accounts, when the reader may see fees and fees are on. */
  fees?: { visible: boolean; accounts: Loadable<AccountSummary[]> };
}

/** US-301 / FR-STU-001..008: canonical profile with every source's value, guardians, class. */
export function StudentDetailView({
  student,
  attributes,
  guardians,
  permissions,
  fees,
}: StudentDetailViewProps) {
  const t = useTranslations("students.detail");
  const tl = useTranslations("students.list");
  const index = useAttributeIndex(attributes);
  const api = useBffClient("staff");
  const [verifying, setVerifying] = useState<string | null>(null);
  const [verifyError, setVerifyError] = useState<unknown>(undefined);
  const [verified, setVerified] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const te = useTranslations("students.edit");
  const canEdit = permissions.has(PERM.updateNonIdentity);
  const canRequest = permissions.has(PERM.requestChange);

  if (student.status !== "ready") {
    return (
      <div className="space-y-5">
        <PageHeader
          breadcrumb={[
            { label: tl("crumbHome"), href: "/" },
            { label: tl("title"), href: "/students" },
            { label: t("loadingTitle") },
          ]}
          title={t("loadingTitle")}
        />
        <LoadGate state={student} />
      </div>
    );
  }
  const data = student.data;
  const name = data.canonical.full_name?.value ?? t("unnamed");
  const keys = [
    ...index.sorted
      .map((item) => item.key)
      .filter((key) => key in data.canonical || key in data.values),
    ...Object.keys(data.canonical).filter((key) => !index.byKey.has(key)),
  ];

  // The rule of each group is said once, above its rows, not under every field.
  const isIdentity = (key: string) => index.byKey.get(key)?.is_identity === true;
  const groups = [
    {
      id: "identity",
      title: t("identityGroup"),
      note: t("identityGroupNote"),
      keys: keys.filter(isIdentity),
    },
    {
      id: "other",
      title: t("otherGroup"),
      note: t("otherGroupNote"),
      keys: keys.filter((key) => !isIdentity(key)),
    },
  ].filter((group) => group.keys.length > 0);
  const differing = keys.filter((key) =>
    (data.canonical[key]?.conflicts ?? []).some((source) => isValueSource(source)),
  );

  /** Identity fields: a correction request with evidence (invariant 6); others: record a value. */
  function rowAction(key: string): ReactNode {
    const attribute = index.byKey.get(key);
    if (!attribute) return null;
    const label = index.label(key);
    if (attribute.is_identity) {
      if (!canRequest) return null;
      const query = new URLSearchParams({ student_id: data.id, attribute_key: key });
      return (
        <Link
          href={`/change-requests/new?${query.toString()}`}
          className="inline-block min-h-6 text-sm text-primary underline underline-offset-4"
        >
          {te("requestChange")}
          <span className="sr-only">: {label}</span>
        </Link>
      );
    }
    if (!canEdit) return null;
    return (
      <RecordValueDialog
        student={data}
        attributes={index.sorted}
        permissions={permissions}
        initialKey={key}
        triggerVariant="ghost"
        triggerSize="sm"
        triggerLabel={
          <>
            {te("change")}
            <span className="sr-only">: {label}</span>
          </>
        }
      />
    );
  }

  async function verify(value: SourceValue, status: "verified" | "rejected") {
    setVerifying(value.id);
    setVerifyError(undefined);
    setVerified(null);
    try {
      await unwrap(
        api.POST("/api/v1/students/{student_id}/values/{value_id}/verify", {
          params: { path: { student_id: data.id, value_id: value.id } },
          body: { status },
        }),
      );
      setVerified(status);
      await queryClient.invalidateQueries({ queryKey: studentKey(data.id) });
    } catch (failure) {
      setVerifyError(failure);
    } finally {
      setVerifying(null);
    }
  }

  const canReveal = permissions.has(PERM.readSensitive) && data.sensitive_revealable;
  const fullName = data.canonical.full_name;
  const avatarName = fullName && !fullName.masked && fullName.value ? fullName.value : null;

  const valuesCard = (
    <Card
      title={t("valuesTitle")}
      description={t("valuesDescription")}
      actions={
        permissions.has(PERM.updateNonIdentity) && attributes.status === "ready" ? (
          <>
            <RecordValueDialog student={data} attributes={index.sorted} permissions={permissions} />
            <FillDetailsDialog student={data} byKey={index.byKey} label={index.label} />
          </>
        ) : null
      }
    >
      <div className="space-y-3">
        <ProblemAlert error={verifyError} namespace="students.errors" />
        {verified ? (
          <Alert tone="success" live>
            {verified === "verified" ? t("verifiedDone") : t("rejectedDone")}
          </Alert>
        ) : null}
        <DifferencesNotice
          keys={differing}
          label={index.label}
          findingsHref={
            permissions.has(PERM.findingsRead)
              ? `/findings?student_id=${encodeURIComponent(data.id)}`
              : null
          }
        />
        {keys.length === 0 ? (
          <p className="text-sm text-ink-muted">{t("noValues")}</p>
        ) : (
          <TableScroll label={t("valuesTable")}>
            <Table stickyFirstColumn reflow>
              <caption className="sr-only">{t("valuesTable")}</caption>
              <THead>
                <Tr>
                  <Th>{t("colField")}</Th>
                  <Th>{t("colUsed")}</Th>
                  <Th>{t("colSources")}</Th>
                </Tr>
              </THead>
              {groups.map((group) => (
                <TBody key={group.id}>
                  <tr className="border-t border-border bg-surface-muted/60">
                    <th scope="rowgroup" colSpan={3} className="px-4 py-2 text-left">
                      <span className="block text-sm font-semibold text-ink">{group.title}</span>
                      <span className="block text-xs font-normal text-ink-muted">{group.note}</span>
                    </th>
                  </tr>
                  {group.keys.map((key) => (
                    <AttributeRow
                      key={key}
                      student={data}
                      attributeKey={key}
                      attribute={index.byKey.get(key)}
                      label={index.label(key)}
                      permissions={permissions}
                      onVerify={verify}
                      verifying={verifying}
                      action={rowAction(key)}
                    />
                  ))}
                </TBody>
              ))}
            </Table>
          </TableScroll>
        )}
      </div>
    </Card>
  );

  // FO-10 (FR-STU-026): board candidate choices of a board class, above the values table.
  const detailsPanel = (
    <div className="space-y-5">
      <StudentBoardCandidate studentId={data.id} />
      {valuesCard}
    </div>
  );

  const goTo = relatedLinks(data.id, permissions, (key) => t(key as "findingsLink"));
  const meta: { id: string; label: string; value: ReactNode; mono?: boolean }[] = [
    {
      id: "admission",
      label: t("admissionShort"),
      value: <Value>{data.admission_no}</Value>,
      mono: true,
    },
    { id: "class", label: t("metaClass"), value: data.enrollment?.label ?? t("noClass") },
    ...(data.enrollment?.roll_no
      ? [{ id: "roll", label: t("rollNo"), value: data.enrollment.roll_no, mono: true }]
      : []),
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        breadcrumb={[
          { label: tl("crumbHome"), href: "/" },
          { label: tl("title"), href: "/students" },
          { label: name },
        ]}
        title={
          <span className="inline-flex items-center gap-3">
            {avatarName ? <Avatar name={avatarName} size="lg" decorative /> : null}
            <span>{name}</span>
          </span>
        }
        badge={<StudentStatusBadge status={data.status} />}
        sticky
        actions={
          <>
            {canEdit ? <StatusDialog student={data} /> : null}
            {goTo.length > 0 ? (
              <Menu
                label={t("relatedLabel")}
                variant="button"
                align="end"
                trigger={t("goTo")}
                entries={goTo.map((link) => ({
                  kind: "link" as const,
                  id: link.href,
                  label: link.label,
                  href: link.href,
                  icon: link.icon,
                }))}
              />
            ) : null}
          </>
        }
        description={
          <dl className="mt-1 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
            {meta.map((item) => (
              <div key={item.id} className="flex items-baseline gap-1.5">
                <dt className="text-ink-muted">{item.label}</dt>
                <dd className={item.mono ? "font-mono text-ink" : "text-ink"}>{item.value}</dd>
              </div>
            ))}
          </dl>
        }
      />
      <Tabs
        variant="underline"
        label={t("tabsLabel")}
        items={[
          { id: "details", label: t("tabDetails"), panel: detailsPanel },
          {
            id: "by-source",
            label: t("tabBySource"),
            panel: <ValuesBySource studentId={data.id} index={index} canReveal={canReveal} />,
          },
          {
            id: "guardians",
            label: t("tabGuardians"),
            panel: (
              <div className="space-y-6">
                <GuardiansCard student={data} guardians={guardians} permissions={permissions} />
                {/* R2-1C (US-2202, ADR-0043): WhatsApp opt-ins and message language. */}
                {guardians.status === "ready" && guardians.data.length > 0 ? (
                  <GuardianOptinsCard studentId={data.id} guardians={guardians.data} />
                ) : null}
              </div>
            ),
          },
          {
            id: "enrolments",
            label: t("tabEnrolments"),
            panel: <EnrolmentsCard student={data} permissions={permissions} />,
          },
          // FR-FEE-281 (F13): fee accounts with the balance due, linked to each account.
          ...(fees?.visible
            ? [
                {
                  id: "fees",
                  label: t("tabFees"),
                  panel: <StudentFeeAccountsCard accounts={fees.accounts} />,
                },
              ]
            : []),
          {
            id: "history",
            label: t("tabHistory"),
            panel: (
              <ValuesHistory
                studentId={data.id}
                index={index}
                canReveal={canReveal}
                canonical={data.canonical}
              />
            ),
          },
          // R3-1B (US-2604, ADR-0049): the one consent view and recording a family's decision.
          ...(permissions.has("consent.read") || permissions.has("consent.record")
            ? [
                {
                  id: "consents",
                  label: t("tabConsents"),
                  panel: (
                    <Later>
                      <StudentConsentsPanel studentId={data.id} />
                    </Later>
                  ),
                },
              ]
            : []),
          // M5 (US-1707): restricted, for the class teacher and the principal (FR-EW-011).
          ...(permissions.has(PERM.insightsRead) && permissions.has(PERM.readSensitive)
            ? [
                {
                  id: "timeline",
                  label: t("tabTimeline"),
                  panel: (
                    <Later>
                      <StudentInsights studentId={data.id} />
                    </Later>
                  ),
                },
              ]
            : []),
        ]}
      />
    </div>
  );
}

/** GET /students/{id} (404 outside the caller's scope or school), /attributes, guardians. */
export function StudentDetailScreen({ studentId }: { studentId: string }) {
  const api = useBffClient("staff");
  const permissions = useStaffPermissions();
  const student = useApiQuery(studentKey(studentId), async () => {
    const body = await unwrap(
      api.GET("/api/v1/students/{student_id}", { params: { path: { student_id: studentId } } }),
    );
    // Missing maps read as "nothing recorded" rather than crashing the whole page.
    return { ...body, canonical: body.canonical ?? {}, values: body.values ?? {} };
  });
  const attributes = useAttributes();
  const fees = useStudentFeeAccounts(studentId);
  const guardians = useApiQuery([...studentKey(studentId), "guardians"], async () =>
    asList(
      await unwrap(
        api.GET("/api/v1/students/{student_id}/guardians", {
          params: { path: { student_id: studentId } },
        }),
      ),
    ),
  );
  return (
    <StudentDetailView
      student={student}
      attributes={attributes}
      guardians={guardians}
      permissions={permissions}
      fees={fees}
    />
  );
}
