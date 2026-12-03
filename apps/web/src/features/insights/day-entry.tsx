"use client";

import { useTranslations } from "next-intl";
import { useId, useState, type KeyboardEvent } from "react";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Input";
import { cn } from "@/lib/cn";
import { ATTENDANCE_STATUSES, REGISTER_CODE, type AttendanceDay } from "./data";

type Status = (typeof ATTENDANCE_STATUSES)[number];
type Row = AttendanceDay["students"][number];

/** The chosen mark: shape (solid or outlined) and letter or word differ, never only the colour. */
const CHOSEN: Record<Status, string> = {
  present: "has-checked:border-border-control has-checked:bg-surface has-checked:text-ink",
  absent: "has-checked:border-danger has-checked:bg-danger has-checked:text-white",
  late: "has-checked:border-warning-border has-checked:bg-warning-soft has-checked:text-warning-ink",
  half_day: "has-checked:border-warning-border has-checked:bg-surface has-checked:text-warning-ink",
  leave: "has-checked:border-info-border has-checked:bg-info-soft has-checked:text-info-ink",
};

/**
 * One student's mark as five native radios on the student's own line (FR-UI-090, FR-FIT-080). On
 * a phone they carry the paper register's letters (P, A, L, HD, LV; the full word is the radio's
 * name and the key stands above the list), so a class of 50 is half as long to scroll and every
 * mark is still one tap of 44px. From 640px they carry the words.
 */
export function StatusPicker({
  legend,
  name,
  value,
  disabled,
  dense = false,
  onChange,
}: {
  legend: string;
  name: string;
  value: Status;
  disabled: boolean;
  /** Two columns on one office screen: smaller words, so the names keep their room. */
  dense?: boolean;
  onChange: (value: Status) => void;
}) {
  const t = useTranslations("attendance.status");
  return (
    <fieldset className="shrink-0">
      <legend className="sr-only">{legend}</legend>
      <div className="flex sm:gap-0.5">
        {ATTENDANCE_STATUSES.map((status) => (
          <label
            key={status}
            title={t(status)}
            className={cn(
              "relative inline-flex min-h-11 w-11 cursor-pointer items-center justify-center rounded-lg border border-transparent text-sm font-semibold text-ink-subtle select-none",
              "sm:min-h-8 sm:w-auto sm:px-2.5 sm:pointer-coarse:min-h-11",
              dense && "xl:max-2xl:px-1.5 xl:max-2xl:text-xs",
              "hover:bg-surface-muted hover:text-ink",
              CHOSEN[status],
              "has-focus-visible:outline-3 has-focus-visible:outline-offset-1 has-focus-visible:outline-focus",
              "has-disabled:cursor-not-allowed has-disabled:opacity-60",
            )}
          >
            <input
              type="radio"
              name={name}
              value={status}
              checked={value === status}
              disabled={disabled}
              aria-label={t(status)}
              onChange={() => onChange(status)}
              className="absolute inset-0 size-full cursor-pointer appearance-none rounded-lg outline-none disabled:cursor-not-allowed"
            />
            <span aria-hidden="true" className="sm:hidden">
              {REGISTER_CODE[status]}
            </span>
            <span aria-hidden="true" className="max-sm:hidden">
              {t(status)}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** "P Present  A Absent  L Late  HD Half day  LV Leave", over the list on phones where the letters stand. */
export function StatusKey() {
  const t = useTranslations("attendance.status");
  return (
    <p
      aria-hidden="true"
      className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink-muted sm:hidden"
    >
      {ATTENDANCE_STATUSES.map((status) => (
        <span key={status}>
          <b className="font-semibold text-ink">{REGISTER_CODE[status]}</b> {t(status)}
        </span>
      ))}
    </p>
  );
}

const rollKey = (value: string) =>
  value
    .trim()
    .replace(/^0+(?=\d)/, "")
    .toLowerCase();

/** What was typed as roll numbers → the students they name, and the ones nobody has. */
export function readRolls(text: string, rows: readonly Row[]) {
  const byRoll = new Map<string, Row[]>();
  for (const row of rows) {
    if (!row.student.roll_no) continue;
    const key = rollKey(row.student.roll_no);
    byRoll.set(key, [...(byRoll.get(key) ?? []), row]);
  }
  const found = new Set<string>();
  const unknown: string[] = [];
  const shared: string[] = [];
  for (const part of text.split(/[\s,;.]+/).filter(Boolean)) {
    const rowsOf = byRoll.get(rollKey(part)) ?? [];
    const only = rowsOf[0];
    if (!only) unknown.push(part);
    else if (rowsOf.length > 1) shared.push(part);
    else found.add(only.student.student_id);
  }
  return { found, unknown, shared };
}

/**
 * The absentees by roll number (FR-UI-091): the list a teacher or the office already has on
 * paper, typed as "3 7 22" and Enter, instead of looking for each name. Marks them absent and
 * says who it marked; a number nobody has (or two students share) stays in the box with the
 * reason, and nothing else changes. Like every other mark it is saved only by Save.
 */
export function AbsentRolls({
  rows,
  disabled,
  onAbsent,
}: {
  rows: readonly Row[];
  disabled: boolean;
  onAbsent: (ids: readonly string[]) => void;
}) {
  const t = useTranslations("attendance.rolls");
  const id = useId();
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [said, setSaid] = useState("");

  function apply() {
    const { found, unknown, shared } = readRolls(text, rows);
    if (found.size + unknown.length + shared.length === 0) {
      setError(t("empty"));
      setSaid("");
      return;
    }
    const marked = rows.filter((row) => found.has(row.student.student_id));
    if (marked.length > 0) onAbsent(marked.map((row) => row.student.student_id));
    setSaid(
      marked.length > 0
        ? t("marked", {
            names: marked
              .map((row) => `${row.student.roll_no} ${row.student.full_name ?? t("unnamed")}`)
              .join(", "),
          })
        : "",
    );
    const left = [...unknown, ...shared];
    setText(left.join(" "));
    setError(
      [
        unknown.length > 0
          ? t("unknown", { rolls: unknown.join(", "), count: unknown.length })
          : "",
        shared.length > 0 ? t("shared", { rolls: shared.join(", "), count: shared.length }) : "",
      ]
        .filter(Boolean)
        .join(" ") || null,
    );
  }
  // Inside the day's form: Enter here marks, it does not save the day.
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    apply();
  };

  return (
    <div data-print="hide" className="min-w-0 space-y-1">
      <div role="presentation" className="flex items-start gap-2" onKeyDown={onKeyDown}>
        <div className="min-w-0 flex-1 sm:max-w-64">
          <TextField
            id={id}
            label={t("label")}
            // The phone's dialling keypad has the digits big and a space; letters are still taken.
            inputMode="tel"
            enterKeyHint="done"
            autoComplete="off"
            maxLength={200}
            placeholder={t("example")}
            value={text}
            disabled={disabled}
            error={error ?? undefined}
            onChange={(event) => {
              setText(event.target.value);
              setError(null);
            }}
          />
        </div>
        <Button variant="secondary" disabled={disabled} onClick={apply} className="mt-6 shrink-0">
          {t("mark")}
        </Button>
      </div>
      <p role="status" className="text-sm text-ink-muted empty:hidden">
        {said}
      </p>
    </div>
  );
}
