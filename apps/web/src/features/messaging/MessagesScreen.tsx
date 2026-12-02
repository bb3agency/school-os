"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId, useState, type ReactNode } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button, ButtonLink, buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import type { FilterChip } from "@/components/ui/FilterChips";
import { Icon } from "@/components/ui/Icon";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { useSchoolStructure, useSectionOptions } from "@/features/students/StudentList";
import { CursorPagination, useCursorStack } from "@/features/students/paging";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDateTime } from "@/lib/format";
import { useSoleOption } from "@/lib/use-sole-option";
import type { Loadable } from "@/lib/loadable";
import * as z from "@/lib/zod";
import {
  CATEGORIES,
  KEYS,
  MESSAGE_PURPOSES,
  MESSAGE_STATUSES,
  READ,
  RECORD,
  SEND,
  isUnavailable,
  MAX_CHOSEN_SLIPS,
  sectionSlipsHref,
  useMessagingSettings,
  type Category,
  type Message,
  type MessagePurpose,
  type MessageStatus,
  type RevokeLinkOut,
  LOG_PAGE_SIZE,
  searchOrScoped,
} from "./data";
import { CLOSURE_SEND } from "./reach-data";

/** Listing a section's students for the slip picker (FR-MSG-111). */
const STUDENT_READ = "student.read_basic";
import { AutomaticCard, BroadcastsCard } from "./BroadcastScreens";
import { MessagingGate } from "./WhatsAppSettingsScreen";

const STATUS_PILL: Record<MessageStatus, PillVariant> = {
  queued: "progress",
  sent: "progress",
  delivered: "done",
  read: "done",
  failed: "negative",
  skipped: "sample",
};

const NO_FIELDS = z.object({});

function StatusCell({ message }: { message: Message }) {
  const t = useTranslations("messaging.log");
  const why =
    message.status === "skipped"
      ? message.skip_reason
      : message.status === "failed"
        ? message.error_reason
        : null;
  return (
    <span className="flex flex-col items-start gap-1">
      <Pill variant={STATUS_PILL[message.status]}>{t(`statuses.${message.status}`)}</Pill>
      {why ? (
        <span className="text-sm text-ink-muted">
          {t.has(`reasons.${why}` as "reasons.no_optin")
            ? t(`reasons.${why}` as "reasons.no_optin")
            : t("reasons.other")}
        </span>
      ) : null}
    </span>
  );
}

const LINK_LIVE: readonly MessageStatus[] = ["sent", "delivered", "read"];

/**
 * "Stop the link" for one message that carried a parent link (ADR-0046 decision 5, FR-PUB-007;
 * `message.send`): the page the message opens stops working at once for the parent. The API
 * audits it and answers `revoked: false` when the link had already stopped.
 */
function RevokeLinkDialog({
  message,
  onOpenChange,
}: {
  message: Message | null;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("messaging.revokeLink");
  const tl = useTranslations("messaging.log");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      open={message !== null}
      onOpenChange={onOpenChange}
      title={t("title")}
      description={
        message
          ? t("description", {
              purpose: tl(`purposes.${message.purpose}`),
              when: formatDateTime(message.queued_at) ?? "",
            })
          : undefined
      }
      confirmLabel={t("confirm")}
      confirmVariant="danger"
      consequence={t("consequence")}
      schema={NO_FIELDS}
      errorNamespace="messaging"
      invalidate={[KEYS.all]}
      submit={() => {
        if (!message) throw new Error("no message");
        return unwrap(
          api.POST("/api/v1/messages/{message_id}/revoke-link", {
            params: { path: { message_id: message.id } },
          }),
        );
      }}
      renderResult={(result: RevokeLinkOut, close) => (
        <>
          <Alert tone="success" live>
            {result.revoked ? t("revoked") : t("alreadyStopped")}
          </Alert>
          <div className="flex justify-end">
            <Button onClick={close}>{t("done")}</Button>
          </div>
        </>
      )}
    />
  );
}

/**
 * Message history and delivery log (US-2208; FR-MSG-016, FR-MSG-017): newest first, filtered by
 * purpose and status (and by student or guardian when shown on their page, e.g. the fee
 * account's Messages tab); a phone shows only as its last four digits; failure and skip
 * reasons in words; the search is a POST body (no personal data in URLs). Holders of
 * `message.send` can stop the parent link a sent message carried. `before` renders above the
 * history once WhatsApp is known to be offered here.
 */
export function MessageHistory({
  studentId,
  guardianId,
  tableId = "messages",
  before,
}: {
  studentId?: string | undefined;
  guardianId?: string | undefined;
  tableId?: string;
  before?: ReactNode;
}) {
  const t = useTranslations("messaging");
  const tl = useTranslations("messaging.log");
  const tr = useTranslations("messaging.revokeLink");
  const can = useStaffCan();
  const me = useStaffMe();
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const filtersId = useId();
  const [purpose, setPurpose] = useState<MessagePurpose | "">("");
  const [status, setStatus] = useState<MessageStatus | "">("");
  const pages = useCursorStack();
  const cursor = pages.cursor ?? null;
  const [revoking, setRevoking] = useState<Message | null>(null);
  const filter = JSON.stringify({ purpose, status, studentId, guardianId, cursor });
  const allowed = can(READ);
  const canRevoke = can(SEND);
  const page = useApiQuery(
    KEYS.messages(filter),
    () =>
      searchOrScoped(
        api.POST("/api/v1/messages/search", {
          body: {
            ...(purpose ? { purpose } : {}),
            ...(status ? { status } : {}),
            ...(studentId ? { student_id: studentId } : {}),
            ...(guardianId ? { guardian_id: guardianId } : {}),
            ...(cursor ? { cursor } : {}),
            limit: LOG_PAGE_SIZE,
          },
        }),
      ),
    { enabled: me !== undefined && allowed },
  );
  const rows: Loadable<readonly Message[]> =
    me === undefined
      ? { status: "loading" }
      : page.status === "ready"
        ? { status: "ready", data: page.data.items }
        : page;
  const nextCursor = page.status === "ready" ? (page.data.next_cursor ?? null) : null;

  const choosePurpose = (value: MessagePurpose | "") => {
    pages.reset();
    setPurpose(value);
  };
  const chooseStatus = (value: MessageStatus | "") => {
    pages.reset();
    setStatus(value);
  };
  const chips: FilterChip[] = [
    ...(purpose ? [{ id: "purpose", label: tl("purpose"), value: tl(`purposes.${purpose}`) }] : []),
    ...(status ? [{ id: "status", label: tl("status"), value: tl(`statuses.${status}`) }] : []),
  ];

  const columns: ColumnV2<Message>[] = [
    {
      key: "time",
      header: tl("columns.time"),
      className: "num whitespace-nowrap",
      cell: (item) => <Value>{formatDateTime(item.queued_at)}</Value>,
    },
    {
      key: "purpose",
      header: tl("columns.purpose"),
      cell: (item) => tl(`purposes.${item.purpose}`),
    },
    {
      key: "language",
      header: tl("columns.language"),
      cell: (item) => (
        <>
          {tl(`languages.${item.language}`)}
          {item.language_fallback ? (
            <span className="block text-sm text-ink-muted">{tl("fallback")}</span>
          ) : null}
        </>
      ),
    },
    {
      key: "phone",
      header: tl("columns.phone"),
      className: "num whitespace-nowrap",
      // Only the last four digits ever reach the browser (FR-MSG-017).
      cell: (item) => (
        <Value>{item.phone_last4 ? tl("phoneEnding", { last4: item.phone_last4 }) : null}</Value>
      ),
    },
    {
      key: "status",
      header: tl("columns.status"),
      cell: (item) => <StatusCell message={item} />,
    },
    ...(canRevoke
      ? [
          {
            key: "link",
            name: tl("columns.link"),
            header: tl("columns.link"),
            cell: (item: Message) =>
              item.has_link && LINK_LIVE.includes(item.status) ? (
                <span className="relative z-[1]">
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setRevoking(item)}
                    aria-label={tr("rowLabel", {
                      purpose: tl(`purposes.${item.purpose}`),
                      when: formatDateTime(item.queued_at) ?? "",
                    })}
                  >
                    {tr("open")}
                  </Button>
                </span>
              ) : null,
          } satisfies ColumnV2<Message>,
        ]
      : []),
  ];

  if (page.status === "ready" && page.data.scoped) {
    // A class teacher's grant covers the students of their sections, one student at a time.
    return <EmptyState icon="users" title={t("scopedTitle")} body={t("scopedBody")} />;
  }
  if (isUnavailable(page)) {
    // 404 module_unavailable: WhatsApp is not offered here; say so, not "could not load".
    return <MessagingGate data={page}>{() => null}</MessagingGate>;
  }
  return (
    <>
      {before}
      <h2 className="text-lg font-semibold text-ink">{t("historyTitle")}</h2>
      <DataTableV2
        id={tableId}
        caption={t("logTitle")}
        captionHidden
        columns={columns}
        state={rows}
        rowKey={(item) => item.id}
        stacked
        toolbar={
          <div role="search" aria-labelledby={filtersId} className="flex flex-wrap items-end gap-3">
            <span id={filtersId} className="sr-only">
              {tl("filtersLabel")}
            </span>
            <SelectField
              label={tl("purpose")}
              value={purpose}
              onChange={(event) => choosePurpose(event.target.value as MessagePurpose | "")}
              placeholder={tl("all")}
              options={MESSAGE_PURPOSES.map((p) => ({ value: p, label: tl(`purposes.${p}`) }))}
            />
            <SelectField
              label={tl("status")}
              value={status}
              onChange={(event) => chooseStatus(event.target.value as MessageStatus | "")}
              placeholder={tl("all")}
              options={MESSAGE_STATUSES.map((s) => ({ value: s, label: tl(`statuses.${s}`) }))}
            />
          </div>
        }
        chips={chips}
        onRemoveChip={(id) => (id === "purpose" ? choosePurpose("") : chooseStatus(""))}
        onClearFilters={() => {
          pages.reset();
          setPurpose("");
          setStatus("");
        }}
        emptyTitle={tl("emptyTitle")}
        emptyBody={tl("emptyBody")}
        noResultsTitle={tl("noResultsTitle")}
        onRetry={() => void queryClient.invalidateQueries({ queryKey: KEYS.messages(filter) })}
        footer={
          <CursorPagination
            label={t("logTitle")}
            page={pages.page}
            pageSize={LOG_PAGE_SIZE}
            rowCount={rows.status === "ready" ? rows.data.length : 0}
            onPrevious={pages.hasPrevious ? pages.previous : undefined}
            onNext={nextCursor ? () => pages.next(nextCursor) : undefined}
          />
        }
      />
      {canRevoke ? (
        <RevokeLinkDialog
          message={revoking}
          onOpenChange={(open) => {
            if (!open) setRevoking(null);
          }}
        />
      ) : null}
    </>
  );
}

/** System roles whose `message.read` reaches their sections only (authz/roles.yaml). */
const SECTION_ROLES: ReadonlySet<string> = new Set(["class_teacher", "teacher"]);

/** The delivery log page (/messages): sending cards, then the message history. */
export function MessagesScreen({
  studentId,
  guardianId,
}: {
  studentId?: string | undefined;
  guardianId?: string | undefined;
}) {
  const t = useTranslations("messaging");
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = can(READ);
  // FR-PHN-008: the urgent closures list is for the whole school; a class teacher's grant covers
  // their sections, so the link only led to "no access".
  const sectionsOnly =
    me !== undefined && me.roles.length > 0 && me.roles.every((role) => SECTION_ROLES.has(role));
  return (
    <div className="space-y-5">
      <PageHeader
        title={t("logTitle")}
        description={t("logDescription")}
        actions={
          <>
            {allowed ? (
              <ButtonLink href="/messages/reach" variant="secondary">
                {t("reach.open")}
              </ButtonLink>
            ) : null}
            {(allowed && !sectionsOnly) || can(CLOSURE_SEND) ? (
              <ButtonLink href="/messages/closures" variant="secondary">
                {t("closures.open")}
              </ButtonLink>
            ) : null}
            {can(RECORD) || allowed ? (
              <ButtonLink href="/messages/numbers" variant="secondary">
                {t("contacts.open")}
              </ButtonLink>
            ) : null}
            {can(RECORD) ? (
              <ButtonLink href="/messages/slips" variant="secondary">
                {t("slips.open")}
              </ButtonLink>
            ) : null}
          </>
        }
      />
      {me !== undefined && !allowed ? (
        <EmptyState icon="lock" title={t("noAccessTitle")} body={t("noAccessBody")} />
      ) : (
        <MessageHistory
          studentId={studentId}
          guardianId={guardianId}
          before={
            !studentId && !guardianId ? (
              <>
                <BroadcastsCard />
                <AutomaticCard />
              </>
            ) : null
          }
        />
      )}
    </div>
  );
}

/**
 * Printable join slips for a section or for students picked from it (US-2202 AC2; FR-MSG-009,
 * FR-MSG-111): each guardian with a mobile number gets a slip in their parent language with a
 * single-use code and the school's QR. The print view opens through the BFF in a new tab (A4,
 * two slips a page, the API's strict CSP); the link carries ids only. The student picker lists
 * the section's students the reader may see (`student.read_basic`, their scope); the API
 * checks every chosen student against the section and the reader's reach again.
 *
 * FR-MSG-112 (T2-1): where WhatsApp is not offered (the settings probe answers 404
 * `module_unavailable`, as on the other Messages pages) the page says so instead of a form whose
 * print link would fail. The page header keeps the trail Home, Messages, join slips.
 */
export function JoinSlipsScreen() {
  const t = useTranslations("messaging.slips");
  const tm = useTranslations("messaging");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const structure = useSchoolStructure();
  const sections = useSectionOptions(structure);
  const [sectionId, setSectionId] = useState("");
  const [chosen, setChosen] = useState<Set<Category>>(() => new Set(CATEGORIES));
  const [audience, setAudience] = useState<"section" | "chosen">("section");
  const [picked, setPicked] = useState<Set<string>>(() => new Set());
  const allowed = can(RECORD);
  const canPick = can(STUDENT_READ);
  const settings = useMessagingSettings(me !== undefined && allowed && can(READ));
  // FR-UX-SEL-001: a class teacher with one section has it chosen; several are left to pick.
  useSoleOption(
    sections.map((option) => option.value),
    me !== undefined &&
      structure.years.status === "ready" &&
      structure.classes.status === "ready" &&
      structure.sections.status === "ready",
    sectionId,
    setSectionId,
  );
  const legendId = useId();
  const audienceId = useId();
  const hintId = useId();
  const picking = canPick && audience === "chosen";
  const pickedIds = [...picked];
  const ready =
    sectionId !== "" &&
    chosen.size > 0 &&
    (!picking || (pickedIds.length > 0 && pickedIds.length <= MAX_CHOSEN_SLIPS));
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
      {me !== undefined && !allowed ? (
        <EmptyState icon="lock" title={tm("noAccessTitle")} body={tm("noAccessBody")} />
      ) : isUnavailable(settings) ? (
        <EmptyState
          icon="search"
          title={tm("reach.unavailableTitle")}
          body={tm("reach.unavailableBody")}
        />
      ) : (
        <Card className="max-w-2xl">
          <div className="space-y-4">
            <SelectField
              label={t("section")}
              value={sectionId}
              onChange={(event) => {
                setSectionId(event.target.value);
                setPicked(new Set());
              }}
              placeholder={t("chooseSection")}
              options={sections}
            />
            <fieldset aria-labelledby={legendId} className="space-y-2">
              <legend id={legendId} className="font-semibold text-ink">
                {t("categories")}
              </legend>
              {CATEGORIES.map((category) => (
                <div key={category} className="flex min-h-8 items-center gap-2">
                  <input
                    id={`slip-${category}`}
                    type="checkbox"
                    className="size-5"
                    checked={chosen.has(category)}
                    onChange={(event) =>
                      setChosen((current) => {
                        const next = new Set(current);
                        if (event.target.checked) next.add(category);
                        else next.delete(category);
                        return next;
                      })
                    }
                  />
                  <label htmlFor={`slip-${category}`}>{t(`category.${category}`)}</label>
                </div>
              ))}
            </fieldset>
            {canPick ? (
              <fieldset aria-labelledby={audienceId} className="space-y-2">
                <legend id={audienceId} className="font-semibold text-ink">
                  {t("audience")}
                </legend>
                {(["section", "chosen"] as const).map((value) => (
                  <div key={value} className="flex min-h-8 items-center gap-2">
                    <input
                      id={`slip-audience-${value}`}
                      type="radio"
                      name="slip-audience"
                      className="size-5"
                      checked={audience === value}
                      onChange={() => setAudience(value)}
                    />
                    <label htmlFor={`slip-audience-${value}`}>
                      {value === "section" ? t("audienceSection") : t("audienceChosen")}
                    </label>
                  </div>
                ))}
              </fieldset>
            ) : null}
            {picking && sectionId !== "" ? (
              <SlipStudentPicker sectionId={sectionId} picked={picked} onChange={setPicked} />
            ) : null}
            <p id={hintId} className="text-sm text-ink-muted">
              {t("hint")}
            </p>
            <div className="flex flex-wrap items-center gap-3 border-t border-border pt-4">
              {ready ? (
                <a
                  href={sectionSlipsHref(sectionId, [...chosen], picking ? pickedIds : [])}
                  target="_blank"
                  rel="noopener"
                  aria-describedby={hintId}
                  className={buttonClasses("primary")}
                >
                  <Icon name="file" className="size-4" />
                  {picking ? t("printChosen") : t("print")}
                </a>
              ) : (
                <>
                  <Button disabled aria-disabled>
                    <Icon name="file" className="size-4" />
                    {picking ? t("printChosen") : t("print")}
                  </Button>
                  <p className="text-sm text-ink-muted">
                    {picking ? t("chooseStudentsFirst") : t("chooseFirst")}
                  </p>
                </>
              )}
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}

/**
 * FR-MSG-111: the section's students (current year, the reader's scope; at most
 * MAX_CHOSEN_SLIPS listed) with a tick each. Names stay on screen only; the print link carries
 * the student ids.
 */
function SlipStudentPicker({
  sectionId,
  picked,
  onChange,
}: {
  sectionId: string;
  picked: ReadonlySet<string>;
  onChange: (next: Set<string>) => void;
}) {
  const t = useTranslations("messaging.slips");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const legendId = useId();
  const queryKey = ["staff", "messaging", "slip-students", sectionId];
  const students = useApiQuery(queryKey, () =>
    unwrap(
      api.GET("/api/v1/students", {
        params: { query: { section_id: sectionId, limit: MAX_CHOSEN_SLIPS } },
      }),
    ),
  );
  if (students.status === "loading") {
    return <p className="text-sm text-ink-muted">{t("loadingStudents")}</p>;
  }
  if (students.status !== "ready") {
    // FR-MSG-113: the same "Try again" as the other pickers; the whole-section print stays open.
    return (
      <Alert tone="danger" title={t("studentsLoadError")}>
        <Button
          variant="secondary"
          size="sm"
          className="mt-3"
          onClick={() => void queryClient.refetchQueries({ queryKey })}
        >
          <Icon name="refresh" className="size-4" />
          {tc("retry")}
        </Button>
      </Alert>
    );
  }
  const rows = students.data.data;
  if (rows.length === 0) {
    return <p className="text-sm text-ink-muted">{t("noStudents")}</p>;
  }
  const toggle = (id: string, on: boolean) => {
    const next = new Set(picked);
    if (on) next.add(id);
    else next.delete(id);
    onChange(next);
  };
  return (
    <fieldset aria-labelledby={legendId} className="space-y-2">
      <legend id={legendId} className="font-semibold text-ink">
        {t("students")}
      </legend>
      <p className="text-sm text-ink-muted">{t("studentsHint")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="secondary"
          size="sm"
          onClick={() => onChange(new Set(rows.map((row) => row.id)))}
        >
          {t("selectAll")}
        </Button>
        <Button variant="ghost" size="sm" onClick={() => onChange(new Set())}>
          {t("clearAll")}
        </Button>
        <p className="num text-sm text-ink" aria-live="polite">
          {t("chosenCount", { count: picked.size })}
        </p>
      </div>
      <ul className="max-h-80 space-y-1 overflow-y-auto rounded-md border border-border p-2">
        {rows.map((row) => (
          <li key={row.id} className="flex min-h-8 items-center gap-2">
            <input
              id={`slip-student-${row.id}`}
              type="checkbox"
              className="size-5"
              checked={picked.has(row.id)}
              onChange={(event) => toggle(row.id, event.target.checked)}
            />
            <label htmlFor={`slip-student-${row.id}`} className="min-w-0">
              <span className="break-words">{row.display_name ?? t("unnamed")}</span>
              {row.admission_no ? (
                <span className="ml-2 font-mono text-sm text-ink-muted">{row.admission_no}</span>
              ) : null}
            </label>
          </li>
        ))}
      </ul>
      {students.data.next_cursor ? (
        <p className="text-sm text-ink-muted">{t("tooMany", { max: MAX_CHOSEN_SLIPS })}</p>
      ) : null}
    </fieldset>
  );
}
