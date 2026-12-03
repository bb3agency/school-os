# ADR-0080: SchoolOS's own accounts and sign-in

| Field | Value |
|---|---|
| Status | Accepted (owner decision, 2026-12-03) |
| Date | 2026-12-03 |
| Deciders | Product owner; design by the lead |
| Amends / supersedes | Supersedes [ADR-0012](ADR-0012-managed-oidc-identity.md), the Cognito parts of [ADR-0018](ADR-0018-mfa-and-step-up-with-cognito.md) and [ADR-0023](ADR-0023-operator-sign-in-for-break-glass-across-user-pools.md), and [ADR-0077](ADR-0077-cognito-sign-in-events-into-the-school-audit-chain.md). Extends [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) (one more schema and role) and [ADR-0075](ADR-0075-login-protection.md) (the password screen gets its first caller) |

## Context

Roles, permissions, scopes, invitations, suspension and audit are ours already. Creating an
account was not: an office admin had to create the person in Amazon Cognito and paste the user id
into "Invite user", and sign-in happened on a page that is not ours. The owner asked for our own
account creation, sign-in and management, in production too, with passwords in our own database,
taking ideas from their other product (Calevate) and improving on them. The lead recommended
keeping the passwords in Cognito behind our screens; the owner chose our own database.

Nothing runs in the cloud yet, so there are no accounts to move: this replaces Cognito, it does
not run beside it.

## Decision

1. **SchoolOS is its own sign-in provider.** `app/identity/` creates accounts, checks passwords and
   codes, and signs ES256 access tokens (10 minutes) that the existing `TokenVerifier` checks
   against the process's own public keys. Everything behind a verified `Principal` (authz, MFA for
   privileged roles, 428 step-up, support sessions) stays as it is. The BFF keeps the tokens and
   the browser gets only the session cookie, as before.
2. **Realms.** `staff` and `operator` accounts are separate rows with separate issuers and separate
   sign-in pages. An operator account never opens a school, except through break-glass.
3. **Where the secrets live.** A new schema `auth`, reached only by a new database role `sos_auth`
   through `core.db.auth_session()`. `sos_app`, `sos_platform`, `sos_readonly`, `sos_purger` and
   `sos_definer` have no privilege on it, so a mistake in a school query cannot read a password
   hash. Row-level security is enabled and forced with one policy for `sos_auth`. `sos_auth` has no
   privilege on tenant or `platform` tables.
4. **Passwords.** Argon2id (19 MiB, 2 passes, 1 lane; an OWASP configuration) of
   `base64(HMAC-SHA-256(pepper, NFC(password)))`, stored as a PHC string and hashed again on sign-in
   when the parameters or the pepper change. The pepper, the code and link keys and the key that
   encrypts authenticator secrets are derived (HKDF, one label each) from `SOS_AUTH_SECRET`, which
   is never in the database; it is a ring (`current,previous`), so it can be rotated. New passwords
   go through `password_screen.py` (12 characters or more, no composition rules, no forced
   rotation).
5. **Two-step sign-in is an authenticator app** (TOTP, RFC 6238, one step of drift, a code is spent
   once) with ten one-time recovery codes. It is required for owner, principal, office admin and
   every operator (FR-IAM-002), and anyone can switch it on. An e-mailed code is not a second
   factor here (Calevate's choice): school mailboxes are often shared.
6. **Sign-in names.** Each staff account has a sign-in name, unique across SchoolOS:
   `<name>.<school code>` (for example `lakshmi.sunrise`), lower case letters, digits, `.` and `-`,
   never `@`. People may also sign in with their e-mail once they have confirmed it. E-mail is
   optional.
7. **Creating a person** gives the admin either a one-time password (shown once, printable slip,
   valid 7 days, must be changed at first sign-in) or, when there is an e-mail, a set-up link
   (72 hours). Nobody ever types a sign-in id.
8. **Resetting.** "Forgot password" sends a 30-minute link to a confirmed e-mail and always answers
   the same. A school admin may give a new one-time password, or switch off a lost authenticator,
   only for a person they may manage (FR-IAM-032) **and whose account belongs to that school
   alone**. Someone who also works in another school resets by their own e-mail or through SchoolOS
   support; otherwise one school's admin could take over an account in another. Only a
   school where the person accepted counts; an unanswered invitation elsewhere does not, and ends
   with the reset. Both actions need
   step-up, are audited, and notify the person and the owner.
9. **Sessions** are rows (`auth.sessions`): the refresh token rotates, reuse revokes the family, and
   the absolute limit is 12 hours. Changing or resetting a password, switching off two-step
   sign-in, disabling an account and "sign out everywhere" end the other sessions.
10. **Same answer, same time.** An unknown name, a wrong password, a disabled account and an
    expired one-time password give one message and cost one Argon2 check. Failures count per
    account, per address and overall (ADR-0075 limits); these waits always end by themselves. One
    rule is not a wait and does not: after 100 wrong passwords in a row the password works only
    from an address the person signed in from in the last 30 days, until they sign in from there,
    reset it by e-mail or get a new one-time password; after 100 wrong codes in a row the
    authenticator works again only after a recovery code, or once it is taken off (NIST SP
    800-63B-4 §3.2.2).
11. **Break-glass.** The operator confirms it's them in the admin panel and is handed to the
    school's host with a 60-second, single-use assertion signed by the control plane, naming the
    grant, the school and the host. A dedicated host checks it with pinned public keys
    (`SOS_SUPPORT_ASSERTION_KEYS`) and holds no operator accounts.
12. **Audit.** Every change writes an append-only row in `auth.events` in the same transaction and
    is delivered to the person's schools (or the platform chain) from there, the pattern
    `platform.tenant_audit` uses (invariant 7). No password, code, token, sign-in name or e-mail is
    ever in an event or a log.
13. **First operator:** `python -m app.identity.bootstrap_operator` (admin shell) prints one set-up
    link and refuses once an active platform owner exists.
14. **Locally** the same pages and accounts are used. `SOS_AUTH_LOCAL_MFA=assumed` (start-up guard:
    local and ci only) treats a right password as two-step, so a demo needs no phone.
15. Cognito, its Lambdas, its webhook, the OIDC client in the BFF and the local OIDC stub are
    removed. If a school later needs "sign in with its own provider", it comes back as an option
    behind `app/identity/` with its own ADR.

## Consequences

- Good: one place to add people; works the same on a laptop, a dedicated host and the shared
  platform; no per-user charge; staff without e-mail work; no third party in the sign-in path.
- Bad: we now hold password hashes and must run this well: key rotation, lockouts, recovery, and an
  outside security test of this module before a real school uses it. `SOS_AUTH_SECRET` must be
  backed up apart from the database: without it nobody can sign in until passwords are reset.
- Bad: a school whose only owner loses both the authenticator and the recovery codes needs SchoolOS
  support.

## Relation to ADR-0030

[ADR-0030](ADR-0030-in-house-identity-and-sessions.md) (Proposed, 2026-09-29) already held the
owner's decision to build this ourselves after the user management of their other product, invite
only, without new third-party libraries or services. This ADR accepts that decision and replaces
the proposal. Where this ADR and the code say nothing, ADR-0030 D3 to D9 is the detailed guide
(throttling, recovery paths with two operators, e-mail change, support hand-over, events, retention).
Decided differently here:

- Signed 10-minute access tokens behind the unchanged verifier instead of an opaque session token
  on every API call. To keep "a revoked session stops at once", the API also refuses a token whose
  session id was revoked (a Valkey set kept for the token's lifetime), on the next request.
- Passwords are 12 characters or more for everyone (07 §5.1), not 15 for staff without two-step.
- No new library: `cryptography` provides Argon2id and TOTP, and `segno` is already used for
  certificates. No breach corpus beyond the bundled list of ADR-0075.
- Replaced in one go: nothing is live, so there is no period with both systems.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Cognito hidden behind our screens (the lead's recommendation) | Owner's decision: our own system |
| Passwords in `core` with a policy for `sos_app` (Calevate's shape) | One wrong query in school code could read hashes; a separate role cannot |
| E-mailed code as second factor | Shared school mailboxes; weaker than an authenticator |
| Opaque sessions checked on every API call instead of signed tokens | Would replace the verifier, step-up and support code for little gain with 10-minute tokens |

## Related requirements

FR-IAM-001..006, FR-IAM-015..018, FR-ACC-001 onwards (docs/03 §3.114 to §3.118), SEC-004..006, SEC-056.
