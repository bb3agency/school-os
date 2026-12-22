"use client";

import { useLocale, useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import * as z from "@/lib/zod";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { Combobox } from "@/components/form/Combobox";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Value } from "@/components/ui/Value";
import { known, subscriptionTone } from "@/features/status";
import { Link, useRouter } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { ApiError, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatDate, formatInr } from "@/lib/format";
import { billingAccountSchema } from "../billing-account";
import { BillingAccountFields } from "../BillingAccountFields";
import { PK, ifMatch, useCan, useSchoolDirectory, usePagedList } from "../data";
import { InvoiceTable } from "../InvoiceTable";
import { Figure, SchoolStatusPill, TierTag } from "../pills";
import { ShowMore } from "../ShowMore";
import {
  GROUPS_MANAGE,
  GROUPS_READ,
  GROUP_KEYS,
  MONTH_PATTERN,
  currentMonth,
  linesBySchool,
  type GroupInvoicePreview,
  type SchoolGroupDetail,
  type SchoolGroupSchool,
} from "./data";
import { attachSchema, newGroupSchema } from "./schemas";
import { GroupFields, GroupStatusPill } from "./GroupsScreen";

const INVOICES_READ = "platform.invoices.read";
const INVOICES_MANAGE = "platform.invoices.manage";

/**
 * One school group (FA-09; ADR-0069): its schools (attach and detach, FR-PLT-038/039), its
 * billing account (FR-PLT-040) and its consolidated invoice for a month (preview and draft,
 * FR-PLT-045/046). The draft is issued, paid and voided on the ordinary invoice screens.
 * Every change needs `platform.groups.manage` (or `platform.invoices.manage` for the invoice)
 * and a fresh MFA sign-in where the API asks for one.
 */
export function GroupDetailScreen({ groupId }: { groupId: string }) {
  const t = useTranslations("platform.groups");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const api = useBffClient("operator");
  const can = useCan();
  const path = { group_id: groupId };
  const group = useApiQuery(
    GROUP_KEYS.detail(groupId),
    () => unwrap(api.GET("/api/v1/platform/groups/{group_id}", { params: { path } })),
    { enabled: can(GROUPS_READ) },
  );

  if (!can(GROUPS_READ)) {
    return (
      <div className="space-y-6">
        <PageHeader title={t("detailTitle")} />
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }
  if (group.status === "loading") return <LoadingState label={tc("loading")} />;
  if (group.status !== "ready") {
    const notFound = group.status === "error" && group.reason === "not_found";
    return (
      <div className="space-y-6">
        <PageHeader
          breadcrumb={[
            { label: tn("dashboard"), href: "/platform" },
            { label: t("title"), href: "/platform/groups" },
            { label: t("detailTitle") },
          ]}
          title={t("detailTitle")}
        />
        <Alert
          tone={notFound ? "warning" : "danger"}
          title={notFound ? t("detailNotFoundTitle") : tc("loadErrorTitle")}
        >
          {notFound
            ? t("detailNotFoundBody")
            : group.status === "error" && group.reason
              ? te(`load.${group.reason}`)
              : tc("loadErrorBody")}
        </Alert>
        <Link href="/platform/groups" className={buttonClasses("secondary")}>
          {t("backToGroups")}
        </Link>
      </div>
    );
  }
  const data = group.data;
  const manage = can(GROUPS_MANAGE);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t(`kinds.${data.kind}`)}
        title={data.name}
        description={data.legal_name}
        breadcrumb={[
          { label: tn("dashboard"), href: "/platform" },
          { label: t("title"), href: "/platform/groups" },
          { label: data.name },
        ]}
        badge={<GroupStatusPill status={data.status} />}
        actions={manage ? <GroupActions group={data} /> : undefined}
      />
      <SchoolsCard group={data} />
      <GroupBillingAccountCard groupId={groupId} />
      {can(INVOICES_READ) ? <ConsolidatedInvoiceCard group={data} /> : null}
    </div>
  );
}

function GroupActions({ group }: { group: SchoolGroupDetail }) {
  const t = useTranslations("platform.groups");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  const path = { group_id: group.id };
  const headers = { "If-Match": ifMatch(group.version) };
  return (
    <div className="flex flex-wrap gap-2">
      <ActionDialog
        triggerLabel={tc("edit")}
        title={t("editTitle")}
        confirmLabel={tc("save")}
        stepUp
        schema={newGroupSchema}
        invalidate={[GROUP_KEYS.all]}
        errorNamespace="platform.groups"
        submit={(data) =>
          unwrap(
            api.PATCH("/api/v1/platform/groups/{group_id}", {
              params: { path, header: headers },
              body: data,
            }),
          )
        }
      >
        {(errors) => <GroupFields errors={errors} initial={group} />}
      </ActionDialog>
      {group.status === "active" ? (
        <ActionDialog
          triggerLabel={t("archive")}
          triggerVariant="ghost"
          title={t("archiveTitle")}
          description={t("archiveBody")}
          consequence={t("archiveConsequence")}
          confirmLabel={t("archive")}
          confirmVariant="danger"
          stepUp
          schema={z.object({})}
          invalidate={[GROUP_KEYS.all]}
          errorNamespace="platform.groups"
          submit={() =>
            unwrap(
              api.PATCH("/api/v1/platform/groups/{group_id}", {
                params: { path, header: headers },
                body: { status: "archived" },
              }),
            )
          }
        />
      ) : null}
    </div>
  );
}

function SubscriptionBadge({ status }: { status: string | null | undefined }) {
  const tsub = useTranslations("status.subscription");
  const value = status ? known(subscriptionTone, status) : null;
  if (!value) return <Value>{null}</Value>;
  return <Badge tone={subscriptionTone[value]}>{tsub(value)}</Badge>;
}

function SchoolsCard({ group }: { group: SchoolGroupDetail }) {
  const t = useTranslations("platform.groups");
  const api = useBffClient("operator");
  const can = useCan();
  const manage = can(GROUPS_MANAGE);
  const { schools } = useSchoolDirectory();
  const attached = new Set((group.schools ?? []).map((school) => school.tenant_id));
  const options = schools
    .filter((school) => !attached.has(school.tenant_id))
    .map((school) => ({
      value: school.tenant_id,
      label: `${school.school_name} (${school.code})`,
    }));
  const invalidate = [GROUP_KEYS.all, PK.tenants] as const;

  const columns: ColumnV2<SchoolGroupSchool>[] = [
    {
      key: "school",
      stack: "title",
      header: t("colSchool"),
      cell: (row) => (
        <Link
          href={`/platform/schools/${row.tenant_id}`}
          className="font-semibold break-words text-primary underline-offset-4 hover:underline"
        >
          {row.school_name}
        </Link>
      ),
    },
    {
      key: "code",
      header: t("colCode"),
      cell: (row) => <span className="font-mono text-xs">{row.tenant_code}</span>,
    },
    { key: "tier", header: t("colTier"), cell: (row) => <TierTag tier={row.mode} /> },
    {
      key: "status",
      header: t("colSchoolStatus"),
      cell: (row) => <SchoolStatusPill status={row.tenant_status} />,
    },
    {
      key: "subscription",
      header: t("colSubscription"),
      cell: (row) => <SubscriptionBadge status={row.subscription_status} />,
    },
    {
      key: "attached",
      header: t("colAttached"),
      cell: (row) => <Value>{formatDate(row.attached_at)}</Value>,
    },
    ...(manage
      ? [
          {
            key: "actions",
            header: t("colActions"),
            cell: (row: SchoolGroupSchool) => (
              <ActionDialog
                triggerLabel={t("detach")}
                triggerSize="sm"
                triggerVariant="ghost"
                triggerDescription={t("detachFor", { school: row.school_name })}
                title={t("detachTitle", { school: row.school_name })}
                description={t("detachBody")}
                consequence={t("detachConsequence")}
                confirmLabel={t("detach")}
                confirmVariant="danger"
                stepUp
                schema={z.object({})}
                invalidate={invalidate}
                errorNamespace="platform.groups"
                submit={() =>
                  unwrap(
                    api.DELETE("/api/v1/platform/groups/{group_id}/schools/{tenant_id}", {
                      params: { path: { group_id: group.id, tenant_id: row.tenant_id } },
                    }),
                  )
                }
              />
            ),
          },
        ]
      : []),
  ];

  return (
    <Card
      title={t("schoolsTitle")}
      description={t("schoolsBody")}
      actions={
        manage && group.status === "active" ? (
          <ActionDialog
            triggerLabel={t("attach")}
            triggerSize="sm"
            title={t("attachTitle")}
            description={t("attachBody")}
            confirmLabel={t("attach")}
            stepUp
            schema={attachSchema}
            invalidate={invalidate}
            errorNamespace="platform.groups"
            submit={(data) =>
              unwrap(
                api.POST("/api/v1/platform/groups/{group_id}/schools", {
                  params: { path: { group_id: group.id } },
                  body: data,
                }),
              )
            }
          >
            {(errors) => (
              <Combobox
                name="tenant_id"
                label={t("school")}
                hint={t("schoolHint")}
                error={errors.tenant_id}
                options={options}
              />
            )}
          </ActionDialog>
        ) : undefined
      }
    >
      <DataTableV2
        id="platform.groups.schools"
        stacked
        caption={t("schoolsTitle")}
        captionHidden
        columns={columns}
        state={{ status: "ready", data: [...(group.schools ?? [])] }}
        rowKey={(row) => row.tenant_id}
        emptyTitle={t("schoolsEmptyTitle")}
        emptyBody={t("schoolsEmptyBody")}
      />
    </Card>
  );
}

function GroupBillingAccountCard({ groupId }: { groupId: string }) {
  const t = useTranslations("platform.billingAccount");
  const tg = useTranslations("platform.groups");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  const can = useCan();
  const key = GROUP_KEYS.account(groupId);
  const account = useApiQuery(key, async () => {
    try {
      return await unwrap(
        api.GET("/api/v1/platform/groups/{group_id}/billing-account", {
          params: { path: { group_id: groupId } },
        }),
      );
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  });
  const data = account.status === "ready" ? account.data : null;
  return (
    <Card
      title={tg("billingTitle")}
      description={tg("billingBody")}
      actions={
        can(GROUPS_MANAGE) && account.status === "ready" ? (
          <ActionDialog
            triggerLabel={data ? tc("edit") : tg("addBilling")}
            triggerSize="sm"
            title={t("editTitle")}
            description={t("editBody")}
            confirmLabel={tc("save")}
            stepUp
            schema={billingAccountSchema()}
            invalidate={[GROUP_KEYS.all]}
            errorNamespace="platform.groups"
            submit={(input) =>
              unwrap(
                api.PUT("/api/v1/platform/groups/{group_id}/billing-account", {
                  params: {
                    path: { group_id: groupId },
                    ...(data ? { header: { "If-Match": ifMatch(data.version) } } : {}),
                  },
                  body: input,
                }),
              )
            }
          >
            {(errors) => (
              <BillingAccountFields errors={errors} initial={data} idPrefix="group-billing" />
            )}
          </ActionDialog>
        ) : undefined
      }
    >
      {account.status === "loading" ? <LoadingState label={tc("loading")} /> : null}
      {account.status === "error" ? <Alert tone="danger">{tc("loadErrorBody")}</Alert> : null}
      {account.status === "ready" && data === null ? (
        <p className="text-sm text-ink-muted">{tg("billingNone")}</p>
      ) : null}
      {data ? (
        <dl className="grid grid-cols-label-value gap-x-6 gap-y-3 text-sm">
          <dt className="text-ink-muted">{t("legalName")}</dt>
          <dd className="break-words">{data.legal_name}</dd>
          <dt className="text-ink-muted">{t("gstin")}</dt>
          <dd className="font-mono">
            <Value>{data.gstin}</Value>
          </dd>
          <dt className="text-ink-muted">{t("stateCode")}</dt>
          <dd className="font-mono">{data.state_code}</dd>
          <dt className="text-ink-muted">{t("billingEmail")}</dt>
          <dd className="break-all">{data.billing_email}</dd>
          <dt className="text-ink-muted">{t("address")}</dt>
          <dd className="break-words">
            {[data.address_line1, data.address_line2, data.city, data.district, data.postal_code]
              .filter(Boolean)
              .join(", ")}
          </dd>
        </dl>
      ) : null}
    </Card>
  );
}

function ConsolidatedInvoiceCard({ group }: { group: SchoolGroupDetail }) {
  const t = useTranslations("platform.groups");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const api = useBffClient("operator");
  const can = useCan();
  const router = useRouter();
  const [month, setMonth] = useState(currentMonth);
  const valid = MONTH_PATTERN.test(month);
  const preview = useApiQuery(
    GROUP_KEYS.preview(group.id, month),
    async () => {
      try {
        return await unwrap(
          api.GET("/api/v1/platform/groups/{group_id}/invoice-preview", {
            params: { path: { group_id: group.id }, query: { month } },
          }),
        );
      } catch (error) {
        if (error instanceof ApiError && error.code === "no_group_billing_account") return null;
        throw error;
      }
    },
    { enabled: valid },
  );
  const invoices = usePagedList(GROUP_KEYS.invoices(group.id), (cursor) =>
    unwrap(
      api.GET("/api/v1/platform/invoices", {
        params: { query: { group_id: group.id, limit: 50, ...(cursor ? { cursor } : {}) } },
      }),
    ),
  );
  const inr = (value: string) => <Figure>{formatInr(value, locale) ?? ""}</Figure>;
  const data: GroupInvoicePreview | null = preview.status === "ready" ? preview.data : null;
  const billable = data ? data.schools.some((school) => !school.skipped) : false;

  return (
    <>
      <Card
        title={t("invoiceTitle")}
        description={t("invoiceBody")}
        actions={
          can(INVOICES_MANAGE) && data && billable && group.status === "active" ? (
            <ActionDialog
              triggerLabel={t("createInvoice")}
              triggerVariant="primary"
              triggerSize="sm"
              title={t("createInvoiceTitle")}
              description={t("createInvoiceBody", {
                total: formatInr(data.total_inr, locale) ?? "",
              })}
              consequence={t("createInvoiceConsequence")}
              confirmLabel={t("createInvoice")}
              schema={z.object({})}
              invalidate={[GROUP_KEYS.all, PK.invoices]}
              errorNamespace="platform.groups"
              submit={(_input, idempotencyKey) =>
                unwrap(
                  api.POST("/api/v1/platform/groups/{group_id}/invoices", {
                    params: { path: { group_id: group.id } },
                    headers: { "Idempotency-Key": idempotencyKey },
                    body: { month },
                  }),
                )
              }
              onSuccess={(created) => router.push(`/platform/invoices/${created.id}`)}
            />
          ) : undefined
        }
      >
        <div className="space-y-4">
          <TextField
            name="month"
            type="month"
            label={t("month")}
            hint={t("monthHint")}
            value={month}
            onChange={(event) => setMonth(event.currentTarget.value)}
            error={valid ? undefined : t("monthInvalid")}
            className="max-w-xs"
          />
          {preview.status === "loading" && valid ? <LoadingState label={tc("loading")} /> : null}
          {preview.status === "error" ? <Alert tone="danger">{tc("loadErrorBody")}</Alert> : null}
          {preview.status === "ready" && data === null ? (
            <Alert tone="info" title={t("needsBillingTitle")}>
              {t("needsBillingBody")}
            </Alert>
          ) : null}
          {data ? <PreviewBody preview={data} inr={inr} /> : null}
        </div>
      </Card>
      <InvoiceTable invoices={invoices.state} caption={t("invoicesTitle")} />
      <ShowMore list={invoices} />
    </>
  );
}

function PreviewBody({
  preview,
  inr,
}: {
  preview: GroupInvoicePreview;
  inr: (value: string) => ReactNode;
}) {
  const t = useTranslations("platform.groups");
  const skipped = preview.schools.filter((school) => school.skipped);
  const blocks = linesBySchool(preview);
  return (
    <div className="space-y-4">
      {!preview.discount_verified ? (
        <Alert tone="warning" title={t("discountUnverifiedTitle")}>
          {t("discountUnverifiedBody")}
        </Alert>
      ) : null}
      {blocks.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("nothingToBill")}</p>
      ) : (
        <div className="space-y-4">
          {blocks.map(({ school, lines }) => (
            <section
              key={school.tenant_id}
              aria-label={school.school_name}
              className="rounded-lg border border-line"
            >
              <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line px-4 py-2">
                <h3 className="text-sm font-semibold break-words">{school.school_name}</h3>
                <span className="text-sm text-ink-muted">
                  {Number(school.discount_percent) > 0
                    ? t("schoolDiscount", { percent: Number(school.discount_percent) })
                    : t("schoolNoDiscount")}
                </span>
              </div>
              <ul className="divide-y divide-line">
                {lines.map((line) => (
                  <li
                    key={line.line_no}
                    className="flex flex-wrap justify-between gap-x-4 gap-y-1 px-4 py-2 text-sm"
                  >
                    <span className="min-w-0 break-words">{line.description}</span>
                    {inr(line.amount_inr)}
                  </li>
                ))}
              </ul>
              <div className="flex justify-between border-t border-line px-4 py-2 text-sm font-semibold">
                <span>{t("schoolSubtotal")}</span>
                {inr(school.taxable_value_inr)}
              </div>
            </section>
          ))}
        </div>
      )}
      {skipped.length > 0 ? (
        <Alert tone="info" title={t("skippedTitle")}>
          <ul className="list-disc space-y-1 pl-5">
            {skipped.map((school) => (
              <li key={school.tenant_id}>
                {t("skippedLine", {
                  school: school.school_name,
                  reason: t(`skipped.${school.skipped ?? "no_draft"}`),
                })}
              </li>
            ))}
          </ul>
        </Alert>
      ) : null}
      <dl className="grid grid-cols-label-value gap-x-6 gap-y-2 text-sm">
        <dt className="text-ink-muted">{t("recipient")}</dt>
        <dd className="break-words">{preview.recipient_legal_name}</dd>
        <dt className="text-ink-muted">{t("placeOfSupply")}</dt>
        <dd className="font-mono">{preview.place_of_supply_state_code}</dd>
        <dt className="text-ink-muted">{t("taxable")}</dt>
        <dd>{inr(preview.taxable_value_inr)}</dd>
        {preview.tax_type === "cgst_sgst" ? (
          <>
            <dt className="text-ink-muted">{t("cgst")}</dt>
            <dd>{inr(preview.cgst_inr)}</dd>
            <dt className="text-ink-muted">{t("sgst")}</dt>
            <dd>{inr(preview.sgst_inr)}</dd>
          </>
        ) : (
          <>
            <dt className="text-ink-muted">{t("igst")}</dt>
            <dd>{inr(preview.igst_inr)}</dd>
          </>
        )}
        <dt className="font-semibold">{t("total")}</dt>
        <dd className="font-semibold">{inr(preview.total_inr)}</dd>
      </dl>
    </div>
  );
}
