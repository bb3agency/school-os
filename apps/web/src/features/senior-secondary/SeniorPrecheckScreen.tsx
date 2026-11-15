"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { IssueList } from "@/features/board-candidates/IssueList";
import type { BoardScheme } from "@/features/board-candidates/data";
import type { Locale } from "@/i18n/routing";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount } from "@/lib/format";
import { StreamIssueList } from "./StreamIssueList";
import { READ, SENIOR_KEYS, fetchPrecheck, type Precheck, type SeniorClass } from "./data";

/** The scheme's issue labels need the board scheme (subject groups, combinations). */
function useScheme(): BoardScheme | null {
  const api = useBffClient("staff");
  const schemes = useQuery({
    queryKey: ["staff", "board-candidates", "schemes"],
    queryFn: () => unwrap(api.GET("/api/v1/board-candidates/schemes")),
    retry: false,
  });
  return schemes.data?.find((s) => s.key === "cbse-senior-secondary") ?? null;
}

function Sheet({ data, scheme }: { data: Precheck; scheme: BoardScheme | null }) {
  const t = useTranslations("seniorSecondary");
  const locale = useLocale() as Locale;
  const xii = data.class_code === "XII";
  const names = useMemo(
    () => new Map(data.rows.flatMap((r) => r.subjects.map((s) => [s.code, s.name ?? s.code]))),
    [data],
  );
  return (
    <Card
      title={t(xii ? "precheck.titleXii" : "precheck.titleXi")}
      description={t("precheck.counts", {
        ready: formatCount(data.ready_count, locale) ?? "",
        total: formatCount(data.rows.length, locale) ?? "",
        noStream: formatCount(data.no_stream_count, locale) ?? "",
      })}
      actions={
        <Button variant="secondary" className="print:hidden" onClick={() => window.print()}>
          {t("precheck.print")}
        </Button>
      }
    >
      <div className="space-y-4">
        <p className="text-sm text-ink-muted">
          {t("precheck.findingsHint", { profile: data.profile_key })}
        </p>
        {data.rows.length === 0 ? (
          <EmptyState title={t("precheck.emptyTitle")} body={t("precheck.emptyBody")} />
        ) : (
          <TableScroll label={t("precheck.tableLabel")}>
            <Table stickyFirstColumn density="compact">
              <caption className="sr-only">{t("precheck.tableLabel")}</caption>
              <THead>
                <Tr>
                  <Th scope="col">{t("colStudent")}</Th>
                  <Th scope="col">{t("precheck.colStream")}</Th>
                  <Th scope="col">{t("precheck.colSubjects")}</Th>
                  <Th scope="col">{t("colStatus")}</Th>
                </Tr>
              </THead>
              <TBody>
                {data.rows.map((row) => (
                  <Tr key={row.student_id}>
                    <Th scope="row">
                      <span className="block">{row.display_name ?? t("unnamed")}</span>
                      <span className="block font-mono text-xs text-ink-muted">
                        {[row.class_section, row.admission_no].filter(Boolean).join(" · ")}
                      </span>
                    </Th>
                    <Td>
                      {row.stream ?? (
                        <span className="text-ink-muted">{t("precheck.noStream")}</span>
                      )}
                    </Td>
                    <Td>
                      {row.subjects.length === 0 ? (
                        <span className="text-ink-muted">{t("precheck.noSubjects")}</span>
                      ) : (
                        <ol className="space-y-0.5 text-sm">
                          {row.subjects.map((s) => (
                            <li key={s.code} className="flex flex-wrap gap-x-2">
                              <span className="font-mono">{s.code}</span>
                              <span>{s.name ?? t("precheck.unknownCode")}</span>
                              <span className="text-ink-muted">
                                {s.main ? t("main") : t("additional")}
                                {xii && s.theory !== null
                                  ? ` · ${t("precheck.split", {
                                      theory: s.theory ?? 0,
                                      practical: s.practical ?? 0,
                                      ia: s.ia ?? 0,
                                    })}`
                                  : ""}
                              </span>
                            </li>
                          ))}
                        </ol>
                      )}
                    </Td>
                    <Td>
                      {row.ready ? (
                        <Badge tone="success">{t("ready")}</Badge>
                      ) : (
                        <div className="space-y-1">
                          {scheme ? <IssueList issues={row.issues} scheme={scheme} /> : null}
                          <StreamIssueList issues={row.stream_issues} names={names} />
                        </div>
                      )}
                    </Td>
                  </Tr>
                ))}
              </TBody>
            </Table>
          </TableScroll>
        )}
      </div>
    </Card>
  );
}

/**
 * Class XI registration and Class XII list-of-candidates pre-check (ADR-0071,
 * FR-SNR-031..035): every student's stream and subjects in order (main or additional; the CBSE
 * mark split for Class XII) and what to fix before the portal upload. Nothing is corrected.
 */
export function SeniorPrecheckScreen({ initialClass = "XI" }: { initialClass?: SeniorClass }) {
  const t = useTranslations("seniorSecondary");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(READ);
  const [classCode, setClassCode] = useState<SeniorClass>(initialClass);
  const scheme = useScheme();
  const sheet = useQuery({
    queryKey: SENIOR_KEYS.precheck(classCode),
    queryFn: () => fetchPrecheck(api, classCode),
    enabled: allowed,
    retry: false,
  });
  const header = (
    <PageHeader
      title={t("precheck.pageTitle")}
      description={t("precheck.description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("precheck.pageTitle") }]}
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <LoadingState label={tc("loading")} />
      </div>
    );
  }
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }
  const data = sheet.data;
  return (
    <div className="space-y-5">
      {header}
      <SegmentedControl
        legend={t("precheck.classLegend")}
        className="print:hidden"
        value={classCode}
        onValueChange={(value) => setClassCode(value === "XII" ? "XII" : "XI")}
        options={[
          { value: "XI", label: t("precheck.classXi") },
          { value: "XII", label: t("precheck.classXii") },
        ]}
      />
      {sheet.error ? (
        <ApiErrorAlert error={sheet.error} />
      ) : !data ? (
        <LoadingState label={tc("loading")} />
      ) : !data.applies ? (
        <EmptyState title={t("notCbseTitle")} body={t("notCbseBody")} />
      ) : (
        <>
          {!data.verified ? (
            <Alert tone="info" title={t("unverifiedTitle")}>
              {t("unverifiedBody")}
            </Alert>
          ) : null}
          <Sheet data={data} scheme={scheme} />
        </>
      )}
    </div>
  );
}
