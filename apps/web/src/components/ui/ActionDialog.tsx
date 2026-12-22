"use client";

import type { QueryKey } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from "react";
import type * as z from "@/lib/zod";
import { cn } from "@/lib/cn";
import { useDialogClose } from "@/lib/dialog-motion";
import { focusOnceDrawn, useApiForm, type FieldErrors, type SchemaSource } from "@/lib/forms";
import { Alert } from "./Alert";
import { ApiErrorAlert, type ErrorNamespace } from "./ApiErrorAlert";
import { Button, type ButtonSize, type ButtonVariant } from "./Button";
import { useControlledOpen, useReturnFocus } from "./controlled-dialog";
import { DialogCloseButton } from "./DialogCloseButton";
import { SheetHandle } from "./SheetHandle";
import { ErrorSummary, fieldIdsByName, summaryFor } from "./ErrorSummary";
import { Icon } from "./Icon";

/** The form's values as text, to tell whether anything changed since the dialog opened. */
function snapshot(form: HTMLFormElement): string {
  const pairs: [string, string][] = [];
  for (const [name, value] of new FormData(form).entries()) {
    if (typeof value === "string") pairs.push([name, value]);
  }
  return JSON.stringify(pairs);
}

/**
 * The `SaveBar` status line for an edit dialog (docs/17 §4.4): "Changes not saved" once a
 * value differs from what the dialog opened with, otherwise "No changes". Mounted with the
 * form, so every opening starts clean.
 */
function UnsavedStatus({ formRef }: { formRef: RefObject<HTMLFormElement | null> }) {
  const t = useTranslations("ui.saveBar");
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    const form = formRef.current;
    if (!form) return;
    const initial = snapshot(form);
    const check = () => setDirty(snapshot(form) !== initial);
    form.addEventListener("input", check);
    form.addEventListener("change", check);
    return () => {
      form.removeEventListener("input", check);
      form.removeEventListener("change", check);
    };
  }, [formRef]);
  return (
    <p
      role="status"
      data-dirty={dirty ? "" : undefined}
      className="me-auto flex min-w-0 items-center gap-2 self-center text-sm max-sm:basis-full!"
    >
      {dirty ? (
        <>
          <Icon name="alert" className="size-4 shrink-0 text-warning-ink" />
          <span className="font-semibold text-warning-ink">{t("unsaved")}</span>
        </>
      ) : (
        <span className="text-ink-muted">{t("noChanges")}</span>
      )}
    </p>
  );
}

/** Renders a one-time result (e.g. a secret) with a way to close the dialog. */
function ResultSlot<TResult>({
  render,
  result,
  onDone,
}: {
  render: (result: TResult, close: () => void) => ReactNode;
  result: TResult;
  onDone: () => void;
}) {
  return <>{render(result, onDone)}</>;
}

export interface ActionDialogProps<TSchema extends z.ZodType, TResult> {
  /**
   * Text of the button that opens the dialog. Leave it out with `open` when something else
   * opens the dialog (a "More" menu item): then no trigger is rendered.
   */
  triggerLabel?: ReactNode;
  /**
   * Controlled open (docs/17 §4): `true` opens the dialog, `false` closes it. The dialog
   * reports every close (Escape, Cancel, success) through `onOpenChange(false)`. Omit for the
   * usual trigger button.
   */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  triggerVariant?: ButtonVariant;
  triggerSize?: ButtonSize;
  triggerDisabled?: boolean;
  /**
   * Hide the trigger but keep the dialog mounted, so a dialog that is open stays open (with its
   * error) when the thing it acts on becomes read-only behind it.
   */
  triggerHidden?: boolean;
  /** Extra accessible description for the trigger (e.g. which row it acts on). */
  triggerDescription?: string;
  title: ReactNode;
  description?: ReactNode;
  confirmLabel: ReactNode;
  confirmVariant?: ButtonVariant;
  /**
   * Keeps the confirm button disabled (e.g. while a preview loads, or when it says nothing can
   * be done). The reason must be visible in the dialog body.
   */
  confirmDisabled?: boolean;
  /** Risky actions: say up front that the server may ask for MFA again (ADR-0018). */
  stepUp?: boolean;
  /** Two-person actions: explain that a different operator must do the second step. */
  note?: ReactNode;
  /**
   * What confirming changes, in one plain sentence, shown just above the buttons and read
   * as the confirm button's description (e.g. "Nothing on the student's record changes.").
   */
  consequence?: ReactNode;
  /** The rules, or how to load them when the dialog opens (`SchemaSource`). */
  schema: SchemaSource<TSchema>;
  submit: (data: z.output<TSchema>, idempotencyKey: string) => Promise<TResult>;
  fieldMap?: (serverField: string) => string | undefined;
  invalidate?: readonly QueryKey[];
  extra?: (form: HTMLFormElement) => Record<string, unknown>;
  /** Form fields; receives translated field errors by name. */
  children?: (errors: FieldErrors) => ReactNode;
  /** Shown instead of the form after success (e.g. a one-time secret). Otherwise it closes. */
  renderResult?: (result: TResult, close: () => void) => ReactNode;
  onSuccess?: (result: TResult) => void;
  className?: string;
  /** Feature messages for problem codes (`<namespace>.errors.<code>`), see ApiErrorAlert. */
  errorNamespace?: ErrorNamespace | readonly ErrorNamespace[];
  /**
   * Form dialogs (docs/17 §4.4): after a failed submit an `ErrorSummary` at the top of the
   * body takes focus and links to each field (by the field's id, found by its name).
   */
  errorSummary?: boolean;
  /**
   * Edit dialogs: the footer says "Changes not saved" / "No changes" beside the buttons, as
   * `SaveBar` does on a page form.
   */
  unsavedStatus?: boolean;
}

/**
 * Confirm-and-submit dialog on the native <dialog> (focus trap, Escape to close, focus
 * back to the trigger). Every field has a label; errors are linked with aria-describedby;
 * the first invalid field receives focus. Keyboard only: Tab to the trigger, Enter, fill
 * the fields, Enter to confirm or Escape to cancel.
 */
export function ActionDialog<TSchema extends z.ZodType, TResult>({
  triggerLabel,
  open: openProp,
  onOpenChange,
  triggerVariant = "secondary",
  triggerSize = "md",
  triggerDisabled = false,
  triggerHidden = false,
  triggerDescription,
  title,
  description,
  confirmLabel,
  confirmVariant = "primary",
  confirmDisabled = false,
  stepUp = false,
  note,
  consequence,
  schema,
  submit,
  fieldMap,
  invalidate,
  extra,
  children,
  renderResult,
  onSuccess,
  className,
  errorNamespace,
  errorSummary = false,
  unsavedStatus = false,
}: ActionDialogProps<TSchema, TResult>) {
  const t = useTranslations("common");
  const dialogRef = useRef<HTMLDialogElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const descriptionId = useId();
  const triggerHintId = useId();
  const consequenceId = useId();
  const [open, setOpen] = useState(false);
  const focus = useReturnFocus();
  const formRef = useRef<HTMLFormElement>(null);
  const [fieldIds, setFieldIds] = useState<Record<string, string>>({});
  const [attempt, setAttempt] = useState(0);

  // Fades out before it closes (Escape too); instant under reduced motion.
  const close = useDialogClose(dialogRef, "modal");

  const form = useApiForm({
    schema,
    submit,
    ...(fieldMap ? { fieldMap } : {}),
    ...(invalidate ? { invalidate } : {}),
    ...(extra ? { extra } : {}),
    ...(errorSummary
      ? {
          focusInvalid: false,
          onInvalid: (fields: string[]) => {
            const ids = fieldIdsByName(formRef.current, fields);
            setFieldIds(ids);
            setAttempt((value) => value + 1);
            // No field to link to (unnamed or without an id): focus the first invalid field.
            if (Object.keys(ids).length === 0) {
              focusOnceDrawn(() =>
                formRef.current?.querySelector<HTMLElement>("[aria-invalid='true']"),
              );
            }
          },
        }
      : {}),
    onSuccess: (result) => {
      onSuccess?.(result);
      if (!renderResult) close();
    },
  });

  const show = useCallback(() => {
    const dialog = dialogRef.current;
    if (!dialog || dialog.open) return;
    form.reset();
    form.prepare();
    focus.remember();
    setOpen(true);
    dialog.showModal();
  }, [form, focus]);

  useControlledOpen({ open: openProp, dialogRef, show, close });
  const hasTrigger = triggerLabel !== undefined;

  const result = form.result;

  return (
    <>
      {hasTrigger ? (
        <Button
          ref={triggerRef}
          variant={triggerVariant}
          size={triggerSize}
          onClick={() => {
            show();
            onOpenChange?.(true);
          }}
          disabled={triggerDisabled}
          hidden={triggerHidden}
          aria-haspopup="dialog"
          aria-describedby={triggerDescription && !triggerHidden ? triggerHintId : undefined}
        >
          {triggerLabel}
        </Button>
      ) : null}
      {hasTrigger && triggerDescription && !triggerHidden ? (
        <span id={triggerHintId} className="sr-only">
          {triggerDescription}
        </span>
      ) : null}
      <dialog
        ref={dialogRef}
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        onClose={() => {
          setOpen(false);
          onOpenChange?.(false);
          focus.restore(triggerRef.current);
        }}
        className={cn(
          "dialog-motion m-auto w-[min(36rem,calc(100vw-2rem))] rounded-xl border border-border bg-surface p-0 text-ink shadow-popover",
          className,
        )}
      >
        {open ? (
          <>
            <SheetHandle dialogRef={dialogRef} />
            <div className="flex items-start justify-between gap-4 p-4 pb-2 sm:p-6 sm:pb-2">
              <div className="min-w-0 space-y-1">
                <h2 id={titleId} className="text-lg font-semibold">
                  {title}
                </h2>
                {description ? (
                  <p id={descriptionId} className="text-sm text-ink-muted">
                    {description}
                  </p>
                ) : null}
              </div>
              <DialogCloseButton label={t("close")} onClick={close} />
            </div>
            {renderResult !== undefined && result !== undefined ? (
              <div className="space-y-4 px-4 py-4 sm:px-6">
                <ResultSlot render={renderResult} result={result} onDone={close} />
              </div>
            ) : (
              <form ref={formRef} noValidate onSubmit={form.onSubmit}>
                <div className="max-h-[60vh] space-y-4 overflow-y-auto overscroll-contain px-4 py-4 max-sm:max-h-none sm:px-6">
                  {errorSummary ? (
                    <ErrorSummary errors={summaryFor(form.errors, fieldIds)} attempt={attempt} />
                  ) : null}
                  {note ? <Alert tone="info">{note}</Alert> : null}
                  {children?.(form.errors)}
                  {stepUp ? <p className="text-sm text-ink-muted">{t("stepUpNote")}</p> : null}
                  <ApiErrorAlert error={form.error} namespace={errorNamespace} />
                </div>
                {/* The consequence and the buttons stay together at the bottom while the
                    body scrolls (docs/17 §5.7). */}
                <div className="dialog-footer rounded-b-xl border-t border-border bg-surface-muted">
                  {consequence ? (
                    <p
                      id={consequenceId}
                      className="px-4 pt-3 text-sm text-ink sm:px-6 sm:pt-4 sm:text-end"
                    >
                      {consequence}
                    </p>
                  ) : null}
                  <div
                    className={cn(
                      "flex flex-wrap justify-end gap-2 px-4 py-3 max-sm:pb-0 max-sm:[&>*]:flex-1 sm:px-6 sm:py-4",
                      consequence ? "pt-2 sm:pt-3" : undefined,
                    )}
                  >
                    {unsavedStatus ? <UnsavedStatus formRef={formRef} /> : null}
                    <Button variant="secondary" onClick={close}>
                      {t("cancel")}
                    </Button>
                    <Button
                      type="submit"
                      variant={confirmVariant}
                      aria-describedby={consequence ? consequenceId : undefined}
                      disabled={form.pending || confirmDisabled}
                      aria-disabled={form.pending || confirmDisabled || undefined}
                      loading={form.pending}
                    >
                      {form.pending ? t("working") : confirmLabel}
                    </Button>
                  </div>
                </div>
              </form>
            )}
          </>
        ) : null}
      </dialog>
    </>
  );
}
