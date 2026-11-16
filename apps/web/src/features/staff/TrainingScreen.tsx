"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import {
  STAFF_KEYS,
  STAFF_PERM,
  attendanceChanged,
  fetchRegister,
  fetchTraining,
  removeTraining,
  saveAttendance,
  type TrainingDetail,
} from "./data";
import { NoPermission, QueryGate, StaffHeader } from "./parts";

/**
 * One training (FR-STF-023, FR-STF-024): tick who attended from the register (working people,
 * with and without a login) and save; a training logged by mistake can be removed.
 */
export function TrainingScreen({ trainingId }: { trainingId: string }) {
  const t = useTranslations("staffRegister.training");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const allowed = can(STAFF_PERM.read);
  const training = useQuery({
    queryKey: STAFF_KEYS.training(trainingId),
    queryFn: () => fetchTraining(api, trainingId),
    enabled: allowed,
    retry: false,
  });
  if (!allowed) {
    return (
      <div className="space-y-5">
        <StaffHeader title={t("title")} crumbs={[{ label: t("title") }]} />
        <NoPermission />
      </div>
    );
  }
  const gate = QueryGate({ query: training });
  if (gate || !training.data) {
    return (
      <div className="space-y-5">
        <StaffHeader title={t("title")} crumbs={[{ label: t("title") }]} />
        {gate}
      </div>
    );
  }
  return <TrainingBody key={training.data.version} training={training.data} />;
}

function TrainingBody({ training }: { training: TrainingDetail }) {
  const t = useTranslations("staffRegister.training");
  const tt = useTranslations("staffRegister.trainings");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const manage = can(STAFF_PERM.manage) && training.status === "recorded";
  const saved = training.attendee_list.map((p) => p.id);
  const [ticked, setTicked] = useState<Set<string>>(() => new Set(saved));
  const people = useQuery({
    queryKey: STAFF_KEYS.register,
    queryFn: () => fetchRegister(api),
    enabled: manage,
    retry: false,
  });
  const save = useApiMutation(() => saveAttendance(api, training, [...ticked]), {
    invalidate: [STAFF_KEYS.all],
  });
  const remove = useApiMutation(() => removeTraining(api, training), {
    invalidate: [STAFF_KEYS.all],
  });
  const title = training.label ?? training.topic_label;
  const roster = manage
    ? (people.data?.items ?? []).filter((p) => p.working || ticked.has(p.id))
    : training.attendee_list;
  const changed = attendanceChanged(saved, ticked);
  function toggle(id: string, on: boolean) {
    setTicked((current) => {
      const next = new Set(current);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  }
  return (
    <div className="space-y-5">
      <StaffHeader
        title={title}
        description={t("meta", {
          date: formatDate(training.held_on) ?? "",
          provider: training.provider,
        })}
        crumbs={[{ label: tt("title"), href: "/staff-register/trainings" }, { label: title }]}
        actions={
          manage ? (
            <Button
              variant="ghost"
              onClick={() => remove.mutate(undefined)}
              disabled={remove.isPending}
            >
              {t("remove")}
            </Button>
          ) : undefined
        }
      />
      {training.status === "removed" ? (
        <Alert tone="info" title={t("removedTitle")}>
          {t("removedBody")}
        </Alert>
      ) : null}
      {training.counts_for_wellbeing ? (
        <p className="text-sm text-ink-muted">{t("wellbeingNote")}</p>
      ) : null}
      <Card title={t("attendanceTitle", { count: ticked.size })} description={t("attendanceHint")}>
        {roster.length === 0 ? (
          <p className="text-sm text-ink-muted">{t("nobody")}</p>
        ) : (
          <ul className="grid gap-2 sm:grid-cols-2">
            {roster.map((p) => (
              <li key={p.id}>
                {manage ? (
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={ticked.has(p.id)}
                      onChange={(event) => toggle(p.id, event.target.checked)}
                      className="size-4 accent-primary"
                    />
                    <span className="break-words">
                      {p.full_name}
                      <span className="text-ink-muted"> · {p.designation}</span>
                    </span>
                  </label>
                ) : (
                  <span className="text-sm break-words">
                    {p.full_name}
                    <span className="text-ink-muted"> · {p.designation}</span>
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        {manage ? (
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <Button
              variant="primary"
              onClick={() => save.mutate(undefined)}
              disabled={!changed || save.isPending}
            >
              {t("save")}
            </Button>
            <span className="text-sm text-ink-muted" aria-live="polite">
              {changed ? t("notSaved") : t("noChanges")}
            </span>
          </div>
        ) : null}
        <ApiErrorAlert
          error={save.error ?? remove.error}
          namespace="staffRegister"
          className="mt-3"
        />
      </Card>
    </div>
  );
}
