import "server-only";
import { decodeJwt } from "jose";
import * as client from "openid-client";
import type { OidcClientConfig } from "@/server/config";
import type { TokenSet } from "@/server/session/store";
import { GrantRefusedError, TOKEN_TIMEOUT_SECONDS, type TokenClient } from "./token-client";

/**
 * OIDC relying party of break-glass support sign-in only (ADR-0023): Authorization Code + PKCE
 * (S256), refresh, end session. Staff and operators sign in with SchoolOS's own accounts
 * (ADR-0080, `auth-api.ts`); wave I1-5 removes this file with the support client.
 */

export type CustomFetch = client.CustomFetch;

export interface OidcTokens extends TokenSet {
  accessExpiresAt: number;
  /** ID token claims (validated by openid-client: iss, aud, exp, iat, nonce). */
  idClaims: Record<string, unknown> | null;
}

export interface AuthorizationRequest {
  state: string;
  nonce: string;
  codeChallenge: string;
  /** Step-up: force re-authentication (prompt=login, max_age=0; ADR-0018). */
  stepUp: boolean;
}

export interface OidcClient {
  authorizationUrl(request: AuthorizationRequest): Promise<URL>;
  exchangeCode(
    callbackUrl: URL,
    checks: { state: string; nonce: string; codeVerifier: string },
  ): Promise<OidcTokens>;
  refresh(refreshToken: string): Promise<OidcTokens>;
  /** Where the browser ends the IdP session (Cognito's `/logout`, else RP-initiated logout). */
  endSessionUrl(idToken: string | null): Promise<URL | null>;
  /** Best effort (RFC 7009) when the IdP has a revocation endpoint. */
  revoke(refreshToken: string): Promise<void>;
}

/** `https://cognito-idp.<region>.amazonaws.com/<pool>`: the reference provider (ADR-0012). */
const COGNITO_ISSUER_HOST = /^cognito-idp\.[a-z0-9-]+\.amazonaws\.com$/;
const DEFAULT_ACCESS_TTL_MS = 5 * 60_000;

function toGrantError(error: unknown): unknown {
  if (error instanceof client.ResponseBodyError) return new GrantRefusedError(error.error);
  if (error instanceof client.AuthorizationResponseError) return new GrantRefusedError(error.error);
  return error;
}

/** The support client's refresh and revocation in the shape the refresher uses. */
export function oidcTokenClient(oidc: OidcClient): TokenClient {
  return {
    async refresh(refreshToken) {
      const tokens = await oidc.refresh(refreshToken);
      const subject = tokens.idClaims?.sub;
      return {
        accessToken: tokens.accessToken,
        refreshToken: tokens.refreshToken,
        accessExpiresAt: tokens.accessExpiresAt,
        subject: typeof subject === "string" ? subject : null,
      };
    },
    revoke: (refreshToken) => oidc.revoke(refreshToken),
  };
}

export function createOidcClient(
  config: OidcClientConfig,
  options: { fetch?: CustomFetch; now?: () => number; timeoutSeconds?: number } = {},
): OidcClient {
  const now = options.now ?? Date.now;
  let discovered: Promise<client.Configuration> | null = null;

  function configuration(): Promise<client.Configuration> {
    if (!discovered) {
      const execute = config.allowInsecureIssuer ? [client.allowInsecureRequests] : [];
      discovered = client
        .discovery(
          config.issuer,
          config.clientId,
          config.clientSecret,
          client.ClientSecretPost(config.clientSecret),
          {
            execute,
            timeout: options.timeoutSeconds ?? TOKEN_TIMEOUT_SECONDS,
            ...(options.fetch ? { [client.customFetch]: options.fetch } : {}),
          },
        )
        .catch((error: unknown) => {
          discovered = null;
          throw error;
        });
    }
    return discovered;
  }

  function toTokens(response: client.TokenEndpointResponse & client.TokenEndpointResponseHelpers) {
    const expiresIn = response.expiresIn();
    let accessExpiresAt = now() + DEFAULT_ACCESS_TTL_MS;
    if (expiresIn !== undefined) {
      accessExpiresAt = now() + expiresIn * 1000;
    } else {
      try {
        const exp = decodeJwt(response.access_token).exp;
        if (typeof exp === "number") accessExpiresAt = exp * 1000;
      } catch {
        // Opaque access token without expires_in: fall back to the default.
      }
    }
    const claims = response.claims();
    const tokens: OidcTokens = {
      accessToken: response.access_token,
      refreshToken: response.refresh_token ?? null,
      idToken: response.id_token ?? null,
      accessExpiresAt,
      idClaims: claims ? { ...claims } : null,
    };
    return tokens;
  }

  return {
    async authorizationUrl(request) {
      const parameters: Record<string, string> = {
        redirect_uri: config.redirectUri,
        scope: config.scope,
        response_type: "code",
        state: request.state,
        nonce: request.nonce,
        code_challenge: request.codeChallenge,
        code_challenge_method: "S256",
      };
      if (request.stepUp) {
        parameters.prompt = "login";
        parameters.max_age = "0";
      }
      return client.buildAuthorizationUrl(await configuration(), parameters);
    },

    async exchangeCode(callbackUrl, checks) {
      try {
        const response = await client.authorizationCodeGrant(await configuration(), callbackUrl, {
          pkceCodeVerifier: checks.codeVerifier,
          expectedState: checks.state,
          expectedNonce: checks.nonce,
          idTokenExpected: true,
        });
        return toTokens(response);
      } catch (error) {
        throw toGrantError(error);
      }
    },

    async refresh(refreshToken) {
      try {
        return toTokens(await client.refreshTokenGrant(await configuration(), refreshToken));
      } catch (error) {
        throw toGrantError(error);
      }
    },

    async endSessionUrl(idToken) {
      const configured = await configuration();
      const metadata = configured.serverMetadata();
      // Cognito's sign-out page (`/logout` of the managed login domain) predates RP-initiated
      // logout: it wants `client_id` and `logout_uri`, and shows an error, with the person still
      // signed in at Cognito, when it gets only the standard parameter (NFR-PRD-007).
      const cognito = COGNITO_ISSUER_HOST.test(config.issuer.hostname);
      if (cognito && metadata.authorization_endpoint) {
        const url = new URL("/logout", metadata.authorization_endpoint);
        url.searchParams.set("client_id", config.clientId);
        url.searchParams.set("logout_uri", config.postLogoutRedirectUri);
        return url;
      }
      if (!metadata.end_session_endpoint) return null;
      const parameters: Record<string, string> = {
        post_logout_redirect_uri: config.postLogoutRedirectUri,
      };
      if (idToken) parameters.id_token_hint = idToken;
      return client.buildEndSessionUrl(configured, parameters);
    },

    async revoke(refreshToken) {
      const configured = await configuration();
      if (!configured.serverMetadata().revocation_endpoint) return;
      await client.tokenRevocation(configured, refreshToken, {
        token_type_hint: "refresh_token",
      });
    },
  };
}

export interface SessionClaims {
  subject: string;
  displayName: string | null;
  authTime: number | null;
  /** auth_time of the access token, which is what the API judges a step-up by. */
  apiAuthTime: number | null;
  mfa: boolean;
}

function claimsOf(token: string | null): Record<string, unknown> {
  if (!token) return {};
  try {
    return decodeJwt(token) as Record<string, unknown>;
  } catch {
    return {};
  }
}

function seconds(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function hasMfa(claims: Record<string, unknown>): boolean {
  const flag = claims["sos:mfa"];
  if (flag === "true" || flag === true) return true;
  const amr = claims.amr;
  return Array.isArray(amr) && amr.includes("mfa");
}

/**
 * What the session keeps from the tokens. The subject comes from the validated ID token.
 * The MFA flag and auth_time are for the UI only; the API re-checks them from the access
 * token on every request (ADR-0018).
 */
export function sessionClaims(tokens: OidcTokens): SessionClaims | null {
  const id = tokens.idClaims ?? {};
  const access = claimsOf(tokens.accessToken);
  const subject = typeof id.sub === "string" ? id.sub : null;
  if (!subject) return null;
  const name = [id.name, id.preferred_username, access.username].find(
    (value): value is string => typeof value === "string" && value.trim() !== "",
  );
  const apiAuthTime = seconds(access.auth_time);
  return {
    subject,
    displayName: name ? name.trim().slice(0, 120) : null,
    authTime: apiAuthTime ?? seconds(id.auth_time),
    apiAuthTime,
    mfa: hasMfa(access) || hasMfa(id),
  };
}
