"use client";

import { useTranslations } from "next-intl";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { DateField } from "@/components/form/DateField";
import { TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import { useBffClient } from "@/lib/bff/query";
import { formList } from "@/lib/forms";
import {
  CATEGORIES,
  STAFF_KEYS,
  addPerson,
  personBody,
  updatePerson,
  type Catalogue,
  type Person,
} from "./data";
import { personSchema } from "./schemas";

/**
 * Add a person to the register, or correct one (FR-STF-004, FR-STF-005). The UDISE+ teacher
 * fields sit in their own group; a correction keeps the stored phone unless a new one is typed
 * or "Remove the phone" is ticked. Names and numbers travel in the body only.
 */
export function PersonDialog({
  catalogue,
  logins,
  person,
  onClose,
  onSaved,
}: {
  catalogue: Catalogue;
  logins: readonly { membership_id: string; display_name: string }[];
  person?: Person;
  onClose: () => void;
  onSaved?: (person: Person) => void;
}) {
  const t = useTranslations("staffRegister.form");
  const tc = useTranslations("staffRegister.category");
  const api = useBffClient("staff");
  const editing = person !== undefined;
  const loginOptions = [
    ...(person?.login
      ? [
          {
            value: person.login.membership_id,
            label: person.login.display_name ?? t("loginUnknown"),
          },
        ]
      : []),
    ...logins.map((l) => ({ value: l.membership_id, label: l.display_name })),
  ];
  const levels = new Set(person?.teaching_levels ?? []);
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={editing ? t("editTitle") : t("addTitle")}
      description={t("description")}
      confirmLabel={editing ? t("save") : t("add")}
      schema={personSchema}
      invalidate={[STAFF_KEYS.all]}
      errorNamespace="staffRegister"
      errorSummary
      unsavedStatus={editing}
      extra={(form) => ({ teaching_levels: formList(form, "teaching_levels") })}
      submit={(data, key) => {
        const body = personBody(data, editing);
        return person ? updatePerson(api, person, body) : addPerson(api, body, key);
      }}
      onSuccess={(saved) => {
        onSaved?.(saved);
        onClose();
      }}
    >
      {(errors) => (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField
              label={t("name")}
              name="full_name"
              maxLength={120}
              defaultValue={person?.full_name ?? ""}
              error={errors.full_name}
              required
            />
            <TextField
              label={t("designation")}
              hint={t("designationHint")}
              name="designation"
              maxLength={80}
              defaultValue={person?.designation ?? ""}
              error={errors.designation}
              required
            />
            <SelectField
              label={t("category")}
              name="category"
              defaultValue={person?.category ?? "teaching"}
              options={CATEGORIES.map((c) => ({ value: c, label: tc(c) }))}
              error={errors.category}
            />
            <SelectField
              label={t("appointment")}
              name="appointment_type"
              defaultValue={person?.appointment_type ?? ""}
              placeholder={t("notRecorded")}
              options={catalogue.appointment_types}
              error={errors.appointment_type}
            />
            <DateField
              label={t("joinedOn")}
              name="joined_on"
              defaultValue={person?.joined_on ?? ""}
              error={errors.joined_on}
            />
            <DateField
              label={t("leftOn")}
              hint={t("leftOnHint")}
              name="left_on"
              defaultValue={person?.left_on ?? ""}
              error={errors.left_on}
            />
            <TextField
              label={t("phone")}
              hint={
                person?.phone_last4 ? t("phoneKeep", { last4: person.phone_last4 }) : t("phoneHint")
              }
              name="phone"
              type="tel"
              inputMode="tel"
              autoComplete="off"
              maxLength={20}
              error={errors.phone}
            />
            <SelectField
              label={t("login")}
              hint={t("loginHint")}
              name="membership_id"
              defaultValue={person?.login?.membership_id ?? ""}
              placeholder={t("noLogin")}
              options={loginOptions}
              error={errors.membership_id}
            />
          </div>
          {person?.phone_last4 ? (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" name="remove_phone" className="size-4 accent-primary" />
              <span>{t("removePhone")}</span>
            </label>
          ) : null}
          <div className="flex items-start gap-2 text-sm">
            <input
              id="staff-works-with-children"
              type="checkbox"
              name="works_with_children"
              defaultChecked={person?.works_with_children ?? true}
              aria-describedby="staff-works-with-children-hint"
              className="mt-0.5 size-4 accent-primary"
            />
            <div>
              <label htmlFor="staff-works-with-children" className="font-semibold text-ink">
                {t("withChildren")}
              </label>
              <p id="staff-works-with-children-hint" className="text-ink-muted">
                {t("withChildrenHint")}
              </p>
            </div>
          </div>
          <fieldset className="space-y-3 border-t border-line pt-4">
            <legend className="text-sm font-semibold text-ink">{t("udiseTitle")}</legend>
            <p className="text-sm text-ink-muted">{t("udiseHint")}</p>
            <div className="grid gap-4 sm:grid-cols-2">
              <SelectField
                label={t("gender")}
                name="gender"
                defaultValue={person?.gender ?? ""}
                placeholder={t("notRecorded")}
                options={catalogue.genders}
                error={errors.gender}
              />
              <DateField
                label={t("dateOfBirth")}
                name="date_of_birth"
                defaultValue={person?.date_of_birth ?? ""}
                error={errors.date_of_birth}
              />
              <SelectField
                label={t("academic")}
                name="academic_qualification"
                defaultValue={person?.academic_qualification ?? ""}
                placeholder={t("notRecorded")}
                options={catalogue.academic_qualifications}
                error={errors.academic_qualification}
              />
              <SelectField
                label={t("professional")}
                name="professional_qualification"
                defaultValue={person?.professional_qualification ?? ""}
                placeholder={t("notRecorded")}
                options={catalogue.professional_qualifications}
                error={errors.professional_qualification}
              />
            </div>
            <div className="space-y-2">
              <p className="text-sm font-semibold text-ink">{t("levels")}</p>
              <div className="grid gap-2 sm:grid-cols-3">
                {catalogue.teaching_levels.map((level) => (
                  <label key={level.value} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      name="teaching_levels"
                      value={level.value}
                      defaultChecked={levels.has(level.value)}
                      className="size-4 accent-primary"
                    />
                    <span>{level.label}</span>
                  </label>
                ))}
              </div>
            </div>
            <TextField
              label={t("subjects")}
              hint={t("subjectsHint")}
              name="subjects"
              maxLength={400}
              defaultValue={(person?.subjects ?? []).join(", ")}
              error={errors.subjects}
            />
          </fieldset>
          <p className="text-sm text-ink-muted">{t("notPayroll")}</p>
        </div>
      )}
    </ActionDialog>
  );
}
