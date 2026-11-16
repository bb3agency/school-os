"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import { istLocalInput } from "@/features/breaches/schema";
import { useApiQuery } from "@/lib/bff/query";
import { formatDateTime } from "@/lib/format";
import { translateOr } from "@/lib/i18n-dynamic";
import { DRILL_KEYS, MANUAL_STEPS, drillReport, drillStepSchema, useDrillsCall } from "./data";

/**
 * The drill report on a drill incident's page (F11-E; FR-PLT-094..096, FR-PLT-099): every step
 * with its time, and the minutes from T0 (or the second confirmation) to each deadline against
 * the targets of `drills.yaml`, the CERT-In report at T0 + 6 h included. Operators with
 * `platform.incidents.manage` record the hand-kept steps (also on a closed drill: the postmortem
 * comes after the close).
 */
export function DrillReportCard({ incidentId, manage }: { incidentId: string; manage: boolean }) {
  const t = useTranslations("platform.drills");
  const tc = useTranslations("common");
  const call = useDrillsCall();
  const [now] = useState(() => istLocalInput());
  const report = useApiQuery(DRILL_KEYS.report(incidentId), () =>
    call("GET", `/incidents/${encodeURIComponent(incidentId)}/drill-report`, drillReport),
  );
  if (report.status !== "ready") {
    return report.status === "loading" ? null : (
      <Alert tone="danger" title={t("loadErrorTitle")}>
        {t("loadErrorBody")}
      </Alert>
    );
  }
  const data = report.data;
  const recorded = new Set(data.steps.map((s) => s.step));
  const open = MANUAL_STEPS.filter((step) => !recorded.has(step));
  return (
    <Card
      title={t("reportTitle")}
      description={t("reportDescription")}
      actions={
        manage && open.length ? (
          <ActionDialog
            triggerLabel={t("recordStep")}
            triggerVariant="secondary"
            title={t("recordStepTitle")}
            confirmLabel={t("recordStep")}
            stepUp
            schema={drillStepSchema}
            invalidate={[DRILL_KEYS.report(incidentId)]}
            errorNamespace="platform.incidents"
            submit={(body) =>
              call(
                "POST",
                `/incidents/${encodeURIComponent(incidentId)}/drill-steps`,
                drillReport,
                {
                  body,
                },
              )
            }
          >
            {(errors) => (
              <>
                <SelectField
                  name="step"
                  label={t("stepLabel")}
                  error={errors.step}
                  defaultValue=""
                  placeholder={tc("chooseOne")}
                  options={open.map((value) => ({ value, label: t(`steps.${value}`) }))}
                />
                <TextField
                  name="at"
                  type="datetime-local"
                  label={t("stepAt")}
                  error={errors.at}
                  defaultValue={now}
                  max={now}
                  className="max-w-xs"
                />
              </>
            )}
          </ActionDialog>
        ) : undefined
      }
    >
      <div className="space-y-4">
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <Pill variant={data.passed ? "done" : "review"} size="sm">
            {data.passed ? t("reportPassed") : t("reportNotPassed")}
          </Pill>
          <span className="num">
            {t("targetsMet", { met: data.targets_met, total: data.targets_total })}
          </span>
          <span className="num">
            {t("certInDue", { when: formatDateTime(data.cert_in_due_at) ?? "" })}
          </span>
        </p>
        {data.cert_in_contact_designated ? null : (
          <Alert tone="warning" title={t("contactNoneTitle")}>
            {t("contactNoneBody")}
          </Alert>
        )}
        <table className="w-full text-sm">
          <caption className="sr-only">{t("targetsCaption")}</caption>
          <thead>
            <tr className="text-left">
              <th scope="col">{t("colStep")}</th>
              <th scope="col">{t("colFrom")}</th>
              <th scope="col" className="text-right">
                {t("colTarget")}
              </th>
              <th scope="col" className="text-right">
                {t("colAchieved")}
              </th>
              <th scope="col">{t("colMet")}</th>
            </tr>
          </thead>
          <tbody>
            {data.targets.map((target) => (
              <tr key={target.step}>
                <th scope="row" className="font-normal">
                  {translateOr(t, `steps.${target.step}`, "stepUnknown")}
                </th>
                <td>{t(`clocks.${target.from_clock}`)}</td>
                <td className="num text-right">{target.target_minutes}</td>
                <td className="num text-right">{target.achieved_minutes ?? "—"}</td>
                <td>
                  {target.met === null ? (
                    t("notReached")
                  ) : (
                    <Pill variant={target.met ? "done" : "negative"} size="sm">
                      {target.met ? t("met") : t("missed")}
                    </Pill>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <ol className="space-y-1 text-sm">
          {data.steps.map((step) => (
            <li key={step.step} className="num">
              {t("timelineLine", {
                when: formatDateTime(step.at) ?? "",
                minutes: step.minutes_from_t0,
                step: translateOr(t, `steps.${step.step}`, "stepUnknown"),
                source: t(`sources.${step.source}`),
              })}
            </li>
          ))}
        </ol>
      </div>
    </Card>
  );
}
