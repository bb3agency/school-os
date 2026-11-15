"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import { Link, useRouter } from "@/i18n/navigation";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formList } from "@/lib/forms";
import { formatDate } from "@/lib/format";
import * as z from "@/lib/zod";
import {
  STAFF_KEYS,
  STAFF_PERM,
  fetchRegister,
  fetchTrainings,
  recordTraining,
  trainingBody,
  trainingSchema,
  type Training,
  type Trainings,
} from "./data";
import { Loading, NoPermission, QueryGate, StaffHeader, StaffTabs } from "./parts";

const dialogSchema = trainingSchema.extend({ staff_ids: z.array(z.string()).max(500) });

/** Log a training with who attended from the register (FR-STF-022). */
function TrainingDialog({ topics, onClose }: { topics: Trainings["topics"]; onClose: () => void }) {
  const t = useTranslations("staffRegister.trainings");
  const api = useBffClient("staff");
  const router = useRouter();
  const can = useStaffCan();
  const [topic, setTopic] = useState("child_protection");
  const people = useQuery({
    queryKey: STAFF_KEYS.register,
    queryFn: () => fetchRegister(api),
    retry: false,
  });
  const policies = useQuery({
    queryKey: ["staff", "compliance", "policies"],
    queryFn: () => unwrap(api.GET("/api/v1/compliance/policies")),
    enabled: topic === "policy_briefing" && can("compliance.read"),
    retry: false,
  });
  const working = (people.data?.items ?? []).filter((p) => p.working);
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("recordTitle")}
      description={t("recordDescription")}
      confirmLabel={t("record")}
      schema={dialogSchema}
      extra={(form) => ({ staff_ids: formList(form, "staff_ids") })}
      invalidate={[STAFF_KEYS.all]}
      errorNamespace="staffRegister"
      errorSummary
      submit={(data, key) => recordTraining(api, trainingBody(data, data.staff_ids), key)}
      onSuccess={(saved) => {
        onClose();
        router.push(`/staff-register/trainings/${saved.id}`);
      }}
    >
      {(errors) => (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField
              label={t("topic")}
              name="topic"
              value={topic}
              onChange={(event) => setTopic(event.target.value)}
              options={topics.map((o) => ({ value: o.value, label: o.label }))}
              error={errors.topic}
            />
            <TextField
              label={t("heldOn")}
              name="held_on"
              type="date"
              error={errors.held_on}
              required
            />
            {topic === "other" ? (
              <TextField
                label={t("label")}
                name="label"
                maxLength={120}
                error={errors.label}
                required
              />
            ) : null}
            {topic === "policy_briefing" ? (
              <SelectField
                label={t("policy")}
                hint={t("policyHint")}
                name="policy_id"
                placeholder={t("choosePolicy")}
                options={(policies.data?.items ?? [])
                  .filter((p) => p.status === "active")
                  .map((p) => ({ value: p.id, label: p.title }))}
                error={errors.policy_id}
              />
            ) : null}
            <TextField
              label={t("provider")}
              hint={t("providerHint")}
              name="provider"
              maxLength={120}
              error={errors.provider}
              required
            />
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-semibold text-ink">{t("attendees")}</legend>
            <p className="text-sm text-ink-muted">
              {people.isPending ? t("loadingPeople") : t("attendeesHint")}
            </p>
            <div className="grid max-h-56 gap-2 overflow-y-auto sm:grid-cols-2">
              {working.map((p) => (
                <label key={p.id} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    name="staff_ids"
                    value={p.id}
                    className="size-4 accent-primary"
                  />
                  <span className="break-words">
                    {p.full_name}
                    <span className="text-ink-muted"> · {p.designation}</span>
                  </span>
                </label>
              ))}
            </div>
            {errors.staff_ids ? (
              <p className="text-sm text-danger-ink" role="alert">
                {errors.staff_ids}
              </p>
            ) : null}
          </fieldset>
        </div>
      )}
    </ActionDialog>
  );
}

/**
 * Staff trainings (FC-04; FR-STF-021, FR-STF-039): child protection, POCSO awareness, first
 * aid, fire safety, policy briefings and the wellbeing topics, with how many register people
 * attended. Wellbeing topics count for the Supreme Court guidelines checklist.
 */
export function TrainingsScreen() {
  const t = useTranslations("staffRegister.trainings");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(STAFF_PERM.read);
  const [recording, setRecording] = useState(false);
  const trainings = useQuery({
    queryKey: STAFF_KEYS.trainings,
    queryFn: () => fetchTrainings(api),
    enabled: allowed,
    retry: false,
  });
  const header = (
    <StaffHeader
      title={t("title")}
      description={t("description")}
      crumbs={[{ label: t("title") }]}
      actions={
        trainings.data?.can_manage ? (
          <Button variant="primary" onClick={() => setRecording(true)}>
            {t("record")}
          </Button>
        ) : undefined
      }
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <Loading />
      </div>
    );
  }
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <NoPermission />
      </div>
    );
  }
  const gate = QueryGate({ query: trainings });
  if (gate || !trainings.data) {
    return (
      <div className="space-y-5">
        {header}
        {gate}
      </div>
    );
  }
  const data = trainings.data;
  const columns: ColumnV2<Training>[] = [
    {
      key: "topic",
      stack: "title",
      header: t("colTopic"),
      cell: (r) => (
        <Link
          href={`/staff-register/trainings/${r.id}`}
          className="font-semibold break-words text-primary underline-offset-4 hover:underline"
        >
          {r.label ?? r.topic_label}
        </Link>
      ),
    },
    {
      key: "held",
      header: t("colHeldOn"),
      cell: (r) => <span className="num text-sm whitespace-nowrap">{formatDate(r.held_on)}</span>,
    },
    {
      key: "provider",
      header: t("colProvider"),
      cell: (r) => <span className="break-words">{r.provider}</span>,
    },
    {
      key: "attendees",
      header: t("colAttendees"),
      numeric: true,
      cell: (r) => <span className="num">{r.attendees}</span>,
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (r) =>
        r.status === "removed" ? (
          <Pill variant="tag">{t("removed")}</Pill>
        ) : r.counts_for_wellbeing ? (
          <Pill variant="progress">{t("wellbeing")}</Pill>
        ) : null,
    },
  ];
  return (
    <div className="space-y-5">
      {header}
      <StaffTabs active="trainings" />
      <DataTableV2
        id="staff-trainings"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={{ status: "ready", data: data.items }}
        rowKey={(r) => r.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      {recording ? (
        <TrainingDialog topics={data.topics} onClose={() => setRecording(false)} />
      ) : null}
    </div>
  );
}
