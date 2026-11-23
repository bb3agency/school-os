# Pilot-gate tracker (one page)

> **DRAFT for the owner and legal review; not legal advice.** Every box of the pilot-ready gate
> in [docs/14 §3](../14-roadmap.md#3-pilot-ready-gate-before-any-real-student-data) is still
> unticked on `main` 96cbe101 (2026-11-23). This page says, for each, what evidence closes it and
> who must act. Only the lead ticks docs/14; the detailed status with repository evidence is
> [docs/security/pilot-readiness-checklist.md](../security/pilot-readiness-checklist.md) (same row
> numbers). No real student data until every row is closed (invariant 11).

Who: **Owner** (product owner / platform owner), **2nd op** (second platform owner), **CA**
(chartered accountant), **Lawyer** (one-time review, D30), **School** (pilot school's owner or
principal), **Eng** (engineering), **Ops** (someone with AWS and Google Cloud access).

| # | Gate item | Evidence that closes it | Who | Draft or tool |
|---|---|---|---|---|
| 1 | SEC-001..017, 021..024, 026..029 verified | Green `make test-security`; Terraform apply records for SEC-005/011/012/022/023/027; GitHub push protection on (SEC-009); staging restore drill and the tabletop (SEC-024) | Eng, Ops | [controls-evidence.md](../security/controls-evidence.md) |
| 2 | Restore drill within RPO/RTO, recorded | A staging PITR drill recorded in Drills (RPO ≤ 15 min, RTO ≤ 4 h) and its file in `docs/security/drills/` | Ops, Eng | [drills runbook §3](../runbooks/drills.md) |
| 3a | Incident runbook rehearsed incl. CERT-In 6 h | A passing drill report (`cert_in_reported` ≤ 360 min) and the drill file in `docs/security/drills/`; postmortem | Owner, 2nd op, School (Part B) | [04-incident-rehearsal.md](04-incident-rehearsal.md) |
| 3b | CERT-In point of contact designated | Designation in the console (Drills); CERT-In's acknowledgement of the registration | Owner | [04 §1 P2-P3](04-incident-rehearsal.md) |
| 4a | DPA signed with the school | Signed DPA with Annexes A-E; date recorded in Privacy → DPDP readiness (`dpa_signed`) | Owner, School, Lawyer (review) | [dpa-template.md](../legal/dpa-template.md) |
| 4b | Parent and staff notices issued | Notices issued by the school; recorded in Privacy → Notices (template version stored) | School | [notice templates](../legal/README.md) |
| 4c | DPIA completed | Signed DPIA; date recorded (`dpia_done`) | School, Owner, Lawyer (§0) | [02-dpia-pilot-school.md](02-dpia-pilot-school.md) |
| 5a | Sub-processor list shared | The list sent with the DPA as Annex C | Owner | [03-sub-processors.md](03-sub-processors.md) |
| 5b | Vertex AI ZDR done; `SOS_LLM_ZDR_CONFIRMED` | Caching disabled, request-response logging off, Google's answer on the abuse-monitoring exception; then the flag set (only needed if Ask is on at the pilot) | Ops, Owner | [docs/10 §11.1](../10-infrastructure-and-devops.md) |
| 6 | Live model evaluation passed on Vertex AI | `make eval-live-preflight` says READY, then `make eval-live EVAL_SUITE=full` passes every gate per role; chosen models in `models.yaml` (only if Ask is on) | Eng, Ops | [docs/06 §13.7](../06-rag-architecture.md) |
| 7a | MFA on all operator access | Prod operator pool `mfa_configuration = ON` applied; every operator enrolled | Ops | `infra/terraform/envs/prod` |
| 7b | Production accounts set up | Prod Terraform applied; operator accounts created | Ops | `infra/terraform/envs/prod` |
| 7c | Break-glass tested | One support access requested, approved by a synthetic school, used and seen in its audit log, in prod; then purged | Owner, Ops | `apps/api/app/breakglass/` |
| 7d | Two active platform owners | A second `platform_owner`, appointed ≥ 7 days before needed | Owner | `apps/api/app/platform/roles.yaml` |
| 8 | Invoice number format and GST confirmed | CA's written answer on `SOS/26-27/000123`, GST registration, SAC and invoice wording; `billing.yaml` changed only after it | Owner, CA | `apps/api/app/platform/billing.yaml` |
| 9a | Data-handling permission documented | The letter signed as DPA Annex E, its (to confirm) points settled | Owner, School | [01-data-handling-permission.md](01-data-handling-permission.md) |
| 9b | Synthetic data purged from prod | Output of `make synthetic-check` in prod, exit 0, kept | Ops | `apps/api/app/devtools/synthetic_check.py` |
| 10a | Staff training done | Training session held with the pilot school's office from the role guides; attendance noted | Owner, School | [docs/guides/](../guides/README.md) |
| 10b | Support channel and escalation defined | The one-page support sheet with real numbers and names given to the school | Owner | [05-support-and-escalation.md](05-support-and-escalation.md) |

## What the owner can do this week without AWS

Rows 3b, 4a-4c, 5a, 7d, 8, 9a and 10b need only decisions, signatures and a CA. Rows 1, 2,
5b, 6, 7a-7c and 9b need AWS or Google Cloud. Row 3a needs the second operator (7d) first.
Rows 5b and 6 can be skipped for the pilot if "Ask the school" stays off (**DECIDE**), but
docs/14 §3 lists them, so the lead must then reword or waive them.
