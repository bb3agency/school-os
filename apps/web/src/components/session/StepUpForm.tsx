"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PasswordInput } from "@/components/ui/PasswordInput";
import { ApiError } from "@/lib/bff/query";
import {
  currentPath,
  defaultNavigate,
  forgetSessionInfo,
  loadSessionInfo,
  loginUrl,
  type Navigate,
} from "@/lib/bff/session-client";
import { stepUpUrl } from "@/lib/bff/step-up";
import { useApiForm } from "@/lib/forms";
import { textSchema } from "@/lib/text-schema";
import { SecondStep } from "./credentials";

export type StepUpKind = "staff" | "operator";
/** Who was signed in when the question was asked. */
export type Who = { person: string; name: string | null; tenant: string | null } | null;

/** People whose account has two-step sign-in on: asked for the code at once from then on. */
const needsCode = new Set<StepUpKind>();
/** Tests only. */
export function forgetCodeNeededForTesting(): void {
  needsCode.clear();
}

const passwordOnly = textSchema({ password: {} });
const withCode = textSchema({ password: {}, code: { trim: true } });

class SomeoneElseError extends Error {}

export async function signedInAs(kind: StepUpKind): Promise<Who> {
  try {
    const info = await loadSessionInfo(kind, { fresh: true });
    return info.authenticated
      ? { person: info.person, name: info.display_name, tenant: info.active_tenant_id }
      : null;
  } catch {
    return null;
  }
}

async function confirm(kind: StepUpKind, who: Who, values: object): Promise<true> {
  // Another tab may have signed in as someone else with the same browser: never confirm for them.
  // This also reads the CSRF token of the session as it is now.
  const info = await loadSessionInfo(kind, { fresh: true });
  if (!info.authenticated) throw new ApiError(401, "unauthenticated");
  // By person, not by name: two people of one office can have the same name.
  if (who && (info.person !== who.person || info.active_tenant_id !== who.tenant)) {
    throw new SomeoneElseError();
  }
  const response = await fetch(stepUpUrl(kind), {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    headers: {
      accept: "application/json",
      "content-type": "application/json",
      "x-csrf-token": info.csrf_token,
    },
    body: JSON.stringify(values),
  });
  if (response.ok) return true;
  const problem = (await response.json().catch(() => ({}))) as { code?: string };
  throw new ApiError(response.status, problem.code, problem);
}

/**
 * "Confirm it's you" (SEC-005, FR-ACC-036): the password again, and the code when the account has
 * two-step sign-in. Used by the dialog on the page (StepUpHost) and by the whole-page fallback.
 * The API only ever checks the password of the person who is signed in.
 */
export function StepUpForm({
  kind,
  who,
  onConfirmed,
  onSomeoneElse,
  cancel,
  navigate = defaultNavigate,
}: {
  kind: StepUpKind;
  who: Who;
  onConfirmed: () => void;
  /** A different person is signed in now: nothing is confirmed or retried for them. */
  onSomeoneElse: () => void;
  cancel?: ReactNode;
  navigate?: Navigate;
}) {
  const t = useTranslations("errors.stepUp");
  const [askCode, setAskCode] = useState(needsCode.has(kind));
  const passwordRef = useRef<HTMLInputElement>(null);
  // The password was right a moment ago: go straight to the code.
  const [askedNow, setAskedNow] = useState(false);
  const form = useApiForm({
    schema: askCode ? withCode : passwordOnly,
    submit: (values) =>
      confirm(kind, who, values).catch((error: unknown) => {
        if (error instanceof SomeoneElseError) onSomeoneElse();
        else if (error instanceof ApiError && error.status === 401) {
          navigate(loginUrl(kind, currentPath()));
        } else if (error instanceof ApiError && error.code === "code_required") {
          needsCode.add(kind);
          setAskCode(true);
          setAskedNow(true);
        }
        throw error;
      }),
    onSuccess: () => {
      // The session has a new id now; its CSRF token is read again for the next request.
      forgetSessionInfo(kind);
      onConfirmed();
    },
  });

  useEffect(() => {
    passwordRef.current?.focus();
  }, []);

  const code = form.error instanceof ApiError ? form.error.code : undefined;
  const retry = (form.error as ApiError | undefined)?.problem as
    { retry_after_s?: number } | undefined;
  const failed = form.error !== undefined && code !== "code_required";
  return (
    <form method="post" noValidate onSubmit={form.onSubmit} className="space-y-4">
      {failed ? (
        <Alert tone="danger" live>
          {code === "too_many_attempts"
            ? t("wait", { minutes: Math.max(1, Math.ceil((retry?.retry_after_s ?? 0) / 60)) })
            : form.error instanceof ApiError
              ? t("unavailable")
              : t("offline")}
        </Alert>
      ) : null}
      {who?.name ? (
        <p className="text-sm">
          {t("asWho", { name: who.name })} <span className="text-ink-muted">{t("notYou")}</span>
        </p>
      ) : null}
      <PasswordInput
        ref={passwordRef}
        label={t("password")}
        error={form.errors.password}
        name="password"
        autoComplete="current-password"
        maxLength={512}
        required
      />
      {askCode ? (
        <SecondStep
          error={code === "code_required" ? undefined : form.errors.code}
          focus={askedNow}
        />
      ) : null}
      <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4 max-sm:[&>*]:flex-1">
        {cancel}
        <Button type="submit" disabled={form.pending} loading={form.pending}>
          {form.pending ? t("checking") : t("confirm")}
        </Button>
      </div>
    </form>
  );
}
