"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextAreaField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { text } from "@/lib/validation";
import * as z from "@/lib/zod";
import { DQ_WRITE_INVALIDATES } from "./data";
import { isUnresolved, MAX_TOGETHER, type Finding } from "./types";

const waiveSchema = z.object({ reason: text(1000, 3) });
const resolveSchema = z.object({ note: text(1000, 1) });
const REASONS = ["surname", "spelling", "initials", "age"] as const;

/** What happened, with the ones someone else changed meanwhile. */
function Result({
  result,
  close,
}: {
  result: { done: number; skipped: number };
  close: () => void;
}) {
  const t = useTranslations("findings.together");
  const tc = useTranslations("common");
  return (
    <>
      <Alert tone={result.skipped > 0 ? "warning" : "success"} title={t("doneTitle")}>
        <p>{t("done", { count: result.done })}</p>
        {result.skipped > 0 ? <p>{t("skipped", { count: result.skipped })}</p> : null}
      </Alert>
      <div className="flex justify-end">
        <Button variant="secondary" onClick={close}>
          {tc("close")}
        </Button>
      </div>
    </>
  );
}

/**
 * Accept or resolve the selected warnings with one reason (FR-FIT-065): a clerk with 40 children
 * whose Aadhaar leaves out the surname decides once, not 40 times. Blockers are never selectable;
 * the API refuses them too. Each finding keeps its own entry in the audit log.
 */
export function DecideTogether({
  selected,
  onDone,
}: {
  selected: readonly Finding[];
  onDone: () => void;
}) {
  const t = useTranslations("findings.together");
  const td = useTranslations("findings.detail");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const [usual, setUsual] = useState("");
  const rows = selected.filter((row) => isUnresolved(row.status)).slice(0, MAX_TOGETHER);
  const items = rows.map((row) => ({ id: row.id, version: row.version }));
  const none = items.length === 0;
  return (
    <>
      {can("dq.findings.waive") ? (
        <ActionDialog
          triggerLabel={t("accept")}
          triggerVariant="primary"
          triggerSize="sm"
          triggerDisabled={none}
          title={t("acceptTitle", { count: items.length })}
          description={t("acceptBody")}
          confirmLabel={t("accept")}
          consequence={td("waiveConsequence")}
          stepUp
          schema={waiveSchema}
          invalidate={DQ_WRITE_INVALIDATES}
          errorNamespace="findings"
          submit={(input) =>
            unwrap(api.POST("/api/v1/dq/findings/waive", { body: { items, ...input } }))
          }
          renderResult={(result, close) => (
            <Result
              result={result}
              close={() => {
                close();
                onDone();
              }}
            />
          )}
        >
          {(errors) => (
            <>
              <SelectField
                name="usual"
                label={t("usual")}
                hint={t("usualHint")}
                value={usual}
                onChange={(event) => setUsual(event.target.value)}
                options={[
                  { value: "", label: t("usualNone") },
                  ...REASONS.map((key) => ({ value: key, label: t(`reasons.${key}`) })),
                ]}
              />
              <TextAreaField
                // A chosen reason starts the box again with its words; they can be changed.
                key={usual}
                name="reason"
                label={td("waiveReason")}
                hint={td("waiveReasonHint")}
                error={errors.reason}
                defaultValue={usual ? t(`reasons.${usual as (typeof REASONS)[number]}`) : ""}
                maxLength={1000}
                rows={3}
              />
            </>
          )}
        </ActionDialog>
      ) : null}
      {can("dq.findings.resolve") ? (
        <ActionDialog
          triggerLabel={t("resolve")}
          triggerVariant="secondary"
          triggerSize="sm"
          triggerDisabled={none}
          title={t("resolveTitle", { count: items.length })}
          description={t("resolveBody")}
          confirmLabel={t("resolve")}
          consequence={td("resolveConsequence")}
          schema={resolveSchema}
          invalidate={DQ_WRITE_INVALIDATES}
          errorNamespace="findings"
          submit={(input) =>
            unwrap(api.POST("/api/v1/dq/findings/resolve", { body: { items, ...input } }))
          }
          renderResult={(result, close) => (
            <Result
              result={result}
              close={() => {
                close();
                onDone();
              }}
            />
          )}
        >
          {(errors) => (
            <TextAreaField
              name="note"
              label={td("note")}
              hint={td("noteHint")}
              error={errors.note}
              maxLength={1000}
              rows={3}
            />
          )}
        </ActionDialog>
      ) : null}
    </>
  );
}
