"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { MultiSelect } from "@/components/form/MultiSelect";
import { SignInSlips, type SlipPerson } from "@/components/session/SignInSlips";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button, ButtonLink, IconButton } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { JobProgress } from "@/components/ui/JobProgress";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { useSectionOptions } from "@/features/findings/data";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { containsAadhaarNumber } from "@/lib/aadhaar";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe, useStaffMeQuery } from "@/lib/bff/staff-me";
import { focusOnceDrawn } from "@/lib/forms";
import { translateOr } from "@/lib/i18n-dynamic";
import { USER_KEYS, useRoles, useSchoolName, useStaffWithoutSignIn } from "./data";
import { useRoleLabel } from "./parts";
import {
  BATCH_SIZE,
  batchesOf,
  LIST_MAX,
  newRow,
  problemOf,
  rowsFromText,
  type PersonRow,
} from "./people-list";
import { NAME_MAX, USER_PERM } from "./types";

type Copy = ReturnType<typeof useTranslations<"school.users.list">>;

/** One person of the list: who, what they do, and their classes when the role has some. */
function RowFields({
  row,
  number,
  error,
  roleOptions,
  sectionOptions,
  scoped,
  onChange,
  onRemove,
  t,
}: {
  row: PersonRow;
  number: number;
  error: string | undefined;
  roleOptions: readonly { value: string; label: string }[];
  sectionOptions: readonly { value: string; label: string }[];
  scoped: boolean;
  onChange: (change: Partial<PersonRow>) => void;
  onRemove: () => void;
  t: Copy;
}) {
  const who = row.name || t("rowNumber", { number });
  return (
    <li className="border-t border-border py-4 first:border-t-0 first:pt-0">
      <fieldset className="min-w-0">
        <legend className="sr-only">{who}</legend>
        <div className="grid items-start gap-3 sm:grid-cols-2 lg:grid-cols-[minmax(0,5fr)_minmax(0,4fr)_minmax(0,4fr)_auto]">
          <TextField
            label={t("name")}
            value={row.name}
            onChange={(event) => onChange({ name: event.currentTarget.value, refused: null })}
            maxLength={NAME_MAX}
            autoComplete="off"
            aria-invalid={Boolean(error) || undefined}
          />
          <SelectField
            label={t("role")}
            value={row.role}
            onChange={(event) => onChange({ role: event.currentTarget.value, refused: null })}
            placeholder={t("chooseRole")}
            options={roleOptions}
          />
          {scoped ? (
            <MultiSelect
              label={t("classes")}
              placeholder={t("noClasses")}
              options={sectionOptions}
              value={row.sections}
              onValueChange={(sections) => onChange({ sections, unknownClass: "" })}
              {...(row.unknownClass
                ? { error: t("unknownClass", { typed: row.unknownClass }) }
                : {})}
            />
          ) : (
            <p className="text-sm text-ink-muted lg:pt-8">{row.role ? t("wholeSchool") : null}</p>
          )}
          <div className="lg:pt-7">
            <IconButton label={t("remove", { name: who })} variant="ghost" onClick={onRemove}>
              <Icon name="close" className="size-4" />
            </IconButton>
          </div>
        </div>
        {error ? <p className="mt-2 text-sm font-semibold text-danger">{error}</p> : null}
      </fieldset>
    </li>
  );
}

/**
 * Add many people at once (FR-ACC-064, FR-ACC-065): paste a sheet, take the staff register, or type;
 * look the list over; add. Ten people go to the school at a time, so the page can say how far it is
 * and a lost connection stops between two groups. Everybody added is on one printable page of
 * cut-out slips; whoever was not stays on the list with the reason.
 */
export function AddPeopleScreen({ fromRegister = false }: { fromRegister?: boolean }) {
  const t = useTranslations("school.users.list");
  const tu = useTranslations("school.users");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const meQuery = useStaffMeQuery();
  const me = useStaffMe();
  const can = useStaffCan();
  const allowed = !me || me.permissions.includes(USER_PERM.manage);
  // Asked once it is known that the person may: the route refuses everybody else.
  const roles = useRoles(me !== undefined && allowed);
  const roleLabel = useRoleLabel(roles.data);
  const { sections, loading: loadingSections, failed: noClassList } = useSectionOptions();
  const register = useStaffWithoutSignIn(allowed && can(USER_PERM.staffManage));
  const schoolName = useSchoolName();

  const [rows, setRows] = useState<readonly PersonRow[]>([]);
  const [pasted, setPasted] = useState("");
  const [checked, setChecked] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [failure, setFailure] = useState<unknown>(undefined);
  const [added, setAdded] = useState<readonly SlipPerson[]>([]);
  const [kept, setKept] = useState(false);
  const problemsRef = useRef<HTMLDivElement>(null);

  const waiting = register.data ?? [];
  const taken = useRef(false);
  const takeRegister = () => {
    setRows((current) => {
      const there = new Set(current.map((row) => row.staffId));
      return [
        ...current,
        ...waiting
          .filter((person) => !there.has(person.id))
          .map((person) =>
            newRow({
              name: person.full_name,
              staffId: person.id,
              role: person.category === "teaching" ? "teacher" : "",
            }),
          ),
      ].slice(0, LIST_MAX);
    });
  };
  useEffect(() => {
    if (!fromRegister || taken.current || waiting.length === 0) return;
    taken.current = true;
    takeRegister();
  });

  useUnsavedChangesWarning(
    (added.length > 0 && !kept) || rows.length > 0 || progress !== null,
    t(added.length > 0 && !kept ? "leaveSlips" : "leaveList"),
  );

  const breadcrumb = [
    { label: tn("home"), href: "/" },
    { label: tu("title"), href: "/settings/users" },
    { label: t("title") },
  ];
  const page = (children: ReactNode) => (
    <div className="mx-auto max-w-5xl space-y-5">
      <div data-print="hide">
        <PageHeader title={t("title")} description={t("description")} breadcrumb={breadcrumb} />
      </div>
      {children}
    </div>
  );
  if (meQuery.isPending) return <LoadingState label={tc("loading")} />;
  if (!allowed) {
    return page(
      <Alert tone="warning" title={tu("noAccessTitle")}>
        {tu("noAccessBody")}
      </Alert>,
    );
  }
  if ((roles.isPending && roles.fetchStatus !== "idle") || loadingSections) {
    return <LoadingState label={tc("loading")} />;
  }
  if (!roles.data) return page(<ApiErrorAlert error={roles.error} namespace="school.users" />);
  // FR-DDA-374: without the class list every pasted class would be called unknown.
  if (noClassList) return page(<Alert tone="warning">{tc("classesNotLoaded")}</Alert>);

  const all = roles.data;
  const scopedRoles = new Set(all.filter((role) => role.scoped).map((role) => role.key));
  const twoStep = new Set(all.filter((role) => role.needs_mfa).map((role) => role.key));
  const roleOptions = all
    .filter((role) => role.grantable)
    .map((role) => ({ value: role.key, label: roleLabel(role.key) }));
  const sectionOptions = sections.map((section) => ({ value: section.id, label: section.label }));

  const errorOf = (row: PersonRow): string | undefined => {
    if (row.refused) return translateOr(t, `refused.${row.refused}`, "refused.other");
    if (!checked) return undefined;
    if (containsAadhaarNumber(row.name)) return t("problem.aadhaar");
    const problem = problemOf(row, rows);
    return problem ? t(`problem.${problem}`) : undefined;
  };
  const unfinished = rows.filter(
    (row) => problemOf(row, rows) !== null || containsAadhaarNumber(row.name),
  );

  const change = (key: string, values: Partial<PersonRow>) =>
    setRows((current) => current.map((row) => (row.key === key ? { ...row, ...values } : row)));

  async function add() {
    setChecked(true);
    setFailure(undefined);
    if (unfinished.length > 0) {
      focusOnceDrawn(() => problemsRef.current);
      return;
    }
    const list = [...rows];
    setProgress({ done: 0, total: list.length });
    setKept(false);
    try {
      for (const [index, group] of batchesOf(list).entries()) {
        const { results } = await unwrap(
          api.POST("/api/v1/users/batch", {
            body: {
              people: group.map((row) => ({
                display_name: row.name.trim(),
                roles: [row.role],
                scopes: scopedRoles.has(row.role)
                  ? row.sections.map((ref) => ({ type: "section" as const, ref }))
                  : [],
                ...(row.staffId ? { staff_id: row.staffId } : {}),
              })),
            },
          }),
        );
        // By place: the answer has one entry per person, in the order sent.
        const slips = results.flatMap((result, at) => {
          const row = group[at];
          if (!row || !result.user || !result.credential) return [];
          return [
            {
              id: result.user.id,
              name: result.user.display_name,
              credential: result.credential,
              twoStep: twoStep.has(row.role),
            },
          ];
        });
        setAdded((current) => [...current, ...slips]);
        const codes = new Map(group.map((row, at) => [row.key, results[at]]));
        setRows((current) =>
          current.flatMap((row) => {
            const result = codes.get(row.key);
            if (!result) return [row];
            return result.user ? [] : [{ ...row, refused: result.code ?? "other" }];
          }),
        );
        const done = Math.min((index + 1) * BATCH_SIZE, list.length);
        setProgress({ done, total: list.length });
      }
    } catch (error) {
      setFailure(error);
    } finally {
      setProgress(null);
      void queryClient.invalidateQueries({ queryKey: USER_KEYS.all });
      void queryClient.invalidateQueries({ queryKey: USER_KEYS.staffWaiting });
    }
  }

  return page(
    <>
      {progress ? (
        <JobProgress
          state="running"
          title={t("adding")}
          done={progress.done}
          total={progress.total}
        >
          {t("addingBody")}
        </JobProgress>
      ) : null}

      {added.length > 0 && !progress ? (
        <Alert tone="success" live focusOnMount title={t("addedTitle", { count: added.length })}>
          {t("addedBody")}
        </Alert>
      ) : null}
      {added.length > 0 ? (
        <SignInSlips people={added} schoolName={schoolName} onPrinted={() => setKept(true)} />
      ) : null}

      <div data-print="hide" className="space-y-5" inert={progress !== null}>
        <ApiErrorAlert error={failure} namespace="school.users" />
        {failure ? (
          <Alert tone="warning" title={t("lostTitle")}>
            {t("lostBody")}
          </Alert>
        ) : null}

        {added.length > 0 && rows.length === 0 ? (
          <div className="flex flex-wrap gap-2">
            <ButtonLink href="/settings/users" variant="secondary">
              {t("toList")}
            </ButtonLink>
          </div>
        ) : null}

        <Card title={t("sourceTitle")} description={t("sourceBody")}>
          <div className="space-y-4">
            <TextAreaField
              label={t("paste")}
              hint={t("pasteHint")}
              value={pasted}
              onChange={(event) => setPasted(event.currentTarget.value)}
              rows={5}
              spellCheck={false}
              autoComplete="off"
              placeholder={t("pasteExample")}
            />
            <div className="flex flex-wrap gap-2">
              <Button
                variant="secondary"
                disabled={pasted.trim() === ""}
                onClick={() => {
                  const found = rowsFromText(pasted, all, sections);
                  setRows((current) => [...current, ...found].slice(0, LIST_MAX));
                  setPasted("");
                }}
              >
                {t("pasteButton")}
              </Button>
              {waiting.length > 0 ? (
                <Button variant="secondary" onClick={takeRegister}>
                  {t("registerButton", { count: waiting.length })}
                </Button>
              ) : null}
              <Button
                variant="ghost"
                onClick={() => setRows((current) => [...current, newRow()].slice(0, LIST_MAX))}
              >
                <Icon name="plus" className="size-4" />
                {t("oneMore")}
              </Button>
            </div>
          </div>
        </Card>

        {rows.length > 0 ? (
          <Card
            title={t("rowsTitle", { count: rows.length })}
            description={t("rowsBody")}
            actions={
              <Button variant="ghost" size="sm" onClick={() => setRows([])}>
                {t("clear")}
              </Button>
            }
          >
            {checked && unfinished.length > 0 ? (
              <div ref={problemsRef} tabIndex={-1} className="mb-4 focus:outline-none">
                <Alert tone="danger" title={t("problemsTitle", { count: unfinished.length })}>
                  {t("problemsBody")}
                </Alert>
              </div>
            ) : null}
            <ol>
              {rows.map((row, index) => (
                <RowFields
                  key={row.key}
                  row={row}
                  number={index + 1}
                  error={errorOf(row)}
                  roleOptions={roleOptions}
                  sectionOptions={sectionOptions}
                  scoped={scopedRoles.has(row.role)}
                  onChange={(values) => change(row.key, values)}
                  onRemove={() =>
                    setRows((current) => current.filter((item) => item.key !== row.key))
                  }
                  t={t}
                />
              ))}
            </ol>
            <div className="mt-4 flex flex-wrap items-center justify-end gap-3 border-t border-border pt-4">
              <p className="me-auto text-sm text-ink-muted">{t("submitNote")}</p>
              <Button onClick={() => void add()} disabled={progress !== null}>
                {t("submit", { count: rows.length })}
              </Button>
            </div>
          </Card>
        ) : null}
      </div>
    </>,
  );
}
