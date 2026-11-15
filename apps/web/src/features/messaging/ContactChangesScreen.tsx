"use client";

import { useLocale, useTranslations } from "next-intl";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Icon } from "@/components/ui/Icon";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount, formatDate } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import * as z from "@/lib/zod";
import {
  CONTACT_KEYS,
  REJECT_REASONS,
  approveChange,
  contactSlipHref,
  rejectChange,
  useNumbersToCheck,
  usePendingChanges,
  type ContactChange,
  type NumberToCheck,
  type RejectReason,
} from "./contacts-data";
import { READ, RECORD, isUnavailable, useMessagingSettings } from "./data";

/**
 * FP-06 (FR-MSG-081, FR-MSG-082, FR-MSG-084): /messages/numbers. Requests from parents who
 * sent the code of a change-of-number slip from a new number (both numbers as their last four
 * digits), approved or rejected by a person, and the numbers where messages keep failing with a
 * link to print a change-of-number slip. The API checks every permission (approving also needs
 * the guardian edit permission); these checks only decide what the screen offers.
 */

const UPDATE_GUARDIAN = "student.update_nonidentity";

function Students({ items }: { items: ContactChange["students"] }) {
  const t = useTranslations("messaging.contacts");
  if (items.length === 0) return <span className="text-ink-muted">{t("hidden")}</span>;
  return (
    <ul className="space-y-0.5">
      {items.map((s) => (
        <li key={s.student_id}>
          {s.name ?? t("hidden")}
          {s.class_section ? <span className="text-ink-muted"> · {s.class_section}</span> : null}
        </li>
      ))}
    </ul>
  );
}

function Guardian({ name, relationship }: { name: string | null; relationship: string | null }) {
  const t = useTranslations("messaging.contacts");
  if (name === null) return <span className="text-ink-muted">{t("hidden")}</span>;
  return (
    <span>
      <span className="font-semibold text-ink">{name}</span>
      {relationship ? <span className="text-ink-muted"> ({relationship})</span> : null}
    </span>
  );
}

function Decision({ change, canApprove }: { change: ContactChange; canApprove: boolean }) {
  const t = useTranslations("messaging.contacts");
  const api = useBffClient("staff");
  const invalidate = [CONTACT_KEYS.pending, CONTACT_KEYS.check];
  const newLast4 = change.new_last4 ?? "";
  return (
    <span className="flex flex-wrap gap-1">
      {canApprove ? (
        <ActionDialog
          triggerLabel={t("approve")}
          triggerSize="sm"
          triggerVariant="primary"
          title={t("approveTitle")}
          description={t("approveBody", { new: newLast4 })}
          confirmLabel={t("approve")}
          schema={z.object({})}
          invalidate={invalidate}
          errorNamespace="messaging"
          submit={() => approveChange(api, change)}
        >
          {() => null}
        </ActionDialog>
      ) : null}
      <ActionDialog
        triggerLabel={t("reject")}
        triggerSize="sm"
        title={t("rejectTitle")}
        description={t("rejectBody")}
        confirmLabel={t("reject")}
        confirmVariant="danger"
        schema={z.object({ reason: z.enum(REJECT_REASONS as [string, ...string[]]) })}
        invalidate={invalidate}
        errorNamespace="messaging"
        submit={(input) => rejectChange(api, change, input.reason as RejectReason)}
      >
        {(errors) => (
          <SelectField
            name="reason"
            label={t("rejectReason")}
            error={errors.reason}
            defaultValue="number_not_confirmed"
            options={REJECT_REASONS.map((r) => ({ value: r, label: t(`rejectReasons.${r}`) }))}
          />
        )}
      </ActionDialog>
    </span>
  );
}

function PendingCard() {
  const t = useTranslations("messaging.contacts");
  const can = useStaffCan();
  const pending = usePendingChanges();
  const rows: Loadable<readonly ContactChange[]> =
    pending.status === "ready" ? { status: "ready", data: pending.data.items } : pending;
  const canApprove = can(UPDATE_GUARDIAN);
  const columns: ColumnV2<ContactChange>[] = [
    {
      key: "guardian",
      header: t("columns.guardian"),
      cell: (row) => <Guardian name={row.guardian_name} relationship={row.relationship} />,
    },
    {
      key: "students",
      header: t("columns.students"),
      cell: (row) => <Students items={row.students} />,
    },
    {
      key: "numbers",
      header: t("columns.numbers"),
      cell: (row) => (
        <span className="space-y-1">
          <Value>
            {row.old_last4
              ? t("numberChange", { old: row.old_last4, new: row.new_last4 ?? "" })
              : t("numberNew", { new: row.new_last4 ?? "" })}
          </Value>
          {row.number_on_record ? (
            <span className="block text-sm text-warning-ink">{t("onRecord")}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "requested",
      header: t("columns.requested"),
      cell: (row) => (row.requested_at ? (formatDate(row.requested_at) ?? "") : ""),
    },
    {
      key: "actions",
      header: t("columns.actions"),
      cell: (row) => <Decision change={row} canApprove={canApprove} />,
    },
  ];
  return (
    <Card title={t("pendingTitle")}>
      <DataTableV2
        id="contact-changes"
        caption={t("pendingCaption")}
        columns={columns}
        state={rows}
        rowKey={(row) => row.id}
        stacked
        emptyTitle={t("pendingEmptyTitle")}
        emptyBody={t("pendingEmptyBody")}
      />
      {pending.status === "ready" && pending.data.truncated ? (
        <p className="mt-2 text-sm text-ink-muted">{t("truncated")}</p>
      ) : null}
    </Card>
  );
}

function CheckCard({ canPrint }: { canPrint: boolean }) {
  const t = useTranslations("messaging.contacts");
  const locale = useLocale() as Locale;
  const list = useNumbersToCheck();
  const rows: Loadable<readonly NumberToCheck[]> =
    list.status === "ready" ? { status: "ready", data: list.data.items } : list;
  const columns: ColumnV2<NumberToCheck>[] = [
    {
      key: "guardian",
      header: t("columns.guardian"),
      cell: (row) => <Guardian name={row.guardian_name} relationship={row.relationship} />,
    },
    {
      key: "students",
      header: t("columns.students"),
      cell: (row) => <Students items={row.students} />,
    },
    {
      key: "numbers",
      header: t("columns.numbers"),
      cell: (row) =>
        row.phone_last4 ? <Value>{t("endsIn", { last4: row.phone_last4 })}</Value> : "",
    },
    {
      key: "reason",
      header: t("columns.reason"),
      cell: (row) => (
        <span className="space-y-1">
          <span className="block">{t(`checkReasons.${row.reason}`)}</span>
          {row.open_change_status ? (
            <Pill variant="sample">
              {row.open_change_status === "pending" ? t("openPending") : t("openSlip")}
            </Pill>
          ) : null}
        </span>
      ),
    },
    {
      key: "failed",
      header: t("columns.failed"),
      numeric: true,
      cell: (row) => (
        <Value>
          {`${formatCount(row.failed_count, locale) ?? String(row.failed_count)} · ${
            formatDate(row.last_failed_at) ?? ""
          }`}
        </Value>
      ),
    },
    {
      key: "actions",
      header: t("columns.actions"),
      cell: (row) =>
        canPrint ? (
          <a
            href={contactSlipHref(row.guardian_id)}
            target="_blank"
            rel="noopener"
            className={buttonClasses("secondary", "sm")}
          >
            <Icon name="file" className="size-4" />
            {t("printSlip")}
          </a>
        ) : null,
    },
  ];
  return (
    <Card title={t("checkTitle")} description={t("checkDescription")}>
      <DataTableV2
        id="numbers-to-check"
        caption={t("checkCaption")}
        columns={columns}
        state={rows}
        rowKey={(row) => row.guardian_id}
        stacked
        emptyTitle={t("checkEmptyTitle")}
        emptyBody={t("checkEmptyBody")}
      />
      {list.status === "ready" && list.data.truncated ? (
        <p className="mt-2 text-sm text-ink-muted">{t("truncated")}</p>
      ) : null}
    </Card>
  );
}

/** /messages/numbers: number change requests and the numbers to check. */
export function ContactChangesScreen() {
  const t = useTranslations("messaging.contacts");
  const tm = useTranslations("messaging");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const canRecord = can(RECORD);
  const canRead = can(READ);
  const settings = useMessagingSettings(me !== undefined && (canRecord || canRead));
  const off = settings.status === "ready" && !settings.data.contact_changes_enabled;
  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[
          { label: tn("home"), href: "/" },
          { label: tm("logTitle"), href: "/messages" },
          { label: t("title") },
        ]}
      />
      {me !== undefined && !canRecord && !canRead ? (
        <EmptyState icon="lock" title={t("noAccessTitle")} body={t("noAccessBody")} />
      ) : isUnavailable(settings) ? (
        <EmptyState
          icon="search"
          title={tm("reach.unavailableTitle")}
          body={tm("reach.unavailableBody")}
        />
      ) : (
        <>
          {off ? <Alert tone="info">{t("off")}</Alert> : null}
          {canRecord ? <PendingCard /> : null}
          {canRead ? <CheckCard canPrint={canRecord && !off} /> : null}
        </>
      )}
    </div>
  );
}
