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
| 7e | Virus scanner running | `SOS_AV_SCANNER=clamav` in staging and prod with a clamd the worker reaches, and one clean and one EICAR test file scanned. Without it no upload and no generated PDF (certificate, receipt) becomes available. **Owner decides** the cost: a clamd service needs about 2 GB of memory (shared tier: a small Fargate service, not in Terraform yet; dedicated host: `t3.large`) | Owner, Eng, Ops | [docs/10 §11.2](../10-infrastructure-and-devops.md) |
| 8 | Invoice number format and GST confirmed | CA's written answer on `SOS/26-27/000123`, GST registration, SAC and invoice wording; `billing.yaml` changed only after it | Owner, CA | `apps/api/app/platform/billing.yaml` |
| 9a | Data-handling permission documented | The letter signed as DPA Annex E, its (to confirm) points settled | Owner, School | [01-data-handling-permission.md](01-data-handling-permission.md) |
| 9b | Synthetic data purged from prod | Output of `make synthetic-check` in prod, exit 0, kept | Ops | `apps/api/app/devtools/synthetic_check.py` |
| 10a | Staff training done | Training session held with the pilot school's office from the role guides; attendance noted | Owner, School | [docs/guides/](../guides/README.md) |
| 10b | Support channel and escalation defined | The one-page support sheet with real numbers and names given to the school | Owner | [05-support-and-escalation.md](05-support-and-escalation.md) |

## What only Terraform or a live AWS account can show

Read and unit-tested in wave P1 (docs/03 §3.96), never run. Tick each in staging before prod.

- [ ] `terraform fmt -check`, `validate`, `tflint` and `terraform test` pass in CI on the P1 changes (Terraform is not installed on the development PC).
- [ ] The `db-bootstrap` task succeeds with the RDS master user, then the migrate task (tested here with a non-superuser admin, not on RDS).
- [ ] The api, worker, beat and web tasks can write to `/tmp` on Fargate (`VOLUME ["/tmp"]` in the images) and reach the healthy state.
- [ ] One audit archive with its signature is written to the Object Lock bucket, its retain-until date is the bucket's period, and `audit.verify_all_chains` reads it back.
- [ ] Asking S3 for a file that does not exist (an upload never sent) gives the normal "not uploaded" answer, not an error (roles may list only under a prefix).
- [ ] A document upload from the browser, its scan, a PDF export and an invoice PDF all work with the task roles; CloudTrail shows no `AccessDenied` from a SchoolOS role.
- [ ] Each metric filter counts a synthetic log line, each alarm reaches the on-call e-mail, and the two "missing run" alarms clear after the first night.
- [ ] A deployment of beat stops the old task before the new one starts.
- [ ] A job longer than 2 minutes that is cut off by a deploy (Fargate stops a task after 120 s, jobs may run 15 minutes) runs again after the 2-hour broker time-out. If that is too long for the school, decide on Celery's soft shutdown.
- [ ] The first release tag: `release.yml` stops when `production` has no required reviewer, and waits for an approval when it has one (FR-REL-006; required reviewers on a private repository need GitHub Enterprise, **owner decides** before the first tag).
- [ ] `deploy-dedicated.yml`, started from a release tag, assumes the fleet role, upgrades a test host and its output appears in `/schoolos/dedicated/deploy`.
- [ ] Parent pages answer on `public_domain`, certificate checks on `verify_domain`, and neither answers on the staff host.
- [ ] Operators sign in on the staff host (`https://<app_domain>/platform`). `admin_domain` reaches the same app, but a sign-in started there ends on the staff host without its cookie; redirect it or drop the name.

## What the owner can do this week without AWS

Rows 3b, 4a-4c, 5a, 7d, 8, 9a and 10b need only decisions, signatures and a CA. Rows 1, 2,
5b, 6, 7a-7c, 7e and 9b need AWS or Google Cloud. Row 3a needs the second operator (7d) first.
Rows 5b and 6 can be skipped for the pilot if "Ask the school" stays off (**DECIDE**), but
docs/14 §3 lists them, so the lead must then reword or waive them.
