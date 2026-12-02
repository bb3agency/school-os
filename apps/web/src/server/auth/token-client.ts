import "server-only";

/** What renews and ends a session's tokens: the API (ADR-0080), or the support OIDC client. */

export interface FreshTokens {
  accessToken: string;
  /** null: not rotated, the same refresh token stays current. */
  refreshToken: string | null;
  accessExpiresAt: number;
  /** Who the new tokens are for, when the answer says so. */
  subject: string | null;
  /** Whether these tokens count as two-step, when the answer says so. */
  mfa?: boolean;
}

export interface TokenClient {
  refresh(refreshToken: string): Promise<FreshTokens>;
  revoke(refreshToken: string): Promise<void>;
}

/** The refresh token was refused (ended, revoked, reused): sign in again. */
export class GrantRefusedError extends Error {
  constructor(readonly code: string) {
    super(`grant refused: ${code}`);
    this.name = "GrantRefusedError";
  }
}

/** Timeout of every token request (the refresh lock must outlive it, XB-04). */
export const TOKEN_TIMEOUT_SECONDS = 10;
