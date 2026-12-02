// @vitest-environment node
import { describe, expect, it } from "vitest";
import { loadAuthConfig, type SessionKind } from "@/server/config";
import { testEnv } from "@/test/server-env";
import { createOidcClient, type CustomFetch } from "./oidc";

/**
 * The sign-in client against the metadata Amazon Cognito publishes (wave P1-1, D108; NFR-PRD-007).
 * The other BFF tests use a fake IdP that follows the standards to the letter; Cognito does not.
 * No network: discovery is answered here. Synthetic pool and domain names.
 */
const STAFF = "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_Ab1Cd2Ef3";
const OPERATORS = "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_Zy9Xw8Vu7";
const DOMAIN = "https://schoolos-synthetic.auth.ap-south-1.amazoncognito.com";

function discovery(issuer: string, endSession: boolean) {
  return {
    authorization_endpoint: `${DOMAIN}/oauth2/authorize`,
    ...(endSession ? { end_session_endpoint: `${DOMAIN}/logout` } : {}),
    id_token_signing_alg_values_supported: ["RS256"],
    issuer,
    jwks_uri: `${issuer}/.well-known/jwks.json`,
    response_types_supported: ["code", "token"],
    revocation_endpoint: `${DOMAIN}/oauth2/revoke`,
    scopes_supported: ["openid", "email", "phone", "profile"],
    subject_types_supported: ["public"],
    token_endpoint: `${DOMAIN}/oauth2/token`,
    token_endpoint_auth_methods_supported: ["client_secret_basic", "client_secret_post"],
    userinfo_endpoint: `${DOMAIN}/oauth2/userInfo`,
  };
}

const config = loadAuthConfig(
  testEnv({
    APP_BASE_URL: "https://app.schoolos-synthetic.in",
    OIDC_ISSUER: STAFF,
    OIDC_CLIENT_ID: "4v5j1q2k3l6m7n8p9r0s1t2u3v",
    PLATFORM_OIDC_ISSUER: OPERATORS,
    PLATFORM_OIDC_CLIENT_ID: "7h2k9m4p1q8r5s0t3u6v2w9x4y",
    SUPPORT_OIDC_CLIENT_ID: "1a3b5c7d9e2f4g6h8j0k1l3m5n",
  }),
);

function clientFor(kind: SessionKind, endSession = true) {
  const asked: string[] = [];
  const fetch: CustomFetch = async (url) => {
    asked.push(String(url));
    const issuer = String(url).startsWith(STAFF) ? STAFF : OPERATORS;
    return new Response(JSON.stringify(discovery(issuer, endSession)), {
      headers: { "content-type": "application/json" },
    });
  };
  return { oidc: createOidcClient(config[kind], { fetch }), asked };
}

describe("Amazon Cognito (NFR-PRD-007, ADR-0012)", () => {
  it("is discovered under the pool's own path and asked for a code", async () => {
    const { oidc, asked } = clientFor("staff");
    const url = await oidc.authorizationUrl({
      state: "s",
      nonce: "n",
      codeChallenge: "c",
      stepUp: true,
    });
    expect(asked).toEqual([`${STAFF}/.well-known/openid-configuration`]);
    expect(url.origin + url.pathname).toBe(`${DOMAIN}/oauth2/authorize`);
    expect(url.searchParams.get("client_id")).toBe(config.staff.clientId);
    expect(url.searchParams.get("redirect_uri")).toBe(
      "https://app.schoolos-synthetic.in/bff/auth/callback",
    );
    expect(url.searchParams.get("prompt")).toBe("login");
  });

  it.each([
    ["staff", "https://app.schoolos-synthetic.in/signed-out"],
    ["operator", "https://app.schoolos-synthetic.in/signed-out?kind=operator"],
    ["support", "https://app.schoolos-synthetic.in/signed-out?kind=support"],
  ] as const)("ends the %s session with Cognito's own parameters", async (kind, signedOut) => {
    for (const advertised of [true, false]) {
      const url = await clientFor(kind, advertised).oidc.endSessionUrl(null);
      expect(url?.origin).toBe(DOMAIN);
      expect(url?.pathname).toBe("/logout");
      // logout_uri is exactly a registered sign-out URL (Terraform modules/cognito).
      expect(Object.fromEntries(url?.searchParams ?? [])).toEqual({
        client_id: config[kind].clientId,
        logout_uri: signedOut,
      });
    }
  });
});
