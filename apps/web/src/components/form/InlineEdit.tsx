"use client";

/*
 * Rename in place. Idea after Arc's `inline-edit` (uiarc.dev, MIT, ./LICENSE-arc), rewritten for
 * SchoolOS: saving is always a decision (Enter or the tick), never leaving the box.
 */

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Spinner } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { Input } from "@/components/ui/Input";
import { cn } from "@/lib/cn";

const actionClasses =
  "inline-flex size-8 shrink-0 items-center justify-center rounded-md text-ink-muted hover:bg-surface-muted hover:text-ink disabled:opacity-60 pointer-coarse:size-11";

/**
 * A short text that can be renamed where it stands: a saved view, a chat, a template.
 *
 * ```tsx
 * <InlineEdit label={t("viewName")} value={view.name} onSave={(name) => rename(view.id, name)} />
 * ```
 *
 * **Never for an official record** (a student's name, a date of birth, a fee): those change
 * through their form, with a reason and an audit entry (docs/17 §4.4). Enter or the tick saves,
 * Escape or the cross puts the old text back; a click elsewhere does neither and the text stays
 * in the box. When `onSave` fails the box stays open with the text and the reason under it.
 */
export function InlineEdit({
  label,
  value,
  onSave,
  validate,
  maxLength = 80,
  disabled = false,
  children,
  className,
}: {
  /** What the text is ("View name"); names the box, and "Rename {value}" the pencil. */
  label: string;
  value: string;
  /** Start the save; a rejected promise keeps the box open with the error's message. */
  onSave: (next: string) => void | Promise<void>;
  /** A sentence to refuse the text with, or null. */
  validate?: (next: string) => string | null;
  maxLength?: number;
  disabled?: boolean;
  /** The text as shown (a link, a button); the plain value when omitted. */
  children?: ReactNode;
  className?: string;
}) {
  const t = useTranslations("formKit.inlineEdit");
  const [draft, setDraft] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const pencil = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const returnFocus = useRef(false);
  const problemId = useId();
  const editing = draft !== null;

  useEffect(() => {
    if (editing) {
      input.current?.focus();
      input.current?.select();
    } else if (returnFocus.current) pencil.current?.focus();
    returnFocus.current = editing;
  }, [editing]);

  function stop() {
    setDraft(null);
    setProblem(null);
  }

  async function save() {
    if (draft === null || saving) return;
    const next = draft.trim();
    if (next === value) return stop();
    const refusal = next === "" ? t("empty") : (validate?.(next) ?? null);
    if (refusal) {
      setProblem(refusal);
      input.current?.focus();
      return;
    }
    setSaving(true);
    setProblem(null);
    try {
      await onSave(next);
      stop();
    } catch {
      setProblem(t("failed"));
      input.current?.focus();
    } finally {
      setSaving(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Enter") {
      event.preventDefault();
      void save();
    } else if (event.key === "Escape") {
      // Only the box: the panel or dialog around it stays open.
      event.preventDefault();
      event.stopPropagation();
      stop();
    }
  }

  if (!editing) {
    return (
      <div className={cn("flex min-w-0 items-center gap-1", className)}>
        <div className="min-w-0 flex-1 break-anywhere">{children ?? value}</div>
        {disabled ? null : (
          <button
            ref={pencil}
            type="button"
            aria-label={t("rename", { value })}
            onClick={() => setDraft(value)}
            className={actionClasses}
          >
            <Icon name="pencil" className="size-4" />
          </button>
        )}
      </div>
    );
  }
  return (
    <div className={cn("min-w-0", className)}>
      <div className="flex items-center gap-1">
        <Input
          ref={input}
          aria-label={label}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? problemId : undefined}
          className="min-w-0 flex-1"
          value={draft}
          maxLength={maxLength}
          readOnly={saving}
          enterKeyHint="done"
          autoComplete="off"
          onChange={(event) => {
            setDraft(event.target.value);
            setProblem(null);
          }}
          onKeyDown={onKeyDown}
        />
        <button
          type="button"
          aria-label={t("save")}
          disabled={saving}
          onClick={() => void save()}
          className={actionClasses}
        >
          {saving ? <Spinner /> : <Icon name="check" className="size-4" />}
        </button>
        <button
          type="button"
          aria-label={t("cancel")}
          disabled={saving}
          onClick={stop}
          className={actionClasses}
        >
          <Icon name="close" className="size-4" />
        </button>
      </div>
      {problem ? (
        <p id={problemId} role="alert" className="mt-1 text-sm font-semibold text-danger">
          {problem}
        </p>
      ) : null}
    </div>
  );
}
