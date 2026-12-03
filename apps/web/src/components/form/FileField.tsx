"use client";

/*
 * The file control, after the owner's Calevate `fileDrop`, rewritten for SchoolOS on the former
 * `FileDropZone` (imports): the real file input stays what the form reads.
 */

import { useLocale, useTranslations } from "next-intl";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type DragEvent,
  type ReactNode,
  type Ref,
} from "react";
import { buttonClasses } from "@/components/ui/Button";
import { Icon, type IconName } from "@/components/ui/Icon";
import { Field } from "@/components/ui/Input";
import type { Locale } from "@/i18n/routing";
import { cn } from "@/lib/cn";
import { formatBytes } from "@/lib/format";

export interface FileFieldProps {
  label: string;
  /** Kinds and size it takes, before a file is chosen ("PDF, JPG or PNG, up to 25 MB"). */
  hint?: ReactNode;
  error?: ReactNode;
  id?: string | undefined;
  name: string;
  accept: string;
  multiple?: boolean;
  disabled?: boolean;
  /** The line in the box ("Choose the spreadsheet, or drag it here"); says "a file" when omitted. */
  title?: ReactNode;
  icon?: IconName;
  /**
   * Why the chosen files cannot be sent, or null, said at once instead of after "Upload". Runs
   * for dropped files too, which skip `accept`. The form and the API check again.
   */
  check?: (files: readonly File[]) => string | null;
  onFiles?: (files: readonly File[]) => void;
  inputRef?: Ref<HTMLInputElement>;
  className?: string | undefined;
}

/**
 * Choose or drop files. A real `<input type="file">` does the work (keyboard, form value,
 * "Take photo" on phones); the box around it takes a drop and lists what was chosen with its
 * size and a way to take it out again.
 *
 * ```tsx
 * <FileField name="file" label={t("file")} title={t("dropTitle")} accept={ACCEPT} check={check} />
 * ```
 */
export function FileField({
  label,
  hint,
  error,
  id,
  name,
  accept,
  multiple = false,
  disabled = false,
  title,
  icon = "upload",
  check,
  onFiles,
  inputRef,
  className,
}: FileFieldProps) {
  const t = useTranslations("formKit.files");
  const locale = useLocale() as Locale;
  const generated = useId();
  const controlId = id ?? `file-${generated}`;
  const input = useRef<HTMLInputElement | null>(null);
  const [files, setFiles] = useState<readonly File[]>([]);
  const [dragging, setDragging] = useState(false);

  // The form was sent and emptied.
  useEffect(() => {
    const form = input.current?.form;
    if (!form) return;
    const reset = () => setFiles([]);
    form.addEventListener("reset", reset);
    return () => form.removeEventListener("reset", reset);
  }, []);

  /** Gives the input these files, as if they had been chosen in the file window. */
  function put(next: readonly File[]) {
    const target = input.current;
    if (!target) return;
    const list = new DataTransfer();
    for (const file of next) list.items.add(file);
    target.files = list.files;
    target.dispatchEvent(new Event("change", { bubbles: true }));
    target.focus();
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    setDragging(false);
    const dropped = [...event.dataTransfer.files];
    if (disabled || dropped.length === 0) return;
    event.preventDefault();
    put(multiple ? dropped : dropped.slice(0, 1));
  }

  const problem = files.length > 0 ? (check?.(files) ?? undefined) : undefined;

  return (
    <Field label={label} hint={hint} error={error ?? problem} id={controlId} className={className}>
      {({ describedBy, invalid }) => (
        <div
          // A drop target for mouse users; the input inside is the keyboard control.
          role="presentation"
          onDragOver={(event) => {
            if (disabled || !event.dataTransfer.types.includes("Files")) return;
            event.preventDefault();
            event.dataTransfer.dropEffect = "copy";
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={cn(
            "rounded-xl border-2 border-dashed px-4 py-5",
            "has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-focus",
            dragging
              ? "border-accent bg-accent-soft"
              : invalid
                ? "border-danger bg-surface-muted"
                : "border-border-control bg-surface-muted",
          )}
        >
          <div className="flex flex-col items-center gap-3 text-center">
            <Icon name={icon} className="size-6 text-accent" />
            <p className="font-semibold text-ink">{title ?? t("dropOne")}</p>
            <div className="relative">
              {/* Over the button that is drawn, so a press anywhere on it opens the file window. */}
              <input
                ref={(node) => {
                  input.current = node;
                  if (typeof inputRef === "function") inputRef(node);
                  else if (inputRef) inputRef.current = node;
                }}
                id={controlId}
                name={name}
                type="file"
                accept={accept}
                multiple={multiple}
                disabled={disabled}
                aria-describedby={describedBy}
                aria-invalid={invalid || undefined}
                onChange={(event) => {
                  const chosen = [...(event.target.files ?? [])];
                  setFiles(chosen);
                  onFiles?.(chosen);
                }}
                className="peer absolute inset-0 size-full cursor-pointer opacity-0 disabled:cursor-not-allowed"
              />
              <span
                aria-hidden="true"
                className={cn(
                  buttonClasses("secondary", "md"),
                  "peer-hover:bg-surface-sunken peer-disabled:opacity-60",
                )}
              >
                {files.length > 0 ? t("change") : multiple ? t("chooseMany") : t("choose")}
              </span>
            </div>
          </div>
          <ul
            aria-label={t("chosen")}
            className={cn("mt-4 space-y-1", files.length === 0 && "hidden")}
          >
            {files.map((file, index) => (
              <li
                key={`${index}-${file.name}`}
                className="flex min-h-10 items-center gap-3 rounded-md border border-border bg-surface px-3 py-1 text-sm"
              >
                <Icon name="file" className="size-4 shrink-0 text-ink-muted" />
                <span className="min-w-0 flex-1 break-anywhere text-ink">{file.name}</span>
                <span className="num shrink-0 text-ink-muted">
                  {formatBytes(file.size, locale)}
                </span>
                <button
                  type="button"
                  disabled={disabled}
                  aria-label={t("remove", { name: file.name })}
                  onClick={() => put(files.filter((_, at) => at !== index))}
                  className="-me-2 inline-flex size-8 shrink-0 items-center justify-center rounded-md text-ink-muted hover:bg-surface-muted hover:text-ink disabled:opacity-60 pointer-coarse:size-11"
                >
                  <Icon name="close" className="size-4" />
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Field>
  );
}
