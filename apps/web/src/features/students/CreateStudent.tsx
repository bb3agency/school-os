"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import type * as z from "@/lib/zod";
import { DateField } from "@/components/form/DateField";
import { setInputValue } from "@/components/form/form-value";
import { Alert } from "@/components/ui/Alert";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary } from "@/components/ui/ErrorSummary";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField } from "@/components/ui/Select";
import { Link, useRouter } from "@/i18n/navigation";
import { ApiError, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { useDateInput } from "@/lib/date-format";
import { todayInIndia } from "@/lib/days";
import { formValues, useApiForm, type Zod } from "@/lib/forms";
import { classLabel } from "@/lib/school-class";
import { containsFullAadhaar } from "./aadhaar";
import {
  BirthDateWords,
  ColumnField,
  REGISTER_COLUMNS,
  columnSchema,
  sourceFor,
} from "./attribute-fields";
import { dateInWords } from "./date-words";
import { toIsoDate } from "./dates";
import {
  FamilyNotice,
  SameChildNotice,
  useEntryCheck,
  useFamilyText,
  type Family,
  type Typed,
} from "./EntryCheck";
import { GuardedTextField } from "./fields";
import { PERM, useStaffPermissions, type Permissions } from "./me";
import { useAttributeIndex, useAttributes } from "./parts";
import { validPhone } from "./phone";
import { ProblemAlert } from "./ProblemAlert";
import { PenCheck } from "./PenCheck";
import { penDigits, useSchoolStructure, useSectionOptions } from "./structure";
import {
  STUDENT_STATUSES,
  VALUE_SOURCES,
  type Attribute,
  type Student,
  type StudentCreate,
  type ValueInput,
} from "./types";

/** Fields in the order of the admission register (PRD §8: tab order follows the paper form). */
export const CREATE_FIELDS = [
  "admission_no",
  "admission_date",
  "full_name",
  "dob",
  "gender",
  "admission_class",
  "father_name",
  "mother_name",
] as const;

/** The columns after them; the previous school's only for a child who comes from one. */
const COLUMNS = [
  ...REGISTER_COLUMNS.place,
  ...REGISTER_COLUMNS.register,
  ...REGISTER_COLUMNS.community,
  ...REGISTER_COLUMNS.previous,
] as const;
type Column = (typeof COLUMNS)[number];

const GENDERS = ["female", "male", "transgender"] as const;
/** Where an incoming child's PEN is read from (udise_pen sources; tc_incoming first). */
export const PEN_SOURCES = ["tc_incoming", "udise_plus", "manual_entry"] as const;
export const ADMISSION_KINDS = ["new", "transfer_in"] as const;
const CONTACTS = ["father", "mother", "guardian"] as const;
type Contact = (typeof CONTACTS)[number];
const NAME_OF: Record<Contact, "father_name" | "mother_name" | "guardian_name"> = {
  father: "father_name",
  mother: "mother_name",
  guardian: "guardian_name",
};
const PHONE_OF: Record<Contact, "father_phone" | "mother_phone" | "guardian_phone"> = {
  father: "father_phone",
  mother: "mother_phone",
  guardian: "guardian_phone",
};

const noAadhaar = (value: string) => !containsFullAadhaar(value);
const optionalName = (z: Zod) =>
  z.string().trim().max(120, { error: "tooLong" }).refine(noAadhaar, { error: "invalid" });
const optionalPhone = (z: Zod) =>
  z
    .string()
    .trim()
    .refine((value) => value === "" || validPhone(value), { error: "invalidPhone" })
    .default("");
const optionalDate = (z: Zod) =>
  z
    .string()
    .trim()
    .refine((value) => value === "" || toIsoDate(value) !== null, { error: "invalid" })
    .transform((value) => (value === "" ? "" : (toIsoDate(value) ?? "")));
const columnsOf = (z: Zod) =>
  Object.fromEntries(COLUMNS.map((key) => [key, columnSchema(z, key)])) as Record<
    Column,
    ReturnType<typeof columnSchema>
  >;

export const createStudentSchema = (z: Zod) =>
  z
    .object({
      source: z.enum(VALUE_SOURCES, { error: "chooseOption" }),
      admission_no: z
        .string()
        .trim()
        .max(32, { error: "tooLong" })
        .refine((value) => value === "" || /^[A-Za-z0-9][A-Za-z0-9/._-]{0,31}$/.test(value), {
          error: "invalid",
        }),
      admission_date: optionalDate(z).default(""),
      full_name: z
        .string()
        .trim()
        .min(1, { error: "required" })
        .max(120, { error: "tooLong" })
        .refine(noAadhaar, { error: "invalid" }),
      dob: optionalDate(z),
      gender: z.union([z.enum(GENDERS), z.literal("")], { error: "chooseOption" }),
      admission_class: columnSchema(z, "admission_class"),
      father_name: optionalName(z),
      mother_name: optionalName(z),
      guardian_name: optionalName(z).default(""),
      relation_detail: z.string().trim().max(40, { error: "tooLong" }).default(""),
      father_phone: optionalPhone(z),
      mother_phone: optionalPhone(z),
      guardian_phone: optionalPhone(z),
      main_contact: z.enum(CONTACTS).optional(),
      ...columnsOf(z),
      section_id: z.string().trim(),
      roll_no: z.string().trim().max(16, { error: "tooLong" }),
      status: z.enum(STUDENT_STATUSES, { error: "chooseOption" }),
      // FR-STU-017/018 (ADR-0039): the UDISE+ PEN, 11 digits, and where it was read from.
      udise_pen: z
        .string()
        .trim()
        .refine((value) => value === "" || penDigits(value) !== null, { error: "penInvalid" })
        .transform((value) => (value === "" ? "" : (penDigits(value) ?? "")))
        .default(""),
      pen_source: z.enum(PEN_SOURCES, { error: "chooseOption" }).default("tc_incoming"),
      admission_kind: z.enum(ADMISSION_KINDS, { error: "chooseOption" }).default("new"),
    })
    .refine((data) => data.admission_kind !== "transfer_in" || data.udise_pen !== "", {
      path: ["udise_pen"],
      error: "penRequiredForTransfer",
    })
    // Without a section the roll number has nowhere to go: ask, never drop it (FR-UX-OFF-009).
    .refine((data) => data.roll_no === "" || data.section_id !== "", {
      path: ["section_id"],
      error: "sectionForRollNo",
    })
    // A number belongs to somebody: without the name nobody could be called (FR-FIT-005).
    .superRefine((data, context) => {
      for (const who of CONTACTS) {
        if (data[PHONE_OF[who]] !== "" && data[NAME_OF[who]] === "") {
          context.addIssue({ code: "custom", path: [NAME_OF[who]], message: "nameForPhone" });
        }
      }
    });
export type CreateStudentInput = z.output<ReturnType<typeof createStudentSchema>>;
type GuardianInput = NonNullable<StudentCreate["guardians"]>[number];

/** The register may say "Late K. Rao": the name is recorded, nobody is added to call. */
const LATE = /^late\b/i;

/**
 * The parents to add with the child: the same people as for a brother or sister (`family`), else
 * everybody typed, as an import does. The main contact is the one chosen if they have a number,
 * else the first with a number, else the one chosen: nobody can be called without one.
 */
export function guardiansOf(data: CreateStudentInput, family: Family | null): GuardianInput[] {
  const linked: GuardianInput[] = (family?.parents ?? []).map((parent) => ({
    guardian_id: parent.guardian_id,
    relationship:
      parent.relationship === "father" || parent.relationship === "mother"
        ? parent.relationship
        : "guardian",
    ...(parent.relation_detail ? { relation_detail: parent.relation_detail } : {}),
    is_primary: parent.is_primary,
  }));
  const typed = CONTACTS.filter((who) => !family || who === "guardian").flatMap((who) => {
    const name = data[NAME_OF[who]];
    const phone = data[PHONE_OF[who]];
    return name && (phone || !LATE.test(name)) ? [{ who, name, phone }] : [];
  });
  const main =
    typed.find((person) => person.who === data.main_contact && person.phone) ??
    typed.find((person) => person.phone) ??
    typed.find((person) => person.who === data.main_contact) ??
    typed[0];
  return [
    ...linked,
    ...typed.map(({ who, name, phone }) => ({
      relationship: who,
      ...(who === "guardian" && data.relation_detail
        ? { relation_detail: data.relation_detail }
        : {}),
      full_name: name,
      ...(phone ? { phone } : {}),
      is_primary: linked.some((person) => person.is_primary) ? false : who === main?.who,
    })),
  ];
}

/** Form values → POST /students body: one value per filled field, from the chosen source where that
 * paper can be one (the PEN from its own: the TC, UDISE+ or the office), and the parents. */
export function createBody(
  data: CreateStudentInput,
  {
    family = null,
    attribute = () => undefined,
    withParents = true,
  }: {
    family?: Family | null;
    attribute?: (key: string) => Attribute | undefined;
    /** Adding parents needs the permission to edit students; their names are recorded anyway. */
    withParents?: boolean;
  } = {},
): StudentCreate {
  const values: ValueInput[] = CREATE_FIELDS.filter((key) => data[key] !== "").map((key) => ({
    attribute_key: key,
    source: sourceFor(attribute(key), data.source, key),
    value: data[key],
  }));
  for (const key of COLUMNS) {
    if (data[key] === "") continue;
    const source = sourceFor(attribute(key), data.source, key);
    values.push({ attribute_key: key, source, value: data[key] });
  }
  if (data.udise_pen) {
    values.push({ attribute_key: "udise_pen", source: data.pen_source, value: data.udise_pen });
  }
  const guardians = withParents ? guardiansOf(data, family) : [];
  return {
    values,
    status: data.status,
    admission_kind: data.admission_kind,
    ...(data.section_id ? { section_id: data.section_id } : {}),
    ...(data.section_id && data.roll_no ? { roll_no: data.roll_no } : {}),
    ...(guardians.length > 0 ? { guardians } : {}),
  };
}

/** The record named by a `national_id_in_use` field error (FR-STU-018), if the API gave it. */
export function existingRecordOf(failure: unknown): string | null {
  if (!(failure instanceof ApiError)) return null;
  const errors: unknown = failure.problem.errors;
  if (!Array.isArray(errors)) return null;
  for (const item of errors as unknown[]) {
    if (typeof item !== "object" || item === null) continue;
    const entry = item as { code?: unknown; student_id?: unknown };
    if (entry.code === "national_id_in_use" && typeof entry.student_id === "string") {
      return entry.student_id;
    }
  }
  return null;
}

/** What the look-alike and family check asks with. */
function typedIn(form: HTMLFormElement): Typed {
  const now = formValues(form);
  return {
    full_name: now.full_name,
    dob: now.dob,
    father_name: now.father_name,
    mother_name: now.mother_name,
    phones: [now.father_phone, now.mother_phone, now.guardian_phone],
  };
}

export interface CreateStudentFormProps {
  permissions: Permissions;
  onCreated?: (student: Student) => void;
}

/** What the next child of the same queue starts with: the class and the day stay. */
interface Kept {
  source: string;
  admission_date: string;
  section_id: string;
}

/**
 * US-301 / FR-STU-001..003, FR-FIT-005: the admission register's columns, the parents and their
 * numbers on one page and in one save. "Save and add the next child" keeps the class and the day,
 * offers the next number and puts the cursor back on the name.
 */
export function CreateStudentForm({ permissions, onCreated }: CreateStudentFormProps) {
  const t = useTranslations("students.create");
  const ts = useTranslations("students");
  const [entry, setEntry] = useState(0);
  const [kept, setKept] = useState<Kept | null>(null);
  const [saved, setSaved] = useState<Student | null>(null);

  if (permissions.loaded && !permissions.has(PERM.create)) {
    return (
      <div className="space-y-6">
        <PageHeader title={t("title")} />
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }
  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[
          { label: ts("list.crumbHome"), href: "/" },
          { label: ts("list.title"), href: "/students" },
          { label: t("title") },
        ]}
      />
      {saved ? (
        <Alert
          tone="success"
          live
          title={t("savedTitle", {
            name: saved.canonical.full_name?.value ?? "",
            number: saved.admission_no ?? "",
          })}
        >
          <Link href={`/students/${saved.id}`} className="font-semibold underline">
            {t("openSaved")}
          </Link>
        </Alert>
      ) : null}
      <EntryForm
        key={entry}
        permissions={permissions}
        kept={kept}
        onSaved={(student, next) => {
          if (!next) {
            onCreated?.(student);
            return;
          }
          setSaved(student);
          setKept(next);
          setEntry((value) => value + 1);
          window.scrollTo({ top: 0 });
        }}
      />
    </div>
  );
}

function EntryForm({
  permissions,
  kept,
  onSaved,
}: {
  permissions: Permissions;
  kept: Kept | null;
  onSaved: (student: Student, next: Kept | null) => void;
}) {
  const t = useTranslations("students.create");
  const ts = useTranslations("students");
  const tc = useTranslations("common");
  const dates = useDateInput();
  const api = useBffClient("staff");
  const structure = useSchoolStructure();
  const sections = useSectionOptions(structure);
  const index = useAttributeIndex(useAttributes());
  const family = useFamilyText();
  const formRef = useRef<HTMLFormElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const addNext = useRef(false);
  const sent = useRef<{ values: string[]; guardians: GuardianInput[] }>({
    values: [],
    guardians: [],
  });
  const [today] = useState(todayInIndia);
  const [pen, setPen] = useState("");
  const [clash, setClash] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [dob, setDob] = useState("");
  const [kind, setKind] = useState<string>("new");
  const [withGuardian, setWithGuardian] = useState(false);
  const [sameParents, setSameParents] = useState<Family | null>(null);
  const [typed, setTyped] = useState<Typed>({});
  const [sectionId, setSectionId] = useState(kept?.section_id ?? "");
  const [joined, setJoined] = useState<string | null>(null);
  const [number, setNumber] = useState<string | null>(null);

  // A whole admission form is typed here, often with the family waiting: a link (also the one
  // that names a like record), the menu, Back or a reload asks before it is dropped
  // (FR-DDA-104, FR-DDA-193).
  useUnsavedChangesWarning(dirty, t("leaveWarning"));

  // The office types one child after another: the cursor goes back to the name.
  useEffect(() => {
    if (kept) nameRef.current?.focus();
  }, [kept]);

  // Looked up when the person leaves a box, not at every key.
  useEffect(() => {
    const element = formRef.current;
    if (!element) return;
    const remember = () => setTyped(typedIn(element));
    element.addEventListener("focusout", remember);
    return () => element.removeEventListener("focusout", remember);
  }, []);

  const canAddParents = permissions.has(PERM.updateNonIdentity);
  const check = useEntryCheck(typed, canAddParents);
  // The form is drawn before /me has answered; a number is asked for only once the person may add.
  const proposal = useApiQuery(
    ["staff", "students", "next-number", kept],
    () => unwrap(api.GET("/api/v1/students/next-admission-number")),
    { enabled: permissions.has(PERM.create) },
  );
  const nextNumber = proposal.status === "ready" ? (proposal.data.admission_no ?? "") : "";

  const classes =
    structure.classes.status === "ready"
      ? [...structure.classes.data]
          .filter((item) => !item.archived_at)
          .sort((a, b) => a.sort_order - b.sort_order)
      : [];
  // A new child joins in the class it is put in, until the office says otherwise.
  const ownClass =
    structure.sections.status === "ready"
      ? structure.sections.data.find((item) => item.id === sectionId)?.class_id
      : undefined;
  const admissionClass = joined ?? classes.find((item) => item.id === ownClass)?.code ?? "";

  const form = useApiForm({
    schema: createStudentSchema,
    prepareOnMount: true,
    invalidate: [["staff", "students"]],
    submit: async (data, key) => {
      const body = createBody(data, {
        family: sameParents,
        attribute: (name) => index.byKey.get(name),
        withParents: canAddParents,
      });
      sent.current = {
        values: body.values.map((value) => value.attribute_key),
        guardians: body.guardians ?? [],
      };
      setClash(null);
      try {
        return await unwrap(
          api.POST("/api/v1/students", { headers: { "Idempotency-Key": key }, body }),
        );
      } catch (failure) {
        // FR-STU-018: the number is already on a record of this school; offer to open it.
        setClash(existingRecordOf(failure));
        throw failure;
      }
    },
    // `values.2.value` → the form field of the third value sent; `guardians.1.phone` → the
    // mother's number.
    fieldMap: (field) => {
      const value = /^values\.(\d+)\./.exec(field);
      if (value) return sent.current.values[Number(value[1])];
      const parent = /^guardians\.(\d+)\.(full_name|phone|relation_detail)$/.exec(field);
      if (parent) {
        const who = sent.current.guardians[Number(parent[1])]?.relationship;
        if (!who) return undefined;
        if (parent[2] === "relation_detail") return "relation_detail";
        return parent[2] === "phone" ? PHONE_OF[who] : NAME_OF[who];
      }
      return field.split(".").pop();
    },
    focusInvalid: false,
    onInvalid: () => {
      addNext.current = false;
      setAttempt((value) => value + 1);
    },
    onSuccess: (student, element) => {
      setDirty(false);
      const filled = formValues(element);
      onSaved(
        student,
        addNext.current
          ? {
              source: filled.source ?? "admission_register",
              admission_date: filled.admission_date ?? today,
              section_id: filled.section_id ?? "",
            }
          : null,
      );
    },
  });

  const id = (name: string) => `create-student-${name}`;
  const errorOf = (field: string): string | undefined => {
    const message = form.errors[field];
    if (!message) return undefined;
    if (field === "dob") return ts("dateInvalid", dates.hint("2012-03-14"));
    if (field === "admission_date" || field === "previous_tc_date") {
      return ts("dateInvalid", dates.hint("2026-06-12"));
    }
    return message;
  };
  const summary = Object.keys(form.errors)
    .filter((name) => name in FIELD_ORDER && form.errors[name])
    .sort((a, b) => (FIELD_ORDER[a] ?? 0) - (FIELD_ORDER[b] ?? 0))
    .map((name) => ({ fieldId: id(name), message: errorOf(name) ?? "" }));

  function linkFamily(chosen: Family) {
    setSameParents(chosen);
    const inputs = formRef.current?.elements;
    for (const parent of chosen.parents) {
      const who = parent.relationship;
      if (who !== "father" && who !== "mother") continue;
      const box = inputs?.namedItem(NAME_OF[who]);
      if (box instanceof HTMLInputElement && box.value.trim() === "") {
        setInputValue(box, parent.full_name);
      }
    }
    // The button pressed is gone: go on with the next box, and look again with the names.
    if (formRef.current) setTyped(typedIn(formRef.current));
    const next = inputs?.namedItem("village");
    if (next instanceof HTMLInputElement) next.focus();
  }

  const column = (key: Column) => (
    <ColumnField
      key={key}
      id={id(key)}
      name={key}
      label={index.label(key)}
      attribute={index.byKey.get(key)}
      error={form.errors[key]}
      {...(key === "nationality" ? { defaultValue: "Indian" } : {})}
      {...(key === "village" ? { hint: t("villageHint") } : {})}
    />
  );
  const parentRow = (who: "father" | "mother") => (
    <>
      <GuardedTextField
        id={id(NAME_OF[who])}
        name={NAME_OF[who]}
        label={t(who === "father" ? "fatherName" : "motherName")}
        error={errorOf(NAME_OF[who])}
        maxLength={120}
        autoComplete="off"
      />
      {canAddParents && !sameParents ? (
        <GuardedTextField
          id={id(PHONE_OF[who])}
          name={PHONE_OF[who]}
          label={t(who === "father" ? "fatherPhone" : "motherPhone")}
          error={errorOf(PHONE_OF[who])}
          maxLength={20}
          inputMode="tel"
          autoComplete="off"
        />
      ) : (
        <div className="max-md:hidden" />
      )}
    </>
  );

  return (
    <form
      ref={formRef}
      noValidate
      onSubmit={form.onSubmit}
      onChange={() => setDirty(true)}
      className="space-y-4"
    >
      <ErrorSummary errors={summary} attempt={attempt} />
      <Card title={t("detailsLegend")}>
        <div className="space-y-4">
          <div className="grid items-end gap-4 md:grid-cols-2 lg:grid-cols-3">
            <GuardedTextField
              id={id("admission_no")}
              name="admission_no"
              label={t("admissionNo")}
              hint={nextNumber ? t("admissionNoNext") : t("admissionNoHint")}
              error={errorOf("admission_no")}
              value={number ?? nextNumber}
              onChange={(event) => setNumber(event.currentTarget.value)}
              maxLength={32}
              autoComplete="off"
              spellCheck={false}
            />
            <DateField
              id={id("admission_date")}
              name="admission_date"
              label={t("admissionDate")}
              defaultValue={kept?.admission_date ?? today}
              max={today}
              error={errorOf("admission_date")}
            />
            <SelectField
              id={id("section_id")}
              name="section_id"
              label={t("section")}
              placeholder={t("noSection")}
              error={form.errors.section_id}
              options={sections}
              defaultValue={kept?.section_id ?? ""}
              onChange={(event) => setSectionId(event.currentTarget.value)}
            />
            <GuardedTextField
              ref={nameRef}
              id={id("full_name")}
              name="full_name"
              label={t("fullName")}
              hint={t("fullNameHint")}
              error={errorOf("full_name")}
              maxLength={120}
              autoComplete="off"
              required
              aria-required="true"
            />
            <div>
              <DateField
                id={id("dob")}
                name="dob"
                label={t("dob")}
                // What was typed, read back in words where the example stood: nothing moves.
                hint={
                  dateInWords(dob) ? (
                    <BirthDateWords iso={dob} />
                  ) : (
                    ts("dateHint", dates.hint("2012-03-14"))
                  )
                }
                max={today}
                onValueChange={setDob}
                error={errorOf("dob")}
              />
              <span role="status" className="sr-only">
                <BirthDateWords iso={dob} />
              </span>
            </div>
            <SelectField
              id={id("gender")}
              name="gender"
              label={t("gender")}
              placeholder={tc("chooseOne")}
              error={form.errors.gender}
              options={GENDERS.map((value) => ({ value, label: ts(`enumValues.${value}`) }))}
            />
          </div>
          <SameChildNotice found={check.same_child} />
        </div>
      </Card>
      <Card title={t("parentsLegend")} description={t("parentsDescription")}>
        <div className="space-y-4">
          <div className="grid items-end gap-4 md:grid-cols-2">
            {parentRow("father")}
            {parentRow("mother")}
          </div>
          {sameParents ? (
            <Alert tone="success" title={t("sameParentsTitle")} live>
              <p>
                {t("sameParentsBody", {
                  parents: family.parents(sameParents),
                  children: family.children(sameParents),
                })}
              </p>
              <Button
                variant="ghost"
                size="sm"
                className="mt-2"
                onClick={() => setSameParents(null)}
              >
                {t("sameParentsUndo")}
              </Button>
            </Alert>
          ) : (
            <FamilyNotice families={check.families} onUse={linkFamily} />
          )}
          {withGuardian ? (
            <div className="grid items-end gap-4 md:grid-cols-3">
              <GuardedTextField
                id={id("guardian_name")}
                name="guardian_name"
                label={t("guardianName")}
                error={errorOf("guardian_name")}
                maxLength={120}
                autoComplete="off"
              />
              <GuardedTextField
                id={id("relation_detail")}
                name="relation_detail"
                label={ts("guardians.relationDetail")}
                hint={ts("guardians.relationDetailHint")}
                error={errorOf("relation_detail")}
                maxLength={40}
                autoComplete="off"
              />
              <GuardedTextField
                id={id("guardian_phone")}
                name="guardian_phone"
                label={t("guardianPhone")}
                error={errorOf("guardian_phone")}
                maxLength={20}
                inputMode="tel"
                autoComplete="off"
              />
            </div>
          ) : canAddParents ? (
            <Button variant="ghost" size="sm" onClick={() => setWithGuardian(true)}>
              {t("addGuardian")}
            </Button>
          ) : null}
          {canAddParents && !sameParents ? (
            <SegmentedControl
              name="main_contact"
              legend={t("mainContact")}
              legendVisible
              size="sm"
              defaultValue="father"
              options={CONTACTS.filter((who) => who !== "guardian" || withGuardian).map((who) => ({
                value: who,
                label: ts(`guardians.relationship.${who}`),
              }))}
            />
          ) : null}
          <div className="grid items-end gap-4 md:grid-cols-2">
            {REGISTER_COLUMNS.place.map(column)}
          </div>
        </div>
      </Card>
      <Card title={t("udiseLegend")}>
        <div className="space-y-4">
          <SegmentedControl
            name="admission_kind"
            legend={t("admissionKind")}
            legendVisible
            size="sm"
            defaultValue="new"
            onValueChange={setKind}
            options={ADMISSION_KINDS.map((value) => ({
              value,
              label: t(`admissionKinds.${value}`),
            }))}
          />
          {kind === "transfer_in" ? (
            <>
              <p className="text-sm text-ink-muted">{t("transferHint")}</p>
              <div className="grid items-end gap-4 md:grid-cols-2">
                {REGISTER_COLUMNS.previous.map(column)}
              </div>
            </>
          ) : null}
          <div className="grid items-end gap-4 md:grid-cols-2">
            <GuardedTextField
              id={id("udise_pen")}
              name="udise_pen"
              label={t("pen")}
              hint={t("penHint")}
              error={form.errors.udise_pen}
              value={pen}
              onChange={(event) => setPen(event.currentTarget.value)}
              maxLength={15}
              inputMode="numeric"
              autoComplete="off"
              spellCheck={false}
            />
            <SelectField
              id={id("pen_source")}
              name="pen_source"
              label={t("penSource")}
              defaultValue="tc_incoming"
              error={form.errors.pen_source}
              options={PEN_SOURCES.map((value) => ({ value, label: ts(`sources.${value}`) }))}
            />
          </div>
          <PenCheck pen={pen} />
          {clash ? (
            <Alert tone="warning" title={t("clashTitle")}>
              <p>{t("clashBody")}</p>
              <Link href={`/students/${clash}`} className="font-semibold underline">
                {t("openExisting")}
              </Link>
            </Alert>
          ) : null}
        </div>
      </Card>
      <Card title={t("columnsLegend")} description={t("columnsDescription")}>
        <div className="grid items-end gap-4 md:grid-cols-2 lg:grid-cols-3">
          {REGISTER_COLUMNS.register.map(column)}
          {REGISTER_COLUMNS.community.map(column)}
        </div>
      </Card>
      <Card title={t("recordLegend")}>
        <div className="grid items-end gap-4 md:grid-cols-2 lg:grid-cols-3">
          <SelectField
            id={id("admission_class")}
            name="admission_class"
            label={t("admissionClass")}
            hint={t("admissionClassHint")}
            placeholder={tc("chooseOne")}
            error={form.errors.admission_class}
            value={admissionClass}
            onChange={(event) => setJoined(event.currentTarget.value)}
            options={classes.map((item) => ({
              value: item.code,
              label: classLabel(item, "en"),
            }))}
          />
          <GuardedTextField
            id={id("roll_no")}
            name="roll_no"
            label={t("rollNo")}
            error={form.errors.roll_no}
            maxLength={16}
            autoComplete="off"
          />
          <SelectField
            id={id("status")}
            name="status"
            label={t("status")}
            hint={t("statusHint")}
            defaultValue="active"
            error={form.errors.status}
            options={STUDENT_STATUSES.map((value) => ({ value, label: ts(`status.${value}`) }))}
          />
          <SelectField
            id={id("source")}
            name="source"
            label={t("source")}
            hint={t("sourceHint")}
            defaultValue={kept?.source ?? "admission_register"}
            error={form.errors.source}
            options={VALUE_SOURCES.map((value) => ({ value, label: ts(`sources.${value}`) }))}
          />
        </div>
      </Card>
      <p className="text-sm text-ink-muted">{ts("aadhaarWarningBody")}</p>
      <ProblemAlert error={form.error} namespace="students.errors" />
      <SaveBar dirty={dirty}>
        <ButtonLink href="/students" variant="secondary">
          {tc("cancel")}
        </ButtonLink>
        <Button
          variant="secondary"
          disabled={form.pending}
          // Not a second submit button: Enter in a box presses the first one of the form.
          onClick={() => {
            addNext.current = true;
            formRef.current?.requestSubmit();
          }}
        >
          {t("submitNext")}
        </Button>
        <Button
          type="submit"
          disabled={form.pending}
          onClick={() => {
            addNext.current = false;
          }}
        >
          {form.pending ? tc("working") : t("submit")}
        </Button>
      </SaveBar>
    </form>
  );
}

/** Form order of the fields, for the error summary (the same order as on the page). */
const FIELD_ORDER: Record<string, number> = Object.fromEntries(
  [
    "admission_no",
    "admission_date",
    "section_id",
    "full_name",
    "dob",
    "gender",
    "father_name",
    "father_phone",
    "mother_name",
    "mother_phone",
    "guardian_name",
    "relation_detail",
    "guardian_phone",
    ...REGISTER_COLUMNS.place,
    ...REGISTER_COLUMNS.previous,
    "udise_pen",
    "pen_source",
    ...REGISTER_COLUMNS.register,
    ...REGISTER_COLUMNS.community,
    "admission_class",
    "roll_no",
    "status",
    "source",
  ].map((name, position) => [name, position]),
);

export function CreateStudentScreen() {
  const permissions = useStaffPermissions();
  const router = useRouter();
  return (
    <CreateStudentForm
      permissions={permissions}
      onCreated={(student) => router.push(`/students/${student.id}`)}
    />
  );
}
