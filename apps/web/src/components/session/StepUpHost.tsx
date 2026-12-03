"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { defaultNavigate, type Navigate } from "@/lib/bff/session-client";
import { registerStepUpHandler } from "@/lib/bff/step-up";
import { signedInAs, StepUpForm, type StepUpKind, type Who } from "./StepUpForm";

interface Pending {
  resolve: (confirmed: boolean) => void;
  who: Who;
}

/**
 * "Confirm it's you" for step-up actions (SEC-005, docs/07 §5.2, FR-ACC-036), in the school
 * console and in the platform admin panel. Registered as the page's step-up handler of the BFF
 * client: when the API answers 428, this dialog asks for the password (and the code) on the page
 * the person is on, and the original request is then sent once more. The form they were filling
 * in stays as it was. If a different person is signed in by now, nothing is sent and the page
 * goes to their home. (A SchoolOS support session is confirmed in the operator console instead.)
 */
export function StepUpHost({
  sessionKind = "staff",
  navigate = defaultNavigate,
}: {
  sessionKind?: StepUpKind;
  /** Tests inject navigation. */
  navigate?: Navigate;
}) {
  const t = useTranslations("errors.stepUp");
  const tc = useTranslations("common");
  const dialogRef = useRef<HTMLDialogElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const pending = useRef<Pending | null>(null);
  const titleId = useId();
  const bodyId = useId();
  const [asking, setAsking] = useState<Pending | null>(null);

  const finish = useCallback((confirmed: boolean) => {
    const current = pending.current;
    pending.current = null;
    setAsking(null);
    if (dialogRef.current?.open) dialogRef.current.close();
    returnFocus.current?.focus();
    current?.resolve(confirmed);
  }, []);

  useEffect(
    () =>
      registerStepUpHandler(sessionKind, async () => {
        // One question at a time: a second 428 while it is open waits for the same answer.
        const first = pending.current;
        if (first) {
          return new Promise<boolean>((resolve) => {
            const previous = first.resolve;
            first.resolve = (value) => {
              previous(value);
              resolve(value);
            };
          });
        }
        return new Promise<boolean>((resolve) => {
          const question: Pending = { resolve, who: null };
          pending.current = question;
          returnFocus.current =
            document.activeElement instanceof HTMLElement ? document.activeElement : null;
          void signedInAs(sessionKind).then((who) => {
            question.who = who;
            if (pending.current === question) setAsking(question);
          });
        });
      }),
    [sessionKind],
  );

  useEffect(() => {
    if (asking && dialogRef.current && !dialogRef.current.open) dialogRef.current.showModal();
  }, [asking]);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      aria-describedby={bodyId}
      onCancel={(event) => {
        event.preventDefault();
        finish(false);
      }}
      className="dialog-motion m-auto w-[min(28rem,calc(100vw-2rem))] rounded-xl border border-border bg-surface p-0 text-ink shadow-popover"
    >
      {asking ? (
        <div className="space-y-4 p-5">
          <div className="space-y-1">
            <h2 id={titleId} className="text-lg font-semibold">
              {t("title")}
            </h2>
            <p id={bodyId} className="text-sm text-ink-muted">
              {t("body")}
            </p>
          </div>
          <StepUpForm
            kind={sessionKind}
            who={asking.who}
            navigate={navigate}
            onConfirmed={() => finish(true)}
            onSomeoneElse={() => {
              finish(false);
              navigate(sessionKind === "operator" ? "/platform" : "/");
            }}
            cancel={
              <Button variant="secondary" onClick={() => finish(false)}>
                {tc("cancel")}
              </Button>
            }
          />
        </div>
      ) : null}
    </dialog>
  );
}
