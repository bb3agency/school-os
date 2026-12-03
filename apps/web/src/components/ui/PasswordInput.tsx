"use client";

import { useTranslations } from "next-intl";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentProps,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
} from "react";
import { cn } from "@/lib/cn";
import { Icon } from "./Icon";
import { controlClasses, Field } from "./Input";

/** The server's minimum (`app/identity/password_screen.yaml`). It decides; this only advises. */
const MIN_LENGTH = 12;

type Advice = { key: "more"; count: number } | { key: "digits" | "repeats" | "good" };

/** What to do next with a new password, in words; never a score or a coloured bar. */
export function passwordAdvice(value: string): Advice | null {
  const length = [...value].length;
  if (length === 0) return null;
  if (length < MIN_LENGTH) return { key: "more", count: MIN_LENGTH - length };
  if (/^\d+$/.test(value)) return { key: "digits" };
  if (new Set(value.toLowerCase()).size < 5) return { key: "repeats" };
  return { key: "good" };
}

/**
 * The one password box of SchoolOS (docs/17 §4.4): sign-in, a new password, "Confirm it's you".
 *
 * - "Show" at its end, because a mistyped password is the commonest reason a sign-in fails and on
 *   a shared PC the person decides when it may be seen. The button says what it does next (Show,
 *   Hide) and the change is announced. Showing keeps the caret where it was; sending the form
 *   hides the password again, so a refused form never leaves it on the screen.
 * - A shown password is an ordinary text box to the browser, so spell check (which can send text
 *   away), auto-correct and auto-capitals are always off.
 * - "Caps Lock is on" while it is.
 * - `advice` (new passwords): one line that says what is still missing.
 *
 * Always give `autoComplete` ("current-password" or "new-password") so password managers know
 * which it is; paste is never blocked.
 */
export function PasswordInput({
  label,
  hint,
  error,
  id,
  className,
  advice = false,
  ref,
  ...props
}: Omit<ComponentProps<"input">, "id" | "type" | "children" | "ref"> & {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  id?: string;
  autoComplete: "current-password" | "new-password";
  /** A new password: say what is still missing while it is typed. */
  advice?: boolean;
  ref?: Ref<HTMLInputElement>;
}) {
  const t = useTranslations("common.password");
  const [shown, setShown] = useState<boolean | null>(null);
  const [capsLock, setCapsLock] = useState(false);
  const [value, setValue] = useState("");
  const input = useRef<HTMLInputElement | null>(null);
  const caret = useRef<{ start: number; end: number } | null>(null);
  const adviceId = useId();

  useLayoutEffect(() => {
    const at = caret.current;
    caret.current = null;
    if (at) input.current?.setSelectionRange(at.start, at.end);
  }, [shown]);

  useEffect(() => {
    const form = input.current?.form;
    const hide = () => setShown((now) => (now ? false : now));
    form?.addEventListener("submit", hide);
    return () => form?.removeEventListener("submit", hide);
  }, []);

  function toggle() {
    const node = input.current;
    if (node) {
      const end = node.value.length;
      caret.current = { start: node.selectionStart ?? end, end: node.selectionEnd ?? end };
    }
    setShown((now) => !now);
  }

  const watchCapsLock = (event: KeyboardEvent<HTMLInputElement>) =>
    setCapsLock(event.getModifierState("CapsLock"));
  const next = advice && !error ? passwordAdvice(value) : null;
  return (
    <Field label={label} hint={hint} error={error} id={id} className={className}>
      {({ id: controlId, describedBy, invalid }) => (
        <>
          <div className="relative">
            <input
              {...props}
              ref={(node) => {
                input.current = node;
                if (typeof ref === "function") ref(node);
                else if (ref) ref.current = node;
              }}
              id={controlId}
              type={shown ? "text" : "password"}
              aria-describedby={
                [describedBy, next ? adviceId : ""].filter(Boolean).join(" ") || undefined
              }
              aria-invalid={invalid || undefined}
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              onKeyDown={watchCapsLock}
              onKeyUp={watchCapsLock}
              onBlur={() => setCapsLock(false)}
              onInput={(event) => setValue(event.currentTarget.value)}
              className={cn(controlClasses, "min-h-11 pr-18")}
            />
            <button
              type="button"
              aria-label={t(shown ? "hideLabel" : "showLabel")}
              // The press keeps the caret in the box; the keyboard still reaches the button.
              onMouseDown={(event) => event.preventDefault()}
              onClick={toggle}
              className="absolute inset-y-1 right-1 min-w-14 rounded-sm px-2 text-sm font-semibold text-primary hover:bg-primary-soft"
            >
              {shown ? t("hide") : t("show")}
            </button>
          </div>
          <span role="status" className="sr-only">
            {shown === null ? "" : t(shown ? "nowShown" : "nowHidden")}
          </span>
          {capsLock ? (
            <p role="status" className="flex items-center gap-1.5 text-sm text-warning-ink">
              <Icon name="alert" className="size-4 shrink-0" />
              {t("capsLock")}
            </p>
          ) : null}
          {next ? (
            <p
              id={adviceId}
              className={cn(
                "flex items-center gap-1.5 text-sm",
                next.key === "good" ? "text-success-ink" : "text-ink-muted",
              )}
            >
              {next.key === "good" ? <Icon name="check" className="size-4 shrink-0" /> : null}
              {next.key === "more"
                ? t("advice.more", { count: next.count })
                : t(`advice.${next.key}`)}
            </p>
          ) : null}
        </>
      )}
    </Field>
  );
}
