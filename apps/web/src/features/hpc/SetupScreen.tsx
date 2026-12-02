"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { Select } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Toggle } from "@/components/ui/Toggle";
import { NoYearNote } from "@/features/academic-structure/NoYearNote";
import { useStructureLists } from "@/features/academic-structure/data";
import { LoadGate } from "@/features/insights/parts";
import { unwrap, useApiMutation, useBffClient } from "@/lib/bff/query";
import { useRouter } from "@/i18n/navigation";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import {
  HPC_KEYS,
  HPC_PERM,
  ifMatch,
  setClassFormat,
  useClassFormats,
  useFormats,
  type ClassFormat,
  type HpcFormat,
} from "./data";

const TENANT_KEY = ["staff", "tenant"] as const;

/**
 * Holistic progress card setup (ADR-0066; FR-HPC-003, FR-HPC-004, FR-HPC-031): the school's
 * switch `hpc_enabled` (off by default; `tenant.settings.manage`, PATCH /tenant with If-Match)
 * and the stage format each class follows this year (`hpc.setup`), with a suggestion by class
 * code. The formats are not yet checked against the official PARAKH cards; the screen says so.
 */
export function SetupScreen() {
  const t = useTranslations("hpc.settings");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const canSwitch = can(HPC_PERM.settings);
  const canSetup = can(HPC_PERM.setup);
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <ButtonLink href="/hpc" variant="secondary">
            {t("back")}
          </ButtonLink>
        }
      />
      {meLoaded && !canSwitch && !canSetup ? (
        <Alert tone="info" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      ) : null}
      {canSwitch ? <SwitchCard /> : null}
      {canSetup ? <FormatsCard /> : null}
    </div>
  );
}

function SwitchCard() {
  const t = useTranslations("hpc.settings");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const tenant = useQuery({
    queryKey: TENANT_KEY,
    queryFn: () => unwrap(api.GET("/api/v1/tenant")),
    retry: false,
  });
  const [error, setError] = useState<unknown>(undefined);
  const [pending, setPending] = useState(false);
  const router = useRouter();
  if (!tenant.data) {
    return tenant.error ? <ApiErrorAlert error={tenant.error} /> : null;
  }
  const school = tenant.data;
  const on = school.settings.hpc_enabled ?? false;
  async function toggle(next: boolean) {
    setPending(true);
    setError(undefined);
    try {
      await unwrap(
        api.PATCH("/api/v1/tenant", {
          headers: { "If-Match": ifMatch(school.version) },
          body: { hpc_enabled: next },
        }),
      );
      await queryClient.invalidateQueries({ queryKey: TENANT_KEY });
      await queryClient.invalidateQueries({ queryKey: HPC_KEYS.all });
      // The school shell hides the HPC menu entries from the server's modules_hidden.
      router.refresh();
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }
  return (
    <Card>
      <div className="space-y-3">
        <Toggle
          label={t("switch")}
          description={t("switchHint")}
          checked={on}
          disabled={pending}
          onCheckedChange={(next) => void toggle(next)}
          labelFirst
        />
        <Alert tone="warning" title={t("privacyTitle")}>
          {t("privacyBody")}
        </Alert>
        <ApiErrorAlert error={error} namespace="hpc" />
      </div>
    </Card>
  );
}

function FormatsCard() {
  const t = useTranslations("hpc.settings");
  const { years } = useStructureLists();
  const yearList = years.status === "ready" ? years.data : [];
  const yearId = yearList.find((y) => y.is_current)?.id ?? yearList[0]?.id ?? null;
  const formats = useFormats(true);
  const classes = useClassFormats(yearId);
  return (
    <Card title={t("formatsTitle")} description={t("formatsBody")}>
      <LoadGate data={formats}>
        {(catalog) => (
          <div className="space-y-4">
            <Alert tone="info" title={t("unverifiedTitle")}>
              {t("unverifiedBody")}
            </Alert>
            {years.status === "ready" && yearId === null ? (
              <NoYearNote />
            ) : (
              <LoadGate data={classes}>
                {(data) => (
                  <TableScroll label={t("tableLabel")}>
                    <Table>
                      <THead>
                        <Tr>
                          <Th>{t("class")}</Th>
                          <Th>{t("format")}</Th>
                          <Th>{t("actions")}</Th>
                        </Tr>
                      </THead>
                      <TBody>
                        {data.classes.map((row) => (
                          <ClassRow
                            key={`${row.class_id}-${row.version}`}
                            yearId={data.academic_year_id}
                            row={row}
                            formats={catalog.formats}
                          />
                        ))}
                      </TBody>
                    </Table>
                  </TableScroll>
                )}
              </LoadGate>
            )}
          </div>
        )}
      </LoadGate>
    </Card>
  );
}

function ClassRow({
  yearId,
  row,
  formats,
}: {
  yearId: string;
  row: ClassFormat;
  formats: readonly HpcFormat[];
}) {
  const t = useTranslations("hpc.settings");
  const api = useBffClient("staff");
  const [value, setValue] = useState(row.format_key ?? row.suggested_format_key ?? "");
  const save = useApiMutation(() => setClassFormat(api, yearId, row.class_id, value, row.version), {
    invalidate: [HPC_KEYS.all],
  });
  const changed = value !== "" && value !== row.format_key;
  return (
    <Tr>
      <Td>
        <span className="block min-w-28">{row.class_name}</span>
      </Td>
      <Td>
        <div className="space-y-1">
          <Select
            aria-label={t("formatFor", { name: row.class_name })}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            options={[
              { value: "", label: t("none") },
              ...formats.map((f) => ({ value: f.key, label: f.title })),
            ]}
          />
          {row.format_key === null && row.suggested_format_key ? (
            <Pill variant="tag">{t("suggested")}</Pill>
          ) : null}
          <ApiErrorAlert error={save.error} namespace="hpc" />
        </div>
      </Td>
      <Td>
        <Button
          variant="secondary"
          size="sm"
          disabled={!changed || save.isPending}
          loading={save.isPending}
          onClick={() => save.mutate(undefined)}
        >
          {t("save")}
          <span className="sr-only"> {row.class_name}</span>
        </Button>
      </Td>
    </Tr>
  );
}
