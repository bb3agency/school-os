/**
 * Test-only environment for the BFF. Secrets are generated per run (never literals), so
 * nothing here looks like a real credential.
 */
import { randomBytes } from "node:crypto";

export const TEST_SESSION_SECRET = randomBytes(32).toString("base64url");
export const TEST_SERVICE_TOKEN_KEY = randomBytes(32).toString("base64url");

export function testEnv(overrides: Record<string, string | undefined> = {}) {
  return {
    NODE_ENV: "test",
    APP_BASE_URL: "https://office.school.example",
    SESSION_SECRET: TEST_SESSION_SECRET,
    SOS_SERVICE_TOKEN_KEY: TEST_SERVICE_TOKEN_KEY,
    REDIS_URL: "redis://valkey.test:6379/1",
    API_INTERNAL_URL: "http://api.internal:8000",
    FILES_ORIGIN: "https://sos-prod-files-111122223333.s3.ap-south-1.amazonaws.com",
    // Break-glass support client (ADR-0023), until wave I1-5.
    SUPPORT_OIDC_ISSUER: "https://idp.example/operators",
    SUPPORT_OIDC_CLIENT_ID: "support-client",
    SUPPORT_OIDC_CLIENT_SECRET: randomBytes(16).toString("hex"),
    ...overrides,
  };
}
