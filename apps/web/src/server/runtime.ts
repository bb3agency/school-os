import "server-only";
import { AuthApi } from "@/server/auth/auth-api";
import {
  createOidcClient,
  oidcTokenClient,
  type CustomFetch,
  type OidcClient,
} from "@/server/auth/oidc";
import { StepCodec } from "@/server/auth/step";
import type { TokenClient } from "@/server/auth/token-client";
import { TransactionCodec } from "@/server/auth/transaction";
import { TokenRefresher } from "@/server/auth/refresh";
import { AuthLimiter } from "@/server/auth/rate-limit";
import { loadAuthConfig, type AuthConfig, type SessionKind } from "@/server/config";
import type { KeyValue } from "@/server/session/kv";
import { connectRedis } from "@/server/session/redis";
import { SessionStore } from "@/server/session/store";

/**
 * Everything the BFF route handlers need, built once per server process. Tests build
 * their own with `createAuthRuntime` (in-memory key-value store, fake IdP and API).
 */
export interface AuthRuntime {
  config: AuthConfig;
  store: SessionStore;
  /** SchoolOS's own sign-in routes (ADR-0080). */
  authApi: AuthApi;
  /** Break-glass support sign-in (ADR-0023); null while it is off. */
  supportOidc: OidcClient | null;
  /** Who renews and ends each kind of session's tokens. */
  tokenClients: Record<SessionKind, TokenClient>;
  refresher: TokenRefresher;
  /** Sealed cookies between the steps of one sign-in. */
  steps: StepCodec;
  transactions: TransactionCodec;
  /** Per-IP limits and failure backoff on the sign-in routes (P2-07). */
  authLimiter: AuthLimiter;
  /** fetch used for calls to the API (API_INTERNAL_URL). */
  apiFetch: typeof fetch;
  now: () => number;
}

export interface RuntimeDependencies {
  kv: KeyValue;
  oidcFetch?: CustomFetch;
  apiFetch?: typeof fetch;
  now?: () => number;
  refreshPollMs?: number;
}

export function createAuthRuntime(config: AuthConfig, deps: RuntimeDependencies): AuthRuntime {
  const now = deps.now ?? Date.now;
  const store = new SessionStore(deps.kv, config.sessionSecret, { now });
  const apiFetch = deps.apiFetch ?? fetch;
  const authApi = new AuthApi({ config, apiFetch, now });
  const supportOidc = config.support
    ? createOidcClient(config.support, {
        now,
        ...(deps.oidcFetch ? { fetch: deps.oidcFetch } : {}),
      })
    : null;
  const tokenClients: Record<SessionKind, TokenClient> = {
    staff: authApi,
    operator: authApi,
    // Without the support client there are no support sessions; the API refuses any leftover.
    support: supportOidc ? oidcTokenClient(supportOidc) : authApi,
  };
  return {
    config,
    store,
    authApi,
    supportOidc,
    tokenClients,
    refresher: new TokenRefresher({
      store,
      clients: tokenClients,
      now,
      ...(deps.refreshPollMs !== undefined ? { pollMs: deps.refreshPollMs } : {}),
    }),
    steps: new StepCodec(config.sessionSecret, now),
    transactions: new TransactionCodec(config.sessionSecret, now),
    authLimiter: new AuthLimiter(deps.kv, now),
    apiFetch,
    now,
  };
}

const GLOBAL_KEY = Symbol.for("schoolos.web.authRuntime");
type Holder = { [GLOBAL_KEY]?: Promise<AuthRuntime> | undefined };

/** Process-wide runtime from the environment (connects to Valkey on first use). */
export function getAuthRuntime(): Promise<AuthRuntime> {
  const holder = globalThis as Holder;
  let runtime = holder[GLOBAL_KEY];
  if (!runtime) {
    runtime = (async () => {
      const config = loadAuthConfig();
      const kv = await connectRedis(config.redisUrl);
      return createAuthRuntime(config, { kv });
    })();
    runtime.catch(() => {
      if (holder[GLOBAL_KEY] === runtime) holder[GLOBAL_KEY] = undefined;
    });
    holder[GLOBAL_KEY] = runtime;
  }
  return runtime;
}

/** Tests only: install (or clear) the process-wide runtime. */
export function setAuthRuntimeForTesting(runtime: AuthRuntime | null): void {
  (globalThis as Holder)[GLOBAL_KEY] = runtime ? Promise.resolve(runtime) : undefined;
}
