"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button, type ButtonProps } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Input";
import { PasswordInput } from "@/components/ui/PasswordInput";
import { NewPasswordFields, newPasswordSchema, SecondStep } from "@/components/session/credentials";
import { Link } from "@/i18n/navigation";
import { useApiForm } from "@/lib/forms";
import { textSchema } from "@/lib/text-schema";
import type * as z from "@/lib/zod";
import { goTo, postSignIn, signInProblem, type Realm, type SignInProblem } from "./client";
import { SignInHeading } from "./SignInShell";

interface NextPage {
  next: string;
}

const linkClasses = "font-semibold text-primary underline underline-offset-4";

/** What went wrong, and what to do about it. Announced when it appears. */
export function SignInAlert({ problem }: { problem: SignInProblem | null }) {
  const t = useTranslations("signIn.errors");
  if (!problem) return null;
  const { code, retryAfterS } = problem;
  const seconds = retryAfterS > 0 && retryAfterS < 60;
  const wait = code === "too_many_attempts" && retryAfterS > 0;
  return (
    <Alert tone="danger" live>
      {wait
        ? seconds
          ? t("waitSeconds", { seconds: Math.ceil(retryAfterS) })
          : t("waitMinutes", { minutes: Math.ceil(retryAfterS / 60) })
        : t(code)}
    </Alert>
  );
}

/** The one button of a step: full width, and busy until the next page is there. */
const never = () => () => undefined;

/**
 * `waitForScripts`: for a form that only the page's scripts can send. A press before they arrive
 * would reload the page and empty it without a word; the button waits for them instead.
 */
export function SubmitButton({
  pending,
  waitForScripts = false,
  children,
  ...props
}: ButtonProps & { pending: boolean; waitForScripts?: boolean }) {
  const t = useTranslations("common");
  const ready = useSyncExternalStore(
    never,
    () => true,
    () => !waitForScripts,
  );
  return (
    <Button
      type="submit"
      size="lg"
      className="w-full"
      disabled={pending || !ready}
      loading={pending}
      {...props}
    >
      {pending ? t("working") : children}
    </Button>
  );
}

/** A form of one sign-in step: posts, and goes where the answer says. */
export function useStepForm<T extends z.ZodType>(
  schema: T,
  path: string,
  realm: Realm,
  extra: Record<string, unknown> = {},
) {
  const [leaving, setLeaving] = useState(false);
  const form = useApiForm({
    schema,
    submit: (data) =>
      postSignIn<NextPage>(path, {
        realm,
        ...extra,
        ...(data as Record<string, unknown>),
        repeat: undefined,
      }),
    onSuccess: ({ next }) => {
      setLeaving(true);
      goTo(next);
    },
  });
  return { ...form, pending: form.pending || leaving };
}

const signInSchema = textSchema({ identifier: { trim: true }, password: {} });

/**
 * Name and password. A plain HTML form too (`method="post"`), so a person on a slow line can sign
 * in before the scripts have arrived, and so the password can never end up in an address.
 */
export function SignInForm({
  realm,
  next,
  initial,
}: {
  realm: Realm;
  next: string;
  /** A refusal of a plain HTML post, from the address. */
  initial: SignInProblem | null;
}) {
  const t = useTranslations("signIn");
  const passwordRef = useRef<HTMLInputElement>(null);
  const form = useStepForm(signInSchema, "sign-in", realm, { next });
  const problem = signInProblem(form.error) ?? (form.pending ? null : initial);
  const refused = form.error !== undefined;
  useEffect(() => {
    // Back to the password, ready to type over it; the name stays as it was.
    if (!refused || form.pending) return;
    passwordRef.current?.focus();
    passwordRef.current?.select();
  }, [refused, form.pending]);
  const operator = realm === "operator";
  return (
    <>
      <SignInHeading title={t(operator ? "operatorTitle" : "title")}>
        {t(operator ? "operatorIntro" : "intro")}
      </SignInHeading>
      <form
        method="post"
        action="/bff/auth/sign-in"
        noValidate
        onSubmit={form.onSubmit}
        className="space-y-5"
      >
        <SignInAlert problem={problem} />
        <input type="hidden" name="realm" value={realm} />
        <input type="hidden" name="next" value={next} />
        <TextField
          label={t("identifier")}
          hint={t(operator ? "operatorIdentifierHint" : "identifierHint")}
          error={form.errors.identifier}
          name="identifier"
          autoComplete="username"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          maxLength={254}
          className="[&_input]:min-h-11"
          required
        />
        <PasswordInput
          ref={passwordRef}
          label={t("password")}
          error={form.errors.password}
          name="password"
          autoComplete="current-password"
          maxLength={512}
          required
        />
        <SubmitButton pending={form.pending}>{t("submit")}</SubmitButton>
      </form>
      <p className="mt-6 text-sm">
        <Link
          href={operator ? "/forgot-password?kind=operator" : "/forgot-password"}
          className={linkClasses}
        >
          {t("forgotLink")}
        </Link>
      </p>
      {operator ? null : <p className="mt-2 text-sm text-ink-muted">{t("noAccount")}</p>}
    </>
  );
}

const codeSchema = textSchema({ code: { trim: true } });

/** The second step: a code from the app, or one of the recovery codes. */
export function TwoStepForm({ realm, initial }: { realm: Realm; initial: SignInProblem | null }) {
  const t = useTranslations("signIn.twoStep");
  const form = useStepForm(codeSchema, "mfa", realm);
  return (
    <>
      <SignInHeading title={t("title")}>{t("intro")}</SignInHeading>
      <form
        method="post"
        action="/bff/auth/mfa"
        noValidate
        onSubmit={form.onSubmit}
        className="space-y-5"
      >
        <SignInAlert problem={signInProblem(form.error) ?? (form.pending ? null : initial)} />
        <input type="hidden" name="realm" value={realm} />
        <SecondStep error={form.errors.code} focus />
        <SubmitButton pending={form.pending}>{t("submit")}</SubmitButton>
      </form>
      <div className="mt-6 space-y-3 text-sm">
        <p className="text-ink-muted">{t(realm === "operator" ? "lostOperator" : "lost")}</p>
        <StartAgain realm={realm} />
      </div>
    </>
  );
}

export function StartAgain({ realm }: { realm: Realm }) {
  const t = useTranslations("signIn");
  return (
    <p>
      <Link href={realm === "operator" ? "/platform/sign-in" : "/sign-in"} className={linkClasses}>
        {t("startAgain")}
      </Link>
    </p>
  );
}

/** Replace the one-time password from the school office. */
export function FirstPasswordForm({ realm }: { realm: Realm }) {
  const t = useTranslations("signIn.newPassword");
  const form = useStepForm(newPasswordSchema, "password/first", realm);
  return (
    <>
      <SignInHeading title={t("title")}>{t("intro")}</SignInHeading>
      <form method="post" noValidate onSubmit={form.onSubmit} className="space-y-5">
        <SignInAlert problem={signInProblem(form.error)} />
        <NewPasswordFields errors={form.errors} />
        <SubmitButton pending={form.pending} waitForScripts>
          {t("submit")}
        </SubmitButton>
      </form>
      <div className="mt-5 text-sm">
        <StartAgain realm={realm} />
      </div>
    </>
  );
}

const forgotSchema = textSchema({ identifier: { trim: true } });

/** Ask for a reset link. The answer is the same whether or not the name exists. */
export function ForgotPasswordForm({ realm }: { realm: Realm }) {
  const t = useTranslations("signIn.forgot");
  const doneRef = useRef<HTMLHeadingElement>(null);
  const operator = realm === "operator";
  const form = useApiForm({
    schema: forgotSchema,
    submit: (data) =>
      postSignIn<{ sent: boolean; email?: boolean }>("password/forgot", { realm, ...data }),
  });
  const sent = form.result !== undefined;
  // This SchoolOS sends no e-mail at all: "look in your spam folder" would be a lie (FR-QA5-015).
  const noMail = form.result?.email === false;
  useEffect(() => {
    if (sent) doneRef.current?.focus();
  }, [sent]);
  if (sent) {
    return (
      <div className="space-y-4">
        <h1 ref={doneRef} tabIndex={-1} className="text-2xl font-semibold text-ink">
          {t(noMail ? "offTitle" : "sentTitle")}
        </h1>
        <p>{t(noMail ? "offBody" : "sentBody")}</p>
        {operator ? null : (
          <Alert tone="info" title={t("noEmailTitle")}>
            {t("noEmailBody")}
          </Alert>
        )}
        <BackToSignIn realm={realm} />
      </div>
    );
  }
  return (
    <>
      <SignInHeading title={t("title")}>{t("intro")}</SignInHeading>
      <form method="post" noValidate onSubmit={form.onSubmit} className="space-y-5">
        <SignInAlert problem={signInProblem(form.error)} />
        <TextField
          label={t("identifier")}
          error={form.errors.identifier}
          name="identifier"
          autoComplete="username"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          maxLength={254}
          className="[&_input]:min-h-11"
          required
        />
        <SubmitButton pending={form.pending} waitForScripts>
          {t("submit")}
        </SubmitButton>
      </form>
      <div className="mt-6 space-y-4">
        {operator ? null : (
          <Alert tone="info" title={t("noEmailTitle")}>
            {t("noEmailBody")}
          </Alert>
        )}
        <BackToSignIn realm={realm} />
      </div>
    </>
  );
}

export function BackToSignIn({ realm }: { realm: Realm }) {
  const t = useTranslations("signIn");
  return (
    <p className="text-sm">
      <Link href={realm === "operator" ? "/platform/sign-in" : "/sign-in"} className={linkClasses}>
        {t("backToSignIn")}
      </Link>
    </p>
  );
}
