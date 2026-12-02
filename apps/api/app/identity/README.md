# identity: API-side authentication

This module answers one question: who is calling? Tenant membership, roles and scopes live in
`authz`. Requirements covered: FR-IAM-001, FR-IAM-002 (operators), FR-IAM-003 (step-up
input), FR-IAM-004 (token lifetime), SEC-004, SEC-005. Threat T2 in docs/07 §4 (forged or
replayed tokens) and trust boundary TB2 in docs/07 §3.

| File | Purpose |
|---|---|
| `sign_in.py`, `auth_api.py`, `auth_schemas.py` | Signing in step by step, sessions, "Your account" (ADR-0080): `/api/v1/auth/*` and `/me/*`. |
| `accounts.py` | Accounts for other code: create, suggest a name, one-time password, set-up link, admin resets, switch off and on, end sessions, delete. **Others call this, never `auth_repository`.** |
| `hashing.py`, `two_step.py`, `auth_keys.py`, `throttle.py` | Argon2id with a pepper and a bound per process; TOTP, recovery codes and one-time passwords; the secret ring, opaque tokens and the ES256 signing keys; waits after wrong passwords and codes. Numbers: `auth.yaml`, `app/core/rate_limits.yaml`. |
| `auth_models.py`, `auth_repository.py` | Schema `auth`, through `core.db.auth_session()` (role `sos_auth`) only. |
| `auth_delivery.py`, `tasks.py`, `account_links.py` | `auth.events` into the audit chains; housekeeping; the queue of link e-mails (sent by `app/notifications/account_emails.py`). |
| `auth_guards.py` | `require_own_account()`: a staff or operator token, no school. The guard of the sign-in routes is `app/public/guards.require_sign_in_surface()`. |
| `tokens.py` | `TokenVerifier`: verifies access tokens (our own public keys, or an issuer's JWKS for the support client), returns a frozen `VerifiedToken`. Two verifiers: staff and operators. |
| `service_token.py` | BFF → API service token (`X-Service-Token`, HS256, `iss=sos-web`, `aud=sos-api`, ttl ≤ 60 s, `jti` replay store). |
| `password_screen.py` | Breached/common password screen (FR-IAM-018, ADR-0075): bundled `common_passwords.txt`, rules in `password_screen.yaml`, reason codes only, no external call. |
| `principal.py` | FastAPI dependencies `get_principal`, `get_operator_principal`, `recent_auth()`; `require_recent_auth()` (428 step-up); `PrincipalResolver` protocol for `authz`. |

## Request authentication (TB2)

Each API request must carry **both** headers:

```
X-Service-Token: <HS256 JWT minted by the BFF for this one request>
Authorization:   Bearer <user's OIDC access token>
```

1. Either header missing, or the Authorization header is not `Bearer <token>`: **401** `unauthenticated`.
2. The service token is checked first (HMAC, no network), so junk never reaches the JWKS cache.
   It is refused if the signature, `alg` (HS256 only), `iss`, `aud` (strict), `exp`/`iat`
   (5 s leeway; lifetime ≤ 60 s) or `jti` format is wrong, or if the `jti` was already used.
3. Access token checks (`TokenVerifier.verify`):
   - size ≤ 8 KiB; header `alg` ∈ {RS256, ES256}; `kid` required; `typ` absent, `JWT` or
     `at+jwt` (RFC 9068). Checked **before** any JWKS lookup.
   - The JWK for `kid` must declare or imply the same algorithm (no key confusion). Symmetric
     (`oct`), `use=enc`, RSA < 2048-bit and non-allowlisted keys in the JWKS are ignored.
   - Signature, then `exp`, `iat`, `iss`, `sub` required; `iss` must equal the configured
     issuer exactly; 30 s leeway; `nbf` honoured; `iat` in the future refused.
   - Audience: `aud` (string or list) must contain the configured audience, **or**, for Amazon
     Cognito access tokens that have no `aud`, `client_id` must equal it **and**
     `token_use == "access"`. Any token with `token_use` other than `access` (Cognito ID
     tokens) is refused.
   - The token must say it is an access token: header `typ` `at+jwt` (RFC 9068) **or** the
     claim `token_use == "access"` (Cognito; the local OIDC stub sets it on every mapping). A
     plain `JWT` without `token_use` (an ID token of an IdP that puts the client id in `aud`)
     is refused (audit 2026-10-05, platform hardening).
   - `exp - iat` > 15 min is refused as an IdP misconfiguration. FR-IAM-004 requires ≤ 10 min.
   - `auth_time` (optional) must be numeric and not in the future.
   - Result: `subject`, `issuer`, `issued_at`, `expires_at`, `auth_time`, `mfa`,
     `session_id` (`sid`, or Cognito's `origin_jti`), `token_id` (`jti`), plus the claims as a
     read-only mapping that is left out of `repr`.
4. Expired access token: **401** with `code: token_expired`, so the BFF knows to refresh.
   Every other rejection: **401** `unauthenticated` with a generic message. The token is never
   echoed back.
5. IdP or JWKS unreachable, non-200, not JSON, over 64 KiB, no usable keys, or discovery
   `issuer` mismatch: **503** `service_unavailable`, with no upstream detail. Operators see
   `identity.jwks.fetch_failed` in the logs (issuer host only).

### JWKS cache (docs/04 §10)

- The JWKS URI comes from OIDC discovery (`{issuer}/.well-known/openid-configuration`). The
  document's `issuer` must equal the configured issuer (OIDC Discovery 1.0 §4.3). An explicit
  `jwks_uri` can be passed instead (see open item 2).
- The key set is kept in process for **1 h**. An unknown `kid` triggers a refetch, but at most
  **once per 60 s** per issuer, whatever the `kid`. A flood of random `kid` values therefore
  costs at most one IdP request a minute.
- Stale-if-error: if the hourly refresh fails, the last good key set is served for up to 1 h
  more. Retries are spaced 60 s apart, or 5 s before the first successful fetch.
- The lock is held across the fetch, which has explicit httpx timeouts (connect 2 s, read 3 s)
  and no redirects. Concurrent requests wait for that one fetch instead of stampeding the IdP.
- We do not use PyJWT's `PyJWKClient`. It fetches with `urllib` (the stack standard is httpx,
  which is testable with `MockTransport` and instrumented by OpenTelemetry), and its cooldown
  starts on every successful fetch. We use `jwt.PyJWK` only to parse keys.

### Dev issuer guard

When `settings.is_production_like` (staging/prod) is true, `TokenVerifier` raises `ValueError`
at construction if the issuer (or an explicit JWKS URI) is not `https`, or if its host is
`localhost`, `*.localhost`, `127.*`, `::1`, `0.0.0.0`, `mock-oauth2-server` or `oidc`.
`SOS_ENV=prod` with the dev stub issuer therefore fails at startup instead of trusting it.

### Service token replay store

The `jti` is remembered for 120 s. That is at least the token's maximum validity
(60 s + 2 × 5 s leeway), so a token can never outlive its replay record.
- local/CI: `InMemoryReplayStore`, which is per process, bounded, and fails closed with 503
  when full.
- staging/prod: `RedisReplayStore` (Valkey), `SET sos:svc-jti:<jti> 1 NX EX 120`. Every API
  task shares it. A Valkey outage returns 503 (fails closed).
- Only fully valid tokens reach the store, so forged tokens cannot burn a legitimate `jti`.

## Step-up (SEC-005, docs/07 §5.2)

`require_recent_auth(principal, max_age=5 min)` raises `StepUpRequired` (**428**
`step_up_required`) unless `principal.mfa` is true **and** `auth_time` is at most 5 min old.
An `auth_time` more than 30 s in the future also fails. `authz.require(..., step_up=True)`
should call it. `Depends(recent_auth())` is the standalone form. The BFF handles 428 by
asking for the password (and code) again: `POST /auth/step-up` gives the same session a fresh
`auth_time` (ADR-0080).

## Principal resolution (for `authz`)

`principal.py` stops at a verified `Principal(subject, issuer, kind, auth_time, mfa, session_id,
expires_at)`. `authz` implements `PrincipalResolver[UserContext]`:

1. `core.resolve_login(principal.subject, issuer, support_only)`: the SECURITY DEFINER function
   (ADR-0013) returns the identity's user id and active memberships across tenants (minimal
   columns). The identity is `(issuer, subject)` (ADR-0023): staff principals resolve in
   the staff issuer and never reach a `platform_support` membership; support principals
   (`kind == "support"`, the support app client of the operator pool, `SOS_SUPPORT_OIDC_*`)
   resolve in the operator issuer and reach only unexpired memberships holding exactly
   `platform_support`, and the resolver also requires an active break-glass grant.
2. Pick the tenant from `tenant_hint` (the BFF's active tenant; `POST /me/active-tenant`) or
   the only membership. With no membership, or the hinted tenant not among them: 401/403.
   Never reveal which tenants exist.
3. Reject suspended tenants and deactivated users (docs/04 §5 step 3).
4. Load roles, permissions and scopes inside `core.db.tenant_session(tenant_id, user_id)`.
5. FR-IAM-002: if the membership holds `owner`, `principal` or `office_admin` and
   `principal.mfa` is false, refuse with 403 `mfa_required` (the BFF sends the user to MFA
   enrolment). This check belongs in authz because only authz knows the roles.
6. Audit `auth.login` on the first request of a new `session_id` (invariant 7).

`get_operator_principal` already requires `mfa` for every platform operator (contract §5:
"MFA mandatory for every operator"), and refuses without it with 403 `mfa_required`.

`get_principal` (tenant routes) accepts two token families: staff-pool tokens (kind `user`) and,
only when `SOS_SUPPORT_OIDC_AUDIENCE` is set, support-client tokens of the operator pool (kind
`support`, MFA required; `token_use = access` and `client_id` = the support client). The
unverified `iss` only picks the verifier. Every verifier refuses a token naming another app
client (`client_id` or `aud`), so the operator admin client never passes on tenant routes and
the support client never passes on `/api/v1/platform/*` (`tests/identity/test_support_tokens.py`).

## Open item

Consider binding the service token to the access token (for example an `ath` claim =
base64url(SHA-256(access token)), as in DPoP). That would stop a leaked service token being paired
with a different access token within its 60 s life. It needs a contract change on the web side.

## People of a school (`people.py`; FR-ACC-060..072)

- `create_person` / `create_people`: the membership first (every refusal happens there), then the account and its
  first credential; when the school's transaction does not commit, the account is deleted again.
- `_manageable` is the one place that decides whether a school may change how somebody signs in (ADR-0080 decision 8).
  `reset_password`, `reset_two_step` and `sign_out` start there; add a fourth action there too, never beside it. It
  locks the person and the membership, so it holds against a second school and a promotion at the same moment.
- `accounts.check_ready_for_another_school` is its mirror image, for adding somebody who already has an account.
- A `CredentialOut` is answered and forgotten. Never store, log or cache one; `Idempotency.run(keep=…)` strips it.
- `STAFF_LINKS`: the staff register links the new sign-in to its row in the same transaction.
- `make_first_owner` / `renew_first_owner`: a new school's owner, for the control plane only.
- `service.invite_user` stays as the internal way to give a membership to a known account (devtools).
