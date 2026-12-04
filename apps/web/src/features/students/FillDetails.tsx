"use client";

import { useTranslations } from "next-intl";
import { useMemo, useRef } from "react";
import { SelectField } from "@/components/ui/Select";
import { unwrap, useBffClient } from "@/lib/bff/query";
import * as z from "@/lib/zod";
import { ColumnField, REGISTER_COLUMNS, columnSchema, sourceFor } from "./attribute-fields";
import { FormDialog } from "./FormDialog";
import { reloadOnConflict } from "./StudentEdit";
import type { Attribute, Student } from "./types";

/**
 * What an import or an old record left empty, filled in from the paper in one go (FR-FIT-008): before,
 * every field was its own dialog of field, source and value. Identity fields are offered only while the
 * admission register has none; afterwards a change is a correction request (invariant 6).
 */
const IDENTITY = [
  "admission_no",
  "admission_date",
  "dob",
  "gender",
  "father_name",
  "mother_name",
] as const;
const GROUPS = [
  { id: "identity", keys: [...IDENTITY, "admission_class"] },
  { id: "register", keys: REGISTER_COLUMNS.register },
  { id: "place", keys: REGISTER_COLUMNS.place },
  { id: "community", keys: REGISTER_COLUMNS.community },
  { id: "previous", keys: REGISTER_COLUMNS.previous },
] as const;
const SOURCES = ["admission_register", "parent_form", "tc_incoming", "manual_entry"] as const;

/** The register's columns this record has no value for, by group, in the order of the paper. */
export function emptyColumns(
  student: Student,
  byKey: ReadonlyMap<string, Attribute>,
): { id: (typeof GROUPS)[number]["id"]; attributes: Attribute[] }[] {
  const empty = (key: string) => {
    const attribute = byKey.get(key);
    if (!attribute) return [];
    if (attribute.is_identity) {
      const inRegister = (student.values[key] ?? []).some(
        // One withdrawn with its import is no register value: it is typed again here (FR-IMP-042).
        (value) =>
          value.current &&
          value.source === "admission_register" &&
          value.verification_status !== "rejected",
      );
      return inRegister ? [] : [attribute];
    }
    const used = student.canonical[key];
    return used && (used.masked || used.value !== null) ? [] : [attribute];
  };
  return GROUPS.map((group) => ({
    id: group.id,
    attributes: group.keys.flatMap(empty),
  })).filter((group) => group.attributes.length > 0);
}

export function FillDetailsDialog({
  student,
  byKey,
  label,
}: {
  student: Student;
  byKey: ReadonlyMap<string, Attribute>;
  label: (key: string) => string;
}) {
  const t = useTranslations("students.fill");
  const ts = useTranslations("students");
  const api = useBffClient("staff");
  const sent = useRef<string[]>([]);
  const groups = useMemo(() => emptyColumns(student, byKey), [student, byKey]);
  const attributes = groups.flatMap((group) => group.attributes);
  const schema = useMemo(
    () =>
      z
        .object({
          source: z.enum(SOURCES, { error: "chooseOption" }),
          values: z.object(
            Object.fromEntries(
              attributes.map((item) => [item.key, columnSchema(item.key, item.data_type)]),
            ),
          ),
        })
        .refine((data) => Object.values(data.values).some((value) => value !== ""), {
          path: ["source"],
          error: "fillOne",
        }),
    // The list changes only with the record.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [groups],
  );
  if (attributes.length === 0) return null;
  const hidden = !student.sensitive_revealable;
  return (
    <FormDialog
      triggerLabel={t("open")}
      title={t("title")}
      description={t("description")}
      confirmLabel={t("submit")}
      problems="students.errors"
      problemAction={reloadOnConflict([["staff", "students", student.id]])}
      schema={schema}
      extra={(form) => ({
        values: Object.fromEntries(
          attributes.map((item) => [item.key, new FormData(form).get(item.key) ?? ""]),
        ),
      })}
      fieldMap={(field) => {
        const match = /^values\.(\d+)\./.exec(field);
        return match ? sent.current[Number(match[1])] : field.split(".").pop();
      }}
      invalidate={[["staff", "students"]]}
      submit={(data, idempotencyKey) => {
        const filled = attributes.filter((item) => data.values[item.key]);
        sent.current = filled.map((item) => item.key);
        return unwrap(
          api.POST("/api/v1/students/{student_id}/details", {
            params: { path: { student_id: student.id } },
            headers: { "Idempotency-Key": idempotencyKey, "If-Match": `"${student.version}"` },
            body: {
              values: filled.map((item) => ({
                attribute_key: item.key,
                source: sourceFor(item, data.source),
                value: data.values[item.key] ?? "",
              })),
            },
          }),
        );
      }}
    >
      {(errors) => (
        <>
          <SelectField
            name="source"
            label={t("source")}
            error={errors.source}
            defaultValue="admission_register"
            options={SOURCES.map((value) => ({ value, label: ts(`sources.${value}`) }))}
          />
          {groups.map((group) => (
            <fieldset key={group.id} className="space-y-3">
              <legend className="text-sm font-semibold text-ink">{t(`groups.${group.id}`)}</legend>
              <div className="grid gap-4 sm:grid-cols-2">
                {group.attributes.map((item) => (
                  <ColumnField
                    key={item.key}
                    id={`fill-${item.key}`}
                    name={item.key}
                    label={label(item.key)}
                    attribute={item}
                    error={errors[item.key] ?? errors[`values.${item.key}`]}
                    {...(hidden && item.classification === "C3" ? { hint: t("hiddenHint") } : {})}
                  />
                ))}
              </div>
            </fieldset>
          ))}
        </>
      )}
    </FormDialog>
  );
}
