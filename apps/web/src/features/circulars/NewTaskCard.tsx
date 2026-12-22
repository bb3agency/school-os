"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useEffect, useState, type FormEvent } from "react";
import { DateField } from "@/components/form/DateField";
import { PickField } from "@/components/form/PickField";
import { DialogCloseButton } from "@/components/ui/DialogCloseButton";
import { useSchoolDays } from "@/features/school-calendar/days";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary, type SummaryError } from "@/components/ui/ErrorSummary";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useDateInput } from "@/lib/date-format";
import { useIntentKey, zodErrorKeys } from "@/lib/forms";
import { translateOr } from "@/lib/i18n-dynamic";
import { KEYS, todayIst, useAssignees } from "./data";
import { taskSchema } from "./schemas";

const FIELD_IDS = {
  title: "new-task-title",
  owner_membership_id: "new-task-owner",
  due_on: "new-task-due",
  details: "new-task-details",
} as const;

/**
 * Add a task by hand (task.manage): title, owner, due date, details. The due date is typed in
 * the school's format, as in the edit dialog, and sent as `YYYY-MM-DD`. After a failed submit
 * an error summary at the top of the form links to each field (docs/17 §4.4).
 */
export function NewTaskCard({ onClose }: { onClose: () => void }) {
  const t = useTranslations("tasks.new");
  const tv = useTranslations("validation");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const assignees = useAssignees(true);
  const dates = useDateInput();
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState<unknown>(undefined);
  const [saved, setSaved] = useState(false);
  const [pending, setPending] = useState(false);
  const intent = useIntentKey();
  const schoolDays = useSchoolDays();
  // Opened from the page's button: the first box is where the typing goes on.
  useEffect(() => {
    document.getElementById(FIELD_IDS.title)?.focus();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form)) as Record<string, string>;
    const parsed = taskSchema.safeParse(values);
    setSaved(false);
    if (!parsed.success) {
      setErrors(zodErrorKeys(parsed.error));
      setAttempt((value) => value + 1);
      return;
    }
    setErrors({});
    setError(undefined);
    setPending(true);
    try {
      const { details, ...rest } = parsed.data;
      const body = { ...rest, ...(details ? { details } : {}) };
      await unwrap(
        api.POST("/api/v1/tasks", {
          // The same key when the same task is tried again after a lost answer (WD-02).
          headers: { "Idempotency-Key": intent.next(body) },
          body,
        }),
      );
      intent.succeeded();
      form.reset();
      setSaved(true);
      await queryClient.invalidateQueries({ queryKey: KEYS.tasks });
    } catch (failure) {
      intent.failed(failure);
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  const fieldError = (name: string) =>
    errors[name] ? translateOr(tv, errors[name] ?? "invalid", "invalid") : undefined;
  const options = assignees.status === "ready" ? assignees.data : [];
  const hint = dates.hint(todayIst());
  const dueError = errors.due_on ? t("dueInvalid", hint) : undefined;
  const summary: SummaryError[] = (
    [
      ["title", fieldError("title")],
      ["owner_membership_id", fieldError("owner_membership_id")],
      ["due_on", dueError],
      ["details", fieldError("details")],
    ] as const
  ).flatMap(([name, message]) => (message ? [{ fieldId: FIELD_IDS[name], message }] : []));

  return (
    <div id="new-task" className="scroll-mt-20">
      <Card
        title={t("title")}
        description={t("description")}
        actions={<DialogCloseButton label={t("close")} onClick={onClose} />}
      >
        <form onSubmit={(event) => void submit(event)} noValidate className="space-y-3">
          <ErrorSummary errors={summary} attempt={attempt} />
          <div className="grid gap-3 md:grid-cols-3">
            <TextField
              id={FIELD_IDS.title}
              name="title"
              label={t("taskTitle")}
              maxLength={200}
              error={fieldError("title")}
              className="min-w-0"
            />
            <PickField
              id={FIELD_IDS.owner_membership_id}
              name="owner_membership_id"
              label={t("owner")}
              empty={t("chooseOwner")}
              error={fieldError("owner_membership_id")}
              options={options.map((a) => ({ value: a.membership_id, label: a.display_name }))}
              className="min-w-0"
            />
            <DateField
              id={FIELD_IDS.due_on}
              name="due_on"
              label={t("dueOn")}
              hint={t("dueHint", hint)}
              error={dueError}
              className="min-w-0"
              {...schoolDays}
            />
          </div>
          <TextAreaField
            id={FIELD_IDS.details}
            name="details"
            label={t("details")}
            rows={2}
            maxLength={2000}
            error={fieldError("details")}
          />
          <Button type="submit" disabled={pending} aria-disabled={pending || undefined}>
            {t("submit")}
          </Button>
          {saved ? (
            <Alert tone="success" live>
              {t("saved")}
            </Alert>
          ) : null}
          <ApiErrorAlert error={error} namespace="tasks" />
        </form>
      </Card>
    </div>
  );
}
