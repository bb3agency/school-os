"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useSyncExternalStore, type MouseEvent } from "react";
import { cn } from "@/lib/cn";

export interface SummaryError {
  /** The id of the field to fix (its `<input id>`). */
  fieldId: string;
  /** The same message as under the field: what is wrong and how to fix it. */
  message: string;
}

/** Messages that only make sense beside their field: "Fill in this field." */
const GENERIC = ["required", "chooseOption", "tooLong", "tooShort", "invalid"] as const;

/** What the field is called on the screen: its label, or the element it is labelled by. */
function nameOfField(fieldId: string): string {
  const field = document.getElementById(fieldId);
  if (!field) return "";
  const group = field.closest("fieldset")?.querySelector("legend");
  const type = field.getAttribute("type");
  const label =
    (type === "checkbox" || type === "radio" ? group : null) ??
    ("labels" in field ? (field as HTMLInputElement).labels?.[0] : null) ??
    document.getElementById(field.getAttribute("aria-labelledby")?.split(" ")[0] ?? "");
  return (label?.textContent ?? field.getAttribute("aria-label") ?? "").trim();
}

const never = () => () => undefined;

/** "Title: Fill in this field." The form is on the page before its summary is. */
function NamedError({ fieldId, message }: SummaryError) {
  const t = useTranslations("ui.errorSummary");
  const field = useSyncExternalStore(
    never,
    () => nameOfField(fieldId),
    () => "",
  );
  return field ? t("ofField", { field, message }) : message;
}

/**
 * GOV.UK-style error summary (docs/17 §4.4): shown at the top of a form after a submit that
 * failed validation, it takes focus (so screen readers read it and the page scrolls to it)
 * and lists every problem as a link that moves focus to that field. Each field still shows
 * its own message under it (`Field`). A message that does not say which field it is about
 * ("Fill in this field.") gets the field's label in front. Render it only when there are errors, and re-render it
 * with a new `attempt` on every failed submit so focus moves again.
 */
export function ErrorSummary({
  errors,
  title,
  attempt = 0,
  className,
}: {
  errors: readonly SummaryError[];
  /** Defaults to "There is a problem". */
  title?: string;
  /** Increase on each failed submit so the summary takes focus again. */
  attempt?: number;
  className?: string;
}) {
  const t = useTranslations("ui.errorSummary");
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const tv = useTranslations("validation");
  const generic: readonly string[] = GENERIC.map((key) => tv(key));

  useEffect(() => {
    if (errors.length > 0) ref.current?.focus();
  }, [attempt, errors.length]);

  if (errors.length === 0) return null;

  const jump = (event: MouseEvent<HTMLAnchorElement>, fieldId: string) => {
    const field = document.getElementById(fieldId);
    if (!field) return;
    event.preventDefault();
    // The label is above the field: bring it into view, then focus without a second jump.
    const label = "labels" in field ? (field as HTMLInputElement).labels?.[0] : null;
    (label ?? field).scrollIntoView?.({ block: "start" });
    field.focus({ preventScroll: true });
  };

  return (
    <div
      ref={ref}
      role="alert"
      tabIndex={-1}
      aria-labelledby={titleId}
      className={cn(
        "rounded-lg border-2 border-danger bg-surface p-4 focus:outline-3 focus:outline-offset-2 focus:outline-focus",
        className,
      )}
    >
      <h2 id={titleId} className="text-lg font-semibold text-ink">
        {title ?? t("title")}
      </h2>
      <ul className="mt-2 list-none space-y-1.5">
        {/* One field can carry more than one problem: the key is the line, not the field. */}
        {errors.map((error, index) => (
          <li key={`${index}-${error.fieldId}`}>
            <a
              href={`#${error.fieldId}`}
              onClick={(event) => jump(event, error.fieldId)}
              className="font-semibold text-danger underline underline-offset-4 hover:no-underline"
            >
              {generic.includes(error.message) ? <NamedError {...error} /> : error.message}
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * For forms whose fields get generated ids (dialogs, shared field sets): the id of each named
 * field in `form`, read when a submit fails (`useApiForm` `onInvalid`). A checkbox group or a
 * radio group links to its first box. A field without an id is left out.
 */
export function fieldIdsByName(
  form: HTMLFormElement | null,
  names: readonly string[],
): Record<string, string> {
  const out: Record<string, string> = {};
  if (!form) return out;
  for (const name of names) {
    const item = form.elements.namedItem(name);
    const element = item instanceof RadioNodeList ? item[0] : item;
    if (!(element instanceof HTMLElement)) continue;
    // A chooser's hidden value (components/form) names the control a person can reach.
    const id = element.dataset.control ?? element.id;
    if (id) out[name] = id;
  }
  return out;
}

/**
 * The summary lines for `errors` (field name → message) in form order, each linked through
 * `ids` (field name → input id). A field whose id is unknown, or shared with an earlier
 * line, is left out of the summary; its message still shows under the field.
 */
export function summaryFor(
  errors: Readonly<Record<string, string>>,
  ids: Readonly<Record<string, string>>,
): SummaryError[] {
  const seen = new Set<string>();
  const out: SummaryError[] = [];
  for (const [name, message] of Object.entries(errors)) {
    const fieldId = ids[name];
    if (!fieldId || !message || seen.has(fieldId)) continue;
    seen.add(fieldId);
    out.push({ fieldId, message });
  }
  return out;
}
