"use client";

import { useLocale, useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ChoiceCards } from "@/components/form/ChoiceCards";
import { SignInSlips } from "@/components/session/SignInSlips";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary, type SummaryError } from "@/components/ui/ErrorSummary";
import { Input, TextField } from "@/components/ui/Input";
import { Label } from "@/components/ui/Label";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { SelectField } from "@/components/ui/Select";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { useTeluguEnabled } from "@/i18n/LanguagesProvider";
import { containsAadhaarNumber } from "@/lib/aadhaar";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffMe, useStaffMeQuery } from "@/lib/bff/staff-me";
import { formList, useApiForm } from "@/lib/forms";
import { optionalEmail, text } from "@/lib/validation";
import * as z from "@/lib/zod";
import { USER_KEYS, useRoles, useSchoolName, useSignInName, useStaffPerson } from "./data";
import { RoleCheckboxes, ScopeEditor, scopeExtra, scopesBody, userFieldMap } from "./parts";
import { refineScopes, rolesField, scopeFields } from "./scope-schema";
import {
  EMAIL_MAX,
  NAME_MAX,
  NAME_PART_PATTERN,
  SIGN_IN_NAME_MAX,
  USER_LANGUAGES,
  USER_PERM,
  type AddedPerson,
} from "./types";

const DELIVERIES = ["one_time_password", "email_link"] as const;

/** Client checks mirroring `PersonIn` (apps/api/app/identity/schemas.py). */
export const personSchema = z
  .object({
    way: z.enum(["new", "existing"]),
    display_name: text(NAME_MAX),
    email: optionalEmail,
    /** The part before the school's ending, when the office typed its own. */
    name_part: z
      .string()
      .trim()
      .toLowerCase()
      .refine((value) => value === "" || NAME_PART_PATTERN.test(value), {
        error: "invalidSignInName",
      }),
    existing_sign_in_name: z.string().trim().toLowerCase().max(SIGN_IN_NAME_MAX, {
      error: "tooLong",
    }),
    delivery: z.enum(DELIVERIES),
    preferred_language: z.enum(USER_LANGUAGES, { error: "chooseOption" }),
    roles: rolesField,
    ...scopeFields,
  })
  .superRefine((data, context) => {
    refineScopes(data, context);
    // Invariant 4, as on the edit form: no full Aadhaar number in a name or email (XS-04).
    if (containsAadhaarNumber(data.display_name)) {
      context.addIssue({ code: "custom", path: ["display_name"], message: "noAadhaar" });
    }
    if (data.email !== null && containsAadhaarNumber(data.email)) {
      context.addIssue({ code: "custom", path: ["email"], message: "noAadhaar" });
    }
    if (data.way === "existing" && data.existing_sign_in_name === "") {
      context.addIssue({ code: "custom", path: ["existing_sign_in_name"], message: "required" });
    }
  });
type PersonInput = z.output<typeof personSchema>;

/** The request: a new sign-in, or the name of one the person already has. */
export function personBody(data: PersonInput, suffix: string, staffId: string | null) {
  const shared = {
    display_name: data.display_name,
    preferred_language: data.preferred_language,
    roles: [...new Set(data.roles)],
    scopes: scopesBody(data),
    ...(staffId ? { staff_id: staffId } : {}),
  };
  if (data.way === "existing") {
    return {
      ...shared,
      delivery: "one_time_password" as const, // not used: they keep their own password
      existing_sign_in_name: data.existing_sign_in_name,
    };
  }
  return {
    ...shared,
    email: data.email,
    // A link needs an address; the choice is only shown with one.
    delivery: data.email ? data.delivery : ("one_time_password" as const),
    ...(data.name_part && suffix ? { sign_in_name: `${data.name_part}${suffix}` } : {}),
  };
}

const IDS = {
  display_name: "person-name",
  email: "person-email",
  name_part: "person-sign-in-name",
  existing_sign_in_name: "person-existing",
  roles: "person-role",
  scope: "person-scope",
} as const;

/** The name they will sign in with: chosen by SchoolOS, changed only by those who want to. */
function SignInNameField({
  offered,
  suffix,
  error,
}: {
  offered: string | null;
  suffix: string;
  error: string | undefined;
}) {
  const t = useTranslations("school.users.add");
  const [own, setOwn] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const noteId = useId();
  useEffect(() => {
    if (own) inputRef.current?.focus();
  }, [own]);
  if (!own) {
    return (
      <div className="space-y-1 rounded-lg border border-border bg-surface-muted px-4 py-3">
        <input type="hidden" name="name_part" value="" />
        <p className="text-sm text-ink-muted">{t("signInAs")}</p>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p aria-live="polite" className="min-w-0 font-mono font-semibold break-all text-ink">
            {offered ?? <span className="font-sans font-normal">{t("signInAsEmpty")}</span>}
          </p>
          {offered ? (
            <Button variant="ghost" size="sm" onClick={() => setOwn(true)}>
              {t("changeName")}
            </Button>
          ) : null}
        </div>
      </div>
    );
  }
  return (
    <div className="space-y-1">
      <Label htmlFor={IDS.name_part}>{t("ownName")}</Label>
      <p id={noteId} className="text-sm text-ink-muted">
        {t("ownNameHint", { suffix })}
      </p>
      <div className="flex items-center gap-2">
        <Input
          ref={inputRef}
          id={IDS.name_part}
          name="name_part"
          defaultValue={offered?.endsWith(suffix) ? offered.slice(0, -suffix.length) : ""}
          aria-describedby={noteId}
          aria-invalid={Boolean(error) || undefined}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          maxLength={SIGN_IN_NAME_MAX - suffix.length}
          className="min-w-0 font-mono"
        />
        <span className="font-mono text-sm break-all text-ink-muted">{suffix}</span>
      </div>
      {error ? <p className="text-sm font-semibold text-danger">{error}</p> : null}
    </div>
  );
}

function Result({
  person,
  twoStep,
  onAgain,
}: {
  person: AddedPerson;
  twoStep: boolean;
  onAgain: () => void;
}) {
  const t = useTranslations("school.users.add");
  const schoolName = useSchoolName();
  const { credential, display_name: name } = person;
  const slip = credential?.one_time_password ? credential : null;
  const [kept, setKept] = useState(false);
  useUnsavedChangesWarning(slip !== null && !kept, t("leaveWarning"));
  return (
    <div className="space-y-5">
      <Alert tone="success" live focusOnMount title={t("doneTitle", { name })}>
        {credential === null
          ? t("doneExisting")
          : slip
            ? t("doneSlip")
            : t("doneLink", { email: person.email ?? "" })}
      </Alert>
      {slip ? (
        <SignInSlips
          people={[{ id: person.id, name, credential: slip, twoStep }]}
          schoolName={schoolName}
          onPrinted={() => setKept(true)}
        />
      ) : null}
      <div className="flex flex-wrap gap-2" data-print="hide">
        <Button variant="secondary" onClick={onAgain}>
          {t("another")}
        </Button>
        <ButtonLink href="/settings/users" variant="secondary">
          {t("toList")}
        </ButtonLink>
      </div>
    </div>
  );
}

/**
 * Add a person (US-102, FR-ACC-060..065; POST /users, `user.manage`, "confirm it's you"): their name
 * and what they do. SchoolOS makes the sign-in name and a one-time password, and the office prints
 * the slip. Nothing else is needed; an e-mail, another sign-in name and somebody who already works
 * in another school are there for those who have them.
 */
export function AddPersonScreen({ staffId = null }: { staffId?: string | null }) {
  const t = useTranslations("school.users.add");
  const tu = useTranslations("school.users");
  const tl = useTranslations("language");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const locale = useLocale();
  const api = useBffClient("staff");
  const meQuery = useStaffMeQuery();
  const me = useStaffMe();
  const allowed = !me || me.permissions.includes(USER_PERM.manage);
  // Asked once it is known that the person may: the route refuses everybody else.
  const roles = useRoles(me !== undefined && allowed);
  const telugu = useTeluguEnabled();
  const staff = useStaffPerson(staffId);
  const [attempt, setAttempt] = useState(0);
  const [round, setRound] = useState(0);
  const [dirty, setDirty] = useState(false);
  const [existing, setExisting] = useState(false);
  const [typed, setTyped] = useState("");
  const [email, setEmail] = useState("");
  const [picked, setPicked] = useState<readonly string[]>([]);
  const [added, setAdded] = useState<AddedPerson | null>(null);
  const name = typed || (round === 0 ? (staff.data?.full_name ?? "") : "");
  const suggestion = useSignInName(name, allowed && !existing && !added);
  const suffix = suggestion.data?.suffix ?? "";
  const scoped = (roles.data ?? []).some((role) => role.scoped && picked.includes(role.key));

  const form = useApiForm({
    onInvalid: () => setAttempt((value) => value + 1),
    schema: personSchema,
    extra: (element) => ({
      way: existing ? "existing" : "new",
      roles: formList(element, "roles"),
      ...scopeExtra(element),
      ...(scoped ? {} : { scope_mode: "none", class_refs: [], section_refs: [] }),
      ...(existing ? { name_part: "", email: "" } : { existing_sign_in_name: "" }),
      ...(element.elements.namedItem("delivery") ? {} : { delivery: "one_time_password" }),
      // ADR-0036: while Telugu is switched off nobody is asked; everyone works in English.
      ...(telugu ? {} : { preferred_language: "en" }),
    }),
    fieldMap: (field) => (field === "sign_in_name" ? "name_part" : userFieldMap(field)),
    invalidate: [USER_KEYS.all],
    submit: (data, key): Promise<AddedPerson> =>
      unwrap(
        api.POST("/api/v1/users", {
          headers: { "Idempotency-Key": key },
          body: personBody(data, suffix, round === 0 ? staffId : null),
        }),
      ),
    onSuccess: (created) => {
      setAdded(created);
      setDirty(false);
    },
  });

  const breadcrumb = [
    { label: tn("home"), href: "/" },
    { label: tu("title"), href: "/settings/users" },
    { label: t("title") },
  ];
  const page = (children: ReactNode) => (
    <div className="mx-auto max-w-3xl space-y-5">
      <PageHeader
        title={t("title")}
        {...(added ? {} : { description: t("description") })}
        breadcrumb={breadcrumb}
      />
      {children}
    </div>
  );
  if (meQuery.isPending || staff.isLoading) return <LoadingState label={tc("loading")} />;
  if (!allowed) {
    return page(
      <Alert tone="warning" title={tu("noAccessTitle")}>
        {tu("noAccessBody")}
      </Alert>,
    );
  }
  if (roles.isPending && roles.fetchStatus !== "idle") {
    return <LoadingState label={tc("loading")} />;
  }
  if (added) {
    return page(
      <Result
        person={added}
        twoStep={(roles.data ?? []).some((r) => r.needs_mfa && added.roles.includes(r.key))}
        onAgain={() => {
          setAdded(null);
          setTyped("");
          setEmail("");
          setPicked([]);
          setExisting(false);
          setRound((value) => value + 1);
        }}
      />,
    );
  }

  const { errors } = form;
  const initialLanguage = locale === "te" ? "te" : "en";
  const firstRole = roles.data?.find((role) => role.grantable)?.key;
  const scopeError = errors.scope_mode ?? errors.class_refs ?? errors.section_refs;
  const summary: SummaryError[] = [
    ...(["display_name", "existing_sign_in_name", "name_part", "email"] as const).flatMap(
      (field) => (errors[field] ? [{ fieldId: IDS[field], message: errors[field] }] : []),
    ),
    ...(errors.roles && firstRole
      ? [{ fieldId: `${IDS.roles}-${firstRole}`, message: errors.roles }]
      : []),
    ...(scopeError
      ? [
          {
            fieldId: `${IDS.scope}-mode-${errors.scope_mode ? "none" : "chosen"}`,
            message: scopeError,
          },
        ]
      : []),
  ];

  return page(
    <form
      key={round}
      noValidate
      onSubmit={form.onSubmit}
      onChange={(event) => {
        setDirty(true);
        setPicked(formList(event.currentTarget, "roles"));
      }}
      className="space-y-5"
    >
      <ErrorSummary errors={summary} attempt={attempt} />
      <Card title={t("whoTitle")}>
        <div className="space-y-4">
          <TextField
            id={IDS.display_name}
            name="display_name"
            label={t("name")}
            hint={t("nameHint")}
            defaultValue={name}
            onChange={(event) => setTyped(event.currentTarget.value)}
            error={errors.display_name}
            maxLength={NAME_MAX}
            autoComplete="off"
          />
          {suggestion.data?.same_name && !existing ? (
            <Alert tone="warning" title={t("sameNameTitle")}>
              {t("sameNameBody")}
            </Alert>
          ) : null}
          {existing ? (
            <TextField
              id={IDS.existing_sign_in_name}
              name="existing_sign_in_name"
              label={t("existing")}
              hint={t("existingHint")}
              error={errors.existing_sign_in_name}
              maxLength={SIGN_IN_NAME_MAX}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
            />
          ) : (
            <>
              <SignInNameField
                key={round}
                offered={suggestion.data?.sign_in_name ?? null}
                suffix={suffix}
                error={errors.name_part}
              />
              <TextField
                id={IDS.email}
                name="email"
                type="email"
                label={t("email")}
                hint={t(suggestion.data?.email_enabled === false ? "emailHintOff" : "emailHint")}
                error={errors.email}
                onChange={(event) => setEmail(event.currentTarget.value.trim())}
                maxLength={EMAIL_MAX}
                autoComplete="off"
              />
              {email && suggestion.data?.email_enabled !== false ? (
                <ChoiceCards
                  name="delivery"
                  legend={t("delivery")}
                  defaultValue="one_time_password"
                  columns={2}
                  options={DELIVERIES.map((value) => ({
                    value,
                    label: t(`deliveryOption.${value}`),
                    description: t(`deliveryHint.${value}`),
                  }))}
                />
              ) : null}
            </>
          )}
          {telugu ? (
            <SelectField
              name="preferred_language"
              label={t("language")}
              defaultValue={initialLanguage}
              error={errors.preferred_language}
              options={USER_LANGUAGES.map((value) => ({ value, label: tl(value) }))}
            />
          ) : null}
          <button
            type="button"
            className="min-h-6 text-start text-sm font-semibold text-primary underline underline-offset-4"
            onClick={() => setExisting((value) => !value)}
          >
            {t(existing ? "isNew" : "isExisting")}
          </button>
        </div>
      </Card>

      <Card title={t("workTitle")}>
        <div className="space-y-6">
          {roles.data ? (
            <RoleCheckboxes
              id={IDS.roles}
              roles={roles.data}
              selected={[]}
              error={errors.roles}
              legend={t("rolesLegend")}
            />
          ) : (
            <ApiErrorAlert error={roles.error} namespace="school.users" />
          )}
          {scoped ? (
            <ScopeEditor id={IDS.scope} initial={[]} initialMode="chosen" errors={errors} />
          ) : null}
        </div>
      </Card>

      <ApiErrorAlert error={form.error} namespace="school.users" />
      <SaveBar dirty={dirty}>
        <ButtonLink href="/settings/users" variant="secondary">
          {tc("cancel")}
        </ButtonLink>
        <Button
          type="submit"
          disabled={form.pending || !roles.data}
          aria-disabled={form.pending || !roles.data || undefined}
        >
          {form.pending ? tc("working") : t("submit")}
        </Button>
      </SaveBar>
    </form>,
  );
}
