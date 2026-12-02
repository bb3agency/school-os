# ADR-0075: Login protection (sign-in lockouts, their audit and unlock, breached-password screening)

| Field | Value |
|---|---|
| Status | **Accepted (lead, 2026-11-16; wave F11, lead decision D94, PO to confirm)**. Open for the PO: Cognito Plus on the staff pool (decision 6) |
| Date | 2026-11-16 |
| Deciders | Lead engineer (wave F11, agent A) |
| Amends / supersedes | Refines [ADR-0012](ADR-0012-managed-oidc-identity.md) and [ADR-0018](ADR-0018-mfa-and-step-up-with-cognito.md) (what SchoolOS can see of a Cognito sign-in); extends the sign-in backoff of audit 2026-10-05 P2-07 (docs/09 §2.7, docs/07 §11.1) |

## Context

FR-IAM-005 says login attempts MUST be rate-limited per account and per IP, and lockouts and resets audited. Before this wave the BFF limited sign-in starts and refused callbacks per IP, and the API backed off refused sign-ins per person + IP (soft lockout, ASVS 2.2.1). There was no per-account limit, nothing was audited, and the Cognito comment in `infra/terraform/modules/cognito/main.tf` said breached-password screening must be built in the BFF or identity module or the pool moved to Plus.

What SchoolOS actually sees of a sign-in (checked against the BFF handlers, the API identity module and the Cognito module; re-verify when Cognito changes):

- **Passwords are typed only into Cognito managed login.** No SchoolOS route receives a password: users are admin-created (`allow_admin_create_user_only`), the first password, changes and resets happen on Cognito's pages.
- **A wrong password never reaches SchoolOS.** Managed login shows the error on its own page and does not redirect. Cognito's own lockout (temporary, growing, after repeated failures; not configurable) protects the password. On the Essentials plan there is no event export of these failures.
- **No Cognito Lambda trigger receives the password** in managed login flows: pre sign-up, pre authentication, custom message, post confirmation and pre token generation get attributes, not the password (the user-migration trigger does, but only for users not in the pool). So "a Cognito Lambda that screens passwords" is not possible.
- **Resets:** a self-service reset fires the custom message trigger (`CustomMessage_ForgotPassword`, initiation) and the post confirmation trigger (`PostConfirmation_ConfirmForgotPassword`, completion); SchoolOS's callback sees neither. Admin resets in the AWS console appear only in CloudTrail.
- **What SchoolOS does see** is everything after the IdP accepted the credentials: the callback (the BFF knows the identity from the tokens), and `POST /me/login-event`, where the API refuses a session (MFA missing for a privileged role, membership suspended or expired, school suspended) and audits `auth.login.denied` in the school's chain.

## Decision

1. **Per-account backoff on what SchoolOS sees (FR-IAM-015).** Refusals after the IdP accepted the credentials also count per person from any address: API `auth_failures.subject` in `app/core/rate_limits.yaml` (10 free, then 60 s doubling to 30 min, forgotten after an hour), BFF `accountFailures` in `apps/web/src/server/auth/login-protection.json` (the BFF's numbers moved out of code, invariant 13; a test keeps both files equal). The API refuses the sign-in routes (`/me/*` tenantless routes, operator routes) while the account is blocked; the BFF gives a locked identity no session, from any address. Per-IP and per-person + IP limits stay as they were. The per-account count is safe as a lockout because only someone holding the credentials (password, and MFA where enrolled) can spend it: an outsider cannot lock a victim out (the reason ASVS 2.2.1 prefers soft lockout). The signed-out page says "try again in N minutes" (`?error=too_many_attempts&retry=<minutes>`).
2. **Audit the lockout with the denial (FR-IAM-016).** `record_login` counts the refusal before it writes `auth.login.denied`, so the refusal that starts a lockout writes `auth.login.denied` and `auth.login.locked` (`scope` `account` or `account_address`, `failures`, `retry_after_s`, `reason`; IDs and codes only) in one transaction in the school's chain. Further waits are not audited again. "Failure bursts" are this event: the lockout starts exactly when a burst passes the free failures. A refusal with no school (no membership) and the BFF's own refusals (no database, no school yet) are logged (`security.auth.locked`, `auth_account_locked`, with `ip_hash` and `account_hash`, keyed hashes, never the address or subject) and alarmed (`sign-in-lockouts`, `bff-account-locked`), not audited.
3. **Unlock by an office admin (FR-IAM-017).** `POST /api/v1/users/{user_id}/sign-in-unlock` (`user.manage`, step-up; another school's member is 404) clears the person's account-wide count and their count from the admin's own address (normally the same office network); other addresses' per-address delays (at most 15 min) expire on their own. Audited `auth.login.unlocked` every time, with `was_locked`. Unlocking a lockout caused by missing MFA does not help until the person enrols; the response says whether anything was locked. The staff account screen (Settings > Users and roles > a person) offers "Unlock sign-in" to `user.manage` holders, not on their own or a removed account (wave F11-F). Since wave A2 (D107, FR-IAM-032) the API enforces that and the reach rule of the other status actions: an office admin does not unlock an owner, the principal or another office admin.
4. **Password resets are not audited; no Cognito trigger is built (conservative, smaller option).** Auditing resets would need two Cognito triggers (custom message and post confirmation) as a Terraform Lambda that posts a signed event to a new public API route, mapped from the Cognito subject to a school member: a new machine route, a new signing secret, a Lambda on the sign-in path and new failure modes, for an event the school can rarely act on. Left out; the decision to build it is the PO's (follow-up below). CloudTrail keeps admin resets.
5. **Breached and common password screen, bundled, no external call (FR-IAM-018).** `app/identity/password_screen.py` with `common_passwords.txt` (bases written from public knowledge of the most used passwords plus words common in Indian and school settings; no download) and `password_screen.yaml` (length 12-256 like the Cognito policy, NFKC, case, leet and edge-digit folding, repetition, keyboard and alphabet runs, the school's and the person's names as context, `schoolos` always). NIST SP 800-63B §5.1.1.2, no composition rules. It returns reason codes only and never logs the password. It has **no caller today**, because SchoolOS hosts no password screen and no trigger receives the password (Context). Any future SchoolOS-hosted set or change password step MUST call it.
6. **Cognito plan (lead decision D94, PO to confirm).** The lead's default in the brief was "Lambda trigger in Terraform, list bundled"; it is not possible (Context). Options: (a) **Plus on the staff pool** with threat protection in `AUDIT` then `ENFORCED`: compromised-credential detection at sign-up, sign-in and password change, adaptive authentication, and exportable user auth events (which would also make Cognito lockouts and resets visible); cost per monthly active user. The module already supports it (`user_pool_tier = "PLUS"`, `advanced_security_mode`). (b) **A SchoolOS-hosted password step** (the BFF calls Cognito's password APIs and screens with decision 5): SchoolOS starts handling passwords, a new attack surface and a change to ADR-0012. (c) **Stay on Essentials and accept the residual risk** with the mitigations in place: 12-character minimum, password history 5, admin-created accounts only, MFA mandatory for owner, principal, office admin and every operator, Cognito's own lockout, the SchoolOS lockouts above and the alarms. **Lead default: (c) for the pilot**, the least change; the PO decides (a) before general availability.

## Consequences

- Good: per account and per IP limits on everything SchoolOS sees, a lockout audited in the school's chain in the same transaction as the denial, alarms, an unlock that is itself audited, and a password screen ready for the first SchoolOS password step.
- Good: no new table, migration, sub-processor, dependency or external call; limits are versioned files.
- Bad: password-guessing lockouts and resets at Cognito stay invisible to SchoolOS and unaudited until the PO chooses Plus or an event pipeline.
- Bad: the password screen is code without a caller; it is tested so it cannot rot.
- Bad: the unlock cannot clear per-address delays of addresses other than the admin's (they expire within 15 minutes).

## Signals covered

| Signal | Seen by SchoolOS | Limited | Audited | Logged / alarmed |
|---|---|---|---|---|
| Sign-in or step-up start | BFF | per IP | no | `auth_rate_limited` |
| Wrong password, wrong MFA code | no (Cognito page) | Cognito's own lockout | no | no |
| Callback refused before the tokens (state, nonce, PKCE, IdP error) | BFF | per IP | no (no identity) | `signin_failed` |
| Callback refused after the tokens (MFA missing for operators or support, step-up or support refused, staff MFA at invitation acceptance) | BFF | per IP and per account | no (no database in the BFF) | `signin_failed` (`account_hash`), `auth_account_locked` |
| Session refused at `POST /me/login-event` (MFA missing, membership or school refused) | API | per person + IP, per person | `auth.login.denied`; `auth.login.locked` on the refusal that starts a lockout | `security.auth.failed`, `security.auth.locked` |
| Refused with no membership | API | per person + IP, per person | no (no school) | `security.auth.failed`, `security.auth.locked` |
| Unlock by an office admin | API | n/a | `auth.login.unlocked` | request log |
| Password reset initiated or completed | no (Cognito triggers only) | Cognito | no (decision 4) | no |
| Breached or common password chosen | no (Cognito page) | Cognito on Plus only (decision 6) | no | no |

## Follow-ups

- PO: decision 6 (Plus on the staff pool before general availability) and, if wanted, the reset-audit trigger (decision 4).
- Built (F11-F): the "Unlock sign-in" action on the staff account screen (`POST /users/{id}/sign-in-unlock`, generated client).
- Lockout notifications to the person and the school's admins (docs/07 §5.1): built in F12 with password-reset auditing ([ADR-0077](ADR-0077-cognito-sign-in-events-into-the-school-audit-chain.md)), which amends decision 4.

## Related requirements

FR-IAM-005, FR-IAM-015, FR-IAM-016, FR-IAM-017, FR-IAM-018, SEC-054; ASVS 4.0.3 2.2.1; NIST SP 800-63B §5.1.1.2; docs/07 §5.1 and §11.1; docs/09 §2.7.
