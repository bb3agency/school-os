"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { DateField } from "@/components/form/DateField";
import { PickField } from "@/components/form/PickField";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { Link } from "@/i18n/navigation";
import { useSchoolDays } from "@/features/school-calendar/days";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { useDateInput } from "@/lib/date-format";
import { formatDate } from "@/lib/format";
import { useApiForm } from "@/lib/forms";
import {
  dueState,
  KEYS,
  TASK_ALL,
  TASK_MANAGE,
  TASK_READ,
  todayIst,
  useAssignees,
  type CircularDetail,
  type Task,
} from "./data";
import { confirmSchema } from "./schemas";
import { DuePill, LoadGate, TaskStatusPill } from "./parts";

/** The tasks of one circular the person may see: every one, or their own. */
function useCircularTasks(documentId: string) {
  const api = useBffClient("staff");
  const can = useStaffCan();
  const view = can(TASK_ALL) ? "all" : "mine";
  return useApiQuery<readonly Task[]>(
    [...KEYS.tasks, "circular", documentId, view],
    async () => {
      const of = (status?: "done") =>
        unwrap(
          api.GET("/api/v1/tasks", {
            params: {
              query: { view, document_id: documentId, limit: 50, ...(status ? { status } : {}) },
            },
          }),
        );
      const [open, done] = await Promise.all([of(), of("done")]);
      return [...open.data, ...done.data];
    },
    { enabled: can(TASK_READ) },
  );
}

/**
 * Who acts on a circular and by when (FR-FIT-128): its tasks, and for those who give out work the
 * three boxes to give it to someone. Nothing here comes from the AI: a photo from WhatsApp is dealt
 * with the same way as a typed PDF.
 */
export function GiveCard({
  circular,
  taskFailed = false,
}: {
  circular: CircularDetail;
  /** Just added with a person chosen, but their task could not be made. */
  taskFailed?: boolean;
}) {
  const t = useTranslations("circulars");
  const can = useStaffCan();
  const manager = can(TASK_MANAGE);
  const tasks = useCircularTasks(circular.document_id);
  const given = tasks.status === "ready" ? tasks.data : [];
  const [saved, setSaved] = useState(false);
  const [adding, setAdding] = useState(false);
  const today = todayIst();
  // FR-DDA-379: a list that did not load is not "given to nobody".
  if (tasks.status === "error") {
    return (
      <Card title={t("giveTitle")}>
        <LoadGate data={tasks}>{() => null}</LoadGate>
      </Card>
    );
  }
  if (!manager && given.length === 0) return null;
  const open = manager && tasks.status !== "loading" && (given.length === 0 || adding);
  return (
    <Card title={t("giveTitle")} {...(manager ? { description: t("giveBody") } : {})}>
      <div className="space-y-4">
        {taskFailed && given.length === 0 && !saved ? (
          <Alert tone="warning" live>
            {t("giveFailed")}
          </Alert>
        ) : null}
        {given.length > 0 ? (
          <ul className="divide-y divide-border">
            {given.map((task) => (
              <li key={task.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                <span className="font-semibold text-ink">
                  {task.owner.display_name ?? t("formerStaff")}
                </span>
                <span className="min-w-0 flex-1 basis-40 break-words text-sm text-ink-muted">
                  {task.title}
                </span>
                <span className="num text-sm text-ink-muted">
                  {t("givenBy", { date: formatDate(task.due_on) ?? "" })}
                </span>
                {task.status === "done" ? (
                  <TaskStatusPill status={task.status} />
                ) : (
                  <DuePill state={dueState(task, today)} />
                )}
              </li>
            ))}
          </ul>
        ) : null}
        {saved ? (
          <Alert tone="success" live>
            {t("giveSaved")}
          </Alert>
        ) : null}
        {open ? (
          <GiveForm
            circular={circular}
            onSaved={() => {
              setSaved(true);
              setAdding(false);
            }}
          />
        ) : manager && given.length > 0 ? (
          <div className="flex flex-wrap items-center gap-3">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setSaved(false);
                setAdding(true);
              }}
            >
              {t("giveAdd")}
            </Button>
            <Link href="/tasks" className="text-sm text-primary underline underline-offset-4">
              {t("suggestion.openTasks")}
            </Link>
          </div>
        ) : null}
      </div>
    </Card>
  );
}

function GiveForm({ circular, onSaved }: { circular: CircularDetail; onSaved: () => void }) {
  const t = useTranslations("circulars");
  const ts = useTranslations("circulars.suggestion");
  const api = useBffClient("staff");
  const assignees = useAssignees(true);
  const dates = useDateInput();
  const schoolDays = useSchoolDays();
  const hint = dates.hint(todayIst());
  const form = useApiForm({
    schema: confirmSchema,
    invalidate: [KEYS.circulars, KEYS.tasks],
    submit: (data, key) =>
      unwrap(
        api.POST("/api/v1/tasks", {
          headers: { "Idempotency-Key": key },
          body: { ...data, document_id: circular.document_id },
        }),
      ),
    onSuccess: onSaved,
  });
  const staff = assignees.status === "ready" ? assignees.data : [];
  return (
    <form noValidate onSubmit={form.onSubmit} className="space-y-3">
      <div className="grid gap-3 md:grid-cols-3">
        <PickField
          name="owner_membership_id"
          label={t("givePerson")}
          empty={ts("chooseOwner")}
          error={form.errors.owner_membership_id}
          options={staff.map((a) => ({ value: a.membership_id, label: a.display_name }))}
          className="min-w-0"
        />
        <DateField
          name="due_on"
          label={ts("dueOn")}
          hint={ts("dueHint", hint)}
          error={form.errors.due_on ? ts("dueInvalid", hint) : undefined}
          className="min-w-0"
          {...schoolDays}
        />
        <TextField
          name="title"
          label={ts("taskTitle")}
          // Whoever gets the task may not be able to open a restricted circular: then not even
          // its title goes into the task by itself (DL-08).
          defaultValue={circular.whole_school ? circular.title : ts("defaultTaskTitle")}
          maxLength={200}
          error={form.errors.title}
          className="min-w-0"
        />
      </div>
      <Button type="submit" disabled={form.pending} aria-disabled={form.pending || undefined}>
        {t("giveAdd")}
      </Button>
      <ApiErrorAlert error={form.error} namespace="circulars" />
    </form>
  );
}
