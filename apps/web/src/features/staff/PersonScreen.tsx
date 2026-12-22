"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { DateField } from "@/components/form/DateField";
import { Alert } from "@/components/ui/Alert";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import {
  KINDS,
  RESULTS,
  STAFF_KEYS,
  STAFF_PERM,
  fetchChecks,
  fetchPerson,
  fetchRegister,
  recordCheck,
  updateCheck,
  type Verification,
} from "./data";
import { verificationSchema } from "./schemas";
import { PersonDialog } from "./PersonDialog";
import { Loading, NoPermission, QueryGate, SafetyPill, StaffHeader } from "./parts";

function Fact({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <div>
      <dt className="text-sm text-ink-muted">{label}</dt>
      <dd className="break-words text-ink">{value && value.length > 0 ? value : "–"}</dd>
    </div>
  );
}

/**
 * One person in the staff register (FR-STF-005, FR-STF-013, FR-STF-039): their details and the
 * UDISE+ teacher fields, and for holders of `staff.safety.read` their verifications with the
 * re-verification date. Opening the page as `staff.manage` shows the full phone (audited).
 */
export function PersonScreen({ staffId }: { staffId: string }) {
  const t = useTranslations("staffRegister.person");
  const tr = useTranslations("staffRegister");
  const tc = useTranslations("staffRegister.category");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const allowed = can(STAFF_PERM.read);
  const [editing, setEditing] = useState(false);
  const person = useQuery({
    queryKey: STAFF_KEYS.person(staffId),
    queryFn: () => fetchPerson(api, staffId),
    enabled: allowed,
    retry: false,
  });
  const register = useQuery({
    queryKey: STAFF_KEYS.register,
    queryFn: () => fetchRegister(api),
    enabled: allowed && can(STAFF_PERM.manage),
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
  const gate = QueryGate({ query: person });
  if (gate || !person.data) {
    return (
      <div className="space-y-5">
        <StaffHeader title={t("title")} crumbs={[{ label: t("title") }]} />
        {gate}
      </div>
    );
  }
  const p = person.data;
  const catalogue = register.data?.catalogue;
  const label = (
    list: readonly { value: string; label: string }[] | undefined,
    v: string | null,
  ) => (v ? (list?.find((o) => o.value === v)?.label ?? v) : null);
  return (
    <div className="space-y-5">
      <StaffHeader
        title={p.full_name}
        description={`${p.designation} · ${tc(p.category)}`}
        crumbs={[{ label: p.full_name }]}
        sticky
        actions={
          can(STAFF_PERM.manage) && catalogue ? (
            <>
              {p.working && !p.login && can("user.manage") ? (
                <ButtonLink href={`/settings/users/new?staff=${p.id}`}>
                  {t("giveSignIn")}
                </ButtonLink>
              ) : null}
              <Button variant="secondary" onClick={() => setEditing(true)}>
                {t("edit")}
              </Button>
            </>
          ) : undefined
        }
      />
      {!p.working ? (
        <Alert tone="info" title={t("leftTitle")}>
          {t("leftBody", { date: formatDate(p.left_on ?? "") ?? "" })}
        </Alert>
      ) : null}
      <Card title={t("detailsTitle")}>
        <dl className="grid gap-4 sm:grid-cols-3">
          <Fact label={t("joinedOn")} value={p.joined_on ? formatDate(p.joined_on) : null} />
          <Fact
            label={t("phone")}
            value={p.phone ?? (p.phone_last4 ? t("phoneEnds", { last4: p.phone_last4 }) : null)}
          />
          <Fact
            label={t("login")}
            value={
              p.login
                ? p.login.invited
                  ? t("loginWaiting")
                  : p.login.active
                    ? (p.login.display_name ?? t("loginLinked"))
                    : t("loginStopped")
                : t("noLogin")
            }
          />
          <Fact label={t("withChildren")} value={p.works_with_children ? t("yes") : t("no")} />
          <Fact
            label={t("appointment")}
            value={label(catalogue?.appointment_types, p.appointment_type)}
          />
          <Fact
            label={t("dateOfBirth")}
            value={p.date_of_birth ? formatDate(p.date_of_birth) : null}
          />
          <Fact
            label={t("academic")}
            value={label(catalogue?.academic_qualifications, p.academic_qualification)}
          />
          <Fact
            label={t("professional")}
            value={label(catalogue?.professional_qualifications, p.professional_qualification)}
          />
          <Fact label={t("subjects")} value={p.subjects.join(", ")} />
        </dl>
        {p.category === "teaching" && p.udise_missing.length > 0 ? (
          <p className="mt-4 text-sm text-ink-muted">
            {tr("udiseMissing", { count: p.udise_missing.length })}
          </p>
        ) : null}
      </Card>
      {can(STAFF_PERM.safetyRead) ? <ChecksCard staffId={p.id} /> : null}
      {editing && catalogue ? (
        <PersonDialog
          catalogue={catalogue}
          logins={register.data?.logins ?? []}
          person={p}
          onClose={() => setEditing(false)}
        />
      ) : null}
    </div>
  );
}

function ChecksCard({ staffId }: { staffId: string }) {
  const t = useTranslations("staffRegister.checks");
  const tk = useTranslations("staffRegister.kind");
  const api = useBffClient("staff");
  const [editing, setEditing] = useState<Verification | "new" | null>(null);
  const checks = useQuery({
    queryKey: STAFF_KEYS.checks(staffId),
    queryFn: () => fetchChecks(api, staffId),
    retry: false,
  });
  if (checks.isPending) return <Loading />;
  if (!checks.data) return QueryGate({ query: checks });
  const data = checks.data;
  return (
    <Card
      title={t("title")}
      description={t("description")}
      actions={
        data.can_manage ? (
          <Button variant="secondary" onClick={() => setEditing("new")}>
            {t("record")}
          </Button>
        ) : undefined
      }
    >
      {data.items.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("empty")}</p>
      ) : (
        <TableScroll label={t("title")}>
          <Table>
            <THead>
              <Tr>
                <Th>{t("colKind")}</Th>
                <Th>{t("colReceived")}</Th>
                <Th>{t("colState")}</Th>
                <Th>{t("colValidUntil")}</Th>
                {data.can_manage ? <Th>{t("colActions")}</Th> : null}
              </Tr>
            </THead>
            <TBody>
              {data.items.map((v) => (
                <Tr key={v.id}>
                  <Td>
                    {tk(v.kind)}
                    {v.issuer ? (
                      <span className="block text-xs break-words text-ink-muted">{v.issuer}</span>
                    ) : null}
                  </Td>
                  <Td>
                    <span className="num whitespace-nowrap">
                      {v.received_on ? formatDate(v.received_on) : "–"}
                    </span>
                  </Td>
                  <Td>
                    <SafetyPill state={v.state} />
                  </Td>
                  <Td>
                    <span className="num whitespace-nowrap">
                      {v.valid_until ? formatDate(v.valid_until) : "–"}
                    </span>
                  </Td>
                  {data.can_manage ? (
                    <Td>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setEditing(v)}
                        aria-label={t("updateFor", { kind: tk(v.kind) })}
                      >
                        {t("update")}
                      </Button>
                    </Td>
                  ) : null}
                </Tr>
              ))}
            </TBody>
          </Table>
        </TableScroll>
      )}
      <p className="mt-3 text-sm text-ink-muted">{t("contentNote")}</p>
      {editing ? (
        <CheckDialog
          staffId={staffId}
          check={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      ) : null}
    </Card>
  );
}

function CheckDialog({
  staffId,
  check,
  onClose,
}: {
  staffId: string;
  check?: Verification | undefined;
  onClose: () => void;
}) {
  const t = useTranslations("staffRegister.checks");
  const tk = useTranslations("staffRegister.kind");
  const tres = useTranslations("staffRegister.result");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={check ? t("updateTitle") : t("recordTitle")}
      description={t("dialogDescription")}
      confirmLabel={check ? t("save") : t("record")}
      schema={verificationSchema}
      invalidate={[STAFF_KEYS.all]}
      errorNamespace="staffRegister"
      errorSummary
      submit={(data, key) =>
        check ? updateCheck(api, check, data) : recordCheck(api, staffId, data, key)
      }
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="grid gap-4 sm:grid-cols-2">
          {check ? (
            <input type="hidden" name="kind" value={check.kind} />
          ) : (
            <SelectField
              label={t("kind")}
              name="kind"
              defaultValue="police"
              options={KINDS.map((k) => ({ value: k, label: tk(k) }))}
              error={errors.kind}
            />
          )}
          <SelectField
            label={t("result")}
            hint={t("resultHint")}
            name="result"
            defaultValue={check?.result ?? "pending"}
            options={RESULTS.map((r) => ({ value: r, label: tres(r) }))}
            error={errors.result}
          />
          <DateField
            label={t("requestedOn")}
            name="requested_on"
            defaultValue={check?.requested_on ?? ""}
            error={errors.requested_on}
          />
          <DateField
            label={t("receivedOn")}
            name="received_on"
            defaultValue={check?.received_on ?? ""}
            error={errors.received_on}
          />
          <TextField
            label={t("issuer")}
            hint={t("issuerHint")}
            name="issuer"
            maxLength={120}
            defaultValue={check?.issuer ?? ""}
            error={errors.issuer}
          />
          <DateField
            label={t("validUntil")}
            hint={t("validUntilHint")}
            name="valid_until"
            defaultValue={check?.valid_until ?? ""}
            error={errors.valid_until}
          />
        </div>
      )}
    </ActionDialog>
  );
}
