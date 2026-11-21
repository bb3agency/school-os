# ADR-0067: Staff register and staff safety register (people with and without a login; verification status only; per-school switch off by default)

| Field | Value |
|---|---|
| Status | Accepted (lead, 2026-11-15; wave F8, PO to confirm). **Release gate: the privacy review below.** Built behind a per-school switch that is off by default; no school turns it on in production until the privacy review accepts this ADR and the staff privacy notice template is updated |
| Date | 2026-11-15 |
| Deciders | Lead engineer |
| Amends / supersedes | Adds a new data class (CLAUDE.md §2 "new data class": staff personal data of people who may never sign in, and the status of their police verification and psychometric evaluation). No change to the authorization model, [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) (no definer function or policy) or [ADR-0048](ADR-0048-dpdp-processor-pack-and-data-principal-requests.md) (one more contributor). Answers docs/research/2026-11-features FO-07 and FC-04 owner question "accept a staff register (people without logins) in the product?" with a lead default |

## Context

SchoolOS knows staff only as members who sign in (`core.memberships`): no designation, qualification or joining date, and no record at all of drivers, conductors, attendants, ayahs, cooks or security guards. Two needs meet here:

1. **Portals (FO-07).** The UDISE+ teacher module asks every year for each teacher's gender, date of birth, academic and professional qualification, nature of appointment, joining date, classes and subjects taught. CBSE OASIS and SARAS ask for teacher details; the Appendix IX disclosure (ADR-0051) shows teacher counts that today come only from signed-in teachers.
2. **Child safety (FC-04).** CBSE circular 19/2017 asks schools to have police verification and psychometric evaluation done for all staff, explicitly including drivers, conductors, peons and support staff, and to train staff on preventing abuse. The MoE 2021 guidelines repeat training and accountability. Every inquiry after an incident starts with "was this person verified?". The wellbeing guidelines (FR-WEL-012) need twice-yearly staff training, and the policy library (FC-10) can only ask signed-in staff to acknowledge a policy.

Both are scope-creep magnets toward HR and payroll; both hold sensitive personal data of adults.

## Decision

1. **A separate module, `app.staff`, owns the register** (migration `0124_staff_register`, schema `ops`): `ops.staff_members`, `ops.staff_verifications`, `ops.staff_trainings`, `ops.staff_training_attendees`. RLS ENABLE + FORCE, composite FKs, the offboarding purge (`staff` before `compliance`), column-level grants for `sos_app`.
2. **Fields a portal or an inspection asks for, nothing more.** Name, designation, category (teaching, office and other non-teaching, transport, support), nature of appointment, gender, date of birth, joining and leaving dates, whether the person works with or near children, academic and professional qualification, classes (levels) and subjects taught, a phone, and an optional link to the person's membership (one register row per membership). **Never** Aadhaar (invariant 4 already masks it in typed text and the API refuses a full number), salary, bank, provident fund, caste, religion, disability or health. The UDISE+ code lists live in `app/staff/config.yaml` with `verified: false` (labels only, not the portal's numeric codes) until a person checks them against the UDISE+ data capture format.
3. **The phone is C3**: AES-256-GCM under the school's DEK with associated data bound to the row (like guardian phones), plus its last four digits for lists; re-encrypted on DEK rotation (`staff_phones`). Lists show the last four digits; one person's page shows the full number to `staff.manage` holders and that view is audited (`staff.contact_viewed`).
4. **Verification status, never content.** Per person: kind (police verification, psychometric evaluation, character certificate, previous-employer reference), requested and received dates, the issuing station or agency, the result `pending` / `clear` / `adverse`, an optional evidence document (in Documents, where the school keeps it restricted) and a re-verification date (default 36 months for police, psychometric and character, none for references; school policy, PO to confirm). No free-text notes. Police verification and psychometric evaluation are "required" for everyone who works with children; the safety overview shows who works with children without a current clear result. Every view of verification status is audited (`staff.safety.viewed`).
5. **Trainings with ticks from the register.** Child protection, POCSO awareness, first aid, fire safety, a briefing on a library policy, and the six staff topics of the wellbeing guidelines; attendees are register people (with or without a login). Recorded trainings on a wellbeing topic count as staff sessions for the wellbeing checklist's training and topic duties (FR-WEL-012). A policy briefing counts register people without a login as briefed on that policy since its last review, shown beside the in-app acknowledgements (`briefed_offline`; FC-10 stays signed-in only for in-app acknowledgement).
6. **Four permissions, school-wide only**: `staff.read` and `staff.manage` (sensitive), `staff.safety.read` and `staff.safety.manage` (critical). Lead default: principal and office admin hold all four (the office keeps the files, the principal is accountable). Owner, auditor and teachers hold none; management sees counts only through the disclosure once it reads them.
7. **Per-school switch `staff_register_enabled`, off by default** (tenant settings, `tenant.settings.manage`, audited with its value). While off, every `/api/v1/staff-register/*` route answers 404 `module_hidden`, `modules_hidden` lists `staff`, the jobs skip the school and the providers below report nothing. Turning it off keeps the data.
8. **Out of the module only as counts or school-level facts.** `staff.service.staff_counts()` (working people by category, teaching staff by qualification, people working with children without a clear check) for the CBSE disclosure and inspection packs; `wellbeing_trainings_since()` (dates and topics) for the wellbeing checklist; `policy_briefed_counts()` for the policy library. Import-linter forbids `knowledge`, `insights`, `brief`, `public` and `messaging` from importing the module (`staff-purpose-limit`): never in Ask, the weekly brief, parent pages or messages. *(Wave F13, lead decision D99: the go-live checklist also reads `staff_counts()`, `working` and `teaching` only, FR-ONB-031; its contract `golive-counts-only` forbids the module's internals.)*
9. **Retention.** The register and the training log are school records (life of the school; a leaving date marks who left). Verification records of a person who left are deleted three years after the leaving date by the daily `staff.purge_verifications`, after the legal hold check (ADR-0059). Lead default, PO to confirm.
10. **Rights.** A member's access report shows their own register entry (phone as last four digits), verification status and trainings attended. A person without a login is not a `Subject` kind yet; the office answers their request from the register screen (manual step) until a `staff` subject kind is added.

## Consequences

- One more data class with its own record classes (`staff_register` C2, `staff_safety_records` C3, `staff_training_attendance` C1), a full-export contributor (phone masked unless restricted values are included) and an offboarding owner.
- Teacher counts on the disclosure may move from memberships to the register later without another ADR (counts only).
- The adverse result is the most sensitive value SchoolOS holds about an adult. Keeping status only, a narrow critical permission, audited views and a three-year deletion after leaving is the least that lets a school answer "was this person verified?".

## Privacy review (release gate)

Before any school switches the register on in production:

1. Lawful basis for staff data and for verification status (employment, legal obligation under board circulars, child safety) **(to confirm)**; update `docs/legal/privacy-notice-staff-template.md` to name the register, the verification status and the retention.
2. Whether `adverse` should be visible to the office admin or the principal only (lead default: both).
3. Re-verification periods and the three-year retention after leaving.
4. Whether the UDISE+ teacher fields need gender and date of birth for non-teaching staff (lead default: asked of teaching staff only; optional for others).
5. A data-principal path for people without a login (a `staff` subject kind).

## Alternatives considered

- **Extend memberships with profile fields.** Rejected: drivers and ayahs have no login, and a membership is an access grant, not an employment record.
- **Store the police report or certificate text.** Rejected: legal exposure and no need; the evidence document stays in Documents under its ACL.
- **A full HR module (leave, payroll, attendance).** Rejected: out of scope (BRD); "fields a portal asks for" is the line.
