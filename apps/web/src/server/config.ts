import "server-only";
import { normaliseFilesOrigin } from "@/lib/security-headers";

/**
 * BFF configuration from the environment (build contract §6; SEC-004, SEC-006).
 *
 * Validated once at server start (src/instrumentation.ts) and again lazily by the auth
 * runtime. Error messages name the variable, never its value.
 */

/**
 * `staff` and `operator` sign in with SchoolOS's own accounts (ADR-0080), each on its own page.
 * `support`: a SchoolOS operator signed in to the SCHOOL app during break-glass (ADR-0023). Own
 * cookie, own session; the school console accepts it when there is no staff session.
 */
export type SessionKind = "staff" | "operator" | "support";

/** The support client of break-glass, until wave I1-5 replaces it (ADR-0080 decision 11). */
export interface OidcClientConfig {
  issuer: URL;
  clientId: string;
  clientSecret: string;
  /** Absolute callback URL registered at the IdP. */
  redirectUri: string;
  /** Absolute URL the IdP sends the browser to after end-session. */
  postLogoutRedirectUri: string;
  scope: string;
  /** Plain-http issuer (only the local dev stub on a loopback host). */
  allowInsecureIssuer: boolean;
}

export interface AuthConfig {
  appBaseUrl: URL;
  /** false only for plain-http loopback runs (local dev, e2e smoke): no Secure, no __Host-. */
  secureCookies: boolean;
  sessionSecret: Uint8Array;
  redisUrl: string;
  apiInternalUrl: URL;
  serviceTokenKey: Uint8Array;
  /** Break-glass support client (ADR-0023); null while support sign-in is off. */
  support: OidcClientConfig | null;
  /** SOS_DEPLOYMENT_MODE=dedicated switches the control plane off on this host (contract §1). */
  platformEnabled: boolean;
  /**
   * SUPPORT_OIDC_CLIENT_ID set: operators can use an approved break-glass grant in this school
   * app. Unset: the support routes answer 404 and approved access cannot be used (fail closed).
   */
  supportEnabled: boolean;
  /**
   * TRUSTED_PROXY_HOPS (default 1): proxies in front of the BFF that append the client address
   * to X-Forwarded-For (the ALB, or Caddy on a dedicated host). 0 = none: the address is
   * unknown and per-IP sign-in limits share one bucket. Used for rate limits only (P2-07).
   */
  trustedProxyHops: number;
}

/** The sign-in page of school staff and of operators (ADR-0080; docs/03 §3.115). */
export function signInPath(kind: "staff" | "operator"): string {
  return kind === "operator" ? "/platform/sign-in" : "/sign-in";
}

/** The whole-page "Confirm it's you", for a page that cannot show the dialog. */
export function confirmPath(kind: "staff" | "operator"): string {
  return `${signInPath(kind)}/confirm`;
}

/** Where people land after signing out (outside the authenticated route groups). */
export function signedOutPath(kind: SessionKind): string {
  if (kind === "operator") return "/signed-out?kind=operator";
  if (kind === "support") return "/signed-out?kind=support";
  return "/signed-out";
}

export class ConfigError extends Error {
  constructor(readonly problems: readonly string[]) {
    super(`Invalid web BFF configuration: ${problems.join("; ")}`);
    this.name = "ConfigError";
  }
}

export const MIN_SECRET_BYTES = 32;
const OIDC_SCOPE = "openid profile email";
const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);
const DEV_PLACEHOLDER = /^(dev-only|change-me)/i;

type Env = Readonly<Record<string, string | undefined>>;

export function isLoopbackHost(hostname: string): boolean {
  return LOOPBACK_HOSTS.has(hostname.toLowerCase());
}

/**
 * Hosts a local dev OIDC stub may use: loopback, or a `*.localhost` name (RFC 6761), which
 * browsers resolve to loopback and the compose network resolves to the stub container.
 */
export function isLocalDevHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return isLoopbackHost(host) || (host.endsWith(".localhost") && host.length > ".localhost".length);
}

function parseUrl(value: string | undefined): URL | null {
  if (!value) return null;
  try {
    return new URL(value.trim());
  } catch {
    return null;
  }
}

function supportClient(
  env: Env,
  need: (name: string) => string,
  problems: string[],
  appBaseUrl: URL | null,
): OidcClientConfig {
  const base = appBaseUrl?.origin ?? "https://invalid.example";
  const issuer = parseUrl(env.SUPPORT_OIDC_ISSUER);
  let allowInsecureIssuer = false;
  if (!issuer) {
    problems.push("SUPPORT_OIDC_ISSUER must be an absolute URL");
  } else if (issuer.protocol === "http:") {
    // A local stand-in only: http on loopback/*.localhost, and only when the app is local.
    if (appBaseUrl?.protocol !== "http:" || !isLocalDevHost(issuer.hostname)) {
      problems.push("SUPPORT_OIDC_ISSUER must use https");
    }
    allowInsecureIssuer = true;
  } else if (issuer.protocol !== "https:") {
    problems.push("SUPPORT_OIDC_ISSUER must use https");
  }
  return {
    issuer: issuer ?? new URL("https://invalid.example"),
    clientId: need("SUPPORT_OIDC_CLIENT_ID"),
    clientSecret: need("SUPPORT_OIDC_CLIENT_SECRET"),
    redirectUri: `${base}/bff/auth/support/callback`,
    postLogoutRedirectUri: `${base}${signedOutPath("support")}`,
    scope: OIDC_SCOPE,
    allowInsecureIssuer,
  };
}

/**
 * Parse and validate the web BFF environment. Throws ConfigError listing every problem.
 *
 * Plain http is accepted only when APP_BASE_URL points at a loopback host (local runs);
 * any other deployment must be https, which turns on `Secure` + `__Host-` cookies.
 */
export function loadAuthConfig(env: Env = process.env): AuthConfig {
  const problems: string[] = [];
  const need = (name: string): string => {
    const value = env[name]?.trim();
    if (!value) problems.push(`${name} is required`);
    return value ?? "";
  };

  const appBaseUrl = parseUrl(env.APP_BASE_URL);
  let secureCookies = true;
  if (!appBaseUrl) {
    problems.push("APP_BASE_URL must be an absolute URL");
  } else if (appBaseUrl.protocol === "http:") {
    if (!isLoopbackHost(appBaseUrl.hostname)) {
      problems.push("APP_BASE_URL must use https (plain http is allowed only for localhost)");
    }
    secureCookies = false;
  } else if (appBaseUrl.protocol !== "https:") {
    problems.push("APP_BASE_URL must use https");
  }

  const secret = (name: string): Uint8Array => {
    const value = need(name);
    const bytes = new TextEncoder().encode(value);
    if (value && bytes.length < MIN_SECRET_BYTES) {
      problems.push(`${name} must be at least ${MIN_SECRET_BYTES} bytes`);
    }
    if (value && secureCookies && DEV_PLACEHOLDER.test(value)) {
      problems.push(`${name} still has a dev-only placeholder value`);
    }
    return bytes;
  };
  const sessionSecret = secret("SESSION_SECRET");
  const serviceTokenKey = secret("SOS_SERVICE_TOKEN_KEY");

  const redisUrl = need("REDIS_URL");
  if (redisUrl && !/^rediss?:\/\//.test(redisUrl)) {
    problems.push("REDIS_URL must start with redis:// or rediss://");
  }

  // The CSP allows uploads and previews only from this origin (src/proxy.ts): without it the
  // browser blocks every upload, and nothing is logged here (NFR-PRD-006).
  if (secureCookies && !normaliseFilesOrigin(env.FILES_ORIGIN)) {
    problems.push("FILES_ORIGIN must be the https origin of the file storage");
  }

  const apiInternalUrl = parseUrl(env.API_INTERNAL_URL);
  if (!apiInternalUrl || !/^https?:$/.test(apiInternalUrl.protocol)) {
    problems.push("API_INTERNAL_URL must be an absolute http(s) URL");
  }

  const platformEnabled = (env.SOS_DEPLOYMENT_MODE ?? "shared").trim() !== "dedicated";
  const hopsRaw = (env.TRUSTED_PROXY_HOPS ?? "1").trim();
  const trustedProxyHops = /^[0-5]$/.test(hopsRaw) ? Number(hopsRaw) : 1;
  if (!/^[0-5]$/.test(hopsRaw)) problems.push("TRUSTED_PROXY_HOPS must be a whole number 0-5");

  // Break-glass support sign-in (ADR-0023): the last OIDC client, off unless it is configured.
  const supportEnabled = Boolean(env.SUPPORT_OIDC_CLIENT_ID?.trim());
  const support = supportEnabled ? supportClient(env, need, problems, appBaseUrl) : null;

  if (problems.length > 0) throw new ConfigError(problems);

  return {
    appBaseUrl: appBaseUrl as URL,
    secureCookies,
    sessionSecret,
    redisUrl,
    apiInternalUrl: apiInternalUrl as URL,
    serviceTokenKey,
    support,
    platformEnabled,
    supportEnabled,
    trustedProxyHops,
  };
}
