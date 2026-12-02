"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";
import { NewPasswordFields, newPasswordSchema } from "@/components/session/credentials";
import { Alert } from "@/components/ui/Alert";
import { Button, buttonClasses } from "@/components/ui/Button";
import { Link } from "@/i18n/navigation";
import { useApiForm } from "@/lib/forms";
import { textSchema } from "@/lib/text-schema";
import { goTo, postSignIn, signInProblem, type Realm } from "./client";
import { BackToSignIn, SignInAlert, SubmitButton } from "./forms";
import { SignInHeading } from "./SignInShell";

interface LinkInfo {
  purpose: "setup" | "reset" | "verify_email";
  realm: Realm;
  sign_in_name: string | null;
}

/**
 * The token of a link from an e-mail: `/set-password#token=…`. A fragment never leaves the
 * browser by itself, so it is in no server log; it is posted once and then taken out of the
 * address, so it stays in no history entry either (FR-ACC-038).
 */
function takeToken(): string | null {
  const fragment = window.location.hash.slice(1);
  if (!fragment) return null;
  const token = new URLSearchParams(fragment).get("token") ?? fragment;
  window.history.replaceState(window.history.state, "", window.location.pathname);
  return token;
}

/** /set-password: choose a password from a set-up or reset link, or confirm an e-mail address. */
export function SetPassword() {
  const t = useTranslations("signIn.link");
  const tc = useTranslations("common");
  const [link, setLink] = useState<LinkInfo | null>(null);
  const [failure, setFailure] = useState<unknown>(undefined);
  const token = useRef<string | null>(null);
  const started = useRef(false);
  const [hadToken, setHadToken] = useState(true);

  const inspect = useCallback(() => {
    setFailure(undefined);
    // Without a token in the address (a reload) the BFF still has the link in its cookie.
    const payload = token.current ? { token: token.current } : {};
    postSignIn<LinkInfo>("links/inspect", payload).then((info) => {
      token.current = null;
      setLink(info);
    }, setFailure);
  }, []);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    token.current = takeToken();
    setHadToken(token.current !== null);
    inspect();
  }, [inspect]);

  const problem = signInProblem(failure);
  if (problem?.code === "link_invalid") return hadToken ? <DeadLink /> : <CutOffLink />;
  if (problem) {
    return (
      <div className="space-y-4">
        <SignInHeading title={t("title")} />
        <SignInAlert problem={problem} />
        <Button variant="secondary" onClick={inspect}>
          {tc("retry")}
        </Button>
      </div>
    );
  }
  if (!link) {
    return (
      <>
        <SignInHeading title={t("title")} />
        <p role="status" className="text-ink-muted">
          {t("checking")}
        </p>
      </>
    );
  }
  return link.purpose === "verify_email" ? (
    <ConfirmEmail realm={link.realm} />
  ) : (
    <ChoosePassword link={link} />
  );
}

/** Mail and chat apps cut long links in two: nothing is wrong with the link itself. */
function CutOffLink() {
  const t = useTranslations("signIn.link");
  return (
    <div className="space-y-4">
      <SignInHeading title={t("cutTitle")}>{t("cutBody")}</SignInHeading>
      <p className="text-sm text-ink-muted">{t("cutHow")}</p>
      <BackToSignIn realm="staff" />
    </div>
  );
}

function DeadLink() {
  const t = useTranslations("signIn.link");
  return (
    <div className="space-y-4">
      <SignInHeading title={t("deadTitle")}>{t("deadBody")}</SignInHeading>
      <Link href="/forgot-password" className={buttonClasses("primary")}>
        {t("askAgain")}
      </Link>
      <p className="text-sm text-ink-muted">{t("deadOffice")}</p>
      <BackToSignIn realm="staff" />
    </div>
  );
}

function ChoosePassword({ link }: { link: LinkInfo }) {
  const t = useTranslations("signIn.link");
  const [leaving, setLeaving] = useState(false);
  const form = useApiForm({
    schema: newPasswordSchema,
    submit: ({ new_password }) => postSignIn<{ next: string }>("links/redeem", { new_password }),
    onSuccess: ({ next }) => {
      setLeaving(true);
      goTo(next);
    },
  });
  const problem = signInProblem(form.error);
  if (problem?.code === "link_invalid") return <DeadLink />;
  const pending = form.pending || leaving;
  return (
    <>
      <SignInHeading title={t(link.purpose === "setup" ? "setupTitle" : "resetTitle")}>
        {t(link.purpose === "setup" ? "setupIntro" : "resetIntro")}
      </SignInHeading>
      <form method="post" noValidate onSubmit={form.onSubmit} className="space-y-5">
        <SignInAlert problem={problem} />
        {link.sign_in_name ? (
          <div className="rounded-lg border border-border bg-surface px-4 py-3">
            <p className="text-sm text-ink-muted">{t("yourName")}</p>
            <p className="text-lg font-semibold break-anywhere text-ink">{link.sign_in_name}</p>
            <p className="text-sm text-ink-muted">{t("yourNameHint")}</p>
            {/* So that a password manager saves the new password under the right name. */}
            <input
              type="text"
              name="username"
              value={link.sign_in_name}
              autoComplete="username"
              readOnly
              hidden
            />
          </div>
        ) : null}
        <NewPasswordFields errors={form.errors} />
        <SubmitButton pending={pending}>{t("submit")}</SubmitButton>
      </form>
    </>
  );
}

/** Opening the e-mail is not enough: mail scanners open links too. The person presses a button. */
function ConfirmEmail({ realm }: { realm: Realm }) {
  const t = useTranslations("signIn.link");
  const form = useApiForm({
    schema: textSchema({}),
    submit: () => postSignIn<{ email_verified?: boolean }>("links/redeem", {}),
  });
  const problem = signInProblem(form.error);
  if (problem?.code === "link_invalid") return <DeadLink />;
  if (form.result) {
    return (
      <div className="space-y-4">
        <SignInHeading title={t("emailDoneTitle")} />
        <Alert tone="success" live>
          {t("emailDoneBody")}
        </Alert>
        <BackToSignIn realm={realm} />
      </div>
    );
  }
  return (
    <>
      <SignInHeading title={t("emailTitle")}>{t("emailIntro")}</SignInHeading>
      <form method="post" noValidate onSubmit={form.onSubmit} className="space-y-5">
        <SignInAlert problem={problem} />
        <SubmitButton pending={form.pending}>{t("emailSubmit")}</SubmitButton>
      </form>
    </>
  );
}
