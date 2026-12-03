"use client";

import { useLocale, useTranslations } from "next-intl";
import { Fragment, useState, type ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { buttonClasses } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/LoadingState";
import { Menu, type MenuEntry } from "@/components/ui/Menu";
import type { Locale } from "@/i18n/routing";
import { RetryFailed } from "@/lib/bff/retry-failed";
import { formatInr } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import { onPrintClick } from "@/lib/print-page";
import { creditPaise, fromPaise, isFeesOff, printHref, type DueLine } from "./data";

/** Loading, "fees are not switched on" (404 module_hidden), an error, or the content. */
export function FeesGate<T>({
  data,
  children,
}: {
  data: Loadable<T>;
  children: (value: T) => ReactNode;
}) {
  const t = useTranslations("fees");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  if (data.status === "loading") return <LoadingState label={tc("loading")} />;
  if (isFeesOff(data)) {
    return (
      <Alert tone="info" title={t("off.title")}>
        {t("off.body")}
      </Alert>
    );
  }
  if (data.status === "unavailable") {
    return (
      <Alert tone="info" title={tc("notAvailableYetTitle")}>
        {tc("notAvailableYetBody")}
      </Alert>
    );
  }
  if (data.status === "error") {
    return (
      <Alert tone="danger" title={tc("loadErrorTitle")}>
        <p>{data.reason ? te(`load.${data.reason}`) : tc("loadErrorBody")}</p>
        {data.reason ? null : <RetryFailed />}
      </Alert>
    );
  }
  return <>{children(data.data)}</>;
}

/** Rupees in Indian grouping (₹1,25,000.00) in the figures font, never wrapped or cut. */
export function Amount({
  value,
  className,
}: {
  value: string | null | undefined;
  className?: string;
}) {
  const locale = useLocale() as Locale;
  return (
    <span className={className ?? "num whitespace-nowrap"}>
      {formatInr(value ?? null, locale) ?? "—"}
    </span>
  );
}

/**
 * "Paid more than is charged now" (FR-FYR-008): why the balance is lower than what is left to
 * pay, and what to do with the money. Nothing without such a line.
 */
export function CreditNote({ lines }: { lines: readonly Pick<DueLine, "due">[] }) {
  const t = useTranslations("fees");
  const locale = useLocale() as Locale;
  const credit = creditPaise(lines);
  if (credit <= 0) return null;
  return (
    <Alert tone="info" title={t("creditTitle")}>
      {t("creditBody", { amount: formatInr(fromPaise(credit), locale) ?? "" })}
    </Alert>
  );
}

const RECEIPT_PILL: Record<string, PillVariant> = { issued: "done", cancelled: "negative" };
const REQUEST_PILL: Record<string, PillVariant> = {
  pending: "progress",
  approved: "done",
  processed: "done",
  rejected: "negative",
  withdrawn: "tag",
  processing: "progress",
  failed: "negative",
};

export function ReceiptStatusPill({ status }: { status: string }) {
  const t = useTranslations("fees.receiptStatus");
  return <Pill variant={RECEIPT_PILL[status] ?? "tag"}>{t(status as "issued")}</Pill>;
}

export function RequestStatusPill({ status }: { status: string }) {
  const t = useTranslations("fees.requestStatus");
  return <Pill variant={REQUEST_PILL[status] ?? "tag"}>{t(status as "pending")}</Pill>;
}

/**
 * WF-03 (FR-FEE-026): the second person's note on a decided request (the reason for a
 * rejection, or an approval note). The maker's "request decided" notification opens the
 * screen that shows it.
 */
export function DecisionNote({
  request,
}: {
  request: { status: string; decided_by_name: string | null; decision_note: string | null };
}) {
  const t = useTranslations("fees");
  if (request.status === "pending" || !request.decision_note) return null;
  return (
    <p className="text-sm break-words">
      <span className="font-semibold">
        {t("decisionNote", { name: request.decided_by_name ?? "—" })}
      </span>{" "}
      <span className="whitespace-pre-line">{request.decision_note}</span>
    </p>
  );
}

export function ModeText({ mode }: { mode: string }) {
  const t = useTranslations("fees.modes");
  return <>{t(mode as "cash")}</>;
}

/** Opens an API print page (strict CSP, no scripts) in a new tab and its print dialog with it. */
export function PrintLink({ path, label }: { path: string; label: string }) {
  const t = useTranslations("fees");
  return (
    <a
      href={printHref(path)}
      target="_blank"
      rel="noopener noreferrer"
      onClick={onPrintClick()}
      className={buttonClasses("secondary", "md")}
    >
      <Icon name="file" className="size-4" />
      {label}
      <span className="sr-only"> ({t("newTab")})</span>
    </a>
  );
}

/** Controlled open for a dialog a "More" menu item opens (ActionDialog/FormDialog `open`). */
export interface DialogControl {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/** One item of a page's "More" menu: an action, a link, or a confirm dialog it opens. */
export type MoreItem =
  | {
      id: string;
      label: string;
      onSelect: () => void;
      danger?: boolean;
      disabled?: boolean;
    }
  | { id: string; label: string; href: string }
  | {
      id: string;
      label: string;
      danger?: boolean;
      /** Renders an `ActionDialog` or `FormDialog` with `open`/`onOpenChange` from `control`. */
      dialog: (control: DialogControl) => ReactNode;
    };

/**
 * The secondary actions of a page header under one "More" button (docs/17 §5). Confirm
 * dialogs stay `ActionDialog`s (consequence line, step-up, idempotency key), opened through
 * their controlled `open` prop: the menu closes (focus back on "More"), then the dialog opens
 * and, when it closes, returns focus to the "More" button. Renders nothing without items.
 */
export function MoreActions({ label, items }: { label: string; items: readonly MoreItem[] }) {
  const tu = useTranslations("ui");
  const [openId, setOpenId] = useState<string | null>(null);
  if (items.length === 0) return null;
  const entries: MenuEntry[] = items.map((item): MenuEntry => {
    if ("href" in item) return { kind: "link", id: item.id, label: item.label, href: item.href };
    if ("dialog" in item) {
      return {
        id: item.id,
        label: item.label,
        danger: item.danger === true,
        onSelect: () => setOpenId(item.id),
      };
    }
    return {
      id: item.id,
      label: item.label,
      danger: item.danger === true,
      disabled: item.disabled === true,
      onSelect: item.onSelect,
    };
  });
  return (
    <>
      <Menu
        label={label}
        variant="button"
        trigger={
          <>
            {tu("more")}
            <Icon name="chevronDown" className="size-4" />
          </>
        }
        entries={entries}
      />
      {items.map((item) =>
        "dialog" in item ? (
          <Fragment key={item.id}>
            {item.dialog({
              open: openId === item.id,
              onOpenChange: (open) => setOpenId(open ? item.id : null),
            })}
          </Fragment>
        ) : null,
      )}
    </>
  );
}

/** "Who cannot see this" note for people without the permission (no API call made). */
export function NoAccess() {
  const t = useTranslations("fees");
  return (
    <Alert tone="info" title={t("noAccessTitle")}>
      {t("noAccessBody")}
    </Alert>
  );
}
