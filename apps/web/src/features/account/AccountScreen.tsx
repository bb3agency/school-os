"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useRef, useState, type ReactNode } from "react";
import {
  EnrolmentKey,
  NewPasswordFields,
  RecoveryCodes,
  type Enrolment,
} from "@/components/session/credentials";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { CodeInput } from "@/components/ui/CodeInput";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { PasswordInput } from "@/components/ui/PasswordInput";
import { useApiMutation, useApiQuery } from "@/lib/bff/query";
import { signOutEverywhere } from "@/lib/bff/session-client";
import type { Loadable } from "@/lib/loadable";
import { formatDate, formatDateTime } from "@/lib/format";
import * as z from "@/lib/zod";
import {
  ACCOUNT_KEYS,
  codeSchema,
  emailSchema,
  passwordSchema,
  useAccountApi,
  type AccountKind,
  type AccountSecurity,
  type SignedInPlace,
} from "./data";

/** One fact of the account with what can be done about it beside it (below it on a phone). */
function Row({ label, value, actions }: { label: string; value: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 border-t border-border py-4 first:border-t-0 first:pt-0 last:pb-0">
      <div className="min-w-0 flex-1 basis-60">
        <p className="text-sm text-ink-muted">{label}</p>
        <div className="space-y-1 break-anywhere text-ink">{value}</div>
      </div>
      {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
    </div>
  );
}

function LoadGate<T>({
  state,
  children,
}: {
  state: Loadable<T>;
  children: (data: T) => ReactNode;
}) {
  const t = useTranslations("account");
  const tc = useTranslations("common");
  if (state.status === "loading") return <LoadingState label={tc("loading")} />;
  if (state.status === "ready") return <>{children(state.data)}</>;
  return <Alert tone="danger">{t("loadFailed")}</Alert>;
}

/** "Your account" for every role and for operators (FR-ACC-039): only your own, always. */
export function AccountScreen({ kind }: { kind: AccountKind }) {
  const t = useTranslations("account");
  const api = useAccountApi(kind);
  const security = useApiQuery(ACCOUNT_KEYS.security(kind), () =>
    api.get<AccountSecurity>("account"),
  );
  return (
    <div className="max-w-3xl space-y-4 md:space-y-6">
      <PageHeader title={t("title")} description={t("description")} />
      <LoadGate state={security}>
        {(account) => (
          <div className="space-y-4 md:space-y-6">
            <SignInDetails kind={kind} account={account} />
            <TwoStep kind={kind} account={account} />
          </div>
        )}
      </LoadGate>
      <Places kind={kind} />
    </div>
  );
}

function SignInDetails({ kind, account }: { kind: AccountKind; account: AccountSecurity }) {
  const t = useTranslations("account.details");
  const api = useAccountApi(kind);
  const [done, setDone] = useState<"password" | "email" | null>(null);
  const changed = formatDate(account.password_changed_at);
  return (
    <Card title={t("title")}>
      {done ? (
        <Alert tone="success" live className="mb-4">
          {t(done === "password" ? "passwordDone" : "emailSent")}
        </Alert>
      ) : null}
      {account.sign_in_name ? (
        <Row
          label={t("name")}
          value={
            <>
              <p className="font-semibold">{account.sign_in_name}</p>
              <p className="text-sm text-ink-muted">{t("nameHint")}</p>
            </>
          }
        />
      ) : null}
      <Row
        label={t("password")}
        value={<p>{changed ? t("passwordChanged", { date: changed }) : t("passwordSet")}</p>}
        actions={
          <ActionDialog
            triggerLabel={t("changePassword")}
            title={t("changePassword")}
            description={t("changePasswordHint")}
            confirmLabel={t("savePassword")}
            consequence={t("passwordConsequence")}
            schema={passwordSchema}
            submit={({ current_password, new_password }) =>
              api.post("account/password", { current_password, new_password })
            }
            invalidate={[ACCOUNT_KEYS.security(kind), ACCOUNT_KEYS.places(kind)]}
            onSuccess={() => setDone("password")}
            errorNamespace="account"
          >
            {(errors) => (
              <NewPasswordFields
                errors={errors}
                before={
                  <PasswordInput
                    label={t("currentPassword")}
                    error={errors.current_password}
                    name="current_password"
                    autoComplete="current-password"
                    maxLength={1024}
                    required
                  />
                }
              />
            )}
          </ActionDialog>
        }
      />
      <Row
        label={t("email")}
        value={
          account.email ? (
            <>
              <p className="flex flex-wrap items-center gap-2">
                {account.email}
                <Badge tone={account.email_verified ? "success" : "warning"}>
                  {t(account.email_verified ? "emailConfirmed" : "emailNotConfirmed")}
                </Badge>
              </p>
              <p className="text-sm text-ink-muted">
                {t(account.email_verified ? "emailHint" : "emailConfirmHint")}
              </p>
            </>
          ) : (
            <>
              <p>{t("noEmail")}</p>
              <p className="text-sm text-ink-muted">{t("emailHint")}</p>
            </>
          )
        }
        actions={
          <ActionDialog
            triggerLabel={t(
              account.email
                ? account.email_verified
                  ? "changeEmail"
                  : "confirmEmail"
                : "addEmail",
            )}
            title={t("emailTitle")}
            description={t("emailDialog")}
            confirmLabel={t("sendLink")}
            schema={emailSchema}
            submit={({ email }) => api.post("account/email/verify", { email })}
            invalidate={[ACCOUNT_KEYS.security(kind)]}
            onSuccess={() => setDone("email")}
            errorNamespace="account"
          >
            {(errors) => (
              <TextField
                type="email"
                label={t("email")}
                error={errors.email}
                name="email"
                autoComplete="email"
                defaultValue={account.email_verified ? "" : (account.email ?? "")}
                maxLength={254}
                required
              />
            )}
          </ActionDialog>
        }
      />
    </Card>
  );
}

const nothing = z.object({});

function TwoStep({ kind, account }: { kind: AccountKind; account: AccountSecurity }) {
  const t = useTranslations("account.twoStep");
  const api = useAccountApi(kind);
  const invalidate = [ACCOUNT_KEYS.security(kind)];
  const on = account.mfa_enabled;
  const few = on && account.recovery_codes_left <= 3;
  return (
    <Card
      title={t("title")}
      description={t("description")}
      actions={<Badge tone={on ? "success" : "warning"}>{t(on ? "on" : "off")}</Badge>}
    >
      <Row
        label={t("app")}
        value={<p>{t(on ? "appOn" : account.mfa_required ? "appNeeded" : "appOff")}</p>}
        actions={
          <>
            <SetUp kind={kind} replacing={on} />
            {on && !account.mfa_required ? (
              <ActionDialog
                triggerLabel={t("turnOff")}
                title={t("turnOffTitle")}
                description={t("turnOffBody")}
                confirmLabel={t("turnOff")}
                confirmVariant="danger"
                schema={nothing}
                submit={() => api.remove("account/mfa")}
                invalidate={invalidate}
                errorNamespace="account"
              />
            ) : null}
          </>
        }
      />
      {on ? (
        <Row
          label={t("codes")}
          value={
            <>
              <p>{t("codesLeft", { count: account.recovery_codes_left })}</p>
              {few ? (
                <p className="text-sm font-semibold text-warning-ink">{t("codesFew")}</p>
              ) : null}
            </>
          }
          actions={
            <ActionDialog
              triggerLabel={t("newCodes")}
              title={t("newCodes")}
              description={t("newCodesBody")}
              confirmLabel={t("makeCodes")}
              schema={nothing}
              submit={() => api.post<{ recovery_codes: string[] }>("account/mfa/recovery-codes")}
              invalidate={invalidate}
              errorNamespace="account"
              renderResult={(result, close) => (
                <RecoveryCodes
                  codes={result.recovery_codes}
                  doneLabel={t("codesDone")}
                  onDone={close}
                />
              )}
            />
          }
        />
      ) : null}
    </Card>
  );
}

/**
 * Turn two-step on, or move it to a new phone: first the key (asked for when the person presses
 * the button, because asking makes a new one), then a code from the app, then recovery codes.
 */
function SetUp({ kind, replacing }: { kind: AccountKind; replacing: boolean }) {
  const t = useTranslations("account.twoStep");
  const api = useAccountApi(kind);
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null);
  const start = useApiMutation(() => api.post<Enrolment>("account/mfa/setup"), {
    onSuccess: (result) => {
      setEnrolment(result);
      setOpen(true);
    },
  });
  return (
    <>
      <Button
        variant={replacing ? "secondary" : "primary"}
        onClick={() => start.mutate(undefined)}
        disabled={start.isPending}
        loading={start.isPending}
        aria-haspopup="dialog"
      >
        {t(replacing ? "newPhone" : "turnOn")}
      </Button>
      {start.error ? (
        <ApiErrorAlert error={start.error} namespace="account" className="w-full" />
      ) : null}
      <ActionDialog
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (!next) {
            setEnrolment(null);
            // Only now: the dialog still shows the recovery codes until it is closed.
            void queryClient.invalidateQueries({ queryKey: ACCOUNT_KEYS.security(kind) });
          }
        }}
        title={t(replacing ? "newPhone" : "turnOn")}
        description={t(replacing ? "newPhoneBody" : "turnOnBody")}
        confirmLabel={t("confirmCode")}
        schema={codeSchema}
        submit={({ code }) =>
          api.post<{ recovery_codes: string[] }>("account/mfa/setup/confirm", { code })
        }
        errorNamespace="account"
        renderResult={(result, close) => (
          <RecoveryCodes codes={result.recovery_codes} doneLabel={t("codesDone")} onDone={close} />
        )}
      >
        {(errors) => (
          <>
            {enrolment ? <EnrolmentKey enrolment={enrolment} /> : null}
            <CodeInput label={t("code")} error={errors.code} />
          </>
        )}
      </ActionDialog>
    </>
  );
}

function Places({ kind }: { kind: AccountKind }) {
  const t = useTranslations("account.places");
  const api = useAccountApi(kind);
  const places = useApiQuery(ACCOUNT_KEYS.places(kind), () =>
    api.get<{ data: SignedInPlace[] }>("sessions"),
  );
  const end = useApiMutation((id: string) => api.remove(`sessions?id=${encodeURIComponent(id)}`), {
    invalidate: [ACCOUNT_KEYS.places(kind)],
  });
  const heading = useRef<HTMLDivElement>(null);
  return (
    <div ref={heading} tabIndex={-1} className="focus:outline-none">
      <Card
        title={t("title")}
        description={t("description")}
        actions={
          <ActionDialog
            triggerLabel={t("everywhere")}
            title={t("everywhere")}
            description={t("everywhereBody")}
            confirmLabel={t("everywhere")}
            confirmVariant="danger"
            schema={nothing}
            submit={() => signOutEverywhere(kind)}
          />
        }
      >
        {end.error ? <ApiErrorAlert error={end.error} className="mb-4" /> : null}
        <LoadGate state={places}>
          {({ data }) => (
            <ul>
              {data.map((place) => (
                <li
                  key={place.id}
                  className="flex flex-wrap items-center justify-between gap-3 border-t border-border py-3 first:border-t-0 first:pt-0 last:pb-0"
                >
                  <div className="min-w-0 flex-1 basis-60">
                    <p className="flex flex-wrap items-center gap-2 font-semibold text-ink">
                      {place.device ?? t("unknownDevice")}
                      {place.current ? <Badge tone="success">{t("here")}</Badge> : null}
                    </p>
                    <p className="num text-sm text-ink-muted">
                      {t("times", {
                        since: formatDateTime(place.created_at) ?? "",
                        seen: formatDateTime(place.last_seen_at) ?? "",
                      })}
                    </p>
                  </div>
                  {place.current ? null : (
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={end.isPending}
                      aria-label={t("endOne", { device: place.device ?? t("unknownDevice") })}
                      onClick={() =>
                        end.mutate(place.id, { onSuccess: () => heading.current?.focus() })
                      }
                    >
                      {t("end")}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </LoadGate>
      </Card>
    </div>
  );
}
