"use client";

import type { components } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { useId, useState, type FormEvent } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { QuoteBlock } from "@/components/ui/AiPanel";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { TextAreaField } from "@/components/ui/Input";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField } from "@/components/ui/Select";
import { ApiError, unwrap, useBffClient } from "@/lib/bff/query";
import { translateOr } from "@/lib/i18n-dynamic";
import { looksPersonal, useCirculars, type Notice } from "./data";
import { AiNote } from "./parts";

export type AiDraft = components["schemas"]["NoticeAiDraftOut"];
type Source = "circular" | "brief";

/** The field code of a 422 (e.g. `notice_draft_unsupported`), if there is exactly one. */
function fieldCode(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.status !== 422) return null;
  const errors = (error.problem as { errors?: { code?: unknown }[] }).errors;
  const code = errors?.[0]?.code;
  return typeof code === "string" ? code : null;
}

/**
 * "Draft with AI" in the notice editor (FR-KB-108..FR-KB-117; D89). The AI writes a plain
 * English draft from one circular or from a short brief, and names the passage every sentence
 * came from, so staff can check it. Nothing is saved or sent: "Use this draft" only fills the
 * editor; a person then edits, saves and approves it as usual (invariant 9). Only the source
 * text and the school's name go to the AI, never student details.
 */
export function AiDraftPanel({
  notice,
  onUse,
}: {
  notice: Notice;
  onUse: (draft: { title?: string; body?: string }) => void;
}) {
  const t = useTranslations("notices.aiDraft");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const formId = useId();
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState<Source>(notice.document_id ? "circular" : "brief");
  const [documentId, setDocumentId] = useState(notice.document_id ?? "");
  const [brief, setBrief] = useState("");
  const [whatsapp, setWhatsapp] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const [missing, setMissing] = useState<string | null>(null);
  const [draft, setDraft] = useState<AiDraft | null>(null);
  const circulars = useCirculars(undefined, open && source === "circular");
  const briefPersonal = source === "brief" && looksPersonal(brief);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(undefined);
    setMissing(null);
    if (source === "circular" && !documentId) return setMissing("document");
    if (source === "brief" && !brief.trim()) return setMissing("brief");
    if (briefPersonal) return;
    setPending(true);
    try {
      const out = await unwrap(
        api.POST("/api/v1/notices/{notice_id}/ai-draft", {
          params: { path: { notice_id: notice.id } },
          body:
            source === "circular"
              ? { source, document_id: documentId, whatsapp }
              : { source, brief: brief.trim(), whatsapp },
        }),
      );
      setDraft(out);
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  if (!open) {
    return (
      <div className="flex flex-wrap items-center gap-3" data-print="hide">
        <Button variant="secondary" onClick={() => setOpen(true)}>
          <Icon name="sparkles" className="size-4" />
          {t("open")}
        </Button>
        <p className="text-sm text-ink-muted">{t("openHint")}</p>
      </div>
    );
  }

  const code = fieldCode(error);
  const circularOptions =
    circulars.status === "ready"
      ? circulars.data.data.map((c) => ({ value: c.document_id, label: c.title }))
      : [];

  return (
    <section
      aria-labelledby={`${formId}-heading`}
      className="space-y-4 rounded-lg border border-info-border bg-accent-soft p-4"
      data-print="hide"
    >
      <h3 id={`${formId}-heading`} className="flex items-center gap-2 font-semibold text-ink">
        <Icon name="sparkles" className="size-4 text-accent" />
        {t("title")}
      </h3>
      {draft === null ? (
        <form onSubmit={(event) => void submit(event)} noValidate className="space-y-3">
          <SegmentedControl
            legend={t("sourceLegend")}
            legendVisible
            value={source}
            onValueChange={(value) => setSource(value as Source)}
            options={[
              { value: "circular", label: t("fromCircular") },
              { value: "brief", label: t("fromBrief") },
            ]}
          />
          {source === "circular" ? (
            <SelectField
              label={t("circular")}
              hint={t("circularHint")}
              value={documentId}
              onChange={(event) => setDocumentId(event.target.value)}
              placeholder={circulars.status === "loading" ? tc("loading") : t("chooseCircular")}
              options={
                documentId && !circularOptions.some((o) => o.value === documentId)
                  ? [{ value: documentId, label: t("linkedCircular") }, ...circularOptions]
                  : circularOptions
              }
              error={missing === "document" ? t("chooseCircularError") : undefined}
            />
          ) : (
            <TextAreaField
              label={t("brief")}
              hint={t("briefHint")}
              rows={4}
              maxLength={4000}
              value={brief}
              onChange={(event) => setBrief(event.target.value)}
              error={
                briefPersonal
                  ? t("briefPersonal")
                  : missing === "brief"
                    ? t("briefRequired")
                    : undefined
              }
            />
          )}
          <label className="flex items-start gap-2 text-sm text-ink">
            <input
              type="checkbox"
              className="mt-1 size-4 accent-accent"
              checked={whatsapp}
              onChange={(event) => setWhatsapp(event.target.checked)}
            />
            <span>{t("whatsapp")}</span>
          </label>
          <p className="text-sm text-ink-muted">{t("privacy")}</p>
          <div className="flex flex-wrap gap-3">
            <Button
              type="submit"
              variant="secondary"
              disabled={pending}
              aria-busy={pending || undefined}
            >
              {pending ? t("writing") : t("write")}
            </Button>
            <Button variant="ghost" onClick={() => setOpen(false)}>
              {tc("cancel")}
            </Button>
          </div>
          {code ? (
            <Alert
              tone="danger"
              live
              title={translateOr(t, `errors.${code}.title`, "errors.other.title")}
            >
              {translateOr(t, `errors.${code}.body`, "errors.other.body")}
            </Alert>
          ) : (
            <ApiErrorAlert error={error} namespace="notices" />
          )}
        </form>
      ) : (
        <DraftReview
          draft={draft}
          onUse={() => {
            onUse({ ...(draft.title_en ? { title: draft.title_en } : {}), body: draft.body_en });
            setDraft(null);
            setOpen(false);
          }}
          onUseLine={() => {
            if (draft.whatsapp_title) onUse({ title: draft.whatsapp_title });
          }}
          onDiscard={() => setDraft(null)}
        />
      )}
    </section>
  );
}

/** The cited draft: each sentence with the passages it came from, to check before using it. */
function DraftReview({
  draft,
  onUse,
  onUseLine,
  onDiscard,
}: {
  draft: AiDraft;
  onUse: () => void;
  onUseLine: () => void;
  onDiscard: () => void;
}) {
  const t = useTranslations("notices.aiDraft");
  const [shown, setShown] = useState<string | null>(null);
  return (
    <div className="space-y-4">
      <AiNote>{t("checkNote")}</AiNote>
      {draft.title_en ? (
        <p className="font-semibold text-ink" lang="en">
          {draft.title_en}
        </p>
      ) : (
        <p className="text-sm text-ink-muted">{t("noTitle")}</p>
      )}
      <ol className="space-y-2" aria-label={t("sentencesLabel")}>
        {draft.sentences.map((sentence, i) => (
          <li key={i} className="rounded-md bg-surface p-3 text-ink" lang="en">
            <span>{sentence.text}</span>{" "}
            {sentence.citations.map((citation, j) => {
              const key = `${i}-${j}`;
              const open = shown === key;
              return (
                <button
                  key={key}
                  type="button"
                  aria-expanded={open}
                  aria-label={t("sourceChip", { number: citation.passage })}
                  onClick={() => setShown(open ? null : key)}
                  className="num ms-1 inline-flex min-h-7 items-center rounded-full border border-border bg-surface-muted px-2 text-xs font-semibold text-primary hover:border-accent pointer-coarse:min-h-9"
                >
                  {citation.passage}
                </button>
              );
            })}
            {sentence.citations.map((citation, j) =>
              shown === `${i}-${j}` ? (
                <QuoteBlock
                  key={`q-${j}`}
                  className="mt-2"
                  label={
                    citation.page
                      ? t("passageOnPage", { number: citation.passage, page: citation.page })
                      : t("passage", { number: citation.passage })
                  }
                >
                  {citation.quote}
                </QuoteBlock>
              ) : null,
            )}
            {sentence.citations.length === 0 ? (
              <span className="ms-1 text-xs text-ink-muted">{t("noFact")}</span>
            ) : null}
          </li>
        ))}
      </ol>
      {draft.dropped_sentences > 0 ? (
        <Alert tone="info">{t("dropped", { count: draft.dropped_sentences })}</Alert>
      ) : null}
      {draft.whatsapp_title ? (
        <div className="space-y-2 rounded-md bg-surface p-3">
          <p className="text-sm font-semibold text-ink">{t("whatsappLine")}</p>
          <p className="text-ink" lang="en">
            {draft.whatsapp_title}
          </p>
          <p className="text-sm text-ink-muted">{t("whatsappHint")}</p>
          <Button variant="ghost" size="sm" onClick={onUseLine}>
            {t("useLine")}
          </Button>
        </div>
      ) : null}
      <details className="text-sm">
        <summary className="cursor-pointer font-semibold text-primary">
          {t("passages", { count: draft.passages.length })}
        </summary>
        <ol className="mt-2 space-y-2">
          {draft.passages.map((p) => (
            <li key={p.number} className="text-ink-muted">
              <span className="num font-semibold text-ink">{p.number}.</span> {p.text}
            </li>
          ))}
        </ol>
      </details>
      <div className="flex flex-wrap gap-3">
        <Button variant="secondary" onClick={onUse}>
          {t("use")}
        </Button>
        <Button variant="ghost" onClick={onDiscard}>
          {t("discard")}
        </Button>
      </div>
      <p className="text-sm text-ink-muted">{t("useHint")}</p>
    </div>
  );
}
