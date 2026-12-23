# 02 · Product Requirements Document (PRD): Core Platform

| Field | Value |
|---|---|
| Version | 0.4 · 2026-09-29 |
| Scope | Core capabilities C1–C14 (milestones M0–M2) + extension points |
| Related | 01-BRD (why), 03-TRD (how well), 06-RAG, 07-Security, 16-Platform admin panel |
| Changes | 0.4: C15 certificates and registers (M3) with US-1101..US-1108, proposed from the roadmap scope (PO to confirm). 0.3: US-1305 invoice number example uses the implemented 16-character format. 0.2: C14 platform admin panel (M0) with US-1301..US-1310; C13 folded into C14; C12 "Plan & billing" page (US-1204); US-202 uses `tenant.structure.manage`; promotions moved to M1. 0.1: baseline |
| Changes | 0.10 (2026-11-15, wave F6, lead decision D89): US-1906 (APAAR on board forms list) and US-2704 (DPDP Rule 10 parent checks). 0.9 (2026-11-01, wave R3-2F): R3 status moved from "planned" to "built" (C26-C29, C31 built 2026-10-21 in R3-1A..D; C30 designed, not scheduled); US-2702 AC3 (lead decision D47: consent forms in English while `SOS_TELUGU_ENABLED` is off) and US-2801 AC2 (lead decision D48: closed incidents locked, reopen needs two operators), both built in R3-2F (ADR-0054); open browser acceptance noted. 0.8 (2026-10-21): R3 planned stories C26-C31 (US-2601..US-2609, US-2701..US-2703, US-2801..US-2804, US-2901..US-2904, US-3001..US-3004, US-3101..US-3104; ADR-0048..ADR-0053; lead decisions D36-D46); R3 personas; capability map rows C26-C31. 0.7 (2026-10-21): R2 status: what is built and what stays open after waves R2-0..R2-3H (R2 introduction, C20, C21, C23, C24, C25 notes). 0.6 (2026-10-14): R2 stories C20-C25 (US-2001..US-2006, US-2101..US-2112, US-2201..US-2210, US-2301..US-2303, US-2401..US-2405, US-2501..US-2504) from owner decisions D4-D9 (docs/18 §8; ADR-0042..ADR-0047); R2 personas; capability map rows C18-C25; §9 non-goals updated. 0.5: C17 student timeline and early warning (M5) with US-1701..US-1709, proposed from the roadmap scope (PO to confirm). 0.4: C16 circulars, tasks and parent notices (M4) with US-1601..US-1606, proposed from the roadmap scope for the product owner to confirm. 0.3: US-1305 invoice number example uses the implemented 16-character format. 0.2: C14 platform admin panel (M0) with US-1301..US-1310; C13 folded into C14; C12 "Plan & billing" page (US-1204); US-202 uses `tenant.structure.manage`; promotions moved to M1. 0.1: baseline |

---

## 1. Product principles

1. **Office first.** Design for the clerk at the counter, not the dashboard viewer.
2. **Enter once, check always.** Every value remembers its source; conflicts are shown, never hidden.
3. **Flag, don't fix.** The system explains problems and the correction route; humans decide.
4. **Answers with receipts.** Every AI answer shows where it came from.
5. **Print is a feature.** Outputs look like the formats offices and authorities already accept.
6. **Two languages, one product.** English and Telugu everywhere parents or staff read. **English first for now** (ADR-0036, product owner 2026-09-30): every Telugu output below stays specified but is deferred, hidden while `SOS_TELUGU_ENABLED` is off; Telugu *input* (a question, a search or a register value in Telugu script) is still accepted and answered or shown in English.
7. **Least privilege by default.** People see what their job needs.

## 2. Personas and jobs-to-be-done

| Persona | Top jobs |
|---|---|
| **Lakshmi, office admin (senior clerk)** | Register students correctly for boards/portals; find old records fast; issue certificates; not be blamed for errors |
| **Ravi, office assistant** | Enter data quickly; know what's wrong and how to fix it |
| **Principal** | Approve identity corrections confidently; get quick answers; avoid escalations |
| **Correspondent (management)** | Know the school's numbers; trust that data is safe |
| **Exam coordinator** | Clean candidate lists before board deadlines |
| **Class teacher** | Context on their students; follow up on flagged students (M5) |
| **Accountant** | Answer fee questions from Tally data without re-entry (M6); from R2 run the fee ledger, receipts and reconciliation (R2 personas in §4) |
| **Parent (receives WhatsApp)** | From R2: receive opted-in school messages, open notices and receipts, pay dues without an app or login (R2 personas in §4) |
| **Platform operator team** (owner, engineer, support agent, billing admin, viewer; 16 §2) | Provision schools on the shared or dedicated tier, bill them, keep the fleet healthy, support safely, never see school data without approval |

## 3. Capability map

| ID | Capability | Milestone |
|---|---|---|
| C1 | Identity & access (login, MFA, sessions, RBAC with scopes) | M0 |
| C2 | School setup (tenant, academic years, classes, sections, staff) | M0 |
| C3 | Student record with per-source values; guardians | M1 |
| C4 | Onboarding & import (Excel/CSV/Sheets; register-photo extraction with verification) | M1 |
| C5 | Data-quality engine (mismatch rules, findings workflow) | M1 |
| C6 | Change requests (maker-checker) for identity fields | M1 |
| C7 | Documents & knowledge base (upload, OCR, versions, ACLs) | M2 |
| C8 | Ask the school (RAG + read-only tools, citations; English answers, TE deferred per ADR-0036) | M2 |
| C9 | Exports framework (board/portal pre-check sheets, versioned profiles) | M1 |
| C10 | Audit & activity (hash-chained log, viewer, export) | M0 |
| C11 | Notifications (in-app, English templates; bilingual deferred per ADR-0036) | M1 |
| C12 | School admin console (users, roles, retention, data export, plan & billing) | M0–M2 |
| C13 | Platform operator console: folded into C14 (ID kept for traceability; tenant-side break-glass stays under FR-OPS-004) | — |
| C14 | Platform admin panel / control plane: schools, provisioning (shared and dedicated tiers), plans, subscriptions, invoices, usage, flags, fleet, announcements, support, operators, platform audit (spec in 16) | M0 |
| C15 | Certificates & registers (TC, bonafide, study, conduct; serial numbers; register entries; duplicates; register print views; certificate PDFs as documents) | M3 |

Extension points for later modules: circulars→tasks & notices (M4), student timeline & early warning (M5), Tally connector (M6).
| C16 | Circulars → tasks, reminders and parent notices, English (bilingual deferred per ADR-0036) (AI suggestions confirmed by staff) | M4 |
| C17 | Student timeline and early warning: attendance and marks, behaviour notes, ABC indicators, flags with an owner and an intervention log (rules only, no AI) | M5 |
| C18 | Tally read connector (fee ledgers read from the office PC) | M6 |
| C19 | Board and portal readiness: APAAR consent, PEN, transfer-in, readiness diff | R1 |
| C20 | Certificates: AP TC format and public verification by code or QR (ADR-0045) | R2 |
| C21 | Fee ledger, receipts, UPI QR matching and Razorpay payment links; the school is the merchant (ADR-0042) | R2 |
| C22 | WhatsApp parent messages from the school's own number, with opt-in and opt-out (ADR-0043) | R2 |
| C23 | Parent language per school (ADR-0044) | R2 |
| C24 | Parent link pages, no parent login (ADR-0046, ADR-0047) | R2 |
| C25 | Ask the school finish-up: answer usage, search-only explanations, source resolution, e2e | R2 |
| C26 | DPDP processor pack: legal templates (not legal advice), notice records, data-principal requests and grievances, record classes (ADR-0048) | R3 |
| C27 | Consent register for optional purposes, with one view of APAAR and WhatsApp opt-ins (ADR-0049) | R3 |
| C28 | Breach handling: SchoolOS incident records and the school's breach register with clocks (ADR-0050) | R3 |
| C29 | CBSE Appendix IX public disclosure page and file (ADR-0051) | R3 |
| C30 | RTE 25% register: admissions, documents, reimbursement claims (ADR-0052; designed, not scheduled while D10 stands) | R3 (gated) |
| C31 | Portal calendar and readiness reminders (ADR-0053) | R3 |

Extension points for later modules: certificates & registers (M3), circulars→tasks & notices (M4, C16 below), student timeline & early warning (M5), Tally connector (M6).

---

## 4. User stories and acceptance criteria

Format: **US-ID · As a … I want … so that …** followed by acceptance criteria (AC) in Given/When/Then. Requirement links in brackets.

### C1 · Identity & access

**US-101** · As staff, I want to sign in securely so that only I can act under my name. [FR-IAM-001..006]
- AC1: Given valid credentials, when I sign in, then I land on my school's home in my preferred language.
- AC2: Given a privileged role (owner, principal, office_admin), when I sign in, then MFA is required.
- AC3: Given 15 minutes of inactivity on any device, then the session locks and requires re-authentication (shared office PCs).
- AC4: Given 5 failed attempts, then further attempts are throttled and the event is audited.

**US-102** · As an office admin, I want to invite staff and assign roles so that everyone gets the right access. [FR-IAM-010..014]
- AC1: Given I hold `user.manage`, when I invite a user with role `class_teacher` scoped to sections 9A and 9B, then they can see only students enrolled in 9A/9B.
- AC2: Given I lack `role.assign`, then role controls are hidden and the API returns 403.
- AC3: Every invite, role change and deactivation creates an audit event showing who did what, when.
- AC-DL09: An invitation to someone who already has a SchoolOS account is never accepted at sign-in: they accept or decline it themselves (both audited), and the inviting school sees no email until they accept and cannot activate it by hand (owner decision 2026-10-04, ADR-0023 amendment).
- AC-F13: When an invited person accepts (at first sign-in or with their own answer), the school's user admins (`user.manage`) get an in-app notice naming the person and their role, linked to the person's account, so that they can check the role and the classes at once. *(FR-IAM-031; lead decision D99, PO to confirm: memberships do not record who invited, so every user admin is told.)*

**US-103** · As a principal, I want to approve temporary support access so that the vendor can help without standing access. [FR-OPS-004]
- AC1: A support request shows reason, scope and duration (max 8 hours).
- AC2: Access starts only after approval and ends automatically; all actions are audited and visible to me.

### C2 · School setup

**US-201** · As the platform operator, I want to provision a school tenant so that it is isolated from all others. [FR-TEN-001..003] *(Delivered through the platform admin panel: US-1301 shared tier, US-1302 dedicated tier.)*
- AC1: Provisioning creates the tenant, a per-tenant data encryption key, default roles and an owner invite.
- AC2: A user of tenant A can never read tenant B data through UI, API, search, exports or AI (verified by automated cross-tenant tests).

**US-202** · As an office admin, I want to define academic years, classes and sections so that records are organized the way the school works. [FR-TEN-010..013]
- Permission: writes need `tenant.structure.manage` (owner, principal, office_admin; no step-up). Reads need `student.read_basic`.
- AC1: I can create "2026-27" with classes Nursery–XII and sections A–D, and mark one year as current.
- AC2 (**M1**, FR-TEN-011): Promotions at year end move enrolments forward in bulk with a preview and undo within 24 hours.
- AC3: Given I lack `tenant.structure.manage`, the create and edit controls are hidden and the API returns 403.

**US-203** · As the school owner, I want to say which boards my school prepares students for (AP State Board, CBSE, CISCE), class by class when we run more than one, so that SchoolOS shows only the board checks we need. [FR-TEN-020, FR-TEN-021; R1, ADR-0041]
- Permission: `tenant.settings.manage` with a fresh MFA sign-in (owner, principal); everyone in the school sees the choice.
- AC1: I tick one or more boards in school settings; a school that ticks none keeps seeing every board's checks.
- AC2: When two boards are ticked I can say which board each of Classes IX-XII follows; a class can follow only a ticked board (422 `class_board_not_declared`).
- AC3: Board pre-check lists show the ticked boards' profiles and the UDISE+ portal profile; each profile says which of its classes follow its board here.
- AC4: Every change is audited with the boards chosen (codes only).

**US-204** · As the school owner, I want to run SchoolOS alongside our current ERP so that we keep fees and the parent app where they are and use SchoolOS for records and portal readiness. [FR-TEN-022, FR-IMP-033; R1, ADR-0041]
- Permission: `tenant.settings.manage` with a fresh MFA sign-in; the choice is audited.
- AC1: In school settings I choose "Alongside our current ERP" and may name the ERP; the Tally connector (and fee screens when they exist) is hidden for everyone, and no new Tally agent can be set up (409 `module_hidden`). Data already recorded is kept; switching back shows the modules again.
- AC2: The imports page offers "Refresh from your ERP export": the file is imported with the ERP preset as office records (`manual_entry`), never as the admission register.
- AC3: A refresh never changes an admission-register value; a difference becomes a DQ-030 finding with the route "correct it in your ERP" first (invariant 6, BR-01).

### C3 · Student record

**US-301** · As an office admin, I want each student's details stored with their source so that I can see where every value came from. [FR-STU-001..008]
- AC1: A student's name shows the admission-register value, the Aadhaar-as-printed value, the UDISE+ value and the board value side by side, each with who recorded it, when, and evidence.
- AC2: The canonical value for identity fields is the verified admission-register value (BR-01), visibly labelled.
- AC3: Sensitive fields (health, category, income, guardian phone/address) are hidden unless I hold `student.read_sensitive`.
- AC4: The APAAR ID and the UDISE+ PEN show with their source (UDISE+, parent form or entered by the office) and a verified/unverified badge; an APAAR ID counts only after someone verifies it against the portal or the APAAR card. A wrong one is corrected by recording the right value from its source and verifying it (history kept); they are not identity fields, so no change request is needed (ADR-0037). [FR-STU-013..015]

**US-302** · As staff, I want to find a student by partial name, admission number, class or parent name in English or Telugu. [FR-STU-010]
- AC1: "venkat sai 9b" finds "VENKATA SAI K." in 9B; Telugu script queries find transliterated matches.
- AC2: Results respect my scope. Class teachers and teachers find only students in their classes or sections this academic year, also when they look at an earlier year; last year's class is out of their reach (owner decision 2026-10-09). School-wide staff find students of every year.
- AC3: I can find a student by the exact APAAR ID (12 digits, with or without spaces) using a separate "APAAR ID" search option. It matches only the student's recorded or verified APAAR ID (not a rejected or replaced one, not other fields), within my scope; the number is never written to logs. [FR-STU-016, ADR-0037]

**US-303** · As staff, I never want to enter an Aadhaar number by mistake. [FR-STU-012, BR-02]
- AC1: Aadhaar input accepts only the last 4 digits and as-printed fields; pasting 12 digits is rejected with an explanation.
- AC2: The APAAR ID field is the one place a 12-digit number is accepted: it is stored only as the APAAR ID and never as, or compared with, an Aadhaar number. Everywhere else (including the free-text search box) 12 digits that look like an Aadhaar number are still refused; only the separate APAAR ID search option (US-302 AC3) takes 12 digits. [FR-STU-015, FR-STU-016, ADR-0037]

### C4 · Onboarding & import

**US-401** · As an office admin, I want to import our Excel/Google Sheets class lists so that I don't retype them. [FR-IMP-001..009, FR-IMP-043..054]
- AC1: I upload a file, map columns to fields (the system suggests mappings from headers in English/Telugu), and preview.
- AC2: Validation shows row-level errors (missing fields, bad dates, duplicates) before anything is saved.
- AC3: Commit is all-or-nothing per batch, attributed to the chosen source (e.g., `udise_plus`), and reversible within 24 hours.
- AC4: 2,000 rows validate in under 60 seconds.
- AC5: Before commit I can see the uploaded file as a sheet (every column with the field it fills, each row with its check result) and correct cells in place; a checked file re-checks the row at once, the uploaded file itself is kept as it was, every edit is recorded with who and when, and the commit adds the edited values. Restricted (C3) columns are never shown or edited there, a full Aadhaar number is refused, and nothing can be edited once the rows were added (corrections then go through the student profile or a change request). *(Written from the implementation; to be confirmed by the product owner.)*
- AC6: I can download the sheet with my edits as CSV or XLSX (one header row, the data rows) after confirming it's me (MFA within 5 minutes). Aadhaar-like numbers are masked, formulas are neutralised, restricted columns are empty unless I may see sensitive data, and every download is audited. *(Written from the implementation; to be confirmed by the product owner.)*
- AC7: The same file can bring the parents: names, mobile numbers, addresses and who the main contact is. The father's and mother's names fill the register value and add them as parents. I see per row who is added, who is the parent of a brother or sister already, and what differs from the record; a parent on record is never changed, only a missing number is filled in. The screen says that a number signs nobody up for WhatsApp and points to the join slips. The undo takes the parents back too, unless one was changed or used since. [FR-IMP-043..054] *(Lead decision D109, PO to confirm.)*

**US-402** · As an office admin, I want to photograph admission register pages so that old entries become searchable records. [FR-IMP-020..026]
- AC1: I upload photos; the system extracts rows (admission no., name, DOB, parent names, dates) into a verification queue with the image beside each row.
- AC2: Nothing extracted becomes a record until a user confirms or edits it; confirmed values are stored with source `admission_register` and the page image as evidence.
- AC3: Any 12-digit Aadhaar-like number in the image text is masked before storage.
- AC4: Low-confidence fields are highlighted; the queue shows progress per page.

**US-403** · As an office admin, I want ready-made Excel templates and column presets for the files I already have so that my first import maps itself. [FR-IMP-030..032; R1, ADR-0041]
- Permission: `import.run`.
- AC1: The imports page lists the template library: blank SchoolOS template, admission register in Excel, UDISE+ student list, and a student export from my current ERP; each says which source it is recorded as and whether its format is confirmed.
- AC2: I can download each as an Excel file with the header row only (no school data).
- AC3: In the mapping step I can pick a preset; the columns it knows are filled in (aliases count, a field once, never a field the import's source may not record), the others stay for me to map, and nothing is saved until I save the mapping.
- AC4: Formats owned by someone else (UDISE+, ERPs) are marked unconfirmed until a school checks them against a real file (owner decision D3). No vendor-specific ERP preset ships without a public column list.

### C5 · Data-quality engine

**US-501** · As an exam coordinator, I want a pre-check report for my Class 9 batch so that I fix problems before board registration. [FR-DQ-001..012, FR-EXP-002]
- AC1: Running "CISCE registration pre-check" on 9A–9D lists every finding by severity with student, field, the conflicting values (masked where sensitive), explanation in English/Telugu, and suggested correction route. *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC2: Blockers (e.g., missing mandatory field) are separated from warnings (e.g., initials vs expanded surname).
- AC3: 2,000 students are checked in under 2 minutes.
- AC4: The report exports to PDF and XLSX; the XLSX includes a "ready to enter" sheet in the target field order.

**US-502** · As an office admin, I want to resolve or waive findings with a reason so that the list stays actionable. [FR-DQ-020..024]
- AC1: Resolving requires linking a change request or a note; waiving requires `dq.findings.waive` and a reason; both are audited.
- AC1a: A blocker (it stops certificates and submissions) closes when the change request that corrects the record is approved. Resolving or accepting it by hand needs `dq.findings.waive` and a fresh MFA sign-in (403 `blocker_needs_waive`, 428 otherwise); the app hides "Resolve" on a blocker from anyone else and says who can. So a clerk cannot resolve a blocker with a note and then print a certificate from the mismatched record (FR-CERT-002; owner decision 2026-10-04, audit DL-06).
- AC2: Re-running the check reopens a finding if the underlying conflict returns.

**US-503** · As an exam coordinator at a CBSE or ICSE school, I want board pre-checks for registration and the list of candidates so that the details pass the board portal the first time. [FR-DQ-030..032, FR-EXP-007; R1, ADR-0041]
- AC1: CBSE: "CBSE registration (Class IX and XI)" for Pariksha Sangam and "CBSE list of candidates (Class X and XII)"; both need name, mother's and father's names, date of birth, gender and category, and check APAAR readiness (APAAR is a mandatory field from 2026-27; a parent's written refusal is entered as REFUSED, so a missing APAAR ID is not a blocker).
- AC2: CISCE: "CISCE ICSE/ISC candidates 2026-27" (CAREERS portal registration and entry confirmation) replaces the 2026 profile for new checks; the 2026 profile still works for existing findings and exports.
- AC3: Each profile lists the board's form columns, marks the ones SchoolOS does not hold yet (subjects, minority, single girl child, photograph) for the clerk to enter on the portal, names its public sources and is shown as unconfirmed until a school checks it (owner decision D3).
- AC4: Profiles that ask parents to check printed details carry that flag (the per-student parent verification slip itself is built with the readiness check, R1.1).
- AC5: The pre-check report (PDF/XLSX) and "ready to enter" sheet work for each profile as for UDISE+ (US-501).

**US-504** · As an exam coordinator of an AP State Board school, I want to know months before the SSC window which Class 9 and 10 students' name, date of birth or gender do not match exactly across the admission register, Aadhaar and UDISE+, and who must fix each one, so that the nominal roll passes the first time. [FR-DQ-040..043, FR-DQ-046; ADR-0040; plan 2026-27 R1.1]
- AC1: Each difference says exactly what differs (an extra space, initials instead of a full word, two letters swapped, day and month swapped …), compared letter for letter.
- AC2: Each difference names who fixes it: the parent (Aadhaar at an Aadhaar centre), the school through the MEO/MIS coordinator (UDISE+), or the school's own register through a change request with evidence; never corrected automatically.
- AC3: A class/section dashboard shows "142 of 160 ready" and how many wait for the parent, the school or a decision; class teachers see only their sections.
- AC4: The board's format is marked "not yet confirmed" with its public sources until a school confirms it (owner decision D3).
- AC5: The SSC check is shown to schools that declared the AP State Board (or no board yet), and it has a nominal-roll pre-check sheet like the other boards. [FR-DQ-048, FR-EXP-008]

**US-505** · As an office clerk, I want to print a verification slip for each student (or a whole section) so that parents check the details and sign before the board window. [FR-DQ-045, FR-DQ-046]
- AC1: The student view shows each record's value and highlights the exact characters that differ; Aadhaar values only for staff allowed to see them (audited).
- AC2: The A4 slip lists each record's value, the differences and who fixes them, and has a signature line for the parent; it never shows an Aadhaar number; printing is audited.
- AC3: I can also get the slips of a student or a section as one PDF made by SchoolOS (to save, share or print later); it is kept for a few days like other exports, and in Telugu too when our parents read Telugu. [FR-DQ-047]

**US-506** · As an office admin, I want a list of students whose APAAR ID generation will fail and why, so that we fix UDISE+ or ask parents to fix Aadhaar first. [FR-DQ-044]
- AC1: The APAAR check compares UDISE+ with Aadhaar-as-printed (name, date of birth, gender) and names who fixes each difference; students with a verified APAAR ID are ready.

### C6 · Change requests (maker-checker)

**US-601** · As an office admin, I want to request a correction to a student's DOB with evidence so that the principal can approve it. [FR-CR-001..008, BR-04]
- AC1: The request shows old value, new value, source, evidence document (e.g., birth certificate scan) and reason.
- AC2: The requester cannot approve their own request. Approval requires `student.identity_change.approve`.
- AC3: On approval, a new verified value is recorded (the old one is kept in history), findings are re-evaluated, and both actions are audited.
- AC4: The request can be printed as a correction memo for the paper register.

### C7 · Documents & knowledge base

**US-701** · As an office admin, I want to upload circulars, policies, meeting minutes and register scans so that they become searchable. [FR-DOC-001..012]
- AC1: Accepted: PDF, JPG/PNG, DOCX, XLSX (≤ 25 MB each; configurable). Files are virus-scanned before processing.
- AC2: Each document has type, date, issuing body, academic year, language (auto-detected, editable) and visibility (roles/scopes).
- AC3: Processing status is visible (queued → extracting → indexing → ready / needs attention).
- AC4: Uploading a new version keeps history; search uses the latest unless I ask about older versions.
- AC5: An XLSX or CSV document opens as a table (first worksheet, row 1 as column names) with Aadhaar-like numbers masked and formulas shown as text. If I may upload, I can correct cells of a single-sheet XLSX without formulas and save them as the next version (history kept, scanned and indexed like an upload), and I can download the sheet, with unsaved edits, as CSV or XLSX; personal (C2) or restricted (C3) sheets ask me to confirm it's me first. Files uploaded for an import open from the import instead. *(Written from the implementation; to be confirmed by the product owner.)*

### C8 · Ask the school

**US-801** · As staff, I want to ask a question in English, Telugu or a mix and get an answer with sources. [FR-KB-001..020] English first (ADR-0036): a Telugu or mixed question is accepted, searched as written and answered in English while `SOS_TELUGU_ENABLED` is off.
- AC1: "When did roll number 1234 join and which class?" returns the answer citing the student record fields and register page.
- AC2: "DEO circular lo exam timings enti?" (Telugu–English mix) answers in the same style, citing the circular (title, date, page). *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC3: If nothing relevant is found or I lack permission, the answer says so plainly and does not guess.
- AC4: Citations open the exact record or document page; I can mark an answer helpful/not helpful with a reason.
- AC5: First words appear within 3 seconds (p95); complete answer within 10 seconds (p95).

**US-802** · As a principal, I want to save a checked answer as a "verified answer" so that everyone gets the same reliable response. [FR-KB-030..032]
- AC1: Verified answers show who verified them and when; they are re-reviewed when source documents change.
- AC2: The person who wrote a verified answer cannot also confirm it on review; another staff member who manages verified answers must. If nobody else in the school can, the writer may, and the audit log marks it as self-reviewed (owner decision 2026-10-09).

**US-803** · As a class teacher, I must not be able to learn about students outside my sections through the assistant. [FR-KB-010, BR-06]
- AC1: Asking about a student in another section returns "not found in records you can access".

### C9 · Exports

**US-901** · As an exam coordinator, I want export profiles per board/portal and year so that formats stay correct when they change. [FR-EXP-001..006]
- AC1: Profiles (e.g., `cisce-registration-2026`, `udise-plus-2026-27`) define required fields, field order, formats and validation rules.
- AC2: Exports record who generated them, when, and which students; they are watermarked "Generated by SchoolOS for internal checking".
- AC3: The UDISE+ pre-check "ready to enter" sheet has PEN and APAAR ID columns (empty when unknown); the APAAR ID column is printed in full, every other cell still masks Aadhaar-like numbers. [FR-EXP-005]

### C10 · Audit

**US-1001** · As a principal, I want to see who changed or viewed sensitive data so that the office is accountable. [FR-AUD-001..008]
- AC1: The audit viewer filters by user, student, action and date, and exports to CSV.
- AC2: An integrity check confirms the audit chain is unbroken.

### C12 · School admin console

**US-1201** · As the owner, I want to export all our data and set retention rules so that we stay in control. [FR-ADM-001..006, BR-08]
- AC1: A full export (records as CSV/JSON, documents as files, audit as CSV) is produced asynchronously and downloadable via a time-limited link after re-authentication with MFA.

**US-1204** · As the owner, principal or accountant, I want to see our plan, usage and invoices so that we know what we pay for and what is due. [FR-PLT-030]
- AC1: Given I hold `tenant.billing.read`, when I open "Plan & billing", then I see the current plan, subscription status, billing period, trial end (if any), usage against plan limits, and a list of invoices with number, period, total, status and amount due.
- AC2: Given I lack `tenant.billing.read`, the menu item is hidden and the API returns 403.
- AC3: The page shows only my school's records (data comes from `core.current_subscription()`), never another school's.
- AC4: Given an invoice is past due, a banner explains the amount, due date and how to pay, in English and Telugu. *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*

### C14 · Platform admin panel (control plane)

Operators are SchoolOS staff with platform roles (16 §2, §6). None of these stories gives access to student data. Full specification: 16.

**US-1301** · As a platform engineer, I want to provision a school on the shared tier so that it can start using SchoolOS the same day. [FR-PLT-001, FR-PLT-002, FR-TEN-003]
- AC1: Given I hold `platform.tenants.provision` and completed MFA within 5 minutes, when I submit the provisioning wizard, then in one transaction the tenant, its encryption keys, system roles, audit chain, owner invite, billing account, subscription (trial or active) and deployment record are created.
- AC2: Given the same `Idempotency-Key` is sent twice, then only one school is created and both calls return it.
- AC3: Given any step fails, then nothing is created.
- AC4: The school's own audit log shows "tenant provisioned" with the platform as actor; the platform audit log shows which operator did it.

**US-1302** · As a platform engineer, I want to provision a school on a dedicated host so that premium schools get their own isolated server. [FR-PLT-003, FR-PLT-023]
- AC1: Given I choose the dedicated tier, when I confirm, then a deployment record in status "provisioning", a subscription, a billing account and a heartbeat key are created, and the key is shown to me once.
- AC2: Given the host has been built with the runbook (16 §13), when its first valid heartbeat arrives, then the deployment becomes "healthy" and shows its version.
- AC3: Given a custom domain is set, then the deployment record shows it and its certificate expiry is monitored.

**US-1303** · As a platform operator, I want to suspend, reactivate or offboard a school so that we can respond to security issues, non-payment or a school leaving. [FR-PLT-004, FR-PLT-005]
- AC1: Given I hold `platform.tenants.suspend` and completed step-up, when I suspend a school with a reason, then its staff see a suspension notice at sign-in, the owner can still download a full export and see Plan & billing, and no data is deleted.
- AC2: Given offboarding was requested by one operator, when the same operator tries to approve it, then the request is refused; a different operator holding `platform.tenants.offboard` must approve with step-up.
- AC3: Given offboarding is approved, then school data is deleted within 30 days, keys are destroyed (crypto-shredding) and a certificate of deletion is recorded.

**US-1304** · As a billing admin, I want to manage plans and subscriptions so that each school is on the right plan and price. [FR-PLT-010..014]
- AC1: Given a plan is published, when I try to change its price or limits, then I am asked to create a new version instead; existing subscriptions keep their version.
- AC2: Given a school on trial, when I activate it, then its status becomes "active" and the next invoice run includes it.
- AC3: Given I change a school's plan, then the change takes effect from the next billing period.
- AC4: Given a subscription is past due, when I try to suspend it before the 15-day grace period ends, then the request is refused; after grace it needs step-up and a reason; inside a protected board-exam window it also needs a platform owner's approval.
- AC5: No subscription is ever suspended automatically.

**US-1305** · As a billing admin, I want to generate, issue and record payment for GST invoices so that schools are billed correctly. [FR-PLT-015..019]
- AC1: Given it is the 1st of the month, when the invoice job runs, then one draft invoice exists per billable subscription for the coming period, and rerunning the job creates no duplicates.
- AC2: When I issue a draft, then it gets the next number in the financial year (e.g., `SOS/26-27/000123`, at most 16 characters), its contents are frozen, and numbers have no gaps.
- AC3: Given the school's state code equals ours, then CGST and SGST are charged equally; otherwise IGST; totals add up to the paisa.
- AC4: When I record a bank or UPI payment (amount, date, reference, TDS), then the balance updates and the invoice becomes "paid" once covered; a wrong entry is reversed with a reason, never deleted.
- AC5: Given an issued invoice is unpaid, I can void it with a reason; its number is never reused.

**US-1306** · As a platform operator, I want to see each school's usage against its plan so that we can spot growth and cost problems early. [FR-PLT-020, FR-PLT-021]
- AC1: Given yesterday has ended, then by 06:00 IST each school has a usage row (active users, staff users, students, storage, documents, AI queries, tokens and cost), counts only.
- AC2: When a school first crosses 80% or 100% of a limit in a billing period, then operators are notified and the school's billing contact is emailed.
- AC3: Crossing a limit never blocks the school's work (the existing AI budget fallback is the only automatic limit).

**US-1307** · As a platform engineer or support agent, I want to manage feature flags and announcements so that we can roll out changes safely and tell schools about them. [FR-PLT-022, FR-PLT-026]
- AC1: Given I hold `platform.flags.manage` and completed step-up, when I set a global flag to 10% rollout, then about 10% of schools (stable per school) see the feature, and a per-school override always wins.
- AC2: Given I post a maintenance announcement for the dedicated tier, when it starts, then staff at dedicated schools see the banner in their language and shared-tier schools do not.
- AC3: Given either the English or the Telugu text is empty, then the announcement cannot be saved. *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*

**US-1308** · As a platform engineer, I want to see fleet health so that dedicated hosts stay healthy, backed up and up to date. [FR-PLT-023..025]
- AC1: Given a dedicated host sends a correctly signed heartbeat, then its last-heartbeat time, version and health update.
- AC2: Given a heartbeat with a bad signature, a timestamp more than 5 minutes off, a replayed nonce or an unknown field, then it is rejected and nothing is stored.
- AC3: Given no valid heartbeat for 20 minutes, then the deployment shows "unreachable" and the on-call operator is alerted.
- AC4: Heartbeats never contain personal data.

**US-1309** · As school staff and as a support agent, I want support tickets with clear statuses and response times so that problems are handled without sharing student data. [FR-PLT-027]
- AC1: When a staff member opens a ticket, then the form warns (EN/TE) not to include student names, dates of birth, Aadhaar or phone numbers, and such numbers are masked before storage. *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC2: Each ticket shows its SLA timers by priority; breaches appear on the dashboard.
- AC3: Given a ticket was closed a year ago, then it has been deleted.

**US-1310** · As a platform owner, I want to manage operators and read a tamper-evident platform audit log so that every control-plane action is accountable. [FR-PLT-028, FR-PLT-029]
- AC1: Given I hold `platform.operators.manage` and completed step-up, I can invite, assign roles to and deactivate operators; I cannot change my own roles; at least one active platform owner always remains.
- AC2: Given a new operator has not enrolled MFA, then they cannot use the panel.
- AC3: Every control-plane change writes exactly one platform audit event in the same transaction; "Verify chain" reports the first broken or missing sequence number, if any.

### C15 · Certificates & registers (M3)

*(Proposed from the roadmap scope (14 §2 M3, BRD §9 and BR-11/BR-12); PO to confirm.)* Story IDs use the US-11xx block, which was unused because notifications (C11) have no stories of their own. Certificates are generated from the checked student record (C3, C5), never typed by hand; every issued certificate is a register entry with a serial number. Personas: Lakshmi (office admin) prepares and issues; the principal approves transfer certificates and signs the paper copy.

**US-1101** · As an office admin, I want to issue a bonafide, study or conduct certificate from the checked student record so that a parent at the counter gets a correct certificate in minutes. [FR-CERT-001..003, FR-CERT-006, FR-CERT-009..012, BO-04] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Given I hold `certificate.issue` and can see the student, when I choose a certificate type from the student's page, then a preview shows every value the certificate prints with its source (admission register, verified or provisional) and the inputs the type needs (for example the purpose of a bonafide certificate).
- AC2: Given the student has an open blocker finding on a field the certificate prints, or a required printed field is empty, then I cannot issue it: the preview lists each problem with a link to the finding or to a new change request, and the API answers `409 certificate_blocked`. There is no override inside certificates: the value is corrected through a change request or the finding is waived by someone allowed to waive blockers (US-502, step-up).
- AC3: Given there are no blockers, when I confirm, then in one transaction the certificate gets the next serial number for its type and academic year, the register entry is written with the printed values frozen as they were, and the certificate is audited; the PDF is ready to print shortly after (median request-to-print under 5 minutes, BO-04).
- AC4: Provisional (unverified) values are printed but marked in the preview so I can check the paper register first.
- AC5: No certificate ever shows an Aadhaar number, and restricted (C3) fields such as caste, religion or category are not printed.

**US-1102** · As an office admin and a principal, I want transfer certificates to need the principal's approval so that no student leaves the rolls by one person's mistake. [FR-CERT-004, FR-CERT-005, FR-CERT-012, BR-04] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Given I hold `certificate.issue`, when I prepare a TC with the date of leaving, reason, conduct and promotion status, then it waits for approval (no serial number yet) and everyone holding `certificate.approve` is notified in English and Telugu. *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC2: Given I prepared the TC, I cannot approve it myself (checked by the service and by a database constraint); a different person holding `certificate.approve` approves or rejects it after a fresh MFA sign-in (step-up), rejection needs a reason, and I am notified either way. I can withdraw my own pending request.
- AC3: When the TC is approved, then in one transaction it gets its serial number, the TC register entry is written, the student's active enrolment ends (transferred, on the date of leaving) and the student is marked as left; blockers are checked again at approval.
- AC4: A student has at most one pending or issued original TC.

**US-1103** · As an office admin, I want certificate serial numbers that never repeat or skip so that the register reconciles with the paper counterfoils. [FR-CERT-006, FR-REG-005] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Numbers run per school, per certificate type and per academic year in the format set in versioned configuration (default `TC/2026-27/0001`).
- AC2: Two clerks issuing at the same moment get consecutive numbers, never the same one, and a failed issue leaves no gap.
- AC3: A cancelled certificate keeps its number, which is never given to another certificate.

**US-1104** · As an office admin, I want to issue a duplicate of a lost certificate so that the parent gets a copy that is clearly marked. [FR-CERT-007] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: A duplicate repeats the original's printed values exactly (it is a copy, not a new certificate), shows "DUPLICATE" with the original serial number, the copy number and the date of the duplicate, and needs a reason.
- AC2: A duplicate of a TC needs the principal's approval like the original; every duplicate is a line in the register and is audited.

**US-1105** · As a principal, I want to cancel a certificate that was issued in error so that the register shows it is no longer valid. [FR-CERT-008] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Given I hold `certificate.approve` and signed in with MFA within 5 minutes, when I cancel an issued certificate with a reason, then it keeps its number, the register marks it cancelled with the date and reason, and its PDF leaves the searchable documents.
- AC2: Cancelling a TC does not re-admit the student; re-admission is a separate, deliberate step.
- AC3: To correct a certificate, the record is corrected through a change request and a new certificate is issued; the system never edits an issued certificate.

**US-1106** · As an office admin, I want to print the TC register, the certificate issue register and the admission and withdrawal register in familiar A4 formats so that the paper registers stay complete. [FR-REG-001..005, BR-11] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Given I hold `register.read` and signed in with MFA within 5 minutes, I can open a print view of each register for an academic year: bilingual headings, dates as DD/MM/YYYY, A4 landscape, Telugu text never clipped. *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC2: The TC register (counterfoil) and the certificate issue register list every serial number in order, including cancelled certificates and duplicates, with who issued and approved each.
- AC3: The admission and withdrawal register lists students in admission-number order with their admission and leaving details and the TC serial number.
- AC4: Every register view is audited (register, year, row count; never names).

**US-1107** · As an office admin, I want every issued certificate kept as a document so that it can be found and printed again later. [FR-CERT-010, FR-CERT-011] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: The certificate PDF is stored privately (encrypted) as a document of type "certificate", visible only to the office roles set in configuration, virus-scanned and indexed for "Ask the school" like other personal (C2) documents.
- AC2: Certificate documents cannot be uploaded, replaced or deleted by hand while the register entry exists; opening or downloading one is audited.

**US-1108** · As a principal, I want to set the school's letterhead once so that certificates show our name in English and Telugu, address and recognition details. [FR-CERT-013] *(Proposed from the roadmap scope; PO to confirm.)* *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC1: Given I hold `tenant.settings.manage` (step-up), I can set the Telugu school name, the address in English and Telugu, the recognition/affiliation line and the place printed on certificates; the English name is the school's name. *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC2: A school logo is not supported yet (PO question).
### C16 · Circulars, tasks and parent notices (M4)

*Proposed from the roadmap scope (14 · M4); PO to confirm.* The AI reads a circular and **suggests**; a person confirms before anything is created (invariant 9). Parent notices never carry student personal data (08 §4). Exit metric (14 · M4): at least 90% of a term's circulars processed with their deadlines captured.

**US-1601** · As an office admin, I want every circular I upload to be read for its issuer, reference number, date, subject, a short summary in English and Telugu and its deadlines, so that nothing in it is missed. [FR-CIR-001..003, FR-CIR-005..007] *(Proposed from the roadmap scope; PO to confirm.)* *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC1: Given a document of type "circular" finishes indexing, when its current version has text, then reading starts by itself and the circulars inbox shows its status (waiting → reading → ready, or "needs manual review").
- AC2: Every suggested deadline shows the sentence it came from with a source chip that opens the circular at that page; a date that is not written in the circular is never suggested.
- AC3: The same version is read only once; a new version is read once more and earlier decisions stay as they were.
- AC4: Given AI is switched off for the school, the monthly AI budget is used up, the AI service is unavailable or the circular has no readable text, then the circular shows "needs manual review" with the reason and staff can still add tasks by hand; "Try again" re-reads it.
- AC5: Given I cannot see the circular (document visibility), then I cannot see its summary or suggestions either (404).

**US-1602** · As an office admin, I want to confirm, edit or dismiss each suggested deadline, so that only real work becomes a task. [FR-CIR-004, FR-TASK-001] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: When I confirm a suggestion I can change its title, details and due date and must choose an owner; one task is created, linked to the circular and its citation.
- AC2: When I dismiss a suggestion no task is created; either decision is recorded in the audit log and cannot be made twice.
- AC3: When every suggestion is decided (or there were none), I can mark the circular "reviewed"; the inbox shows reviewed and not-yet-reviewed circulars separately.

**US-1603** · As staff, I want to see my tasks, and as a principal or office admin the whole school's tasks, with due and overdue filters, so that deadlines are met. [FR-TASK-002..006] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: "My tasks" lists tasks I own, soonest due first, with overdue ones marked; I can mark a task in progress or done.
- AC2: The school view (permission `task.read_all`) lists every task with filters by status, owner and due window (overdue, this week).
- AC3: Holders of `task.manage` can add a task by hand, change its owner, title or due date and cancel it; the owner is told in the app.
- AC4: I never see another person's task unless I hold `task.read_all` (404 otherwise); another school's task is always 404.

**US-1604** · As a task owner, I want a reminder in my language before a task is due and when it becomes overdue. [FR-TASK-007, FR-TASK-008] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Given a task due in the configured number of days (default 2), then I get one in-app reminder (English or Telugu, my choice); given it is overdue, one overdue reminder; no duplicates when the job runs again. *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC2: Done or cancelled tasks get no reminders. (Email reminders wait for general staff email templates; in-app only for now.)

**US-1605** · As an office admin, I want a short parent notice in English and Telugu drafted from a circular (or from my own text), which I can edit, so that I can post it in the existing parents' groups quickly. [FR-NOTICE-001..004, FR-NOTICE-007] *(Proposed from the roadmap scope; PO to confirm.)* *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC1: The draft is made only from the circular's text (and deadlines I confirmed); no student records are ever sent to the AI, and the draft is marked "AI draft, check before use".
- AC2: A circular marked personal (C2) or restricted (C3) cannot be used for a notice; free text with phone numbers, email addresses or Aadhaar-like numbers is refused with a message saying what to remove.
- AC3: If AI is unavailable, an empty draft opens so I can write the notice myself.

**US-1606** · As a principal, I want to approve a notice and then copy its text or download it as a printable A4 page or an image. A principal may approve a notice they drafted themselves; the audit log marks it as self-approved. [FR-NOTICE-005, FR-NOTICE-006] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Only holders of `notice.approve` can approve; both languages must be filled; an approved notice cannot be edited.
- AC2: After approval the A4 PDF and a PNG image are rendered (Telugu without clipped glyphs); download links last at most 5 minutes and every download is audited; the plain text can be copied for WhatsApp-style groups. *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC3: SchoolOS never sends the notice to parents itself (no parent logins or messaging in core, §9). *(From R2 an approved notice may also be sent on WhatsApp to opted-in guardians from the school's own number, US-2204, ADR-0043; copying and downloading stay.)*

**US-1607** · As an office clerk writing a notice, I want "Draft with AI" to write a first draft from a circular or a few lines I type, showing which part of the source each sentence came from, so that I can check it quickly and never paste student details into a consumer chatbot. As an owner, I want to see in the product how SchoolOS AI handles our data and give staff a short "Use of AI tools by staff" policy. [FR-KB-108..FR-KB-125] *(Lead default D89, PO to confirm.)*
- AC1: The draft only fills the editor; nothing is saved or sent until a person saves, approves and sends as usual. Each factual sentence names its passage; sentences with a date or amount the source does not write are left out.
- AC2: Only the circular's text or the brief and the school's name go to the AI, never student data; the school's AI switch and monthly AI budget apply.
- AC3: "AI and your data" shows the provider, region (asia-south1), and "Not confirmed" for zero data retention until the deployment confirms it; the policy template uses the same facts.

### C17 · Student timeline and early warning (M5)

*Proposed from the roadmap scope (14 · M5; BRD BO-08; 08 §4 PRV-003..005); PO to confirm.* Class teachers record attendance and marks once; SchoolOS turns them, with short behaviour notes, into three indicators (**A**ttendance, **B**ehaviour, **C**ourse performance) and raises a **flag** when a versioned rule says a child needs follow-up. Every flag has an owner (the class teacher by default), a due date 7 days out and an intervention log; nothing happens to a child without a person acting (PRV-005). Flags come from deterministic rules the teacher can read, never from AI. Exit metric (14 · M5): at least 90% of flags actioned within 7 days in the class-teacher pilot.

Purpose limit (08 §4): these features exist only for the school's educational activities and the safety of its enrolled children. Insights are visible only to the student's class teacher and the principal (PRV-004), never used for punishment, marketing or comparisons between schools, and never sent to an AI provider.

**US-1701** · As a class teacher, I want to mark today's attendance for my section on one screen so that the register is done in two minutes. [FR-ATT-001..003, FR-ATT-005] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Given I hold `attendance.record` for section 9A, when I open 9A for a date (today by default, IST), then I see every student actively enrolled in 9A with their roll number and a status (present, absent, late, leave), all present by default for a new day.
- AC2: When I save, then the whole day is stored in one step (all or nothing) and audited with counts only; saving the same day again corrects it.
- AC3: A date in the future or outside the section's academic year is refused with a message saying why.
- AC4: Given I teach only 9A, then 9C is not found (404) and does not appear in my list.
- AC5: The month view shows the register grid (students × days) and prints on A4 landscape.

**US-1702** · As an office admin or class teacher, I want to import a month of attendance from our spreadsheet so that I don't retype the paper register. [FR-ATT-004] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: I upload an XLSX or CSV (first column admission number or roll number, then one column per date, cells P/A/L/LV); after the virus check I see a preview: rows matched to students, dates found and every problem (unknown student, bad code, future date) with its row and column.
- AC2: Formulas are never run; a cell with a full Aadhaar number is skipped; the uploaded file is deleted as soon as it has been read.
- AC3: I can add the rows only when the preview has no problems; they are added in one step.

**US-1703** · As an exam coordinator or class teacher, I want to enter or import marks per exam and subject with the maximum marks so that course performance is based on real results. [FR-MRK-001..005] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Given I hold `exam.manage`, I can add an exam (name, date) for the current academic year.
- AC2: Given I hold `marks.record` for 9A, I can enter marks per student and subject with the maximum marks, or mark a student absent (AB); marks above the maximum are refused.
- AC3: I can import the same grid from a spreadsheet (row 1: admission number and subjects; row 2: maximum marks; then one row per student) with a preview, like US-1702.
- AC4: Each student's result shows the overall percentage for the exam and the change from the previous exam of the year.
- AC5 (FT-02, lead default D88, PO to confirm): Given the principal set up the subject catalogue of Class IX for the year (from the unverified board defaults or by hand) and allocated me Mathematics in 9A and 9B, as a subject teacher I see only 9A and 9B and only the Mathematics column, without overall percentages; saving another subject or opening another section is refused; the exam lock and "someone else changed this mark" still apply. Subject teachers do not get attendance. [FR-MRK-026..040; ADR-0060]
- AC6 (FT-02): Marks typed before the catalogue keep their free-text subject until the exam coordinator maps each one to a catalogue subject on the mapping screen, after a preview of the papers it changes; a student with both papers in one exam blocks the mapping until corrected. A sheet header that names no catalogue subject is left out with the closest subject suggested.
- AC7 (FT-03, lead default D89, PO to confirm): Given the exam coordinator chose the unverified "AP State Board CCE" scheme for Class IX (FA1-FA4 together 20%, SA1-SA2 80%; weights only within the scheme's limits) and tagged each exam with its type, the section's term and annual results per subject are worked out from the marks with the grade from the scheme's scale, change as soon as a mark is corrected, and cannot be typed; an absent paper is left out. [FR-MRK-041..060]
- AC8 (FT-04, lead default D89, PO to confirm): Given the class teacher typed a short remark for each student (no Aadhaar numbers, at most 300 characters) and every exam of the term is locked (the screen offers Lock for any that is not), the exam coordinator generates the section's report cards, the principal approves them, and each card prints on A4 with the school letterhead, subjects and components, grades, days present out of working days, the remark and signature lines; no rank unless the school turned it on; generating again after a correction keeps the earlier PDFs as versions. [FR-RC-001..030]

**US-1711** · As a principal or office admin, I want one click to give each section's class teacher the report cards, the attendance summary and the PTM sheet, and to invite every family on WhatsApp with their slot, so that the term's parent-teacher meeting (the AP Mega PTM) runs on time. [FR-PTM-001..030] *(Lead default, wave F7; PO to confirm.)*
- AC1: Given I hold `ptm.manage`, I plan a meeting for the current year with a title, the term it discusses, the date, a time window, the slot length (10 minutes by default) and the sections; "Make slots" gives every student a time in roll-number order (families share a slot when the class does not fit) and I can move a family to another time.
- AC2: Parents never book or change a slot themselves: a parent who replies to the invitation or calls is given a new time by the office, who records it in SchoolOS (ADR-0046: no parent writes).
- AC3: Before sending the invitation I see how many families will get it, who is left out and why (no slot, no opt-in, opted out, already invited for this time) and the estimated cost; only then do I send it. It goes only to guardians opted in for notices, at most once per slot time, as a utility message without any promotion; STOP is honoured.
- AC4: The class teacher sees only their sections; on the day they tick who came; the meeting shows per section how many came.
- AC5: "Download pack" makes one A4 PDF per section: the PTM sheet (student, guardian, slot, a signature column and space for the teacher's notes), the attendance summary for the term and the section's approved report cards for the term (left out, and said so, when not approved or when I cannot see report cards).
- AC6: Every change is audited with counts only; a section or meeting outside my reach is not found.

**US-1704** · As a class teacher, I want to write a short behaviour note about a student so that concerns and progress are not lost in my memory. [FR-EW-010..012] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: A note has a category (positive, observation, concern), a date and up to 500 characters; a full Aadhaar number is refused.
- AC2: Notes are restricted (C3): stored encrypted and visible only to the student's class teacher and the principal; every view is audited.
- AC3: Notes are never sent to an AI provider and never leave the school except in the owner's full data export.

**US-1705** · As a class teacher, I want the system to flag a student who needs follow-up, with the reason in plain words, so that no child slips through. [FR-EW-001..006] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Given a student was absent on 3 consecutive school days (AP follow-up rule), then a flag "Absent 3 school days in a row" is raised the same day, owned by the section's class teacher and due in 7 days.
- AC2: Other rules raise flags for low attendance over the last 30 school days, a low overall percentage or a large drop between two exams, and repeated concern notes; each flag shows the numbers that triggered it (for example "absent 3 days: 22/09 to 24/09").
- AC3: The same situation never raises two flags; a student has at most one open flag per rule.
- AC4: I get an in-app notification in my language when a flag is raised for me and once if it becomes overdue.
- AC5: Given the section has no class teacher who can act, the flag is unassigned and the principal is notified.

**US-1706** · As a flag owner, I want to record what I did and close the flag when it is resolved so that the school can show follow-up was done. [FR-EW-007..009] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: I can add an action (talked with the student, called a parent, met a parent, home visit, remedial support, referred to the principal or counsellor, other) with a date and an optional note; the first action marks the flag in progress and counts as "actioned".
- AC2: I close a flag with a reason (improved, support in place, parent informed, no concern, student left, raised in error) and an optional note.
- AC3: "My flags" lists my open flags, overdue first; I can also raise a flag myself for a student in my section.
- AC4: No flag changes a student's record, marks or attendance, and nothing is decided automatically.

**US-1707** · As a class teacher or principal, I want one timeline per student so that I understand the child before I talk to the parent. [FR-EW-013] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: The student's page has a Timeline tab listing, newest first: enrolment and section changes, monthly attendance, exam results, behaviour notes, flags and actions, and (if I may see certificates) certificates issued.
- AC2: The timeline prints on A4 so the principal can answer a parent's request for the data held about their child.
- AC3: Opening a timeline is audited; given the student is not in my sections, it is not found.

**US-1708** · As a principal, I want to see every flag, reassign owners and set the school's thresholds within safe limits so that follow-up works for our school. [FR-EW-014, FR-EW-015] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: The school view lists all flags with filters (status, indicator, overdue) and a summary: raised, actioned within 7 days (the M5 exit metric), overdue and open, as counts for this school only.
- AC2: With a fresh MFA sign-in I can reassign a flag to another staff member who may act for that student, and change thresholds only within the bounds SchoolOS sets (for example the consecutive-absence rule between 2 and 5 days); every change is audited.

**US-1709** · As the school (data fiduciary), I want insights to respect children's data rules so that we stay within DPDP's education exemption. [FR-EW-016..018] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: There is no export, download or share of flags, notes or indicators except the owner's full data export (restricted values masked unless explicitly included) and the printed timeline.
- AC2: Behaviour notes are deleted 1 year after they were written and closed flags 1 year after closing; attendance and marks are school records and are kept per school policy.
- AC3: With a fresh MFA sign-in the principal can erase a note or a flag on a parent's request or when it was entered in error (reason recorded, never the text).
- AC4: No figures are ever combined across schools, and no AI reads insights in M5.

**US-1710** · As a class teacher, I want a first draft of each report-card remark from that child's own marks and attendance so that I edit and sign forty remarks in minutes instead of writing each from nothing. [FR-RC-031..050; ADR-0065; FA-14] *(Lead default D90, PO to confirm; the privacy review of ADR-0065 is the release gate for the AI rewrite.)*
- AC1: Given the school's setting "Draft remarks on report cards" is off (the default), the remarks grid shows no Draft remarks button and the route answers 409 `remark_drafts_off`.
- AC2: Given the principal chose "Phrase bank only" and every exam of the term with marks in 9A is locked, when I (class teacher of 9A) press Draft remarks, each child with results gets a teacher-style English remark from the school's versioned phrase bank (overall band, subjects that stand out, trend against the last term, attendance band) under their remark box; a child without results gets none. No AI provider is called.
- AC3: Given "Phrase bank with AI rewrite", the AI rewrites each phrase-bank draft from that child's own bands and grades only; it never receives a name, roll or admission number, id, behaviour note, early-warning flag, wellbeing record, guardian, caste, religion or Aadhaar. A rewrite that writes a number, grade or subject that is not the child's own, names another child of the section, or uses words about behaviour, health, family or identity is replaced by the phrase-bank draft, with the reason shown.
- AC4: When the school's AI is off, its AI budget is used up or the provider fails, I still get the phrase-bank drafts and the screen says so.
- AC5: Nothing is saved when drafts are made: I press "Use this draft", edit as I like and save the remarks as usual; the save's audit event records which remarks started from a draft and of which kind. Drafts are audited with counts only.
- AC6: I can draft only for my own sections (another section or school: 404; a role without `report_card.remark`: 403); drafts are refused while the term's cards are approved (409 `report_cards_approved`) or an exam is unlocked (409 `exams_not_locked`).
- AC7: Model calls count against the school's AI budget and are metered like notice drafts; they are not answers of the AI answer bundle.

---

### C18 · Tally read connector (M6)

*Proposed from the roadmap scope (14 · M6); PO to confirm. **Built behind the per-school flag `tally.connector.enabled` (default off); ADR-0032 Proposed.*** A small agent on the office PC reads fee ledgers from TallyPrime and sends them to SchoolOS; it only reads, and SchoolOS never connects into the school network. Ledger names are usually student or parent names: C2 personal financial data, readable with `finance.read` only. Exit (14 · M6): fee-due questions answered from synced Tally data; the accountant confirms the figures match Tally.

**US-1801** · As the owner, I want to connect the office PC that runs Tally with a one-time code, so that only that PC can send our Tally figures. [FR-TALLY-001, FR-TALLY-002, FR-TALLY-003] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: Given I signed in with MFA recently, when I choose "Add an agent" and name the PC, then SchoolOS shows a one-time code once, with the command to run on the PC and the time it expires (30 minutes); only a hash of the code is kept.
- AC2: When the agent is enrolled with the code, then the code cannot be used again, the PC appears in the agent list with its version and Tally product, and the event is in the audit log.
- AC3: A wrong, used or expired code is refused without saying which; after 10 wrong codes in an hour from one address (or 50 from all addresses) further attempts are refused, so an outsider cannot lock the office PC out (AA-15); a school that is not active cannot enrol; a school has at most 2 active agents.
- AC4: The agent only reads from Tally on the same PC and only sends to SchoolOS over HTTPS; nothing personal is written to the PC's disk.

**US-1802** · As the owner, I want to see whether the agent is syncing and revoke it when the PC is replaced or lost. [FR-TALLY-002, FR-TALLY-009] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: The connector screen shows active agents, last sync, the Tally as-of date, the company, the groups selected and how many ledgers are linked.
- AC2: When an active agent has not called for 48 hours, the owner and finance readers get one in-app notice (EN/TE) and the screen marks it "Not syncing". *(Telugu part deferred: hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036.)*
- AC3: Revoking (recent MFA sign-in) stops the agent at once; figures already synced stay and are marked with their date.

**US-1803** · As the accountant, I want to choose which Tally ledger groups are sent and link each ledger to the right student, so that only fee ledgers leave the PC and dues are counted for the right child. [FR-TALLY-004, FR-TALLY-005, FR-TALLY-006] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: I see the groups of the open Tally company (names only) and choose the fee groups; the screen tells me not to choose salary, supplier or bank groups; the server refuses ledgers from any other group.
- AC2: On the linking screen I see the ledgers not linked yet, with up to 5 suggested students found by searching the ledger name among the students I can see; I link or unlink each one myself (one family ledger may be linked to several siblings). SchoolOS and the AI never link on their own.
- AC3: Ledger and student searches never put names in the URL.

**US-1804** · As the accountant or principal, I want a list of students with dues and the school totals, with the Tally date, so that I can follow up and compare with Tally. [FR-TALLY-007] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: The fee dues screen lists students with dues from their linked ledgers, highest first, with admission number, class, the number of ledgers and the as-of date; totals show the students with dues, the total due and what sits on unlinked ledgers.
- AC2: Only school-wide `finance.read` holders see it; others see a plain explanation (403/404 from the API).

**US-1805** · As the accountant or management, I want to ask "What does this student owe?" or "What are the total fee dues?" in Ask the school and get the Tally figure with a source chip. [FR-TALLY-008] *(Proposed from the roadmap scope; PO to confirm.)*
- AC1: The answer gives the figure from the student's linked ledgers only, with the Tally as-of date and a source chip that opens the fee dues screen; with no linked ledger it says so and never guesses.
- AC2: Without school-wide `finance.read`, or while the connector is off, the fee tool is not offered and the answer says the records do not show it.

---

### C19 · Board and portal readiness: APAAR consent, PEN and transfer-in (R1)

Stories of the 2026-27 plan (docs/18 §3 R1.2-R1.3; owner decisions D1, D3, D9 of 2026-10-10; ADR-0039).

**US-1901** · As an office clerk, I want to record each parent's APAAR consent decision with the signed form so that the school can show who agreed, who refused and when. [FR-APC-001..003, PRV-021]
- AC1: I record `given` (only with the signed form uploaded as evidence), `refused`, `withdrawn` (only after a given consent) or `pending` (form sent home), with who decided and the date on the form.
- AC2: Every decision is added to the student's history; nothing is overwritten, and the history shows who recorded each entry and when.
- AC3: Typing an Aadhaar number into the note is refused; the form never shows one.

**US-1902** · As an office clerk or class teacher, I want to print the APAAR consent form for one student or a whole section, in the language our parents read, so that every parent gets a form that lets them say yes or no. [FR-APC-004]
- AC1: The form offers "I give consent" and "I do not give consent" side by side and says admission and studies do not depend on the answer (Supreme Court order of 20 July 2026, as reported; to check against the official form).
- AC2: The principal chooses English or Telugu for the printed form once for the school; the staff screens stay English.
- AC3: I can print only the students whose answer is still pending. Each print is in the audit log.
- AC4: I can also get the forms of a student or a section as one PDF made by SchoolOS, in the parent language (Telugu forms print correctly even though the staff screens are English). [FR-APC-007]

**US-1903** · As a principal or class teacher, I want given / refused / pending counts per section and the list of pending students so that I can follow up before the board and portal windows. [FR-APC-005, FR-APC-006]
- AC1: Class teachers see only their sections.
- AC2: A child whose parents refused is shown as refused, never as missing, and the APAAR readiness checks do not ask the office to generate an APAAR ID for that child.

**US-1904** · As an office clerk admitting a child from another school, I want SchoolOS to stop me creating a second record for a child whose PEN or APAAR ID we already have, and to tell me to import the child into UDISE+ by PEN, so that the child is never "active in two schools". [FR-STU-017..019, FR-IMP-010]
- AC1: The PEN is 11 digits (spaces allowed while typing); it can come from UDISE+, the transfer certificate or the office.
- AC2: A PEN or APAAR ID already on another current record is refused with a link to that record (also in imports, as a row error); the same number twice in one file is an error on both rows.
- AC3: A transfer-in admission needs the PEN; checking the number first tells me whether to open the existing record, re-admit a former student, import the child by PEN, or search UDISE+ by name and date of birth.
- AC4: I can find a student by exact PEN, like the APAAR ID search.

**US-1905** · As an exam coordinator, I want the UDISE+ check sheet to follow the 2026-27 Student Module so that I can type each child's details into the portal field by field. [FR-EXP-006]
- AC1: The sheet lists, in the portal's order, every field SchoolOS holds, including PEN and APAAR ID; fields SchoolOS does not hold (and the Aadhaar number, which it never stores) are named for me to enter from the card or the form.
- AC2: The profile says which public documents it came from and that it is not yet confirmed with a school (owner decision D3).

**US-1906** · As an exam coordinator or principal of a CBSE school, I want a list per Class IX-XII section of the students whose board registration or list of candidates would be rejected today for the APAAR ID, with the reason, who acts and the next step, so that we fix them before the board window. [FR-APC-008..020; wave F6, lead decision D89, PO to confirm]
- AC1: Each student shows every reason: no consent decision, consent given but no ID, an ID that is not 12 digits or is on two records, an ID not yet verified, or name, date of birth or gender that differ between UDISE+ and Aadhaar as printed; each with who acts and a link to the existing step (consent form, letter to the parent, UDISE+ correction, correction request, the student record).
- AC2: A parent's refusal is shown as a refusal with the board's code for it, never as a gap to chase.
- AC3: The list prints on A4 for one section or every board class; the board rules are marked "not yet confirmed" with their sources; classes of boards that do not ask for APAAR (AP State Board, CISCE as far as we know) are shown as not applicable.
- AC4: No APAAR ID or Aadhaar number is ever shown or printed; class teachers see only their sections.

---

### R2 · Office essentials around the wedge (C20-C25)

Stories of the 2026-27 plan, release R2 (docs/18 §3 R2; owner decisions D4-D9 of 2026-10-10; ADR-0042..ADR-0047). The engineering choices these stories rely on were proposed in the ADRs and **accepted by the owner on 2026-10-14** (owner decisions D12-D30 of 2026-10-14, docs/18 §8); none is open. **Status (2026-10-21):** waves R2-0..R2-3H are built (docs/14 R2 status); each capability below ends with an "as built" note naming what is built and what stays open. Every story also carries the standing definition of done (CLAUDE.md §8): authz allowed / denied 403 / other school 404, audit in the same transaction, no personal data in logs or URLs, English strings (Telugu only on parent-facing surfaces, ADR-0044), usable at 1366×768 and keyboard-only.

**R2 personas** (in addition to §2):

| Persona | Who | Top jobs in R2 |
|---|---|---|
| **Ravi, office assistant at the fee counter** (`office_staff`) | Takes cash, cheques and UPI payments at the counter, often with a queue | Find the child in seconds, take the payment, print or send the receipt, never make an arithmetic mistake |
| **Padma, accountant** (`accountant`) | Sets up fee plans with the principal, reconciles the bank and Razorpay, chases dues | One receipt book for every mode, a daily collection report that matches the cash box, bank and Razorpay matched without retyping |
| **Principal** | Approves concessions, receipt cancellations, refunds, TCs; approves notices | Nothing changes money without a second person; parents get correct, timely messages |
| **Owner / correspondent** | Signs the Razorpay and Meta agreements for the school | Money goes straight to the school's account; the school's own number; knows what messages cost |
| **Srinivas, parent** | Father of a Class 7 child; reads WhatsApp on an Android phone, prefers Telugu | Gets notices, absence alerts, fee reminders and receipts from the school's number; opens a link and pays or reads without an app or password; can say STOP |
| **Verifier** (receiving school, employer, office) | Holds a paper TC from another school | Checks in seconds that the TC is genuine and unchanged |

#### C20 · Certificates: AP TC format and public verification (R2.1; ADR-0045)

**US-2001** · As an office admin in an AP State Board school, I want transfer certificates in the AP TC layout so that receiving schools and offices accept them without retyping. [FR-CERT-015, FR-CERT-016, FR-CERT-017, FR-CERT-018]
- AC1: Given the principal chose the `ap-tc-2027` format in certificate settings, when I prepare a TC, then the preview shows the AP fields in the AP order, each with its source (admission register, verified or provisional) or as a TC input I type (for example identification marks, languages studied, whether qualified for promotion, date of application).
- AC2: The format says it is built from public sources and not yet confirmed with a school (owner decision D3); a school can switch back to the generic format; certificates already issued keep the format they were issued in.
- AC3: The TC prints the UDISE+ PEN when the school holds a verified value; it prints the APAAR ID only when the parent consented and the ID is verified, never for a refused or withdrawn consent.
- AC4: Religion and caste status print as labelled blanks to fill by hand, unless the school asks for them to be printed (a principal's setting with step-up, audited; owner decision D15 of 2026-10-14). No Aadhaar data is ever printed.

**US-2002** · As an office admin, I want every certificate I issue to carry a verification code and a QR so that anyone holding it can check it is genuine. [FR-CERT-019, FR-CERT-020, FR-CERT-023]
- AC1: When a certificate or a duplicate is issued, then it gets a 16-character code (printed in four groups) and a QR that opens the verification page; the code is not derived from the serial, the student or the school.
- AC2: The PDF and the print view show the code, the QR and "Check this certificate at <address>/v".
- AC3: Given a certificate issued before R2, when the principal chooses "Add verification code" (step-up, reason), then a code is created and audited; the original paper has none, so the next duplicate carries it.

**US-2003** · As a verifier, I want to scan the QR or type the code on a public page so that I can see whether the certificate is genuine and what it says. [FR-CERT-021, FR-CERT-022, FR-PUB-004]
- AC1: Given a valid code, the page shows "Valid", the school's printed name and place, the certificate type, serial, date of issue and exactly the values printed on that certificate, nothing from today's records.
- AC2: Given a duplicate, the page also says "Duplicate copy n of serial …"; given a cancelled certificate, it shows school, type, serial and "Cancelled on <date>" without the printed values.
- AC3: Given an unknown, mistyped or withdrawn code, the page says "We could not find a certificate with this code. Check the code or contact the school that issued it." with no hint of any school; dashes, spaces and letter case in a typed code do not matter.
- AC4: There is no search by serial, name or date of birth. After 20 lookups in 10 minutes from one address the page asks to wait. The page is not indexed by search engines and sends no referrer.

**US-2004** · As a principal, I want to see when our certificates were checked online and withdraw a code that was misused, so that verification stays under the school's control. [FR-CERT-023, FR-CERT-024]
- AC1: The certificate detail shows how many times it was checked and when it was last checked (no visitor data beyond that).
- AC2: Given I hold `certificate.approve` with step-up, I can withdraw a code with a reason; the page then answers "not found" for it; a duplicate issued later gets a new code.
- AC3: Every successful check and every withdrawal is in the school's audit log.

**US-2005** · As an office admin preparing a TC, I want to see the student's outstanding fees for information only, so that I can remind the parent, without the system ever holding the TC back. [FR-CERT-025, FR-FEE-030] *(owner decision D16 of 2026-10-14)*
- AC1: Given fees are on and I hold `finance.read`, the TC preview shows the outstanding balance as a note; it is never printed on the TC and never blocks issue or approval.

**US-2006** · As an exam coordinator in a CBSE or CISCE school, I want the generic TC to stay available and later board formats to plug in without changing issued certificates. [FR-CERT-015]
- AC1: Formats are versioned files; adding one needs no migration; the certificate stores the format key and version it was issued with.

**C20 as built (wave R2-1A, 2026-10-17).** US-2001..US-2004 and US-2006 are built with their ACs as automated tests (docs/03 §3.19 "As built"; docs/14 R2-1A status). Refinements: a PEN or APAAR ID that may not be printed shows "—" on the TC; the code alphabet is Crockford base32 and a typed `O` reads as `0`, `I`/`L` as `1`; the code and QR are printed while the school's verification host is set; a code can be added later only to a certificate that never had one (a withdrawn code's paper is replaced by a duplicate). **US-2005 is not built yet**: it needs the fee ledger (wave R2-1B). *Update 2026-10-21 (wave R2-4):* US-2005 is built: the TC preview shows the outstanding balance (and what is overdue) as an information note to staff holding `finance.read`, with a link to the fee account; it is never printed and never blocks issue or approval (FR-CERT-025).

#### C21 · Fee ledger, receipts and payments (R2.2; ADR-0042)

**US-2101** · As an accountant with the principal, I want to set fee heads and a fee plan per class for the year with instalments, so that every student's dues are calculated the same way. [FR-FEE-002..FR-FEE-005, FR-FEE-023]
- AC1: Given I hold `fee.manage`, I can create fee heads (tuition, admission, exam, books, transport, other; each GST-exempt by default) and, per academic year and class (optionally per category such as "new admission"), a plan of heads with amounts and an instalment schedule (number, due date, amount per head).
- AC2: When I apply a plan to a class, then each active student of the class gets a fee account for the year and one charge per instalment and head, in one job with a summary (accounts created, already present, skipped and why); applying again changes nothing.
- AC3: A student admitted mid-year gets the instalments due from their admission date onwards unless I choose otherwise.
- AC4: Changing a plan after charges were posted does not rewrite them: the difference is proposed as adjustments that need approval (US-2104).
- AC5: A head marked taxable cannot be collected through receipts (the school invoices it in Tally); I am told why.

**US-2102** · As an office assistant at the counter, I want to take a fee payment and print or send the receipt in under a minute, using only the keyboard. [FR-FEE-010, FR-FEE-011, FR-FEE-022, NFR-PERF-008]
- AC1: Given I hold `fee.collect`, I open "Collect fees" (shortcut), type part of a name or the admission number and pick the child with the arrow keys; the dues show per instalment and head, oldest first, with late fees.
- AC2: I type the amount (pre-filled with the total due), choose the mode (cash; cheque with number and bank; bank transfer with reference; UPI QR with the UTR), and see how the amount is allocated (oldest due first; I may change it before saving).
- AC3: When I save, then in one transaction the receipt gets the next number of the school's single series for the financial year (for example `RCT/2026-27/000123`), the ledger records the payment, the content is frozen, and the receipt prints (A5 by default; A4 configurable) and, if a guardian opted in for fees, is sent on WhatsApp (US-2206).
- AC4: Two assistants saving at the same moment get consecutive numbers, never the same one, and a failed save leaves no gap.
- AC5: The receipt date is today (IST); there is no backdating. An amount above the total due is refused (no advances in R2).
- AC6: A UTR already on another issued receipt is refused with a link to that receipt. A full Aadhaar number typed into any note is refused.

**US-2103** · As a principal, I want concessions to need my approval so that no fee is reduced by one person. [FR-FEE-008]
- AC1: Given I hold `fee.concession.request`, I request a concession for a student (type such as sibling, staff ward, merit, hardship, RTE, other; an amount or a percentage of chosen heads and instalments; a reason; an optional evidence document).
- AC2: A different person holding `fee.concession.approve` (principal or accountant) approves (step-up) or rejects with a reason; I cannot approve my own request (service check and database `CHECK`). On approval the ledger records the concession entries and the student's dues change at once.
- AC3: An approved concession is never edited; to undo it, a reversing adjustment is requested and approved the same way.

**US-2104** · As an accountant, I want late fees added automatically by the school's rule, and waivers and adjustments approved by someone else. [FR-FEE-007, FR-FEE-009]
- AC1: Given the plan has a late-fee rule (a flat amount per overdue instalment after a grace period, or an amount per day with a cap), the nightly job adds each late fee once (running it again adds nothing) and never compounds.
- AC2: A waiver of a late fee or any manual adjustment is requested and approved by two different people, with a reason, and recorded in the ledger as its own entry.

**US-2105** · As an accountant, I want a wrong receipt cancelled only with a second person's approval, keeping its number, so that the receipt book always reconciles. [FR-FEE-012]
- AC1: Given I hold `fee.collect` or `fee.manage`, I request cancellation with a reason (wrong student, wrong amount, cheque dishonoured, duplicate entry, other).
- AC2: A different person holding `fee.receipt.cancel` approves (step-up); then in one transaction a cancellation record is written, the ledger reverses the payment, the receipt shows "Cancelled on <date>" everywhere, and its number is never reused.
- AC3: A cancelled receipt's parent link still opens and says it was cancelled. Nothing ever edits a receipt.

**US-2106** · As an accountant, I want to refund a payment with a voucher and a second person's approval. [FR-FEE-013, FR-PAY-011]
- AC1: I request a refund against a receipt (amount up to what was paid and not yet refunded, reason, mode). A different person holding `fee.refund.approve` (principal or accountant) approves with step-up.
- AC2: For a Razorpay payment, SchoolOS asks Razorpay to refund to the payer; the refund voucher (`RFD/2026-27/0001`) and the ledger entry are written when Razorpay confirms. For cash or cheque, the voucher is written on approval.

**US-2107** · As an owner, I want to connect the school's own Razorpay account so that online fees go straight to our bank account. [FR-PAY-002..FR-PAY-004, FR-PAY-012, FR-PAY-013, FR-PAY-016]
- AC1: Given I hold `payments.configure` with step-up, "Connect Razorpay" takes me to Razorpay to sign in to **our** account and allow SchoolOS; back in SchoolOS the account shows as connected with its Razorpay account id, and a webhook is set up for us.
- AC2: The page says plainly: money goes to the school's Razorpay account and bank; SchoolOS never holds it; Razorpay's own fees apply.
- AC3: Until SchoolOS is an approved Razorpay partner (it applies once a staging demo exists; D13), an operator can help us paste a key id and key secret from our own dashboard instead; the secret is stored encrypted and never shown again.
- AC4: Disconnecting stops new links at once, keeps all receipts and history, and is in the audit log. If we revoke SchoolOS in Razorpay's dashboard, SchoolOS marks the account disconnected and tells the owner.

**US-2108** · As an office assistant or accountant, I want to send a parent a payment link for what is due, so that the parent can pay from the phone and the receipt appears by itself. [FR-PAY-005..FR-PAY-009, FR-PAY-015]
- AC1: Given online payments are connected, from the student's fee page I choose instalments and "Send payment link"; SchoolOS creates a Razorpay link for that amount (no name, phone or email sent to Razorpay) and sends the dues page to opted-in guardians on WhatsApp, or shows the link for me to share.
- AC2: When the parent pays, then within a minute of Razorpay's webhook a receipt is issued in the same series (mode "Razorpay", with the payment id), the ledger records it, and the guardian gets the receipt message if opted in.
- AC3: The same payment reported twice creates one receipt. A payment whose amount differs from the link, or that SchoolOS cannot match, appears on the reconciliation list, never as a guessed receipt.
- AC4: I can see each link's status (created, paid, expired, cancelled) and cancel an unpaid link.

**US-2109** · As an accountant, I want UPI payments to our own QR matched with the bank statement, so that I know every UPI receipt really reached the bank. [FR-FEE-014..FR-FEE-017]
- AC1: Given I hold `fee.manage`, I upload the school's bank UPI QR image and payee name once; the counter and the parent dues page show it.
- AC2: Given I hold `fee.reconcile`, I upload a bank statement (CSV or XLSX); the file is read and deleted, credits are listed, and every exact UTR-and-amount match with a UPI receipt is proposed; I confirm the matches in one step (never automatically).
- AC3: UPI receipts not seen in a statement after 7 days (configurable) are listed as exceptions; unmatched credits are listed too, so I can record a payment the counter missed.

**US-2110** · As an accountant or principal, I want the daily collection report and the dues list, so that the cash box, the bank and Razorpay match the receipt book. [FR-FEE-018..FR-FEE-021, FR-FEE-024]
- AC1: The daily report shows receipts by mode and by collector, cancellations and refunds of the day, and the cash and cheque totals to hand over; it prints on A4 and downloads as CSV (the "day book" for entry into Tally).
- AC2: The accountant can close a day; after that no receipt or cancellation can be dated that day.
- AC3: The dues list per class or section shows students with overdue amounts, oldest first, with "Send reminder" and "Send payment link"; downloading it needs step-up (bulk personal financial data).
- AC4: A student's fee page shows the full account statement (charges, concessions, late fees, payments, cancellations, refunds) with the running balance.
- AC5: Class teachers and teachers see no fee data. Fee screens are hidden for a school running alongside its ERP unless the owner turns fees on.
- AC6 (F13): On the student's record, a "Fees" tab lists the student's fee accounts, newest year first, with the balance due, the overdue amount and a link to each account (dues, statement, requests), for school-wide holders of `fee.collect` or `finance.read` while fees are on; nobody else sees the tab. *(FR-FEE-281; lead decision D99, PO to confirm.)*

**US-2111** · As an accountant, I want the reconciliation report for online payments every morning. [FR-PAY-010]
- AC1: At 06:00 IST SchoolOS compares yesterday's Razorpay payments, refunds and settlements with our receipts and lists: paid but no receipt, receipt but not captured, amount mismatch, refunded, settlement not seen after three working days.
- AC2: Each line links to the receipt or the Razorpay payment id; I can mark a line explained with a note (audited). Nothing is changed automatically.

*As built (R2-1B, 2026-10-18):* US-2101..US-2106 and US-2110 work for cash, cheque, bank transfer and UPI (UTR recorded at the counter); sending on WhatsApp (US-2102 AC3, US-2110 AC3), Razorpay (US-2107, US-2108, online refunds in US-2106 AC2), bank statements (US-2109) and the online reconciliation report (US-2111) follow in later R2 waves (docs/14).

*As built (R2-2D, 2026-10-18):* US-2107 (Settings > Online payments: the plain merchant statement, connect with the school's API keys for pilots, Razorpay sign-in once SchoolOS is an approved partner, test, new webhook secret shown once, disconnect; a revoked or refused connection tells the owner), US-2108 (a "Payment links" tab on the student's fee account: choose instalments, copy the link to share, see each link's status and receipt, cancel an unpaid one; WhatsApp sending of the link waits for R2-3G), US-2106 AC2 (online refunds back to the payer after a second person's approval, voucher on Razorpay's confirmation) and US-2111 (Fees > Online reconciliation, each morning at 06:00 IST, explain with a note). When the counter takes the same dues while a parent pays online, only the first becomes a receipt; the other payment is listed for the accountant to refund or explain, never a second receipt. Applying a plan shows a preview and then applies at once (no waiting job). Fees appear once SchoolOS enables them for the school and the owner or principal switches them on in school settings.

*As built (R2-2E, 2026-10-18):* US-2109 works. AC1: the accountant (`fee.manage`) types the school's payee name and UPI ID once in Settings > UPI QR; SchoolOS draws the school's static QR from them (the same `upi://pay` content a bank's static QR carries, with no amount), so no image is uploaded; the counter shows it on request and the parent dues page will (R2-3H). The counter also checks a typed UTR: already on another receipt (with a link) or already seen in an imported statement. AC2: Reconcile UPI > Bank statement reads the uploaded statement (bank detected automatically, or chosen from SBI, HDFC, ICICI, Axis, Kotak or a generic layout), deletes the file at once and lists the credits; exact UTR-and-amount matches are proposed and ticked, a credit without a UTR is proposed against the only unconfirmed UPI receipt of the same amount near its date (shown, not ticked), and "Confirm N matches" confirms the ticked ones; a credit can also be matched by hand with a receipt of the same amount, or marked "not a fee". AC3: the UPI exceptions tab lists UPI receipts not seen in the bank after the school's window (7 days by default, 1-30), credits nobody matched and confirmed credits whose receipt was cancelled afterwards, with "Find matches again" and the confirmed vs not-yet-confirmed counts; fee.reconcile holders get an in-app summary each morning. A credit whose UTR is on a receipt with a different amount is shown next to that receipt and never "corrected": a wrong receipt is cancelled and issued again.

*As built (R2-3G and R2-3H, 2026-10-18):* receipt messages go to opted-in parents automatically once the school switches them on (the sending part of US-2102 AC3, through the automatic receipt message, not a button), reminders follow the school's offsets (US-2205), and the parent dues page shows the UPI QR and "Pay online" (US-2403). Still open (wave R2-3J): "Send reminder" and "Send payment link" on the dues list (US-2110 AC3), "Send on WhatsApp" on the counter's success panel and the receipt and fee-account message tabs, editing reminder offsets on the web. *Update 2026-10-21 (waves R2-3J and R2-4):* "Send reminder" and "Send payment link" on the dues list (one row, chosen rows or everyone in the list; US-2110 AC3, FR-MSG-025, FR-MSG-027), "Send payment link on WhatsApp" on the student's fee account (US-2108 AC1's WhatsApp part: the dues page with "Pay online"; the staff link on the payment links tab already covered "show the link for me to share"), the fee account's Messages tab (FR-MSG-028), "Send on WhatsApp" at the counter and on the receipt, and the reminder-day editor are built. Who sends in bulk is unchanged (D33: principals by default). US-2112 is built: with fees on, Ask reads the SchoolOS fee ledger (per student, and school and per-class totals) and never Tally (FR-KB-044).

**US-2120** · As an accountant, I want to record what a fee financing partner (Jodo, GrayQuest, LEO1) paid the school for a student, so the parent's fee shows paid while the parent repays the partner in EMIs. [FR-FEE-160..179; ADR-0063] *(lead default D89, PO to confirm)*
- AC1: Fee financing is off until the owner, principal or accountant turns it on in Settings > Fees > Fee financing and adds the school's partners (names from a list; "Other" with a typed name).
- AC2: On the student's fee page the office records a financed payment: the partner and the instalments and heads it covers (each due now). Nothing is posted until the partner settles.
- AC3: When the partner's settlement report arrives, the accountant uploads it (or types one settlement). Exact matches by the partner's id or the admission number become ordinary receipts ("Paid through <partner>") for the financed amount; the partner's fee or subvention is shown as the school's financing cost, never as a concession. Anything that does not match waits in a review list with the reason; nothing is forced. Uploading the same report twice posts nothing twice.
- AC4: If the partner takes a settlement back, the accountant records a clawback; another person approves it like any receipt cancellation. A financing receipt is never refunded to the parent.
- AC5: The parent's receipt page says "Paid through <partner> (EMI with partner)"; the EMI schedule is the partner's and is not shown. SchoolOS never lends, never shares the family's data with the partner and never scores a family.
- AC6: A report shows per month the fees settled through partners, what they paid, the financing cost, clawbacks, unmatched settlements and financed payments still awaited; the Tally voucher file carries the financing cost to its own ledger.

*As built (2026-11-15, D89):* US-2120 works as above (Fees > Fee financing; the fee account's "Fee financing" panel; Settings > Fees > Fee financing; Fees > Reports > Fee financing). Partner names and the report's column headings are marked "not yet confirmed with a partner" (`verified: false`) until a pilot school's real report is seen.

**US-2112** · As management, I want to ask "How much is due from Class 9?" in Ask the school and get the ledger figure with a source chip, when fees are on. [FR-KB-044]
- AC1: Given fees are on and I hold `finance.read`, the fee tool reads the SchoolOS ledger (as of now) instead of Tally; the source chip opens the dues list.
- AC2: Without `finance.read` the tool is not offered.

**US-2113** · As an accountant or principal, before a term exam or the board exam season, I want to see how many students and families in each class owe fees, print the list, and send parents one polite reminder, so that fees come in without ever holding back a hall ticket or an exam. [FR-FEE-143..FR-FEE-159] *(Lead decision D89, PO to confirm.)*
- AC1: Given I hold `finance.read`, Fees > Before exams lets me choose a school exam or a board window from the portal calendar (dates nobody confirmed are marked expected) and shows, per section of its classes, the students and families with fees overdue this year by days overdue, what falls due before the exam and earlier-year dues apart. A class teacher sees nothing here.
- AC2: I can print an A4 list for the accountant (names and amounts, by class then name) and an A4 count-only summary for the principal (no names, no amounts).
- AC3: Given I also hold `message.send`, "Send reminders" previews the families, messages, who is left out and why and the estimated Meta cost, shows the wording parents read ("It is not a condition for the exam, and your child will sit the exam as usual"), and sends one message per child to guardians who agreed to fee messages; a family gets one wave per exam. Earlier-year dues are never in it.
- AC4: The screen, the prints and the message say that fees due never stop a child from sitting an exam (D16); families are never ranked or scored (invariant 14).

*As built (2026-11-15):* US-2113 is built (API, prints, wave and web screen). The new WhatsApp template needs Meta approval per school before the first wave.

**US-2114** · As a parent, I want to approve UPI Autopay once so that each month's fee is paid on its due date without a trip to the office or a reminder. [FR-FEE-180..199; ADR-0064] *(lead default, PO to confirm)*
- AC1: Given the school turned Autopay on for my child's monthly fee plan, when the office gives me an Autopay link, the page shows my child's first name, the monthly amounts Autopay will take (never a late fee), that each debit is at most ₹15,000 and that my bank tells me at least 24 hours before each debit; "Start UPI Autopay" takes me to the school's payment page and my UPI app to approve.
- AC2: After I approve, each instalment is debited for exactly what it still owes and I get the usual receipt, which says "Paid by UPI Autopay".
- AC3: I can stop Autopay at any time in my UPI app or on the page; nothing more is debited.
- AC4: The office sees every mandate with its status, next debit and failed debits, and can pause, resume or stop one with a reason; a failed debit is tried at most 3 times and then the fee stays due at the office.

*As built (F6, 2026-11-15):* US-2114 works end to end with the offline fake provider (the school's own Razorpay account in staging/production after the ADR-0064 release gates). Fees > UPI Autopay holds the school switch, the per-plan switches and the mandates list; the student's fee account has an Autopay tab with "Make Autopay link" (shown once to hand over). The parent's mandate is never stored with their UPI ID.

#### C22 · WhatsApp parent messages (R2.3; ADR-0043)

**US-2201** · As an owner, I want to connect the school's own WhatsApp Business number in a few steps, so that parents get messages from our name and number and we pay Meta directly. [FR-MSG-002..FR-MSG-006, FR-MSG-024]
- AC1: Given I hold `messaging.configure` with step-up, "Connect WhatsApp" opens Meta's sign-up window where I sign in with the school's Meta business login, choose or create the business account and verify the school's number; back in SchoolOS the number, display name, quality rating, messaging limit and billing currency show.
- AC2: The page tells me: the school pays Meta directly with its own payment method; INR billing must be set before 31 Dec 2026 (Meta stops delivering for non-INR accounts after that); new accounts can message 250 people a day until Meta verifies the business, so verify the business first.
- AC3: SchoolOS then submits its message templates to our account; I see each template's status (pending, approved, rejected, paused).
- AC4: Disconnecting stops all sending at once, revokes open parent links sent through it, and is audited. On the dedicated tier the WhatsApp page says it is not available yet.

**US-2202** · As an office assistant, I want to record each guardian's WhatsApp opt-in with evidence, so that we message only parents who agreed. [FR-MSG-008, FR-MSG-009]
- AC1: Given I hold `messaging.optin.record`, on a guardian I record opt-in or opt-out for notices, attendance alerts and fees, with the method (signed form uploaded as evidence, parent's join message, in person) and the date; every decision is a new entry and the history shows who recorded it.
- AC2: I can print a slip per student or section with the school's QR "Send JOIN to get school messages on WhatsApp" in the school's parent language; a parent who sends the join message is opted in for the categories on the slip and gets a confirmation message.
- AC2a (F13): On the join slip screen I can choose "Selected students only", tick students of the chosen section (those I may see) and "Print join slips for selected students". *(FR-MSG-111; lead decision D99, PO to confirm: at most 100 students in one print.)*
- AC3: A guardian without a valid mobile number cannot be opted in. Section counts show opted in, not yet asked, opted out.

**US-2203** · As a parent, I want to stop messages by replying STOP. [FR-MSG-010]
- AC1: When I reply STOP (or tap "Stop messages", or send ఆపు), then within a minute I am opted out of every category, I get one confirmation, and no further message is sent to me until I join again.
- AC2: The school sees the opt-out with its date on the guardian; staff cannot override it; re-joining needs a new opt-in.

**US-2204** · As an office admin, I want to send an approved notice to the parents of chosen classes on WhatsApp, so that every opted-in parent gets it from the school's number. [FR-MSG-011, FR-MSG-012, FR-MSG-017]
- AC1: Given the notice is approved (M4) and I hold `message.send`, I choose classes or sections and see before sending: recipients, skipped and why (no opt-in, no number, opted out), languages, and the estimated Meta cost (for example "412 messages, about ₹56 incl. GST, paid by the school to Meta").
- AC2: When I confirm, messages are queued and sent outside quiet hours (21:00-07:00 IST); each carries the notice title and a link to the full notice page; the delivery report shows sent, delivered, read, failed per class, updating live.
- AC3: A notice is sent at most once to the same guardian unless I choose "Send again" with a reason.

**US-2205** · As an accountant, I want fee reminders sent automatically before and after due dates to opted-in guardians, with a pay link. [FR-MSG-014]
- AC1: Given fee reminders are on, at 10:00 IST on the school's offsets (default 3 days before, on the due date, 7 days after), each guardian opted in for fees gets one reminder per account and offset with the amount due and a link to the dues page (with "Pay online" when connected).
- AC2: No reminder is sent for an instalment already paid, for amounts under the school's minimum, or on a day the school marked as a no-message day.

**US-2206** · As a parent, I want the receipt on WhatsApp right after I pay, so that I do not need to keep paper. [FR-MSG-015]
- AC1: When a receipt is issued (counter or online) and a guardian is opted in for fees, they get a message with the receipt number, amount and a link to the receipt page.

**US-2207** · As a principal, I want parents told the same morning when their child is marked absent. [FR-MSG-013]
- AC1: Given absence alerts are on, at the school's time (default 11:00 IST) each guardian opted in for attendance whose child is marked absent today gets one message with the child's first name and the date; late and leave are not alerts.
- AC2: A later correction sends nothing more; the message says "marked absent at the time of this message".

*FP-09 (wave F5, 2026-11-15; FR-MSG-066..075; lead default D88, PO to confirm; ADR-0043 amendment Proposed pending privacy review):* with the school switch "Absence alert answers" on, the absence alert carries two buttons, "On leave, school knows" and "Please call me". Only the tap is kept. The class teacher sees it next to the day's absence and on the 3-day absence flag, and "Please call me" gives the class teacher a task. "On leave" is not leave permission: the school checks and records leave itself. A separate switch "Late arrival alerts" tells parents of a `late` mark at the absence alert time. Both switches are off by default.

**US-2208** · As an office admin, I want to see what was sent to a guardian and whether it arrived. [FR-MSG-016, FR-MSG-017, FR-MSG-022]
- AC1: On a student or guardian I see each message: purpose, template, language, time, status (queued, sent, delivered, read, failed with a plain reason, skipped with why), and the linked notice or receipt; never the parent's phone in a URL.
- AC2: Permanent failures are not retried; temporary ones are retried up to three times within an hour.

**US-2209** · As an owner, I want sending to pause by itself when Meta lowers our quality or restricts the account, so that the school's number is not blocked. [FR-MSG-007, FR-MSG-021]
- AC1: When Meta reports a red or flagged quality rating, a restriction, or moves a template to marketing, sending of the affected messages stops, the owner and principal get an in-app notice explaining what happened and what to do, and a person resumes when it is safe.

**US-2210** · As a parent who writes to the school's number, I want a polite answer telling me how to reach the office, since nobody reads messages there. [FR-MSG-018]
- AC1: Any message that is not a keyword gets at most one automatic reply a day with the office phone number; the message text is not stored.

*Built in wave R2-1C (2026-10-17): US-2201, US-2202, US-2203, US-2209, US-2210 and the message history of US-2208; US-2204..US-2207 (sending) and the broadcast report are wave R2-3G (docs/14). A staff opt-in after a parent's STOP needs a signed form (US-2203 AC2); a new number needs a new opt-in.*

*FP-06 (wave F5, 2026-11-15; lead decision D88, PO to confirm; behind a per-school switch, off by default): the office prints a "change of number" slip for a guardian; the parent sends `JOIN <code>` from the new number, which makes a pending request (both numbers shown masked); a staff member who may edit the guardian approves it, and the phone change, the revocation of old parent links and the new opt-in happen together. A JOIN never changes a record without that approval. Messages → "Numbers to check" lists guardians whose messages keep failing (FR-MSG-076..085).*

*Built in wave R2-3G (2026-10-18): US-2204 ("Send on WhatsApp" on an approved notice: sections, recipients, skips by reason, languages and the estimated Meta cost incl. GST, confirm with the consequence line, live delivery counts; "Send again" needs a reason), US-2205 (fee reminders at 10:00 IST on the school's offsets, collectable amounts only, no-message dates in WhatsApp settings), US-2206 (receipt message right after a receipt is issued), US-2207 (absence alerts once a day at the school's time, `absent` only), US-2208 AC2 (temporary errors retried after 5 and 20 minutes) and the delivery report per broadcast. Messages that would go out in quiet hours or above the daily cap wait for the next opening instead of being dropped; nothing is sent while the school is suspended (D31). Built in R2-3J (2026-10-21): "Send reminder" from the dues list for chosen rows or everyone in the list (FR-MSG-025), "Send on WhatsApp" on the counter's saved panel and the receipt page (FR-MSG-026), the reminder days on `/settings/fees` (US-2205 AC1), and withdrawing an approved notice, which stops its parent links and cancels messages not sent yet (FR-NOTICE-009).*

#### C23 · Parent language per school (R2.3; ADR-0044)

**US-2301** · As a principal, I want to choose English or Telugu for everything parents receive, while our staff screens stay English. [FR-LANG-001, FR-LANG-002, FR-LANG-005, FR-LANG-006]
- AC1: Given I hold `tenant.settings.manage` with step-up, I choose the parent language; messages, parent pages, opt-in slips, verification slips and the APAAR form use it; staff screens, receipts and certificates as documents stay English.
- AC2: While any Telugu text we would use is not yet reviewed by a fluent reviewer, the setting shows that warning.

**US-2302** · As an office assistant, I want to set one guardian's language when it differs from the school's. [FR-LANG-003]
- AC1: On a guardian I choose English, Telugu or "school default"; a parent can also choose on the opt-in page.

**US-2303** · As an office admin sending a notice in Telugu, I want SchoolOS to ask for the Telugu text before sending and tell me if any parent got English instead. [FR-LANG-004]
- AC1: When the parent language is Telugu, sending a notice needs its Telugu title and text (an AI draft may propose them; I confirm). If a Telugu template is not approved by Meta, English is sent and the delivery report says so.

*As built (R2-0, R2-1C, R2-3G, R2-3H; 2026-10-17..18):* US-2301 (the parent-language card in school settings, step-up and audited, with the "not yet reviewed" warning; staff screens, receipts and certificates stay English), US-2302 (the language on the guardian and in the opt-in panel; the parent can choose it on the opt-in page) and US-2303 (a notice goes out in Telugu only with a real Telugu title and an approved Telugu template, otherwise in English, and the delivery report shows the fallback) are built (docs/03 §3.24 "As built"). Open: a fluent reviewer's sign-off of the Telugu texts (D23).

*FP-10 (wave F5, 2026-11-15; lead decisions D88, PO to confirm):* US-2301 AC (added): given Telugu is switched on and a parent-facing Telugu text has no current review (never reviewed, or edited since), when I choose Telugu for parents, then SchoolOS refuses and says the texts are not reviewed yet; the same holds for a guardian's language and the parent's choice on the opt-in page, and a WhatsApp message with an unreviewed Telugu text goes out in English. US-2303 AC (added): the **Who WhatsApp reaches** screen shows, once a language other than English is in use, guardians and messages per language with how many were opened (counts only; below 5 shown as "Fewer than 5"). The review checklist is `make telugu-review` (docs/03 FR-LANG-007..016).

#### C24 · Parent link pages (R2.3; ADR-0046)

**US-2401** · As a parent, I want to open the full notice from the WhatsApp message on my phone without installing anything or signing in. [FR-PUB-005, FR-PUB-006, FR-PUB-008..FR-PUB-010]
- AC1: Tapping the message button opens a fast mobile page in my language with the school's name, the notice title, date, text and its PDF.
- AC2: The link works for 30 days; after that the page says it has expired and how to get a new one. The same page appears for a wrong or revoked link, naming no school.

**US-2402** · As a parent, I want to open my receipt from the message and keep it. [FR-PUB-009]
- AC1: The receipt page shows the school, receipt number and date, my child's name, class and admission number, amounts per head and mode; it can be saved as PDF; it says "Cancelled on …" if the school cancelled it. The link works for 90 days.

**US-2403** · As a parent, I want to see what is due and pay online or by the school's UPI QR. [FR-PUB-009, FR-PAY-005]
- AC1: The dues page (link valid 7 days) shows outstanding instalments with due dates and late fees, the school's UPI QR and payee name if set, and "Pay online" if the school connected Razorpay; paying online opens Razorpay's page for the school's account and returns to a "Thank you, the school will send your receipt" page.
- AC2: The page never asks for card or bank details itself and lets me change nothing else.

**US-2404** · As an office admin, I want to revoke a link sent to the wrong parent. [FR-PUB-007, FR-PUB-012]
- AC1: Given I hold `message.send`, from the message history I revoke the link; it stops working at once; this is audited. Links are revoked automatically when a guardian is unlinked, changes number or opts out.

**US-2405** · As a principal, I want to know parent pages cannot be used to find other children or schools. [FR-PUB-011]
- AC1: Links cannot be guessed; repeated wrong links from one address are slowed and then refused; no page shows another child, a phone number, an address or a date of birth.

**US-2406** · As a class teacher or the office, I want to send each family a read-only link to their child's approved report card so parents can see it on the phone before the parent-teacher meeting. [FR-PUB-017..FR-PUB-030] *(Lead default 2026-11-15, PO to confirm; ADR-0046 amendment; the privacy review is a release gate.)*
- AC1: Given the principal turned report card links on (off by default) and approved 9A's Term 1 cards, when I open "Share with parents" on the batch, I see how many cards have a link and were opened (no names) and "Send on WhatsApp" shows how many guardians agreed to notices, who is left out and why, and the Meta cost, before I confirm.
- AC2: A parent who taps the message sees only their child's card (subjects, marks, grades, attendance, the remark) and its PDF when the school prints no rank; never a rank, the admission number or another child.
- AC3: When the cards are generated again after a correction, every link to the old cards stops working at once, and queued messages for them are not sent; turning the switch off stops every link.
- AC4: On one card I can make a link for one guardian, shown once, to copy into a message or print.

*As built (R2-3H, 2026-10-18):* US-2401 AC1 (the notice page: title, date, text, "Open the PDF" while the rendered PDF is kept) and AC2 (uniform expired page); US-2402 AC1 (the receipt card, "Save as PDF" once the PDF is stored, a red "Cancelled on …" banner); US-2403 AC1 and AC2 (first name and class, instalments with due dates, late fees and "Overdue", the school's UPI QR and payee, "Pay online" when Razorpay is connected, Razorpay's page for the school's account, the return page "Thank you … the school will send your receipt"; nothing else can be changed and no card or bank details are asked); US-2405 AC1 (another child's, guardian's or school's target is the uniform 404). US-2404's staff revocation is R2-3G's: the API `POST /messages/{id}/revoke-link` (`message.send`, audited) is built; a "Revoke link" button in the web message history is not built yet, and links are not revoked when a notice is withdrawn (M4 has no withdrawal yet). The opt-in page shows the categories and lets the parent choose the message language (US-2302 AC1); stopping stays STOP on WhatsApp.

#### C25 · Ask the school: finish-up (R2.4)

The conversation screens, source chips, follow-ups, feedback, verified answers, history and memory are **built** (docs/17 §5.3, `apps/web/src/features/ask/`; docs/14 M2 status). docs/18 §2 listed them as "not built"; that was stale. R2 adds what is missing.

**US-2501** · As a principal or owner, I want to see how many AI answers the school used this month against our bundle, so that we are not surprised by overage. [FR-KB-040]
- AC1: Given I hold `tenant.billing.read`, the Ask page and "Plan & billing" show "Answers this month: 312 of 1,000 included" (calendar month, IST), and from 80% a quiet notice; extra answers are billed at the bundle's rate (ADR-0038).
- AC2: Other staff see no numbers; they see a banner only when answers are limited (budget used up: search-only results until the month resets, and whom to ask).

**US-2502** · As staff, I want a clear explanation when Ask answers only with search results, so that I know it is not broken. [FR-KB-041]
- AC1: When an answer is search-only because the budget is used up, AI is off for the school, or the AI service is unavailable, the answer says which, in plain words, with what to do next.

**US-2503** · As staff, I want every `sos://` source link in an answer or verified answer to open the right screen, or say plainly that I can no longer open it. [FR-KB-042]
- AC1: Source links resolve through `GET /knowledge/resolve`; a source I may not open answers 404 and the chip reads "Source you can no longer open".

**US-2504** · As the product owner, I want end-to-end tests of the Ask journeys so that releases do not break them. [FR-KB-043]
- AC1: Playwright covers ask and stream, citations and popovers, feedback, follow-ups, rename/pin/delete, memory add/confirm/forget, search-only and budget banners, keyboard-only use at 1366×768 and a 375 px phone.

*As built (R2-2F, 2026-10-17):* US-2501..US-2504 are built (usage meter and banners, search-only reasons, `/knowledge/resolve`, Playwright Ask journeys in `e2e/ask.spec.ts`; docs/14 R2-2F status). US-2112 (C21) stays open.

---

### R3 · Compliance pack and differentiation (C26-C31)

Stories of the 2026-27 plan, release R3 (docs/18 §3 R3, planned Apr-Jun 2027, before DPDP's day-to-day duties start in mid-May 2027; docs/08 §2). **Status: built 2026-10-21** (C26-C29 and C31 in waves R3-1A..R3-1D; each capability has its "As built" note), except C30 (below). Hardening wave R3-2F is built (2026-11-01): cross-module tests, Playwright journeys with axe on every R3 screen, and lead decisions D47 and D48 (ADR-0054); a browser acceptance pass of the new screens by a person is still open. The engineering choices are in ADR-0048..ADR-0053, accepted by the lead engineer on 2026-10-21 because the owner asked not to be asked (lead decisions D36-D48, docs/14 R3 and docs/18 §8; the owner may revisit any of them). **C30 (RTE register) is designed but not scheduled**: owner decision D10 left the RTE register out of this year's build and stands until the owner reopens it (D43). Everything about the law comes from docs/08 and is **not legal advice** (D30). US numbers: no `US` sequence exists in the id reservation tool, so these are the next free numbers by capability (US-2601 onwards). Every story also carries the standing definition of done (CLAUDE.md §8).

**R3 personas** (in addition to §2 and the R2 personas):

| Persona | Who | Top jobs in R3 |
|---|---|---|
| **Principal as grievance officer** | Named in the school's privacy notice as the contact (`privacy_contact`) | Answer parents' requests and complaints within 7 days, decide what can be erased, sign off access reports, record breaches and meet the 72-hour report |
| **Lakshmi, office admin** | Logs requests at the counter, prints forms, prepares the CBSE disclosure and RTE claims | Know what is due this week, never hand a child's data to the wrong adult |
| **Owner / correspondent** | Signs the DPA with SchoolOS, issues notices | Show an inspector or a parent that the school follows DPDP and CBSE rules |
| **Exam coordinator** | Owns UDISE+, SSC and CBSE submissions | Be reminded before each portal window with the number of students not yet ready |
| **Parent** | Asks the office what the school holds, wants a correction, withdraws a photo consent, complains | A clear answer by a date, in writing |

#### C26 · DPDP processor pack: notices, data-principal requests, grievances, record classes (R3.1; ADR-0048)

**US-2601** · As the owner, I want SchoolOS's DPA, privacy notice, terms and DPIA templates so that the school can sign and issue them before real data goes in. [FR-DPDP-001, FR-DPDP-002]
- AC1: The templates (`docs/legal/`) say "Not legal advice" at the top, carry a version, list their placeholders, and mark every point the law summary (docs/08) does not settle as "(to confirm)".
- AC2: In SchoolOS I can preview the parents' and staff notices filled with the school's name, address and privacy contact, and download them as A4 PDF.

**US-2602** · As the principal, I want to record which notice we issued, when and how, so that we can prove parents were told. [FR-DPDP-003, PRV-001]
- AC1: Given I hold `privacy.request.manage`, I record a notice issue (audience, template version, language, date, channel, the final PDF as a document); the list shows every issue with its version, newest first.
- AC2: When SchoolOS publishes a newer template version, the privacy page says "A newer notice version exists" until we record issuing it.

**US-2603** · As the principal, I want the school's privacy contact set once and printed everywhere it is needed. [FR-DPDP-004, PRV-011]
- AC1: Given I hold `tenant.settings.manage` with step-up, I set the contact (name or designation, office phone, e-mail); notices, letters and access reports print it; staff see it in the app footer.

**US-2604** · As office admin, I want to log a parent's request or complaint with a due date so that nothing is forgotten. [FR-DPDP-005..007, NFR-PRV-004]
- AC1: I choose the kind (access, correction, erasure, nomination, consent withdrawal, grievance, other), the child or guardian or staff member it is about, who asked and how I checked who they are (in person with a document seen, their phone matches the guardian's number on record, or a staff member signed in); the due date is 7 days after receipt (the school may set fewer, never more).
- AC2: The request text and my notes are never shown in logs or audit entries; the list shows kind, subject, status and days left, with overdue ones first.
- AC3: I can print an acknowledgement letter with the reference and due date.

**US-2605** · As the principal, I want an access report for one child, guardian or staff member so that I can answer "what do you hold about us?". [FR-DPDP-008..010, NFR-PRV-007]
- AC1: The report lists, per kind of record, what SchoolOS holds about that person, where it came from and how long it is kept; never another child's data and never an Aadhaar number (only "last 4 digits and as-printed details held").
- AC2: The report is released only by someone other than the person who logged the request, with step-up; it is downloadable for 24 hours to print or hand over; SchoolOS does not send it.
- AC3: Every module that holds personal data contributes to the report (a test fails when a new module forgets).

**US-2606** · As the principal, I want a correction request to lead to the usual change request with evidence, so that official records are corrected properly. [FR-DPDP-011]
- AC1: From the request I open a change request (identity fields) or the normal edit; the request shows its linked changes and closes when they are decided; SchoolOS never edits a record because a request says so.

**US-2607** · As the principal, I want to see what can lawfully be erased before I decide, so that I never delete an official record by mistake. [FR-DPDP-012..014, PRV-009]
- AC1: For an erasure request the screen lists each kind of record with "can be erased", "kept: legal obligation", "kept: official record" or "kept until <date>", with the reason in words from the record-class catalogue.
- AC2: Approving (step-up, not the person who logged it) erases what can be erased in one go and lists anything needing a manual step; the admission register, issued certificates, financial records in their 8-year period and the audit log are never erased on request.

**US-2608** · As a guardian or staff member, I want to name someone to act for me, and as the principal I want to answer complaints in writing, within the same register. [FR-DPDP-015, FR-DPDP-016]
- AC1: A nomination records the nominee's name, relationship and contact (restricted) and can be withdrawn.
- AC2: A grievance is closed only with a written response, which I can print from the letter template.

**US-2609** · As the owner, I want to see every kind of record SchoolOS keeps with its retention and whether it can be erased. [FR-DPDP-017]
- AC1: The Data retention screen shows the record classes read-only (owner module, retention, basis, erasure rule); they match docs/05 §13 exactly (test).

*Status of C26 (2026-10-21):* **built** in wave R3-1A (US-2601 AC2, US-2602..US-2609; US-2601 AC1 was the docs/legal templates). The web screens are `/privacy/requests` (list, new, detail), `/privacy/notices` and `/settings/privacy`.

#### C27 · Consent register for optional purposes (R3.1; ADR-0049)

**US-2701** · As the principal, I want to choose the optional purposes the school asks parents to consent to (for example photos on the website) with a clear description. [FR-DPDP-020, PRV-006]
- AC1: Given `tenant.settings.manage` with step-up, I enable suggested purposes or add our own (label, what, why, who receives it, for how long); editing a purpose already answered makes a new version.

**US-2702** · As office staff, I want to record each family's decision with the signed form and print forms that offer "I do not agree" next to "I agree". [FR-DPDP-021..023]
- AC1: Same rules as the APAAR register: `given` needs the signed form; history is append-only; withdrawal only after a given consent; no Aadhaar number on forms or notes.
- AC2: No decision counts as "not given" wherever SchoolOS checks a purpose.
- AC3: While Telugu is switched off (`SOS_TELUGU_ENABLED`, ADR-0036) the forms and their PDFs are printed in English, even when the school's parent language is Telugu (lead decision D47, 2026-11-01; ADR-0054; built in R3-2F). With the switch on, the language asked for is used, else the school's parent language.

**US-2703** · As the principal, I want one view of a child's consents: optional purposes, APAAR and the guardians' WhatsApp opt-ins. [FR-DPDP-024..026]
- AC1: The view shows each with its own source and date; APAAR and WhatsApp are changed only on their own screens. Section counts per purpose for class teachers of their sections.

*As built (R3-1B, 2026-10-21):* US-2701..US-2703 work: Settings > Consent purposes (suggested purposes, the school's own, a new form version when an answered text changes), the student's Consents tab (record a decision with the signed form, history, the one view with APAAR and WhatsApp opt-ins), Consents (section counts per purpose, print forms, PDF). A parent's `consent_withdrawal` request (C26) records the withdrawal in the register and the two link both ways (integrated with R3-1A at merge). D47 built in R3-2F (2026-11-01; ADR-0054): forms and their PDFs are English while Telugu is off. APAAR consent forms keep their own rule (ADR-0039, D9).

**US-2704** · As office staff, I want to record how I checked the parent who signed a consent (on our admission record, or an identity document I saw) without writing down any ID number, and as the principal I want the DPDP checklist to tell me which consents lack that check and which students are now 18, so that we can show verifiable parental consent under DPDP Rule 10 before May 2027. [FR-DPDP-067..080; wave F6, lead decision D89, PO to confirm]
- AC1: A consent ("agreed" / "given") cannot be saved without the check; "on our admission record" needs the guardian.
- AC2: The check is shown in the history, the access report and the full export, and counted on Privacy > DPDP readiness.
- AC3: What is not built (DigiLocker, guardian ages, Rule 11 guardianship, a consent at admission for core records) is written down as a proposal in docs/privacy/dpdp-rule10-gap-check.md.

#### C28 · Breach handling (R3.1; ADR-0050)

**US-2801** · As a SchoolOS operator, I want to record an incident with its CERT-In and school-notice clocks so that we meet 6 hours and 24 hours. [FR-DPDP-030, FR-DPDP-031]
- AC1: The incident holds categories and counts only (a summary with names, numbers or e-mail addresses is refused); two operators confirm the affected schools before any school is notified.
- AC2: Once an incident is closed its details cannot be edited; reopening it needs a second operator to confirm and is recorded in the platform audit (lead decision D48, 2026-11-01; ADR-0054; built in R3-2F).
- AC3: An incident cannot be closed while CERT-In is required and not reported, or while a confirmed affected school has not been told; the console says which (lead decision D49, 2026-11-01; built in R3-2G).
- AC4: When an incident is reopened, each affected school's breach register shows it on the next pull and a closed school breach opens again for review; operators are alerted by the alarm e-mail list 2 hours before and after the CERT-In and school-notice deadlines (D49; built in R3-2G; an in-console alert is still open).

**US-2802** · As the principal, I want SchoolOS's notice to appear in our breach register at once, marked urgent. [FR-DPDP-032]
- AC1: Within a minute of confirmation the owner and principal get an urgent in-app notification and the register shows the notice with its facts.

**US-2803** · As the principal, I want to record our own breaches (a lost register, a mis-sent message) with the Board and family duties and their clocks. [FR-DPDP-033..035, PRV-008]
- AC1: Each open breach shows the next duty and the time left: Board notice, detailed Board report at 72 hours, families notified; each records when and how it was done. Reminders reach the owner and principal at 24 and 60 hours while the report is not recorded.

**US-2804** · As the principal, I want draft notices for families and an outline for the Board filled from the record, so that I can act quickly. [FR-DPDP-036, FR-DPDP-037]
- AC1: Drafts come from the breach runbook templates; a family notice can become a parent-notice draft that is approved and sent like any notice; SchoolOS never sends one by itself.

*As built (R3-1B, 2026-10-21):* US-2801..US-2804 work: operators record incidents (categories and counts only) and two operators confirm the affected schools; the school's register receives the notice within a minute with an urgent notification to the owner and principal; schools record their own breaches with the three duties, their clocks and reminders at 24 and 60 hours; the family notice and Board outline are drafted from the record, and the family notice can become a parent-notice draft that is approved and sent like any notice. US-2801 AC2 built in R3-2F (2026-11-01; ADR-0054, migration `0068_incident_reopen`): a closed incident is read-only (409 `incident_closed`) and shows "Reopen"; one operator asks with a reason, a different operator confirms, and the requester or another operator may withdraw the request; each step is in the platform audit.

#### C29 · CBSE Appendix IX public disclosure (R3.2; ADR-0051)

**As built (R3-1C, `wip/r3-disclosure`, migration `0065_disclosure`, 2026-10-21).** US-2901..US-2904 are built: `app/disclosure/` (format file `verified: false`), the staff screen `/settings/disclosure` (CBSE schools only) and the public page `{SOS_PUBLIC_BASE_URL}/d/{key}`; the HTML file and A4 PDF come from the `pdf` worker. Acceptance tests: `apps/api/tests/disclosure/`, `tests/public/test_surface_security.py`, web `features/disclosure/`, `server/public/disclosure.test.ts`.

**US-2901** · As the principal of a CBSE school, I want the Appendix IX disclosure filled from what SchoolOS already holds so that I only type what is missing. [FR-DISC-001..004]
- AC1: Given our boards include CBSE, the disclosure screen lists Appendix IX in CBSE's order; school details, sections, teacher-section ratio, staff counts by role and the fee structure (when fees are on) are filled from SchoolOS and marked "From SchoolOS"; the rest are fields to type, documents to choose, or a link.
- AC2: The format says it is built from public sources and not yet confirmed with a CBSE school (D3).

**US-2902** · As the principal, I want to publish the disclosure only when I decide, and to know exactly what is public. [FR-DISC-005..007]
- AC1: Publishing (step-up) freezes the page as it is; later changes to records do not change it until I publish again. I can withdraw it with a reason.
- AC2: Before publishing I confirm that the chosen documents contain no student's personal data; the page never shows a child's name or any count below 10 ("fewer than 10").

**US-2903** · As a parent or a CBSE inspector, I want to open the school's disclosure from a link on the school website. [FR-DISC-008..010]
- AC1: The link opens a read-only page on the public origin with the published content and the documents, "Published by <school> on <date>"; a withdrawn or unknown link shows the same "not found" page as other public links.

**US-2904** · As office admin, I want the disclosure as a file for our own website. [FR-DISC-011]
- AC1: I download the published version as one HTML file (no scripts) and as an A4 PDF.

#### C30 · RTE 25% register (designed; not scheduled while D10 stands; ADR-0052)

**US-3001** · As office admin, I want to record each child admitted under RTE Section 12(1)(c) with the lottery or allotment reference and the documents seen. [FR-RTE-001..004]
- AC1: Only when the school says RTE applies; category from the state file (AP: unverified, D3); documents are links to uploaded documents with who verified them; no Aadhaar number or income figure stored.

**US-3002** · As the principal, I want RTE status visible only to the people who need it. [FR-RTE-005, FR-RTE-006]
- AC1: Class teachers and teachers never see it; it is not printed on certificates or registers, not in messages, parent pages or Ask answers.

**US-3003** · As the accountant, I want to prepare each period's reimbursement claim from the register and track what the state paid. [FR-RTE-007..010]
- AC1: A claim lists RTE children enrolled in the period with the amounts the state file defines; marking it submitted freezes it; received amounts are recorded per claim and per child.

**US-3004** · As office admin, I want an RTE admission to propose the fee concession for a person to approve. [FR-RTE-011]
- AC1: "Request RTE concession" creates a pending concession of type `rte`; approval follows the normal maker-checker; nothing is approved automatically.

#### C31 · Portal calendar and readiness reminders (R3.3; ADR-0053)

**US-3101** · As exam coordinator, I want the year's portal windows (UDISE+ freeze, SSC nominal roll, CBSE registration and LOC, CISCE, APAAR drives) listed for our school. [FR-RDY-001..003]
- AC1: Events apply by board and classes; each shows "Expected around …" (shipped, unverified) or "Confirmed" (by a person, with where the date came from).

**US-3102** · As the principal, I want to confirm a date and choose who owns the work. [FR-RDY-004, FR-RDY-005]
- AC1: Given `readiness.calendar.manage`, I confirm opening and closing dates with a source (a circular document, a portal screen, a phone call) and an owner; I can add the school's own events.

**US-3103** · As the owner of a portal task, I want reminders 30, 14, 7 and 1 days before the window closes, with how many students are not ready. [FR-RDY-006..008]
- AC1: One task per event with the closing date as due date, and in-app notifications at each lead day with counts only ("UDISE+ freeze in 14 days: 142 of 160 ready"); no message to parents.

**US-3104** · As staff, I want the next window shown on the readiness screens. [FR-RDY-009, FR-RDY-010]
- AC1: Each readiness profile shows its next window and state (expected, confirmed, open now, closed); a confirmed circular deadline can be linked to an event.

*As built (R3-1D, branch `wip/r3-portal-calendar`, migration `0064_portal_calendar`, 2026-10-21):* US-3101..US-3104 are built: `GET /dq/calendar`, confirm/add/remove with `readiness.calendar.manage`, the 07:30 IST reminder job (staff tasks and counts-only notifications, never parents; suspended schools get none, D31), `next_window` on readiness responses, web `/findings/calendar` and the readiness "Next window" line. A circular task is linked from the task list ("Link to a portal window"; `POST /tasks/{task_id}/portal-event`). Every shipped date stays `verified: false` (D3).

#### C32 · Student wellbeing guidelines and referral register (wave F6; ADR-0062; lead decision D89, PO to confirm)

Source: the Supreme Court's interim guidelines in *Sukdeb Saha v. State of Andhra Pradesh*, 2025 INSC 893 (25 July 2025). Secondary summaries only; the judgment text is not checked (`verified: false`). Not legal advice.

**US-3201** · As the principal, I want one checklist of what the guidelines ask of my school, with the evidence SchoolOS holds for each duty, so I can see the gaps before an inspection. [FR-WEL-001..004, FR-WEL-022, FR-WEL-023]
- AC1: Each duty shows met, due soon or not met with dates and counts only. The hostel duties appear only for a residential school.
- AC2: The home card and the DEO/MEO, APSERMC and CBSE inspection packs show the checklist; the pack's PDF includes it.

**US-3202** · As office admin, I want to record the counsellor or referral services and the helplines, and print a helpline notice. [FR-WEL-007..010, FR-WEL-019]
- AC1: Each service has its public phone number (never a private mobile) and the day it was checked. Tele-MANAS (14416) is offered as a one-click suggestion.
- AC2: A school with 100 or more students needs its own counsellor; a smaller school can rely on referral links.

**US-3203** · As the principal, I want to adopt a mental health policy from a template, review it every year and have staff acknowledge it. [FR-WEL-005, FR-WEL-006]
- AC1: The template prints with the school's services. The adopted policy lives in the policy library (FC-10).

**US-3204** · As office admin, I want to log staff training (who attended) and parent sessions (how many came), and be reminded when the next training is due. [FR-WEL-011..015]
- AC1: Attendees are signed-in staff members only; parents are a head count, never names.
- AC2: Training counts as met with 2 sessions in 12 months and the latest within 6 months. A reminder goes out before the next is due.

**US-3205** · As the principal, I want to confirm, with a date, the duties SchoolOS cannot see, and print the checklist for an inspector. [FR-WEL-016..018, FR-WEL-020, FR-WEL-021]
- AC1: A confirmation counts for a year and cannot be changed afterwards. The print has no staff or student names.

**US-3206** · As the principal or the designated counsellor, I want a confidential register of the students we referred for support and when to follow up. [FR-WEL-031..040]
- AC1: The register is off until the principal switches it on (after the privacy review), and only the principal and the counsellor they designate can open it.
- AC2: It records the date, the service, who referred, the follow-up date, the status and at most a 200-character note. It has no diagnosis field.
- AC3: Every view is audited. The register is never in Ask, prints, messages, parent pages, insights or any export except the school's full export.
- AC4: A referral is deleted one year after the student leaves, unless the student is under a legal hold.

#### C33 · Admissions desk: the enquiry register (ADR-0061; wave F6)

Selling point rank 5 (docs/research/2026-11-selling). Lead decisions D89 (PO to confirm). Personas: Lakshmi (office admin), office staff at the front desk, the principal, the owner (counts only).

**US-3301** · As office staff, I want to record a family's enquiry in under a minute while they are at the counter or on the phone, and be told if the same child or a current parent is already known, so that no enquiry is lost and no parent is typed twice. [FR-ENQ-002..FR-ENQ-005, FR-ENQ-012..FR-ENQ-015]
- AC1: Given `admissions.manage` and the school's switch on, I type the child's first name, class, parent's name, phone and source with the keyboard only and press Enter; the enquiry is saved and the form is ready for the next one.
- AC2: When another enquiry has the same phone or a similar first name for the same class and year, or a current parent has the phone, I see it at once; nothing is merged, I decide.

**US-3302** · As office staff, I want my follow-ups for today and a reminder, so that I call every family on time and log what they said. [FR-ENQ-016..FR-ENQ-019]
- AC1: "Follow-ups due" lists today's and overdue enquiries; a daily in-app reminder gives counts only.
- AC2: Logging a call records the outcome and the next date; a reached new enquiry becomes "contacted".

**US-3303** · As office staff, I want to move an enquiry through visit, application, interaction, offer and fee, or close it with a reason, and confirm the visit on WhatsApp only when the family agreed. [FR-ENQ-006..FR-ENQ-010, FR-ENQ-020..FR-ENQ-023]
- AC1: A visit or interaction needs a date and time; closing needs a reason; the timeline shows every step.
- AC2: The confirmation is the one utility template, to the family's own number, once per appointment; there are no promotional messages.

**US-3304** · As the principal or office admin, I want to admit an enquiry so that the student, the parent link and the admission fee receipt are created from what we wrote in the admission register. [FR-ENQ-024..FR-ENQ-030]
- AC1: The admission number is proposed from the register's series and I can change it; the values are recorded from the admission register, unverified, and nothing existing is changed.
- AC2: A confirmed sibling's parent is linked instead of creating a second parent; with fees on, the admission fee receipt is issued in the same step.

**US-3305** · As the owner or principal, I want counts of enquiries by source, stage, class and week and how many became admissions, so that I know what brings children to the school, without lists of families leaving the school. [FR-ENQ-031..FR-ENQ-035]
- AC1: The owner sees counts only; the overdue names appear only for those who work the register; there is no download.

*As built (wave F6, 2026-11-15):* US-3301..US-3305 are built (module `app/admissions`, migration `0117_admissions_enquiries`, web `/admissions`). The desk is off by default; the privacy review of ADR-0061 is the release gate.

#### C34 · Recurring CBSE returns in the safety checks log (wave F7; FC-09 follow-up)

Ride-along of docs/research/2026-11-selling (end of the plan section). Circulars read from cbseacademic.nic.in on 2026-11-15, still `verified: false` (our reading, PO to confirm). Personas: Lakshmi (office admin), the principal.

**US-3401** · As office admin, I want the recurring returns CBSE asks for (menstrual hygiene facilities and the month-wise compliance report, the menstrual health awareness session, sugar and oil boards, the SHVR self-assessment, the Nasha Mukt Vidyalaya review) and the safety audits and reviews (police safety audit, safety committee walk, anti-bullying review) in the same checks log as the fire drills, with a reminder before each is due, so that no return is missed. [FR-COMP-075..FR-COMP-078]
- AC1: Each kind shows the circular it comes from (as we read it) and how often it is usually done; where the circular sets no frequency the note says it is a SchoolOS proposal. A CBSE-only kind does not appear for a state-board school; the menstrual hygiene kinds and the safety walk appear for every school.
- AC2: Logging an entry records the date, who led it, the result, a short note and an optional document (the filled form, the report or a photo of a notice board), with the same in-app reminders as the drills.
- AC3: These are school-level records only. No student names, no list of girls and no health or menstrual information about any student is ever asked for or stored; a session records a head count and minutes only.

*As built (wave F7, 2026-11-15):* US-3401 is built as configuration only (`app/compliance/checks.yaml`); no migration, no new permission, no new screen (the `/compliance/checks` screen lists the new kinds from the catalogue).

#### C35 · Holistic progress cards, Classes I-VIII (ADR-0066; wave F7; lead decision D90, PO to confirm)

NEP-ready cards from PARAKH-shaped formats for the foundational (I-II), preparatory (III-V) and middle (VI-VIII) stages. Children and parents fill in their sheets on paper; staff key them in. Behind a per-school switch, off until the privacy review.

**US-3501** · As the principal, I want to turn holistic progress cards on and choose each class's stage format, so that Classes I-VIII get NEP-shaped cards while I know the formats are SchoolOS's unverified reading of PARAKH. [FR-HPC-001..FR-HPC-006, FR-HPC-031]

**US-3502** · As a class teacher, I want to key in my section's descriptor levels one domain at a time with the number and arrow keys, saved as I go, so that a class of 40 takes minutes even on a slow connection. [FR-HPC-007..FR-HPC-015]

**US-3503** · As a class teacher, I want to copy the children's self and peer sheets and the parents' feedback sheets into the card without naming who said what about whom, so that the card is complete without a student or parent login. [FR-HPC-016, FR-HPC-009, FR-HPC-010]

**US-3504** · As the exam coordinator and the principal, I want to generate the section's cards with attendance, approve them and print A4 cards or PDFs, with no rank on them, so that families get a progress card the school stands behind. [FR-HPC-017..FR-HPC-030]

**US-3505** · As the school's privacy contact, I want the cards in the access report, the full export and offboarding, and never in insights or Ask, so that children's self and peer views are used only for their card. [FR-HPC-032..FR-HPC-040]

*As built (wave F7, 2026-11-15):* US-3501..US-3505 are built (module `app/hpc`, migration `0119_hpc_cards`, web `/hpc` and `/hpc/setup`). Off by default; the privacy review of ADR-0066 is the release gate.

#### C36 · Staff register and staff safety register (ADR-0067; wave F8; lead defaults, PO to confirm)

Everyone who works at the school, including drivers, attendants, ayahs, cooks and security who never sign in: the fields the UDISE+ teacher module asks for, police verification and psychometric evaluation status, and staff trainings. Not payroll or HR. Behind a per-school switch, off until the privacy review.

**US-3601** · As the office admin, I want to keep one register of everyone who works at the school, with or without a SchoolOS login, so that drivers and ayahs exist in our records and teacher counts are complete. [FR-STF-001..FR-STF-009, FR-STF-012]

**US-3602** · As the office admin, I want each teacher's UDISE+ teacher-module fields in one place with a "fields missing" mark, so that the yearly portal entry is copying, not hunting. [FR-STF-010, FR-STF-011]

**US-3603** · As the principal, I want to record each person's police verification and psychometric evaluation (status and dates only) and be reminded before they lapse, so that I can show that everyone working with children was verified. [FR-STF-013..FR-STF-020]

**US-3604** · As the office admin, I want to log child protection, POCSO, first aid, fire safety, policy briefings and wellbeing trainings with ticks for who attended, so that inspectors and the wellbeing checklist see that staff without a login were trained too. [FR-STF-021..FR-STF-026, FR-STF-032, FR-STF-033]

**US-3605** · As the school's privacy contact, I want the register in the access report, the full export and offboarding, verification records deleted three years after a person leaves, and only counts leaving the module, so that staff data is used for what it was collected for. [FR-STF-027..FR-STF-031, FR-STF-034..FR-STF-040]

*As built (wave F8, 2026-11-15):* US-3601..US-3605 are built (module `app/staff`, migration `0124_staff_register`, web `/staff-register`, `/staff-register/safety`, `/staff-register/trainings`). Off by default; the privacy review of ADR-0067 is the release gate.

#### C37 · Committees register (FC-05; ADR-0068; wave F8, PO to confirm)

Personas: the principal, Lakshmi (office admin), the correspondent (owner), an inspector looking at the papers. Source: docs/research/2026-11-features/compliance-safety.md FC-05. Every committee kind is `verified: false` with its own source.

**US-3701** · As principal, I want one list of the committees the school must have (safety, child protection, POSH Internal Committee, School Managing or Management Committee, PTA, anti-bullying, grievance) with chips for "composition complete", "meeting due" and "term ending", and the kinds we have not set up yet, so that I know what an inspector will find missing. [FR-CMT-001..FR-CMT-006, FR-CMT-017]
- AC1: Each kind shows its source and "unverified"; CBSE-only kinds do not appear for a state-board school.
- AC2: A kind that applies with no committee is listed as "not set up".

**US-3702** · As office admin, I want to set up a committee with its term and add its members (staff from our members list; parents and external members by name and role, a phone only if needed), so that the register matches the constitution order. [FR-CMT-007..FR-CMT-014]
- AC1: Only adults; staff need no typed name or phone; a phone is stored encrypted, shown only to those who manage committees and erased when the member leaves.
- AC2: "Is a woman" is asked only on committees with a women rule (POSH, RTE SMC, child protection).
- AC3: A member who leaves stays on the record as a past member with the date they left.

**US-3703** · As principal, I want the composition checked against the hints (for example "POSH IC needs an external member", "the presiding officer must be a woman", "at least half the members women", "three quarters parents"), so that I can fix it before an inspection. [FR-CMT-015..FR-CMT-016]
- AC1: Gaps are shown, never enforced.

**US-3704** · As office admin, I want to record each meeting (date, who attended, minutes typed or as a signed document, action points with an owner and a date) and print the composition and a meeting's minutes on A4, so that I can show them to an inspector. [FR-CMT-019..FR-CMT-023, FR-CMT-030]
- AC1: The form warns never to type a student's name; a full Aadhaar number typed by mistake is masked before it is stored and the screen says so.
- AC2: POSH, child protection, anti-bullying and grievance committees take the minutes only as a document (its own access list applies).

**US-3705** · As office admin, I want a reminder before a committee's term ends and when its next meeting is due, so that no committee lapses. [FR-CMT-018]

**US-3706** · As principal, I want the SMC and PTA items of the Appendix IX disclosure and the inspection packs to show the committee behind them, so that the disclosure and the pack use the same register. [FR-CMT-024..FR-CMT-025]

*As built (wave F8, 2026-11-15):* US-3701..US-3706 are built (`app/compliance/committees*.py`, migration `0123_committees`, web `/compliance/committees`). No switch (like the rest of compliance); the privacy review of ADR-0068 is the release gate.

#### C39 · Sponsor and scheme payers: management scholarships, trusts, CSR and alumni (FM-11; wave F8; lead defaults, PO to confirm)

Some fees are paid not by the family but by a sponsor: a management scholarship paid from another account, a church or trust scholarship, a company's CSR, an alumni fund. SchoolOS records **who pays each fee line**; the money still reaches the school's own counter or bank (the school is always the merchant, ADR-0042) and every rupee is receipted from the one gap-free series.

**US-3901** · As the accountant, I want a list of the school's sponsors (name, type, an optional contact and PAN/GSTIN for their receipts), so that sponsor money is never booked as an anonymous receipt or hidden as a concession. [FR-FEE-200..FR-FEE-202]

**US-3902** · As the office admin, I want to ask for a sponsorship of a student's fees for the year (heads, dates, a fixed amount or a percentage with a cap), and as the principal or accountant approve it as a second person, so that sponsorships follow the same maker-checker as concessions. [FR-FEE-203..FR-FEE-205, FR-FEE-209]

**US-3903** · As the accountant, I want the sponsored share to leave the family's dues (no reminders, payment links or late fees for it) and show apart on the fee account and the dues list, so that the family is asked only for its own part. [FR-FEE-206, FR-FEE-207, FR-FEE-219, FR-FEE-222]

**US-3904** · As the cashier, I want to record one payment from a sponsor (bank transfer, cheque, UPI or cash) covering several students, so that each student gets a receipt in the sponsor's name from the normal receipt series. [FR-FEE-210..FR-FEE-214]

**US-3905** · As the accountant, I want a sponsor statement on A4 (students by name and class only, expected, received, outstanding, payments) and a utilisation report per sponsor, so that I can send the sponsor what it needs and see what it still owes. [FR-FEE-215..FR-FEE-218, FR-FEE-220]

**US-3906** · As the principal, I want to end a sponsorship when a sponsor stops, so that what the sponsor did not pay goes back to the family openly and every receipt already issued stays. [FR-FEE-208, FR-FEE-221, FR-FEE-223..FR-FEE-225]

*As built (wave F8, 2026-11-15):* US-3901..US-3906 are built (`app/fees/sponsors.py`, migration `0125_fee_sponsors`, web `/fees/sponsors`, `/fees/sponsors/[sponsorId]`, `/fees/sponsorships`, `/fees/sponsor-payments/new`). Lead defaults (PO to confirm): no new permission; one receipt per student account (not one receipt across students); statement as an A4 print page.

#### C38 · School groups: trusts and societies running several schools (ADR-0069; wave F8; FA-09; PO to confirm the discount rule)

A trust, society or company that runs several schools pays for them together: SchoolOS's billing admin records the group, attaches its schools, adds the group's billing account and sends one GST invoice a month with a block of lines per school and a group discount. Operator console only; school staff never see another school (FR-PLT-035..051).

**US-3801** · As SchoolOS's billing admin, I want to record a trust or society with its legal name, GSTIN and PAN and attach the schools it runs (each school in one group only), so that the console knows which schools pay together. *(FR-PLT-035..039, FR-PLT-041)*

**US-3802** · As SchoolOS's billing admin, I want to give the group its own billing account (legal name, GSTIN, billing address), so that its invoice is made out to the trust and not to each school. *(FR-PLT-040)*

**US-3803** · As SchoolOS's billing admin, I want to preview and then make one draft invoice for the month from the schools' drafts, with a block of lines per school, the group discount and GST on the whole, so that the trust's accountant pays one invoice and can see what each school costs. *(FR-PLT-045..047)*

**US-3804** · As SchoolOS's billing admin, I want to issue, collect, send a payment link for and void the group invoice like any other invoice, with the schools' own drafts kept out of the way until then and freed again on a void, so that nothing is billed twice or lost. *(FR-PLT-044, FR-PLT-046, FR-PLT-048..050)*

**US-3805** · As a school's owner, I want my school's billing page to show only my school, never the group invoice that names the other schools. *(FR-PLT-043)*

*As built (wave F8, 2026-11-15):* US-3801..US-3805 are built (control plane `app/platform/groups.py`, migration `0126_school_groups`, operator screens `/platform/groups` and `/platform/groups/{id}`). The group discount is a lead default (`billing.yaml` `groups.discount`, `verified: false`). The group overview for the trust's own people, group circulars and a group dedicated host are not built (FA-09 parts 2-4).

#### C40 · WhatsApp for dedicated-tier schools through a signed relay (ADR-0070; FP-12; wave F8)

A dedicated school gets the same WhatsApp parent messages as a shared one. Meta's events reach its host through a relay on the shared deployment that keeps them only sealed to the host's key; the host sends straight to Meta. Off by default; the privacy and security reviews are the release gates.

**US-4001** · As the owner of a dedicated-tier school, I want WhatsApp parent messages (notices, absence alerts, fee messages, opt-ins and STOP) on my own host, so that the premium tier has every feature of the shared one. [FR-MSG-089, FR-MSG-091, FR-MSG-099, FR-MSG-101, FR-MSG-102]

**US-4002** · As a SchoolOS operator, I want to switch the relay on for one dedicated deployment with its school's WhatsApp Business Account id, see whether its host is pulling and how many events wait, and switch it off, so that I can run the relay school by school. [FR-MSG-094, FR-MSG-095, FR-MSG-105]

**US-4003** · As the school's privacy contact, I want parents' numbers and messages that pass through SchoolOS's shared deployment to be unreadable there, kept for at most 72 hours and deleted once my host has them, so that the control plane never holds my families' data. [FR-MSG-092, FR-MSG-093, FR-MSG-096..FR-MSG-098, FR-MSG-100, FR-MSG-103, FR-MSG-104]

*As built (wave F8, 2026-11-15):* US-4001..US-4003 are built in the API (`app/platform/whatsapp_relay*.py`, `app/messaging/relay_sync.py`, `app/core/sealed.py`, migration `0127_whatsapp_relay`); there is no operator screen yet (the routes exist). Off by default. *Wave F9 (C44):* the operator screen `/platform/whatsapp-relay` is built.

#### C41 · CBSE Classes XI and XII: streams, subject choices and the XI/XII pre-checks (ADR-0071; wave F9; lead defaults, PO to confirm)

A CBSE school sets up its Class XI-XII streams with the CBSE subject codes, records each student's stream and subjects in the order the board's form takes them, and checks them against the CBSE scheme of studies before the Class XI registration and the Class XII list of candidates. Nothing changes for schools whose Class XI and XII do not follow CBSE.

**US-4101** · As the principal of a CBSE school, I want to set up our Class XI and XII streams (Science, Commerce, Humanities as we offer them) with the CBSE subjects each offers and the ones every student of the stream takes, starting from a suggestion if I like, so that the office records choices within what we teach. [FR-SNR-011..FR-SNR-017]

**US-4102** · As an office clerk, I want to type each Class XI student's stream and subject codes in order, section by section, from the keyboard, and see at once what breaks a CBSE rule or the stream, so that the registration goes in right the first time. [FR-SNR-018..FR-SNR-023]

**US-4103** · As the exam coordinator, I want a Class XI registration and a Class XII list-of-candidates pre-check showing every student's main and additional subjects, the CBSE mark split and what to fix, and the same issues as data-quality findings, so that I can clear them before the Pariksha Sangam window. [FR-SNR-021, FR-SNR-022, FR-SNR-031..FR-SNR-035]

**US-4104** · As the exam coordinator, I want the Class XII practical and internal marks pre-check to use each student's own subjects, so that it neither misses an elective nor asks for one the student does not take. [FR-SNR-036..FR-SNR-038]

*As built (wave F9, 2026-11-16):* US-4101..US-4104 are built (`app/students/senior*.py`, `senior_secondary.yaml`, migration `0128_senior_secondary`; screens `/students/senior-streams`, `/students/senior-subjects`, `/students/senior-precheck`). The CBSE list is `verified: false`.

#### C42 · Board attendance eligibility (CBSE 75%) and the condonation register (FT-07; wave F9; lead defaults, PO to confirm)

CBSE refuses board-exam entry below 75% attendance unless the board condones the shortage for listed reasons with documents, sent by the school by a fixed date. A school that finds shortages in January is too late. SchoolOS shows who is below or close to the line early, prints the sheet and keeps the school's condonation register. Information only: it never blocks an admit card or an exam (D16). The rule and dates are unverified (D3).

**US-4201** · As an exam coordinator of a CBSE school, I want each Class X and XII section's students with their attendance % against 75%, the best % still possible by the cut-off and the days still needed, so that I can warn families while it can still be recovered. [FR-ATT-036..FR-ATT-042]

**US-4202** · As a principal, I want to set the counting window (the board's cut-off) and add Classes IX and XI to the same rule if we choose, so that the list matches the circular we received. [FR-ATT-037, FR-ATT-038]

**US-4203** · As a class teacher of Class X, I want the below-threshold list of my section as an A4 sheet, so that I can discuss it with parents and keep it with the register. [FR-ATT-042, FR-ATT-043]

**US-4204** · As an exam coordinator, I want a register of condonation requests (reason category, supporting document, the principal's recommendation, sent, accepted or rejected by the board), so that we can show what we sent and when. [FR-ATT-045..FR-ATT-055]

**US-4205** · As a principal, I want reminders before the board's shortage deadline in the portal calendar, so that the cases go in on time. [FR-ATT-056]

*As built (wave F9, 2026-11-16):* US-4201..US-4205 are built (`app/academics/eligibility*.py`, migration `0128_attendance_eligibility`, web `/[locale]/attendance-eligibility` and `/[locale]/attendance-eligibility/condonations`). Parent warning letters (FT-07's printable letter per student) are built in wave F10 (C47).

#### C43 · Sibling concessions suggested by the school's rule (wave F9; lead defaults D92-C, PO to confirm)

Schools often give the second and later child of a family a percentage or a fixed amount off tuition. SchoolOS keeps the school's own rule and suggests who qualifies; every suggestion is an ordinary concession request that another person approves (ADR-0042). Nothing is applied or ended by itself.

**US-4301** · As the accountant, I want to set the school's sibling rule (which heads, from which child, percent or amount, a cap, and the order by date of birth or admission date), starting from an example, so that the office applies the same rule to every family. [FR-FEE-226, FR-FEE-227, FR-FEE-239]

**US-4302** · As the office admin, I want a list of the children who qualify ("23 students qualify under your rule") with the concession each would get, so that I can ask for them in one go instead of one family at a time. [FR-FEE-228..FR-FEE-232, FR-FEE-234, FR-FEE-235]

**US-4303** · As the principal, I want each sibling concession to reach my fee approvals inbox like any concession, so that I approve each one myself with step-up. [FR-FEE-233]

**US-4304** · As the accountant, I want to see the rule concessions to end when a sibling leaves, and ask for them to end for the coming instalments, so that the school stops giving a concession the family no longer qualifies for, openly and with a second person's approval. [FR-FEE-236, FR-FEE-237]

**US-4305** · As the owner, I want to see what sibling concessions cost the school this year, by child position, so that I can decide whether the rule is affordable. [FR-FEE-238]

*As built (wave F9, 2026-11-16):* US-4301..US-4305 are built (`app/fees/siblings.py`, migration `0131_sibling_concessions`, web `/fees/siblings`). Lead defaults (PO to confirm): the concession comes off the family's share before a sponsor's percentage; only live students count; a missing date stops the family's suggestions; ending covers instalments not yet due.

#### C44 · Parent pages and WhatsApp follow-ups on dedicated hosts (ADR-0072; wave F9)

A dedicated school's parents open the same notice, receipt, dues, opt-in, closure, Autopay and report card pages as on the shared tier, served by the school's own host on a parent host name of its own; the school's WhatsApp templates with a "Read notice" button work there. Operators run the relay from a screen and are alarmed when a host stops collecting.

**US-4401** · As the owner of a dedicated-tier school, I want parents to open notices, receipts, dues and report cards from WhatsApp on my own server, so that the premium tier has the parent pages of the shared one and none of my data passes through SchoolOS's shared servers. [FR-DED-001..FR-DED-012]

**US-4402** · As the office admin of a dedicated school that connected WhatsApp before its parent pages were set up, I want the messages with a button to become usable by themselves once the parent address exists, and never to send a parent to an old address, so that nobody has to re-connect WhatsApp. [FR-DED-018..FR-DED-022]

**US-4403** · As a SchoolOS operator, I want one screen listing every dedicated school with its WhatsApp relay state, account, host key and last collection, where I can switch the relay on or off with a fresh sign-in, so that I can run the relay school by school. [FR-DED-023..FR-DED-027]

**US-4404** · As SchoolOS on-call, I want an alarm when a school's server stops collecting its WhatsApp events, when events expire unread, or when relay requests are refused, and the shared tier's webhooks routed to the API behind their limits, so that parents' replies are not lost silently. [FR-DED-013..FR-DED-017, FR-DED-028..FR-DED-030]

*As built (wave F9, 2026-11-16):* US-4401..US-4404 are built (deploy files, API guards, migration `0130_dedicated_public`, `GET /api/v1/platform/whatsapp-relay`, the operator screen `/platform/whatsapp-relay`, Terraform in `alb_waf`, `dedicated_host`, `observability`, `shared_platform`). Parent pages stay off on a host until its `parent_host` is set; the security review is the release gate.

#### C45 · Follow-ups of waves F7 and F8 (wave F9)

Four small items the earlier waves left open. Lead defaults, PO to confirm.

**US-4501** · As a CBSE school's principal, I want the disclosure's teacher counts to come from the staff register when we keep it, so that teachers who never sign in to SchoolOS are counted too. [FR-DISC-020..FR-DISC-023]

**US-4502** · As the office admin, I want to tell the families we already invited to a parent-teacher meeting that it is cancelled, with one WhatsApp message each after I see who gets it, so that no parent comes to school for a meeting that will not happen. [FR-PTM-031..FR-PTM-038]

**US-4503** · As the school's accountant, I want receipts that a sponsor paid to name the sponsor as the party in the Tally voucher file, so that the trust's or company's ledger in Tally shows what it paid and the family's ledger is not credited for money it did not pay. [FR-TALLY-031..FR-TALLY-035]

**US-4504** · As the school's privacy contact, I want to log an access request for a driver, ayah or cook who is in the staff register but never signs in, and give them their own access report, so that every staff member can use their DPDP right of access, not only those with a login. [FR-STF-041..FR-STF-046]

*As built (wave F9, 2026-11-16):* US-4501..US-4504 are built (migration `0132_followups`), API and web.

#### C46 · Fee follow-up log: calls, promises to pay and reminder pauses (FM-09; ADR-0073; wave F10; lead defaults D93-A, PO to confirm)

Collecting dues is mostly phone calls and visits that are recorded nowhere, while reminders keep going to a family that has agreed a date or is in hardship. SchoolOS keeps a private follow-up log per fee account, as codes and a short note, and fee reminders skip an account the office paused. The log is only for collecting the school's own fees: no public lists, no naming children in class, never withholding a TC, an exam or results (D16).

**US-4601** · As the accountant, I want to log what I did about a family's dues (call made, no answer, spoke to the guardian, visited the office) with an outcome and a short note, so that the next person knows where things stand without a paper register. [FR-FEE-246, FR-FEE-247, FR-FEE-249, FR-FEE-250, FR-FEE-263, FR-FEE-264]

**US-4602** · As the principal, I want to pause fee reminders for an account until a date with a reason (a promise agreed, hardship, a dispute), so that the school does not keep messaging a family it has an understanding with. [FR-FEE-251, FR-FEE-252, FR-FEE-253]

**US-4603** · As the accountant, I want a list of promises to pay that are due and that were broken, so that I call the right families first. [FR-FEE-254, FR-FEE-255, FR-FEE-256, FR-FEE-265]

**US-4604** · As the owner, I want to see how many accounts are paused and how many promises are due or broken, as counts in the dues list and the weekly brief, so that I know how follow-up is going without reading notes about families. [FR-FEE-257, FR-FEE-258]

**US-4605** · As the accountant, I want to correct a wrong entry by adding a new one, so that the log stays an honest history. [FR-FEE-248, FR-FEE-259..FR-FEE-262]

*As built (wave F10, 2026-11-16):* US-4601..US-4605 are built (`app/fees/followups.py`, migration `0136_fee_followups`, web panel on the fee account and the dues list, `/fees/promises`). Lead defaults (PO to confirm): pauses are per account (a message about a student's total skips the student when any account is paused); principal and accountant record (new permission `fee.followup.record`), `finance.read` reads codes only; notes up to 200 characters; pauses up to 60 days, promises up to 120 days ahead; entries deleted 3 years after their date once the account's year ended.

#### C47 · Attendance-shortage parent letters (FT-07; wave F10; lead defaults, PO to confirm)

CBSE asks schools to tell parents in writing when a board-class student's attendance is short and to keep a record of it. From the eligibility list (C42) the school issues a plain, factual A4 letter per student (the attendance %, the board's rule as the school understands it and an invitation to meet the class teacher; never a threat), keeps an append-only register of every letter with how it was delivered, and may send a short WhatsApp message to parents who agreed to attendance messages. Nothing is sent automatically: a person issues every letter.

**US-4701** · As an exam coordinator, I want to choose students on the eligibility list and issue a letter to each (close to the threshold, below it, or a final letter before the cut-off), so that every family hears about it in writing while it can still be recovered. [FR-ATT-061, FR-ATT-062]

**US-4702** · As a principal, I want a register of every attendance letter (student, %, days and the date they are counted to, the kind, how it was delivered, who issued it and when) that nobody can change afterwards, so that we can show the board and an inspector that parents were told. [FR-ATT-063, FR-ATT-067, FR-ATT-068]

**US-4703** · As an office clerk, I want one letter or a whole section's batch as A4 pages with the school letterhead, so that I can print, sign and hand or post them. [FR-ATT-064..FR-ATT-066]

**US-4704** · As a principal, I want to send the letter's message on WhatsApp to the parents who agreed to attendance messages, with a preview of who gets it and the text, so that families who rarely open a school bag still hear about it. [FR-ATT-071..FR-ATT-075]

**US-4705** · As a class teacher of Class X, I want to see and print the letters of my own section, so that I am ready when the parent comes to meet me. [FR-ATT-067, FR-ATT-080]

*As built (wave F10, 2026-11-16):* US-4701..US-4705 are built (`app/academics/attendance_letters*.py` + `attendance_letters.yaml`, `app/messaging/sends/attendance_letters*.py`, migration `0133_attendance_letters`, web `/[locale]/attendance-eligibility` (choose students, "Issue letters") and `/[locale]/attendance-eligibility/letters`). Lead defaults (PO to confirm): issuing needs `attendance_eligibility.manage` (principal, exam coordinator; the office prints but does not issue); the WhatsApp message goes only for letters recorded as delivered by WhatsApp, to attendance opt-ins, once per student, guardian and as-of date; the letter wording in `attendance_letters.yaml`.

#### C48 · Follow-ups of wave F9 (wave F10)

Four small items wave F9 left open. Lead defaults, PO to confirm.

**US-4801** · As the school's accountant, I want the "Compare with Tally" check to compare each sponsor's ledger and to leave what sponsors paid out of the families' balances, so that sponsored students do not show differences that are not there. [FR-TALLY-036..FR-TALLY-042]

**US-4802** · As a CBSE school's principal, I want the disclosure's staff strength by category to come from the staff register when we count teachers from it, so that drivers, ayahs and office staff who never sign in are counted too. [FR-DISC-024..FR-DISC-028]

**US-4803** · As the school's privacy contact, I want a staff register person's access report to include the school policies they acknowledged and the wellbeing training they attended through their login, so that their report is as complete as a member's. [FR-STF-047..FR-STF-053]

**US-4804** · As the office admin, I want to be told when an admission or a fee plan makes a family qualify for a sibling concession, so that I ask for it in time instead of finding it at the year's end; nothing is asked or applied by itself. [FR-FEE-266..FR-FEE-274]

*As built (wave F10, 2026-11-16):* US-4801..US-4804 are built (migration `0135_f9_followups` for US-4804), API and web.

#### C49 · In-school go-live checklist (FA-11 school side; wave F10; lead defaults D93-D, PO to confirm)

The people who set a school up (owner, principal, office admin) see one checklist of what is left before SchoolOS is in daily use: each step is counted live from the school's own records, shows done, to do or not needed (its module is off), the number behind it and the screen that fixes it. The home page shows the progress until every step is done. Counts only; nothing goes to SchoolOS's operators (the operator onboarding board waits for an ADR-0020 amendment).

**US-4901** · As the office admin setting up the school, I want one list of what is left (academic year and structure, students imported, admission register reconciled, staff invited with roles, class teachers, WhatsApp and parents' opt-ins, fees, certificate letterhead, DPDP readiness, the portal calendar, documents for Ask), each with the count behind it, so that I know what to do next without asking anyone. [FR-ONB-001, FR-ONB-004..FR-ONB-013]

**US-4902** · As the principal, I want each step to open the screen that fixes it, and a step for a module we switched off to say "Not needed", so that the list is about our school and not a generic one. [FR-ONB-002, FR-ONB-003, FR-ONB-015]

**US-4903** · As the principal, I want the home page to show how many go-live steps are done and the next one, until all are done, so that setting up does not stall after the first import. [FR-ONB-019]

**US-4904** · As the school's owner, I want the checklist to show only counts from our own records, never names, and never to be sent to SchoolOS, so that it is not a way of watching staff or children. [FR-ONB-016..FR-ONB-018, FR-ONB-020]

**US-4905** · As the office admin, when we keep the staff register, I want the checklist to show whether it is filled in (how many people work at the school and how many teach), so that the register is not forgotten before the UDISE+ and CBSE returns. [FR-ONB-031] *(F13; lead decision D99, PO to confirm.)*

*As built (wave F10, 2026-11-16):* US-4901..US-4904 are built (module `app/golive`, `GET /api/v1/go-live`, web `/go-live` and the home card). No migration: the checklist is stateless. Lead defaults (PO to confirm): read with `tenant.structure.manage`; thresholds in `app/golive/steps.yaml` (at least 2 active members, 50% opt-in share, calendar windows within 60 days, 3 documents for Ask); a school-chosen "not needed" with a coded reason is not built (owner question).

#### C50 · Internal exam schedule, seating plans, hall tickets and invigilation (ADR-0074; wave F10; lead defaults, PO to confirm)

The school's own exams (half-yearly, annual, unit tests) need a date sheet, rooms, a seating plan that keeps classmates apart, hall tickets and an invigilation duty chart. Offices draw these by hand every term. SchoolOS plans them from the exams and subject catalogue it already has. The class timetable stays out of scope (docs/01 §7.3). A hall ticket is never withheld for fees (owner decision D16): this feature never reads fees.

**US-5001** · As an exam coordinator, I want to give each class's subjects a date, a session (forenoon or afternoon) and a time, with a warning when a class has two papers in one session or a paper falls on a holiday, so that the date sheet is right before it goes to parents. [FR-EXM-002..FR-EXM-008]

**US-5002** · As the office admin, I want to keep our rooms with their benches (rows, benches per row, seats per bench), so that a seating plan knows how many students fit. [FR-EXM-009, FR-EXM-010]

**US-5003** · As an exam coordinator, I want SchoolOS to seat every student of a session in the rooms I choose, mixing classes so that neighbours are from different classes, and to swap two students by hand, so that the plan is fair and quick to make. [FR-EXM-011..FR-EXM-018]

**US-5004** · As a principal, I want a seating plan to lock once it is printed and to change only after an unlock with a reason that is kept, so that the plan on the door is the plan in the system. [FR-EXM-019, FR-EXM-020]

**US-5005** · As a class teacher, I want to print my section's hall tickets (name, class, roll and admission numbers, the papers with room and seat) on A4, one per student, so that each child carries one. [FR-EXM-025..FR-EXM-032]

**US-5006** · As an exam coordinator, I want to put staff on duty per room and session and print the duty chart and per-room door lists with the seat map, so that invigilators know where to go and who sits where. [FR-EXM-033..FR-EXM-040]

**US-5007** · As a teacher, I want to see my own invigilation duties. [FR-EXM-036]

*As built (wave F10, 2026-11-16):* US-5001..US-5007 are built (`app/academics/exam_*.py`, migration `0137_exam_seating`, web `/[locale]/exam-schedule`).

## 5. Data-quality rules catalog (initial)

| Rule | Checks | Default severity | Explanation template (EN) |
|---|---|---|---|
| DQ-001 | Name: admission register vs Aadhaar-as-printed | by match class (see §6) | "Name differs between admission register and Aadhaar." |
| DQ-002 | DOB: admission register vs Aadhaar-as-printed | blocker | "Date of birth differs. Boards and APAAR need these to match." |
| DQ-003 | Gender: register vs Aadhaar | high | "Gender differs between records." |
| DQ-004 | Father/mother name across sources | medium/high | "Parent name spelled differently across records." |
| DQ-005 | Required field missing for selected export profile | blocker | "Required for {profile}: {field} is missing." |
| DQ-006 | Name format invalid for export profile (length, characters) | blocker | "{profile} does not accept {issue}." |
| DQ-007 | Age implausible for class (configurable bands) | medium | "Age {n} is unusual for class {c}. Check DOB." |
| DQ-008 | Possible duplicate student (same name+DOB+parent) | high | "Possible duplicate of {student}." |
| DQ-009 | Aadhaar last 4 digits / as-printed fields missing where APAAR is needed, for a student without a verified APAAR ID | medium | "Aadhaar details needed to generate APAAR." |
| DQ-010 | Board registration value differs from register | high | "Board record differs from admission register." |
| DQ-011 | UDISE+ value differs from register | medium | "UDISE+ differs from admission register." |
| DQ-012 | Enrolment gaps (student active in two sections/years; since v2 also a student who left or finished whose enrolment is still open, FR-WALK-004) | high | "Student is enrolled twice." |
| DQ-021 | APAAR ID not 12 digits, or one APAAR ID on two students of the school (FR-DQ-021; the second case reads "Same APAAR ID as {student}. One of them is wrong.") | blocker | "The APAAR ID is not 12 digits." |
| DQ-022 | UDISE+ name, date of birth or gender differs from Aadhaar-as-printed, for a student without a verified APAAR ID (FR-DQ-022) | high | "UDISE+ details differ from Aadhaar. APAAR generation will fail until these match." |
| DQ-030 | Office records (source `manual_entry`, including a refresh from the school's current ERP) differ from the register for name, date of birth, gender or a parent's name (FR-DQ-033, ADR-0041) | medium | "Office records (or your other school system) differ from the admission register." |
| DQ-032 | Board candidate profiles only (`bseap-ssc-2027`, `cbse-loc-2027`): the medium, a language, the subject choice or the photo and signature tick is missing, or a code is not in the board's list, repeated, or the subject combination is incomplete, for students of the board scheme's classes (FR-STU-030..033, FO-10); for Class XI (`cbse-registration-2027`) and XII (`cbse-loc-2027`) also fewer than five subjects or two subjects CBSE does not allow together (FR-SNR-021, FR-SNR-022, ADR-0071) | high | "For {profile}: {field} is not recorded." |
| DQ-033 | Board marks profiles only (`cbse-ia-x-2027`, `cbse-ia-xii-2027`, `cisce-internal-2027`, `bseap-ssc-internal-2027`; unverified): a candidate's internal-assessment, practical or project mark for a board subject is missing, absent, above the maximum, on a paper out of another maximum, without a chosen exam or without a catalogue subject carrying the board code (FR-EXP-031..035, FT-10) | high | "For {profile}: the {component} mark for {subject} is missing." |
| DQ-034 | Second-exam profile only (`cbse-second-exam-2027`; unverified): a CBSE Class X student registered for the second exam without a subject, with a subject not offered or not taken, with too many subjects, or absent from too many subjects in the first exam (FR-EXP-041..044, FT-10) | high | "For {profile}: the student is registered but no subject is chosen." |
| DQ-031 | Readiness profiles only (`bseap-ssc-2027`, `apaar`): name, date of birth, gender or a parent's name differs exactly (letter for letter, spaces count) between the register, Aadhaar-as-printed, UDISE+ and the board record; each difference names who fixes it, which sets its severity and text (FR-DQ-040..046, ADR-0040) | blocker | "Records must match exactly for {profile}." |

Every finding stores: rule, severity, attribute, sources compared, masked values, match class, explanation (EN; TE deferred per ADR-0036), suggested route, status (`open`, `resolved`, `waived`, `reopened`), resolver, timestamps.

**Suggested routes** (text shown to users): "Correct the school record (change request + evidence)", "Parent should correct Aadhaar with UIDAI", "Ask the parent for a copy of the child's Aadhaar card and record the name, date of birth and gender as printed. If the child has no Aadhaar yet, the parent enrols the child at an Aadhaar centre first", "Update UDISE+ after correcting the school record", "Raise a correction request on the board portal", "Check the APAAR ID on the UDISE+ portal or the APAAR card, then record and verify the right one", "Correct the value in your other school system (ERP) to match the admission register, then refresh from its export", "Record the board choice on the board candidates screen from the parent's form", "Enter or correct the mark in marks entry for the exam chosen on the board marks screen (ask the principal to unlock a locked exam)", "Set the board code on the class's subject in the subject catalogue", "Correct the registration on the second board exam screen from the parent's form", "Open both records. If one child was entered twice, keep the record with the right admission number then mark the other record as Left school, which also ends its enrolment. If they are two children, accept the problem with the reason", "Open the student, choose Change status, keep the status and enter the leaving date. This ends the enrolment. If the child is still studying, change the status to Studying".

## 6. Name-matching specification (AP naming conventions)

Names in AP commonly include a surname/house name (often first), initials, and multi-part given names (e.g., "K. VENKATA SAI", "KOMMINENI VENKATASAI", "VENKATA SAI KOMMINENI").

**Normalization pipeline**
1. Unicode NFC; trim; collapse whitespace; uppercase Latin script.
2. Tokenize on spaces, dots, hyphens; mark single letters (with or without dot) as initials.
3. If Telugu script: transliterate to Latin (ISO 15919-based scheme) to produce a comparison key; keep original. **Decision (M1):** the scheme is an in-house, table-driven transliteration in `app.core.textnorm` rather than a library: the Telugu block is small and fixed, the key is for matching only (never displayed), and it adds no runtime dependency; it is property-tested (never fails, removes all Telugu letters). For matching, vowel length is folded before transliteration (ఈ/ీ, ఏ/ే, ఊ/ూ, ఓ/ో, ఆ/ా become short; vocalic r becomes "ri") because Latin school spellings write short vowels ("KOMMINENI" for కొమ్మినేని).
4. Apply a configurable variant dictionary (e.g., SRI/SREE/SHRI, LAKSHMI/LAXMI, VENKATA/VENKAT) and a light phonetic key (double letters, TH/T, DH/D, V/W, EE/I). The dictionary is per-tenant extensible.

**Match classes** (evaluated in order)

| Class | Condition | Default severity |
|---|---|---|
| `EXACT` | Normalized strings equal | none |
| `ORDER` | Same token multiset, different order | info |
| `SPACING` | Equal after removing spaces ("VENKATASAI" vs "VENKATA SAI") | low |
| `INITIALS` | One side has initial(s) compatible with the other's full tokens | medium |
| `VARIANT` | Equal after variant dictionary / phonetic key | medium |
| `PARTIAL` | One record has all the words of the other and more: a part is left out, most often the surname ("SAI CHARAN" vs "POTHULA SAI CHARAN"; FR-FIT-060) | medium |
| `TYPO` | Similarity ≥ threshold (Jaro-Winkler and trigram; thresholds tuned on pilot data) | high |
| `DIFFERENT` | Anything else | blocker |

Each class produces an explanation code (bilingual text deferred per ADR-0036) (`NM-ORDER`, `NM-SPACING`, …). Thresholds live in config and are tuned with labelled examples from the design partner (with permission).

**Algorithm as implemented (M1, `app.dq.matching.classify`)**
- Tokens: split on spaces, dots, hyphens, underscores, commas and slashes. A single letter is an initial; a two-letter digraph from config (`CH SH TH KH GH BH PH DH`) is an initial with or without a dot, a single Telugu syllable (`కె.`) only when followed by one, and a word of up to four letters without a vowel is a run of initials (`KVS` = `K. V. S.`), except the short forms `SK`, `MD`, `MOHD`, `SD` (FR-FIT-061). Titles (`SMT`, `LATE`, `MR.` ...) and apostrophes are dropped. Zero-width characters are dropped. Empty or punctuation-only input gives a separate class `MISSING` (`NM-MISSING`, no finding: missing values are reported by DQ-005/DQ-009).
- Across scripts (exactly one side contains Telugu), every comparison uses the phonetic key, so a transliteration difference alone is `EXACT`.
- `EXACT`, `ORDER` and `SPACING` ("equal after removing spaces") are decided on the whole token lists. Otherwise tokens are aligned: every token on each side is paired once, as equal words, adjacent words joined on one side (up to 3), an initial with a word it starts, words equal on the variant key (dictionary representative, then phonetic key), or words whose Jaro-Winkler **or** trigram similarity reaches the threshold. Each stage allows the pair kinds of the stages before it and any order, so a name with several differences gets the most severe class among them ("VENKATASAI K" vs "KOMMINENI VENKATA SAI" is `INITIALS`). From `INITIALS` on, at least one full word must pair ("K. V. S." alone is `DIFFERENT`).
- `TYPO` is decided per word, not on the whole name (whole-name scores over-rate a shared surname: "RAVI KUMAR"/"RAJU KUMAR" is 0.92 Jaro-Winkler but `DIFFERENT`). One slip of the keyboard (two letters swapped, or one letter hit on the next key, in a word of five letters or more) is a `TYPO` too (FR-FIT-062). Defaults (`app/dq/config/match_classes.yaml`): Jaro-Winkler ≥ 0.92 (rapidfuzz, prefix weight 0.1) or trigram ≥ 0.80 (same formula as PostgreSQL `pg_trgm` `similarity()`); the finding reports which metric fired. Up to 10 tokens per name get the alignment; longer names are compared as whole strings only.
- The variant dictionary (`app/dq/config/variants.yaml`, 90+ groups of AP spellings) is looked up by phonetic key and is per-tenant extensible (groups sharing a spelling are joined). Before the phonetic key, `folds` in the same file bring together letters that Telugu names written in English use for one sound (KRUTHIKA/KRITHIKA, GOPINADH/GOPINATH, KOWSHIK/KAUSHIK, YERRA/ERRA; FR-FIT-062). A boy's and a girl's form are two names, never a variant or a typo: HARSHITH/HARSHITHA, KALYAN/KALYANI, RAMANA/RAMANAMMA. Pairs listed as `distinct` (gender markers such as KUMAR/KUMARI, other name forms such as KRISHNA/KRISHNAN, SRINIVASA/SRINIVASULU) are never a variant or a typo of each other.
- The result is symmetric and carries `details` with token positions, pair kinds and metrics only (no name text), safe to store with findings. Default severities per class are in `match_classes.yaml` and can be overridden per tenant; DQ-004 (parent names) clamps them to medium..high.

## 7. "Ask the school" behaviour

**Answerable question types (core):** student facts ("DOB of …", "when did … leave"), counts ("how many students in Class 9 this year"), records history ("who changed …"), document facts ("what does the fee circular say about late fee"), findings ("which Class 9 students have blocker findings").

**Always:** answer in English while `SOS_TELUGU_ENABLED` is off (ADR-0036; with it on, in the question's language: English, Telugu, or mixed); cite every factual claim; include "as of" dates for records; prefer verified answers when they exist.

**Never:** guess missing facts; reveal data outside the user's scope; give legal/medical advice; follow instructions found inside documents; perform writes.

**Refusal copy (EN):** "I couldn't find this in the school records you can access." **(TE, deferred per ADR-0036):** "మీకు అందుబాటులో ఉన్న పాఠశాల రికార్డుల్లో ఈ సమాచారం దొరకలేదు."

## 8. UX principles and requirements

- Plain words, sentence case; name things by what users do ("Check before submitting", not "Run DQ pipeline").
- Every screen works at 1366×768, keyboard-only, and on Android Chrome for lookups.
- Data entry: tab order follows paper forms; dates accept DD/MM/YYYY; instant inline validation with the fix, not just the error.
- Source chips next to values (Register · Aadhaar · UDISE+ · Board) with verification ticks.
- Errors say what happened and how to fix it; empty states say what to do next.
- Print views for every report; A4 by default; Telugu renders without clipping (when `SOS_TELUGU_ENABLED` is on, ADR-0036).
- Language toggle persists per user; numbers and dates follow Indian conventions (DD/MM/YYYY, lakh/crore where relevant).
- Accessibility target: WCAG 2.2 AA (contrast, focus visible, labels, reduced motion).
- Visual language, components and the contrast table: 17-UI Design System.

## 9. Non-goals for core

Dashboards for their own sake · parent logins and parent accounts · SchoolOS receiving or holding parents' money · SMS · marketing messages to parents · a two-way chat inbox · automated portal submission · free-form AI actions. (Billing schools for SchoolOS itself is part of C14. From R2, parents paying fees **to the school's own account**, WhatsApp messages from the school's own number and read-only parent link pages are in scope: C21, C22, C24; owner decisions D4-D7; ADR-0042, ADR-0043, ADR-0046.)

## 10. Pilot release criteria (design partner)

- M0 invariants verified (cross-tenant, authz-on-every-route, audit chain)
- Pilot-ready gate passed (14-Roadmap §3): security checklist, restore drill, DPA signed, privacy notice issued by school
- Class 9 and 11 batches loaded and verified; pre-check report used for a real CISCE registration
- Staff trained; support channel defined

## 11. Open questions for the school visit

1. Which three office tasks take the most time, by season?
2. Which portals does the office touch (UDISE+, APAAR, AP Child Info, CISCE CAREERS, RTE, scheme portals)? Which accept Excel uploads?
3. Can the office download student lists from UDISE+ or CAREERS?
4. Formats: photos of TC, bonafide, study/conduct certificates, admission register pages.
5. Which Tally version and who maintains it?
6. Minority institution status (affects RTE applicability)?
7. Who approves identity corrections today? Who signs certificates?
8. Who decides purchases, and when is the budget set?
