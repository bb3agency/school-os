"use client";

import { useTranslations } from "next-intl";
import { useId, useRef, useState } from "react";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { DialogCloseButton } from "@/components/ui/DialogCloseButton";
import { Table, TableScroll, TBody, THead, Th, Tr } from "@/components/ui/Table";
import { Timeline } from "@/components/ui/Timeline";
import { Value } from "@/components/ui/Value";
import { asList, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useDialogClose } from "@/lib/dialog-motion";
import { formatDate } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import { LoadGate, SourceChip, useValueFormatter } from "./parts";
import { SensitiveValue } from "./SensitiveValue";
import type { Attribute, SourceValue, Student, ValueSource } from "./types";

/**
 * "Values by source" (US-301, FR-STU-002, BR-01): the current value each source holds, side by
 * side, from GET /students/{id}/values, so the office sees where the register, Aadhaar (as
 * printed), UDISE+ and the board registration disagree before a portal submission. Read-only:
 * differences are fixed by recording a value or, for identity fields, a correction request.
 * Restricted values stay masked (only "Show" reveals them, audited); Aadhaar is never more
 * than its last 4 digits (invariant 4).
 */

const MAIN_SOURCES = [
  "admission_register",
  "aadhaar_as_printed",
  "udise_plus",
  "board_registration",
] as const satisfies readonly ValueSource[];
const REGISTER = "admission_register";

export const valuesKey = (studentId: string) => ["staff", "students", studentId, "values"] as const;

/** Same text for comparison: Unicode NFC, trimmed, single spaces (case is kept: it matters). */
export function sameValue(a: string, b: string): boolean {
  const norm = (value: string) => value.normalize("NFC").trim().replace(/\s+/g, " ");
  return norm(a) === norm(b);
}

interface Index {
  sorted: readonly Attribute[];
  byKey: ReadonlyMap<string, Attribute>;
  label: (key: string) => string;
}

/** Compared with the register: "differs", "matches", or null when it can't be compared. */
function comparison(
  value: SourceValue,
  register: SourceValue | undefined,
): "differs" | "matches" | null {
  if (!register || value.id === register.id) return null;
  if (value.masked || register.masked || value.value === null || register.value === null) {
    return null;
  }
  // A value marked wrong, or withdrawn with its import, says nothing about the others.
  if ([value, register].some((item) => item.verification_status === "rejected")) return null;
  return sameValue(value.value, register.value) ? "matches" : "differs";
}

function ShownValue({
  value,
  attribute,
  label,
  studentId,
  canReveal,
}: {
  value: SourceValue;
  attribute: Attribute | undefined;
  label: string;
  studentId: string;
  canReveal: boolean;
}) {
  const format = useValueFormatter();
  if (value.masked) {
    return (
      <SensitiveValue
        studentId={studentId}
        attributeKey={value.attribute_key}
        fieldLabel={label}
        valueId={value.id}
        canReveal={canReveal}
      />
    );
  }
  return <Value>{format(value.value, attribute)}</Value>;
}

/** Every value ever recorded for one field (newest first), replaced ones marked. */
function HistoryDialog({
  label,
  values,
  attribute,
  studentId,
  canReveal,
}: {
  label: string;
  values: readonly SourceValue[];
  attribute: Attribute | undefined;
  studentId: string;
  canReveal: boolean;
}) {
  const t = useTranslations("students.bySource");
  const ts = useTranslations("students");
  const tc = useTranslations("common");
  const dialogRef = useRef<HTMLDialogElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const [open, setOpen] = useState(false);
  // Same exit as every other dialog (instant under reduced motion; docs/17 §5.5).
  const close = useDialogClose(dialogRef, "modal");

  return (
    <>
      <Button
        ref={triggerRef}
        size="sm"
        variant="ghost"
        aria-haspopup="dialog"
        onClick={() => {
          setOpen(true);
          dialogRef.current?.showModal();
        }}
      >
        {t("history")}
        <span className="sr-only">: {label}</span>
      </Button>
      <dialog
        ref={dialogRef}
        aria-labelledby={titleId}
        onClose={() => {
          setOpen(false);
          triggerRef.current?.focus();
        }}
        className="dialog-motion m-auto w-[min(40rem,calc(100vw-2rem))] rounded-xl border border-border bg-surface p-0 text-ink shadow-popover"
      >
        {open ? (
          <>
            <div className="flex items-start justify-between gap-4 p-4 pb-2 sm:p-6 sm:pb-2">
              <h2 id={titleId} className="min-w-0 text-lg font-semibold">
                {t("historyTitle", { field: label })}
              </h2>
              <DialogCloseButton label={tc("close")} onClick={close} />
            </div>
            <ol className="max-h-[60vh] space-y-3 overflow-y-auto overscroll-contain px-4 py-4 text-sm max-sm:max-h-none sm:px-6">
              {values.map((value) => (
                <li key={value.id} className="space-y-1 border-b border-border pb-3 last:border-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <SourceChip source={value.source} verification={value.verification_status} />
                    <ShownValue
                      value={value}
                      attribute={attribute}
                      label={label}
                      studentId={studentId}
                      canReveal={canReveal}
                    />
                    {value.current ? null : <Pill variant="tag">{t("replaced")}</Pill>}
                  </div>
                  <p className="text-xs text-ink-muted">
                    {ts("detail.recordedOn", { date: formatDate(value.recorded_at) ?? "" })}
                    {value.change_request_id ? ` · ${t("fromChangeRequest")}` : ""}
                  </p>
                </li>
              ))}
            </ol>
            <div className="dialog-footer flex justify-end rounded-b-xl border-t border-border bg-surface-muted px-4 py-3 max-sm:[&>*]:flex-1 sm:px-6 sm:py-4">
              <Button variant="secondary" onClick={close}>
                {tc("close")}
              </Button>
            </div>
          </>
        ) : null}
      </dialog>
    </>
  );
}

export interface ValuesBySourceProps {
  studentId: string;
  index: Index;
  canReveal: boolean;
}

export function ValuesBySourceView({
  studentId,
  index,
  canReveal,
  values,
}: ValuesBySourceProps & { values: Loadable<readonly SourceValue[]> }) {
  const t = useTranslations("students.bySource");
  const ts = useTranslations("students");

  if (values.status !== "ready") {
    return (
      <Card title={t("title")} description={t("description")}>
        <LoadGate state={values} />
      </Card>
    );
  }

  const byKey = new Map<string, SourceValue[]>();
  for (const value of values.data) {
    const list = byKey.get(value.attribute_key) ?? [];
    list.push(value);
    byKey.set(value.attribute_key, list);
  }
  const keys = [
    ...index.sorted.map((item) => item.key).filter((key) => byKey.has(key)),
    ...[...byKey.keys()].filter((key) => !index.byKey.has(key)),
  ];
  const isMain = (source: string) => (MAIN_SOURCES as readonly string[]).includes(source);

  return (
    <Card title={t("title")} description={t("description")}>
      {keys.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("empty")}</p>
      ) : (
        <TableScroll label={t("table")}>
          <Table stickyFirstColumn>
            <caption className="sr-only">{t("table")}</caption>
            <THead>
              <Tr>
                <Th>{ts("detail.colField")}</Th>
                {MAIN_SOURCES.map((source) => (
                  <Th key={source}>{ts(`sources.${source}`)}</Th>
                ))}
                <Th>{t("otherSources")}</Th>
              </Tr>
            </THead>
            <TBody>
              {keys.map((key) => {
                const all = byKey.get(key) ?? [];
                const current = all.filter((value) => value.current);
                const register = current.find((value) => value.source === REGISTER);
                const attribute = index.byKey.get(key);
                const label = index.label(key);
                const cell = (value: SourceValue, withChip: boolean) => (
                  <div key={value.id} className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      {withChip ? (
                        <SourceChip
                          source={value.source}
                          verification={value.verification_status}
                        />
                      ) : null}
                      <span className="font-mono">
                        <ShownValue
                          value={value}
                          attribute={attribute}
                          label={label}
                          studentId={studentId}
                          canReveal={canReveal}
                        />
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {withChip ? null : (
                        <span className="text-xs text-ink-muted">
                          {ts(`verification.${value.verification_status}`)}
                        </span>
                      )}
                      {comparison(value, register) === "differs" ? (
                        <Pill variant="negative">{t("differs")}</Pill>
                      ) : comparison(value, register) === "matches" ? (
                        <Pill variant="positive">{t("matches")}</Pill>
                      ) : null}
                    </div>
                  </div>
                );
                return (
                  <tr key={key} className="align-top">
                    <th
                      scope="row"
                      className="px-4 py-4 text-left font-semibold whitespace-normal text-ink"
                    >
                      <span className="block">{label}</span>
                      <span data-print="hide">
                        <HistoryDialog
                          label={label}
                          values={all}
                          attribute={attribute}
                          studentId={studentId}
                          canReveal={canReveal}
                        />
                      </span>
                    </th>
                    {MAIN_SOURCES.map((source) => {
                      const found = current.filter((value) => value.source === source);
                      return (
                        <td key={source} className="px-4 py-4">
                          {found.length === 0 ? (
                            <Value>{null}</Value>
                          ) : (
                            found.map((value) => cell(value, false))
                          )}
                        </td>
                      );
                    })}
                    <td className="px-4 py-4">
                      {current.filter((value) => !isMain(value.source)).length === 0 ? (
                        <Value>{null}</Value>
                      ) : (
                        <div className="space-y-2">
                          {current
                            .filter((value) => !isMain(value.source))
                            .map((value) => cell(value, true))}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </TBody>
          </Table>
        </TableScroll>
      )}
    </Card>
  );
}

/** GET /students/{id}/values (full history; 404 outside the caller's scope). */
function useValues(studentId: string): Loadable<readonly SourceValue[]> {
  const api = useBffClient("staff");
  return useApiQuery(valuesKey(studentId), async () =>
    asList(
      await unwrap(
        api.GET("/api/v1/students/{student_id}/values", {
          params: { path: { student_id: studentId } },
        }),
      ),
    ),
  );
}

export function ValuesBySource(props: ValuesBySourceProps) {
  const values = useValues(props.studentId);
  return <ValuesBySourceView {...props} values={values} />;
}

interface HistoryProps extends ValuesBySourceProps {
  /** Which source's value the record uses: only that one is "in use" (FR-QA5-034). */
  canonical: Student["canonical"];
}

/**
 * Every value recorded for the student as a timeline, newest first (the same GET /values
 * data: nothing new is fetched). Replaced values stay listed; restricted ones stay masked.
 */
export function ValuesHistoryView({
  studentId,
  index,
  canReveal,
  values,
  canonical,
}: HistoryProps & { values: Loadable<readonly SourceValue[]> }) {
  const t = useTranslations("students.detail");
  const tb = useTranslations("students.bySource");
  if (values.status !== "ready") {
    return (
      <Card title={t("historyTitle")} description={t("historyDescription")}>
        <LoadGate state={values} />
      </Card>
    );
  }
  const sorted = [...values.data].sort((a, b) => b.recorded_at.localeCompare(a.recorded_at));
  return (
    <Card title={t("historyTitle")} description={t("historyDescription")}>
      {sorted.length === 0 ? (
        <p className="text-sm text-ink-muted">{tb("empty")}</p>
      ) : (
        <Timeline
          label={t("historyTimeline")}
          items={sorted.map((value) => {
            const label = index.label(value.attribute_key);
            const used =
              value.current &&
              value.verification_status !== "rejected" &&
              canonical[value.attribute_key]?.source === value.source;
            return {
              id: value.id,
              title: label,
              time: <time dateTime={value.recorded_at}>{formatDate(value.recorded_at) ?? ""}</time>,
              status: used ? "done" : "pending",
              statusLabel: used
                ? t("historyInUse")
                : value.current
                  ? t("historyNotUsed")
                  : tb("replaced"),
              body: (
                <span className="font-mono text-ink">
                  <ShownValue
                    value={value}
                    attribute={index.byKey.get(value.attribute_key)}
                    label={label}
                    studentId={studentId}
                    canReveal={canReveal}
                  />
                </span>
              ),
              chips: (
                <>
                  <SourceChip source={value.source} verification={value.verification_status} />
                  {used ? (
                    <Pill variant="positive">{t("historyInUse")}</Pill>
                  ) : value.current ? (
                    <Pill variant="tag">{t("historyNotUsed")}</Pill>
                  ) : (
                    <Pill variant="tag">{tb("replaced")}</Pill>
                  )}
                  {value.change_request_id ? (
                    <Pill variant="review">{t("historyCorrection")}</Pill>
                  ) : null}
                </>
              ),
            };
          })}
        />
      )}
    </Card>
  );
}

export function ValuesHistory(props: HistoryProps) {
  const values = useValues(props.studentId);
  return <ValuesHistoryView {...props} values={values} />;
}
