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
| `synthetic.py` | Accounts of the made-up people of the seeders (local/ci only; `app/devtools/sign_ins.py`). |
| `auth_guards.py` | `require_own_account()`: a staff or operator token, no school. The guard of the sign-in routes is `app/public/guards.require_sign_in_surface()`. |
| `tokens.py` | `TokenVerifier`: verifies our own access tokens with this process's public keys, returns a frozen `VerifiedToken`. Three verifiers: staff, operators, break-glass support. |
| `support_access.py` | Break-glass hand-over (ADR-0080 decision 11): the control plane signs, the school's host checks once and starts the support session. |
| `owner_access.py` | A school's owners for somebody who helps one that is locked out: names and sign-in state, a one-time password, removing an authenticator. |
| `bootstrap_operator.py`, `recover_operator.py`, `recover_owner.py`, `make_keys.py` | Commands of the admin shell (docs/10 §11.4). |
| `service_token.py` | BFF → API service token (`X-Service-Token`, HS256, `iss=sos-web`, `aud=sos-api`, ttl ≤ 60 s, `jti` replay store). |
| `password_screen.py` | Breached/common password screen (FR-IAM-018, ADR-0075): bundled `common_passwords.txt`, rules in `password_screen.yaml`, reason codes only, no external call. |
| `principal.py` | FastAPI dependencies `get_principal`, `get_operator_principal`, `recent_auth()`; `require_recent_auth()` (428 step-up); `PrincipalResolver` protocol for `authz`. |

## Request authentication (TB2)

Each API request must carry **both** headers:

```
X-Service-Token: <HS256 JWT minted by the BFF for this one request>
Authorization:   Bearer <user's access token>
```

1. Either header missing, or the Authorization header is not `Bearer <token>`: **401** `unauthenticated`.
2. The service token is checked first (HMAC). It is refused if the signature, `alg` (HS256 only),
   `iss`, `aud` (strict), `exp`/`iat` (5 s leeway; lifetime ≤ 60 s) or `jti` format is wrong, or if
   the `jti` was already used.
3. Access token checks (`TokenVerifier.verify`). Every token is our own; nothing is fetched:
   - size ≤ 8 KiB; header `alg` ES256, `typ` `at+jwt` (RFC 9068), a `kid` of ours;
   - signature, then `exp`, `iat`, `iss`, `sub`, `aud` and `token_use = access` required; `iss` equals
     the issuer exactly, `aud` is one string and the family's own; 30 s leeway;
   - `exp - iat` > 15 min is refused (FR-IAM-004: ours live 10); `auth_time`, when there, is a number
     and not in the future;
   - result: `subject`, `issuer`, `issued_at`, `expires_at`, `auth_time`, `mfa` (`sos:mfa`),
     `session_id` (`sid`), and the claims as a read-only mapping left out of `repr`.
4. Expired access token: **401** with `code: token_expired`, so the BFF knows to refresh. Every other
   rejection: **401** `unauthenticated` with a generic message. The token is never echoed back.

Three families, told apart by issuer and audience, so that none is accepted in two places
(`tests/identity/test_support_tokens.py`): staff, operators' admin panel, and SchoolOS support during
break-glass. In staging and production an issuer that is not a public https name is refused when the
verifier is made.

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
   (`kind == "support"`, after the break-glass hand-over) resolve in the operator issuer and reach only unexpired memberships holding exactly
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

`get_principal` (tenant routes) accepts staff tokens (kind `user`) and break-glass support tokens (kind
`support`, MFA required, bound to one school by `sos:tenant`). The unverified `iss` only picks the
verifier. An operator's admin-panel token never passes there, and a support token never passes on
`/api/v1/platform/*`.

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
