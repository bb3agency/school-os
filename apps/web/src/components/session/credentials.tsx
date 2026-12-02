"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { CodeInput } from "@/components/ui/CodeInput";
import { TextField } from "@/components/ui/Input";
import { PasswordInput } from "@/components/ui/PasswordInput";
import { textSchema } from "@/lib/text-schema";

/**
 * Choosing a password and setting up two-step sign-in (FR-ACC-034, -035, -040, -041): the same
 * pieces while signing in (features/sign-in) and in "Your account" (features/account).
 */

/**
 * The second step, wherever it is asked: the code from the app, or one of the recovery codes when
 * the phone is not there. Both are the form's `code`.
 */
export function SecondStep({
  error,
  focus = false,
}: {
  error: string | undefined;
  focus?: boolean;
}) {
  const t = useTranslations("common.code");
  const [recovery, setRecovery] = useState(false);
  const [switched, setSwitched] = useState(false);
  const recoveryRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (recovery) recoveryRef.current?.focus();
  }, [recovery]);
  return (
    <div className="space-y-3">
      {recovery ? (
        <TextField
          ref={recoveryRef}
          label={t("recovery")}
          hint={t("recoveryHint")}
          error={error}
          name="code"
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          maxLength={40}
          className="[&_input]:min-h-11 [&_input]:font-mono"
          required
        />
      ) : (
        <CodeInput label={t("label")} error={error} focus={focus || switched} />
      )}
      <button
        type="button"
        className="min-h-6 text-sm font-semibold text-primary underline underline-offset-4"
        onClick={() => {
          setSwitched(true);
          setRecovery((value) => !value);
        }}
      >
        {t(recovery ? "useApp" : "useRecovery")}
      </button>
    </div>
  );
}

/** Both passwords of a form with `NewPasswordFields` are the same. */
export const samePassword = ({ new_password, repeat }: { new_password: string; repeat: string }) =>
  new_password === repeat ? {} : { repeat: "passwordsDiffer" };

export const newPasswordSchema = textSchema({ new_password: {}, repeat: {} }, samePassword);

/** A new password, typed twice: a slip here would lock the person out at the next sign-in. */
export function NewPasswordFields({
  errors,
  before,
}: {
  errors: Record<string, string>;
  before?: ReactNode;
}) {
  const t = useTranslations("common.password");
  return (
    <>
      {before}
      <PasswordInput
        label={t("newPassword")}
        hint={t("rules")}
        error={errors.new_password}
        name="new_password"
        autoComplete="new-password"
        advice
        maxLength={512}
        required
      />
      <PasswordInput
        label={t("repeat")}
        error={errors.repeat}
        name="repeat"
        autoComplete="new-password"
        maxLength={512}
        required
      />
    </>
  );
}

export interface Enrolment {
  secret: string;
  qr_svg: string;
  otpauth_uri: string;
}

/** "ABCD EFGH IJKL": groups of four are easier to type into a phone. */
function inGroups(secret: string): string {
  return secret.replace(/\s+/g, "").replace(/(.{4})(?=.)/g, "$1 ");
}

/** The code for the app's camera, and the same key to type when there is no camera. */
export function EnrolmentKey({ enrolment }: { enrolment: Enrolment }) {
  const t = useTranslations("common.twoStep");
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-3">
      <div className="flex justify-center rounded-lg border border-border bg-white p-3">
        {/* An image, not markup: whatever is in the SVG cannot run. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(enrolment.qr_svg)}`}
          alt={t("qrAlt")}
          width={176}
          height={176}
          className="size-44"
        />
      </div>
      {/* A phone cannot scan its own screen: the same key as a link the app opens. */}
      {enrolment.otpauth_uri.startsWith("otpauth://totp/") ? (
        <p className="text-sm lg:hidden">
          {t("onThisPhone")}{" "}
          <a
            href={enrolment.otpauth_uri}
            className="font-semibold text-primary underline underline-offset-4"
          >
            {t("openApp")}
          </a>
        </p>
      ) : null}
      <details className="rounded-lg border border-border px-3 py-2 text-sm">
        <summary className="min-h-6 cursor-pointer font-semibold">{t("noCamera")}</summary>
        <p className="mt-2 text-ink-muted">{t("typeKey")}</p>
        <p className="my-2 font-mono text-base break-anywhere text-ink">
          {inGroups(enrolment.secret)}
        </p>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => {
            navigator.clipboard
              .writeText(enrolment.secret)
              .then(() => setCopied(true))
              .catch(() => setCopied(false));
          }}
        >
          {t("copyKey")}
        </Button>
        <span role="status" className="ml-2 text-ink-muted">
          {copied ? t("copied") : ""}
        </span>
      </details>
    </div>
  );
}

/**
 * The ten recovery codes, shown once. Going on needs a tick that they are kept somewhere: without
 * them a lost phone means waiting for the office (or, for a school's only owner, for SchoolOS).
 */
export function RecoveryCodes({
  codes,
  doneLabel,
  onDone,
}: {
  codes: readonly string[];
  doneLabel: string;
  onDone: () => void;
}) {
  const t = useTranslations("common.twoStep");
  const [saved, setSaved] = useState(false);
  const [note, setNote] = useState("");
  const id = useId();
  const text = `${t("fileTitle")}\r\n\r\n${codes.join("\r\n")}\r\n`;

  function save() {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "schoolos-recovery-codes.txt";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setNote(t("savedFile"));
  }

  return (
    <div className="space-y-4">
      <p>{t("codesIntro")}</p>
      <ol
        aria-label={t("codesLabel")}
        className="grid grid-cols-[repeat(auto-fill,minmax(9rem,1fr))] gap-x-6 gap-y-1.5 rounded-lg border border-border bg-surface px-4 py-3 font-mono text-base text-ink"
      >
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-2" data-print="hide">
        <Button variant="secondary" onClick={() => window.print()}>
          {t("print")}
        </Button>
        <Button variant="secondary" onClick={save}>
          {t("saveFile")}
        </Button>
        <Button
          variant="secondary"
          onClick={() => {
            navigator.clipboard
              .writeText(text)
              .then(() => setNote(t("copied")))
              .catch(() => setNote(t("copyFailed")));
          }}
        >
          {t("copy")}
        </Button>
      </div>
      <p role="status" className="text-sm text-ink-muted" data-print="hide">
        {note}
      </p>
      <Alert tone="warning">{t("codesWarning")}</Alert>
      <div className="flex items-start gap-2" data-print="hide">
        <input
          id={id}
          type="checkbox"
          checked={saved}
          onChange={(event) => setSaved(event.currentTarget.checked)}
          className="mt-0.5 size-5 accent-primary"
        />
        <label htmlFor={id}>{t("savedCheck")}</label>
      </div>
      <Button size="lg" className="w-full" disabled={!saved} onClick={onDone} data-print="hide">
        {doneLabel}
      </Button>
    </div>
  );
}
