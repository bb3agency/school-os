# ADR-0077: Cognito sign-in events into the school audit chain, and lockout notices

| Field | Value |
|---|---|
| Status | **Accepted (lead, 2026-11-16; wave F12, lead decision D95, PO to confirm)**. Not applied in any environment: the Terraform is off until `auth_events_url` is set · Superseded by [ADR-0080](ADR-0080-own-accounts-and-sign-in.md) |
| Date | 2026-11-16 |
| Deciders | Lead engineer (wave F12, agent A) |
| Amends / supersedes | Amends [ADR-0075](ADR-0075-login-protection.md) decision 4 (resets now audited) and its follow-up "lockout notifications"; refines [ADR-0012](ADR-0012-managed-oidc-identity.md) and [ADR-0018](ADR-0018-mfa-and-step-up-with-cognito.md) (a second Cognito Lambda); extends [ADR-0047](ADR-0047-routing-public-requests-and-webhooks-to-a-school.md) decision 4 (a new webhook provider `cognito`) |

## Context

ADR-0075 left two gaps (docs/14 row D94): self-service password resets and Cognito's own sign-in lockout are invisible to SchoolOS, so nothing about them reaches the school's audit chain; and nobody is told when a sign-in is locked, neither the person nor the school's office admins.

What Cognito can tell SchoolOS (re-checked against the Cognito module and ADR-0075's Context):

- A self-service reset fires the **custom message** trigger (`CustomMessage_ForgotPassword`, the reset was requested) and the **post confirmation** trigger (`PostConfirmation_ConfirmForgotPassword`, it was completed). Both receive the user's attributes, including `sub`; neither receives the password.
- **No trigger fires on Cognito's password-failure lockout.** On the PLUS plan, threat protection can export user auth events to a CloudWatch Logs group; those records are the only Cognito source for a lockout-like signal, and their exact fields have to be read from real records in AUDIT mode before relying on them.
- SchoolOS's own lockout (ADR-0075) is already audited `auth.login.locked` in the school's chain at `POST /me/login-event`.

## Decision

1. **A Cognito trigger Lambda posts minimal signed events to a public machine route (FR-IAM-019, FR-IAM-020).** `infra/terraform/modules/cognito/lambda/auth_events.py` (standard library plus the runtime's own boto3 for Secrets Manager, nothing packaged) is attached to the **staff pool only** as the custom message and post confirmation trigger. It returns every trigger event unchanged and swallows its own failures, so a reset never breaks because of SchoolOS. It posts `{"v": 1, "kind", "sub", "ts", "nonce"}`, nothing else: never an e-mail, phone, name, user name or IP. Kinds: `password_reset_requested`, `password_reset_completed`, `sign_in_locked`. The Terraform (`auth_events.tf`) is off unless `auth_events_url` is set and is **not applied** in this wave.
2. **The route is a webhook under the existing public allowlist (FR-IAM-021, SEC-055).** `POST /api/v1/webhooks/cognito-auth-events` with `require_webhook_signature("cognito")` (a new provider in `app/public/config.py` and `config.yaml`, body limit 4 KB), pinned in `app/public/public_routes.yaml`. The ADR-0047 rule that webhook guards live under `/api/v1/webhooks/` decides the path (the brief's `/api/v1/identity/auth-events` would break the route-enumeration rule). The verifier (`app/identity/auth_events.py`):
   - answers 404 while `SOS_COGNITO_AUTH_EVENTS_SECRET` is unset (fail closed);
   - requires `X-SOS-Auth-Event-Signature: v1=<hex HMAC-SHA256 of the raw body>`, compared in constant time; 401 without detail otherwise;
   - requires exactly the five fields (strict types, `extra="forbid"`) and `ts` within `clock_skew_s` (300 s, `app/identity/auth_events.yaml`) of the API's clock;
   - uses the nonce as the event id: the guard's existing replay store (Valkey, `SET NX`, `replay_window_hours` = 72 h, far longer than the clock window) answers a repeat as a duplicate, and fails closed (503) while Valkey is down. **No new table and no migration.**
   - The secret comes from the environment, injected from Secrets Manager (`<prefix>/cognito/auth-events-secret`, written outside Terraform so it never sits in state); staging/prod refuse a value shorter than 32 characters or containing `dev-only`.
3. **Mapping the subject to schools uses only the existing login lookup (FR-IAM-022).** `identity.service.record_idp_event` calls `core.resolve_login` (the existing `SECURITY DEFINER` function, staff issuer) in a `context_free_session`: the person's active, unexpired memberships in active schools. **No new definer function, no `definer_access` policy.** An unknown, disabled or memberless subject does nothing; the route answers 202 with an empty body either way, so the answer reveals nothing.
4. **Audit in each school, in one transaction with the notices (FR-IAM-023, FR-IAM-024).** For each membership, one `tenant_session` transaction writes `auth.password_reset.requested`, `auth.password_reset.completed` or `auth.login.locked` (the same action as ADR-0075, `scope` `cognito`) against the membership, `actor_type` `system` (Cognito reported it; SchoolOS did not authenticate the person), summary `{membership_id, source: "cognito"}`: IDs and codes only, never the subject. A lockout runs the lockout hooks in the same transaction. If the transaction fails, the route releases the nonce (`forget_event`) so the Lambda's retry is not taken for a replay.
5. **Lockout notices, in-app only (FR-IAM-026..028; lead decision D95, PO to confirm).** When `auth.login.locked` is audited, from SchoolOS (ADR-0075) or from Cognito, `identity.LOCKED_HOOKS` (registered by `app.notifications`, the `INVITED_HOOKS` pattern, so identity never imports notifications) creates, in the same transaction:
   - one `auth.sign_in_locked` notice to the person (param `source`, no link);
   - one `auth.member_sign_in_locked` notice to each active `user.manage` holder of that school (`identity.active_holders`, which never returns break-glass `platform_support` members), not the person, linked to the staff account screen (`resource_type` `staff_account`, `resource_id` the user id), which offers "Unlock sign-in".
   - The admins' notice **names the member by display name at read time only**: templates may declare `member_name` (a fallback per language); the name is resolved from the resource id in the reader's school (RLS) when the notification is listed or read, and never stored in `params` (which stay codes only). A member who has left shows "a staff member".
   - **Deduplicated per person per lockout window**: the dedupe key `auth.sign_in_locked.<user_id>.<window>` (window `lockout_notice_window_minutes` = 60 in `auth_events.yaml`) is shared by both sources, and `ops.notifications` already allows one notification per recipient and key. Every lockout is still audited.
   - **No e-mail by default**; a lockout is short, and an e-mail would send a staff name outside the app.
   - Notification kinds are template keys (`ops.notifications.template_key` is checked by pattern, not by a list), so no CHECK vocabulary changes.
6. **Lockouts from Cognito need PLUS and an operator rule (FR-IAM-025).** On ESSENTIALS (the pilot default, ADR-0075 decision 6) no Cognito lockout event exists; the API side is ready. On PLUS, the operator may set `lockout_log_group_name` (the exported user auth events) and `lockout_log_rule` (`{"match": {...}, "sub_field": ...}`, written from real AUDIT-mode records); the same Lambda then forwards matching records as `sign_in_locked`. Without a rule the Lambda forwards nothing: no field name is guessed.

## Consequences

- Good: resets and (on PLUS) Cognito lockouts reach each school's chain with the membership, never the e-mail or subject; the person and the office are told about a lockout once, inside the app.
- Good: no migration, no new table, no definer function, no new dependency or sub-processor; the replay store, the signature guard and the allowlist are the existing ones.
- Bad: a new machine route and a shared secret to rotate (rotate by writing a new value to Secrets Manager and restarting the API and the Lambda's containers together; events signed with the old key in the gap are refused with 401 and lost, which is acceptable for audit-only signals).
- Bad: admin password resets in the AWS console still appear only in CloudTrail (no trigger fires).
- Bad: a lockout notice window is a fixed clock bucket: two lockouts either side of a bucket boundary send two notices.
- Neutral: staging/prod need `SOS_COGNITO_AUTH_EVENTS_SECRET` injected into the API task and `auth_events_url` set on the Cognito module before anything is sent.

## Follow-ups

- Lead/DevOps: inject `SOS_COGNITO_AUTH_EVENTS_SECRET` from `module.cognito.auth_events_secret_arn` into the API task definition (shared_platform, dedicated_host), set `auth_events_url`, write the secret's value, then apply.
- PO: PLUS on the staff pool (ADR-0075 decision 6); if chosen, write `lockout_log_rule` from AUDIT-mode records.
- PO: confirm D95 (in-app notices to the person and the user admins, 60-minute window, no e-mail).

## Related requirements

FR-IAM-005, FR-IAM-019..030, SEC-054, SEC-055; ADR-0012, ADR-0018, ADR-0047, ADR-0075; docs/07 §5.1 and §11.2; docs/09 §4 "Webhooks".
