import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import type { ReactNode } from "react";
import { pageMetadata } from "@/lib/metadata";
import { isHttpsDeployment } from "@/lib/security-headers";
import { safeNext } from "@/server/auth/redirect";
import { stepPath, type StepStatus } from "@/server/auth/step";
import { signInPath } from "@/server/config";
import { getAuthRuntime } from "@/server/runtime";
import { stepCookieName } from "@/server/session/cookies";
import { getSession, platformEnabled } from "@/server/session/rsc";
import { signInProblemFromQuery, type Realm } from "./client";
import { ConfirmPage } from "./ConfirmPage";
import { FirstPasswordForm, SignInForm, TwoStepForm } from "./forms";
import { SignInShell } from "./SignInShell";
import { SetUpTwoStep } from "./two-step";

/**
 * The sign-in pages, the same for school staff (`/sign-in…`) and for operators
 * (`/platform/sign-in…`, 404 on a dedicated host). Each route file only names its realm; the
 * rules are here: somebody signed in goes on, and a step without its ticket starts again.
 */

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

const one = (value: string | string[] | undefined) =>
  typeof value === "string" ? value : undefined;

function requireRealm(realm: Realm): void {
  if (realm === "operator" && !platformEnabled()) notFound();
}

export const signInMetadata = pageMetadata((t) => t("signIn.title"));
export const operatorSignInMetadata = pageMetadata((t) => t("signIn.operatorTitle"));
export const twoStepMetadata = pageMetadata((t) => t("signIn.twoStep.title"));
export const setUpMetadata = pageMetadata((t) => t("signIn.setUp.title"));
export const newPasswordMetadata = pageMetadata((t) => t("signIn.newPassword.title"));
export const confirmMetadata = pageMetadata((t) => t("errors.stepUp.title"));

export function signInPage(realm: Realm) {
  return async function SignInPage({ searchParams }: Props) {
    requireRealm(realm);
    const params = await searchParams;
    const next = safeNext(one(params.next), realm);
    if (await getSession(realm)) redirect(next);
    return (
      <SignInShell realm={realm}>
        <SignInForm
          realm={realm}
          next={next}
          initial={signInProblemFromQuery(one(params.error), one(params.retry))}
        />
      </SignInShell>
    );
  };
}

/** A step of an unfinished sign-in: only with its ticket, otherwise back to the beginning. */
function stepPage(
  realm: Realm,
  status: StepStatus,
  body: (problem: ReturnType<typeof signInProblemFromQuery>) => ReactNode,
) {
  return async function StepPage({ searchParams }: Props) {
    requireRealm(realm);
    const params = await searchParams;
    const secure = isHttpsDeployment(process.env.APP_BASE_URL);
    const value = (await cookies()).get(stepCookieName(realm, secure))?.value;
    const step = value ? (await getAuthRuntime()).steps.openStep(value, realm) : null;
    if (!step) redirect(`${signInPath(realm)}?error=signin_expired`);
    // Reloaded or opened by hand: the step this sign-in is really at.
    if (step.status !== status) redirect(stepPath(realm, step.status));
    return (
      <SignInShell realm={realm}>
        {body(signInProblemFromQuery(one(params.error), one(params.retry)))}
      </SignInShell>
    );
  };
}

export const twoStepPage = (realm: Realm) =>
  stepPage(realm, "mfa_required", (problem) => <TwoStepForm realm={realm} initial={problem} />);

export const setUpTwoStepPage = (realm: Realm) =>
  stepPage(realm, "mfa_setup_required", () => <SetUpTwoStep realm={realm} />);

export const newPasswordPage = (realm: Realm) =>
  stepPage(realm, "password_change_required", () => <FirstPasswordForm realm={realm} />);

/** "Confirm it's you" as a whole page: for a page that cannot show the dialog (FR-ACC-036). */
export function confirmPage(realm: Realm) {
  return async function ConfirmItsYouPage({ searchParams }: Props) {
    requireRealm(realm);
    const next = safeNext(one((await searchParams).next), realm);
    if (!(await getSession(realm))) {
      redirect(`${signInPath(realm)}?next=${encodeURIComponent(next)}`);
    }
    return (
      <SignInShell realm={realm}>
        <ConfirmPage kind={realm} next={next} />
      </SignInShell>
    );
  };
}
