"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState, type FormEvent } from "react";
import { DateField } from "@/components/form/DateField";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { FoldCard } from "@/components/ui/FoldCard";
import { TextField } from "@/components/ui/Input";
import { useSchoolDays } from "@/features/school-calendar/days";
import { isTransientError, unwrap, useBffClient } from "@/lib/bff/query";
import { useIntentKey, zodErrorKeys } from "@/lib/forms";
import { translateOr } from "@/lib/i18n-dynamic";
import { KEYS, todayIst } from "./data";
import { examSchema } from "./schemas";
import { ProblemList } from "./parts";

/** Add an exam to the current year (exam.manage; FR-MRK-001). */
export function NewExamCard({ onCreated }: { onCreated: (id: string) => void }) {
  const t = useTranslations("marks.newExam");
  const tv = useTranslations("validation");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(undefined);
  const [pending, setPending] = useState(false);
  // FR-DDA-187: "Add" pressed again after a lost answer is the same exam, not a second try
  // the school refuses as "name already used".
  const intent = useIntentKey();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const parsed = examSchema.safeParse(Object.fromEntries(new FormData(form)));
    if (!parsed.success) {
      setErrors(zodErrorKeys(parsed.error));
      return;
    }
    setErrors({});
    setError(undefined);
    setPending(true);
    try {
      const exam = await unwrap(
        api.POST("/api/v1/exams", {
          headers: { "Idempotency-Key": intent.next(parsed.data) },
          body: parsed.data,
        }),
      );
      intent.succeeded();
      form.reset();
      await queryClient.invalidateQueries({ queryKey: KEYS.exams });
      onCreated(exam.id);
    } catch (failure) {
      intent.failed(failure);
      // The answer may have been lost after the school saved: show what it has.
      if (isTransientError(failure)) {
        void queryClient.invalidateQueries({ queryKey: KEYS.exams });
      }
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  const schoolDays = useSchoolDays();
  const fieldError = (name: string) =>
    errors[name] ? translateOr(tv, errors[name] ?? "invalid", "invalid") : undefined;
  return (
    // Once or twice a term, on a page teachers open for something else.
    <FoldCard title={t("title")} description={t("description")}>
      <form onSubmit={(event) => void submit(event)} noValidate className="space-y-3">
        <div className="grid gap-3 md:grid-cols-2">
          <TextField name="name" label={t("name")} maxLength={80} error={fieldError("name")} />
          <DateField
            name="held_on"
            label={t("heldOn")}
            defaultValue={todayIst()}
            error={fieldError("held_on")}
            {...schoolDays}
          />
        </div>
        <Button
          type="submit"
          variant="secondary"
          disabled={pending}
          aria-disabled={pending || undefined}
        >
          {t("submit")}
        </Button>
        <ApiErrorAlert error={error} fieldTexts={false} />
        <ProblemList error={error} />
      </form>
    </FoldCard>
  );
}
