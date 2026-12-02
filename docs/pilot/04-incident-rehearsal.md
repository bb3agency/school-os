# Incident rehearsal for the pilot: CERT-In 6-hour flow (session plan)

> **DRAFT for the owner and legal review; not legal advice.** Written by SchoolOS engineering
> (wave F16, lead decision D105) for the gate row "Incident runbook rehearsed, including the
> CERT-In 6-hour flow; CERT-In point of contact designated" (docs/14 §3). Time limits are only
> those [docs/08](../08-privacy-and-compliance.md) §3 and §6 record. Synthetic schools and
> made-up facts only (invariant 11).

| Field | Value |
|---|---|
| Version | 0.1 (2026-11-23) |
| What it adds | A half-day session plan for the people of a small team, built on what already exists: the step-by-step script [docs/security/incident-drill.md](../security/incident-drill.md) (steps 1-16), the console drill mode in [docs/runbooks/drills.md](../runbooks/drills.md) and the [breach runbook](../legal/breach-runbook.md). It does not repeat their steps; it says who sits where, in what order, for how long, and what evidence closes the gate |
| Built pieces used | Operator console Incidents and Drills (`/{locale}/platform/incidents`, `/{locale}/platform/drills`; `apps/api/app/platform/incidents.py`, `drills.py`, `drills.yaml`; FR-PLT-090..105); the school's breach register (`/{locale}/privacy/breaches`; `apps/api/app/privacy/`; FR-DPDP-030..038); clock alerts (`apps/api/app/platform/incident_alerts.py`, docs/11 R13); ADR-0050, ADR-0054 (D48), D49 |
| Automated half (run first) | `apps/api/tests/platform/test_incident_drill.py` (16 steps on a pinned clock; last report [2026-11-01](../security/drills/2026-11-01-incident-drill.md): 16 of 16 passed, "tabletop with real people has not been held yet") |

## 1. Before the day (owner, at least 7 days ahead)

| # | Who | What | Why | Done when |
|---|---|---|---|---|
| P1 | Owner | Make sure there are **two** platform operators who can confirm (owner or engineer), each role **at least 7 days old**, the second not granted by the first | The second confirmation refuses a role younger than 7 days or one granted by the first confirmer (`two_person` in `apps/api/app/platform/roles.yaml`; docs/16 §5.19) | Both appear in the operator list with the right roles and dates |
| P2 | Platform owner | **Designate the CERT-In point of contact** in the console: Drills → CERT-In point of contact → Designate (name and role only; digits and e-mail addresses are refused) | A drill report cannot pass without one (FR-PLT-099); the gate asks for it | The Drills page shows the contact; audit `incident.cert_in_contact_designated` |
| P3 | CERT-In point of contact | **DECIDE (owner):** register SchoolOS's point of contact with CERT-In itself, through CERT-In's own process. The console only records who it is | docs/08 §6 PRV-017 (April 2022 CERT-In directions) commits SchoolOS to a point of contact registered with CERT-In | CERT-In's acknowledgement kept outside the repository |
| P4 | Engineering | Run `uv run pytest apps/api/tests/platform/test_incident_drill.py apps/api/tests/platform/test_drills.py -q` on the release that will run the pilot | Proves the product does what the session will rely on | Both pass; record the commit |
| P5 | Facilitator | Print the scenario of [incident-drill.md §3](../security/incident-drill.md#3-scenario-inject-at-t0), this plan, runbook templates A and D, and the roles table below | | |
| P6 | School DPO / principal (optional) | A person from the pilot school, or someone playing them, with a signed-in account on a synthetic school (`make seed-synthetic` or `make seed-demo`, locally or on staging) holding `privacy.breach.manage` | Part B rehearses the school's own duties | Can open Privacy → Breach register |

## 2. Roles (a team of three can play all of them)

| Role | Played by | During the session |
|---|---|---|
| Incident lead (operator 1) | Platform owner | Opens the drill incident, adds schools, first confirmation, CERT-In decision, closes |
| Second operator (operator 2) | Second platform owner or engineer | Second confirmation; tries the refusals |
| CERT-In point of contact | The person designated in P2 (may be the incident lead) | Fills CERT-In's incident form **as a draft**; never submits it in a drill |
| Comms | Anyone not the lead | Keeps the timeline sheet; "phones" the schools with runbook template A |
| School DPO / principal | The school's person (Part B) | Records the school's breach and its duties |
| Facilitator / timekeeper | Someone outside the above | Gives the injects, calls the time, keeps the evidence, decides pass or fail |

## 3. The session (about 3 hours 30 minutes, real clock)

The drill report measures every step from the real T0 you enter, against the targets of
`apps/api/app/platform/drills.yaml`. All targets except the school-notice target (24 hours after
the second confirmation) fall inside a half-day; the school notice is recorded within the session
anyway.

### Part A: SchoolOS side, in drill mode (operator console)

| Clock | Step | Who | Script step | Target (`drills.yaml`) |
|---|---|---|---|---|
| T0 = 10:00 | Facilitator reads the inject; everyone writes down T0 | Facilitator | §3 | |
| T0 + 0-15 min | Open the incident **with "This is a drill" ticked** (cannot be changed later), T0 as noticed, CERT-In possibly required, summary in categories and counts | Incident lead | 1 | `record_opened` ≤ 15 min |
| T0 + 15-30 min | Record step `poc_contacted` (Drill report → Record a step) | Incident lead | 2 | |
| T0 + 30-60 min | Decide whether it is reportable to CERT-In; record step `cert_in_decision` | Lead + POC | 2 | `cert_in_decision` ≤ 60 min |
| T0 + 30-60 min | Add the two synthetic schools (one shared, one dedicated row) with categories, approximate people, window | Incident lead | 4 | `school_listed` ≤ 60 min |
| T0 + 45-60 min | First confirmation by the lead; the lead tries to confirm again (must be refused, 409 `same_operator`); second operator confirms (= C) | Both operators | 5 | `confirmed` ≤ 60 min |
| T0 + 1-2 h | Contain (talk through docs/11 R5 and R7: revoke the link, rotate keys, switch off the flag); set status `contained`; record `evidence_preserved` | Lead | 3 | `contained` ≤ 120 min |
| T0 + 1-2 h | Try to close the incident now (must be refused 409 `incident_cert_in_unreported` and `incident_school_not_notified`) | Lead | 13b | |
| T0 + 2-2.5 h | "Phone" each school with template A; record `schools_phoned`; record both schools as told ("Record schools told"; in a drill no school ever sees the notice, FR-PLT-091) | Comms | 7 | `schools_notified` ≤ C + 24 h |
| T0 + 2.5-3 h | Fill CERT-In's incident form as a draft (template D, categories and counts only); **do not submit it**; record the time the draft was ready as `cert_in_reported_at` | POC | 8 | `cert_in_reported` ≤ 360 min |
| T0 + 3-3.25 h | Status `resolved`, then `closed`; try to edit the closed record (409 `incident_closed`); one operator asks to reopen, the other confirms; withdraw or close again | Both | 13, 14, 15 | |
| T0 + 3.25-3.5 h | Read the drill report (Incident → Drill report, or `GET /api/v1/platform/incidents/{id}/drill-report`); check the platform audit for the incident (step 16) | Facilitator | 16 | Report passes |

### Part B: the school's side (run in parallel from T0 + 1 h, or as a second session)

A drill never reaches a school, so the school's duties are rehearsed by the school recording a
breach **by hand**, as a dedicated-tier school would (breach runbook §3).

| Clock (school's T0 = when it was "told") | Step | Who | Done when |
|---|---|---|---|
| + 0-30 min | Privacy → Breach register: record a new breach with when it was noticed, what happened, data kinds, rough numbers (categories and counts only) | School DPO | The breach shows its duties: Board notice (overdue after 24 h, a SchoolOS default, **to confirm**), detailed report 72 h, affected people "without delay" |
| + 30-60 min | Open the drafts: family notice (template B) and Board outline (template C); turn the family notice into a parent-notice draft (it then goes through normal notice approval; nothing is sent) | School DPO | Draft visible under Notices, unsent |
| + 60-90 min | Record the Board notice and the families told (made-up times and methods) | School DPO | Both duties recorded, not overdue |
| + 90-120 min | Record the detailed report; close the school's breach | School DPO | Closed; no further reminders |

The reminders at 24 and 60 hours (FR-DPDP-035) cannot be seen in a half-day; they are covered by
`tests/privacy/test_breach_clocks.py` and the automated drill.

## 4. Pass criteria

- The drill report passes: every `drills.yaml` target met and a CERT-In contact designated
  (FR-PLT-099). In particular `cert_in_reported` ≤ 360 minutes from T0.
- Two different eligible operators confirmed; the same-operator confirmation was refused.
- Closing was refused while CERT-In or a school was owed a notice; the closed record refused
  edits; the reopen needed the second operator.
- Part B: the school recorded every duty and closed its breach.
- No name, phone number, e-mail address or record text appears in any summary or audit entry.

## 5. Evidence to keep (closes the gate row)

| Evidence | Where it goes |
|---|---|
| Drill report (printout or JSON of `GET /api/v1/platform/incidents/{id}/drill-report`) | `docs/security/drills/<date>-incident-drill.md`, with the facilitator's notes, roles (role names, not people's names), pass or fail per step, gaps and actions |
| The CERT-In form draft | Kept by the POC outside the repository (it is a rehearsal artefact, not a filing) |
| The CERT-In point-of-contact designation | The Drills page; audit `incident.cert_in_contact_designated`; CERT-In's acknowledgement of P3 outside the repository |
| Platform audit CSV for the incident and the school's audit for its breach | Attached to the drill file (IDs and codes only) |
| The postmortem (step `postmortem_done`) | Written within 5 working days, outline in §6 |

## 6. Postmortem outline

Fill in [docs/templates/incident-postmortem.md](../templates/incident-postmortem.md) (the file
`apps/api/app/platform/drills.yaml` names for the `postmortem_done` step). It is blameless, holds no
personal data and follows this outline:

1. Summary: what happened, T0, severity, schools affected (codes and counts).
2. Timeline from the drill report, with the targets met and missed.
3. What went well; what slowed us down.
4. Root cause (for a real incident) or gaps found (for a drill).
5. Actions, each with an owner and a date; product changes get an FR id.
6. Whether the runbook, the script or `drills.yaml` needs to change.

## 7. Points to decide

1. **DECIDE (owner):** who is the CERT-In point of contact, and registering them with CERT-In (P2, P3).
2. **DECIDE (owner):** who is the second operator (gate row 7d); the 7-day role age means they must be appointed at least a week before the session.
3. **DECIDE (lawyer):** whether the school must report its own incidents to CERT-In (breach runbook §1 "to confirm"), and the Board's prescribed form and channel (template C).
4. **DECIDE (owner):** the 24-hour Board-notice default shown to schools (a SchoolOS default, docs/08 §3 Rule 7 says "without delay").
5. **DECIDE (owner):** whether to run Part B with the pilot school's own DPO or with a stand-in.
