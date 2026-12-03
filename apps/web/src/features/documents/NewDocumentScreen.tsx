"use client";

import { useTranslations } from "next-intl";
import { useRef, useState } from "react";
import { progressClasses } from "@/components/ui/progress-classes";
import { ChoiceCards } from "@/components/form/ChoiceCards";
import { DateField } from "@/components/form/DateField";
import { FileField } from "@/components/form/FileField";
import { PickField } from "@/components/form/PickField";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button, buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { FoldCard } from "@/components/ui/FoldCard";
import { ErrorSummary } from "@/components/ui/ErrorSummary";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { KEYS as TASK_KEYS, TASK_MANAGE, todayIst, useAssignees } from "@/features/circulars/data";
import { useSchoolDays } from "@/features/school-calendar/days";
import { useTeluguEnabled } from "@/i18n/LanguagesProvider";
import { Link, useRouter } from "@/i18n/navigation";
import { newIdempotencyKey, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMeQuery } from "@/lib/bff/staff-me";
import { useDateInput } from "@/lib/date-format";
import { useApiForm } from "@/lib/forms";
import { useMountedRef } from "@/lib/use-mounted";
import { DOCUMENT_KEYS } from "./data";
import { chosenFile, newCircularSchema, newDocumentSchema, storageFailure } from "./forms";
import { isMachineName, titleFromFile } from "./names";
import { aclBody, aclExtra, AclFields, documentFieldMap, summaryErrors } from "./parts";
import {
  acceptFor,
  DOC_LANGUAGES,
  DOCUMENT_PERM,
  GENERAL_DOC_TYPES,
  MAX_ISSUER,
  MAX_TITLE,
  purposeFor,
  SENSITIVITIES,
} from "./types";
import { createUploadKeys, StorageUploadError, uploadDocument } from "./upload";

interface Give {
  owner_membership_id: string;
  due_on: string;
}

/**
 * Upload a document (US-701 AC1..AC2, FR-DOC-001..005): the file goes straight to storage
 * through a presigned form, then SchoolOS registers it with its details and who can see it.
 * It opens once the virus check has passed; the document screen shows the progress.
 */
/** Input ids of the form's fields, in reading order (the error summary links to them). */
const FIELD_IDS = {
  file: "document-file",
  title: "document-title",
  doc_type: "document-type",
  language: "document-language",
  issuer: "document-issuer",
  issued_on: "document-issued-on",
  sensitivity: "document-sensitivity",
  visibility: "document-visibility",
  acl: "document-visibility",
  owner_membership_id: "document-owner",
  due_on: "document-due",
} as const;

/** The path of a circular whose task could not be made: its page says so and offers it again. */
export const TASK_FAILED = "task=failed";

/**
 * `circular`: opened from Circulars (FR-FIT-128). The type is set, a title comes from the file's
 * name when it says something, what hardly ever changes is folded, and the person who will act on
 * it and the last day are asked in the same form.
 */
export function NewDocumentScreen({ circular = false }: { circular?: boolean }) {
  const tg = useTranslations("documents.give");
  const t = useTranslations("documents.new");
  const td = useTranslations("documents");
  const ttype = useTranslations("documents.docType");
  const tsens = useTranslations("documents.sensitivity");
  const tlang = useTranslations("documents.language");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const listHref = circular ? "/circulars" : "/documents";
  const title = circular ? tg("title") : t("title");
  const crumbs = [
    { label: tn("home"), href: "/" },
    { label: circular ? tg("list") : td("title"), href: listHref },
    { label: title },
  ];
  const me = useStaffMeQuery();
  const can = useStaffCan();
  const api = useBffClient("staff");
  const router = useRouter();
  const keys = useRef(createUploadKeys(newIdempotencyKey));
  const mounted = useMountedRef();
  const telugu = useTeluguEnabled();
  // Each failed submit moves focus to the error summary again.
  const [attempt, setAttempt] = useState(0);
  // Share of the file sent to storage (null before the file starts to go).
  const [progress, setProgress] = useState<number | null>(null);

  const giving = circular && can(TASK_MANAGE);
  const assignees = useAssignees(giving);
  const schoolDays = useSchoolDays();
  const dates = useDateInput();
  const titleInput = useRef<HTMLInputElement>(null);
  const proposed = useRef("");
  const [machineName, setMachineName] = useState(false);
  const taskKey = useRef(newIdempotencyKey());

  function propose(files: readonly File[]) {
    const input = titleInput.current;
    // Only into an empty box, or over what this proposed before: never over what was typed.
    if (!input || (input.value.trim() !== "" && input.value !== proposed.current)) return;
    proposed.current = files[0] ? titleFromFile(files[0].name, MAX_TITLE) : "";
    input.value = proposed.current;
  }

  const form = useApiForm({
    schema: circular ? newCircularSchema : newDocumentSchema,
    extra: (element) => ({
      ...chosenFile(element),
      ...aclExtra(element),
      // ADR-0036: the language is not asked for while Telugu is switched off (unknown).
      ...(telugu ? {} : { language: "" }),
    }),
    fieldMap: documentFieldMap,
    onInvalid: () => setAttempt((count) => count + 1),
    invalidate: [DOCUMENT_KEYS.all, TASK_KEYS.circulars, TASK_KEYS.tasks],
    submit: async (data, key) => {
      const purpose = purposeFor(data.doc_type);
      setProgress(null);
      try {
        const document = await uploadDocument(
          api,
          data.file,
          purpose,
          {
            title: data.title,
            doc_type: data.doc_type,
            sensitivity: data.sensitivity,
            language: data.language,
            issuer: data.issuer,
            issued_on: data.issued_on,
            acl: aclBody(data),
          },
          keys.current.for(key),
          setProgress,
        );
        const give = "give" in data ? (data.give as Give | null) : null;
        if (!give) return { document, taskFailed: false };
        // The circular is safe whatever happens now; its page offers the task again.
        const taskFailed = await unwrap(
          api.POST("/api/v1/tasks", {
            headers: { "Idempotency-Key": taskKey.current },
            body: { ...give, title: data.title, document_id: document.id },
          }),
        ).then(
          () => false,
          () => true,
        );
        return { document, taskFailed };
      } catch (failure) {
        if (failure instanceof StorageUploadError) keys.current.storageFailed();
        throw storageFailure(failure);
      }
    },
    onSuccess: ({ document, taskFailed }) => {
      // A long upload ends after the person opened another page: never pull them back.
      if (!mounted.current) return;
      const page = circular ? `/circulars/${document.id}` : `/documents/${document.id}`;
      router.push(taskFailed ? `${page}?${TASK_FAILED}` : page);
    },
  });

  if (me.isPending) return <LoadingState label={tc("loading")} />;
  if (!can(DOCUMENT_PERM.upload)) {
    return (
      <div className="space-y-5">
        <PageHeader title={title} breadcrumb={crumbs} />
        <Alert tone="warning" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
        <Link href="/documents" className="text-primary underline">
          {t("back")}
        </Link>
      </div>
    );
  }

  const errors = form.errors;
  const staff = assignees.status === "ready" ? assignees.data : [];
  const paper = (
    <>
      <TextField
        id={FIELD_IDS.issuer}
        name="issuer"
        label={t("issuer")}
        hint={t("issuerHint")}
        maxLength={MAX_ISSUER}
        autoComplete="off"
        error={errors.issuer}
      />
      <DateField
        id={FIELD_IDS.issued_on}
        name="issued_on"
        label={t("issuedOn")}
        hint={t("issuedOnHint")}
        error={errors.issued_on}
      />
    </>
  );
  const sensitivity = (
    <ChoiceCards
      id={FIELD_IDS.sensitivity}
      name="sensitivity"
      legend={t("sensitivity")}
      hint={t("sensitivityHint")}
      error={errors.sensitivity}
      defaultValue="C1"
      options={SENSITIVITIES.map((value) => ({
        value,
        label: tsens(`${value}.short`),
        description: tsens(`${value}.hint`),
      }))}
      className={circular ? undefined : "mt-6"}
    />
  );
  return (
    <div className="space-y-5">
      <PageHeader
        title={title}
        description={circular ? tg("description") : t("description")}
        breadcrumb={crumbs}
      />
      <form noValidate onSubmit={form.onSubmit} className="space-y-5">
        <ErrorSummary errors={summaryErrors(errors, FIELD_IDS)} attempt={attempt} />
        <Card title={t("fileTitle")}>
          <FileField
            id={FIELD_IDS.file}
            name="file"
            label={t("file")}
            hint={t("fileHint")}
            error={errors.file}
            title={t("dropTitle")}
            accept={acceptFor("other")}
            onFiles={propose}
          />
        </Card>
        <Card title={circular ? tg("aboutTitle") : t("detailsTitle")}>
          <div className="grid gap-4 md:grid-cols-2">
            <TextField
              id={FIELD_IDS.title}
              name="title"
              label={t("titleField")}
              hint={machineName ? tg("machineName") : circular ? tg("titleHint") : t("titleHint")}
              ref={titleInput}
              onBlur={(event) => setMachineName(isMachineName(event.currentTarget.value))}
              maxLength={MAX_TITLE}
              autoComplete="off"
              required
              error={errors.title}
              className="md:col-span-2"
            />
            {circular ? (
              <input type="hidden" name="doc_type" value="circular" />
            ) : (
              <SelectField
                id={FIELD_IDS.doc_type}
                name="doc_type"
                label={t("docType")}
                placeholder={tc("chooseOne")}
                options={GENERAL_DOC_TYPES.map((value) => ({ value, label: ttype(value) }))}
                required
                error={errors.doc_type}
              />
            )}
            {telugu ? (
              <SelectField
                id={FIELD_IDS.language}
                name="language"
                label={t("language")}
                hint={t("languageHint")}
                placeholder={t("languageUnknown")}
                options={DOC_LANGUAGES.map((value) => ({ value, label: tlang(value) }))}
                error={errors.language}
              />
            ) : null}
            {circular ? null : paper}
          </div>
          {circular ? null : sensitivity}
        </Card>
        {giving ? (
          <Card title={tg("giveTitle")} description={tg("giveBody")}>
            <div className="grid gap-4 md:grid-cols-2">
              <PickField
                id={FIELD_IDS.owner_membership_id}
                name="owner_membership_id"
                label={tg("owner")}
                empty={tg("nobody")}
                error={errors.owner_membership_id}
                options={staff.map((a) => ({ value: a.membership_id, label: a.display_name }))}
              />
              <DateField
                id={FIELD_IDS.due_on}
                name="due_on"
                label={tg("due")}
                hint={tg("dueHint", dates.hint(todayIst()))}
                error={errors.due_on}
                {...schoolDays}
              />
            </div>
          </Card>
        ) : null}
        {circular ? (
          <FoldCard title={tg("foldTitle")} description={tg("foldBody")}>
            <div className="space-y-6">
              <div className="grid gap-4 md:grid-cols-2">{paper}</div>
              {sensitivity}
              <AclFields errors={errors} firstId={FIELD_IDS.visibility} />
            </div>
          </FoldCard>
        ) : (
          <Card title={t("aclTitle")}>
            <AclFields errors={errors} firstId={FIELD_IDS.visibility} />
          </Card>
        )}
        <ApiErrorAlert error={form.error} namespace="documents" />
        <div role="status" aria-live="polite" className="space-y-1">
          {form.pending && progress !== null ? (
            <>
              <p className="num text-sm">
                {t("uploadProgress", {
                  percent: new Intl.NumberFormat("en-IN", {
                    style: "percent",
                    maximumFractionDigits: 0,
                  }).format(Math.floor(progress * 100) / 100),
                })}
              </p>
              <progress
                max={1}
                value={progress}
                aria-label={t("uploading")}
                className={progressClasses}
              />
            </>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-3">
          <p className="mr-auto max-w-prose text-sm text-ink-muted">{t("scanNote")}</p>
          <Link href={listHref} className={buttonClasses("ghost", "md")}>
            {tc("cancel")}
          </Link>
          <Button type="submit" disabled={form.pending} aria-disabled={form.pending || undefined}>
            {form.pending ? t("uploading") : circular ? tg("submit") : td("upload")}
          </Button>
        </div>
      </form>
    </div>
  );
}
