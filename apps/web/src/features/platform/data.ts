"use client";

import type { AiBundle, OperatorMe, Plan, TenantSummary } from "@schoolos/api-client";
import { useInfiniteQuery, useQuery, type QueryKey } from "@tanstack/react-query";
import { useMemo } from "react";
import { listAll, toLoadable, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable, LoadErrorReason } from "@/lib/loadable";

/** Query-key roots for the control plane; mutations invalidate by these prefixes. */
export const PK = {
  me: ["operator", "me"],
  dashboard: ["operator", "dashboard"],
  tenants: ["operator", "tenants"],
  tenant: (id: string) => ["operator", "tenants", id] as const,
  plans: ["operator", "plans"],
  aiBundles: ["operator", "ai-bundles"],
  subscriptions: ["operator", "subscriptions"],
  invoices: ["operator", "invoices"],
  usage: ["operator", "usage"],
  flags: ["operator", "flags"],
  deployments: ["operator", "deployments"],
  versions: ["operator", "fleet-versions"],
  announcements: ["operator", "announcements"],
  tickets: ["operator", "tickets"],
  breakGlass: ["operator", "break-glass"],
  operators: ["operator", "operators"],
  recoveries: ["operator", "recoveries"],
  audit: ["operator", "audit"],
} as const;

/** Rows per page of the cursor-paged operator lists (the API caps `limit` at 200). */
export const LIST_PAGE_SIZE = 50;

export interface PagedList<T> {
  state: Loadable<readonly T[]>;
  hasMore: boolean;
  loadingMore: boolean;
  loadMore: () => void;
}

/**
 * A cursor-paged operator list (`{ data, next_cursor }`): the first page, then "Show more"
 * follows `next_cursor` (audit 2026-10-06 R-14: deployments, announcements and break-glass
 * requests were unpaged or cut off at 200 rows).
 */
export function usePagedList<T>(
  queryKey: QueryKey,
  load: (cursor: string | null) => Promise<{ data: T[]; next_cursor?: string | null }>,
  options: { enabled?: boolean } = {},
): PagedList<T> {
  const list = useInfiniteQuery({
    queryKey,
    queryFn: ({ pageParam }) => load(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? null,
    enabled: options.enabled ?? true,
    retry: false,
  });
  const rows = list.data?.pages.flatMap((one) => one.data) ?? [];
  return {
    // No page yet is no data: an empty list here turned a first load that failed (server
    // trouble) into "nothing to show" instead of "could not be loaded".
    state: toLoadable({ ...list, data: list.data ? (rows as readonly T[]) : undefined }),
    hasMore: list.hasNextPage,
    loadingMore: list.isFetchingNextPage,
    loadMore: () => void list.fetchNextPage(),
  };
}

export interface OperatorAccess {
  me: OperatorMe | undefined;
  /** Set when /platform/me failed and nothing is known: the screen must say so, with a retry. */
  failed: { reason?: LoadErrorReason } | undefined;
  retry: () => void;
  retrying: boolean;
}

/**
 * The signed-in operator, and whether asking for them failed (FR-PLT-146). A screen that waits
 * for the permissions before it asks for its data uses this and shows `OperatorAccessError` when
 * `failed` is set: waiting for `me` alone left it loading for ever.
 */
export function useOperatorAccess(): OperatorAccess {
  const api = useBffClient("operator");
  const query = useQuery({
    queryKey: PK.me,
    queryFn: () => unwrap(api.GET("/api/v1/platform/me")),
    staleTime: 60_000,
    retry: false,
  });
  const state = toLoadable(query);
  const failed =
    query.data === undefined && state.status === "error"
      ? state.reason
        ? { reason: state.reason }
        : {}
      : query.data === undefined && state.status === "unavailable"
        ? {}
        : undefined;
  return {
    me: query.data,
    failed,
    retry: () => void query.refetch(),
    retrying: query.isFetching,
  };
}

/** The signed-in operator's roles and effective permissions (GET /platform/me). */
export function useOperatorMe(): OperatorMe | undefined {
  return useOperatorAccess().me;
}

/**
 * Hide actions the operator cannot take (UX only; the API checks every call). While
 * /platform/me is loading, actions stay visible; the server answers 403 if not allowed.
 */
export function useCan(): (permission: string) => boolean {
  const me = useOperatorMe();
  return useMemo(
    () => (permission: string) => (me ? me.permissions.includes(permission) : true),
    [me],
  );
}

/**
 * School names for screens whose rows carry only `tenant_id` (subscriptions, invoices,
 * usage, tickets, break-glass). Metadata only: name and code, never student data.
 */
export function useSchoolDirectory(): {
  schools: readonly TenantSummary[];
  nameOf: (tenantId: string | null | undefined) => string;
} {
  const api = useBffClient("operator");
  const query = useQuery({
    queryKey: [...PK.tenants, "directory"],
    // Every school: the pickers stopped at the newest 200, and editing an announcement for
    // chosen schools dropped those it could not list.
    queryFn: () =>
      listAll((cursor) =>
        unwrap(
          api.GET("/api/v1/platform/tenants", {
            params: { query: { limit: 200, ...(cursor ? { cursor } : {}) } },
          }),
        ),
      ),
    staleTime: 60_000,
    retry: false,
  });
  return useMemo(() => {
    const schools = query.data ?? [];
    const byId = new Map(schools.map((school) => [school.tenant_id, school]));
    return {
      schools,
      nameOf: (tenantId) => {
        if (!tenantId) return "";
        const school = byId.get(tenantId);
        return school ? `${school.school_name} (${school.code})` : tenantId.slice(0, 8);
      },
    };
  }, [query.data]);
}

/** What GET /platform/plans and /platform/ai-bundles admit (route-permissions.json). */
const PLAN_READERS = [
  "platform.subscriptions.read",
  "platform.plans.manage",
  "platform.tenants.provision",
] as const;

/**
 * Whether to ask for plans and bundles: not for a role the API refuses (a support agent reads a
 * school's page, which names the plan by itself), nor before the role is known (FR-SHW-013).
 */
function useReadsPlans(): boolean {
  const { me, failed } = useOperatorAccess();
  if (!me) return failed !== undefined;
  return PLAN_READERS.some((key) => me.permissions.includes(key));
}

/** Plans (all statuses) for pickers and plan names. */
export function usePlanDirectory(): {
  plans: readonly Plan[];
  nameOf: (planId: string | null | undefined) => string;
} {
  const api = useBffClient("operator");
  const enabled = useReadsPlans();
  const query = useQuery({
    queryKey: [...PK.plans, "directory"],
    enabled,
    queryFn: async () => (await unwrap(api.GET("/api/v1/platform/plans"))).data,
    staleTime: 60_000,
    retry: false,
  });
  return useMemo(() => {
    const plans = query.data ?? [];
    const byId = new Map(plans.map((plan) => [plan.id, plan]));
    return {
      plans,
      nameOf: (planId) => {
        if (!planId) return "";
        const plan = byId.get(planId);
        return plan ? planLabel(plan) : planId.slice(0, 8);
      },
    };
  }, [query.data]);
}

/** AI answer bundles (ADR-0038): the plans screen, the subscription picker and names. */
export function useAiBundles(): Loadable<AiBundle[]> {
  const api = useBffClient("operator");
  const enabled = useReadsPlans();
  return useApiQuery(
    PK.aiBundles,
    async () => (await unwrap(api.GET("/api/v1/platform/ai-bundles"))).data,
    { enabled },
  );
}

/** The loaded value, or ``fallback`` while loading or on error. */
export function readyOr<T>(state: Loadable<T>, fallback: T): T {
  return state.status === "ready" ? state.data : fallback;
}

export function planLabel(plan: Pick<Plan, "name" | "code" | "version">): string {
  return `${plan.name} (${plan.code} v${plan.version})`;
}

/** `W/"3"`-style ETag for If-Match from a resource's `version`. */
export function ifMatch(version: number): string {
  return `"${version}"`;
}
