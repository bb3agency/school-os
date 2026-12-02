"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { AuthRedirectError } from "@/lib/bff/fetch";
import { ApiError, NotAvailableError, toLoadable, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffMe } from "@/lib/bff/staff-me";
import { StepUpCancelledError } from "@/lib/bff/step-up";
import type { Loadable } from "@/lib/loadable";
import type { StaffRole, StaffUser } from "./types";

/** Query-key roots; every change to a user invalidates `all`. */
export const USER_KEYS = {
  all: ["staff", "users"],
  list: (cursor: string | undefined) => ["staff", "users", "list", cursor ?? null] as const,
  one: (id: string) => ["staff", "users", "one", id] as const,
  roles: ["staff", "roles"],
  signIn: (id: string, version: number) => ["staff", "users", "sign-in", id, version] as const,
  staffWaiting: ["staff", "staff-register", "list"],
} as const;

/** The list asks for the API's largest page: most schools have fewer staff than this. */
export const USER_PAGE_SIZE = 200;

function retry(count: number, error: unknown): boolean {
  return (
    count < 1 &&
    !(error instanceof NotAvailableError) &&
    !(error instanceof AuthRedirectError) &&
    !(error instanceof StepUpCancelledError) &&
    !(error instanceof ApiError && error.status < 500)
  );
}

export interface UserPage {
  data: StaffUser[];
  next_cursor: string | null;
}

/** GET /users (needs `user.manage`), in invitation order. */
export function useUserList(cursor: string | undefined, enabled: boolean): Loadable<UserPage> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: USER_KEYS.list(cursor),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/users", {
          params: { query: { limit: USER_PAGE_SIZE, ...(cursor ? { cursor } : {}) } },
        }),
      ),
    enabled,
    retry,
  });
  return toLoadable(query);
}

/** GET /users/{id} (needs `user.manage`). */
export function useUser(userId: string): Loadable<StaffUser> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: USER_KEYS.one(userId),
    queryFn: () =>
      unwrap(api.GET("/api/v1/users/{user_id}", { params: { path: { user_id: userId } } })),
    retry,
  });
  return toLoadable(query);
}

/**
 * GET /roles (needs `user.manage`): the school's roles with their names in both languages and
 * their permissions. The break-glass support role is never listed. One page is enough (a
 * school has nine built-in roles and a few of its own).
 */
export function useRoles(enabled: boolean) {
  const api = useBffClient("staff");
  return useQuery({
    queryKey: USER_KEYS.roles,
    queryFn: async () =>
      (await unwrap(api.GET("/api/v1/roles", { params: { query: { limit: 200 } } }))).data,
    enabled,
    staleTime: 5 * 60_000,
    retry: false,
  });
}

/** The role's name in the reader's language, or null when the role is not in the list. */
export function roleName(
  roles: readonly StaffRole[] | undefined,
  key: string,
  locale: string,
): string | null {
  const found = roles?.find((role) => role.key === key);
  if (!found) return null;
  return locale === "te" && found.name_te ? found.name_te : found.name_en;
}

/** GET /users/{id}/sign-in: how they sign in, and whether this person may change it or why not. */
export function useSignInStatus(userId: string, version: number) {
  const api = useBffClient("staff");
  return useQuery({
    queryKey: USER_KEYS.signIn(userId, version),
    queryFn: () =>
      unwrap(api.GET("/api/v1/users/{user_id}/sign-in", { params: { path: { user_id: userId } } })),
    retry,
  });
}

/** How long the office's typing must rest before a sign-in name is looked up. */
export const SUGGEST_AFTER_MS = 400;

/** The sign-in name SchoolOS would give, and whether the school already has this name. */
export function useSignInName(name: string, enabled: boolean) {
  const api = useBffClient("staff");
  const [asked, setAsked] = useState("");
  const wanted = name.trim().replace(/\s+/g, " ");
  useEffect(() => {
    const timer = window.setTimeout(() => setAsked(wanted), SUGGEST_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [wanted]);
  const query = useQuery({
    queryKey: [...USER_KEYS.all, "suggest", asked],
    queryFn: () =>
      unwrap(api.POST("/api/v1/users/sign-in-name-suggestion", { body: { display_name: asked } })),
    enabled: enabled && asked.length > 1,
    placeholderData: (previous) => previous,
    gcTime: 0,
    retry: false,
  });
  return { data: wanted.length > 1 ? query.data : undefined };
}

/** The active school's name, for the printed slips (null until it is known). */
export function useSchoolName(): string | null {
  const api = useBffClient("staff");
  const me = useStaffMe();
  const query = useQuery({
    queryKey: ["staff", "me", "schools"],
    queryFn: async () => (await unwrap(api.GET("/api/v1/me/schools"))).data,
    staleTime: 5 * 60_000,
    retry: false,
  });
  return query.data?.find((school) => school.tenant_id === me?.tenant_id)?.name ?? null;
}

function useRegister(enabled: boolean) {
  const api = useBffClient("staff");
  return useQuery({
    // The staff register's own list (features/staff): no phone number is revealed by it.
    queryKey: USER_KEYS.staffWaiting,
    queryFn: () => unwrap(api.GET("/api/v1/staff-register")),
    enabled,
    retry: false,
  });
}

/** Working people of the staff register without a sign-in; empty while it is switched off (404). */
export function useStaffWithoutSignIn(enabled: boolean) {
  const query = useRegister(enabled);
  return {
    data: query.data?.items.filter((person) => person.working && person.login === null),
  };
}

/** The person of the staff register a sign-in is being made for (`?staff=<id>`). */
export function useStaffPerson(staffId: string | null) {
  const query = useRegister(staffId !== null);
  return {
    data: query.data?.items.find((person) => person.id === staffId),
    isLoading: query.isLoading,
  };
}
