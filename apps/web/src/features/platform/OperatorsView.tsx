"use client";

import { PLATFORM_ROLES, type Operator, type PlatformRole } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Avatar } from "@/components/ui/Avatar";
import { Badge, Pill } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { DataTableV2 } from "@/components/console/DataTableV2";
import type { Column } from "@/components/ui/Table";
import { personTone } from "@/features/status";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formList } from "@/lib/forms";
import { ready } from "@/lib/loadable";
import { email, requiredInt, text } from "@/lib/validation";
import { PK, ifMatch, useCan, useOperatorMe } from "./data";
import { MonoTime } from "./pills";
import { RecoveriesCard } from "./Recoveries";

const roles = z.array(z.enum(PLATFORM_ROLES)).min(1, { error: "chooseRole" });

const inviteSchema = z.object({
  display_name: text(200),
  email,
  roles,
});

/**
 * The colleague's `version` when the dialog opened goes back as If-Match (FR-QA5-120): when another
 * owner changed the roles meanwhile the API answers 412 instead of quietly undoing that change.
 */
const rolesSchema = z.object({ roles, version: requiredInt(1, 2_147_483_647) });
const extraRoles = (form: HTMLFormElement) => ({ roles: formList(form, "roles") });

function RoleCheckboxes({
  error,
  selected = [],
}: {
  error?: string | undefined;
  selected?: readonly PlatformRole[];
}) {
  const t = useTranslations("platform.operators");
  return (
    <fieldset className="space-y-2" aria-describedby={error ? "operator-roles-error" : undefined}>
      <legend className="text-sm font-semibold">{t("colRoles")}</legend>
      {PLATFORM_ROLES.map((role) => (
        <div key={role} className="flex items-start gap-2 text-sm">
          <input
            id={`operator-role-${role}`}
            type="checkbox"
            name="roles"
            value={role}
            defaultChecked={selected.includes(role)}
            aria-describedby={`operator-role-${role}-hint`}
            className="mt-1 size-4 accent-primary"
          />
          <div>
            <label htmlFor={`operator-role-${role}`} className="font-semibold">
              {t(`roles.${role}`)}
            </label>
            <p id={`operator-role-${role}-hint`} className="text-ink-muted">
              {t(`roleHints.${role}`)}
            </p>
          </div>
        </div>
      ))}
      {error ? (
        <p id="operator-roles-error" className="text-sm font-semibold text-danger">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}

/** FR-PLT-028, FR-ACC-081..084 (docs/16 §5.16): invite, roles, links, deactivate (all step-up). */
export function OperatorsScreen() {
  const t = useTranslations("platform.operators");
  const tc = useTranslations("common");
  const tn = useTranslations("platform.nav");
  const tstatus = useTranslations("status.person");
  const api = useBffClient("operator");
  const me = useOperatorMe();
  // UX only: the API checks platform.operators.manage on every call (FR-PLT-028).
  const manage = useCan()("platform.operators.manage");
  const operators = useApiQuery(
    [...PK.operators, "list"],
    async () =>
      (await unwrap(api.GET("/api/v1/platform/operators", { params: { query: { limit: 200 } } })))
        .data,
  );

  const columns: Column<Operator>[] = [
    {
      key: "name",
      header: t("colName"),
      cell: (row) => (
        <span className="flex min-w-48 items-center gap-3">
          <Avatar name={row.display_name} size="sm" decorative />
          <span className="flex min-w-0 flex-col">
            <span className="font-semibold text-ink">
              {row.display_name}
              {me?.operator_id === row.id ? (
                <span className="ml-2 align-middle">
                  <Pill variant="dark">{t("you")}</Pill>
                </span>
              ) : null}
            </span>
            <span className="text-xs break-all text-ink-muted">{row.email}</span>
          </span>
        </span>
      ),
    },
    {
      key: "roles",
      header: t("colRoles"),
      cell: (row) => (
        <ul className="flex flex-wrap gap-1.5" aria-label={t("colRoles")}>
          {row.roles.map((role) => (
            <li key={role}>
              <Badge tone="violet">{t(`roles.${role}`)}</Badge>
            </li>
          ))}
        </ul>
      ),
    },
    {
      key: "mfa",
      header: t("colMfa"),
      cell: (row) =>
        row.mfa_enrolled ? (
          <Badge tone="success">{t("mfaOn")}</Badge>
        ) : (
          <Badge tone="danger">{t("mfaOff")}</Badge>
        ),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => <Badge tone={personTone[row.status]}>{tstatus(row.status)}</Badge>,
    },
    {
      key: "last",
      header: t("colLastSignIn"),
      cell: (row) => <MonoTime value={row.last_login_at} />,
    },
    {
      key: "actions",
      header: tc("actions"),
      cell: (row) => {
        const self = me?.operator_id === row.id;
        if (row.status === "deactivated" || !manage) return null;
        if (self) return <span className="text-sm text-ink-muted">{t("you")}</span>;
        return (
          <div className="relative flex flex-wrap gap-2">
            <ActionDialog
              triggerLabel={t("changeRoles")}
              triggerSize="sm"
              triggerDescription={row.display_name}
              title={t("changeRolesTitle", { name: row.display_name })}
              description={t("changeRolesBody")}
              confirmLabel={tc("save")}
              stepUp
              schema={rolesSchema}
              extra={extraRoles}
              invalidate={[PK.operators]}
              submit={(data) =>
                unwrap(
                  api.PUT("/api/v1/platform/operators/{operator_id}/roles", {
                    params: {
                      path: { operator_id: row.id },
                      header: { "If-Match": ifMatch(data.version) },
                    },
                    body: { roles: data.roles },
                  }),
                )
              }
            >
              {(errors) => (
                <>
                  <input type="hidden" name="version" defaultValue={row.version} />
                  <RoleCheckboxes error={errors.roles} selected={row.roles} />
                </>
              )}
            </ActionDialog>
            <ActionDialog
              triggerLabel={t(row.status === "invited" ? "sendSetUp" : "sendReset")}
              triggerSize="sm"
              triggerDescription={row.display_name}
              title={t(row.status === "invited" ? "sendSetUpTitle" : "sendResetTitle", {
                name: row.display_name,
              })}
              description={t(row.status === "invited" ? "sendSetUpBody" : "sendResetBody", {
                email: row.email,
              })}
              confirmLabel={t("sendLink")}
              stepUp
              schema={z.object({})}
              errorNamespace="platform.operators"
              submit={() =>
                unwrap(
                  api.POST("/api/v1/platform/operators/{operator_id}/send-link", {
                    params: { path: { operator_id: row.id } },
                  }),
                )
              }
            />
            {row.status === "active" ? (
              <ActionDialog
                triggerLabel={t("lostPhone")}
                triggerSize="sm"
                triggerDescription={row.display_name}
                title={t("lostPhoneTitle", { name: row.display_name })}
                description={t("lostPhoneBody")}
                note={t("lostPhoneNote")}
                confirmLabel={t("lostPhoneAsk")}
                stepUp
                schema={z.object({})}
                errorNamespace="platform.operators"
                invalidate={[PK.recoveries]}
                submit={() =>
                  unwrap(
                    api.POST("/api/v1/platform/operators/{operator_id}/two-step-reset", {
                      params: { path: { operator_id: row.id } },
                    }),
                  )
                }
              />
            ) : null}
            <ActionDialog
              triggerLabel={t("deactivate")}
              triggerSize="sm"
              triggerVariant="danger"
              triggerDescription={row.display_name}
              title={t("deactivateTitle", { name: row.display_name })}
              description={t("deactivateBody")}
              confirmLabel={t("deactivate")}
              confirmVariant="danger"
              stepUp
              schema={z.object({})}
              errorNamespace="platform.operators"
              invalidate={[PK.operators]}
              submit={() =>
                unwrap(
                  api.POST("/api/v1/platform/operators/{operator_id}/deactivate", {
                    params: { path: { operator_id: row.id } },
                  }),
                )
              }
            />
          </div>
        );
      },
    },
  ];

  const roleColumns: Column<PlatformRole>[] = [
    {
      key: "name",
      header: t("colRole"),
      cell: (role) => <Badge tone="violet">{t(`roles.${role}`)}</Badge>,
    },
    { key: "hint", header: t("colRoleHint"), cell: (role) => t(`roleHints.${role}`) },
    {
      key: "key",
      header: t("colRoleKey"),
      cell: (role) => <code className="font-mono text-xs">{role}</code>,
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
        actions={
          manage ? (
            <ActionDialog
              triggerLabel={t("invite")}
              triggerVariant="primary"
              title={t("inviteDialogTitle")}
              description={t("inviteDialogBody")}
              confirmLabel={t("inviteSend")}
              stepUp
              schema={inviteSchema}
              errorNamespace="platform.operators"
              extra={extraRoles}
              invalidate={[PK.operators]}
              submit={(data, key) =>
                unwrap(
                  api.POST("/api/v1/platform/operators", {
                    params: { header: { "Idempotency-Key": key } },
                    body: data,
                  }),
                )
              }
            >
              {(errors) => (
                <>
                  <TextField
                    name="display_name"
                    label={t("inviteName")}
                    error={errors.display_name}
                    autoComplete="off"
                  />
                  <TextField
                    name="email"
                    type="email"
                    label={t("inviteEmail")}
                    hint={t("inviteEmailHint")}
                    error={errors.email}
                    autoComplete="off"
                  />
                  <RoleCheckboxes error={errors.roles} />
                </>
              )}
            </ActionDialog>
          ) : undefined
        }
      />
      <DataTableV2
        id="platform.operators"
        // Phones: one card per row (docs/17 §5.7).
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={operators}
        rowKey={(row) => row.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      <RecoveriesCard />
      <Card title={t("rolesTitle")} description={t("twoPersonNote")}>
        <DataTableV2
          id="platform.operator-roles"
          caption={t("rolesTitle")}
          captionHidden
          columns={roleColumns}
          state={ready(PLATFORM_ROLES)}
          rowKey={(role) => role}
          emptyTitle={t("emptyTitle")}
        />
      </Card>
    </div>
  );
}
