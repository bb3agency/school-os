"use client";

import { useState } from "react";
import type { FeatureFlag, TenantDetail } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { SignInSlips, type Credential } from "@/components/session/SignInSlips";
import { Alert } from "@/components/ui/Alert";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { Badge } from "@/components/ui/Badge";
import { ButtonLink } from "@/components/ui/Button";
import { Link } from "@/i18n/navigation";
import { Card } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/LoadingState";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { TabNav } from "@/components/ui/TabNav";
import { DataTableV2 } from "@/components/console/DataTableV2";
import type { Column } from "@/components/ui/Table";
import { Timeline } from "@/components/ui/Timeline";
import { Value } from "@/components/ui/Value";
import { deploymentTone, known, subscriptionTone } from "@/features/status";
import { ApiError, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatCount, formatDate, formatDateTime, formatInr, formatLastDay } from "@/lib/format";
import { ready, type Loadable } from "@/lib/loadable";
import { optionalInt, reason, requiredInt } from "@/lib/validation";
import { billingAccountSchema } from "./billing-account";
import { BillingAccountFields } from "./BillingAccountFields";
import {
  LIST_PAGE_SIZE,
  PK,
  ifMatch,
  useCan,
  useOperatorMe,
  usePagedList,
  usePlanDirectory,
} from "./data";
import { DeploymentActions } from "./DeploymentActions";
import { InvoiceTable } from "./InvoiceTable";
import { CursorPagination, usePagedList as useCursorPages } from "@/features/students/paging";
import {
  ProvisioningLabel,
  ProvisioningStatus,
  ResumeProvisioningAction,
} from "./ProvisioningStatus";
import { LegalHoldsWarning, useLegalHolds } from "./LegalHolds";
import { OffboardingProgress } from "./OffboardingProgress";
import { MonoTime, SchoolStatusPill, TierTag } from "./pills";
import { TicketTable } from "./SupportScreens";
import { OwnerAccessTab } from "./Recoveries";
import { SCHOOL_TAB_PERMISSION, SCHOOL_TABS, type SchoolTab } from "./school-tabs";
import { ShowMore } from "./ShowMore";
import { ReasonField, StartSubscription, SubscriptionActions } from "./SubscriptionActions";
import { AiAnswersMeter } from "./AiAnswersMeter";
import { PlanUsageMeters } from "./PlanUsageMeters";
import { UsageTable } from "./UsageTable";

const reasonSchema = z.object({ reason });

/**
 * FR-PLT-001..005 school detail (docs/16 §5.3, §5.5): tenant metadata, billing and fleet
 * only (no student data), with activate / suspend / reactivate and two-person offboarding.
 * While the school is `provisioning` it shows where setup stands and offers "Resume
 * provisioning" (FR-PLT-002, docs/16 §5.4); go-live is refused until setup has finished.
 */

/** A-13: an offboarding request not approved before ``offboard_request_expires_at`` expired. */
export function offboardRequestExpired(
  school: Pick<TenantDetail, "offboard_request_expires_at">,
  at: number = Date.now(),
): boolean {
  const expires = school.offboard_request_expires_at;
  return expires != null && Date.parse(expires) <= at;
}

export function SchoolDetailScreen({ schoolId, tab }: { schoolId: string; tab: SchoolTab }) {
  const t = useTranslations("platform.schoolDetail");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const api = useBffClient("operator");
  const can = useCan();
  // SEC-029 (WP-01): the operator who asked for offboarding cannot approve it (409 same_operator).
  const me = useOperatorMe();
  const meId = me?.operator_id;
  const path = { tenant_id: schoolId };
  /** The owner's one-time password, answered once (FR-ACC-072): in this page's memory only. */
  const [ownerSlip, setOwnerSlip] = useState<Credential | null>(null);
  const [slipKept, setSlipKept] = useState(false);
  const onOwnerPassword = (credential: Credential) => {
    setSlipKept(false);
    setOwnerSlip(credential);
  };
  useUnsavedChangesWarning(ownerSlip !== null && !slipKept, t("ownerLeave"));
  const detail = useApiQuery(PK.tenant(schoolId), () =>
    unwrap(api.GET("/api/v1/platform/tenants/{tenant_id}", { params: { path } })),
  );
  const school = detail.status === "ready" ? detail.data : null;
  const invalidate = [PK.tenants, PK.dashboard, PK.deployments] as const;
  // FR-PLT-031: the request and approve dialogs warn about legal holds in force (a count).
  const holds = useLegalHolds(
    schoolId,
    can("platform.tenants.offboard") &&
      (school?.tenant_status === "active" || school?.tenant_status === "suspended"),
  );

  // A tab whose calls this role would be refused is not offered (roles.yaml).
  const tabs = SCHOOL_TABS.filter((id) => {
    const needed = SCHOOL_TAB_PERMISSION[id];
    return !needed || can(needed);
  }).map((id) => ({
    id,
    label: t(`tabs.${id}`),
    href:
      id === "overview"
        ? `/platform/schools/${schoolId}`
        : `/platform/schools/${schoolId}?tab=${id}`,
  }));

  function actions(data: TenantDetail) {
    const status = data.tenant_status;
    // R-18: a security hold is independent of a billing suspension. A school suspended only
    // for billing is reactivated from its subscription; it can still be put on hold.
    const held = data.security_hold === true;
    const billingSuspended = data.subscription?.status === "suspended";
    const offboardPending =
      data.offboard_requested_at !== null && data.offboard_approved_at === null;
    // A-13: an unapproved request expires; it can then be withdrawn or replaced.
    const offboardExpired = offboardPending && offboardRequestExpired(data);
    return (
      <>
        {status === "provisioning" && can("platform.tenants.provision") ? (
          <ActionDialog
            triggerLabel={t("activate")}
            triggerVariant={data.provisioning?.resumable ? "secondary" : "primary"}
            title={t("activateTitle")}
            description={t("activateBody")}
            note={
              data.provisioning && data.provisioning.state !== "completed"
                ? t("provisioning.activateIncomplete")
                : undefined
            }
            confirmLabel={t("activate")}
            stepUp
            schema={z.object({})}
            invalidate={invalidate}
            submit={() =>
              unwrap(
                api.POST("/api/v1/platform/tenants/{tenant_id}/activate", { params: { path } }),
              )
            }
          />
        ) : null}
        {/* D65: also after go-live (and while suspended, so the owner can sort out the
            subscription) until offboarding. Whether the owner is still only invited is decided
            school-side; the control plane cannot see it, so the note says so. */}
        {(status === "provisioning" || status === "active" || status === "suspended") &&
        can("platform.tenants.provision") ? (
          <ActionDialog
            triggerLabel={t("resendInvite")}
            title={t("resendInviteTitle")}
            description={t("resendInviteBody")}
            note={status === "provisioning" ? undefined : t("resendInviteLiveNote")}
            confirmLabel={t("resendInvite")}
            schema={z.object({})}
            invalidate={invalidate}
            submit={() =>
              unwrap(
                api.POST("/api/v1/platform/tenants/{tenant_id}/owner-invite:resend", {
                  params: { path },
                }),
              )
            }
          />
        ) : null}
        {(status === "provisioning" || status === "active" || status === "suspended") &&
        data.tier === "shared" &&
        can("platform.tenants.provision") ? (
          <ActionDialog
            triggerLabel={t("ownerPassword")}
            title={t("ownerPasswordTitle")}
            description={t("ownerPasswordBody")}
            consequence={t("ownerPasswordConsequence")}
            confirmLabel={t("ownerPassword")}
            stepUp
            schema={z.object({})}
            submit={() =>
              unwrap(
                api.POST("/api/v1/platform/tenants/{tenant_id}/owner-password", {
                  params: { path },
                }),
              )
            }
            onSuccess={onOwnerPassword}
          />
        ) : null}
        {(status === "active" || (status === "suspended" && !held)) &&
        can("platform.tenants.suspend") ? (
          <ActionDialog
            triggerLabel={status === "active" ? t("suspend") : t("placeHold")}
            title={status === "active" ? t("suspendDialogTitle") : t("placeHoldTitle")}
            description={status === "active" ? t("suspendDialogBody") : t("placeHoldBody")}
            confirmLabel={status === "active" ? t("suspendConfirm") : t("placeHold")}
            confirmVariant="danger"
            stepUp
            schema={reasonSchema}
            invalidate={invalidate}
            submit={(input) =>
              unwrap(
                api.POST("/api/v1/platform/tenants/{tenant_id}/suspend", {
                  params: { path },
                  body: { reason: input.reason },
                }),
              )
            }
          >
            {(errors) => <ReasonField error={errors.reason} />}
          </ActionDialog>
        ) : null}
        {status === "suspended" && held && can("platform.tenants.suspend") ? (
          <ActionDialog
            triggerLabel={billingSuspended ? t("liftHold") : t("reactivate")}
            title={billingSuspended ? t("liftHoldTitle") : t("reactivateTitle")}
            description={billingSuspended ? t("liftHoldBillingBody") : t("reactivateBody")}
            confirmLabel={billingSuspended ? t("liftHold") : t("reactivate")}
            stepUp
            schema={reasonSchema}
            invalidate={invalidate}
            submit={(input) =>
              unwrap(
                api.POST("/api/v1/platform/tenants/{tenant_id}/reactivate", {
                  params: { path },
                  body: { reason: input.reason },
                }),
              )
            }
          >
            {(errors) => <ReasonField error={errors.reason} />}
          </ActionDialog>
        ) : null}
        {can("platform.tenants.offboard") &&
        (data.offboard_requested_at === null || offboardExpired) &&
        (status === "active" || status === "suspended") ? (
          <ActionDialog
            triggerLabel={t("offboard")}
            triggerVariant="danger"
            title={t("offboardTitle")}
            description={t("offboardBody")}
            note={t("twoPersonNote")}
            confirmLabel={t("offboardConfirm")}
            confirmVariant="danger"
            stepUp
            schema={reasonSchema}
            invalidate={invalidate}
            submit={(input) =>
              unwrap(
                api.POST("/api/v1/platform/tenants/{tenant_id}/offboarding", {
                  params: { path },
                  body: { reason: input.reason },
                }),
              )
            }
          >
            {(errors) => (
              <>
                <LegalHoldsWarning holds={holds} />
                <ReasonField error={errors.reason} label={t("offboardReason")} />
              </>
            )}
          </ActionDialog>
        ) : null}
        {can("platform.tenants.offboard") && offboardPending ? (
          <ActionDialog
            triggerLabel={t("withdrawOffboard")}
            triggerVariant="secondary"
            title={t("withdrawOffboardTitle")}
            description={t("withdrawOffboardBody")}
            confirmLabel={t("withdrawOffboard")}
            schema={z.object({})}
            invalidate={invalidate}
            submit={() =>
              unwrap(
                api.POST("/api/v1/platform/tenants/{tenant_id}/offboarding:withdraw", {
                  params: { path },
                }),
              )
            }
          />
        ) : null}
        {can("platform.tenants.offboard") &&
        offboardPending &&
        !offboardExpired &&
        meId !== undefined &&
        data.offboard_requested_by !== meId ? (
          <ActionDialog
            triggerLabel={t("approveOffboard")}
            triggerVariant="danger"
            title={t("approveOffboardTitle")}
            description={t("approveOffboardBody")}
            note={t("twoPersonNote")}
            confirmLabel={t("approveOffboard")}
            confirmVariant="danger"
            stepUp
            schema={z.object({})}
            invalidate={invalidate}
            submit={() =>
              unwrap(
                api.POST("/api/v1/platform/tenants/{tenant_id}/offboarding:approve", {
                  params: { path },
                  // The request on screen (FR-QA5-121): one asked again meanwhile answers 409.
                  body: { requested_at: data.offboard_requested_at ?? "" },
                }),
              )
            }
          >
            {() => <LegalHoldsWarning holds={holds} />}
          </ActionDialog>
        ) : null}
        {can("platform.audit.read") ? (
          <ButtonLink href={`/platform/audit?school=${schoolId}`} variant="ghost">
            <Icon name="clipboard" className="size-4" />
            {t("viewAudit")}
          </ButtonLink>
        ) : null}
      </>
    );
  }

  function panel() {
    if (detail.status === "loading") return <LoadingState label={tc("loading")} />;
    if (detail.status === "error" || detail.status === "unavailable" || !school) {
      return (
        <Alert tone="danger" title={tc("loadErrorTitle")}>
          {detail.status === "error" && detail.reason
            ? te(`load.${detail.reason}`)
            : tc("loadErrorBody")}
        </Alert>
      );
    }
    switch (tab) {
      case "overview":
        return <OverviewTab school={school} />;
      case "subscription":
        return <SubscriptionTab school={school} />;
      case "invoices":
        // The detail holds the latest 12; an operator who may read invoices pages through all.
        return me?.permissions.includes("platform.invoices.read") ? (
          <SchoolInvoices schoolId={schoolId} />
        ) : (
          <div className="space-y-3">
            <p className="text-sm text-ink-muted">{t("invoicesLatest")}</p>
            <InvoiceTable invoices={ready(school.invoices)} caption={t("tabs.invoices")} />
          </div>
        );
      case "usage":
        return <UsageTab schoolId={schoolId} planId={school.subscription?.plan_id ?? null} />;
      case "deployment":
        return <DeploymentTab schoolId={schoolId} />;
      case "flags":
        return <FlagsTab school={school} />;
      case "tickets":
        return <TicketsTab schoolId={schoolId} />;
      case "owners":
        return <OwnerAccessTab schoolId={schoolId} dedicated={school.tier === "dedicated"} />;
    }
  }

  const offboardSteps =
    school?.offboard_requested_at != null
      ? [
          {
            id: "requested",
            title: t("offboardSteps.requested"),
            time: <MonoTime value={school.offboard_requested_at} />,
            status: "done" as const,
            statusLabel: t("offboardSteps.done"),
          },
          {
            id: "approved",
            title: t("offboardSteps.approved"),
            ...(school.offboard_approved_at
              ? { time: <MonoTime value={school.offboard_approved_at} /> }
              : {}),
            status: school.offboard_approved_at ? ("done" as const) : ("current" as const),
            statusLabel: school.offboard_approved_at
              ? t("offboardSteps.done")
              : t("offboardSteps.waiting"),
          },
        ]
      : null;

  return (
    <div className="space-y-6">
      <PageHeader
        sticky={Boolean(school)}
        title={school?.school_name ?? t("title")}
        breadcrumb={[
          { label: tn("dashboard"), href: "/platform" },
          { label: tn("schools"), href: "/platform/schools" },
          { label: school?.school_name ?? t("title") },
        ]}
        description={
          school ? (
            <>
              {t("codeLabel")} <code className="font-mono text-sm">{school.code}</code>
            </>
          ) : undefined
        }
        badge={
          school ? (
            <span className="flex flex-wrap items-center gap-2">
              <SchoolStatusPill status={school.tenant_status} />
              <TierTag tier={school.tier} />
            </span>
          ) : undefined
        }
        actions={school ? actions(school) : undefined}
      />
      {ownerSlip && school ? (
        <div className="space-y-4">
          <Alert tone="success" live focusOnMount title={t("ownerPasswordDone")}>
            {t("ownerPasswordGiven")}
          </Alert>
          <SignInSlips
            people={[
              {
                id: school.tenant_id,
                name: t("ownerSlipName"),
                credential: ownerSlip,
                twoStep: true,
              },
            ]}
            schoolName={school.school_name}
            onPrinted={() => setSlipKept(true)}
          />
        </div>
      ) : null}
      {school?.offboard_requested_at &&
      !school.offboard_approved_at &&
      offboardRequestExpired(school) ? (
        <Alert tone="warning" title={t("offboardExpiredTitle")}>
          <p>
            {t("offboardExpiredBody", {
              date: formatDateTime(school.offboard_requested_at) ?? "",
            })}
          </p>
        </Alert>
      ) : null}
      {school?.offboard_requested_at &&
      !school.offboard_approved_at &&
      !offboardRequestExpired(school) ? (
        <Alert tone="warning" title={t("offboardPendingTitle")}>
          <p>
            {t("offboardPendingBody", {
              date: formatDateTime(school.offboard_requested_at) ?? "",
            })}
          </p>
          {school.offboard_request_expires_at ? (
            <p>
              {t("offboardExpires", {
                date: formatDateTime(school.offboard_request_expires_at) ?? "",
              })}
            </p>
          ) : null}
          {offboardSteps ? (
            <Timeline items={offboardSteps} label={t("offboardStepsTitle")} className="mt-4" />
          ) : null}
        </Alert>
      ) : null}
      {school?.offboard_approved_at ? (
        <Alert tone="warning" title={t("offboardApprovedTitle")}>
          <p>
            {t("offboardApprovedBody", {
              date: formatDateTime(school.offboard_approved_at) ?? "",
            })}
          </p>
          {offboardSteps ? (
            <Timeline items={offboardSteps} label={t("offboardStepsTitle")} className="mt-4" />
          ) : null}
        </Alert>
      ) : null}
      {school ? (
        <OffboardingProgress
          school={school}
          canOffboard={can("platform.tenants.offboard")}
          meId={meId}
        />
      ) : null}
      {school ? (
        <ProvisioningStatus
          school={school}
          action={
            school.tenant_status === "provisioning" &&
            can("platform.tenants.provision") &&
            school.provisioning?.resumable ? (
              <ResumeProvisioningAction onOwner={onOwnerPassword} schoolId={schoolId} />
            ) : undefined
          }
        />
      ) : null}
      <TabNav label={t("tabsLabel")} items={tabs} activeId={tab} />
      {tab === "overview" && school ? panel() : <Card title={t(`tabs.${tab}`)}>{panel()}</Card>}
      <p className="text-sm text-ink-muted">{t("offboardNote")}</p>
    </div>
  );
}

function OverviewTab({ school }: { school: TenantDetail }) {
  const t = useTranslations("platform.schoolDetail");
  const tc = useTranslations("common");
  const tschool = useTranslations("status.school");
  const locale = useLocale();
  const count = (value: number | undefined) => formatCount(value, locale);
  const stats: Array<{ key: string; label: string; value: string | null }> = [
    { key: "users", label: t("fields.users"), value: count(school.counts?.users) },
    {
      key: "active",
      label: t("fields.activeMembers"),
      value: count(school.counts?.active_memberships),
    },
    { key: "sections", label: t("fields.sections"), value: count(school.counts?.sections) },
    { key: "tickets", label: t("fields.openTickets"), value: count(school.open_tickets) },
  ];
  return (
    <div className="space-y-6">
      <MetricRow
        label={t("countsLabel")}
        unavailableLabel={tc("notAvailable")}
        items={stats.map(({ key, ...stat }) => ({ id: key, ...stat }))}
      />
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title={t("tabs.overview")}>
          <dl className="grid grid-cols-label-value gap-x-6 gap-y-3 text-sm">
            <dt className="text-ink-muted">{t("fields.code")}</dt>
            <dd className="font-mono">{school.code}</dd>
            <dt className="text-ink-muted">{t("fields.status")}</dt>
            <dd>
              {tschool(school.tenant_status)}
              {school.tenant_status_reason ? ` · ${school.tenant_status_reason}` : ""}
              {school.security_hold ? ` · ${t("securityHold")}` : ""}
            </dd>
            {school.provisioning ? (
              <>
                <dt className="text-ink-muted">{t("fields.setup")}</dt>
                <dd>
                  <ProvisioningLabel school={school} />
                </dd>
              </>
            ) : null}
            <dt className="text-ink-muted">{t("fields.deployment")}</dt>
            <dd>
              <TierTag tier={school.tier} />
            </dd>
            <dt className="text-ink-muted">{t("fields.boards")}</dt>
            <dd>
              <Value>{school.boards.join(", ")}</Value>
            </dd>
            <dt className="text-ink-muted">{t("fields.plan")}</dt>
            <dd className="font-mono">
              <Value>{school.plan_code}</Value>
            </dd>
            <dt className="text-ink-muted">{t("fields.createdOn")}</dt>
            <dd>
              <Value>{formatDate(school.created_at)}</Value>
            </dd>
            <dt className="text-ink-muted">{t("fields.version")}</dt>
            <dd className="font-mono">
              <Value>{school.app_version}</Value>
            </dd>
          </dl>
        </Card>
        <BillingAccountCard schoolId={school.tenant_id} />
      </div>
    </div>
  );
}

/** Billing account (docs/16 §5.8): read with subscriptions/invoices read; edit is ᴿ. */
function BillingAccountCard({ schoolId }: { schoolId: string }) {
  const t = useTranslations("platform.billingAccount");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  const can = useCan();
  const readable = can("platform.subscriptions.read") || can("platform.invoices.read");
  const key = [...PK.tenant(schoolId), "billing-account"];
  const account = useApiQuery(
    key,
    async () => {
      try {
        return await unwrap(
          api.GET("/api/v1/platform/tenants/{tenant_id}/billing-account", {
            params: { path: { tenant_id: schoolId } },
          }),
        );
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    { enabled: readable },
  );
  if (!readable) return null;
  const data = account.status === "ready" ? account.data : null;
  const schema = billingAccountSchema();
  return (
    <Card
      title={t("title")}
      actions={
        can("platform.subscriptions.manage") && account.status === "ready" ? (
          <ActionDialog
            triggerLabel={tc("edit")}
            triggerSize="sm"
            title={t("editTitle")}
            description={t("editBody")}
            confirmLabel={tc("save")}
            stepUp
            schema={schema}
            invalidate={[key]}
            submit={(input) =>
              unwrap(
                api.PUT("/api/v1/platform/tenants/{tenant_id}/billing-account", {
                  params: {
                    path: { tenant_id: schoolId },
                    ...(data ? { header: { "If-Match": ifMatch(data.version) } } : {}),
                  },
                  body: input,
                }),
              )
            }
          >
            {(errors) => <BillingAccountFields errors={errors} initial={data} />}
          </ActionDialog>
        ) : undefined
      }
    >
      {account.status === "loading" ? <LoadingState label={tc("loading")} /> : null}
      {account.status === "error" ? <Alert tone="danger">{tc("loadErrorBody")}</Alert> : null}
      {account.status === "ready" && data === null ? (
        <p className="text-sm text-ink-muted">{t("none")}</p>
      ) : null}
      {data ? (
        <dl className="grid grid-cols-label-value gap-x-6 gap-y-3 text-sm">
          <dt className="text-ink-muted">{t("legalName")}</dt>
          <dd>{data.legal_name}</dd>
          <dt className="text-ink-muted">{t("gstin")}</dt>
          <dd className="font-mono">
            <Value>{data.gstin}</Value>
          </dd>
          <dt className="text-ink-muted">{t("stateCode")}</dt>
          <dd className="font-mono">{data.state_code}</dd>
          <dt className="text-ink-muted">{t("billingEmail")}</dt>
          <dd>{data.billing_email}</dd>
          <dt className="text-ink-muted">{t("address")}</dt>
          <dd>
            {[data.address_line1, data.address_line2, data.city, data.district, data.postal_code]
              .filter(Boolean)
              .join(", ")}
          </dd>
        </dl>
      ) : null}
    </Card>
  );
}

function SubscriptionTab({ school }: { school: TenantDetail }) {
  const t = useTranslations("platform.subscriptions");
  const tsub = useTranslations("status.subscription");
  const locale = useLocale();
  const { nameOf: planName, plans } = usePlanDirectory();
  const me = useOperatorMe();
  const canReadSubscriptions = Boolean(me?.permissions.includes("platform.subscriptions.read"));
  const sub = school.subscription;
  if (!sub) {
    const closing = school.tenant_status === "offboarding" || school.tenant_status === "deleted";
    return (
      <div className="space-y-4">
        <p className="text-sm text-ink-muted">{closing ? t("none") : t("noneStart")}</p>
        {closing ? null : (
          <StartSubscription
            schoolId={school.tenant_id}
            schoolName={school.school_name}
            tier={school.tier}
          />
        )}
      </div>
    );
  }
  // GET /plans needs subscriptions.read or plans.manage; without it the current plan is named
  // by the code the school detail carries, never by a cut-off id.
  const nameOf = (planId: string) =>
    !plans.some((plan) => plan.id === planId) && planId === sub.plan_id && school.plan_code
      ? school.plan_code
      : planName(planId);
  return (
    <div className="space-y-4">
      {/* FR-PLT-122: the tab is a summary of the subscription page's key fields. */}
      {sub.status === "past_due" ? (
        <Alert tone="warning" title={t("pastDueTitle")}>
          {t("pastDueBody", {
            since: formatDate(sub.past_due_since) ?? "",
            grace: formatDate(sub.grace_ends_on) ?? "",
          })}
        </Alert>
      ) : null}
      <dl className="grid grid-cols-label-value gap-x-6 gap-y-2 text-sm">
        <dt className="text-ink-muted">{t("colPlan")}</dt>
        <dd>{nameOf(sub.plan_id)}</dd>
        <dt className="text-ink-muted">{t("colStatus")}</dt>
        <dd>
          <Badge tone={subscriptionTone[sub.status]}>{tsub(sub.status)}</Badge>
        </dd>
        <dt className="text-ink-muted">{t("colPeriod")}</dt>
        <dd>
          {formatDate(sub.current_period_start)} – {formatLastDay(sub.current_period_end)}
        </dd>
        {sub.status === "trial" ? (
          <>
            <dt className="text-ink-muted">{t("colTrialEnds")}</dt>
            <dd>
              <Value>{formatDate(sub.trial_ends_at)}</Value>
            </dd>
          </>
        ) : null}
        <dt className="text-ink-muted">{t("pastDueSince")}</dt>
        <dd>
          <Value>{formatDate(sub.past_due_since)}</Value>
        </dd>
        <dt className="text-ink-muted">{t("graceEndsOn")}</dt>
        <dd>
          <Value>{formatDate(sub.grace_ends_on)}</Value>
        </dd>
        <dt className="text-ink-muted">{t("cancellation")}</dt>
        <dd>
          {sub.cancelled_at ? (
            t("cancelledAt", { when: formatDateTime(sub.cancelled_at) ?? "" })
          ) : sub.cancel_at_period_end ? (
            t("cancelsAtPeriodEnd")
          ) : (
            <Value>{null}</Value>
          )}
        </dd>
        <dt className="text-ink-muted">{t("pendingPlan")}</dt>
        <dd>
          <Value>{sub.pending_plan_id ? nameOf(sub.pending_plan_id) : null}</Value>
        </dd>
        <dt className="text-ink-muted">{t("priceOverride")}</dt>
        <dd>
          <Value>{formatInr(sub.price_override_inr, locale)}</Value>
        </dd>
        {sub.override_reason ? (
          <>
            <dt className="text-ink-muted">{t("overrideReason")}</dt>
            <dd className="max-w-prose break-words">{sub.override_reason}</dd>
          </>
        ) : null}
      </dl>
      <div className="flex flex-wrap items-center gap-3">
        <SubscriptionActions subscription={sub} label={school.school_name} />
        {/* FR-PLT-120: the AI bundle and the invoice and audit links are on the page. */}
        {canReadSubscriptions ? (
          <Link
            href={`/platform/subscriptions/${sub.id}`}
            className="inline-flex min-h-6 items-center text-sm text-primary underline underline-offset-4"
          >
            {t("openSubscriptionShort")}
          </Link>
        ) : null}
      </div>
    </div>
  );
}

function UsageTab({ schoolId, planId }: { schoolId: string; planId: string | null }) {
  const t = useTranslations("platform.usage");
  const api = useBffClient("operator");
  const usage = useApiQuery([...PK.usage, schoolId], () =>
    unwrap(
      api.GET("/api/v1/platform/tenants/{tenant_id}/usage", {
        params: { path: { tenant_id: schoolId } },
      }),
    ),
  );
  // This month's AI answers against the bundle (docs/18 R4, ADR-0038).
  const aiAnswers = useApiQuery([...PK.usage, schoolId, "ai-answers"], () =>
    unwrap(
      api.GET("/api/v1/platform/tenants/{tenant_id}/ai-answers", {
        params: { path: { tenant_id: schoolId } },
      }),
    ),
  );
  return (
    <div className="space-y-6">
      <AiAnswersMeter answers={aiAnswers} />
      <PlanUsageMeters usage={usage} planId={planId} />
      <UsageTable usage={usage} caption={t("title")} />
    </div>
  );
}

function DeploymentTab({ schoolId }: { schoolId: string }) {
  const t = useTranslations("platform.fleet");
  const tdep = useTranslations("status.deployment");
  const tmode = useTranslations("deploymentMode");
  const api = useBffClient("operator");
  // One deployment per school: ask for this school's row only (the list is paged, R-14).
  const deployments = useApiQuery(
    [...PK.deployments, "list", { tenant_id: schoolId }],
    async () =>
      (
        await unwrap(
          api.GET("/api/v1/platform/deployments", {
            params: { query: { tenant_id: schoolId, limit: 1 } },
          }),
        )
      ).data,
  );
  if (deployments.status !== "ready") {
    return <FleetTableState state={deployments} />;
  }
  const deployment = deployments.data.find((row) => row.tenant_id === schoolId);
  if (!deployment) return <p className="text-sm text-ink-muted">{t("emptyBody")}</p>;
  const status = known(deploymentTone, deployment.status);
  return (
    <div className="space-y-4">
      <dl className="grid grid-cols-label-value gap-x-6 gap-y-2 text-sm">
        <dt className="text-ink-muted">{t("colStatus")}</dt>
        <dd>
          {status ? (
            <Badge tone={deploymentTone[status]}>{tdep(status)}</Badge>
          ) : (
            <Badge>{deployment.status}</Badge>
          )}
        </dd>
        <dt className="text-ink-muted">{t("colMode")}</dt>
        <dd>{tmode(deployment.mode)}</dd>
        <dt className="text-ink-muted">{t("colRegion")}</dt>
        <dd>
          {deployment.region} · {t("backupRegion", { region: deployment.backup_region })}
        </dd>
        <dt className="text-ink-muted">{t("colHost")}</dt>
        <dd>
          <Value>{deployment.hostname ?? deployment.host_ref}</Value>
        </dd>
        <dt className="text-ink-muted">{t("colDomain")}</dt>
        <dd>
          <Value>{deployment.custom_domain}</Value>
        </dd>
        <dt className="text-ink-muted">{t("colVersion")}</dt>
        <dd className="font-mono">
          <Value>{deployment.app_version}</Value>
          {deployment.target_version ? ` → ${deployment.target_version}` : ""}
        </dd>
        <dt className="text-ink-muted">{t("colHeartbeat")}</dt>
        <dd>
          <MonoTime value={deployment.last_heartbeat_at} />
        </dd>
      </dl>
      <DeploymentActions deployment={deployment} />
    </div>
  );
}

function FleetTableState({ state }: { state: Loadable<unknown> }) {
  const tc = useTranslations("common");
  if (state.status === "loading") return <LoadingState label={tc("loading")} />;
  return (
    <Alert tone="danger" title={tc("loadErrorTitle")}>
      {tc("loadErrorBody")}
    </Alert>
  );
}

/**
 * The modules that stay off for a school until an operator opens them, with the flag each one
 * reads (FR-LIVE-004). They are listed even when nobody created the flag yet: a new school's
 * Flags tab was empty and the keys had to be known by heart.
 */
const MODULE_FLAGS = (["fees", "ask", "tally"] as const).map((name) => ({
  name,
  // In parts: a dotted literal such as the Tally key reads as a message key (client-messages.test).
  key: [
    ...{ fees: ["fees"], ask: ["kb", "ask"], tally: ["tally", "connector"] }[name],
    "enabled",
  ].join("."),
}));

type SchoolFlagRow = Pick<FeatureFlag, "key" | "enabled" | "rollout_percent">;

/** Effective flags for this school: its override wins, else the global value (§5.11). */
function FlagsTab({ school }: { school: TenantDetail }) {
  const t = useTranslations("platform.flags");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  const can = useCan();
  const flags = useApiQuery(
    [...PK.flags, "list"],
    async () => (await unwrap(api.GET("/api/v1/platform/flags"))).data,
  );
  const manage = can("platform.flags.manage");
  const invalidate = [PK.flags, PK.tenant(school.tenant_id)] as const;
  const globals: Loadable<readonly SchoolFlagRow[]> =
    flags.status === "ready"
      ? ready([
          ...MODULE_FLAGS.filter(
            ({ key }) => !flags.data.some((flag) => flag.tenant_id === null && flag.key === key),
          ).map(({ key }) => ({ key, enabled: false, rollout_percent: null })),
          ...flags.data.filter((flag) => flag.tenant_id === null),
        ])
      : flags;
  const columns: Column<SchoolFlagRow>[] = [
    {
      key: "key",
      header: t("colKey"),
      cell: (row) => {
        const waiting = MODULE_FLAGS.find(({ key }) => key === row.key);
        return (
          <span className="flex flex-col gap-0.5">
            {waiting ? <span className="text-sm">{t(`modules.${waiting.name}`)}</span> : null}
            <code className="font-mono text-xs">{row.key}</code>
          </span>
        );
      },
    },
    {
      key: "global",
      header: t("colGlobal"),
      cell: (row) =>
        row.enabled
          ? row.rollout_percent !== null && row.rollout_percent < 100
            ? t("rolloutValue", { percent: row.rollout_percent })
            : tc("yes")
          : tc("no"),
    },
    {
      key: "override",
      header: t("colSchoolOverride"),
      cell: (row) => {
        const value = school.flag_overrides[row.key];
        return value === undefined ? (
          <span className="text-ink-muted">{t("noOverride")}</span>
        ) : (
          <Badge tone={value ? "success" : "neutral"}>
            {value ? t("forcedOn") : t("forcedOff")}
          </Badge>
        );
      },
    },
    ...(manage
      ? [
          {
            key: "actions",
            header: tc("actions"),
            cell: (row: SchoolFlagRow) => {
              const path = { key: row.key, tenant_id: school.tenant_id };
              // This school's override row, whose version goes in If-Match (AA-13).
              const existing =
                flags.status === "ready"
                  ? flags.data.find(
                      (flag) => flag.key === row.key && flag.tenant_id === school.tenant_id,
                    )
                  : undefined;
              return (
                <div className="relative flex flex-wrap gap-2">
                  <ActionDialog
                    triggerLabel={t("setOverride")}
                    triggerSize="sm"
                    triggerDescription={row.key}
                    title={t("setOverrideTitle", { key: row.key })}
                    confirmLabel={tc("save")}
                    stepUp
                    schema={z.object({
                      enabled: z.enum(["on", "off"]),
                      version: optionalInt(2_147_483_647),
                    })}
                    invalidate={invalidate}
                    submit={(input) =>
                      unwrap(
                        api.PUT("/api/v1/platform/flags/{key}/tenants/{tenant_id}", {
                          params: {
                            path,
                            ...(input.version === null
                              ? {}
                              : { header: { "If-Match": ifMatch(input.version) } }),
                          },
                          body: { enabled: input.enabled === "on" },
                        }),
                      )
                    }
                  >
                    {() => (
                      <fieldset className="space-y-2">
                        {/* Read when the dialog opens; empty: no override yet (AA-13). */}
                        <input
                          type="hidden"
                          name="version"
                          defaultValue={existing?.version ?? ""}
                        />
                        <legend className="text-sm font-semibold">{t("overrideValue")}</legend>
                        {(["on", "off"] as const).map((value) => (
                          <label key={value} className="flex items-center gap-2 text-sm">
                            <input
                              type="radio"
                              name="enabled"
                              value={value}
                              defaultChecked={
                                (school.flag_overrides[row.key] ?? row.enabled) === (value === "on")
                              }
                              className="size-4 accent-primary"
                            />
                            {value === "on" ? t("forcedOn") : t("forcedOff")}
                          </label>
                        ))}
                      </fieldset>
                    )}
                  </ActionDialog>
                  {existing ? (
                    <ActionDialog
                      triggerLabel={t("clearOverride")}
                      triggerSize="sm"
                      triggerVariant="ghost"
                      triggerDescription={row.key}
                      title={t("clearOverrideTitle", { key: row.key })}
                      confirmLabel={t("clearOverride")}
                      stepUp
                      schema={z.object({ version: requiredInt(1, 2_147_483_647) })}
                      invalidate={invalidate}
                      submit={(input) =>
                        unwrap(
                          api.DELETE("/api/v1/platform/flags/{key}/tenants/{tenant_id}", {
                            params: { path, header: { "If-Match": ifMatch(input.version) } },
                          }),
                        )
                      }
                    >
                      {/* Read when the dialog opens (FR-PLT-140). */}
                      {() => <input type="hidden" name="version" defaultValue={existing.version} />}
                    </ActionDialog>
                  ) : null}
                </div>
              );
            },
          },
        ]
      : []),
  ];
  return (
    <DataTableV2
      id="platform.school-flags"
      caption={t("title")}
      captionHidden
      columns={columns}
      state={globals}
      rowKey={(row) => row.key}
      emptyTitle={t("emptyTitle")}
      emptyBody={t("emptyBody")}
    />
  );
}

function TicketsTab({ schoolId }: { schoolId: string }) {
  const t = useTranslations("platform.support");
  const api = useBffClient("operator");
  const query = { tenant_id: schoolId, limit: LIST_PAGE_SIZE };
  // Cursor-paged: a school's older tickets are on the next pages (they were cut off at 100).
  const ticketList = usePagedList([...PK.tickets, "list", query], (cursor) =>
    unwrap(
      api.GET("/api/v1/platform/support/tickets", {
        params: { query: { ...query, ...(cursor ? { cursor } : {}) } },
      }),
    ),
  );
  return (
    <div className="space-y-4">
      <TicketTable tickets={ticketList.state} caption={t("title")} />
      <ShowMore list={ticketList} />
    </div>
  );
}

/** Every invoice of the school, newest first, a page at a time (FR-UX-ERR-006). */
function SchoolInvoices({ schoolId }: { schoolId: string }) {
  const t = useTranslations("platform.schoolDetail");
  const ti = useTranslations("platform.invoices");
  const api = useBffClient("operator");
  const query = { tenant_id: schoolId, limit: 25 };
  const { rows, pager } = useCursorPages([...PK.invoices, "school", schoolId], (cursor) =>
    unwrap(
      api.GET("/api/v1/platform/invoices", {
        params: { query: { ...query, ...(cursor ? { cursor } : {}) } },
      }),
    ),
  );
  return (
    <div className="space-y-4">
      <InvoiceTable invoices={rows} caption={t("tabs.invoices")} />
      <CursorPagination label={ti("pagesLabel")} pageSize={query.limit} {...pager} />
    </div>
  );
}
