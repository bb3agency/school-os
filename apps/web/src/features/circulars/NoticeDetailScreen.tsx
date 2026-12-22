"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useEffect, useId, useState, type FormEvent } from "react";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Icon } from "@/components/ui/Icon";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import { Skeleton } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SendNoticePanel } from "@/features/messaging/SendNoticePanel";
import { useTeluguEnabled } from "@/i18n/LanguagesProvider";
import { Link } from "@/i18n/navigation";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDateTime } from "@/lib/format";
import { zodErrorKeys } from "@/lib/forms";
import { translateOr } from "@/lib/i18n-dynamic";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import {
  KEYS,
  NOTICE_APPROVE,
  NOTICE_SLOW_MS,
  ifMatch,
  isNoticeDrafting,
  looksPersonal,
  noticeComplete,
  noticeText,
  startDownload,
  useNotice,
  type Notice,
} from "./data";
import { noticeEnglishSchema, noticeSchema } from "./schemas";
import { AiDraftPanel } from "./AiDraftPanel";
import { USUAL_NOTICES, USUAL_TEXTS, blanksLeft, type UsualNotice } from "./usual-notices";
import { AiNote, LoadGate, NoticeStatusPill } from "./parts";

type Field = "title_en" | "body_en" | "title_te" | "body_te";
const FIELDS: readonly Field[] = ["title_en", "body_en", "title_te", "body_te"];
/** ADR-0036: while Telugu is switched off a notice is edited, checked and sent in English. */
const ENGLISH_FIELDS: readonly Field[] = ["title_en", "body_en"];

function Editor({ notice, onSaved }: { notice: Notice; onSaved: () => Promise<void> }) {
  const t = useTranslations("notices.editor");
  const tv = useTranslations("validation");
  const can = useStaffCan();
  const api = useBffClient("staff");
  const telugu = useTeluguEnabled();
  const fields = telugu ? FIELDS : ENGLISH_FIELDS;
  const [values, setValues] = useState<Record<Field, string>>({
    title_en: notice.title_en,
    body_en: notice.body_en,
    title_te: notice.title_te,
    body_te: notice.body_te,
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(undefined);
  const [pending, setPending] = useState(false);
  // The last version the server has (it moves on when approving saves the edit first).
  const [base, setBase] = useState<Notice>(notice);
  const formId = useId();
  const changed = fields.some((f) => values[f] !== base[f]);
  const personal = fields.filter((f) => looksPersonal(values[f]));
  // FR-DDA-194: a notice reworded and not saved is not lost to Back, a reload or the menu.
  const tr = useTranslations("entryRecovery");
  useUnsavedChangesWarning(changed, tr("leaveWarning"));

  /** PATCH the draft when it changed (explicit save; drafts are never saved by themselves). */
  async function patch(body: Partial<Record<Field, string>>): Promise<Notice> {
    const saved = await unwrap(
      api.PATCH("/api/v1/notices/{notice_id}", {
        params: { path: { notice_id: notice.id } },
        headers: { "If-Match": ifMatch(base.version) },
        body,
      }),
    );
    setBase(saved);
    return saved;
  }

  function parse() {
    const parsed = (telugu ? noticeSchema : noticeEnglishSchema).safeParse(values);
    if (!parsed.success) {
      setErrors(zodErrorKeys(parsed.error));
      return null;
    }
    setErrors({});
    return parsed.data;
  }

  async function save(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    const body = parse();
    if (!body) return;
    setError(undefined);
    if (!changed) return;
    setPending(true);
    try {
      await patch(body);
      await onSaved();
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  /**
   * Approve (confirmed in a dialog): an edit not saved yet is saved first, then the notice is
   * approved with the version that save returned. Errors stay in the dialog.
   */
  async function approve(): Promise<Notice> {
    const body = parse();
    if (!body) throw new Error("invalid notice");
    setError(undefined);
    const current = changed ? await patch(body) : base;
    return unwrap(
      api.POST("/api/v1/notices/{notice_id}/approve", {
        params: { path: { notice_id: notice.id } },
        headers: { "If-Match": ifMatch(current.version) },
        body: {},
      }),
    );
  }

  const fieldError = (name: Field) =>
    personal.includes(name)
      ? t("personal")
      : errors[name]
        ? translateOr(tv, errors[name] ?? "invalid", "invalid")
        : undefined;
  const set = (name: Field) => (event: { target: { value: string } }) =>
    setValues({ ...values, [name]: event.target.value });
  const complete = noticeComplete(values, { telugu });
  // FR-FIT-088: a blank of a ready text, or one the AI left, never goes out to the parents.
  const blanks = blanksLeft(...fields.map((f) => values[f]));
  const untouched = fields.every((f) => values[f].trim() === "");

  return (
    <div className="space-y-4">
      {/* D89: the AI only fills these fields; the person still saves and approves. */}
      <AiDraftPanel
        notice={base}
        onUse={(draft) =>
          setValues((current) => ({
            ...current,
            ...(draft.title !== undefined ? { title_en: draft.title } : {}),
            ...(draft.body !== undefined ? { body_en: draft.body } : {}),
          }))
        }
      />
      <form id={formId} onSubmit={(event) => void save(event)} noValidate className="space-y-4">
        {untouched ? (
          <SelectField
            className="max-w-md"
            label={t("usual.label")}
            hint={t("usual.hint")}
            placeholder={t("usual.placeholder")}
            value=""
            onChange={(event) => {
              const text = USUAL_TEXTS[event.target.value as UsualNotice];
              setValues((current) => ({ ...current, title_en: text.title, body_en: text.body }));
            }}
            options={USUAL_NOTICES.map((key) => ({ value: key, label: t(`usual.items.${key}`) }))}
          />
        ) : null}
        <div className={telugu ? "grid gap-4 lg:grid-cols-2" : "max-w-3xl"}>
          <fieldset className="space-y-3">
            {telugu ? <legend className="font-semibold text-ink">{t("english")}</legend> : null}
            <TextField
              label={t("title")}
              lang="en"
              maxLength={120}
              value={values.title_en}
              onChange={set("title_en")}
              error={fieldError("title_en")}
            />
            <TextAreaField
              label={t("body")}
              lang="en"
              rows={10}
              maxLength={1500}
              value={values.body_en}
              onChange={set("body_en")}
              error={fieldError("body_en")}
            />
          </fieldset>
          {telugu ? (
            <fieldset className="space-y-3">
              <legend className="font-semibold text-ink">{t("telugu")}</legend>
              <TextField
                label={t("title")}
                lang="te"
                maxLength={120}
                value={values.title_te}
                onChange={set("title_te")}
                error={fieldError("title_te")}
              />
              <TextAreaField
                label={t("body")}
                lang="te"
                rows={7}
                maxLength={1500}
                value={values.body_te}
                onChange={set("body_te")}
                error={fieldError("body_te")}
                className="leading-loose"
              />
            </fieldset>
          ) : null}
        </div>
        <p className="text-sm text-ink-muted">{t("noPersonal")}</p>
      </form>
      {/* The buttons sit outside the <form> (the approve dialog has its own form); Save
          still submits it through `form`. */}
      <div className="flex flex-wrap items-center gap-3" data-print="hide">
        <Button
          type="submit"
          form={formId}
          variant="secondary"
          disabled={pending || !changed}
          aria-disabled={pending || !changed || undefined}
        >
          {t("save")}
        </Button>
        {can(NOTICE_APPROVE) ? (
          <ActionDialog
            triggerLabel={t("approve")}
            triggerVariant="primary"
            triggerDisabled={pending || !complete || personal.length > 0 || blanks.length > 0}
            title={t("approveTitle")}
            description={t("approveBody")}
            confirmLabel={t("approve")}
            consequence={t("approveConsequence")}
            schema={z.object({})}
            errorNamespace="notices"
            submit={() => approve()}
            onSuccess={() => void onSaved()}
          />
        ) : (
          <p className="text-sm text-ink-muted">{t("approverNeeded")}</p>
        )}
        <p role="status" className="flex items-center gap-2 text-sm">
          {changed ? (
            <span className="font-semibold text-warning-ink">{t("unsaved")}</span>
          ) : (
            <span className="num text-ink-muted">
              {t("lastSaved", { when: formatDateTime(base.updated_at) ?? "" })}
            </span>
          )}
        </p>
      </div>
      {!complete ? (
        <p className="text-sm text-ink-muted">{t(telugu ? "incompleteBoth" : "incomplete")}</p>
      ) : null}
      {blanks.length > 0 ? (
        <p role="status" className="text-sm font-semibold text-warning-ink">
          {t("blanks", { count: blanks.length, blanks: blanks.join(", ") })}
        </p>
      ) : null}
      <ApiErrorAlert error={error} namespace="notices" />
    </div>
  );
}

/** True once `since` (an ISO time) is more than NOTICE_SLOW_MS ago. */
function useSlow(since: string): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const left = Date.parse(since) + NOTICE_SLOW_MS - Date.now();
    const timer = setTimeout(() => setSlow(true), Math.max(left, 0));
    return () => clearTimeout(timer);
  }, [since]);
  return slow;
}

/**
 * The AI drafts the notice in the background (FR-NOTICE-003); the page asks again with
 * backoff until it is a draft or the AI could not draft it. Leaving the page is fine.
 */
function Drafting({ notice }: { notice: Notice }) {
  const t = useTranslations("notices.drafting");
  const slow = useSlow(notice.updated_at);
  const telugu = useTeluguEnabled();
  return (
    <div className="space-y-4">
      <div role="status" aria-live="polite" className="space-y-1">
        <p className="font-semibold text-ink">{t("title")}</p>
        <p className="text-sm text-ink-muted">{slow ? t("slow") : t("body")}</p>
      </div>
      <div className={telugu ? "grid gap-4 lg:grid-cols-2" : "max-w-3xl"} aria-hidden="true">
        {(telugu ? ["en", "te"] : ["en"]).map((language) => (
          <div key={language} className="space-y-2">
            <Skeleton className="h-9 rounded-md" />
            <Skeleton className="h-40 rounded-md" />
          </div>
        ))}
      </div>
    </div>
  );
}

/** The AI could not draft the notice: say why, and offer to try again (or write it below). */
function DraftFailed({ notice, onChanged }: { notice: Notice; onChanged: () => Promise<void> }) {
  const t = useTranslations("notices.draftFailed");
  const tr = useTranslations("notices.draftError");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);

  async function retry() {
    setPending(true);
    setError(undefined);
    try {
      await unwrap(
        api.POST("/api/v1/notices/{notice_id}/draft", {
          params: { path: { notice_id: notice.id } },
          headers: { "If-Match": ifMatch(notice.version) },
          body: {},
        }),
      );
      await onChanged();
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-3">
      <Alert tone="warning" title={t("title")}>
        <p>{translateOr(tr, notice.draft_error ?? "other", "other")}</p>
        <p>{t("body")}</p>
      </Alert>
      <Button
        variant="secondary"
        disabled={pending}
        aria-disabled={pending || undefined}
        onClick={() => void retry()}
      >
        {pending ? tc("working") : t("retry")}
      </Button>
      <ApiErrorAlert error={error} namespace="notices" />
    </div>
  );
}

/** An approved notice: the text to copy, the printable page and the downloads. */
function Approved({ notice, onChanged }: { notice: Notice; onChanged: () => Promise<void> }) {
  const t = useTranslations("notices.approved");
  const api = useBffClient("staff");
  const telugu = useTeluguEnabled();
  const [copied, setCopied] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);

  async function copy() {
    setCopied(false);
    try {
      await navigator.clipboard.writeText(noticeText(notice, { telugu }));
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  async function download(format: "pdf" | "png") {
    setPending(true);
    setError(undefined);
    try {
      const link = await unwrap(
        api.GET("/api/v1/notices/{notice_id}/download-url", {
          params: { path: { notice_id: notice.id }, query: { format } },
        }),
      );
      startDownload(link.url);
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  async function render() {
    setPending(true);
    setError(undefined);
    try {
      await unwrap(
        api.POST("/api/v1/notices/{notice_id}/render", {
          params: { path: { notice_id: notice.id } },
          headers: { "If-Match": ifMatch(notice.version) },
          body: {},
        }),
      );
      await onChanged();
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <article
        className="space-y-4 rounded-lg border border-border bg-surface p-5 print:border-0 print:p-0"
        aria-label={t("preview")}
      >
        <section lang="en" className="space-y-2">
          <h2 className="text-xl font-semibold text-ink">{notice.title_en}</h2>
          <p className="whitespace-pre-wrap text-ink">{notice.body_en}</p>
        </section>
        {telugu ? (
          <>
            <hr className="border-border" />
            <section lang="te" className="space-y-2">
              <h2 className="text-xl leading-loose font-semibold text-ink">{notice.title_te}</h2>
              <p className="leading-loose whitespace-pre-wrap text-ink">{notice.body_te}</p>
            </section>
          </>
        ) : null}
      </article>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <Button onClick={() => void copy()}>{t("copy")}</Button>
        <Button variant="secondary" onClick={() => window.print()}>
          <Icon name="printer" className="size-4" />
          {t("print")}
        </Button>
        {notice.files_available ? (
          <>
            <Button
              variant="secondary"
              disabled={pending}
              aria-disabled={pending || undefined}
              onClick={() => void download("pdf")}
            >
              {t("downloadPdf")}
            </Button>
            <Button
              variant="secondary"
              disabled={pending}
              aria-disabled={pending || undefined}
              onClick={() => void download("png")}
            >
              {t("downloadImage")}
            </Button>
          </>
        ) : notice.render_status === "queued" ? (
          <p role="status" className="text-sm text-ink-muted">
            {t("rendering")}
          </p>
        ) : (
          <Button
            variant="secondary"
            disabled={pending}
            aria-disabled={pending || undefined}
            onClick={() => void render()}
          >
            {t("renderAgain")}
          </Button>
        )}
      </div>
      {copied ? (
        <Alert tone="success" live>
          {t("copied")}
        </Alert>
      ) : null}
      {notice.render_status === "failed" ? <Alert tone="warning">{t("renderFailed")}</Alert> : null}
      <p className="text-sm text-ink-muted" data-print="hide">
        {t("postNote")}
      </p>
      <ApiErrorAlert error={error} namespace="notices" />
    </div>
  );
}

const withdrawSchema = z.object({
  reason: z
    .string()
    .trim()
    .min(1, { error: "required" })
    .min(10, { error: "reasonTooShort" })
    .max(500, { error: "tooLong" }),
});

/**
 * "Withdraw notice" (R2-3J, FR-NOTICE-009; `notice.approve`): with a reason, confirmed in a
 * dialog with the consequence line. The notice stays on record; its parent links stop working
 * at once and WhatsApp messages not sent yet are cancelled (FR-PUB-007).
 */
function WithdrawNotice({ notice, onDone }: { notice: Notice; onDone: () => Promise<void> }) {
  const t = useTranslations("notices.withdraw");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("action")}
      triggerVariant="secondary"
      title={t("title")}
      description={t("body")}
      confirmLabel={t("action")}
      confirmVariant="danger"
      consequence={t("consequence")}
      schema={withdrawSchema}
      errorNamespace="notices"
      submit={(input) =>
        unwrap(
          api.POST("/api/v1/notices/{notice_id}/withdraw", {
            params: { path: { notice_id: notice.id } },
            headers: { "If-Match": ifMatch(notice.version) },
            body: input,
          }),
        )
      }
      onSuccess={() => void onDone()}
    >
      {(errors) => (
        <TextAreaField
          name="reason"
          label={t("reason")}
          hint={t("reasonHint")}
          error={errors.reason}
          maxLength={500}
          rows={3}
        />
      )}
    </ActionDialog>
  );
}

/** A withdrawn notice: what it said, who withdrew it, when and why. Nothing to copy or send. */
function Withdrawn({ notice }: { notice: Notice }) {
  const t = useTranslations("notices");
  return (
    <div className="space-y-4">
      <Alert tone="warning" title={t("withdraw.withdrawnTitle")}>
        {t("withdraw.withdrawnBy", {
          name: notice.withdrawn_by?.display_name ?? t("formerStaff"),
          when: formatDateTime(notice.withdrawn_at) ?? "",
        })}{" "}
        {notice.withdraw_reason
          ? t("withdraw.reasonLine", { reason: notice.withdraw_reason })
          : null}
      </Alert>
      <article className="space-y-2 rounded-lg border border-border bg-surface p-5" lang="en">
        <h2 className="text-xl font-semibold text-ink-muted">{notice.title_en}</h2>
        <p className="whitespace-pre-wrap text-ink-muted">{notice.body_en}</p>
      </article>
    </div>
  );
}

/**
 * One parent notice (US-1605, US-1606): while the AI drafts it in the background the page shows
 * progress and asks again (FR-NOTICE-003); if the AI could not draft it, try again or write it
 * yourself. Edit the English (and, while Telugu is switched on, Telugu; ADR-0036) text of a
 * draft (an AI draft is marked as such),
 * approve it (`notice.approve`), then copy the text for the parents' groups, print it on A4 or
 * download the PDF or image. Approved notices cannot change; a `notice.approve` holder may
 * withdraw one with a reason (R2-3J, FR-NOTICE-009).
 */
export function NoticeDetailScreen({ noticeId }: { noticeId: string }) {
  const t = useTranslations("notices");
  const tn = useTranslations("school.nav");
  const tr = useTranslations("notices.draftError");
  const queryClient = useQueryClient();
  const detail = useNotice(noticeId, true);
  const can = useStaffCan();

  async function refresh() {
    await queryClient.invalidateQueries({ queryKey: KEYS.notices });
  }

  return (
    <div className="space-y-5">
      {detail.status !== "ready" ? (
        // Loading or not found: the page keeps its one h1 (NFR-A11Y-004).
        <PageHeader
          title={t("title")}
          breadcrumb={[
            { label: tn("home"), href: "/" },
            { label: t("title"), href: "/notices" },
          ]}
        />
      ) : null}
      <LoadGate data={detail}>
        {(notice) => (
          <>
            <PageHeader
              title={notice.title_en || t("untitled")}
              breadcrumb={[
                { label: tn("home"), href: "/" },
                { label: t("title"), href: "/notices" },
                { label: notice.title_en || t("untitled") },
              ]}
              badge={<NoticeStatusPill status={notice.status} />}
              actions={
                notice.status === "approved" && can(NOTICE_APPROVE) ? (
                  <WithdrawNotice notice={notice} onDone={refresh} />
                ) : null
              }
            />
            {notice.document_id ? (
              <p className="text-sm" data-print="hide">
                <Link
                  href={`/circulars/${notice.document_id}`}
                  className="text-primary underline underline-offset-4"
                >
                  {t("fromCircular")}
                </Link>
              </p>
            ) : null}
            {notice.ai_drafted ? <AiNote>{t("aiDrafted")}</AiNote> : null}
            {notice.status === "draft_failed" ? (
              <DraftFailed notice={notice} onChanged={refresh} />
            ) : notice.draft_error && !isNoticeDrafting(notice.status) ? (
              <Alert tone="info" title={t("draftErrorTitle")}>
                {translateOr(tr, notice.draft_error, "other")}
              </Alert>
            ) : null}
            <Card
              title={
                notice.status === "approved"
                  ? t("approvedTitle")
                  : notice.status === "withdrawn"
                    ? t("withdraw.withdrawnTitle")
                    : isNoticeDrafting(notice.status)
                      ? t("draftingTitle")
                      : t("editTitle")
              }
            >
              {notice.status === "approved" ? (
                <Approved notice={notice} onChanged={refresh} />
              ) : notice.status === "withdrawn" ? (
                <Withdrawn notice={notice} />
              ) : isNoticeDrafting(notice.status) ? (
                <Drafting notice={notice} />
              ) : (
                <Editor key={notice.version} notice={notice} onSaved={refresh} />
              )}
            </Card>
            {notice.approved_at ? (
              <p className="text-sm text-ink-muted">
                {t("approvedBy", {
                  name: notice.approved_by?.display_name ?? t("formerStaff"),
                  when: formatDateTime(notice.approved_at) ?? "",
                })}
              </p>
            ) : null}
            {notice.status === "approved" ? <SendNoticePanel noticeId={notice.id} /> : null}
          </>
        )}
      </LoadGate>
    </div>
  );
}
