"use client";

// Adapted from interior.dev (MIT; see ../console/LICENSE-interior).

import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { Button, IconButton, type ButtonVariant } from "./Button";
import { Icon } from "./Icon";

/** How long the button says "Copied" before it offers the copy again. */
export const COPIED_MS = 2500;

type CopyState = "idle" | "copied" | "failed";

/**
 * Copy a link, a code or a draft to the clipboard, with the answer on the button itself.
 *
 *   <CopyButton text={url} label="Copy link" />
 *   <CopyButton text={receiptNo} label="Copy receipt number" icon />
 *
 * `label` names what is copied, so ten of them in a list read apart. The result is announced
 * politely beside the button. When the browser refuses, it says to select the text and copy it
 * by hand, so the text must also be on the screen. Not for a secret shown once (`SecretOnce`).
 */
export function CopyButton({
  text,
  label,
  icon = false,
  variant = "secondary",
  size = "md",
  disabled = false,
  onCopied,
  className,
}: {
  text: string;
  label: string;
  /** Icon only (dense rows). */
  icon?: boolean;
  variant?: Extract<ButtonVariant, "primary" | "secondary" | "ghost">;
  size?: "sm" | "md";
  disabled?: boolean;
  onCopied?: () => void;
  className?: string;
}) {
  const t = useTranslations("ui.copy");
  const [state, setState] = useState<CopyState>("idle");
  useEffect(() => {
    if (state !== "copied") return;
    const timer = window.setTimeout(() => setState("idle"), COPIED_MS);
    return () => window.clearTimeout(timer);
  }, [state]);

  async function copy() {
    // Again after a copy: announce it again.
    setState("idle");
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
      onCopied?.();
    } catch {
      setState("failed");
    }
  }

  const glyph = <Icon name={state === "copied" ? "check" : "copy"} className="size-4" />;
  return (
    <span className={className} data-print="hide">
      {icon ? (
        <IconButton
          label={label}
          variant={variant === "primary" ? "primary" : variant}
          size="sm"
          disabled={disabled || text === ""}
          onClick={() => void copy()}
        >
          {glyph}
        </IconButton>
      ) : (
        <Button
          variant={variant}
          size={size}
          disabled={disabled || text === ""}
          onClick={() => void copy()}
        >
          {glyph}
          {label}
        </Button>
      )}
      <span
        role="status"
        className={
          state === "failed"
            ? "mt-1 block max-w-64 text-xs text-danger"
            : icon
              ? "sr-only"
              : "ms-2 text-xs text-ink-muted"
        }
      >
        {state === "copied" ? t("copied") : state === "failed" ? t("failed") : ""}
      </span>
    </span>
  );
}
