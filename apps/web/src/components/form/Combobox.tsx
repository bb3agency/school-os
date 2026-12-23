"use client";

/*
 * One choice from a long list, found by typing. Idea and behaviour after Arc's `combobox`
 * (uiarc.dev, MIT, ./LICENSE-arc), rewritten for SchoolOS: server search with a pause, late
 * answers dropped, a cap on the rows drawn, form value, reset and tokens of its own.
 */

import { useTranslations } from "next-intl";
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
} from "react";
import { Spinner } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { Field, controlClasses } from "@/components/ui/Input";
import { cn } from "@/lib/cn";
import { FormValue, setInputValue, useFormReset } from "./form-value";
import { MAX_SHOWN, foldText, matchOptions, type ChoiceOption } from "./options";
import { panelClasses, usePanelPlacement } from "./panel";

const SEARCH_PAUSE_MS = 200;

/** A server search that returns only its first matches says whether there are more. */
export interface SearchAnswer<T> {
  rows: readonly T[];
  more: boolean;
}

interface CommonProps<T extends ChoiceOption> {
  label: string;
  hint?: ReactNode;
  error?: ReactNode;
  id?: string | undefined;
  placeholder?: string;
  /** Names the list ("Matching students"); the label when omitted. */
  listLabel?: string;
  disabled?: boolean;
  maxLength?: number;
  /** Nothing matches: say what to try ("Check the spelling or the admission number."). */
  emptyText?: ReactNode;
  /** While the server searches. */
  loadingText?: ReactNode;
  /** How a failed server search is shown (an `ApiErrorAlert`). */
  renderError?: (error: unknown) => ReactNode;
  inputRef?: Ref<HTMLInputElement>;
  className?: string | undefined;
  /** The choices, when the page has them all (classes, staff). Filtered here. */
  options?: readonly T[];
  /**
   * Server search, when the list is too long to load (students). Called after a short pause
   * with at least `minChars` letters; a late answer to older text is dropped. Put the text in a
   * POST body, never in a URL (SEC-008).
   */
  search?: (query: string) => Promise<readonly T[] | SearchAnswer<T>>;
  minChars?: number;
}

interface ValueProps<T extends ChoiceOption> extends CommonProps<T> {
  onPick?: never;
  /** Form field name: the chosen option's `value` is submitted, "" when nothing is chosen. */
  name?: string;
  value?: string;
  defaultValue?: string;
  /** Label of the starting value when `options` does not hold it (server search). */
  defaultLabel?: string;
  onValueChange?: (value: string, option: T | null) => void;
  /** No empty choice: leaving the box empty puts the last choice back. */
  required?: boolean;
}

interface ActionProps<T extends ChoiceOption> extends CommonProps<T> {
  /**
   * "Find one and go on" (the fee counter): a choice calls this and empties the box, ready for
   * the next search. Enter never submits the form around it.
   */
  onPick: (option: T) => void;
  name?: never;
  value?: never;
  defaultValue?: never;
  defaultLabel?: never;
  onValueChange?: never;
  required?: never;
}

export type ComboboxProps<T extends ChoiceOption> = ValueProps<T> | ActionProps<T>;

/**
 * One choice from a list too long to scan: staff, sections, fee heads, students. Use
 * `SelectField` up to about 12 options (it is native, and better on phones), `ChoiceCards` when
 * each option needs a sentence, this from there on.
 *
 * ```tsx
 * <Combobox name="assigned_membership_id" label={t("assigned")} options={staff} />
 * <Combobox label={t("find")} search={findStudents} onPick={openAccount} />
 * ```
 *
 * WAI-ARIA combobox with a listbox: focus stays in the box; typing filters, Up and Down move,
 * Page Up and Page Down move ten, Enter chooses, Escape closes and puts the chosen text back,
 * Tab moves on. A click or Down opens the whole list; tabbing through a form opens nothing.
 * Text that is not a choice is never kept, so a form cannot submit a name nobody picked.
 */
export function Combobox<T extends ChoiceOption>({
  label,
  hint,
  error,
  id,
  placeholder,
  listLabel,
  disabled = false,
  maxLength = 100,
  emptyText,
  loadingText,
  renderError,
  inputRef,
  className,
  options,
  search,
  minChars = 2,
  onPick,
  name,
  value: valueProp,
  defaultValue = "",
  defaultLabel,
  onValueChange,
  required = false,
}: ComboboxProps<T>) {
  const t = useTranslations("formKit.choose");
  const generated = useId();
  const controlId = id ?? `combobox-${generated}`;
  const listId = `${controlId}-list`;
  const carrier = useRef<HTMLInputElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);

  const [inner, setInner] = useState(defaultValue);
  const value = valueProp ?? inner;
  const [picked, setPicked] = useState<T | null>(null);
  /** What is typed; null while the box shows the choice. */
  const [typed, setTyped] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [found, setFound] = useState<(SearchAnswer<T> & { query: string }) | null>(null);
  const [failure, setFailure] = useState<{ query: string; error: unknown } | null>(null);

  const chosen =
    value === ""
      ? null
      : (options?.find((option) => option.value === value) ??
        (picked?.value === value ? picked : null));
  const chosenLabel =
    value === "" ? "" : (chosen?.label ?? (value === defaultValue ? (defaultLabel ?? "") : ""));

  const query = (typed ?? "").trim();
  const asks = search !== undefined && query.length >= minChars;

  // The latest closure, without restarting the pause whenever the caller renders.
  const searchRef = useRef(search);
  useEffect(() => {
    searchRef.current = search;
  });
  useEffect(() => {
    if (!asks) return;
    let stale = false;
    const timer = window.setTimeout(() => {
      searchRef
        .current?.(query)
        .then((answer) => {
          if (stale) return;
          setFound({ query, ...("rows" in answer ? answer : { rows: answer, more: false }) });
          setFailure(null);
          setActive(0);
        })
        .catch((problem: unknown) => {
          if (!stale) setFailure({ query, error: problem });
        });
    }, SEARCH_PAUSE_MS);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [asks, query]);

  const matches = useMemo(() => (options ? matchOptions(options, query) : []), [options, query]);
  const answered = asks && found?.query === query ? found.rows : null;
  const failed = asks && failure?.query === query && answered === null ? failure : null;
  const searching = asks && answered === null && failed === null;
  const rows: readonly T[] = search ? (answered ?? []) : matches;
  const shown = rows.slice(0, MAX_SHOWN);
  const hidden = rows.length - shown.length;
  // FR-DDA-352: the server held some back; the person must not take these for all there are.
  const cut = answered !== null && found !== null && found.more;
  const listOpen = open && shown.length > 0;
  const nothing = open && shown.length === 0 && (search ? answered !== null : true);
  const waiting = open && searching;
  const current = Math.max(0, Math.min(active, shown.length - 1));

  usePanelPlacement(panel, listOpen || nothing || waiting, shown.length);
  // The active row stays in view while the arrows move through a long list.
  useEffect(() => {
    if (!listOpen) return;
    list.current
      ?.querySelector<HTMLElement>("[aria-selected='true']")
      ?.scrollIntoView?.({ block: "nearest" });
  }, [listOpen, current]);

  useFormReset(carrier, (initial) => {
    setInner(initial);
    setPicked(null);
    setTyped(null);
    setOpen(false);
  });
  // Controlled: the submitted value follows the caller's.
  useEffect(() => {
    if (valueProp !== undefined && carrier.current) carrier.current.value = valueProp;
  }, [valueProp]);

  function show() {
    if (disabled || open) return;
    const at = typed === null ? matches.findIndex((option) => option.value === value) : 0;
    setActive(Math.min(Math.max(at, 0), MAX_SHOWN - 1));
    setOpen(true);
  }

  function choose(option: T | null) {
    if (option?.disabled) return;
    setOpen(false);
    setTyped(null);
    setFound(null);
    if (onPick) {
      if (option) onPick(option);
      return;
    }
    const next = option?.value ?? "";
    setPicked(option);
    setInner(next);
    setInputValue(carrier.current, next);
    if (next !== value) onValueChange?.(next, option);
  }

  /** Leaving the box: an exact name counts as chosen, an emptied box clears, the rest goes. */
  function settle() {
    setOpen(false);
    if (onPick || typed === null) return;
    const text = foldText(query);
    const exact = text
      ? rows.filter((option) => !option.disabled && foldText(option.label) === text)
      : [];
    if (exact.length === 1 && exact[0]) choose(exact[0]);
    else if (!text && !required && value !== "") choose(null);
    else setTyped(null);
  }

  function move(by: number) {
    // Arrows wrap around; Page Up and Page Down stop at the ends. Disabled rows are passed over.
    const wraps = Math.abs(by) === 1;
    const last = shown.length - 1;
    let next = wraps
      ? (current + by + shown.length) % shown.length
      : Math.min(Math.max(current + by, 0), last);
    for (let tries = 0; tries < shown.length && shown[next]?.disabled; tries += 1) {
      next = (next + Math.sign(by) + shown.length) % shown.length;
    }
    if (!shown[next]?.disabled) setActive(next);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    // Typing Telugu through an input method: these keys belong to it.
    if (event.nativeEvent.isComposing) return;
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp":
        if (!open) {
          event.preventDefault();
          show();
        } else if (listOpen) {
          event.preventDefault();
          move(event.key === "ArrowDown" ? 1 : -1);
        }
        break;
      case "PageDown":
      case "PageUp":
        if (listOpen) {
          event.preventDefault();
          move(event.key === "PageDown" ? 10 : -10);
        }
        break;
      case "Enter":
        // Ctrl+Enter is the page's ("Save"); a closed field's Enter submits its form as usual.
        if (event.ctrlKey || event.metaKey) return;
        if (listOpen) {
          event.preventDefault();
          choose(shown[current] ?? null);
        } else if (onPick || open) {
          event.preventDefault();
        }
        break;
      case "Escape":
        if (open || typed) {
          // Only this layer: the dialog around it stays open.
          event.preventDefault();
          event.stopPropagation();
          setOpen(false);
          setTyped(null);
        }
        break;
      default:
    }
  }

  const clearable = !onPick && !required && value !== "" && !disabled;
  return (
    <Field label={label} hint={hint} error={error} id={controlId} className={className}>
      {({ describedBy, invalid }) => (
        <>
          <div className="relative">
            <FormValue
              ref={carrier}
              name={name}
              controlId={controlId}
              defaultValue={value}
              disabled={disabled}
            />
            {onPick ? (
              <Icon
                name="search"
                className="pointer-events-none absolute start-3 top-1/2 size-4.5 -translate-y-1/2 text-ink-muted"
              />
            ) : null}
            <input
              ref={inputRef}
              id={controlId}
              type="text"
              role="combobox"
              aria-expanded={listOpen}
              aria-controls={listId}
              aria-autocomplete="list"
              aria-activedescendant={listOpen ? `${controlId}-opt-${current}` : undefined}
              aria-describedby={describedBy}
              aria-invalid={invalid || undefined}
              aria-required={required || undefined}
              autoComplete="off"
              spellCheck={false}
              disabled={disabled}
              maxLength={maxLength}
              placeholder={placeholder}
              className={cn(
                controlClasses,
                "min-h-10 text-ellipsis pointer-coarse:min-h-11",
                onPick ? "ps-10 pe-10" : clearable ? "pe-10 pointer-coarse:pe-12" : "pe-10",
              )}
              value={typed ?? chosenLabel}
              onChange={(event) => {
                setTyped(event.target.value);
                setActive(0);
                setOpen(true);
              }}
              onFocus={(event) => {
                // The choice is selected, so typing replaces it.
                if (typed === null) event.currentTarget.select();
              }}
              onClick={() => {
                if (!search) show();
              }}
              onBlur={settle}
              onKeyDown={onKeyDown}
            />
            {waiting ? (
              <Spinner className="pointer-events-none absolute end-3 top-3 text-ink-muted" />
            ) : clearable ? (
              // Mouse and touch only; with the keyboard, empty the box and move on.
              <button
                type="button"
                tabIndex={-1}
                aria-label={t("clear")}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => choose(null)}
                className="absolute end-1 top-1/2 inline-flex size-8 -translate-y-1/2 items-center justify-center rounded-md text-ink-muted hover:bg-surface-sunken hover:text-ink pointer-coarse:end-0 pointer-coarse:size-11"
              >
                <Icon name="close" className="size-4" />
              </button>
            ) : onPick ? null : (
              <Icon
                name="chevronDown"
                className="pointer-events-none absolute end-3 top-1/2 size-4 -translate-y-1/2 text-ink-muted"
              />
            )}
            <div
              ref={panel}
              hidden={!listOpen && !nothing && !waiting}
              className={cn(panelClasses, "w-full p-1")}
            >
              <div
                ref={list}
                id={listId}
                role="listbox"
                aria-label={listLabel ?? label}
                hidden={!listOpen}
                className="max-h-72 overflow-y-auto overscroll-contain"
              >
                {listOpen
                  ? shown.map((option, index) => (
                      <div
                        key={option.value}
                        id={`${controlId}-opt-${index}`}
                        role="option"
                        tabIndex={-1}
                        aria-selected={index === current}
                        aria-disabled={option.disabled || undefined}
                        // Focus stays in the box, where the keyboard chooses (aria-activedescendant).
                        onMouseDown={(event) => {
                          event.preventDefault();
                          if (event.button === 0) choose(option);
                        }}
                        className={cn(
                          "flex min-h-9 cursor-pointer items-center justify-between gap-x-4 rounded-md px-3 py-1.5 text-sm pointer-coarse:min-h-11",
                          "aria-disabled:cursor-not-allowed aria-disabled:opacity-60",
                          index === current ? "bg-accent-soft" : "hover:bg-surface-muted",
                        )}
                      >
                        <span className="min-w-0 break-anywhere text-ink">
                          <span className={option.description ? "font-semibold" : undefined}>
                            {option.label}
                          </span>
                          {option.description ? (
                            <span className="text-ink-muted"> {option.description}</span>
                          ) : null}
                        </span>
                        {option.meta}
                        {!onPick && option.value === value ? (
                          <span className="shrink-0">
                            <Icon name="check" className="size-4 text-accent" />
                            <span className="sr-only">{t("chosen")}</span>
                          </span>
                        ) : null}
                      </div>
                    ))
                  : null}
              </div>
              {listOpen && hidden > 0 ? (
                <p className="num border-t border-border px-3 pt-2 pb-1 text-xs text-ink-muted">
                  {t("more", { shown: shown.length, total: rows.length })}
                </p>
              ) : listOpen && cut ? (
                <p className="num border-t border-border px-3 pt-2 pb-1 text-xs text-ink-muted">
                  {t("cut", { shown: shown.length })}
                </p>
              ) : null}
              {waiting ? (
                <p className="px-3 py-2 text-sm text-ink-muted">{loadingText ?? t("searching")}</p>
              ) : null}
              {nothing ? (
                <p role="status" className="px-3 py-2 text-sm text-ink-muted">
                  {emptyText ?? t("nothing")}
                </p>
              ) : null}
            </div>
            {/* Inside the box: after it, it would push this field 4px above its neighbours. */}
            <span role="status" className="sr-only">
              {listOpen ? t("results", { count: rows.length }) : ""}
            </span>
          </div>
          {failed && renderError ? renderError(failed.error) : null}
        </>
      )}
    </Field>
  );
}
