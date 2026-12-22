# Pilot-gate paperwork (drafts)

> **DRAFT for the owner and legal review; not legal advice.** SchoolOS has no lawyer (owner
> decision D30). These drafts were written by engineering in wave F16 (lead decision D105) from
> the product as built on `main` 96cbe101 (2026-11-23); every statement about the product names
> the code, setting, ADR or test it comes from, and statements about the law rest on
> [docs/08](../08-privacy-and-compliance.md). Points marked **DECIDE** need the owner, the pilot
> school or a lawyer.

They cover the items of the pilot-ready gate ([docs/14 §3](../14-roadmap.md#3-pilot-ready-gate-before-any-real-student-data))
that had no draft yet, or whose draft needed a pilot-specific companion. They do not tick any box
in docs/14; the lead does that.

| File | Gate item (docs/14 §3) | What it is | Builds on |
|---|---|---|---|
| [01-data-handling-permission.md](01-data-handling-permission.md) | Data-handling permission for imports and photos | Cover sheet: the letter already exists; this re-checks it against the code (it matches), lists the pilot values and the decisions | [docs/legal/data-handling-permission.md](../legal/data-handling-permission.md) (D81) |
| [02-dpia-pilot-school.md](02-dpia-pilot-school.md) | DPIA completed | The school's DPIA pre-filled: data classes, purposes, 16 risks with the controls and the tests that prove them, residual risk | [docs/legal/dpia-template.md](../legal/dpia-template.md), `apps/api/app/privacy/record_classes.yaml` |
| [03-sub-processors.md](03-sub-processors.md) | Sub-processor list shared | Every third party, derived from the settings and config files, with when each is switched on | [docs/08 §1](../08-privacy-and-compliance.md) |
| [04-incident-rehearsal.md](04-incident-rehearsal.md) | Incident runbook rehearsed (CERT-In 6 h); CERT-In point of contact | A half-day session plan: preparation, roles, timed steps in the console's drill mode, the school's side, evidence, postmortem outline | [incident-drill.md](../security/incident-drill.md), [drills runbook](../runbooks/drills.md), [breach runbook](../legal/breach-runbook.md) |
| [05-support-and-escalation.md](05-support-and-escalation.md) | Support channel and escalation path | Channels, priorities and response times as configured, escalation levels, the one-page sheet for the school | docs/16 §15, docs/11 §9, `apps/api/app/platform/support.py` |
| [06-pilot-gate-tracker.md](06-pilot-gate-tracker.md) | All | One page: every open gate row, the evidence that closes it and who acts | [pilot-readiness-checklist.md](../security/pilot-readiness-checklist.md) |
| [07-guided-walk.md](07-guided-walk.md) | None: for showing SchoolOS to a school before a pilot | A 20-minute and a 7-minute walk of the demo school, step by step, with what to say, what needs outside set-up and the questions a principal asks; a test keeps its names true | [presenting-schoolos.md](../guides/presenting-schoolos.md), [demo-school.md](../guides/demo-school.md) |

## Gaps between the docs and the code found while writing

Recorded here so the lead can decide; none of them was changed in this wave.

1. docs/14 §3 still says the data-handling permission is "not drafted yet"; it exists since
   2026-11-08 (D81).
2. Closed in wave A2 (D107): the postmortem template `drills.yaml` names now exists
   ([docs/templates/incident-postmortem.md](../templates/incident-postmortem.md)).
3. Closed in wave A2 (D107): docs/16 §15 now states the support targets in calendar hours, as the
   code counts them (the owner may still choose school hours), and resolved tickets close by
   themselves after 7 quiet days ([05 §2, §4](05-support-and-escalation.md)).
4. Closed in wave A2 (D107): a P1 support ticket alerts the on-call through the CloudWatch alarm
   topic ([05 §4](05-support-and-escalation.md)).
5. Closed in wave A2 (D107): docs/08 §1 says the SchoolOS Razorpay account is built and off by
   default ([03 §3](03-sub-processors.md)).

## Conventions

As in [docs/legal/README.md](../legal/README.md): placeholders are `{{name}}`, English only
(ADR-0036), no personal data in the repository; completed and signed copies belong to the owner
and the school, outside the repository.
