"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import type * as z from "@/lib/zod";
import { Alert } from "@/components/ui/Alert";
import { DateField } from "@/components/form/DateField";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary } from "@/components/ui/ErrorSummary";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField } from "@/components/ui/Select";
import { Steps } from "@/components/ui/Steps";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Value } from "@/components/ui/Value";
import { SourceChip } from "@/features/findings/parts";
import { useTypedFormWarning } from "@/features/sheets/unsaved";
import { Link, useRouter } from "@/i18n/navigation";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useApiForm, type Zod } from "@/lib/forms";
import { cn } from "@/lib/cn";
import { formatDate, formatInr } from "@/lib/format";
import type { Locale } from "@/i18n/routing";
import { fillControl, suggestionsOf, TcSuggestionHint } from "@/features/year-end/TcSuggestion";
import { localLabel, useCertificateTypes, useInputLabel } from "./parts";
import {
  CERT_KEYS,
  CERTIFICATE_TYPES,
  certificateWrites,
  type Blocker,
  type CertificateInput,
  type CertificatePreview,
  type CertificateType,
  type CertificateTypeInfo,
  type PrintedField,
  type StudyYear,
} from "./types";

/** The type's inputs as a zod schema (quick feedback only; the API checks every value). */
export function buildInputSchema(z: Zod, info: Pick<CertificateTypeInfo, "inputs">) {
  const shape: Record<string, z.ZodType<string | undefined>> = {};
  for (const input of info.inputs) {
    let field = z.string().trim();
    if (input.kind === "date") {
      field = field.regex(/^(\d{4}-\d{2}-\d{2})?$/, { error: "invalidDate" });
    }
    if (input.kind === "number") {
      field = field.regex(/^\d{0,6}$/, { error: "invalidNumber" });
    }
    if (input.max_length) field = field.max(input.max_length, { error: "tooLong" });
    if (input.kind === "choice") {
      const values = input.choices.map((choice) => choice.value);
      field = field.refine((value) => value === "" || values.includes(value), {
        error: "chooseOption",
      });
    }
    shape[input.key] = input.required ? field.min(1, { error: "required" }) : field.optional();
  }
  return z
    .object(shape)
    .transform((values) =>
      Object.fromEntries(
        Object.entries(values).filter(
          (entry): entry is [string, string] => typeof entry[1] === "string" && entry[1] !== "",
        ),
      ),
    );
}

function BlockerItem({
  blocker,
  studentId,
  fieldLabel,
}: {
  blocker: Blocker;
  studentId: string;
  fieldLabel: string;
}) {
  const t = useTranslations("certificates.issue.blockers");
  const values = { rule: blocker.rule_id ?? "—", field: fieldLabel };
  const correction = `/change-requests/new?student_id=${studentId}${
    blocker.attribute_key ? `&attribute_key=${blocker.attribute_key}` : ""
  }`;
  if (blocker.code === "dq_blocker") {
    return (
      <li>
        {t("dq_blocker", values)}{" "}
        {blocker.finding_id ? (
          <Link href={`/findings/${blocker.finding_id}`} className="text-primary underline">
            {t("openFinding")}
          </Link>
        ) : null}{" "}
        {blocker.attribute_key ? (
          <Link href={correction} className="text-primary underline">
            {t("requestCorrection")}
          </Link>
        ) : null}
      </li>
    );
  }
  if (blocker.code === "missing_value") {
    return (
      <li>
        {t("missing_value", values)}{" "}
        <Link href={correction} className="text-primary underline">
          {t("requestCorrection")}
        </Link>
      </li>
    );
  }
  if (blocker.code === "no_current_year") {
    return (
      <li>
        {t("no_current_year")}{" "}
        <Link href="/settings/structure" className="text-primary underline">
          {t("openStructure")}
        </Link>
      </li>
    );
  }
  if (blocker.code === "transfer_certificate_exists") {
    return (
      <li>
        {t("transfer_certificate_exists")}{" "}
        <Link href={`/certificates?student_id=${studentId}`} className="text-primary underline">
          {t("openCertificates")}
        </Link>
      </li>
    );
  }
  return <li>{t(blocker.code)}</li>;
}

/**
 * FR-CERT-025 (US-2005; D16; FR-FEE-030): the student's outstanding fees as a note for staff
 * who hold `finance.read` (the API sends it only to them, only for a TC, only while fees are
 * on). Information only: it is never printed and never stops issue or approval.
 */
function FeeNote({ note }: { note: NonNullable<CertificatePreview["fee_note"]> }) {
  const t = useTranslations("certificates.issue.feeNote");
  const locale = useLocale() as Locale;
  const overdue = Number(note.overdue) > 0;
  return (
    <Alert tone="info" title={t("title")}>
      <p>
        {overdue
          ? t("bodyOverdue", {
              balance: formatInr(note.balance, locale) ?? "",
              overdue: formatInr(note.overdue, locale) ?? "",
              since: formatDate(note.oldest_due_on) ?? "",
            })
          : t("body", { balance: formatInr(note.balance, locale) ?? "" })}
      </p>
      <p className="mt-1">{t("notPrinted")}</p>
      <p className="mt-1">
        <Link
          href={`/fees/accounts/${note.account_id}`}
          className="font-semibold underline underline-offset-4"
        >
          {t("open")}
        </Link>
      </p>
    </Alert>
  );
}

function Preview({
  preview,
  studentId,
  onRecheck,
  rechecking,
}: {
  preview: CertificatePreview;
  studentId: string;
  onRecheck: () => void;
  rechecking: boolean;
}) {
  const t = useTranslations("certificates.issue");
  const locale = useLocale();
  const labelOf = (key: string) => {
    const field = preview.fields.find((item) => item.key === key);
    return field ? localLabel(field, locale) : key;
  };
  return (
    <Card
      title={t("previewTitle")}
      description={t("previewBody")}
      actions={
        <Button variant="secondary" size="sm" onClick={onRecheck} disabled={rechecking}>
          {rechecking ? t("working") : t("recheck")}
        </Button>
      }
    >
      <div className="space-y-4">
        {preview.blockers.length > 0 ? (
          <Alert tone="danger" title={t("blockedTitle")}>
            <p>{t("blockedBody")}</p>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              {preview.blockers.map((blocker, i) => (
                <BlockerItem
                  key={`${blocker.code}-${blocker.finding_id ?? blocker.attribute_key ?? i}`}
                  blocker={blocker}
                  studentId={studentId}
                  fieldLabel={blocker.attribute_key ? labelOf(blocker.attribute_key) : "—"}
                />
              ))}
            </ul>
          </Alert>
        ) : null}
        {preview.warnings.length > 0 ? (
          <Alert tone="warning" title={t("provisionalTitle")}>
            {t("provisionalBody", {
              fields: preview.warnings.map((warning) => labelOf(warning.attribute_key)).join(", "),
            })}
          </Alert>
        ) : null}
        {preview.fee_note ? <FeeNote note={preview.fee_note} /> : null}
        <dl className="flex flex-wrap gap-2 text-sm">
          <div className="flex gap-1">
            <dt className="text-ink-muted">{t("classLabel")}</dt>
            <dd className="font-semibold">
              <Value>{preview.class_label}</Value>
            </dd>
          </div>
          <div className="flex gap-1">
            <dt className="text-ink-muted">{t("yearLabel")}</dt>
            <dd className="font-semibold">
              <Value>{preview.academic_year_label}</Value>
            </dd>
          </div>
        </dl>
        <TableScroll label={t("previewTitle")}>
          <Table density="compact">
            <THead>
              <Tr>
                <Th>{t("colField")}</Th>
                <Th>{t("colValue")}</Th>
                <Th>{t("colSource")}</Th>
              </Tr>
            </THead>
            <TBody>
              {preview.fields.map((field) => (
                <Tr key={field.key}>
                  <Td className="font-semibold">{localLabel(field, locale)}</Td>
                  {/* Room for a long name on a phone: the table scrolls sideways instead of
                      writing it a few letters a line (FR-QA5-242). */}
                  <Td className="min-w-40">
                    <span className="break-anywhere">
                      <PreviewValue field={field} />
                    </span>
                  </Td>
                  <Td>
                    <span className="flex flex-wrap items-center gap-1">
                      {field.source ? <SourceChip source={field.source} /> : null}
                      {field.fill && field.fill !== "record" ? (
                        <Pill variant="tag" wrap>
                          {t(`fill.${field.fill as "input"}`)}
                        </Pill>
                      ) : null}
                      {field.verified ? (
                        <Pill variant="positive">{t("verified")}</Pill>
                      ) : field.provisional ? (
                        <Pill variant="review">{t("provisional")}</Pill>
                      ) : null}
                    </span>
                  </Td>
                </Tr>
              ))}
            </TBody>
          </Table>
        </TableScroll>
      </div>
    </Card>
  );
}

/** A preview value by where it comes from (R2 formats, FR-CERT-015..018). */
function PreviewValue({ field }: { field: PrintedField }) {
  const t = useTranslations("certificates.issue");
  if (field.fill === "input") return <span className="text-ink-muted">{t("typedBelow")}</span>;
  if (field.masked) return <span className="text-ink-muted">{t("hidden")}</span>;
  if (field.fill === "identifier" && !field.value) {
    return <span className="text-ink-muted">{t("notPrinted")}</span>;
  }
  if (field.fill === "restricted" && !field.value) {
    return <span className="text-ink-muted">{t("blankByHand")}</span>;
  }
  return <Value>{field.value}</Value>;
}

/** The input's id, so the error summary can link to it. */
const inputId = (key: string) => `certificate-input-${key}`;

function InputField({
  input,
  error,
  needed = false,
  onChoice,
}: {
  input: CertificateInput;
  error: string | undefined;
  /** An optional text that the choice beside it needs ("Other": the words that are printed). */
  needed?: boolean;
  onChoice?: (value: string) => void;
}) {
  const t = useTranslations("certificates");
  const locale = useLocale();
  const label = useInputLabel()(input);
  const hint = needed ? t("issue.noteNeeded") : input.required ? undefined : t("issue.optional");
  const id = inputId(input.key);
  if (input.kind === "choice") {
    return (
      <SelectField
        id={id}
        name={input.key}
        label={label}
        hint={hint}
        error={error}
        placeholder={t("issue.choose")}
        onChange={(event) => onChoice?.(event.target.value)}
        options={input.choices.map((choice) => ({
          value: choice.value,
          label: localLabel(choice, locale),
        }))}
      />
    );
  }
  if (input.kind === "date") {
    return <DateField id={id} name={input.key} label={label} hint={hint} error={error} />;
  }
  if (input.kind === "number") {
    return (
      <TextField
        id={id}
        name={input.key}
        label={label}
        hint={hint}
        error={error}
        inputMode="numeric"
        maxLength={6}
        autoComplete="off"
      />
    );
  }
  return (
    <TextField
      id={id}
      name={input.key}
      label={label}
      hint={hint}
      error={error}
      maxLength={input.max_length ?? undefined}
      autoComplete="off"
    />
  );
}

const textInput = (key: string, label: string): CertificateInput => ({
  key,
  label_en: label,
  label_te: "",
  kind: "text",
  required: false,
  max_length: 40,
  max_value: null,
  choices: [],
});

/**
 * Class by class (FR-FIT-022): the years SchoolOS knows, and the earlier ones to type from the
 * admission register. Counting back one class a year is offered once, for all of them, and the
 * person checks it: a child may have been kept back.
 */
function StudyYears({
  years,
  errors,
}: {
  years: readonly StudyYear[];
  errors: Partial<Record<string, string>>;
}) {
  const t = useTranslations("certificates.issue.study");
  const open = years.filter((year) => year.input_name);
  const guesses = open.filter((year) => year.suggested);
  return (
    <fieldset className="space-y-3">
      <legend className="font-semibold">{t("title")}</legend>
      <p className="text-sm text-ink-muted">{open.length > 0 ? t("askEarlier") : t("known")}</p>
      {guesses.length > 0 ? (
        <Button
          variant="secondary"
          size="sm"
          onClick={() => {
            for (const year of guesses) {
              fillControl(inputId(year.input_name ?? ""), year.suggested ?? "", false);
            }
          }}
        >
          {t("countBack", { years: guesses.length })}
        </Button>
      ) : null}
      <ol className="divide-y divide-border">
        {years.map((year) => (
          <li key={year.academic_year_label} className="py-2">
            {year.input_name ? (
              <TextField
                id={inputId(year.input_name)}
                name={year.input_name}
                label={t("classIn", { year: year.academic_year_label })}
                placeholder={t("placeholder")}
                error={errors[year.input_name]}
                maxLength={40}
                autoComplete="off"
              />
            ) : (
              <span className="flex flex-wrap justify-between gap-2">
                <span className="text-ink-muted">
                  {t("classIn", { year: year.academic_year_label })}
                </span>
                <Value>{year.class_label}</Value>
              </span>
            )}
          </li>
        ))}
      </ol>
    </fieldset>
  );
}

function IssueForm({
  studentId,
  info,
  preview,
}: {
  studentId: string;
  info: CertificateTypeInfo;
  preview: CertificatePreview | null;
}) {
  const t = useTranslations("certificates.issue");
  const tf = useTranslations("certificates.format");
  const router = useRouter();
  const api = useBffClient("staff");
  const inputLabel = useInputLabel();
  const locale = useLocale();
  // FT-08 (FR-YRE-014..016): "From SchoolOS" values, used only when the person clicks "Use".
  const suggestions = suggestionsOf(preview);
  const studyYears = preview?.study_years ?? [];
  // Asked only when the record cannot say it (FR-FIT-022): the class of admission on a TC.
  const inputs = preview?.ask_admission_class
    ? [...info.inputs, textInput("admission_class", "")]
    : info.inputs;
  const [choices, setChoices] = useState<Readonly<Record<string, string>>>({});
  const chosen = inputs.flatMap((input) =>
    input.choices.filter((choice) => choice.value === choices[input.key]),
  );
  const noteNeeded = chosen.some((choice) => choice.note_required);
  const officeNote = chosen.find((choice) => choice.office_note)?.office_note;
  // Each failed submit moves focus to the error summary again.
  const [attempt, setAttempt] = useState(0);
  const tr = useTranslations("entryRecovery");
  // FR-DDA-513: a transfer certificate's details are typed from the admission register.
  const typed = useTypedFormWarning(tr("leaveWarning"));
  const form = useApiForm({
    schema: (z) =>
      buildInputSchema(z, {
        inputs: [
          ...inputs,
          ...studyYears.flatMap((year) =>
            year.input_name ? [textInput(year.input_name, "")] : [],
          ),
        ],
      }),
    fieldMap: (serverField) => serverField.replace(/^inputs\./, ""),
    onInvalid: () => setAttempt((count) => count + 1),
    // A TC issued without an approval step ends the enrolments at once (FR-CERT-006).
    invalidate: certificateWrites(info.ends_enrolment && !info.requires_approval),
    submit: (inputs, key) =>
      unwrap(
        api.POST("/api/v1/students/{student_id}/certificates", {
          params: { path: { student_id: studentId } },
          headers: { "Idempotency-Key": key },
          body: { certificate_type: info.key, inputs },
        }),
      ),
    onSuccess: (created) => {
      typed.sent();
      router.push(`/certificates/${created.id}`);
    },
  });
  const blocked = preview !== null && !preview.can_issue;
  // Every input with a problem, in form order: "Date of leaving: Enter a date."
  const summary = inputs.flatMap((input) => {
    const message = form.errors[input.key];
    return message
      ? [{ fieldId: inputId(input.key), message: `${inputLabel(input)}: ${message}` }]
      : [];
  });
  const usable = suggestions.filter((item) => inputs.some((input) => input.key === item.key));
  return (
    <form noValidate onSubmit={form.onSubmit} onChange={typed.onChange}>
      <Card
        title={t("inputsTitle")}
        description={info.requires_approval ? t("inputsBodyApproval") : t("inputsBody")}
      >
        <div className="space-y-4">
          <ErrorSummary errors={summary} attempt={attempt} />
          {info.format_key && info.format_key !== "generic-v1" ? (
            <Alert
              tone={info.format_verified === false ? "warning" : "info"}
              title={t("formatTitle", {
                format: tf(`names.${info.format_key as "ap-tc-2027" | "cbse-tc-2027"}`),
              })}
            >
              {info.format_verified === false ? t("formatUnverified") : null}
            </Alert>
          ) : null}
          {usable.length > 1 ? (
            <div className="flex flex-wrap items-center gap-3">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  for (const item of usable) fillControl(inputId(item.key), item.value, false);
                }}
              >
                {t("useAll", { count: usable.length })}
              </Button>
              <span className="text-sm text-ink-muted">{t("useAllHint")}</span>
            </div>
          ) : null}
          {info.inputs.length === 0 ? (
            <p className="text-sm text-ink-muted">{t("noInputs")}</p>
          ) : null}
          <div className="grid gap-4 md:grid-cols-2">
            {inputs.map((input) => {
              const suggestion = suggestions.find((item) => item.key === input.key);
              const choice = input.choices.find((item) => item.value === suggestion?.value);
              return (
                <div key={input.key} className="space-y-1">
                  <InputField
                    input={input}
                    error={form.errors[input.key]}
                    needed={noteNeeded && input.key === "purpose_note"}
                    onChoice={(value) => setChoices((now) => ({ ...now, [input.key]: value }))}
                  />
                  <TcSuggestionHint
                    suggestion={suggestion}
                    controlId={inputId(input.key)}
                    fieldLabel={inputLabel(input)}
                    valueLabel={
                      choice
                        ? localLabel(choice, locale)
                        : input.kind === "date"
                          ? (formatDate(suggestion?.value) ?? "")
                          : (suggestion?.value ?? "")
                    }
                  />
                </div>
              );
            })}
          </div>
          {officeNote ? (
            <Alert tone="info" title={t("officeNoteTitle")} live>
              <p>{officeNote.text}</p>
              {officeNote.verified ? null : <p className="mt-1">{t("officeNoteUnverified")}</p>}
            </Alert>
          ) : null}
          {studyYears.length > 0 ? <StudyYears years={studyYears} errors={form.errors} /> : null}
          {info.ends_enrolment ? (
            <Alert tone="warning" title={t("endsEnrolmentTitle")}>
              {t("endsEnrolmentBody")}
            </Alert>
          ) : null}
          <ApiErrorAlert error={form.error} namespace="certificates" />
          <div className="flex flex-wrap gap-3">
            <Button type="submit" disabled={form.pending || blocked || preview === null}>
              {form.pending
                ? t("working")
                : info.requires_approval
                  ? t("submitForApproval")
                  : t("submitIssue")}
            </Button>
            <ButtonLink href={`/students/${studentId}`} variant="ghost">
              {t("back")}
            </ButtonLink>
          </div>
          {blocked ? <p className="text-sm text-ink-muted">{t("blockedHint")}</p> : null}
        </div>
      </Card>
    </form>
  );
}

/**
 * Issue a certificate from the student's page (US-1101, US-1102): choose the type, check what
 * it will print and where each value comes from, see anything that blocks it (with a link to
 * the finding or to a correction request), fill the type's details and issue it (or send a
 * transfer certificate to the principal). Nothing is corrected here (invariant 6).
 */
export function IssueCertificateScreen({
  studentId,
  initialType,
}: {
  studentId: string;
  initialType: CertificateType | null;
}) {
  const t = useTranslations("certificates");
  const ti = useTranslations("certificates.issue");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const locale = useLocale();
  const api = useBffClient("staff");
  const [type, setType] = useState<CertificateType>(initialType ?? "bonafide");
  const types = useCertificateTypes();
  const student = useApiQuery(["staff", "students", studentId], () =>
    unwrap(
      api.GET("/api/v1/students/{student_id}", { params: { path: { student_id: studentId } } }),
    ),
  );
  const preview = useQuery({
    queryKey: CERT_KEYS.preview(studentId, type),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/students/{student_id}/certificates/preview", {
          params: { path: { student_id: studentId }, query: { certificate_type: type } },
        }),
      ),
    retry: false,
  });
  const name =
    student.status === "ready" ? (student.data.canonical?.full_name?.value ?? null) : null;
  const info = types.status === "ready" ? types.data.find((item) => item.key === type) : undefined;
  // Where the person is on this one page: choose the type, check what it will print (blocked
  // until the problems are fixed), then fill the details and issue it.
  const step = !preview.data ? 0 : preview.data.can_issue ? 2 : 1;

  return (
    <div className="space-y-5">
      <PageHeader
        breadcrumb={[
          { label: t("studentsCrumb"), href: "/students" },
          { label: name ?? t("studentCrumb"), href: `/students/${studentId}` },
          { label: ti("title") },
        ]}
        title={ti("title")}
        description={name ?? undefined}
      />
      <Steps
        label={ti("steps.label")}
        current={step}
        steps={[
          { id: "type", label: ti("steps.type") },
          { id: "check", label: ti("steps.check") },
          { id: "details", label: ti("steps.details") },
        ]}
      />
      {student.status === "error" ? (
        <Alert tone="danger" title={tc("loadErrorTitle")}>
          {student.reason ? te(`load.${student.reason}`) : tc("loadErrorBody")}
        </Alert>
      ) : null}
      {/* No card around one row of buttons: the details and the button stay on the first screen. */}
      <div className="space-y-2">
        <SegmentedControl
          legend={ti("typeTitle")}
          legendVisible
          value={type}
          onValueChange={(value) => {
            const next = CERTIFICATE_TYPES.find((item) => item === value);
            if (next) setType(next);
          }}
          options={CERTIFICATE_TYPES.map((item) => ({
            value: item,
            label: info && info.key === item ? localLabel(info, locale) : t(`types.${item}`),
          }))}
        />
        <p className="text-sm text-ink-muted">{ti("typeBody")}</p>
      </div>
      {preview.isPending ? <LoadingState label={tc("loading")} /> : null}
      {preview.isError ? <ApiErrorAlert error={preview.error} namespace="certificates" /> : null}
      {/* The short certificates fit one screen: what it prints beside the details and the button. */}
      <div
        className={cn(
          "grid items-start gap-5",
          type === "transfer" ? undefined : "xl:grid-cols-[3fr_2fr]",
        )}
      >
        {preview.data ? (
          <div className="min-w-0">
            <Preview
              preview={preview.data}
              studentId={studentId}
              onRecheck={() => void preview.refetch()}
              rechecking={preview.isFetching}
            />
          </div>
        ) : null}
        {info && (preview.data || preview.isError) ? (
          <div className="min-w-0">
            <IssueForm
              key={type}
              studentId={studentId}
              info={info}
              preview={preview.data ?? null}
            />
          </div>
        ) : types.status === "loading" ? (
          <LoadingState label={tc("loading")} />
        ) : null}
      </div>
    </div>
  );
}
