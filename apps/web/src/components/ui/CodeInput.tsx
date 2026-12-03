"use client";

// The idea of boxes drawn behind one real input is adapted from interior.dev
// (github.com/ddoemonn/interior), MIT License, Copyright (c) 2026 ozzy; the full notice is in
// ../console/LICENSE-interior.

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState, type ClipboardEvent, type Ref } from "react";
import { Field } from "./Input";

const LENGTH = 6;
const digits = (text: string) => text.replace(/\D/g, "").slice(0, LENGTH);

/**
 * The six-digit code of an authenticator app (docs/17 §4.4). One real input with its digits
 * spaced over six boxes, so a phone's or a password manager's one-time code fills it whole, paste
 * and select-all work, a screen reader hears one field, and it works before the scripts arrive.
 *
 * Pasting "246 810" is fine and replaces what was there. The last digit sends the form by itself
 * (`submitWhenFull`, said in the hint: WCAG 3.2.2). A refused code is cleared and the field keeps
 * the focus for the next one. Recovery codes have letters: use a plain `TextField` for them.
 */
export function CodeInput({
  label,
  error,
  id,
  name = "code",
  focus = false,
  submitWhenFull = true,
  ref,
}: {
  label: string;
  error?: string | undefined;
  id?: string;
  name?: string;
  /** Take the focus when the field appears (the step it belongs to has just opened). */
  focus?: boolean;
  submitWhenFull?: boolean;
  ref?: Ref<HTMLInputElement>;
}) {
  const t = useTranslations("common.code");
  const [value, setValue] = useState("");
  const input = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (focus) input.current?.focus();
  }, [focus]);

  // Digits typed, or filled by a password manager, before the scripts arrived.
  useEffect(() => {
    const early = digits(input.current?.value ?? "");
    if (early) setValue(early);
  }, []);

  // Each refusal starts the next try clean (useApiForm empties its errors while it sends).
  const [refused, setRefused] = useState(error);
  if (refused !== error) {
    setRefused(error);
    if (error) setValue("");
  }
  useEffect(() => {
    if (error) input.current?.focus();
  }, [error]);

  // Send after the digit is in the form (a ref, not state: one sending per full code).
  const full = useRef(false);
  useEffect(() => {
    const now = value.length === LENGTH;
    if (now && !full.current && submitWhenFull) input.current?.form?.requestSubmit();
    full.current = now;
  }, [value, submitWhenFull]);

  function paste(event: ClipboardEvent<HTMLInputElement>) {
    const code = digits(event.clipboardData.getData("text"));
    if (code.length < LENGTH) return;
    event.preventDefault();
    setValue(code);
  }

  return (
    <Field label={label} hint={t(submitWhenFull ? "hintSends" : "hint")} error={error} id={id}>
      {({ id: controlId, describedBy, invalid }) => (
        <div className="code-input">
          <div aria-hidden="true">
            {Array.from({ length: LENGTH }, (_, index) => (
              <span
                key={index}
                data-filled={index < value.length || undefined}
                data-next={index === value.length || undefined}
              />
            ))}
          </div>
          <input
            ref={(node) => {
              input.current = node;
              if (typeof ref === "function") ref(node);
              else if (ref) ref.current = node;
            }}
            id={controlId}
            name={name}
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            autoCorrect="off"
            spellCheck={false}
            enterKeyHint="done"
            value={value}
            onChange={(event) => setValue(digits(event.currentTarget.value))}
            onPaste={paste}
            aria-describedby={describedBy}
            aria-invalid={invalid || undefined}
            required
          />
        </div>
      )}
    </Field>
  );
}
