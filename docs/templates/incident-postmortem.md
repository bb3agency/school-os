# Incident postmortem: <incident id>, <YYYY-MM-DD>

Use this template after every SchoolOS incident of severity P1 or P2 and after every incident drill
(docs/11 §7; docs/runbooks/drills.md; the `postmortem_done` step in
`apps/api/app/platform/drills.yaml`). Save it as `docs/security/drills/<YYYY-MM-DD>-incident-drill.md`
for a drill; for a real incident keep it with the incident's evidence, outside the repository,
until the incident lead has agreed what may be published.

**Blameless.** Write what happened and why the system allowed it, not who made a mistake. Name roles
(incident lead, second operator), not people.

**No personal data.** Ids, codes, counts and times only: no student, parent or staff name, phone
number, e-mail address, Aadhaar digit or record text, and no screenshot that shows one. The incident
record in the console follows the same rule.

Real incident or drill: **REAL | DRILL**

## 1. Summary

| Item | Value |
|---|---|
| Incident id (operator console) | |
| T0: when SchoolOS noticed (IST) | |
| Severity | P1 / P2 / P3 / P4 |
| What happened, in two or three sentences | |
| Schools affected (school codes and how many) | |
| Kinds of data and approximate number of people | |
| Reported to CERT-In (needed or not, when) | |
| Contained · resolved · closed (IST) | |

## 2. Timeline

From the drill report or the incident page and the platform audit log, in IST.

| Time | After T0 | What happened | Where it is recorded |
|---|---|---|---|
| | 0 | Noticed | |
| | | Incident record opened | |
| | | Contained | |
| | | CERT-In told | |
| | | Affected schools confirmed by two operators | |
| | | Each school notified | |
| | | Resolved, closed | |

| Target | Allowed | Took | Met |
|---|---|---|---|
| CERT-In report (T0 + 6 hours) | 6 h | | yes / no / not required |
| School notice (second confirmation + 24 hours) | 24 h | | yes / no |
| The other timed steps of the drill report | | | |

## 3. What went well, what slowed us down

- Went well:
- Slowed us down:

## 4. Root cause (real incident) or gaps found (drill)

What let it happen, what let it go unnoticed until T0, and how we know (the evidence kept, by id).

## 5. Actions

Each has one owner and a date. A change to the product gets a requirement id (docs/03).

| Action | Owner (role) | Due | Requirement or issue | Done |
|---|---|---|---|---|
| | | | | |

## 6. Changes to the runbook, the script or the drill

Whether docs/11 §7 and §8, `docs/security/incident-drill.md`, `docs/legal/breach-runbook.md` or
`apps/api/app/platform/drills.yaml` must change, and the commit that does it. "None" is an answer.
