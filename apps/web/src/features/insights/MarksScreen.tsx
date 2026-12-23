"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import {
  useMemo,
  useRef,
  useState,
  type ClipboardEvent,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import { lazyPart } from "@/components/ui/LazyPart";
import {
  DraftOffer,
  OfflineNotice,
  SaveFailedAlert,
  isUnreachedSave,
} from "@/features/sheets/EntryRecovery";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { listEntryDrafts, type DraftOwner } from "@/lib/entry-drafts";
import { useEntryDraft } from "@/lib/use-entry-draft";
import { fields, record, shape, text } from "@/lib/shape";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorSummary, type SummaryError } from "@/components/ui/ErrorSummary";
import { NumberField } from "@/components/form/NumberField";
import { Toggle } from "@/components/ui/Toggle";
import { Icon } from "@/components/ui/Icon";
import { TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { ApiError, newIdempotencyKey, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { cn } from "@/lib/cn";
import { formatDate } from "@/lib/format";
import { readPref, writePref } from "@/lib/ui-prefs";
import { NARROW_QUERY, useMediaQuery } from "@/lib/use-media-query";
import { useSoleOption } from "@/lib/use-sole-option";
import { UUID_PATTERN } from "@/lib/patterns";
import {
  KEYS,
  PERM,
  changedAfterLock,
  examLock,
  markFor,
  marksColumns,
  useExams,
  useMarks,
  useMyAllocations,
  type MarkIn,
  type MarksGrid,
  type MarksSheet,
} from "./data";
import { ExamLockPanel, MarksHistoryCard } from "./ExamLock";
import type { SheetImport as SheetImportType } from "./SheetImport";
import { LoadFailed, LoadGate, ProblemList, SectionPicker, YearPicker } from "./parts";
import { useSectionOptions } from "@/features/findings/data";

/** Once a term, and for the exam coordinator only. */
const NewExamCard = lazyPart(() => import("./NewExamCard").then((module) => module.NewExamCard));

/**
 * Once a month at most: its code (the upload, the problems list) comes after the class, so a
 * teacher's phone on a slow line has the day's work first.
 */
const SheetImport = lazyPart(() =>
  import("./SheetImport").then((module) => module.SheetImport),
) as typeof SheetImportType;

function MarksTable({ grid }: { grid: MarksGrid }) {
  const t = useTranslations("marks");
  const columns = marksColumns(grid);
  // FR-MRK-033: a subject teacher sees only their subjects, so no overall percentage.
  const showPercent = grid.subject_scope !== "allocated";
  if (grid.students.length === 0) {
    return <EmptyState icon="users" title={t("emptyTitle")} body={t("emptyBody")} />;
  }
  return (
    <TableScroll label={t("gridLabel", { section: grid.section.label, exam: grid.exam.name })}>
      <Table>
        <THead>
          <Tr>
            <Th>{t("columns.roll")}</Th>
            <Th>{t("columns.student")}</Th>
            {columns.map((column) => (
              <Th key={column.subject_id ?? column.subject} numeric>
                {column.subject}
              </Th>
            ))}
            {showPercent ? <Th numeric>{t("columns.percent")}</Th> : null}
          </Tr>
        </THead>
        <TBody>
          {grid.students.map((row) => (
            <Tr key={row.student.student_id}>
              <Td>
                <span className="num font-mono">{row.student.roll_no ?? "—"}</span>
              </Td>
              <Td>{row.student.full_name ?? t("unnamed")}</Td>
              {columns.map((column) => {
                const mark = markFor(row, column);
                return (
                  <Td key={column.subject_id ?? column.subject} numeric>
                    <span>
                      {mark
                        ? mark.absent
                          ? t("absentShort")
                          : `${Number(mark.marks)}/${Number(mark.max_marks)}`
                        : ""}
                    </span>
                    {mark && changedAfterLock(mark) ? (
                      // FR-MRK-014: text, not colour alone.
                      <Badge tone="warning" className="ms-1">
                        {t("changedAfterLock")}
                      </Badge>
                    ) : null}
                  </Td>
                );
              })}
              {showPercent ? (
                <Td numeric>
                  <span>
                    {row.percent === null || row.percent === undefined ? "—" : `${row.percent}%`}
                  </span>
                </Td>
              ) : null}
            </Tr>
          ))}
        </TBody>
      </Table>
    </TableScroll>
  );
}

/**
 * A number the API reads as marks (XA-03): up to four digits and two decimals, no sign,
 * exponent or hex (`Number()` accepts "4e1" and "0x10", which the API refuses with a 422
 * that names no cell).
 */
const MARKS_NUMBER = /^(?:\d{1,4}(?:\.\d{0,2})?|\.\d{1,2})$/;

/**
 * FR-UI-092: whether the typed number is finished, so the next student can come by itself: whole,
 * not above the maximum, and no further digit would fit under it. "72" of 100 is finished; "7" may
 * still become 75, and "10" may still become 100.
 */
export function isFinishedMark(value: string, max: string): boolean {
  const maximum = Number(max);
  if (!/^\d{1,4}$/.test(value) || !Number.isInteger(maximum) || maximum <= 0) return false;
  const mark = Number(value);
  return mark > 0 && mark <= maximum && mark * 10 > maximum;
}

/**
 * FR-QA5-195: what a paste into a marks box holds. A column copied from Excel or Google Sheets
 * comes as one value a line, and a text box drops the line breaks, so "8", "9" became 89 for one
 * child. Several lines are one mark each, for this student and the ones below; cells side by
 * side (a tab) are refused, since nobody can tell which column holds the marks. `null`: one
 * value, which the box takes as typed.
 */
export function readPastedMarks(text: string): { values: string[] } | "columns" | null {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  while (lines.length > 0 && (lines[lines.length - 1] ?? "").trim() === "") lines.pop();
  if (lines.some((line) => line.replace(/\t+$/, "").includes("\t"))) return "columns";
  if (lines.length < 2) return null;
  return { values: lines.map((line) => line.trim()) };
}

/** A UI preference of this browser: go on by itself after the last digit. */
const ADVANCE_PREF = "marks.advance";

const SUBJECT_ID = "marks-subject";
const MAX_ID = "marks-max";
const cellId = (studentId: string) => `marks-${studentId}`;

/**
 * What the marks grid keeps on this device (ADR-0078, D95; FR-MRK-061): the subject (a
 * catalogue subject's name or the typed subject, never a person), the maximum marks and the
 * typed marks per student id. Only values the grid can save ("AB" or a marks number) are kept;
 * no names, roll or admission numbers.
 */
const MARKS_DRAFT_SCREEN = "marks";
// FR-ATT-083 (D95): student ids are UUIDs, so a name in place of an id is refused.
const DRAFT_ID = UUID_PATTERN;
const DRAFT_SUBJECT = /^[\p{L}\p{N} .&()/-]{0,60}$/u;
const DRAFT_MAX = /^[\d.]{0,8}$/;
const DRAFT_VALUE = /^(?:[Aa][Bb]|\d{1,4}(?:\.\d{0,2})?|\.\d{1,2})$/;
interface MarksDraft {
  subject: string;
  max: string;
  values: Record<string, string>;
}
const marksDraftShape = shape<MarksDraft>(
  fields<MarksDraft>({
    subject: text(DRAFT_SUBJECT),
    max: text(DRAFT_MAX),
    values: record(DRAFT_ID, text(DRAFT_VALUE)),
  }),
);

/** The typed marks the draft may hold: saveable values of students in the grid only. */
function draftValues(values: Record<string, string>, ids: readonly string[]) {
  const out: Record<string, string> = {};
  for (const id of ids) {
    const value = (values[id] ?? "").trim();
    if (DRAFT_VALUE.test(value)) out[id] = value;
  }
  return out;
}

/**
 * Enter one subject's marks for the whole section (marks.record; FR-MRK-002). One form for both
 * layouts: a keyboard grid from 640px (Enter or the down arrow moves to the next student) and
 * one student at a time with Previous and Next on phones. Values live in state, so switching
 * layout or student never loses what was typed.
 */
function SubjectEntry({ grid, onSaved }: { grid: MarksGrid; onSaved: () => Promise<void> }) {
  const t = useTranslations("marks.entry");
  const tr = useTranslations("entryRecovery");
  const api = useBffClient("staff");
  const narrow = useMediaQuery(NARROW_QUERY);
  // FT-02 (FR-MRK-032): with a catalogue (or for a subject teacher) the subject is chosen
  // from the grid's columns; a class without one keeps the free-text subject.
  const columns = marksColumns(grid);
  const choose = columns.some((column) => column.subject_id != null);
  const [subject, setSubject] = useState("");
  const [max, setMax] = useState("100");
  const chosen = choose ? columns.find((column) => column.subject === subject) : undefined;
  const [values, setValues] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<SummaryError[]>([]);
  const [bad, setBad] = useState<ReadonlySet<string>>(new Set());
  const [attempt, setAttempt] = useState(0);
  const [index, setIndex] = useState(0);
  const phoneBox = useRef<HTMLInputElement>(null);
  const [advance, setAdvance] = useState(() => readPref(ADVANCE_PREF) === "on");
  const [error, setError] = useState<unknown>(undefined);
  const [saved, setSaved] = useState<number | null>(null);
  const [pending, setPending] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [lockedNow, setLockedNow] = useState(false);
  const [goneSubject, setGoneSubject] = useState<string | null>(null);
  // FR-QA5-195: what the last paste did (or why it did nothing), said where the teacher looks.
  const [pasteNote, setPasteNote] = useState<{ tone: "info" | "warning"; text: string } | null>(
    null,
  );
  const students = grid.students;
  // YA-05: the version of the paper as read (0: no mark yet), so a save cannot overwrite a mark
  // someone else saved since. Subjects match whatever their case, as on the server.
  const versionOf = (row: MarksGrid["students"][number], name: string) =>
    row.marks.find((mark) => mark.subject.toLowerCase() === name.trim().toLowerCase())?.version ??
    0;
  const ids = useMemo(() => students.map((row) => row.student.student_id), [students]);
  // One subject to enter (a subject teacher's, or a class with one): nothing to choose.
  const onlyColumn = choose && columns.length === 1 ? columns[0] : undefined;
  const [soleSet, setSoleSet] = useState(false);
  if (onlyColumn && !soleSet) {
    setSoleSet(true);
    if (subject === "") {
      setSubject(onlyColumn.subject);
      if (onlyColumn.max_marks != null) setMax(String(Number(onlyColumn.max_marks)));
    }
  }
  /** What the school has for this student and subject now ("72/100"), beside the empty box. */
  const savedMark = (row: MarksGrid["students"][number]): string | null => {
    const name = subject.trim().toLowerCase();
    const mark = name ? row.marks.find((m) => m.subject.toLowerCase() === name) : undefined;
    if (!mark) return null;
    return mark.absent ? t("absentShort") : `${Number(mark.marks)}/${Number(mark.max_marks)}`;
  };
  const anySaved = students.some((row) => savedMark(row) !== null);
  const current = Math.min(index, Math.max(students.length - 1, 0));
  // ADR-0078 (FR-MRK-063): one Idempotency-Key per version of what was typed. Any edit makes
  // a new key; Retry of an unchanged save sends the same key, so a save whose answer was lost
  // is replayed by the school instead of recorded twice (or refused as changed by someone).
  const [idempotencyKey, setIdempotencyKey] = useState(newIdempotencyKey);
  const [unreached, setUnreached] = useState<MarkIn[] | null>(null);
  const edited = () => {
    setIdempotencyKey(newIdempotencyKey());
    setUnreached(null);
  };

  // ADR-0078 (FR-MRK-061): what was typed is kept on this device per school, member, section
  // and exam, and offered back (Restore / Discard) when the screen opens again.
  const me = useStaffMe();
  const owner = me ? { tenant: me.tenant_id, member: me.membership_id } : null;
  const kept = useMemo(() => draftValues(values, ids), [values, ids]);
  const draftData: MarksDraft = useMemo(
    () => ({
      subject: DRAFT_SUBJECT.test(subject.trim()) ? subject.trim() : "",
      max: DRAFT_MAX.test(max.trim()) ? max.trim() : "",
      values: kept,
    }),
    [subject, max, kept],
  );
  const draft = useEntryDraft({
    screen: MARKS_DRAFT_SCREEN,
    owner,
    scope: [grid.section.id, grid.exam.id],
    schema: marksDraftShape,
    data: draftData,
    dirty: Object.keys(kept).length > 0,
  });

  function restoreDraft() {
    const data = draft.restore();
    if (!data) return;
    // FR-MRK-067: the kept marks belong to their subject only. When it is gone from the list
    // they are not put back (and the kept copy goes with the next render); marks kept before a
    // subject was chosen come back with no subject chosen.
    if (choose && data.subject && !columns.some((column) => column.subject === data.subject)) {
      setGoneSubject(data.subject);
      return;
    }
    setSubject(data.subject);
    if (data.max) setMax(data.max);
    setValues(draftValues(data.values, ids));
    edited();
  }

  async function send(entries: MarkIn[]) {
    setPending(true);
    setError(undefined);
    setUnreached(null);
    try {
      const out = await unwrap(
        api.POST("/api/v1/sections/{section_id}/exams/{exam_id}/marks", {
          params: { path: { section_id: grid.section.id, exam_id: grid.exam.id } },
          headers: { "Idempotency-Key": idempotencyKey },
          body: { entries, source: "mark" },
        }),
      );
      setSaved(out.written);
      setPasteNote(null);
      // FR-DDA-265: forget what was sent; a mark typed or corrected while the save was on its
      // way stays in its box, to be saved next.
      draft.clear();
      setValues((now) =>
        Object.fromEntries(Object.entries(now).filter(([id, value]) => values[id] !== value)),
      );
      setIdempotencyKey(newIdempotencyKey());
      await onSaved();
    } catch (failure) {
      if (failure instanceof ApiError && failure.code === "marks_changed") {
        // YA-05: show the other person's marks; the typed ones stay for a second look.
        setConflict(true);
        await onSaved();
      } else if (failure instanceof ApiError && failure.code === "exam_locked") {
        // FR-MRK-009: the exam was locked while the teacher typed; show the lock.
        setLockedNow(true);
        await onSaved();
      } else if (isUnreachedSave(failure)) {
        // FR-MRK-062: the school was not reached; the typed marks stay, Retry sends them again.
        setUnreached(entries);
      } else {
        setError(failure);
      }
    } finally {
      setPending(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrors([]);
    setBad(new Set());
    setError(undefined);
    setSaved(null);
    setConflict(false);
    const maximum = Number(max);
    const problems: SummaryError[] = [];
    if (!subject.trim()) {
      problems.push({
        fieldId: SUBJECT_ID,
        message: choose ? t("problem.subjectChoose") : t("problem.subjectRequired"),
      });
    }
    const subjectId = chosen?.subject_id ?? null;
    const maxValid = MARKS_NUMBER.test(max.trim()) && maximum > 0 && maximum <= 1000;
    if (!maxValid) problems.push({ fieldId: MAX_ID, message: t("problem.maxInvalid") });
    const entries: MarkIn[] = [];
    const invalid: string[] = [];
    for (const row of students) {
      const id = row.student.student_id;
      const raw = (values[id] ?? "").trim();
      if (!raw) continue;
      if (/^ab$/i.test(raw)) {
        entries.push({
          student_id: id,
          subject: subject.trim(),
          ...(subjectId ? { subject_id: subjectId } : {}),
          max_marks: max.trim(),
          marks: null,
          absent: true,
          expected_version: versionOf(row, subject),
        });
        continue;
      }
      const value = Number(raw);
      if (!maxValid) continue;
      if (!MARKS_NUMBER.test(raw) || value > maximum) {
        invalid.push(id);
        continue;
      }
      entries.push({
        student_id: id,
        subject: subject.trim(),
        ...(subjectId ? { subject_id: subjectId } : {}),
        max_marks: max.trim(),
        marks: raw,
        absent: false,
        expected_version: versionOf(row, subject),
      });
    }
    const first = invalid[0];
    if (first) problems.push({ fieldId: cellId(first), message: t("problem.marksInvalid") });
    if (problems.length === 0 && entries.length === 0 && ids[0]) {
      problems.push({ fieldId: cellId(ids[0]), message: t("problem.nothingEntered") });
    }
    if (problems.length > 0) {
      setErrors(problems);
      setBad(new Set(invalid));
      setAttempt((value) => value + 1);
      // On a phone, show the first student whose marks need fixing.
      if (first) setIndex(Math.max(ids.indexOf(first), 0));
      return;
    }
    await send(entries);
  }

  function change(id: string, value: string, position?: number) {
    edited();
    const before = values[id] ?? "";
    setValues({ ...values, [id]: value });
    if (
      advance &&
      position !== undefined &&
      value.length > before.length &&
      isFinishedMark(value, max)
    ) {
      const next = ids[position + 1];
      if (narrow && next !== undefined) setIndex(position + 1);
      else if (next !== undefined) document.getElementById(cellId(next))?.focus();
    }
    if (bad.has(id)) {
      const next = new Set(bad);
      next.delete(id);
      setBad(next);
    }
  }

  /** FR-QA5-195: a column pasted from a sheet fills this student's box and the ones below. */
  function paste(position: number, event: ClipboardEvent<HTMLInputElement>) {
    const read = readPastedMarks(event.clipboardData.getData("text"));
    if (read === null) return;
    event.preventDefault();
    if (read === "columns") {
      setPasteNote({ tone: "warning", text: t("paste.columns") });
      return;
    }
    const left = students.length - position;
    if (read.values.length > left) {
      setPasteNote({
        tone: "warning",
        text: t("paste.tooMany", { count: read.values.length, left }),
      });
      return;
    }
    edited();
    const next = { ...values };
    const filled = ids.slice(position, position + read.values.length);
    filled.forEach((id, i) => {
      next[id] = read.values[i] ?? "";
    });
    setValues(next);
    if (filled.some((id) => bad.has(id))) {
      setBad(new Set([...bad].filter((id) => !filled.includes(id))));
    }
    const who = (row: MarksGrid["students"][number] | undefined) =>
      row ? `${row.student.roll_no ?? "—"} ${row.student.full_name ?? t("unnamed")}` : "";
    setPasteNote({
      tone: "info",
      text: t("paste.done", {
        count: filled.length,
        from: who(students[position]),
        to: who(students[position + filled.length - 1]),
      }),
    });
  }

  /** Enter or arrow down: the next student's box; arrow up: the one before (desktop grid). */
  function moveFrom(position: number, event: KeyboardEvent<HTMLInputElement>) {
    const step = event.key === "ArrowUp" ? -1 : event.key === "ArrowDown" ? 1 : 0;
    const enter = event.key === "Enter";
    if (!step && !enter) return;
    const target = position + (step || 1);
    if (narrow) {
      if (enter && target < students.length) {
        event.preventDefault();
        setIndex(target);
      }
      return;
    }
    const next = ids[target];
    if (next === undefined) return; // Enter on the last student submits the form.
    event.preventDefault();
    document.getElementById(cellId(next))?.focus();
  }

  const fieldError = (fieldId: string) => errors.find((e) => e.fieldId === fieldId)?.message;
  const dirty = Object.values(values).some((value) => value.trim() !== "");
  // FR-MRK-062: closing the tab, reloading or leaving inside SchoolOS asks first.
  useUnsavedChangesWarning(dirty, tr("leaveWarning"));

  /** Previous and Next keep the number keypad open: the teacher types the next mark at once. */
  const step = (to: number) => {
    setIndex(to);
    phoneBox.current?.focus();
  };

  const markInput = (position: number, extraClass?: string) => {
    const row = students[position];
    if (!row) return null;
    const id = row.student.student_id;
    const name = row.student.full_name ?? t("unnamed");
    const invalid = bad.has(id);
    const absent = /^ab$/i.test((values[id] ?? "").trim());
    return (
      <div className="space-y-1">
        <div className={cn("flex gap-2", narrow ? undefined : "justify-end")}>
          <input
            ref={narrow ? phoneBox : undefined}
            id={cellId(id)}
            aria-label={t("marksFor", { name })}
            aria-invalid={invalid || undefined}
            aria-describedby={invalid ? `${cellId(id)}-error` : undefined}
            className={cn(
              "num min-h-10 rounded-md border border-border-control bg-surface px-2 text-end text-base text-ink pointer-coarse:min-h-11",
              "aria-invalid:border-2 aria-invalid:border-danger",
              extraClass ?? "w-24",
            )}
            inputMode="decimal"
            enterKeyHint={position < students.length - 1 ? "next" : "done"}
            autoComplete="off"
            value={values[id] ?? ""}
            // Going back to a mark to correct it: the new number replaces the old one.
            onFocus={(event) => event.currentTarget.select()}
            onChange={(event) => change(id, event.target.value, position)}
            onKeyDown={(event) => moveFrom(position, event)}
            onPaste={(event) => paste(position, event)}
          />
          {/* FR-PHN-001: the number keypad has no letters, so "AB" cannot be typed on a phone
              or tablet. Hidden with a mouse and keyboard, where AB is typed. */}
          <Button
            variant={absent ? "primary" : "secondary"}
            aria-pressed={absent}
            aria-label={t("absentFor", { name })}
            className={narrow ? "shrink-0" : "hidden shrink-0 pointer-coarse:inline-flex"}
            onClick={() => change(id, absent ? "" : "AB")}
          >
            {t("absent")}
          </Button>
        </div>
        {invalid ? (
          <p id={`${cellId(id)}-error`} className="text-sm font-semibold text-danger">
            {t("cellInvalid", { max })}
          </p>
        ) : null}
      </div>
    );
  };

  const one = students[current];
  const typedCount = ids.filter((id) => (values[id] ?? "").trim() !== "").length;
  const advanceToggle = (
    <Toggle
      label={t("advance")}
      description={t("advanceHint")}
      checked={advance}
      onCheckedChange={(on) => {
        setAdvance(on);
        writePref(ADVANCE_PREF, on ? "on" : null);
      }}
    />
  );
  return (
    <Card title={t("title")}>
      <form onSubmit={(event) => void save(event)} noValidate className="space-y-4">
        <ErrorSummary errors={errors} attempt={attempt} />
        <OfflineNotice />
        {draft.offer ? (
          <DraftOffer
            savedAt={draft.offer.savedAt}
            count={Object.keys(draft.offer.data.values).length}
            onRestore={restoreDraft}
            onDiscard={draft.discard}
          />
        ) : null}
        {goneSubject ? (
          <Alert tone="warning" live>
            {t("draftSubjectGone", { subject: goneSubject })}
          </Alert>
        ) : null}
        <div className="grid grid-cols-[2fr_1fr] items-start gap-3 sm:max-w-2xl">
          {choose ? (
            <SelectField
              id={SUBJECT_ID}
              label={t("subject")}
              value={subject}
              placeholder={t("chooseSubject")}
              error={fieldError(SUBJECT_ID)}
              onChange={(event) => {
                const next = event.target.value;
                // FR-DDA-127: typed marks are saved under the subject on the screen, so changing
                // it with marks typed asks first; "Cancel" keeps the subject they were typed for.
                if (subject && next !== subject && dirty) {
                  if (!window.confirm(t("moveTyped", { from: subject, to: next }))) return;
                }
                setSubject(next);
                edited();
                setPasteNote(null);
                const column = columns.find((c) => c.subject === next);
                if (column?.max_marks != null) setMax(String(Number(column.max_marks)));
              }}
              options={columns.map((column) => ({
                value: column.subject,
                label: column.code ? `${column.subject} (${column.code})` : column.subject,
              }))}
            />
          ) : (
            <TextField
              id={SUBJECT_ID}
              label={t("subject")}
              value={subject}
              maxLength={60}
              error={fieldError(SUBJECT_ID)}
              onChange={(event) => {
                setSubject(event.target.value);
                edited();
                setPasteNote(null);
              }}
            />
          )}
          <NumberField
            id={MAX_ID}
            label={t("max")}
            min={1}
            max={1000}
            decimals={2}
            value={max}
            error={fieldError(MAX_ID)}
            onValueChange={(value) => {
              setMax(value);
              edited();
            }}
          />
        </div>
        {narrow ? null : advanceToggle}
        {narrow ? (
          one ? (
            <div className="space-y-3 rounded-xl border border-border p-3">
              <div className="flex items-center justify-between gap-3 text-sm text-ink-muted">
                <p className="num" aria-live="polite">
                  {t("position", { current: current + 1, total: students.length })}
                </p>
                {savedMark(one) ? (
                  <p className="num">{t("savedNow", { mark: savedMark(one) ?? "" })}</p>
                ) : null}
              </div>
              <div className="flex items-baseline gap-3">
                <span className="num font-mono text-sm text-ink-muted">
                  {one.student.roll_no ?? "—"}
                </span>
                <span className="text-lg font-semibold break-words text-ink">
                  {one.student.full_name ?? t("unnamed")}
                </span>
              </div>
              {markInput(current, "w-full min-w-0")}
              <div className="grid grid-cols-2 gap-2">
                <Button
                  variant="secondary"
                  aria-label={t("previous")}
                  disabled={current === 0}
                  onClick={() => step(current - 1)}
                >
                  <Icon name="chevronLeft" className="size-4" />
                  {t("previousShort")}
                </Button>
                <Button
                  variant="secondary"
                  aria-label={t("next")}
                  disabled={current >= students.length - 1}
                  onClick={() => step(current + 1)}
                >
                  {t("nextShort")}
                  <Icon name="chevronRight" className="size-4" />
                </Button>
              </div>
              {/* Straight to one student, with what is typed: a paper out of order, a check. */}
              <SelectField
                label={t("goTo")}
                value={String(current)}
                onChange={(event) => setIndex(Number(event.target.value))}
                options={students.map((row, position) => {
                  const typed = (values[row.student.student_id] ?? "").trim();
                  const label = `${row.student.roll_no ?? "—"}. ${row.student.full_name ?? t("unnamed")}`;
                  return { value: String(position), label: typed ? `${label}: ${typed}` : label };
                })}
              />
            </div>
          ) : null
        ) : (
          // Not the width of the screen: the eye goes from the name to its box 50 times.
          <TableScroll label={t("title")} className="max-w-2xl">
            <Table density="compact">
              <THead>
                <Tr>
                  <Th>{t("roll")}</Th>
                  <Th>{t("student")}</Th>
                  {anySaved ? <Th numeric>{t("savedColumn")}</Th> : null}
                  <Th numeric>{t("marks")}</Th>
                </Tr>
              </THead>
              <TBody>
                {students.map((row, position) => (
                  <Tr key={row.student.student_id}>
                    <Td>
                      <span className="num font-mono">{row.student.roll_no ?? "—"}</span>
                    </Td>
                    <Td>{row.student.full_name ?? t("unnamed")}</Td>
                    {anySaved ? (
                      <Td numeric>
                        <span className="num text-ink-muted">{savedMark(row) ?? "—"}</span>
                      </Td>
                    ) : null}
                    <Td className="text-end">{markInput(position)}</Td>
                  </Tr>
                ))}
              </TBody>
            </Table>
          </TableScroll>
        )}
        {narrow ? advanceToggle : null}
        {pasteNote ? (
          <Alert tone={pasteNote.tone} live>
            {pasteNote.text}
          </Alert>
        ) : null}
        <p className="text-sm text-ink-muted">
          {t("description")} {t("hint")} {narrow ? null : t("keyboardHint")}
        </p>
        {saved !== null ? (
          <Alert tone="success" live>
            {t("saved", { count: saved })}
          </Alert>
        ) : null}
        {conflict ? (
          <Alert tone="warning" live>
            {t("changedBySomeone")}
          </Alert>
        ) : null}
        {lockedNow ? (
          <Alert tone="warning" live>
            {t("lockedWhileTyping")}
          </Alert>
        ) : null}
        {unreached ? (
          <SaveFailedAlert
            pending={pending}
            kept={draft.kept}
            onRetry={() => void send(unreached)}
          />
        ) : null}
        <ApiErrorAlert error={error} fieldTexts={false} />
        <ProblemList error={error} />
        <SaveBar
          dirty={dirty}
          summary={
            <span className="num font-semibold text-ink">
              {t("typedCount", { typed: typedCount, total: students.length })}
            </span>
          }
        >
          {dirty ? (
            <Button
              variant="secondary"
              disabled={pending}
              onClick={() => {
                setValues({});
                setBad(new Set());
                edited();
              }}
            >
              {t("discard")}
            </Button>
          ) : null}
          <Button type="submit" disabled={pending} aria-disabled={pending || undefined}>
            {t("save")}
          </Button>
        </SaveBar>
      </form>
    </Card>
  );
}

/**
 * The subject teacher's allocated sections of the current year (FR-MRK-034); one is chosen by
 * itself, several are left to pick (FR-UX-SEL-001).
 */
function AllocatedSectionPicker({
  value,
  onChange,
  label,
  mine,
}: {
  value: string;
  onChange: (id: string) => void;
  label: string;
  mine: ReturnType<typeof useMyAllocations>;
}) {
  const t = useTranslations("insights");
  const sections = new Map<string, string>();
  if (mine.status === "ready") {
    for (const a of mine.data.allocations) sections.set(a.section.id, a.section.label);
  }
  useSoleOption([...sections.keys()], mine.status === "ready", value, onChange);
  return (
    <SelectField
      label={label}
      value={value}
      disabled={mine.status !== "ready"}
      placeholder={t("chooseSection")}
      onChange={(event) => onChange(event.target.value)}
      options={[...sections].map(([id, sectionLabel]) => ({ value: id, label: sectionLabel }))}
    />
  );
}

/**
 * FR-PHN-007: marks typed and not saved wait on this device, but were offered only after the same
 * section and exam were picked again; after a lost tab or a new sign-in nothing said so. Lists
 * them with a button that opens the grid, where Restore or Discard is asked as before.
 */
function PendingMarks({
  owner,
  current,
  year,
  exams,
  onOpen,
}: {
  owner: DraftOwner;
  /** `section.exam` of the grid open now (left out of the list). */
  current: string;
  /** The year chosen on the page: sections and exams are that year's ("" is the current one). */
  year: string;
  exams: readonly { id: string; name: string }[];
  onOpen: (section: string, exam: string) => void;
}) {
  const t = useTranslations("marks.pending");
  const { sections } = useSectionOptions(year);
  const { tenant, member } = owner;
  const drafts = useMemo(
    () => listEntryDrafts(MARKS_DRAFT_SCREEN, { tenant, member }),
    // Read from the device when another grid opens (`current` is the trigger, not an input).
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [tenant, member, current],
  );
  const others = drafts.flatMap(({ scope }) => {
    const [section, exam] = scope;
    const label = sections.find((s) => s.id === section)?.label;
    const name = exams.find((e) => e.id === exam)?.name;
    if (!section || !exam || !label || !name || `${section}.${exam}` === current) return [];
    return [{ section, exam, label, name }];
  });
  if (others.length === 0) return null;
  return (
    <Alert tone="warning" title={t("title")}>
      <p>{t("body")}</p>
      <ul className="mt-2 flex flex-wrap gap-2">
        {others.map((draft) => (
          <li key={`${draft.section}.${draft.exam}`}>
            <Button variant="secondary" size="sm" onClick={() => onOpen(draft.section, draft.exam)}>
              {t("open", { section: draft.label, exam: draft.name })}
            </Button>
          </li>
        ))}
      </ul>
    </Alert>
  );
}

/**
 * Marks (US-1703): choose a section and an exam, see the grid with each student's overall
 * percentage, enter a subject's marks or import the exam's sheet. Exams are added by the exam
 * coordinator or principal.
 */
export function MarksScreen() {
  const t = useTranslations("marks");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const meLoaded = me !== undefined;
  const allowed = can([
    PERM.marksRead,
    PERM.marksRecord,
    PERM.examManage,
    PERM.marksSubjectRead,
    PERM.marksSubjectRecord,
  ]);
  // FT-02 (ADR-0060): a subject teacher reaches only their allocated sections and subjects.
  const subjectOnly =
    !can([PERM.marksRead, PERM.marksRecord]) &&
    can([PERM.marksSubjectRead, PERM.marksSubjectRecord]);
  const canRead = can([PERM.marksRead, PERM.marksSubjectRead]);
  const canRecord = can([PERM.marksRecord, PERM.marksSubjectRecord]);
  const mine = useMyAllocations(subjectOnly);
  const [year, setYear] = useState("");
  const [section, setSection] = useState("");
  const [exam, setExam] = useState("");
  const exams = useExams(allowed, year);
  // The year's first exam is the only one for weeks: nothing to choose then (FR-UX-SEL-001).
  useSoleOption(
    exams.status === "ready" ? exams.data.map((e) => e.id) : [],
    exams.status === "ready",
    exam,
    setExam,
  );
  const grid = useMarks(section, exam, canRead);
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: KEYS.marks(section, exam) });
  // FR-MRK-009: a locked exam takes no sheet (the API answers 409 exam_locked anyway).
  const selectedLocked =
    exams.status === "ready" && examLock(exams.data.find((e) => e.id === exam)).locked;

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
      />
      {meLoaded && !allowed ? (
        <Alert tone="info" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      ) : (
        <>
          <Card padding="sm">
            <div className="grid items-end gap-3 sm:flex sm:flex-wrap sm:gap-4">
              {subjectOnly ? (
                <AllocatedSectionPicker
                  label={t("section")}
                  value={section}
                  onChange={setSection}
                  mine={mine}
                />
              ) : (
                <>
                  <YearPicker
                    value={year}
                    wholeSchool={can(PERM.examManage)}
                    onChange={(id) => {
                      setYear(id);
                      setSection("");
                      setExam("");
                    }}
                  />
                  <SectionPicker
                    yearId={year}
                    permission="marks.read"
                    label={t("section")}
                    value={section}
                    onChange={setSection}
                  />
                </>
              )}
              <SelectField
                label={t("exam")}

                value={exam}
                placeholder={t("chooseExam")}
                onChange={(event) => setExam(event.target.value)}
                options={
                  exams.status === "ready"
                    ? exams.data.map((e) => ({
                        value: e.id,
                        label: `${e.name} (${formatDate(e.held_on) ?? e.held_on})`,
                      }))
                    : []
                }
              />
            </div>
          </Card>
          {exams.status === "error" ? <LoadFailed /> : null}
          {me && canRecord && exams.status === "ready" ? (
            <PendingMarks
              owner={{ tenant: me.tenant_id, member: me.membership_id }}
              year={year}
              current={`${section}.${exam}`}
              exams={exams.data}
              onOpen={(nextSection, nextExam) => {
                setSection(nextSection);
                setExam(nextExam);
              }}
            />
          ) : null}
          {subjectOnly && mine.status === "ready" && mine.data.allocations.length === 0 ? (
            <Alert tone="info" title={t("subjectTeacher.noneTitle")}>
              {t("subjectTeacher.noneBody")}
            </Alert>
          ) : null}
          {!section || !exam ? (
            <EmptyState
              illustration="timetable-board"
              title={t("pickTitle")}
              body={t("pickBody")}
            />
          ) : canRead ? (
            <LoadGate data={grid}>
              {(value) => (
                <>
                  {examLock(value.exam).locked ? (
                    <Alert tone="warning" title={t("lock.bannerTitle")}>
                      {t("lock.bannerBody")}
                    </Alert>
                  ) : null}
                  {value.subject_scope === "allocated" ? (
                    <Alert tone="info">{t("subjectTeacher.scopeNote")}</Alert>
                  ) : null}
                  {/* FR-PHN-010, FR-UI-092: the boxes come first, on a phone and on a PC; the table
                      of 50 rows stood above them. The lock is the last step of an exam, so it is
                      first only when it is why nothing can be typed. */}
                  {(() => {
                    const entry =
                      canRecord && !examLock(value.exam).locked ? (
                        // XA-01: keyed by section and exam, so marks typed for one exam are never
                        // kept (and saved) when the teacher picks another whose grid is cached.
                        <SubjectEntry
                          key={`entry:${value.section.id}:${value.exam.id}`}
                          grid={value}
                          onSaved={refresh}
                        />
                      ) : null;
                    const table = (
                      <Card key="table" title={t("gridTitle", { exam: value.exam.name })}>
                        <MarksTable grid={value} />
                      </Card>
                    );
                    const history = (
                      <MarksHistoryCard
                        key="history"
                        section={value.section.id}
                        exam={value.exam.id}
                      />
                    );
                    // Keyed: "locked" and a typed unlock reason belong to one exam (XA-01).
                    const lock = <ExamLockPanel key={value.exam.id} exam={value.exam} />;
                    return examLock(value.exam).locked
                      ? [lock, table, history]
                      : [entry, table, history, lock];
                  })()}
                </>
              )}
            </LoadGate>
          ) : null}
          {can(PERM.marksRecord) && section && exam && !selectedLocked ? (
            <SheetImport<MarkIn, MarksSheet>
              // XA-01: a sheet read for one exam or section is never offered for another.
              key={`${section}:${exam}`}
              section={section}
              title={t("import.title")}
              description={t("import.description")}
              sample={
                <TableScroll label={t("import.sampleLabel")}>
                  <Table density="compact">
                    <THead>
                      <Tr>
                        <Th>{t("import.admissionNo")}</Th>
                        <Th>{t("import.subjectA")}</Th>
                        <Th>{t("import.subjectB")}</Th>
                      </Tr>
                    </THead>
                    <TBody>
                      <Tr>
                        <Td>{t("import.maxRow")}</Td>
                        <Td>100</Td>
                        <Td>50</Td>
                      </Tr>
                      <Tr>
                        <Td>SYN-101</Td>
                        <Td>72</Td>
                        <Td>AB</Td>
                      </Tr>
                    </TBody>
                  </Table>
                </TableScroll>
              }
              preview={(documentId) =>
                unwrap(
                  api.POST("/api/v1/sections/{section_id}/exams/{exam_id}/marks/sheet", {
                    params: { path: { section_id: section, exam_id: exam } },
                    body: { document_id: documentId },
                  }),
                )
              }
              commit={(entries) =>
                unwrap(
                  api.POST("/api/v1/sections/{section_id}/exams/{exam_id}/marks", {
                    params: { path: { section_id: section, exam_id: exam } },
                    body: { entries, source: "import" },
                  }),
                )
              }
              summary={(sheet) =>
                t("import.summary", {
                  entries: sheet.entries.length,
                  students: sheet.students,
                  subjects: sheet.subjects.length,
                })
              }
              onSaved={refresh}
            />
          ) : null}
          {can(PERM.examManage) ? <NewExamCard onCreated={setExam} /> : null}
        </>
      )}
    </div>
  );
}
