"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { DateField } from "@/components/form/DateField";
import { PickField } from "@/components/form/PickField";
import { useSchoolDays } from "@/features/school-calendar/days";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { useDateInput } from "@/lib/date-format";
import type { FieldErrors } from "@/lib/forms";
import { useAssignees, type Task } from "./data";

/**
 * The dialog's fields, mounted when it opens: the version and starting values are the ones
 * the user saw then, even if the list refreshes behind the dialog.
 */
export function EditFields({ task, errors }: { task: Task; errors: FieldErrors }) {
  const t = useTranslations("tasks");
  const e = useTranslations("tasks.edit");
  const dates = useDateInput();
  const assignees = useAssignees(true);
  const [opened] = useState(task);
  const owner = opened.owner;
  const active = assignees.status === "ready" ? assignees.data : [];
  const options = active.map((a) => ({ value: a.membership_id, label: a.display_name }));
  if (!options.some((option) => option.value === owner.membership_id)) {
    options.unshift({
      value: owner.membership_id,
      label: owner.display_name ? e("formerOwner", { name: owner.display_name }) : t("formerStaff"),
    });
  }
  const hint = dates.hint(opened.due_on);
  const schoolDays = useSchoolDays();

  return (
    <>
      <input type="hidden" name="version" value={opened.version} readOnly />
      <TextField
        name="title"
        label={e("taskTitle")}
        maxLength={200}
        autoComplete="off"
        defaultValue={opened.title}
        error={errors.title}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <PickField
          name="owner_membership_id"
          label={e("owner")}
          empty={e("chooseOwner")}
          defaultValue={owner.membership_id}
          error={errors.owner_membership_id}
          options={options}
        />
        <DateField
          name="due_on"
          label={e("dueOn")}
          hint={e("dueHint", hint)}
          defaultValue={opened.due_on}
          error={errors.due_on ? e("dueInvalid", hint) : undefined}
          {...schoolDays}
        />
      </div>
      <TextAreaField
        name="details"
        label={e("details")}
        rows={3}
        maxLength={2000}
        defaultValue={opened.details ?? ""}
        error={errors.details}
      />
    </>
  );
}
