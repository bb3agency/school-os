"use client";

import { useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import { ChoiceCards } from "@/components/form/ChoiceCards";
import { SignInSlips, type Credential } from "@/components/session/SignInSlips";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { CopyButton } from "@/components/ui/CopyButton";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { Link } from "@/i18n/navigation";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { formatDate } from "@/lib/format";
import type { FieldErrors } from "@/lib/forms";
import { translateOr } from "@/lib/i18n-dynamic";
import * as z from "@/lib/zod";
import { USER_KEYS, useSchoolName, useSignInStatus } from "./data";
import type { SignInStatus, StaffUser } from "./types";

const none = z.object({});
const deliverySchema = z.object({
  delivery: z.enum(["one_time_password", "email_link"], { error: "chooseOption" }),
});

/** One thing the office can do about somebody's sign-in: when to use it, and the button. */
function Help({ title, body, children }: { title: string; body: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 border-t border-border py-4 last:pb-0 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0 sm:max-w-prose">
        <h3 className="font-semibold text-ink">{title}</h3>
        <p className="mt-1 text-sm text-ink-muted">{body}</p>
      </div>
      {children ? <div className="shrink-0">{children}</div> : null}
    </div>
  );
}

/** A new password for somebody who forgot it or never came in (FR-ACC-067). */
function NewPassword({
  user,
  status,
  onGiven,
}: {
  user: StaffUser;
  status: SignInStatus;
  onGiven: (credential: Credential) => void;
}) {
  const t = useTranslations("school.users.signIn.password");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("button")}
      title={t("title", { name: user.display_name })}
      description={t("body")}
      consequence={t("consequence")}
      confirmLabel={t("button")}
      stepUp
      schema={deliverySchema}
      {...(status.email_link ? {} : { extra: () => ({ delivery: "one_time_password" }) })}
      invalidate={[USER_KEYS.all]}
      errorNamespace="school.users"
      submit={(data) =>
        unwrap(
          api.POST("/api/v1/users/{user_id}/password-reset", {
            params: { path: { user_id: user.id } },
            body: data,
          }),
        )
      }
      onSuccess={onGiven}
      {...(status.email_link
        ? {
            children: (errors: FieldErrors) => (
              <ChoiceCards
                name="delivery"
                legend={t("how")}
                defaultValue="one_time_password"
                error={errors.delivery}
                options={(["one_time_password", "email_link"] as const).map((value) => ({
                  value,
                  label: t(`option.${value}`),
                  // They may have confirmed another address than the one the school sees.
                  description:
                    value === "email_link" && !status.email_shown
                      ? t("hint.email_link_own")
                      : t(`hint.${value}`, { email: user.email ?? "" }),
                }))}
              />
            ),
          }
        : {})}
    />
  );
}

/**
 * Clear a colleague's wait after wrong passwords (POST /users/{id}/sign-in-unlock; FR-IAM-017,
 * ADR-0075; `user.manage`, "confirm it's you"). The answer says whether there was one.
 */
function Unlock({ user }: { user: StaffUser }) {
  const t = useTranslations("school.users.signIn.unlock");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("button")}
      title={t("title", { name: user.display_name })}
      description={t("dialogBody")}
      confirmLabel={t("button")}
      stepUp
      schema={none}
      errorNamespace="school.users"
      submit={() =>
        unwrap(
          api.POST("/api/v1/users/{user_id}/sign-in-unlock", {
            params: { path: { user_id: user.id } },
          }),
        )
      }
      renderResult={(result, close) => (
        <>
          <Alert
            tone={result.was_locked ? "success" : "info"}
            live
            title={t(result.was_locked ? "unlockedTitle" : "notLockedTitle")}
          >
            {t(result.was_locked ? "unlockedBody" : "notLockedBody", { name: user.display_name })}
          </Alert>
          <div className="flex justify-end">
            <Button onClick={close}>{tc("done")}</Button>
          </div>
        </>
      )}
    />
  );
}

/**
 * How somebody signs in, and what the office can do when they can't (FR-ACC-066..069): a new
 * password, a lost phone, sign out everywhere, the wait after wrong passwords. When the school may
 * not change it, the card says why and who can (ADR-0080 decision 8). `user.manage`; the API
 * decides every one of them again.
 */
export function SignInCard({
  user,
  beyondReach,
  needsTwoStep,
}: {
  user: StaffUser;
  beyondReach: boolean;
  needsTwoStep: boolean;
}) {
  const t = useTranslations("school.users.signIn");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const schoolName = useSchoolName();
  const state = useSignInStatus(user.id, user.version);
  const [given, setGiven] = useState<Credential | null>(null);
  const [kept, setKept] = useState(false);
  const [signedOut, setSignedOut] = useState<string | null>(null);
  useUnsavedChangesWarning(
    given?.one_time_password != null && !kept,
    t("leaveWarning", { name: user.display_name }),
  );
  const status = state.data;
  const name = user.display_name;
  const path = { params: { path: { user_id: user.id } } };
  return (
    <Card title={t("title")}>
      <div className="space-y-4">
        {given ? (
          given.one_time_password ? (
            <>
              <Alert tone="success" live focusOnMount title={t("password.givenTitle", { name })}>
                {t("password.givenBody")}
              </Alert>
              <SignInSlips
                people={[{ id: user.id, name, credential: given, twoStep: needsTwoStep }]}
                schoolName={schoolName}
                onPrinted={() => setKept(true)}
              />
            </>
          ) : (
            <Alert tone="success" live focusOnMount title={t("password.sentTitle")}>
              {t(status?.email_shown === false ? "password.sentBodyOwn" : "password.sentBody", {
                email: user.email ?? "",
                date: formatDate(given.expires_at) ?? given.expires_at,
              })}
            </Alert>
          )
        ) : null}
        {signedOut ? <Alert tone="success" live focusOnMount title={signedOut} /> : null}

        {user.sign_in_name ? (
          <div className="flex flex-wrap items-center gap-3">
            <p className="min-w-0">
              <span className="block text-sm text-ink-muted">{t("name")}</span>
              <span className="font-mono text-lg font-semibold break-all text-ink">
                {user.sign_in_name}
              </span>
            </p>
            <CopyButton icon text={user.sign_in_name} label={t("copyName")} />
          </div>
        ) : null}

        {state.isPending ? <p className="text-sm">{tc("loading")}</p> : null}
        <ApiErrorAlert error={state.error} namespace="school.users" />
        {status?.can_change ? (
          <>
            <ul className="space-y-1 text-sm text-ink">
              <li>
                {status.password === "one_time"
                  ? t("state.one_time", { date: formatDate(status.one_time_until) ?? "" })
                  : t(`state.${status.password ?? "none"}`)}
              </li>
              <li>{t(status.two_step ? "state.twoStepOn" : "state.twoStepOff")}</li>
            </ul>
            <div>
              <Help title={t("password.when")} body={t("password.whenBody")}>
                <NewPassword
                  user={user}
                  status={status}
                  onGiven={(credential) => {
                    setKept(false);
                    setSignedOut(null);
                    setGiven(credential);
                  }}
                />
              </Help>
              {status.two_step ? (
                <Help title={t("phone.when")} body={t("phone.whenBody")}>
                  <ActionDialog
                    triggerLabel={t("phone.button")}
                    title={t("phone.title", { name })}
                    description={t("phone.body")}
                    consequence={t(needsTwoStep ? "phone.consequenceNeeded" : "phone.consequence")}
                    confirmLabel={t("phone.button")}
                    stepUp
                    schema={none}
                    invalidate={[USER_KEYS.all]}
                    errorNamespace="school.users"
                    submit={() => unwrap(api.POST("/api/v1/users/{user_id}/mfa-reset", path))}
                    onSuccess={() => setSignedOut(t("phone.done", { name }))}
                  />
                </Help>
              ) : null}
              <Help title={t("signOut.when")} body={t("signOut.whenBody")}>
                <ActionDialog
                  triggerLabel={t("signOut.button")}
                  title={t("signOut.title", { name })}
                  description={t("signOut.body")}
                  confirmLabel={t("signOut.button")}
                  stepUp
                  schema={none}
                  errorNamespace="school.users"
                  submit={() => unwrap(api.POST("/api/v1/users/{user_id}/sign-out", path))}
                  onSuccess={(result) =>
                    setSignedOut(t("signOut.done", { name, count: result.sessions_ended }))
                  }
                />
              </Help>
              <Help title={t("unlock.when")} body={t("unlock.whenBody")}>
                <Unlock user={user} />
              </Help>
            </div>
          </>
        ) : null}
        {status && !status.can_change ? (
          <Alert tone="info" title={t("cannotTitle")}>
            <p>{translateOr(t, `cannot.${status.reason ?? "other"}`, "cannot.other")}</p>
            {status.reason === "own_account" ? (
              <p className="mt-2">
                <Link href="/account" className="font-semibold underline">
                  {t("ownAccountLink")}
                </Link>
              </p>
            ) : null}
          </Alert>
        ) : null}
        {/* Somebody who works elsewhere too can still be let in after wrong passwords. */}
        {status?.reason === "works_elsewhere" && !beyondReach ? (
          <Help title={t("unlock.when")} body={t("unlock.whenBody")}>
            <Unlock user={user} />
          </Help>
        ) : null}
      </div>
    </Card>
  );
}
