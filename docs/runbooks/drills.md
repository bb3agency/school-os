# Runbook: incident and restore drills

| Field | Value |
|---|---|
| Version | 0.1 (2026-11-16, wave F11-E as built) |
| Purpose | Close two pilot gates of docs/14 §3: "Restore drill completed within RPO/RTO; results recorded" and "Incident runbook rehearsed, including the CERT-In 6-hour flow; CERT-In point of contact designated" |
| Requirements | FR-PLT-090..105 (docs/03 §3.61), SEC-024, NFR-AVL-003, NFR-AVL-005; docs/08 PRV-017 |
| Where | Operator console: **Drills** (`/{locale}/platform/drills`) and **Incidents** (`/{locale}/platform/incidents`) |
| Config | `apps/api/app/platform/drills.yaml` (steps, targets, checklist) |
| How often | Before the first pilot school goes live, then quarterly (docs/11 §10) |

> Use synthetic schools and made-up facts only (invariant 11). Every text is categories and
> counts; the CERT-In contact is a name and a role, never a phone number or e-mail address.

## 1. Before any drill: designate the CERT-In point of contact

1. A **platform owner** opens Drills → CERT-In point of contact → Designate (fresh sign-in).
2. Type the person's name and role (for example "security lead"). Digits and e-mail addresses are
   refused; reach the person through the on-call list.
3. To hand over, designate the new person: the previous designation ends and the audit shows
   `incident.cert_in_contact_designated` with `replaced: true`.

A drill report does not pass while no contact is designated (FR-PLT-099).

## 2. Incident drill (CERT-In 6-hour flow)

Follow the tabletop script, [docs/security/incident-drill.md](../security/incident-drill.md), with
these differences:

1. **Open the incident as a drill**: Incidents → Open incident, tick "This is a drill". It cannot
   be changed afterwards. Pick the synthetic schools of `make seed-synthetic` (or a dedicated
   deployment row) as the affected schools.
2. **What is the same:** T0, the CERT-In clock (T0 + 6 h), the two-operator confirmation, the
   school-notice clock (C + 24 h), the close gate and the locked close and reopen.
3. **What is different:** no school ever sees a drill (its breach register pulls nothing, no
   school notification is sent) and no clock alert pages the on-call. Record the schools as told
   with "Record schools told" (dedicated-host style), as the comms role would after phoning them.
   Step 6 and 15b of the script (the school's own breach register) are therefore rehearsed on a
   real-incident tabletop or in `apps/api/tests/platform/test_incident_drill.py`, not in a drill.
4. **Record the hand-kept steps** on the incident page → Drill report → Record a step, with the
   time each happened: CERT-In contact reached, CERT-In decision, evidence preserved, schools
   phoned, postmortem written. SchoolOS records the other steps itself as you take them (record
   opened, first school listed, both confirmations, contained, CERT-In reported, every school
   notified, resolved, closed).
5. **Close the drill** as a real incident (CERT-In report time recorded, every school told).
6. **Read the drill report**: each step with its minutes from T0 and every target of
   `drills.yaml` with met / missed / not reached. The CERT-In target is 360 minutes from T0.
7. **Keep the evidence**: save the report (print the page or `GET
   /api/v1/platform/incidents/{id}/drill-report`) as
   `docs/security/drills/<date>-incident-drill.md` with the facilitator's notes and pass/fail.

## 3. Restore drill (RPO and RTO)

Targets (docs/10 §10, §15.3; `drills.yaml`): shared tier and staging RPO ≤ 15 min, RTO ≤ 4 h;
dedicated tier RPO ≤ 15 min, RTO ≤ 8 h. RPO = failure - backup point; RTO = restore finished -
failure.

1. **Local rehearsal (optional, any time):** `make restore-drill` (`SOS_ENV=local`; throwaway
   testcontainers Postgres, synthetic data; never a real database or a Docker volume). The last
   line of its output is JSON; `control_plane_record` holds the figures to record (environment
   `local`, backup point, restore start and finish, the checklist, the result). A local drill is a
   lower bound only: no download, host rebuild or connection switch.
2. **Staging PITR drill (shared tier):** docs/10 §9 and docs/11 R6. Note the simulated failure
   time, the PITR point (backup point), when the restore started and when the restored instance
   passed its checks and served again.
3. **Dedicated-host drill:** docs/10 §15.3 and docs/11 R11 (`restore.sh --latest` on a scratch
   host, and a WAL-G point-in-time restore to a host rebuilt from Terraform). Note the host label.
4. **Record it:** Drills → Record restore drill (`platform.drills.manage`, fresh sign-in). Enter
   the environment (and host label for a dedicated host), the four times, every check of the
   checklist (pass, fail or skipped; application health is skipped on a local drill) and the
   result. A drill with a failed check is recorded as failed. Records cannot be changed; record
   a corrected drill again and explain it in the drill file.
5. **Read the result:** the list shows the achieved RPO and RTO against the targets. Keep the
   details in `docs/security/drills/<date>-<env>-restore-drill.md`
   ([TEMPLATE](../security/drills/TEMPLATE.md)).

## 4. Who can do what

| Action | Permission | Roles |
|---|---|---|
| Open a drill incident, record drill steps | `platform.incidents.manage` (step-up) | platform owner, platform engineer |
| Read a drill report, the CERT-In contact | `platform.incidents.read` | owner, engineer, support agent, viewer |
| Designate the CERT-In contact | `platform.incidents.contact` (step-up) | platform owner |
| Record a restore drill | `platform.drills.manage` (step-up) | owner, engineer |
| Read restore drills | `platform.drills.read` | owner, engineer, viewer |
