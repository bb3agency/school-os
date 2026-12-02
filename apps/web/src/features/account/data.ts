import type { Problem } from "@schoolos/api-client";
import { useLocale } from "next-intl";
import { useMemo } from "react";
import { samePassword } from "@/components/session/credentials";
import { createBffFetch } from "@/lib/bff/fetch";
import { ApiError } from "@/lib/bff/query";
import { SIX_DIGITS, textSchema } from "@/lib/text-schema";

/** "Your account" (FR-ACC-039..043): the BFF's own-account routes, for staff and operators. */

export type AccountKind = "staff" | "operator";

export interface AccountSecurity {
  realm: AccountKind;
  sign_in_name: string | null;
  email: string | null;
  email_verified: boolean;
  mfa_enabled: boolean;
  mfa_required: boolean;
  recovery_codes_left: number;
  password_changed_at: string | null;
}

export interface SignedInPlace {
  id: string;
  device: string | null;
  created_at: string;
  last_seen_at: string;
  current: boolean;
}

export const ACCOUNT_KEYS = {
  security: (kind: AccountKind) => ["account", kind, "security"] as const,
  places: (kind: AccountKind) => ["account", kind, "places"] as const,
};

export interface AccountApi {
  get<T>(path: string): Promise<T>;
  post<T>(path: string, payload?: Record<string, unknown>): Promise<T>;
  remove(path: string): Promise<void>;
}

/**
 * The same fetch as the typed API client (CSRF, "Confirm it's you" and one retry, back to sign-in
 * when the session ended), on the BFF's account and session routes, which no generated client has.
 */
export function useAccountApi(kind: AccountKind): AccountApi {
  const locale = useLocale();
  return useMemo(() => {
    const send = createBffFetch({ kind, locale });
    async function call<T>(method: string, path: string, payload?: Record<string, unknown>) {
      const url = new URL(`/bff/auth/${path}`, window.location.origin);
      url.searchParams.set("kind", kind);
      const response = await send(
        new Request(url, {
          method,
          headers: { accept: "application/json", "content-type": "application/json" },
          ...(payload ? { body: JSON.stringify(payload) } : {}),
        }),
      );
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        const problem = (body && typeof body === "object" ? body : {}) as Partial<Problem>;
        throw new ApiError(response.status, problem.code, problem);
      }
      return body as T;
    }
    return {
      get: (path) => call("GET", path),
      post: (path, payload = {}) => call("POST", path, payload),
      remove: async (path) => {
        await call("DELETE", path);
      },
    };
  }, [kind, locale]);
}

export const passwordSchema = textSchema(
  { current_password: {}, new_password: {}, repeat: {} },
  samePassword,
);

export const emailSchema = textSchema({
  email: { trim: true, pattern: [/^[^\s@]+@[^\s@]+\.[^\s@]+$/, "invalidEmail"] },
});

export const codeSchema = textSchema({ code: SIX_DIGITS });

/** A dialog that only asks "really?". */
export const nothing = textSchema({});
