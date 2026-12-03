"use client";

// Apart from data.ts: the filters bring the validation library, which the many screens that read
// only the rules or the sections do not need (docs/perf/web-budgets.md).

import { useInfiniteQuery } from "@tanstack/react-query";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { DQ_KEYS } from "./data";
import { findingsQuery, type FindingFilters } from "./filters";

const PAGE_SIZE = 100;

/**
 * The findings of these filters, page by page. The list and the problem opened from it read the
 * same cache, so "next problem" needs no second request (FR-FIT-066). `null`: not asked for.
 */
export function useFindingPages(filters: FindingFilters | null) {
  const api = useBffClient("staff");
  const query = filters ? findingsQuery(filters) : null;
  return useInfiniteQuery({
    queryKey: [...DQ_KEYS.findings, "list", query],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/dq/findings", {
          params: {
            query: { ...query, limit: PAGE_SIZE, ...(pageParam ? { cursor: pageParam } : {}) },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: query !== null,
    retry: false,
  });
}
