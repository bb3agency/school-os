"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";
import { EnrolmentKey, RecoveryCodes, type Enrolment } from "@/components/session/credentials";
import { Button } from "@/components/ui/Button";
import { CodeInput } from "@/components/ui/CodeInput";
import { useApiForm } from "@/lib/forms";
import * as z from "@/lib/zod";
import { goTo, postSignIn, signInProblem, type Realm } from "./client";
import { SignInAlert, StartAgain, SubmitButton } from "./forms";
import { SignInHeading } from "./SignInShell";

const codeSchema = z.object({ code: z.string().regex(/^\d{6}$/, "sixDigits") });

/** /sign-in/set-up-two-step: the person's role needs it, so sign-in goes on after it. */
export function SetUpTwoStep({ realm }: { realm: Realm }) {
  const t = useTranslations("signIn.setUp");
  const tc = useTranslations("common");
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null);
  const [failure, setFailure] = useState<unknown>(undefined);
  const headingRef = useRef<HTMLDivElement>(null);
  const started = useRef(false);

  const load = useCallback(() => {
    setFailure(undefined);
    postSignIn<Enrolment>("mfa/setup", { realm }).then(setEnrolment, setFailure);
  }, [realm]);
  useEffect(() => {
    // Every call makes a new key and ends the one before: ask exactly once per page.
    if (started.current) return;
    started.current = true;
    load();
  }, [load]);

  const form = useApiForm({
    schema: codeSchema,
    submit: (data) =>
      postSignIn<{ recovery_codes: string[]; next: string }>("mfa/setup/confirm", {
        realm,
        ...data,
      }),
  });
  const done = form.result;
  useEffect(() => {
    if (done) headingRef.current?.focus();
  }, [done]);

  if (done) {
    return (
      <div ref={headingRef} tabIndex={-1} className="focus:outline-none">
        <SignInHeading title={t("codesTitle")} />
        <RecoveryCodes
          codes={done.recovery_codes}
          doneLabel={t("continue")}
          onDone={() => goTo(done.next)}
        />
      </div>
    );
  }
  return (
    <>
      <SignInHeading title={t("title")}>{t("intro")}</SignInHeading>
      {failure !== undefined ? (
        <div className="space-y-4">
          <SignInAlert problem={signInProblem(failure)} />
          <Button variant="secondary" onClick={load}>
            {tc("retry")}
          </Button>
        </div>
      ) : (
        <form method="post" noValidate onSubmit={form.onSubmit} className="space-y-5">
          <SignInAlert problem={signInProblem(form.error)} />
          <ol className="list-decimal space-y-4 pl-5 marker:font-semibold">
            <li>{t("stepApp")}</li>
            <li className="space-y-3">
              <p>{t("stepScan")}</p>
              {enrolment ? (
                <EnrolmentKey enrolment={enrolment} />
              ) : (
                <p role="status" className="text-sm text-ink-muted">
                  {tc("loading")}
                </p>
              )}
            </li>
            <li>
              <CodeInput label={t("stepCode")} error={form.errors.code} />
            </li>
          </ol>
          <SubmitButton pending={form.pending} disabled={form.pending || !enrolment}>
            {t("submit")}
          </SubmitButton>
        </form>
      )}
      <div className="mt-5 text-sm">
        <StartAgain realm={realm} />
      </div>
    </>
  );
}
