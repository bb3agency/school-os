"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { Pill } from "@/components/ui/Badge";
import { ButtonLink, buttonClasses } from "@/components/ui/Button";
import type { FilterChip } from "@/components/ui/FilterChips";
import { Icon } from "@/components/ui/Icon";
import { LoadMore } from "@/components/ui/LoadMore";
import { PageHeader } from "@/components/ui/PageHeader";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { StudentCombobox } from "@/features/privacy/SubjectPicker";
import { Link, useRouter } from "@/i18n/navigation";
import { toLoadable, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDateTime } from "@/lib/format";
import { useInstantFilters } from "@/lib/use-instant-filters";
import type { CertificateFilters } from "./filters";
import { certificatesHref } from "./href";
import { CertificateStatusBadge, useCertificateTitle } from "./parts";
import {
  CERT_ISSUE,
  CERT_KEYS,
  CERTIFICATE_STATUSES,
  CERTIFICATE_TYPES,
  PRINT_MAX,
  printHref,
  REGISTER_READ,
  type Certificate,
} from "./types";

const PAGE_SIZE = 50;

/**
 * Certificates and requests (US-1101..US-1105), newest first: the issue register as a list.
 * Transfer certificates waiting for the principal are marked for approvers; the API never
 * offers anyone their own request to approve. Filters live in the URL (type, status, student).
 */
export function CertificatesScreen({ filters }: { filters: CertificateFilters }) {
  const t = useTranslations("certificates");
  const tc = useTranslations("common");
  const tstatus = useTranslations("certificates.status");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const router = useRouter();
  const title = useCertificateTitle();
  const query = {
    ...(filters.status ? { status: filters.status } : {}),
    ...(filters.certificateType ? { certificate_type: filters.certificateType } : {}),
    ...(filters.studentId ? { student_id: filters.studentId } : {}),
  };
  const list = useInfiniteQuery({
    queryKey: [...CERT_KEYS.all, "list", query],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/certificates", {
          params: {
            query: { ...query, limit: PAGE_SIZE, ...(pageParam ? { cursor: pageParam } : {}) },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    retry: false,
  });
  const rows = list.data?.pages.flatMap((one) => one.data) ?? [];

  const columns: ColumnV2<Certificate>[] = [
    {
      key: "requested",
      stack: "field",
      header: t("colRequested"),
      cell: (row) => (
        <span className="num text-xs whitespace-nowrap text-ink-muted">
          <Value>{formatDateTime(row.issued_at ?? row.requested_at)}</Value>
        </span>
      ),
    },
    {
      key: "certificate",
      stack: "title",
      hideable: false,
      // The row's one link, stretched over the row (docs/17 §4.3).
      header: t("colCertificate"),
      cell: (row) => (
        <span className="flex flex-col gap-0.5">
          <Link
            href={`/certificates/${row.id}`}
            className="inline-block min-h-6 font-semibold text-primary underline-offset-4 after:absolute after:inset-0 hover:underline"
          >
            {title(row)}
          </Link>
          {row.serial ? null : <span className="text-xs text-ink-muted">{t("noSerialYet")}</span>}
        </span>
      ),
    },
    {
      key: "student",
      header: t("colStudent"),
      cell: (row) => (
        <span className="flex flex-col gap-0.5">
          <span className="break-anywhere">
            <Value>{row.student_name}</Value>
          </span>
          {row.admission_no ? (
            <span className="font-mono text-xs text-ink-muted">{row.admission_no}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => (
        <span className="flex flex-col items-start gap-1">
          <CertificateStatusBadge status={row.status} />
          {row.can_approve ? <Pill variant="dark">{t("waitingForYou")}</Pill> : null}
        </span>
      ),
    },
  ];

  // The active filters as chips. Removing one opens the list without that URL parameter (the
  // same as choosing "All" in the filter form, or "Show all students").
  const chips: FilterChip[] = [
    ...(filters.certificateType
      ? [
          {
            id: "certificate_type",
            label: t("filterType"),
            value: t(`types.${filters.certificateType}`),
          },
        ]
      : []),
    ...(filters.status
      ? [{ id: "status", label: t("filterStatus"), value: tstatus(filters.status) }]
      : []),
    ...(filters.studentId
      ? [{ id: "student_id", label: t("colStudent"), value: t("chipOneStudent") }]
      : []),
  ];
  const { shown, apply } = useInstantFilters(filters, certificatesHref);
  const issueHere = filters.studentId !== null && can(CERT_ISSUE);

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: t("crumbHome"), href: "/" }, { label: t("title") }]}
        actions={
          <>
            {/* FO-09: the TC request log (every certificate reader may open it). */}
            <ButtonLink href="/certificates/tc-requests" variant="secondary">
              <Icon name="clipboard" className="size-4" />
              {t("tcRequests.nav")}
            </ButtonLink>
            {can(REGISTER_READ) ? (
              <ButtonLink href="/registers" variant="secondary">
                <Icon name="clipboard" className="size-4" />
                {t("registers.nav")}
              </ButtonLink>
            ) : null}
            {/* One student's list: issuing for that student is the page's primary action. */}
            {issueHere ? (
              <ButtonLink href={`/students/${filters.studentId}/certificates/new`}>
                <Icon name="plus" className="size-4" />
                {t("issueForStudent")}
              </ButtonLink>
            ) : null}
          </>
        }
      />
      {/* The parent at the counter: find the child here, see what was already given, issue. */}
      {filters.studentId ? null : (
        <div className="max-w-xl">
          <StudentCombobox
            fieldId="certificates-student"
            onPick={(student) =>
              router.push(certificatesHref({ ...filters, studentId: student.id }))
            }
          />
        </div>
      )}
      {filters.studentId ? (
        <p className="text-sm text-ink-muted">
          {t("oneStudentOnly")}{" "}
          <Link href="/certificates" className="text-primary underline underline-offset-4">
            {t("allStudents")}
          </Link>
        </p>
      ) : null}
      <DataTableV2
        id="certificates"
        stacked
        caption={t("title")}
        captionHidden
        selection={{
          rowLabel: (row) =>
            t("selectRow", { certificate: title(row), student: row.student_name ?? "—" }),
          // FR-FIT-029: a class of certificates on one print page.
          actions: (selected) => {
            const ids = selected
              .filter((row) => row.status !== "rejected" && row.status !== "withdrawn")
              .map((row) => row.id);
            if (ids.length === 0) return <span>{t("printNone")}</span>;
            if (selected.some((row) => row.paper_choice === false)) {
              return <span>{t("printOldLayout")}</span>;
            }
            if (ids.length > PRINT_MAX) return <span>{t("printMax", { max: PRINT_MAX })}</span>;
            return (
              <a
                href={printHref(ids)}
                target="_blank"
                rel="noopener noreferrer"
                className={buttonClasses("primary", "sm")}
              >
                {t("printSelected", { count: ids.length })}
              </a>
            );
          },
        }}
        columns={columns}
        // A failed next page keeps the rows shown; its error sits by Show more (XO-05).
        state={toLoadable({
          ...list,
          isError: list.isError && !list.isFetchNextPageError,
          data: rows,
        })}
        rowKey={(row) => row.id}
        toolbar={
          // Two short lists: each choice applies at once, nothing to press after it.
          <div
            role="search"
            aria-label={t("filtersTitle")}
            className="flex w-full flex-wrap items-end gap-3"
          >
            <SegmentedControl
              name="status"
              legend={t("filterStatus")}
              legendVisible
              size="sm"
              value={shown.status ?? ""}
              onValueChange={(value) =>
                apply({
                  ...shown,
                  status: CERTIFICATE_STATUSES.find((status) => status === value) ?? null,
                })
              }
              options={[
                { value: "", label: tc("all") },
                ...CERTIFICATE_STATUSES.map((status) => ({
                  value: status,
                  label: tstatus(status),
                })),
              ]}
            />
            <SelectField
              name="certificate_type"
              label={t("filterType")}
              value={shown.certificateType ?? ""}
              onChange={(event) => {
                const value = event.currentTarget.value;
                apply({
                  ...shown,
                  certificateType: CERTIFICATE_TYPES.find((type) => type === value) ?? null,
                });
              }}
              placeholder={tc("all")}
              options={CERTIFICATE_TYPES.map((type) => ({
                value: type,
                label: t(`types.${type}`),
              }))}
              className="min-w-44 flex-1 sm:flex-none"
            />
          </div>
        }
        chips={chips}
        onRemoveChip={(id) =>
          apply({
            ...shown,
            ...(id === "status" ? { status: null } : {}),
            ...(id === "certificate_type" ? { certificateType: null } : {}),
            ...(id === "student_id" ? { studentId: null } : {}),
          })
        }
        onClearFilters={() => apply({ status: null, certificateType: null, studentId: null })}
        emptyTitle={t("emptyTitle")}
        emptyBody={can(CERT_ISSUE) ? t("emptyBodyIssuer") : t("emptyBody")}
        noResultsTitle={t("emptyTitle")}
        onRetry={() => void list.refetch()}
        footer={
          list.hasNextPage ? (
            <LoadMore
              shown={rows.length}
              hasMore
              loading={list.isFetchingNextPage}
              error={list.isFetchNextPageError ? list.error : null}
              errorNamespace="certificates"
              onMore={() => void list.fetchNextPage()}
            />
          ) : undefined
        }
      />
    </div>
  );
}
