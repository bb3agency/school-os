"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Avatar } from "@/components/ui/Avatar";
import { Pill } from "@/components/ui/Badge";
import { ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { TextAreaField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { RecordNav, recordNeighbours, type RecordNeighbours } from "@/components/ui/RecordNav";
import { SelectField } from "@/components/ui/Select";
import { useToast } from "@/components/ui/Toaster";
import { Timeline } from "@/components/ui/Timeline";
import { Value } from "@/components/ui/Value";
import { CR_APPROVE, CR_REQUEST, ifMatch } from "@/features/change-requests/types";
import { useTeluguEnabled } from "@/i18n/LanguagesProvider";
import { Link, useRouter } from "@/i18n/navigation";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { RetryFailed } from "@/lib/bff/retry-failed";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDateTime } from "@/lib/format";
import { UUID_PATTERN } from "@/lib/patterns";
import { optionalText, text } from "@/lib/validation";
import {
  attributeLabel,
  DQ_KEYS,
  DQ_WRITE_INVALIDATES,
  profileLabel,
  useAttributes,
  useProfiles,
} from "./data";
import { useFindingPages } from "./finding-pages";
import { findingHref, findingsHref, type FindingFilters } from "./filters";
import { FindingStatusBadge, SeverityBadge, SourceChip, useFindingValue } from "./parts";
import {
  isUnresolved,
  SCHOOL_RECORD_ROUTE,
  type Bilingual,
  type Finding,
  type FindingValue,
} from "./types";

const resolveSchema = z
  .object({
    note: optionalText(1000),
    // Absent when the select is disabled (no pending requests, or no access to them).
    change_request_id: z
      .string()
      .trim()
      .optional()
      .transform((value) => value ?? "")
      .refine((value) => value === "" || UUID_PATTERN.test(value), { error: "chooseOption" })
      .transform((value) => (value === "" ? null : value)),
  })
  .refine((data) => data.note !== null || data.change_request_id !== null, {
    error: "required",
    path: ["note"],
  });

/** API: 3–1000 characters (docs/09 data quality). */
const waiveSchema = z.object({ reason: text(1000, 3) });

/**
 * English and Telugu side by side: the office often explains a finding to parents. English
 * only while Telugu is switched off (ADR-0036).
 */
function BothLanguages({ text: message }: { text: Bilingual }) {
  const locale = useLocale();
  const telugu = useTeluguEnabled();
  if (!telugu) {
    return (
      <div className="space-y-1">
        <p lang="en">{message.en}</p>
      </div>
    );
  }
  const [primary, secondary] =
    locale === "te"
      ? ([
          ["te", message.te],
          ["en", message.en],
        ] as const)
      : ([
          ["en", message.en],
          ["te", message.te],
        ] as const);
  return (
    <div className="space-y-1">
      <p lang={primary[0]}>{primary[1]}</p>
      {secondary[1] && secondary[1] !== primary[1] ? (
        <p lang={secondary[0]} className="text-sm text-ink-muted">
          {secondary[1]}
        </p>
      ) : null}
    </div>
  );
}

/**
 * The values side by side: one column per source (Register, Aadhaar, UDISE+ …) from md, so
 * the office compares them at a glance; stacked on phones. Sensitive (C3) values stay masked.
 */
function SourceColumns({ finding }: { finding: Finding }) {
  const t = useTranslations("findings");
  const td = useTranslations("findings.detail");
  const locale = useLocale();
  const attributes = useAttributes();
  const text = useFindingValue(attributes.data);
  if (finding.values.length === 0) {
    return <p className="text-sm text-ink-muted">{t("noValues")}</p>;
  }
  const bySource = new Map<string, FindingValue[]>();
  for (const item of finding.values) {
    bySource.set(item.source, [...(bySource.get(item.source) ?? []), item]);
  }
  return (
    <ul
      aria-label={td("valuesTitle")}
      className="grid gap-3 md:grid-cols-[repeat(auto-fit,minmax(12rem,1fr))]"
    >
      {[...bySource.entries()].map(([source, items]) => (
        <li key={source} className="min-w-0 rounded-lg border border-border-soft p-3">
          <p className="flex items-center gap-2">
            <span className="sr-only">{td("colSource")}: </span>
            <SourceChip source={source} />
          </p>
          <dl className="mt-3 space-y-3">
            {items.map((item) => (
              <div key={item.value_id}>
                <dt className="text-xs text-ink-muted">
                  {attributeLabel(attributes.data, item.attribute_key, locale)}
                </dt>
                <dd className="mt-0.5 flex flex-wrap items-center gap-2">
                  <span className="num text-lg font-semibold break-anywhere text-ink">
                    {text(item) ?? t("noValue")}
                  </span>
                  {item.sensitive || item.value === null ? (
                    <Pill variant="tag" wrap>
                      <Icon name="lock" className="size-3" />
                      {t("maskedNote")}
                    </Pill>
                  ) : null}
                </dd>
              </div>
            ))}
          </dl>
        </li>
      ))}
    </ul>
  );
}

function correctionHref(finding: Finding): string {
  const params = new URLSearchParams({ student_id: finding.student.id, finding_id: finding.id });
  if (finding.attribute_key) params.set("attribute_key", finding.attribute_key);
  return `/change-requests/new?${params.toString()}`;
}

/**
 * One finding (US-502, FR-DQ-020): explanation in English (and Telugu while it is switched
 * on, ADR-0036), the values per source (masked where sensitive), suggested corrections,
 * history, and resolve (note or change request) or waive (reason; step-up MFA, the API
 * answers 428 and the app re-authenticates).
 */
export function FindingDetailScreen({
  findingId,
  from = null,
}: {
  findingId: string;
  /** The list it was opened from: previous / next, and the next one after a decision. */
  from?: FindingFilters | null;
}) {
  const t = useTranslations("findings");
  const td = useTranslations("findings.detail");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const locale = useLocale();
  const api = useBffClient("staff");
  const can = useStaffCan();
  const attributes = useAttributes();
  const profiles = useProfiles();
  const finding = useApiQuery(DQ_KEYS.finding(findingId), () =>
    unwrap(
      api.GET("/api/v1/dq/findings/{finding_id}", {
        params: { path: { finding_id: findingId } },
      }),
    ),
  );
  const router = useRouter();
  const list = useFindingPages(from);
  const ids = list.data?.pages.flatMap((page) => page.data.map((row) => row.id)) ?? [];
  const found = recordNeighbours(ids, findingId);
  // A decided problem leaves the list; where it stood is kept, so "next" still works.
  const [place, setPlace] = useState<{ id: string; at: RecordNeighbours } | null>(null);
  if (found && (place?.id !== findingId || place.at.next !== found.next)) {
    setPlace({ id: findingId, at: found });
  }
  const neighbours = found ?? (place?.id === findingId ? place.at : null);
  const toast = useToast();
  const afterDecision = () => {
    if (!neighbours?.next) return;
    toast.show({ title: td("closedNext"), tone: "success" });
    router.push(findingHref(neighbours.next, from));
  };
  const studentId = finding.status === "ready" ? finding.data.student.id : null;
  const canSeeRequests = can([CR_REQUEST, CR_APPROVE]);
  const requests = useQuery({
    queryKey: ["staff", "change-requests", "for-student", studentId],
    queryFn: async () =>
      (
        await unwrap(
          api.GET("/api/v1/change-requests", {
            params: { query: { student_id: studentId as string, limit: 50 } },
          }),
        )
      ).data,
    enabled: studentId !== null && canSeeRequests,
    retry: false,
  });

  if (finding.status === "loading") return <LoadingState label={tc("loading")} />;
  if (finding.status !== "ready") {
    return (
      <div className="space-y-5">
        <PageHeader
          breadcrumb={[{ label: t("title"), href: "/findings" }, { label: td("problem") }]}
          title={td("problem")}
        />
        <Alert tone="danger" title={tc("loadErrorTitle")}>
          <p>
            {finding.status === "error" && finding.reason
              ? te(`load.${finding.reason}`)
              : tc("loadErrorBody")}
          </p>
          {finding.status === "error" && !finding.reason ? <RetryFailed /> : null}
        </Alert>
      </div>
    );
  }
  const data = finding.data;
  const field = attributeLabel(attributes.data, data.attribute_key, locale);
  const open = isUnresolved(data.status);
  // DL-06 (FR-CERT-002): a blocker is resolved by hand only by someone who may waive findings,
  // after confirming it's them (the API answers 403 blocker_needs_waive / 428 otherwise). The
  // change request that corrects the record closes it without that.
  const blocker = data.severity === "blocker";
  const canResolve = can("dq.findings.resolve") && (!blocker || can("dq.findings.waive"));
  const invalidate = DQ_WRITE_INVALIDATES;
  const suggestsRequest = data.routes.some((route) => route.code === SCHOOL_RECORD_ROUTE);
  const pending = (requests.data ?? []).filter(
    (item) => item.status === "pending" || item.status === "approved",
  );

  const listHref = from ? findingsHref(from) : "/findings";
  return (
    <div className="space-y-5">
      {neighbours ? (
        <RecordNav
          neighbours={neighbours}
          href={(id) => findingHref(id, from)}
          labels={{
            nav: td("navLabel"),
            previous: td("previousProblem"),
            next: td("nextProblem"),
            position: td("position", { position: neighbours.position, total: neighbours.total }),
            keys: td("keysHint"),
          }}
        />
      ) : null}
      <PageHeader
        breadcrumb={[{ label: t("title"), href: listHref }, { label: data.rule_id }]}
        // Whose record and which field: the two things the clerk has to look up.
        title={
          <span className="inline-flex items-center gap-3">
            {data.student.display_name ? (
              <Avatar name={data.student.display_name} size="lg" decorative />
            ) : null}
            <span className="min-w-0 break-anywhere">
              {data.student.display_name ?? t("unnamedStudent")}
              {field ? <span className="font-normal text-ink-muted"> · {field}</span> : null}
            </span>
          </span>
        }
        description={
          <span className="flex flex-wrap items-baseline gap-x-5 gap-y-1 text-sm">
            <span>{td("title", { rule: data.rule_id })}</span>
            {data.student.class_section ? (
              <span className="font-semibold text-ink">
                {t("classSection", { section: data.student.class_section })}
              </span>
            ) : null}
            {data.student.admission_no ? (
              <span className="font-mono break-all">
                {t("admissionNo", { number: data.student.admission_no })}
              </span>
            ) : null}
            {can("student.read_basic") ? (
              <Link
                href={`/students/${data.student.id}`}
                className="inline-block min-h-6 font-semibold text-primary underline-offset-4 hover:underline"
              >
                {td("openStudent")}
              </Link>
            ) : null}
          </span>
        }
        badge={
          <span className="flex flex-wrap gap-2">
            <SeverityBadge severity={data.severity} />
            <FindingStatusBadge status={data.status} />
          </span>
        }
        actions={
          open ? (
            <>
              {suggestsRequest && can(CR_REQUEST) ? (
                <ButtonLink href={correctionHref(data)} variant="secondary">
                  {td("requestCorrection")}
                </ButtonLink>
              ) : null}
              {blocker && can("dq.findings.resolve") && !can("dq.findings.waive") ? (
                <p
                  className="max-w-prose text-sm text-ink-muted"
                  data-testid="blocker-resolve-hint"
                >
                  {td("blockerNeedsWaive")}
                </p>
              ) : null}
              {canResolve ? (
                <ActionDialog
                  triggerLabel={td("resolve")}
                  triggerVariant="primary"
                  title={td("resolveTitle")}
                  description={blocker ? td("blockerResolveBody") : td("resolveBody")}
                  confirmLabel={td("resolve")}
                  onSuccess={afterDecision}
                  consequence={td("resolveConsequence")}
                  stepUp={blocker}
                  schema={resolveSchema}
                  invalidate={invalidate}
                  errorNamespace="findings"
                  submit={(input) =>
                    unwrap(
                      api.POST("/api/v1/dq/findings/{finding_id}/resolve", {
                        params: { path: { finding_id: data.id } },
                        headers: { "If-Match": ifMatch(data.version) },
                        body: input,
                      }),
                    )
                  }
                >
                  {(errors) => (
                    <>
                      <TextAreaField
                        name="note"
                        label={td("note")}
                        hint={td("noteHint")}
                        error={errors.note}
                        maxLength={1000}
                        rows={3}
                      />
                      <SelectField
                        name="change_request_id"
                        label={td("linkRequest")}
                        hint={canSeeRequests ? td("linkRequestHint") : td("linkRequestNoAccess")}
                        error={errors.change_request_id}
                        defaultValue=""
                        disabled={!canSeeRequests || pending.length === 0}
                        options={[
                          { value: "", label: td("noRequest") },
                          ...pending.map((item) => ({
                            value: item.id,
                            label: `${locale === "te" ? item.attribute_label_te : item.attribute_label_en} · ${formatDateTime(item.requested_at) ?? ""}`,
                          })),
                        ]}
                      />
                    </>
                  )}
                </ActionDialog>
              ) : null}
              {can("dq.findings.waive") ? (
                <ActionDialog
                  triggerLabel={td("waive")}
                  triggerVariant="secondary"
                  title={td("waiveTitle")}
                  description={td("waiveBody")}
                  confirmLabel={td("waive")}
                  onSuccess={afterDecision}
                  consequence={td("waiveConsequence")}
                  confirmVariant="danger"
                  stepUp
                  schema={waiveSchema}
                  invalidate={invalidate}
                  errorNamespace="findings"
                  submit={(input) =>
                    unwrap(
                      api.POST("/api/v1/dq/findings/{finding_id}/waive", {
                        params: { path: { finding_id: data.id } },
                        headers: { "If-Match": ifMatch(data.version) },
                        body: input,
                      }),
                    )
                  }
                >
                  {(errors) => (
                    <TextAreaField
                      name="reason"
                      label={td("waiveReason")}
                      hint={td("waiveReasonHint")}
                      error={errors.reason}
                      maxLength={1000}
                      rows={3}
                    />
                  )}
                </ActionDialog>
              ) : null}
            </>
          ) : null
        }
      />

      {data.status === "needs_confirmation" ? (
        // A-01: a blocker a write without evidence removed waits for a waive holder's Resolve.
        <Alert tone="warning" title={td("needsConfirmationTitle")}>
          <span data-testid="needs-confirmation">{td("needsConfirmationBody")}</span>
        </Alert>
      ) : null}

      <div className="grid gap-4 xl:grid-cols-[3fr_2fr]">
        <Card title={td("whatTitle")}>
          <div className="space-y-4">
            <BothLanguages text={data.explanation} />
            <div className="space-y-2">
              <SourceColumns finding={data} />
              {data.values.some((item) => item.sensitive || item.value === null) ? (
                <p className="text-xs text-ink-muted">{td("valuesBody")}</p>
              ) : null}
            </div>
            {data.match_explanation ? (
              <div>
                <p className="text-sm font-semibold text-ink">{td("matchExplanation")}</p>
                <BothLanguages text={data.match_explanation} />
              </div>
            ) : null}
            {data.profile_key ? (
              <p className="text-sm text-ink-muted">
                {t("filterProfile")}: {profileLabel(profiles.data, data.profile_key, locale)}
              </p>
            ) : null}
          </div>
        </Card>

        <Card title={td("routesTitle")} description={td("routesBody")}>
          {data.routes.length === 0 ? (
            <p className="text-sm text-ink-muted">{td("noRoutes")}</p>
          ) : (
            <ol className="space-y-3">
              {data.routes.map((route, position) => (
                <li key={route.code} className="flex gap-3">
                  <span
                    aria-hidden="true"
                    className="flex size-7 shrink-0 items-center justify-center rounded-full bg-action text-xs font-semibold text-on-action"
                  >
                    {position + 1}
                  </span>
                  <BothLanguages text={route} />
                </li>
              ))}
            </ol>
          )}
        </Card>
      </div>

      <Card title={td("historyTitle")}>
        <Timeline
          label={td("timelineLabel")}
          items={[
            {
              id: "first",
              title: td("firstSeen"),
              time: <Value>{formatDateTime(data.first_seen_at)}</Value>,
              status: "done",
            },
            ...(data.reopened_count > 0
              ? [
                  {
                    id: "reopened",
                    title: td("reopened"),
                    body: td("reopenedCount", { count: data.reopened_count }),
                    status: "done" as const,
                  },
                ]
              : []),
            {
              id: "last",
              title: td("lastSeen"),
              time: <Value>{formatDateTime(data.last_seen_at)}</Value>,
              status: "done",
            },
            ...(data.status === "resolved"
              ? [
                  {
                    id: "resolved",
                    title: td("resolvedAt"),
                    time: <Value>{formatDateTime(data.resolved_at)}</Value>,
                    status: "done" as const,
                    body:
                      data.resolution_note || data.change_request_id ? (
                        <dl className="space-y-2">
                          {data.resolution_note ? (
                            <div>
                              <dt className="font-semibold text-ink">{td("note")}</dt>
                              <dd className="whitespace-pre-line">{data.resolution_note}</dd>
                            </div>
                          ) : null}
                          {data.change_request_id ? (
                            <div>
                              <dt className="font-semibold text-ink">{td("linkedRequest")}</dt>
                              <dd>
                                <Link
                                  href={`/change-requests/${data.change_request_id}`}
                                  className="text-primary underline"
                                >
                                  {td("openRequest")}
                                </Link>
                              </dd>
                            </div>
                          ) : null}
                        </dl>
                      ) : undefined,
                  },
                ]
              : []),
            ...(data.status === "waived"
              ? [
                  {
                    id: "waived",
                    title: td("waivedAt"),
                    time: <Value>{formatDateTime(data.waived_at)}</Value>,
                    status: "done" as const,
                    body: (
                      <dl>
                        <dt className="font-semibold text-ink">{td("waiveReason")}</dt>
                        <dd className="whitespace-pre-line">
                          <Value>{data.waived_reason}</Value>
                        </dd>
                      </dl>
                    ),
                  },
                ]
              : []),
            ...(open
              ? [
                  {
                    id: "open",
                    title: td("stillOpen"),
                    status: "current" as const,
                    chips: <FindingStatusBadge status={data.status} />,
                  },
                ]
              : []),
          ]}
        />
        {!open ? <p className="mt-4 text-sm text-ink-muted">{td("reopenNote")}</p> : null}
      </Card>

      <nav aria-label={td("relatedLabel")} className="flex flex-wrap gap-2" data-print="hide">
        <ButtonLink href={`/findings?student_id=${data.student.id}`} variant="secondary" size="sm">
          {td("allForStudent")}
        </ButtonLink>
        <ButtonLink href={listHref} variant="ghost" size="sm">
          {td("backToList")}
        </ButtonLink>
      </nav>
    </div>
  );
}
