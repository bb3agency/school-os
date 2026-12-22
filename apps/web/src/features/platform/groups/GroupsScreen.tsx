"use client";

import { useLocale, useTranslations } from "next-intl";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Link, useRouter } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { formatCount } from "@/lib/format";
import { LIST_PAGE_SIZE, useCan, usePagedList } from "../data";
import { ShowMore } from "../ShowMore";
import { GROUPS_MANAGE, GROUPS_READ, GROUP_KEYS, GROUP_KINDS, type SchoolGroup } from "./data";
import { newGroupSchema } from "./schemas";

export function GroupStatusPill({ status }: { status: SchoolGroup["status"] }) {
  const t = useTranslations("platform.groups.status");
  return (
    <Pill variant={status === "active" ? "done" : "tag"} size="sm" icon={null}>
      {t(status)}
    </Pill>
  );
}

/** The fields of a new group (also used in the edit dialog). */
export function GroupFields({
  errors,
  initial,
}: {
  errors: Record<string, string | undefined>;
  initial?: Partial<SchoolGroup> | null;
}) {
  const t = useTranslations("platform.groups");
  return (
    <>
      <TextField
        name="name"
        label={t("name")}
        hint={t("nameHint")}
        error={errors.name}
        defaultValue={initial?.name ?? undefined}
        maxLength={200}
        autoComplete="off"
      />
      <TextField
        name="legal_name"
        label={t("legalName")}
        hint={t("legalNameHint")}
        error={errors.legal_name}
        defaultValue={initial?.legal_name ?? undefined}
        maxLength={200}
        autoComplete="off"
      />
      <SelectField
        name="kind"
        label={t("kind")}
        error={errors.kind}
        defaultValue={initial?.kind ?? "trust"}
        options={GROUP_KINDS.map((value) => ({ value, label: t(`kinds.${value}`) }))}
      />
      <div className="grid gap-4 md:grid-cols-2">
        <TextField
          name="gstin"
          label={t("gstin")}
          hint={t("gstinHint")}
          error={errors.gstin}
          defaultValue={initial?.gstin ?? undefined}
          maxLength={15}
          spellCheck={false}
          autoComplete="off"
        />
        <TextField
          name="pan"
          label={t("pan")}
          error={errors.pan}
          defaultValue={initial?.pan ?? undefined}
          maxLength={10}
          spellCheck={false}
          autoComplete="off"
        />
      </div>
      <TextAreaField
        name="notes"
        label={t("notes")}
        hint={t("notesHint")}
        error={errors.notes}
        defaultValue={initial?.notes ?? undefined}
        maxLength={1000}
        rows={3}
      />
    </>
  );
}

/**
 * School groups (FA-09; ADR-0069; FR-PLT-035): trusts, societies and companies that run several
 * schools. A group with its own billing account gets one consolidated invoice a month for its
 * schools. Creating one needs `platform.groups.manage` and a fresh MFA sign-in.
 */
export function GroupsScreen() {
  const t = useTranslations("platform.groups");
  const tn = useTranslations("platform.nav");
  const locale = useLocale() as Locale;
  const api = useBffClient("operator");
  const can = useCan();
  const router = useRouter();
  const list = usePagedList(GROUP_KEYS.list, (cursor) =>
    unwrap(
      api.GET("/api/v1/platform/groups", {
        params: { query: { limit: LIST_PAGE_SIZE, ...(cursor ? { cursor } : {}) } },
      }),
    ),
  );

  if (!can(GROUPS_READ)) {
    return (
      <div className="space-y-6">
        <PageHeader title={t("title")} />
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }

  const columns: ColumnV2<SchoolGroup>[] = [
    {
      key: "name",
      stack: "title",
      header: t("colName"),
      cell: (row) => (
        <Link
          href={`/platform/groups/${row.id}`}
          className="font-semibold break-words text-primary underline-offset-4 after:absolute after:inset-0 hover:underline"
        >
          {row.name}
        </Link>
      ),
    },
    {
      key: "legal",
      stack: "wide",
      header: t("colLegalName"),
      cell: (row) => <span className="block max-w-md break-words">{row.legal_name}</span>,
    },
    { key: "kind", header: t("colKind"), cell: (row) => t(`kinds.${row.kind}`) },
    {
      key: "schools",
      header: t("colSchools"),
      numeric: true,
      cell: (row) => formatCount(row.school_count, locale) ?? "0",
    },
    {
      key: "billing",
      header: t("colBilling"),
      cell: (row) => (row.has_billing_account ? t("billingTogether") : t("billingEach")),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => <GroupStatusPill status={row.status} />,
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
        actions={
          can(GROUPS_MANAGE) ? (
            <ActionDialog
              triggerLabel={t("create")}
              triggerVariant="primary"
              title={t("createTitle")}
              description={t("createBody")}
              confirmLabel={t("create")}
              stepUp
              schema={newGroupSchema}
              invalidate={[GROUP_KEYS.all]}
              errorNamespace="platform.groups"
              submit={(data, idempotencyKey) =>
                unwrap(
                  api.POST("/api/v1/platform/groups", {
                    headers: { "Idempotency-Key": idempotencyKey },
                    body: data,
                  }),
                )
              }
              onSuccess={(created) => router.push(`/platform/groups/${created.id}`)}
            >
              {(errors) => <GroupFields errors={errors} />}
            </ActionDialog>
          ) : undefined
        }
      />
      <DataTableV2
        id="platform.groups"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={
          list.state.status === "ready"
            ? { status: "ready", data: [...list.state.data] }
            : list.state
        }
        rowKey={(row) => row.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      <ShowMore list={list} />
    </div>
  );
}
