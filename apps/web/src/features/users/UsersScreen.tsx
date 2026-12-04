"use client";

import { useTranslations } from "next-intl";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { Alert } from "@/components/ui/Alert";
import { Avatar } from "@/components/ui/Avatar";
import { Badge, Pill } from "@/components/ui/Badge";
import { ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { PageHeader } from "@/components/ui/PageHeader";
import { Value } from "@/components/ui/Value";
import { CursorPagination, useCursorStack } from "@/features/students/paging";
import { Link } from "@/i18n/navigation";
import { useStaffCan, useStaffMeQuery } from "@/lib/bff/staff-me";
import { formatDateTime } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import { USER_PAGE_SIZE, useRoles, useUserList } from "./data";
import { isSystemRole, RoleTags, useRoleLabel, UserStatusBadge, useScopeSummary } from "./parts";
import { USER_PERM, type StaffRole, type StaffUser } from "./types";

/**
 * Users and roles (US-102, FR-IAM-010..014): the school's staff with their roles, classes and
 * status; "Add a person" for `user.manage` holders. Each name opens the person's page (the URL
 * holds only their ID). The list waits for /me; when /me cannot be read it is still asked for:
 * the API decides and the screen explains its answer.
 */
export function UsersScreen() {
  const t = useTranslations("school.users");
  const tn = useTranslations("school.nav");
  const me = useStaffMeQuery();
  const can = useStaffCan();
  const pages = useCursorStack();
  // /me unreadable: ask the API anyway (it decides and the table explains its answer).
  const allowed = me.isError || (me.data?.permissions.includes(USER_PERM.manage) ?? false);
  const list = useUserList(pages.cursor, allowed);
  const roles = useRoles(allowed && can(USER_PERM.manage));
  const roleLabel = useRoleLabel(roles.data);
  const scopeSummary = useScopeSummary(roles.data);

  if (me.data && !allowed) {
    return (
      <div className="space-y-5">
        <PageHeader title={t("title")} />
        <Alert tone="warning" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      </div>
    );
  }

  const rows: Loadable<readonly StaffUser[]> =
    list.status === "ready" ? { status: "ready", data: list.data.data } : list;
  const next = list.status === "ready" ? list.data.next_cursor : null;

  const columns: ColumnV2<StaffUser>[] = [
    {
      key: "name",
      header: t("colName"),
      className: "min-w-64",
      cell: (row) => (
        <span className="flex items-center gap-3">
          <Avatar name={row.display_name} decorative />
          <span className="min-w-0">
            <span className="flex flex-wrap items-center gap-2">
              <Link
                href={`/settings/users/${row.id}`}
                className="font-semibold text-primary underline-offset-4 hover:underline"
              >
                {row.display_name}
              </Link>
              {/* Hints before any request: own account (no status change, 409 own_account) and
                  a profile shared with another school (no profile edit, 409 profile_shared). */}
              {me.data?.user_id === row.id ? <Badge tone="info">{t("youBadge")}</Badge> : null}
              {row.profile_shared ? <Badge tone="neutral">{t("sharedBadge")}</Badge> : null}
            </span>
            <span className="block font-mono text-xs break-all text-ink-muted">
              <span className="sr-only">
                {t(row.sign_in_name ? "colSignInName" : "colEmail")}:{" "}
              </span>
              <Value>{row.sign_in_name ?? row.email}</Value>
            </span>
          </span>
        </span>
      ),
    },
    {
      key: "roles",
      header: t("colRoles"),
      cell: (row) => <RoleTags roles={row.roles} label={roleLabel} />,
    },
    { key: "scope", header: t("colScope"), cell: (row) => scopeSummary(row.scopes, row.roles) },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => <UserStatusBadge status={row.status} withdrawn={row.invitation_withdrawn} />,
    },
    {
      key: "last",
      header: t("colLastSignIn"),
      cell: (row) => (
        <span className="num whitespace-nowrap">
          <Value>{formatDateTime(row.last_login_at)}</Value>
        </span>
      ),
    },
  ];

  const roleColumns: ColumnV2<StaffRole>[] = [
    {
      key: "name",
      header: t("colRole"),
      cell: (role) => (
        <span className="flex flex-col gap-0.5">
          <span className="font-semibold">{roleLabel(role.key)}</span>
          {isSystemRole(role.key) ? (
            <span className="text-sm text-ink-muted">{t(`roleJobs.${role.key}`)}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "kind",
      header: t("colRoleKind"),
      cell: (role) =>
        role.is_system ? (
          <Pill variant="tag">{t("roleBuiltIn")}</Pill>
        ) : (
          <Badge tone="violet">{t("roleSchool")}</Badge>
        ),
    },
    {
      key: "key",
      header: t("colRoleKey"),
      defaultHidden: true,
      cell: (role) => <code className="font-mono text-xs">{role.key}</code>,
    },
  ];
  const roleRows: Loadable<readonly StaffRole[]> = roles.data
    ? { status: "ready", data: roles.data }
    : roles.isError
      ? { status: "error" }
      : { status: "loading" };

  const canInvite = can(USER_PERM.manage);
  const paged = pages.hasPrevious || Boolean(next);

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
        actions={
          canInvite ? (
            <>
              <ButtonLink href="/settings/users/list" variant="secondary">
                {t("addMany")}
              </ButtonLink>
              <ButtonLink href="/settings/users/new">
                <Icon name="plus" className="size-4" />
                {t("invite")}
              </ButtonLink>
            </>
          ) : null
        }
      />
      <DataTableV2
        id="users"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={rows}
        rowKey={(row) => row.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
        emptyAction={
          canInvite ? (
            <ButtonLink href="/settings/users/new" variant="secondary">
              {t("invite")}
            </ButtonLink>
          ) : undefined
        }
        footer={
          paged ? (
            <CursorPagination
              label={t("pagesLabel")}
              page={pages.page}
              pageSize={USER_PAGE_SIZE}
              rowCount={rows.status === "ready" ? rows.data.length : 0}
              onPrevious={pages.hasPrevious ? pages.previous : undefined}
              onNext={next ? () => pages.next(next) : undefined}
            />
          ) : undefined
        }
      />
      {roles.fetchStatus !== "idle" || roles.data ? (
        <Card title={t("rolesTitle")} description={t("rolesDescription")}>
          <DataTableV2
            stacked
            caption={t("rolesTitle")}
            captionHidden
            columns={roleColumns}
            state={roleRows}
            rowKey={(role) => role.key}
            emptyTitle={t("rolesEmpty")}
          />
        </Card>
      ) : null}
    </div>
  );
}
