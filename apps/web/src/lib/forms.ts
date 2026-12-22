"use client";

import { useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import type * as validation from "@/lib/validation";
import type * as z from "@/lib/zod";
import { apiFieldErrors } from "@/lib/api-errors";
import { ApiError, isTransientError, newIdempotencyKey } from "@/lib/bff/query";
import { translateOr } from "@/lib/i18n-dynamic";

/**
 * Native <form> + zod + the BFF (PRD §8: instant inline validation that says how to fix it).
 *
 * - Client validation: zod issue messages are keys under `validation.*`.
 * - Server validation (422): each `errors[].field` (dotted body path) is mapped to a form
 *   field and its `message_key` translated under `errors.field.*`; unknown keys fall back to
 *   a generic "check this field" message. Anything not mapped shows in the form's alert.
 * - One Idempotency-Key per form "intent": a retry of the same values after a network error
 *   reuses it; a successful submit, or a retry with changed values, starts a new one (docs/09
 *   §2: the API refuses a key reused with another body, 422 `idempotency_key_reused`).
 * - A submit while the previous one is still running is ignored (double Enter or click).
 */

export type FieldErrors = Record<string, string>;

/** All string values of a form (files and repeated names are ignored). */
export function formValues(form: HTMLFormElement | FormData): Record<string, string> {
  const data = form instanceof FormData ? form : new FormData(form);
  const out: Record<string, string> = {};
  for (const [name, value] of data.entries()) {
    if (typeof value === "string" && !(name in out)) out[name] = value;
  }
  return out;
}

/** All values of a repeated field (checkbox groups, multi-selects). */
export function formList(form: HTMLFormElement | FormData, name: string): string[] {
  const data = form instanceof FormData ? form : new FormData(form);
  return data.getAll(name).filter((value): value is string => typeof value === "string");
}

/** zod issues → { field: validation key }. The first issue per field wins. */
export function zodErrorKeys(error: z.ZodError): Record<string, string> {
  const out: Record<string, string> = {};
  for (const issue of error.issues) {
    const field = issue.path.map(String).join(".") || "form";
    if (!(field in out)) out[field] = issue.message;
  }
  return out;
}

/** A stable text form of the parsed values; files count by name, size and date. */
export function intentSignature(data: unknown): string {
  try {
    return JSON.stringify(data, (_key, value: unknown) =>
      typeof File !== "undefined" && value instanceof File
        ? { file: value.name, size: value.size, modified: value.lastModified }
        : value,
    );
  } catch {
    // Not serialisable: treat every attempt as new (a fresh key is always safe).
    return newIdempotencyKey();
  }
}

/**
 * The API kept nothing for this key, so the next try may start afresh: any 4xx except 409
 * `idempotency_in_progress`, which means the first try with this key is still running (after a
 * lost answer, e.g. a 502). A new key then would let a second record through (docs/09 §2).
 */
function keyIsSpent(error: unknown): boolean {
  return (
    error instanceof ApiError && error.status < 500 && error.code !== "idempotency_in_progress"
  );
}

export interface IntentKey {
  /** The key to send `body` with: the same key while the same values are tried again. */
  next: (body: unknown) => string;
  /** The request succeeded: the next submit is a new intent. */
  succeeded: () => void;
  /** The request failed: a 4xx means the API kept nothing, so the next try starts afresh. */
  failed: (error: unknown) => void;
}

/**
 * One Idempotency-Key per user intent for screens that call the API without `useApiForm`
 * (docs/09 §2; WD-02): a retry of the same values after a network error or 5xx (the answer
 * may have been lost after the API saved) reuses the key, so the API replays instead of
 * creating a second record; success, a 4xx or changed values start a new key.
 */
export function useIntentKey(): IntentKey {
  const keyRef = useRef<string>("");
  const sentRef = useRef<string | null>(null);
  return useMemo(
    () => ({
      next: (body: unknown) => {
        const signature = intentSignature(body);
        if (!keyRef.current || (sentRef.current !== null && sentRef.current !== signature)) {
          keyRef.current = newIdempotencyKey();
        }
        sentRef.current = signature;
        return keyRef.current;
      },
      succeeded: () => {
        keyRef.current = "";
        sentRef.current = null;
      },
      failed: (error: unknown) => {
        if (keyIsSpent(error)) {
          keyRef.current = "";
          sentRef.current = null;
        }
      },
    }),
    [],
  );
}

/**
 * Moves the cursor once the page is drawn again, unless the person moved it first. A busy office PC
 * draws the next frame late; without this check the cursor then jumped out of the field they had gone
 * on to, and the rest of the word went into another one (FR-QA5-008).
 */
export function focusOnceDrawn(target: () => HTMLElement | null | undefined): void {
  const before = document.activeElement;
  requestAnimationFrame(() => {
    const now = document.activeElement;
    if (now !== before && now !== document.body) return;
    target()?.focus();
  });
}

export type Zod = typeof z;
/** The building blocks of `lib/validation`, which need zod themselves. */
export type Validation = typeof validation;

/**
 * A form's rules: the zod schema, or a function that makes it. With `(z) => z.object({ … })` the
 * validation library (34 KB) is fetched when the form is opened instead of with the page: most
 * pages carry dialogs that are opened now and then, or never by this person (FR-SHW-061). The
 * function may also fetch a schema kept in a file of its own (`() => import("./schemas")…`).
 */
export type SchemaSource<TSchema> =
  TSchema | ((z: Zod, v: Validation) => TSchema | Promise<TSchema>);

let kit: readonly [Zod, Validation] | null = null;
/** Once per page; a failed fetch is asked for again by the next form that needs it. */
async function loadKit(): Promise<readonly [Zod, Validation]> {
  kit ??= await Promise.all([import("@/lib/zod"), import("@/lib/validation")]);
  return kit;
}

/** Rules on their way longer than this show as "Working…". */
const RULES_WAIT_MS = 150;

export interface ApiFormOptions<TSchema extends z.ZodType, TResult> {
  schema: SchemaSource<TSchema>;
  /** The form is the page, not a dialog: fetch the rules as soon as the page is there. */
  prepareOnMount?: boolean;
  /** Extra values not held in named inputs (e.g. checkbox lists). */
  extra?: (form: HTMLFormElement) => Record<string, unknown>;
  submit: (data: z.output<TSchema>, idempotencyKey: string) => Promise<TResult>;
  /** Server field path → form field name (default: the last path segment). */
  fieldMap?: (serverField: string) => string | undefined;
  invalidate?: readonly QueryKey[];
  onSuccess?: (result: TResult, form: HTMLFormElement) => void;
  /** Fields that failed validation (client or server), e.g. to move a wizard to that step. */
  onInvalid?: (fields: string[]) => void;
  /**
   * Focus the first invalid field after a failed client check (default). Forms with an
   * `ErrorSummary` pass `false`: the summary takes focus instead (docs/17 §4.4).
   */
  focusInvalid?: boolean;
}

export interface ApiFormState<TResult> {
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  errors: FieldErrors;
  /** Error for the form-level alert (not shown when every problem maps to a field). */
  error: unknown;
  pending: boolean;
  result: TResult | undefined;
  reset: () => void;
  /** Fetch the rules now (a dialog that opens), so they are there before the first submit. */
  prepare: () => void;
}

export function useApiForm<TSchema extends z.ZodType, TResult>(
  options: ApiFormOptions<TSchema, TResult>,
): ApiFormState<TResult> {
  const tv = useTranslations("validation");
  const tf = useTranslations("errors.field");
  const queryClient = useQueryClient();
  const [errors, setErrors] = useState<FieldErrors>({});
  const [error, setError] = useState<unknown>(undefined);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<TResult | undefined>(undefined);
  const keyRef = useRef<string>("");
  /** The values the current key was last sent with (a changed body needs a new key). */
  const sentRef = useRef<string | null>(null);
  /** Synchronous guard: React state is too late for a second Enter in the same frame. */
  const busyRef = useRef(false);

  const translateClient = useCallback((key: string) => translateOr(tv, key, "invalid"), [tv]);
  const translateServer = useCallback((key: string) => translateOr(tf, key, "invalid"), [tf]);

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busyRef.current) return;
    const form = event.currentTarget;
    const opts = options;
    if (!keyRef.current) keyRef.current = newIdempotencyKey();
    const raw = { ...formValues(form), ...(opts.extra?.(form) ?? {}) };
    const source = opts.schema;
    if (typeof source !== "function") {
      check(form, opts, raw, source);
      return;
    }
    const known = kit ? source(...kit) : loadKit().then((loaded) => source(...loaded));
    if (!(known instanceof Promise)) {
      check(form, opts, raw, known);
      return;
    }
    // What was typed is read above and stays in the form if the rules do not come.
    busyRef.current = true;
    const slow = setTimeout(() => setPending(true), RULES_WAIT_MS);
    const arrived = () => {
      clearTimeout(slow);
      busyRef.current = false;
      setPending(false);
    };
    known.then(
      (schema) => {
        arrived();
        check(form, opts, raw, schema);
      },
      (failure: unknown) => {
        arrived();
        setError(failure);
      },
    );
  };

  const check = (
    form: HTMLFormElement,
    opts: ApiFormOptions<TSchema, TResult>,
    raw: Record<string, unknown>,
    schema: TSchema,
  ) => {
    const parsed = schema.safeParse(raw);
    if (!parsed.success) {
      const keys = zodErrorKeys(parsed.error);
      setErrors(Object.fromEntries(Object.entries(keys).map(([f, k]) => [f, translateClient(k)])));
      setError(undefined);
      opts.onInvalid?.(Object.keys(keys));
      if (opts.focusInvalid === false) return;
      const first = form.querySelector<HTMLElement>("[aria-invalid='true']");
      focusOnceDrawn(() => form.querySelector<HTMLElement>("[aria-invalid='true']") ?? first);
      return;
    }
    setErrors({});
    setError(undefined);
    setPending(true);
    busyRef.current = true;
    const body = intentSignature(parsed.data);
    if (sentRef.current !== null && sentRef.current !== body) {
      keyRef.current = newIdempotencyKey();
    }
    sentRef.current = body;
    opts
      .submit(parsed.data, keyRef.current)
      .then(async (value) => {
        keyRef.current = newIdempotencyKey();
        sentRef.current = null;
        setResult(value);
        await Promise.all(
          (opts.invalidate ?? []).map((queryKey) => queryClient.invalidateQueries({ queryKey })),
        );
        opts.onSuccess?.(value, form);
      })
      .catch((failure: unknown) => {
        const fields = apiFieldErrors(failure);
        const mapped: FieldErrors = {};
        let unmapped = fields.length === 0;
        for (const { field, key } of fields) {
          const name = opts.fieldMap ? opts.fieldMap(field) : field.split(".").pop();
          if (name && form.elements.namedItem(name)) {
            if (!(name in mapped)) mapped[name] = translateServer(key);
          } else {
            unmapped = true;
          }
        }
        setErrors(mapped);
        if (Object.keys(mapped).length > 0) opts.onInvalid?.(Object.keys(mapped));
        // A 4xx means "don't retry with the same key", unless the first try still runs.
        if (keyIsSpent(failure)) {
          keyRef.current = newIdempotencyKey();
          sentRef.current = null;
        }
        setError(unmapped || !(failure instanceof ApiError) ? failure : undefined);
        // FR-PHN-004: the answer may have been lost after the school saved. Read again, so
        // the page behind the form shows what the school has (a request already approved).
        if (isTransientError(failure)) {
          for (const queryKey of opts.invalidate ?? []) {
            void queryClient.invalidateQueries({ queryKey });
          }
        }
      })
      .finally(() => {
        busyRef.current = false;
        setPending(false);
      });
  };

  const reset = useCallback(() => {
    setErrors({});
    setError(undefined);
    setResult(undefined);
    keyRef.current = newIdempotencyKey();
    sentRef.current = null;
  }, []);

  const prepare = () => {
    const source = options.schema;
    if (typeof source !== "function") return;
    // A failure is told at the submit, which asks again.
    loadKit()
      .then((loaded) => source(...loaded))
      .catch(() => undefined);
  };

  // A form that is the page itself: fetch the rules once the page is there.
  const { prepareOnMount = false } = options;
  const prepareRef = useRef(prepare);
  useEffect(() => {
    if (prepareOnMount) prepareRef.current();
  }, [prepareOnMount]);

  return { onSubmit, errors, error, pending, result, reset, prepare };
}
