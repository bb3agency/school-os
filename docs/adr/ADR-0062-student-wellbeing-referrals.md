# ADR-0062: Student wellbeing referral register (restricted, behind a per-school switch)

| Field | Value |
|---|---|
| Status | Accepted (lead, 2026-11-15; docs/14 D89, PO to confirm). **Release gate: the privacy review below.** Built behind a per-school switch that is off by default; no school turns it on until the privacy review accepts this ADR |
| Date | 2026-11-15 |
| Deciders | Lead engineer |
| Amends / supersedes | Adds a new restricted data class (CLAUDE.md §2 "new data class"); no change to the authorization model, [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) (no definer function or policy) or [ADR-0048](ADR-0048-dpdp-processor-pack-and-data-principal-requests.md) (one more contributor) |

## Context

The Supreme Court's interim guidelines on student mental health, *Sukdeb Saha v. State of Andhra Pradesh*, 2025 INSC 893 (25 July 2025), bind every educational institution until a law replaces them. According to secondary summaries (LiveLaw, Verdictum, SC Observer, read 2026-11-15; the judgment text was not checked, so the wording below is unverified), they ask schools for:

- a counsellor for 100 or more students, or referral links for smaller schools;
- written protocols for immediate referral to mental health services, hospitals and helplines;
- confidential support;
- anonymised records and a yearly report of wellness work and referrals (guidelines 2, 3, 5, 10).

SchoolOS now keeps the school-level evidence: services, policy, training, confirmations. That part holds no student data (`app.compliance.wellbeing`, FR-WEL-001..030).

A school that refers a child also needs to remember the referral: when it happened, to which service, and when to follow up. That is a record about one child's mental health, the most sensitive data the product would hold. It is not a diagnosis, but its existence alone reveals that the child needed support. Insights (M5) is purpose-limited to education and child safety (invariant 14), but its readers are class teachers and its outputs feed timelines and counts. A referral must reach far fewer people.

## Decision

1. **A separate module, `app.wellbeing`, owns the register.** Its tables are `sis.wellbeing_referrals` and `sis.wellbeing_referral_settings` (migration `0116_wellbeing`). It lives outside `insights`, so no early-warning rule, timeline, count, brief or Ask source can read it. It lives outside `compliance`, so the school-level checklist stays free of student data. Other modules may not import it, except the app entry point, the school's full export and the worker. `tests/wellbeing/test_boundaries.py` pins this list, and import-linter keeps its internals private.
2. **Minimal fields, record class `wellbeing_referrals`, C3 restricted.** A referral holds:
   - the student;
   - the date referred;
   - the service from the school's wellbeing list (an in-house or external counsellor, a mental health service, a hospital or a helpline);
   - who referred (the signed-in member);
   - the follow-up date;
   - the status (`open`, `followed_up`, `closed`, with the closing date);
   - an optional **follow-up note of at most 200 characters**.

   The register has no diagnosis, no reason field and no free notes. The note is refused if it contains a full Aadhaar number. It is stored only as AES-256-GCM ciphertext under the school's DEK and re-encrypted on key rotation (`wellbeing_referrals`).
3. **Who.** The new permission `wellbeing.referral.manage` (sensitivity `critical`) goes only to the `principal` system role. The service also requires **either the `principal` role or being the counsellor the principal designated** in the register's settings. Anyone else who holds the permission through a custom role gets 403 `not_designated_counsellor`. FR-IAM-010 fixes the tenant role keys, so there is no tenth system role. The designated counsellor gets the permission through a custom role, which needs `student.read_basic` for the students they follow. Students outside the caller's reach answer 404 (SEC-015). Only the principal switches the register on or off and designates the counsellor, and only after a recent MFA sign-in.
4. **Per-school switch, off by default.** While the register is off, every referral route answers 404 `module_hidden`; only the settings are readable, so the principal can turn it on. Switching it off hides the register, and the rows are kept until their retention ends.
5. **Never anywhere else.** The register is never used in Ask, prints, messages (WhatsApp or in-app), parent pages, insights, analytics, dashboards, inspection packs or any export, with one exception: the school's full export (FR-ADM-001) includes it, with the note shown as `••••` unless the owner includes restricted values. The checklist's annual-report duty is a dated confirmation; SchoolOS never counts referrals for it.
6. **Audit every view.** Each list and detail read is audited `wellbeing.referral.viewed` with student ids, a digest of the referral ids and counts. Each write is audited `wellbeing.referral.created`, `.updated`, `.closed` or `wellbeing.referral_settings_changed` in the same transaction. No audit entry holds the note, a name or the service's name.
7. **Retention (lead default): until the student leaves, then 1 year.** The daily `wellbeing.purge_expired` deletes the referrals of students who left or graduated more than 365 days ago. A student under a legal hold keeps theirs (ADR-0059). The record class's erasure rule is `allowed_after_retention`: an erasure request shows "Kept until <date>".
8. **Access report.** A student's DPDP access report (ADR-0048) lists the referral dates, the kind of service, the status and the follow-up and closing dates. It never shows the note, the service's name or the staff involved. It is released only through the privacy request's decision step.

## Consequences

- Good: a school can show that it refers children and follows them up, as guidelines 2, 5 and 10 expect, without spreading the fact beyond two people.
- Good: the boundary is enforced by tests (imports, permission holders, record class), by RLS and the composite FKs (`(tenant_id, student_id)`, `(tenant_id, service_id)`), by the switch and by the designation, not by convention alone.
- Cost: one more module, permission, record class, retention job and re-encryptor. Release step: `python -m app.identity.sync_system_roles --apply` (the principal's new grant).
- Risk: a principal could designate the wrong person. The designation is audited and shown on the settings screen, and the designated member still needs a custom role that a second person creates (maker-checker for custom roles).

## Privacy review (release gate)

Before any school turns the register on, the privacy review must answer:

1. Is "the student leaves, then 1 year" the right retention, or should closed referrals go sooner?
2. Should the access report show referrals to parents at all, and what happens when the child asks for confidentiality?
3. Is a 200-character note acceptable, or should the register have no note?
4. Must parents be told, under the school's notice, that the register exists?
5. Should the designated counsellor's reach be limited to named sections?
6. Should the annual report get anonymised counts with a minimum cell size? SchoolOS does not produce them today.

The judgment's wording must also be checked, and `wellbeing.yaml` set to `verified: true`, before the product claims compliance.

## Requirements

FR-WEL-031..FR-WEL-040 (docs/03 §3.44), docs/05 §16.11, docs/08 (record class `wellbeing_referrals`), docs/09 "Student wellbeing referrals".
