"use client";

import type { Me } from "@schoolos/api-client";
import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { useCallback, useLayoutEffect } from "react";
import { setSchoolDateFormat } from "@/lib/date-format";
import { isTransientError, unwrap, useBffClient } from "./query";

/** Query key of GET /me for school staff (shared by every screen that checks permissions). */
export const STAFF_ME_KEY = ["staff", "me"] as const;

/**
 * GET /me for school staff: roles, effective permissions, `membership_id` and `tenant_status`.
 * One cached query per page (60 s), shared by every screen and the suspended banner.
 */
export function useStaffMeQuery(): UseQueryResult<Me> {
  const api = useBffClient("staff");
  return useQuery({
    queryKey: STAFF_ME_KEY,
    queryFn: async () => {
      const me = await unwrap(api.GET("/api/v1/me"));
      // Display dates follow the school's format from here on (FR-TEN-012).
      const settings: Partial<Me["settings"]> | undefined = me.settings;
      setSchoolDateFormat(settings?.date_format);
      return me;
    },
    staleTime: 60_000,
    // FR-PHN-006: every screen waits for this answer. One request lost on a phone's connection is
    // asked again (twice at most); an answer (403, 404, signed out) never is.
    retry: (count, error) => count < 2 && isTransientError(error),
    // WA-04: a failed /me (403 tenant_suspended, offline) is not fetched again when another
    // component mounts. A refetch with no data puts the query back to pending; screens that
    // show a loading state then unmount and remount their children, which fetched again, in a
    // loop of hundreds of calls a second. Focus and invalidation still refetch it.
    retryOnMount: false,
  });
}

/**
 * The answer of GET /me the console's layout already has: put in the cache before any screen asks,
 * so nothing waits for a second trip over a slow line for the same answer (FR-SHW-064). In a layout
 * effect, not while rendering: the first browser render stays what the server sent, and this still
 * runs before the queries of the page start.
 */
export function StaffMeSeed({ me }: { me: Me }): null {
  const queryClient = useQueryClient();
  useLayoutEffect(() => {
    queryClient.setQueryData(STAFF_ME_KEY, me);
    setSchoolDateFormat((me.settings as Partial<Me["settings"]> | undefined)?.date_format);
  }, [queryClient, me]);
  return null;
}

/**
 * The signed-in member in the active school (GET /me). `undefined` while loading or when /me
 * cannot be read (e.g. 403 tenant_suspended for most roles of a suspended school).
 */
export function useStaffMe(): Me | undefined {
  return useStaffMeQuery().data;
}

/**
 * `can(permission)` or `can([a, b])` (any of them) from the effective permissions. Hides
 * actions until /me has loaded; hiding is UX only, the API checks every call.
 */
export function useStaffCan(): (permission: string | readonly string[]) => boolean {
  const me = useStaffMe();
  return useCallback(
    (permission: string | readonly string[]) => {
      if (!me) return false;
      const wanted = typeof permission === "string" ? [permission] : permission;
      return wanted.some((item) => me.permissions.includes(item));
    },
    [me],
  );
}
