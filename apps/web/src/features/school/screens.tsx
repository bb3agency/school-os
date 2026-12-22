"use client";

import { useTranslations } from "next-intl";
import { CursorPagination, usePagedList } from "@/features/students/paging";
import { useStaffMe } from "@/features/students/me";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { auditFilterProblems, auditQuery, type AuditFilters } from "./audit-filters";
import { AuditView } from "./AuditView";

/**
 * School console screens wired to the API through the BFF (TanStack Query). The views
 * stay presentational; these components only load data.
 */

export { toIsoDate, type AuditFilters } from "./audit-filters";

/** FR-AUD-005: GET /audit/events with the URL's filters. */
export function AuditScreen({ filters = {} }: { filters?: AuditFilters }) {
  const api = useBffClient("staff");
  const t = useTranslations("school.audit");
  const permissions = useStaffMe()?.permissions ?? null;
  const query = { limit: 100, ...auditQuery(filters) };
  const refused = auditFilterProblems(filters).length > 0;
  // Every page (docs/09 §2): one day of a busy school is more than 100 events.
  const { rows, pager } = usePagedList(
    ["staff", "audit-events", query],
    (cursor) =>
      unwrap(
        api.GET("/api/v1/audit/events", {
          params: { query: { ...query, ...(cursor ? { cursor } : {}) } },
        }),
      ),
    { enabled: !refused },
  );
  // The pager sits in the table's footer, only when there is another page.
  const paged = Boolean(pager.onPrevious || pager.onNext);
  return (
    <AuditView
      events={refused ? { status: "ready", data: [] } : rows}
      filters={filters}
      permissions={permissions}
      footer={
        paged ? (
          <CursorPagination label={t("pagesLabel")} pageSize={query.limit} {...pager} />
        ) : undefined
      }
    />
  );
}
