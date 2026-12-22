"use client";

import type { Zod } from "@/lib/forms";
import { useTranslations } from "next-intl";
import { useState, type ChangeEvent } from "react";
import { DateField } from "@/components/form/DateField";
import { SelectField } from "@/components/ui/Select";
import { useDateInput } from "@/lib/date-format";
import { todayInIndia } from "@/lib/days";
import { containsFullAadhaar } from "./aadhaar";
import { ageOn, dateInWords } from "./date-words";
import { toIsoDate } from "./dates";
import { GuardedTextField } from "./fields";
import { VALUE_SOURCES, type Attribute, type ValueSource } from "./types";
import { useValueFormatter } from "./value-format";

/**
 * The other columns of the admission register (FR-FIT-001), in the order the office reads them off
 * the admission form. Typed with a new child (`CreateStudent`) or later, several at once
 * (`FillDetails`). Labels, choices and limits come from GET /attributes.
 */
export const REGISTER_COLUMNS = {
  register: [
    "mother_tongue",
    "nationality",
    "exam_medium",
    "identification_mark_1",
    "identification_mark_2",
    "blood_group",
  ],
  community: ["religion", "caste", "community", "category"],
  place: ["village", "address"],
  previous: ["previous_school", "previous_class", "previous_tc_no", "previous_tc_date"],
} as const;

const DATE_COLUMNS: ReadonlySet<string> = new Set(["previous_tc_date"]);
const LIMITS: Readonly<Record<string, number>> = {
  mother_tongue: 40,
  nationality: 40,
  religion: 40,
  caste: 80,
  village: 80,
  address: 500,
  previous_school: 200,
  previous_class: 20,
  previous_tc_no: 40,
  admission_class: 20,
};

/** One column left empty or filled in; the API checks it again by the attribute's own rules. */
export function columnSchema(z: Zod, key: string, dataType?: string) {
  if (dataType === "date" || DATE_COLUMNS.has(key)) {
    return z
      .string()
      .trim()
      .refine((value) => value === "" || toIsoDate(value) !== null, { error: "invalid" })
      .transform((value) => (value === "" ? "" : (toIsoDate(value) ?? "")))
      .default("");
  }
  return z
    .string()
    .trim()
    .max(LIMITS[key] ?? 120, { error: "tooLong" })
    .refine((value) => !containsFullAadhaar(value), { error: "invalid" })
    .default("");
}

/** What this school gives the child. A transfer certificate has these too, but the previous
 * school's: saved from it, the child had no admission number here (FR-QA5-031). */
const OWN_SCHOOL: ReadonlySet<string> = new Set([
  "admission_no",
  "admission_date",
  "admission_class",
]);

/**
 * The source to record a column from: the paper in hand, or, when that paper can't be the source
 * of this field, the office itself (or the first source that can).
 */
export function sourceFor(
  attribute: Attribute | undefined,
  chosen: ValueSource,
  key = attribute?.key ?? "",
): ValueSource {
  if (chosen === "tc_incoming" && OWN_SCHOOL.has(key)) return "manual_entry";
  const allowed = attribute?.allowed_sources;
  if (!allowed || allowed.includes(chosen)) return chosen;
  if (allowed.includes("manual_entry")) return "manual_entry";
  return VALUE_SOURCES.find((source) => allowed.includes(source)) ?? chosen;
}

/** What UDISE+ calls the community of the register; OC may be General or EWS, so it says nothing. */
const CATEGORY_OF: Readonly<Record<string, string>> = {
  bc_a: "obc",
  bc_b: "obc",
  bc_c: "obc",
  bc_d: "obc",
  bc_e: "obc",
  sc: "sc",
  st: "st",
};

/** Choosing BC-B also chooses OBC in the category box beside it, while that is empty. */
function fillCategory(form: HTMLFormElement | null, community: string) {
  const box = form?.elements.namedItem("category");
  const category = CATEGORY_OF[community];
  if (category && box instanceof HTMLSelectElement && box.value === "") box.value = category;
}

/** One column as the right control: a list of choices, a date, or text. */
export function ColumnField({
  id,
  name,
  label,
  attribute,
  error,
  hint,
  defaultValue = "",
}: {
  id: string;
  name: string;
  label: string;
  attribute: Attribute | undefined;
  error?: string | undefined;
  hint?: string | undefined;
  defaultValue?: string;
}) {
  const tc = useTranslations("common");
  const ts = useTranslations("students");
  const dates = useDateInput();
  const format = useValueFormatter();
  if (attribute?.data_type === "enum" && attribute.allowed_values) {
    return (
      <SelectField
        id={id}
        name={name}
        label={label}
        hint={hint}
        placeholder={tc("chooseOne")}
        error={error}
        defaultValue={defaultValue}
        {...(name === "community"
          ? {
              onChange: (event: ChangeEvent<HTMLSelectElement>) =>
                fillCategory(event.currentTarget.form, event.currentTarget.value),
            }
          : {})}
        options={attribute.allowed_values.map((value) => ({
          value,
          label: format(value, attribute) ?? value,
        }))}
      />
    );
  }
  if (attribute?.data_type === "date" || DATE_COLUMNS.has(name)) {
    return (
      <DateField
        id={id}
        name={name}
        label={label}
        hint={hint}
        defaultValue={defaultValue}
        error={error ? ts("dateInvalid", dates.hint("2026-04-23")) : undefined}
      />
    );
  }
  return (
    <GuardedTextField
      id={id}
      name={name}
      label={label}
      {...(hint ? { hint } : {})}
      error={error}
      defaultValue={defaultValue}
      maxLength={LIMITS[name] ?? 120}
      autoComplete="off"
    />
  );
}

/** "Fourteenth March Two Thousand Twelve · 14 years 8 months", to read back to the parent. */
export function BirthDateWords({ iso }: { iso: string | null | undefined }) {
  const t = useTranslations("students.birthDate");
  const [today] = useState(todayInIndia);
  const words = dateInWords(iso);
  if (!words || !iso) return null;
  const age = ageOn(iso, today);
  return (
    <span className="text-sm font-normal text-ink-muted">
      {words}
      {age ? ` · ${t("age", age)}` : ""}
    </span>
  );
}
