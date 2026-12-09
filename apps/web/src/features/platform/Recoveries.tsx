"use client";

import type { AccountRecovery, RecoveryDone, SchoolOwner } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { useState } from "react";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { SecretOnce } from "@/components/ui/SecretOnce";
import type { Column } from "@/components/ui/Table";
import { DataTableV2 } from "@/components/console/DataTableV2";
import { Link } from "@/i18n/navigation";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatDateTime } from "@/lib/format";
import { LIST_PAGE_SIZE, PK, useCan, useOperatorMe, usePagedList } from "./data";
import { MonoTime } from "./pills";
import { ShowMore } from "./ShowMore";

/**
 * Somebody is locked out and two operators help (ADR-0080 decision 8; docs/16 §5.20; FR-ACC-084,
 * FR-ACC-092..094): a colleague who lost the phone, or a school's owner. The first operator checks
 * the person and asks; a different one confirms. UX only: the API checks every step.
 */

const TONE: Record<AccountRecovery["status"], BadgeTone> = {
  requested: "warning",
  done: "success",
  withdrawn: "neutral",
  expired: "neutral",
};

/** What the second operator gets once: to read out, never to send. */
function Credential({
  name,
  password,
  until,
  onDone,
}: {
  name: string;
  password: string;
  until: string;
  onDone: () => void;
}) {
  const t = useTranslations("platform.recoveries");
  const tc = useTranslations("common");
  return (
    <div className="space-y-4">
      <p className="text-sm">{t("credentialHow", { date: formatDateTime(until) ?? "" })}</p>
      <dl className="text-sm">
        <dt className="text-ink-muted">{t("signInName")}</dt>
        <dd className="text-base font-semibold break-anywhere text-ink">{name}</dd>
      </dl>
      <SecretOnce
        label={t("oneTimePassword")}
        secret={password}
        doneLabel={tc("done")}
        onDone={onDone}
      />
    </div>
  );
}

/** Requests of one school, or (operators page) every request this operator may act on. */
export function RecoveryRequests({ schoolId }: { schoolId?: string }) {
  const t = useTranslations("platform.recoveries");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  const meId = useOperatorMe()?.operator_id;
  // Outside the row: the list is read again at once, and the row's dialog goes with its button.
  // The one-time password must stay until the operator says they have read it out.
  const [done, setDone] = useState<RecoveryDone | null>(null);
  const list = usePagedList([...PK.recoveries, schoolId ?? "all"], (cursor) =>
    unwrap(
      api.GET("/api/v1/platform/recoveries", {
        params: {
          query: {
            limit: LIST_PAGE_SIZE,
            ...(schoolId ? { tenant_id: schoolId } : {}),
            ...(cursor ? { cursor } : {}),
          },
        },
      }),
    ),
  );
  const who = (row: AccountRecovery) => row.operator_name ?? row.owner_name ?? t("someOwner");
  const columns: Column<AccountRecovery>[] = [
    {
      key: "what",
      header: t("colWhat"),
      cell: (row) => (
        <span className="flex min-w-40 flex-col">
          <span className="font-semibold">{t(`kinds.${row.kind}`)}</span>
          <span className="text-sm text-ink-muted">
            {row.tenant_id && !schoolId ? (
              <Link
                href={`/platform/schools/${row.tenant_id}?tab=owners`}
                className="font-semibold text-primary underline underline-offset-4"
              >
                {t("openSchool")}
              </Link>
            ) : (
              who(row)
            )}
          </span>
        </span>
      ),
    },
    {
      key: "asked",
      header: t("colAsked"),
      cell: (row) => (
        <span className="flex flex-col">
          <span>{row.requested_by_name}</span>
          <MonoTime value={row.created_at} />
        </span>
      ),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => (
        <span className="flex flex-col items-start gap-1">
          <Badge tone={TONE[row.status]}>{t(`statuses.${row.status}`)}</Badge>
          {row.confirm_by ? (
            <span className="text-xs text-ink-muted">
              {t("confirmBy", { date: formatDateTime(row.confirm_by) ?? "" })}
            </span>
          ) : null}
          {row.confirmed_by_name ? (
            <span className="text-xs text-ink-muted">
              {t("confirmedBy", { name: row.confirmed_by_name })}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "actions",
      header: tc("actions"),
      cell: (row) => {
        if (row.status !== "requested" || meId === undefined || row.operator_id === meId) {
          return null;
        }
        const params = { path: { recovery_id: row.id } };
        if (row.requested_by === meId) {
          return (
            <span className="flex flex-col items-start gap-1">
              <ActionDialog
                triggerLabel={t("withdraw")}
                triggerSize="sm"
                triggerDescription={who(row)}
                title={t("withdrawTitle")}
                description={t("withdrawBody")}
                confirmLabel={t("withdraw")}
                stepUp
                schema={z.object({})}
                errorNamespace="platform.recoveries"
                invalidate={[PK.recoveries]}
                submit={() =>
                  unwrap(api.POST("/api/v1/platform/recoveries/{recovery_id}/withdraw", { params }))
                }
              />
              <span className="text-xs text-ink-muted">{t("waitingForSecond")}</span>
            </span>
          );
        }
        return (
          <ActionDialog
            triggerLabel={t("confirm")}
            triggerSize="sm"
            triggerVariant="danger"
            triggerDescription={who(row)}
            title={t(`confirmTitles.${row.kind}`, { name: who(row) })}
            description={t(`confirmBodies.${row.kind}`)}
            note={t("secondNote", { name: row.requested_by_name ?? "" })}
            confirmLabel={t("confirm")}
            confirmVariant="danger"
            stepUp
            schema={z.object({})}
            errorNamespace="platform.recoveries"
            invalidate={[PK.recoveries]}
            submit={() =>
              unwrap(api.POST("/api/v1/platform/recoveries/{recovery_id}/confirm", { params }))
            }
            onSuccess={(result) => setDone(result)}
          />
        );
      },
    },
  ];
  return (
    <>
      {done?.credential ? (
        <section
          aria-label={t("oneTimePassword")}
          className="mb-4 max-w-xl rounded-xl border border-border bg-surface p-5"
        >
          <Credential
            name={done.credential.sign_in_name}
            password={done.credential.one_time_password}
            until={done.credential.expires_at}
            onDone={() => setDone(null)}
          />
        </section>
      ) : null}
      {done && !done.credential ? (
        <Alert tone="success" live className="mb-4">
          {t("authenticatorGone")}
        </Alert>
      ) : null}
      <DataTableV2
        id="platform.recoveries"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={list.state}
        rowKey={(row) => row.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      <ShowMore list={list} />
    </>
  );
}

const ticked = z.literal("on", { error: "tickToGoOn" }).transform(() => true as const);
const askSchema = z.object({
  what: z.enum(["password", "two_step"], { error: "chooseOption" }),
  written_request: ticked,
  called_back: ticked,
});

function Tick({ name, label, error }: { name: string; label: string; error?: string | undefined }) {
  const id = `recovery-${name}`;
  return (
    <div className="space-y-1">
      <div className="flex items-start gap-2 text-sm">
        <input
          id={id}
          name={name}
          type="checkbox"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : undefined}
          className="mt-1 size-4 accent-primary"
        />
        <label htmlFor={id}>{label}</label>
      </div>
      {error ? (
        <p id={`${id}-error`} className="text-sm font-semibold text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}

/** School page, "Locked-out owner": the owners, and asking a second operator to help one. */
export function OwnerAccessTab({ schoolId, dedicated }: { schoolId: string; dedicated: boolean }) {
  const t = useTranslations("platform.recoveries");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  const path = { tenant_id: schoolId };
  const owners = useApiQuery(
    [...PK.tenant(schoolId), "owners"],
    async () =>
      (await unwrap(api.GET("/api/v1/platform/tenants/{tenant_id}/owners", { params: { path } })))
        .data,
    { enabled: !dedicated },
  );
  if (dedicated) return <Alert tone="info">{t("dedicated")}</Alert>;
  const columns: Column<SchoolOwner>[] = [
    {
      key: "name",
      header: t("colOwner"),
      // The owner's name and the note under it keep room on a tablet (FR-QA5-242).
      className: "min-w-48",
      cell: (row) => (
        <>
          <span className="font-semibold">{row.display_name}</span>
          {row.works_elsewhere ? (
            <span className="block text-sm text-ink-muted">{t("worksElsewhere")}</span>
          ) : null}
        </>
      ),
    },
    {
      key: "password",
      header: t("colPassword"),
      className: "min-w-36",
      cell: (row) =>
        !row.has_password
          ? t("noPassword")
          : row.email_confirmed
            ? t("canReset")
            : t("cannotReset"),
    },
    {
      key: "two_step",
      header: t("colTwoStep"),
      cell: (row) => (row.two_step ? tc("yes") : tc("no")),
    },
    {
      key: "last",
      header: t("colLastSignIn"),
      cell: (row) => <MonoTime value={row.last_sign_in_at} />,
    },
    {
      key: "actions",
      header: tc("actions"),
      cell: (row) => (
        <ActionDialog
          triggerLabel={t("ask")}
          triggerSize="sm"
          triggerDescription={row.display_name}
          title={t("askTitle", { name: row.display_name })}
          description={t("askBody")}
          note={t("askNote")}
          confirmLabel={t("askSend")}
          stepUp
          schema={askSchema}
          errorNamespace="platform.recoveries"
          invalidate={[PK.recoveries]}
          submit={(data) =>
            unwrap(
              api.POST("/api/v1/platform/tenants/{tenant_id}/owner-recoveries", {
                params: { path },
                body: { membership_id: row.membership_id, ...data },
              }),
            )
          }
        >
          {(errors) => (
            <>
              <fieldset className="space-y-2">
                <legend className="text-sm font-semibold">{t("whatLost")}</legend>
                {(["two_step", "password"] as const).map((what) => (
                  <label key={what} className="flex items-start gap-2 text-sm">
                    <input
                      type="radio"
                      name="what"
                      value={what}
                      disabled={what === "two_step" && !row.two_step}
                      className="mt-1 size-4 accent-primary"
                    />
                    <span>{t(`what.${what}`)}</span>
                  </label>
                ))}
                {errors.what ? (
                  <p className="text-sm font-semibold text-danger">{errors.what}</p>
                ) : null}
              </fieldset>
              <Tick
                name="written_request"
                label={t("writtenRequest")}
                error={errors.written_request}
              />
              <Tick name="called_back" label={t("calledBack")} error={errors.called_back} />
            </>
          )}
        </ActionDialog>
      ),
    },
  ];
  return (
    <div className="space-y-6">
      <p className="max-w-2xl text-sm text-ink-muted">{t("tabIntro")}</p>
      <DataTableV2
        id="platform.school-owners"
        stacked
        caption={t("ownersCaption")}
        captionHidden
        columns={columns}
        state={owners}
        rowKey={(row) => row.membership_id}
        emptyTitle={t("noOwnersTitle")}
        emptyBody={t("noOwnersBody")}
      />
      <h3 className="text-base font-semibold">{t("title")}</h3>
      <RecoveryRequests schoolId={schoolId} />
    </div>
  );
}

/** Operators page: what waits for a second operator. */
export function RecoveriesCard() {
  const t = useTranslations("platform.recoveries");
  const can = useCan();
  if (!can("platform.identity.recover") && !can("platform.operators.manage")) return null;
  return (
    <Card title={t("title")} description={t("cardBody")}>
      <RecoveryRequests />
    </Card>
  );
}
