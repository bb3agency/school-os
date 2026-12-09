"use client";

import type { TenantProfile } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { useId, useRef, useState, type FormEvent } from "react";
import * as z from "@/lib/zod";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary } from "@/components/ui/ErrorSummary";
import { TextField } from "@/components/ui/Input";
import { SaveBar } from "@/components/ui/SaveBar";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { useRouter } from "@/i18n/navigation";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { formList, formValues } from "@/lib/forms";
import { useQueryClient } from "@tanstack/react-query";
import { STANDARD_CLASSES } from "@/features/academic-structure/data";
import { ifMatch, type SettingsPatch } from "./data";
import { useFormDirty } from "./useFormDirty";

/** FR-TEN-020 (ADR-0041): the boards SchoolOS has board profiles for. */
export const BOARDS = ["BSEAP", "CBSE", "CISCE"] as const;
export type Board = (typeof BOARDS)[number];
/** Classes registered with a board (CBSE IX/XI, X/XII LOC; CISCE IX-XII; SSC X). */
export const BOARD_CLASSES = ["IX", "X", "XI", "XII"] as const;
export const MODES = ["full", "alongside"] as const;
const SAME_AS_SCHOOL = "";

const boardsSchema = z.object({
  boards: z.array(z.enum(BOARDS)).max(3),
  operating_mode: z.enum(MODES),
  current_erp_name: z
    .string()
    .trim()
    .max(80, { error: "tooLong" })
    .regex(/^[^\u0000-\u001f\u007f<>]*$/, { error: "invalid" }),
});

function isBoard(value: string): value is Board {
  return (BOARDS as readonly string[]).includes(value);
}

/**
 * "Nursery to Class X" for each board, in school order. One entry per class filled eight lines.
 */
export function boardRanges(
  classBoards: Readonly<Record<string, string>>,
): Array<{ board: string; from: string; to: string }> {
  const out: Array<{ board: string; from: string; to: string }> = [];
  let last = -2;
  STANDARD_CLASSES.forEach((code, index) => {
    const board = classBoards[code];
    if (!board) return;
    const range = out.at(-1);
    if (range?.board === board && last === index - 1) range.to = code;
    else out.push({ board, from: code, to: code });
    last = index;
  });
  return out;
}

/** Only what changed ("send only the settings to change"). */
export function boardsPatch(
  tenant: TenantProfile,
  boards: readonly Board[],
  classBoards: Record<string, Board>,
  mode: (typeof MODES)[number],
  erpName: string,
): SettingsPatch {
  const patch: SettingsPatch = {};
  const current = tenant.boards;
  const sameBoards = current.length === boards.length && boards.every((b) => current.includes(b));
  if (!sameBoards) patch.boards = [...boards];
  const before = tenant.settings.class_boards ?? {};
  const sameClasses =
    Object.keys(before).length === Object.keys(classBoards).length &&
    Object.entries(classBoards).every(([code, board]) => before[code] === board);
  if (!sameClasses) patch.class_boards = classBoards;
  if ((tenant.settings.operating_mode ?? "full") !== mode) patch.operating_mode = mode;
  if ((tenant.settings.current_erp_name ?? "") !== erpName) patch.current_erp_name = erpName;
  return patch;
}

/**
 * Boards and operating mode (US-203, US-204; FR-TEN-020..022, ADR-0041). Holders of
 * `tenant.settings.manage` tick the school's boards, say which board Classes IX-XII follow
 * when there is more than one, and choose whether SchoolOS runs alongside the school's
 * current ERP (the Tally connector is then hidden). PATCH /tenant with If-Match; the API may
 * ask for a fresh MFA sign-in. Everyone else sees the choice read-only.
 */
export function BoardsCard({
  tenant,
  manage,
  tenantKey,
  saved = false,
  onSaved,
}: {
  tenant: TenantProfile;
  manage: boolean;
  tenantKey: readonly unknown[];
  /** This version of the school was just saved here: say so (the card remounts per version). */
  saved?: boolean;
  /** Called with the saved school's version before the school is loaded again. */
  onSaved?: (version: number) => void;
}) {
  const t = useTranslations("schoolSettings.boards");
  const [generation, setGeneration] = useState(0);
  const settings = tenant.settings;
  const classBoards = settings.class_boards ?? {};
  const boardName = (code: string) => (isBoard(code) ? t(`names.${code}`) : code);

  if (!manage) {
    return (
      <Card title={t("title")} description={t("description")}>
        <dl className="divide-y divide-border">
          <div className="grid gap-1 py-3 sm:grid-cols-[16rem_1fr] sm:gap-4">
            <dt className="text-sm text-ink-muted">{t("boardsField")}</dt>
            <dd>
              <Value>{tenant.boards.map(boardName).join(", ") || null}</Value>
            </dd>
          </div>
          {Object.keys(classBoards).length > 0 ? (
            <div className="grid gap-1 py-3 sm:grid-cols-[16rem_1fr] sm:gap-4">
              <dt className="text-sm text-ink-muted">{t("classBoardsField")}</dt>
              <dd>
                {boardRanges(classBoards).map(({ board, from, to }) => (
                  <p key={from}>
                    {from === to
                      ? t("classFollows", { code: from, board: boardName(board) })
                      : t("classesFollow", { from, to, board: boardName(board) })}
                  </p>
                ))}
              </dd>
            </div>
          ) : null}
          <div className="grid gap-1 py-3 sm:grid-cols-[16rem_1fr] sm:gap-4">
            <dt className="text-sm text-ink-muted">{t("modeField")}</dt>
            <dd>{t(`modes.${settings.operating_mode ?? "full"}.label`)}</dd>
          </div>
        </dl>
      </Card>
    );
  }

  // Discard: remount the form so it shows the loaded choice again.
  return (
    <BoardsForm
      key={generation}
      tenant={tenant}
      tenantKey={tenantKey}
      saved={saved && generation === 0}
      onSaved={onSaved}
      onDiscard={() => setGeneration((value) => value + 1)}
    />
  );
}

function BoardsForm({
  tenant,
  tenantKey,
  saved,
  onSaved,
  onDiscard,
}: {
  tenant: TenantProfile;
  tenantKey: readonly unknown[];
  saved: boolean;
  onSaved: ((version: number) => void) | undefined;
  onDiscard: () => void;
}) {
  const t = useTranslations("schoolSettings.boards");
  const ts = useTranslations("schoolSettings");
  const tc = useTranslations("common");
  const tv = useTranslations("validation");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const router = useRouter();
  const formId = useId();
  const erpId = `${formId}-erp`;
  const settings = tenant.settings;
  const known = tenant.boards.filter(isBoard);
  const [chosen, setChosen] = useState<Board[]>(known);
  const [mode, setMode] = useState<(typeof MODES)[number]>(settings.operating_mode ?? "full");
  const [pending, setPending] = useState(false);
  // Checked before the request starts: a second Enter or click in the same frame does not see
  // `pending` yet (XP-05).
  const inFlight = useRef(false);
  const [error, setError] = useState<unknown>(undefined);
  const [nameError, setNameError] = useState<string | undefined>(undefined);
  const [attempt, setAttempt] = useState(0);
  const [outcome, setOutcome] = useState<"saved" | "unchanged" | null>(saved ? "saved" : null);
  const classBoards = settings.class_boards ?? {};
  const { ref: formRef, dirty, onChange: onFormChange } = useFormDirty();

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    const form = event.currentTarget;
    const raw = formValues(form);
    const parsed = boardsSchema.safeParse({
      boards: formList(form, "boards"),
      operating_mode: raw.operating_mode,
      current_erp_name: raw.current_erp_name ?? "",
    });
    setOutcome(null);
    setError(undefined);
    if (!parsed.success) {
      setNameError(tv(parsed.error.issues[0]?.message === "tooLong" ? "tooLong" : "invalid"));
      setAttempt((value) => value + 1);
      return;
    }
    setNameError(undefined);
    const map: Record<string, Board> = {};
    if (parsed.data.boards.length > 1) {
      // The boards of the classes this form does not ask about stay as they are: the whole map is
      // sent, and saving the form used to drop Nursery to VIII (FR-QA5-081).
      const asked: readonly string[] = BOARD_CLASSES;
      for (const [code, board] of Object.entries(classBoards))
        if (!asked.includes(code) && isBoard(board) && parsed.data.boards.includes(board))
          map[code] = board;
      for (const code of BOARD_CLASSES) {
        const value = String(raw[`class-${code}`] ?? SAME_AS_SCHOOL);
        if (isBoard(value)) map[code] = value;
      }
    }
    const patch = boardsPatch(
      tenant,
      parsed.data.boards,
      map,
      parsed.data.operating_mode,
      parsed.data.current_erp_name,
    );
    if (Object.keys(patch).length === 0) {
      setOutcome("unchanged");
      return;
    }
    inFlight.current = true;
    setPending(true);
    unwrap(
      api.PATCH("/api/v1/tenant", {
        headers: { "If-Match": ifMatch(tenant.version) },
        body: patch,
      }),
    )
      .then(async (updated) => {
        setOutcome("saved");
        onSaved?.(updated.version);
        await queryClient.invalidateQueries({ queryKey: tenantKey });
        // The sidebar (CBSE disclosure, Tally, Class XI and XII) is worked out on the server.
        router.refresh();
      })
      .catch((failure: unknown) => setError(failure))
      .finally(() => {
        inFlight.current = false;
        setPending(false);
      });
  }

  const chip =
    "inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-md border border-border-soft bg-surface px-3 text-sm has-checked:border-primary has-checked:bg-primary-soft";

  return (
    <form
      ref={formRef}
      noValidate
      onSubmit={onSubmit}
      onChange={onFormChange}
      aria-labelledby={`${formId}-title`}
    >
      <Card title={<span id={`${formId}-title`}>{t("title")}</span>} description={t("description")}>
        <div className="space-y-6">
          {nameError ? (
            <ErrorSummary errors={[{ fieldId: erpId, message: nameError }]} attempt={attempt} />
          ) : null}
          <fieldset className="space-y-2" aria-describedby={`${formId}-boards-hint`}>
            <legend className="text-sm font-semibold text-ink">{t("boardsField")}</legend>
            <p id={`${formId}-boards-hint`} className="text-sm text-ink-muted">
              {t("boardsHint")}
            </p>
            <div className="flex flex-wrap gap-2">
              {BOARDS.map((code) => (
                <label key={code} className={chip}>
                  <input
                    type="checkbox"
                    name="boards"
                    value={code}
                    checked={chosen.includes(code)}
                    onChange={(event) => {
                      const on = event.currentTarget.checked;
                      setChosen((list) =>
                        on ? [...list, code] : list.filter((item) => item !== code),
                      );
                    }}
                    className="size-4 accent-primary"
                  />
                  <span>{t(`names.${code}`)}</span>
                </label>
              ))}
            </div>
          </fieldset>

          {chosen.length > 1 ? (
            <fieldset className="space-y-2">
              <legend className="text-sm font-semibold text-ink">{t("classBoardsField")}</legend>
              <p className="text-sm text-ink-muted">{t("classBoardsHint")}</p>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {BOARD_CLASSES.map((code) => (
                  <SelectField
                    key={code}
                    name={`class-${code}`}
                    label={t("classLabel", { code })}
                    defaultValue={
                      classBoards[code] && chosen.includes(classBoards[code] as Board)
                        ? classBoards[code]
                        : SAME_AS_SCHOOL
                    }
                    options={[
                      { value: SAME_AS_SCHOOL, label: t("notSet") },
                      ...chosen.map((board) => ({ value: board, label: t(`names.${board}`) })),
                    ]}
                  />
                ))}
              </div>
            </fieldset>
          ) : null}

          <fieldset className="space-y-2">
            <legend className="text-sm font-semibold text-ink">{t("modeField")}</legend>
            <div className="grid gap-2 md:grid-cols-2">
              {MODES.map((value) => (
                <div
                  key={value}
                  className="space-y-1 rounded-lg border border-border-soft bg-surface p-3 has-checked:border-primary has-checked:bg-primary-soft"
                >
                  <label className="flex cursor-pointer items-center gap-3 font-semibold text-ink">
                    <input
                      type="radio"
                      name="operating_mode"
                      value={value}
                      checked={mode === value}
                      onChange={() => setMode(value)}
                      aria-describedby={`${formId}-mode-${value}`}
                      className="size-4 accent-primary"
                    />
                    {t(`modes.${value}.label`)}
                  </label>
                  <p id={`${formId}-mode-${value}`} className="pl-7 text-sm text-ink-muted">
                    {t(`modes.${value}.hint`)}
                  </p>
                </div>
              ))}
            </div>
          </fieldset>

          {mode === "alongside" ? (
            <TextField
              id={erpId}
              name="current_erp_name"
              label={t("erpNameField")}
              hint={t("erpNameHint")}
              defaultValue={settings.current_erp_name ?? ""}
              maxLength={80}
              error={nameError}
              autoComplete="off"
              className="max-w-md"
            />
          ) : (
            <input type="hidden" name="current_erp_name" value={settings.current_erp_name ?? ""} />
          )}

          {/* No "schoolSettings" texts: their 412 names a button only the settings form has. */}
          <ApiErrorAlert error={error} />
          {outcome === "saved" ? (
            <Alert tone="success" live focusOnMount>
              {t("saved")}
            </Alert>
          ) : null}
          {outcome === "unchanged" ? (
            <Alert tone="info" live>
              {t("unchanged")}
            </Alert>
          ) : null}
        </div>
        <SaveBar dirty={dirty}>
          <Button variant="secondary" disabled={!dirty || pending} onClick={onDiscard}>
            {ts("discard")}
          </Button>
          <Button type="submit" disabled={pending}>
            {pending ? tc("working") : t("save")}
          </Button>
        </SaveBar>
      </Card>
    </form>
  );
}
