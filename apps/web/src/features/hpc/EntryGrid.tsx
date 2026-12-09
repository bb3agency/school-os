"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { isUnreachedSave, OfflineNotice, SaveFailedAlert } from "@/features/sheets/EntryRecovery";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { newIdempotencyKey, useBffClient } from "@/lib/bff/query";
import { cn } from "@/lib/cn";
import { NARROW_QUERY, useMediaQuery } from "@/lib/use-media-query";
import {
  cellKey,
  changedEntries,
  HPC_KEYS,
  levelFromKey,
  moveCell,
  saveEntries,
  storedCells,
  type CellValue,
  type Grid,
  type PartKey,
  type StoredCell,
} from "./data";

/** Wait this long after the last keystroke before saving (slow connections: one call per pause). */
const AUTOSAVE_MS = 1200;

type SaveState = "idle" | "saving" | "saved" | "failed";

/**
 * The fast descriptor entry grid (FR-HPC-011..FR-HPC-013): one section x one domain, students
 * as rows and the domain's items as columns. Keyboard first: arrow keys (and Enter) move
 * between cells, the number keys choose a level, Delete or Backspace clears it; text items are
 * short text boxes (up and down arrows move). Changes autosave after a short pause, one call
 * for every changed cell with the version read (412 when someone else changed one meanwhile);
 * a failed save keeps every typed value and offers "Try again". Clicking a level cell steps to
 * the next level (then empty), for mouse users.
 *
 * Save retries (ADR-0078, FR-HPC-045, FR-HPC-046): every save carries an Idempotency-Key, one
 * per version of what was typed. A save that did not reach the school keeps the edits on this
 * screen and offers Retry, which sends the same cells with the same key, so a save whose answer
 * was lost is replayed by the school instead of refused as changed. Any edit makes a new key.
 * Nothing is kept on the device: HPC text may describe the child.
 */
export function EntryGrid({
  grid,
  canWrite,
  onStuckChange,
}: {
  grid: Grid;
  canWrite: boolean;
  /** True while something keyed here cannot be saved by itself (see `stuck` below). */
  onStuckChange?: (stuck: boolean) => void;
}) {
  const t = useTranslations("hpc.grid");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const [stored, setStored] = useState<Map<string, StoredCell>>(() => storedCells(grid));
  const [drafts, setDrafts] = useState<Record<string, CellValue>>({});
  const [state, setState] = useState<SaveState>("idle");
  const [error, setError] = useState<unknown>(undefined);
  const [unreached, setUnreached] = useState(false);
  /** Something was keyed after the running save was sent (only the next save has it). */
  const [editedWhileSaving, setEditedWhileSaving] = useState(false);
  // The key of the typed content as it is now; null after an edit or a successful save.
  const idempotencyKey = useRef<string | null>(null);
  // A phone shows one item at a time for the whole class (FR-UI-096).
  const narrow = useMediaQuery(NARROW_QUERY);
  const [column, setColumn] = useState(0);
  const refs = useRef<Map<string, HTMLElement>>(new Map());
  const saving = useRef(false);
  const editable = canWrite && !grid.frozen;
  const levels = grid.levels.length;
  const labels = new Map(grid.levels.map((l) => [l.value, l.label]));
  const pending = changedEntries(grid, stored, drafts);
  // ADR-0078: leaving with cells not saved yet asks first (kept in memory only: HPC text cells
  // may describe the child, so nothing of this grid is written to the device).
  const tr = useTranslations("entryRecovery");
  useUnsavedChangesWarning(editable && pending.length > 0, tr("leaveWarning"));
  // Another domain, term or section in this screen: a waiting autosave is sent at once (below);
  // what cannot be sent then (a refused or lost save, typing during a save) is asked about.
  const stuck =
    editable &&
    pending.length > 0 &&
    (state === "failed" || (state === "saving" && editedWhileSaving));
  useEffect(() => {
    onStuckChange?.(stuck);
  }, [onStuckChange, stuck]);
  useEffect(() => () => onStuckChange?.(false), [onStuckChange]);

  const save = useCallback(async () => {
    if (saving.current) return;
    const entries = changedEntries(grid, stored, drafts);
    if (entries.length === 0) return;
    saving.current = true;
    setState("saving");
    setEditedWhileSaving(false);
    setError(undefined);
    setUnreached(false);
    idempotencyKey.current ??= newIdempotencyKey();
    const key = idempotencyKey.current;
    try {
      const out = await saveEntries(
        api,
        grid.section.id,
        grid.term,
        grid.part as PartKey,
        grid.domain,
        entries,
        key,
      );
      if (idempotencyKey.current === key) idempotencyKey.current = null;
      const sent = new Map(entries.map((e) => [cellKey(e.student_id, e.item_key), e]));
      setStored((before) => {
        const next = new Map(before);
        for (const cell of out.cells) {
          const key = cellKey(cell.student_id, cell.item_key);
          const entry = sent.get(key);
          if (cell.version === 0 || !entry) next.delete(key);
          else next.set(key, { value: entry.level ?? entry.text ?? null, version: cell.version });
        }
        return next;
      });
      setState("saved");
      // The cached grid (versions) and the filled counts (domain picker, Cards tab) changed:
      // read them again now, so coming back to this domain within the cache's fresh window
      // shows what was saved and the next save sends the current versions (no 412).
      void queryClient.invalidateQueries({
        queryKey: HPC_KEYS.grid(grid.section.id, grid.term, grid.part, grid.domain),
      });
      void queryClient.invalidateQueries({
        queryKey: HPC_KEYS.progress(grid.section.id, grid.term),
      });
      // Cards that wait for approval are older than this entry now (FR-QA5-059).
      void queryClient.invalidateQueries({ queryKey: HPC_KEYS.batches });
    } catch (failure) {
      // FR-HPC-045: the school was not reached; the edits stay and Retry keeps the key.
      if (isUnreachedSave(failure)) setUnreached(true);
      else setError(failure);
      setState("failed");
    } finally {
      saving.current = false;
    }
  }, [api, drafts, grid, queryClient, stored]);

  useEffect(() => {
    if (!editable || pending.length === 0 || state === "failed" || state === "saving") return;
    const timer = window.setTimeout(() => void save(), AUTOSAVE_MS);
    return () => window.clearTimeout(timer);
  }, [editable, pending.length, save, state]);
  // The grid goes away before the autosave's pause is over (the teacher picked the next
  // domain): send the waiting cells now, they must not be dropped.
  const flush = useRef<(() => void) | null>(null);
  useEffect(() => {
    flush.current =
      editable && pending.length > 0 && state !== "failed" && state !== "saving"
        ? () => void save()
        : null;
  });
  useEffect(() => () => flush.current?.(), []);

  if (grid.students.length === 0) {
    return <EmptyState icon="users" title={t("emptyTitle")} body={t("emptyBody")} />;
  }

  function valueOf(studentId: string, itemKey: string): CellValue {
    const key = cellKey(studentId, itemKey);
    return key in drafts ? (drafts[key] ?? null) : (stored.get(key)?.value ?? null);
  }

  function setValue(studentId: string, itemKey: string, value: CellValue) {
    if (state === "saved" || state === "failed") setState("idle");
    // FR-HPC-046: an edit is a new version of the typed content, so it gets a new key.
    idempotencyKey.current = null;
    if (saving.current) setEditedWhileSaving(true);
    setUnreached(false);
    setDrafts((d) => ({ ...d, [cellKey(studentId, itemKey)]: value }));
  }

  function focus(row: number, col: number) {
    const student = grid.students[row]?.student.student_id;
    const item = grid.items[col]?.key;
    if (student && item) refs.current.get(cellKey(student, item))?.focus();
  }

  function onLevelKey(event: KeyboardEvent<HTMLButtonElement>, row: number, col: number) {
    const student = grid.students[row]?.student.student_id ?? "";
    const item = grid.items[col]?.key ?? "";
    const level = levelFromKey(event.key, levels);
    if (level !== null && editable) {
      event.preventDefault();
      setValue(student, item, level);
      focus(Math.min(grid.students.length - 1, row + 1), col);
      return;
    }
    if ((event.key === "Delete" || event.key === "Backspace" || event.key === "0") && editable) {
      event.preventDefault();
      setValue(student, item, null);
      return;
    }
    const next = moveCell(row, col, event.key, grid.students.length, grid.items.length);
    if (next) {
      event.preventDefault();
      focus(next[0], next[1]);
    }
  }

  function onTextKey(event: KeyboardEvent<HTMLInputElement>, row: number, col: number) {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown" && event.key !== "Enter") return;
    const next = moveCell(row, col, event.key, grid.students.length, grid.items.length);
    if (next) {
      event.preventDefault();
      focus(next[0], next[1]);
    }
  }

  return (
    <div className="space-y-4">
      {editable ? <OfflineNotice /> : null}
      {grid.frozen ? (
        <Alert tone="info" title={t("frozenTitle")}>
          {t("frozenBody")}
        </Alert>
      ) : editable ? (
        <p className="text-sm text-ink-muted" id="hpc-grid-keys">
          {narrow ? t("taps") : t("keys", { max: levels })}
        </p>
      ) : null}
      {levels > 0 ? (
        <p className="text-sm text-ink-muted">
          {grid.levels.map((l) => `${l.value} = ${l.label}`).join(" · ")}
        </p>
      ) : null}
      {narrow ? (
        <ItemList
          grid={grid}
          column={column}
          onColumn={setColumn}
          editable={editable}
          valueOf={valueOf}
          setValue={setValue}
        />
      ) : (
        <TableScroll label={t("tableLabel", { domain: grid.domain_title })}>
          <Table aria-describedby={editable ? "hpc-grid-keys" : undefined}>
            <THead>
              <Tr>
                <Th>{t("roll")}</Th>
                <Th>{t("student")}</Th>
                {grid.items.map((item) => (
                  <Th key={item.key}>
                    <span className="block min-w-28 max-w-48 whitespace-normal">{item.label}</span>
                  </Th>
                ))}
              </Tr>
            </THead>
            <TBody>
              {grid.students.map((row, r) => {
                const id = row.student.student_id;
                const name = row.student.full_name ?? t("unnamed");
                return (
                  <Tr key={id}>
                    <Td>
                      <span className="num font-mono">{row.student.roll_no ?? "—"}</span>
                    </Td>
                    <Td>
                      <span className="block min-w-36">{name}</span>
                    </Td>
                    {grid.items.map((item, c) => {
                      const key = cellKey(id, item.key);
                      const value = valueOf(id, item.key);
                      const dirty =
                        key in drafts &&
                        pending.some((e) => cellKey(e.student_id, e.item_key) === key);
                      if (item.type === "text") {
                        return (
                          <Td key={item.key}>
                            <input
                              ref={(el) => {
                                if (el) refs.current.set(key, el);
                                else refs.current.delete(key);
                              }}
                              type="text"
                              className="h-9 w-56 rounded-md pointer-coarse:h-11 border border-line-strong bg-surface px-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:bg-canvas"
                              aria-label={t("cellLabel", { name, item: item.label })}
                              value={typeof value === "string" ? value : ""}
                              maxLength={item.max_length ?? 300}
                              disabled={!editable}
                              onChange={(event) => setValue(id, item.key, event.target.value)}
                              onKeyDown={(event) => onTextKey(event, r, c)}
                            />
                          </Td>
                        );
                      }
                      const level = typeof value === "number" ? value : null;
                      const label =
                        level === null ? t("empty") : (labels.get(level) ?? String(level));
                      return (
                        <Td key={item.key}>
                          <button
                            ref={(el) => {
                              if (el) refs.current.set(key, el);
                              else refs.current.delete(key);
                            }}
                            type="button"
                            aria-disabled={!editable || undefined}
                            className={`flex h-9 min-w-28 pointer-coarse:h-11 items-center gap-2 rounded-md border px-2 text-left text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${
                              dirty ? "border-accent" : "border-line"
                            } ${level === null ? "text-ink-muted" : "text-ink"}`}
                            onClick={() => {
                              if (!editable) return;
                              setValue(
                                id,
                                item.key,
                                level === null ? 1 : level >= levels ? null : level + 1,
                              );
                            }}
                            onKeyDown={(event) => onLevelKey(event, r, c)}
                          >
                            <span className="sr-only">
                              {t("cellLabel", { name, item: item.label })}:{" "}
                            </span>
                            <span className="num font-mono" aria-hidden={level === null}>
                              {level ?? "·"}
                            </span>
                            <span>{label}</span>
                          </button>
                        </Td>
                      );
                    })}
                  </Tr>
                );
              })}
            </TBody>
          </Table>
        </TableScroll>
      )}
      {editable ? (
        <div className="flex flex-wrap items-center gap-3" aria-live="polite">
          <span className="text-sm text-ink-muted" role="status">
            {state === "saving"
              ? t("saving")
              : state === "failed"
                ? t("notSaved", { count: pending.length })
                : pending.length > 0
                  ? t("unsaved", { count: pending.length })
                  : state === "saved"
                    ? t("saved")
                    : t("upToDate")}
          </span>
          {(state === "failed" && !unreached) || (state !== "failed" && pending.length > 0) ? (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => void save()}
              disabled={state === "saving" || pending.length === 0}
            >
              {state === "failed" ? t("retry") : t("saveNow")}
            </Button>
          ) : null}
        </div>
      ) : null}
      {editable && unreached && state === "failed" ? (
        <SaveFailedAlert pending={false} kept={false} onRetry={() => void save()} />
      ) : null}
      <ApiErrorAlert error={error} namespace="hpc" />
    </div>
  );
}

/**
 * The grid on a phone (FR-UI-096): one item for the whole class, each child on a line with the
 * levels as buttons, so a level is one tap. The table needed a sideways scroll to every column,
 * lost the child's name on the way, and took up to four taps for the last level. Values,
 * autosave and keys are the grid's own.
 */
function ItemList({
  grid,
  column,
  onColumn,
  editable,
  valueOf,
  setValue,
}: {
  grid: Grid;
  column: number;
  onColumn: (column: number) => void;
  editable: boolean;
  valueOf: (studentId: string, itemKey: string) => CellValue;
  setValue: (studentId: string, itemKey: string, value: CellValue) => void;
}) {
  const t = useTranslations("hpc.grid");
  const item = grid.items[column] ?? grid.items[0];
  if (!item) return null;
  const filled = (key: string) =>
    grid.students.filter((row) => {
      const value = valueOf(row.student.student_id, key);
      return value !== null && value !== "";
    }).length;
  const next = grid.items[column + 1];
  return (
    <div className="space-y-3">
      <SelectField
        label={t("item")}
        value={String(column)}
        onChange={(event) => onColumn(Number(event.target.value))}
        options={grid.items.map((one, i) => ({
          value: String(i),
          label: t("itemOption", {
            item: one.label,
            filled: filled(one.key),
            total: grid.students.length,
          }),
        }))}
      />
      {/* The select cuts a long sentence; here it is in full. */}
      <p className="text-sm font-semibold text-ink">{item.label}</p>
      <ul
        aria-label={t("tableLabel", { domain: grid.domain_title })}
        className="-mx-4 divide-y divide-border border-y border-border"
      >
        {grid.students.map((row) => {
          const id = row.student.student_id;
          const name = row.student.full_name ?? t("unnamed");
          const value = valueOf(id, item.key);
          const who = (
            <span className="flex min-w-0 items-baseline gap-2">
              <span className="num w-6 shrink-0 text-end font-mono text-sm text-ink-muted">
                {row.student.roll_no ?? "—"}
              </span>
              <span className="min-w-0 text-sm font-semibold break-words text-ink">{name}</span>
            </span>
          );
          if (item.type === "text") {
            return (
              <li key={id} className="space-y-1.5 px-4 py-2.5">
                {who}
                <input
                  type="text"
                  className="min-h-11 w-full rounded-md border border-border-control bg-surface px-3 text-base text-ink disabled:bg-canvas"
                  aria-label={t("cellLabel", { name, item: item.label })}
                  value={typeof value === "string" ? value : ""}
                  maxLength={item.max_length ?? 300}
                  disabled={!editable}
                  enterKeyHint="next"
                  onChange={(event) => setValue(id, item.key, event.target.value)}
                />
              </li>
            );
          }
          return (
            <li key={id} className="flex items-center justify-between gap-2 px-4 py-1">
              {who}
              <div
                role="group"
                aria-label={t("cellLabel", { name, item: item.label })}
                className="flex shrink-0"
              >
                {grid.levels.map((level) => (
                  <button
                    key={level.value}
                    type="button"
                    aria-pressed={value === level.value}
                    // FR-QA5-197: the name holds the number drawn on the button (WCAG 2.5.3), so
                    // "press 3" by voice works, and says what the level is.
                    aria-label={`${level.value} ${level.label}`}
                    disabled={!editable}
                    // Pressed again it is empty, as one step too far was in the table.
                    onClick={() =>
                      setValue(id, item.key, value === level.value ? null : level.value)
                    }
                    className={cn(
                      "num size-11 rounded-lg border border-transparent text-base font-semibold text-ink-subtle",
                      "aria-pressed:border-accent aria-pressed:bg-accent aria-pressed:text-white",
                      "disabled:opacity-60",
                    )}
                  >
                    {level.value}
                  </button>
                ))}
              </div>
            </li>
          );
        })}
      </ul>
      {next ? (
        <Button
          variant="secondary"
          className="w-full"
          onClick={() => {
            onColumn(column + 1);
            window.scrollTo({ top: 0 });
          }}
        >
          {t("nextItem")}
        </Button>
      ) : null}
    </div>
  );
}
