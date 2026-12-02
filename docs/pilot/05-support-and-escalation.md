# Support channel and escalation path for the pilot

> **DRAFT for the owner and legal review; not legal advice.** Written by SchoolOS engineering
> (wave F16, lead decision D105) for the gate row "support channel and escalation path defined"
> (docs/14 §3). It describes the support tickets module as built on `main` 96cbe101
> (2026-11-23) and proposes the people, numbers and hours the owner still has to choose. Values
> in `{{braces}}` are for the owner to fill in.

| Field | Value |
|---|---|
| Version | 0.1 (2026-11-23) |
| Based on | [docs/16 §5.14 and §15](../16-platform-admin-panel.md) (support tickets), [docs/11 §7 and §9](../11-observability-and-operations.md) (severity, support model), [docs/07 §6.4](../07-security-architecture.md) (support access), ADR-0023 |
| Code | `apps/api/app/platform/support.py` (FR-PLT-027), `apps/api/app/platform/tenant_api.py` (school routes), `apps/api/app/platform/billing.yaml` `support:`, `apps/api/app/platform/roles.yaml`; screens `/{locale}/support` (school) and `/{locale}/platform/support` (operators) |
| Tests | `apps/api/tests/platform/test_school_side.py::test_FR_PLT_027_school_tickets_are_redacted_scoped_and_answered`, `::test_FR_PLT_027_ticket_status_transitions`, `apps/api/tests/api/test_support_ticket_visibility.py::test_R_17_ticket_is_visible_to_its_raiser_and_support_managers_only`, BOLA and authz matrix rows for the ticket routes |

## 1. How the school asks for help

| Channel | For | Who at the school | Hours (proposal) | As built |
|---|---|---|---|---|
| **In-app ticket** (Support in the school app) | Everything that is not an emergency | Any staff member: every staff role has `support.ticket.create`; they see their own tickets. The owner, principal and office admin (`support.manage`) see every ticket of the school | Opened any time; answered 08:00-18:00 IST, Monday to Saturday | Built, shared tier (`POST /api/v1/support/tickets`). Text is masked for Aadhaar numbers, phone numbers and e-mail addresses before it is stored |
| **Support e-mail** `{{support_email}}` | When the app cannot be reached; dedicated-tier schools (in-app tickets reach the operators only on the shared tier, docs/16 §19 Q7) | Anyone at the school | As above | An operator opens the ticket on the school's behalf (channel `email`) |
| **Support WhatsApp** `{{support_whatsapp}}` | Quick questions in school hours | Office staff | As above | An operator opens the ticket on the school's behalf (channel `whatsapp`). **DECIDE**: whether to offer it at all for the pilot (one more place where staff may paste a child's details) |
| **Phone** `{{support_phone}}` | **P1 and P2 only**: nobody can sign in, data looks exposed, an import or export is blocked before a portal deadline | Owner, principal, office admin | P1 any time; P2 in school hours | An operator opens the ticket (channel `phone`) while on the call |

**Never put a child's details in a ticket, e-mail or WhatsApp message.** The ticket form says
so; use the student's SchoolOS ID instead (docs/16 §15). Operators flag a ticket that still holds
personal data (`personal_data_flagged`; audit `support.personal_data_flagged`). If someone at SchoolOS
needs to look inside the school's records, the school approves a time-limited, read-only support
access in the app, which shows in its audit log (docs/07 §6.4; break-glass). SchoolOS has no
standing access.

## 2. Priorities and response times (as configured)

The targets are in `apps/api/app/platform/billing.yaml` (`support.sla_hours`) and are set on each
ticket when it is opened (`first_response_due_at`, `resolution_due_at`).

| Priority | Example | First response | Resolution target |
|---|---|---|---|
| P1 | School cannot sign in; suspected data exposure | 1 hour | 8 hours |
| P2 | Import or export blocked before a deadline | 4 hours | 48 hours |
| P3 | Something is wrong but there is a workaround (default for a new ticket) | 24 hours | 120 hours |
| P4 | Question or suggestion | 48 hours | 720 hours (best effort) |

These are **calendar hours** from the moment the ticket is opened, nights, Sundays and holidays
included (docs/16 §15 says the same since wave A2, D107). Promising the same numbers in **school
hours** (08:00-18:00 IST, Monday to Saturday) is a looser promise that this clock always meets.
**DECIDE (owner):** which of the two to put in the pilot letter; the code may stay as it is.

## 3. Escalation path

```
School staff ──ticket / e-mail / WhatsApp──▶ Support (operator with support_agent role)
     │                                          │  not solved within the first-response time,
     │                                          │  or needs a code change or data fix
     │                                          ▼
     │                                     Engineering (platform_engineer)
     │                                          │  suspected data exposure, outage in school
     │                                          │  hours, or any P1
     ▼                                          ▼
Principal / owner ──phone (P1/P2)──────▶ Incident lead (platform owner) ──▶ incident record,
                                          CERT-In 6-hour clock if reportable (docs/11 §7, R5)
```

| Level | Who (role in `apps/api/app/platform/roles.yaml`) | Takes over when | Pilot person |
|---|---|---|---|
| 1. Support | `support_agent` (reads and answers tickets, requests support access, reads incidents) | Every new ticket | `{{support_person}}` (docs/11 §9: initially the founder) |
| 2. Engineering | `platform_engineer` | The first-response time passes without a fix, or the fix needs code, a data correction or a job re-run | `{{engineer}}` |
| 3. Incident lead | `platform_owner` | Any P1; any suspected personal-data breach (always P1, breach runbook §2); outage in school hours | `{{owner}}` |
| School side | The school's owner or principal (holds `support.manage`) | Decides support access; receives breach notices; signs off fixes to official records | `{{school_contact}}` |

**Moving a ticket up a level** is a change of priority or assignee on the ticket, with an internal
note saying why (operators' internal notes are never shown to the school). **A suspected breach
leaves the ticket system:** open an incident in the operator console straight away (T0 = when it
was noticed) and follow [04-incident-rehearsal.md](04-incident-rehearsal.md) and the
[breach runbook](../legal/breach-runbook.md); the ticket only points to the incident.

## 4. What operators watch

- The operator dashboard shows open tickets by priority and the number past their resolution
  target (`tickets_sla_breached`, `apps/api/app/platform/dashboard.py`).
- **A P1 ticket alerts the on-call** (FR-PLT-145, wave A2): opening one, or raising a ticket to P1,
  fires the alarm `<prefix>-support-p1-ticket` on the alarm topic that also carries the incident
  clocks (an e-mail per alarm in the pilot, docs/11 §6). It names ids only; read the ticket in the
  console. The alarm works only where the AWS alarms are deployed and somebody is subscribed, so
  the school is still told to **phone** for P1. P2-P4 tickets alert nobody: the support person
  checks the queue at the start, middle and end of each school day.
- **A resolved ticket closes by itself** after 7 days on which nobody wrote on it (FR-PLT-144; daily
  job `support.auto_close`). A reply from the school before that reopens it; a closed ticket stays
  closed and the school opens a new one. Closed tickets are deleted one year after closing by the
  daily job `support.purge_closed` (`retention_days_after_close: 365`).

## 5. What the pilot school receives (one page, to fill in)

> **Getting help with SchoolOS**
>
> - In SchoolOS: open **Support** and describe the problem. Do not type a child's name, date of
>   birth, Aadhaar or phone number; use the student's SchoolOS ID.
> - E-mail: `{{support_email}}`. WhatsApp: `{{support_whatsapp}}`. We answer 08:00-18:00,
>   Monday to Saturday.
> - **Urgent** (nobody can sign in, or you think data has been seen by someone who should not
>   see it): phone `{{support_phone}}`, any time.
> - We never look at your school's records without your approval in SchoolOS, and you can see
>   and stop every support access.
> - Your contact at SchoolOS for anything else: `{{owner}}`.

## 6. Points to decide

1. **DECIDE (owner):** the support e-mail, WhatsApp number (or none) and phone number, and who
   answers each (levels 1-3 of §3).
2. **DECIDE (owner):** the hours (proposal: 08:00-18:00 IST, Monday to Saturday; P1 phone any time).
3. **DECIDE (owner):** which response figures to promise (§2).
4. Built in wave A2: the P1 ticket alert and the 7-day auto-close (§4). **DECIDE (owner):** who is
   subscribed to the alarm topic during the pilot.
5. **DECIDE (lawyer):** whether the support figures belong in the subscription terms
   ([terms template](../legal/terms-of-service-template.md)) as commitments or only as targets.
