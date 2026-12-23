# Decisions to confirm

| Field | Value |
|---|---|
| Purpose | One list of every lead decision still marked "PO to confirm", so the product owner can go through them in one sitting |
| Sources | The D84-D101 rows of [docs/14](14-roadmap.md) (R4, "Lead decisions after the 2026-11-03 audit") and the `*(Lead decision Dnn, PO to confirm.)*` markers in [docs/03](03-TRD.md) (and, for D101's data lifecycle defaults, docs/05 §13 and docs/08 §29) |
| Status | Compiled 2026-11-21 (wave T1, up to D99); D100 and D101 added 2026-11-22 (wave T2), with the open product questions that have no default built; D107 to D109 added 2026-12-02 in sections of their own. Nothing here is confirmed yet |

## How to use this list

When the build team (the "lead") had to choose something without you, it took the most
conservative option, built it, and marked it **"PO to confirm"**. Every one is listed here once,
grouped by area.

- **D-number:** the lead decision row in [docs/14](14-roadmap.md) that records the choice.
- **Where:** the section of [docs/03](03-TRD.md) (requirements) that holds the exact wording. Each
  requirement there ends with *(Lead decision Dnn, PO to confirm.)*.
- **To confirm:** say "confirmed" for a line, or say what to change. The lead then removes the
  marker, or opens a change through the normal process (docs/03, tests, code).
- When a line says "the defaults in §x", the section lists several small choices (limits, time
  windows, who may do what). Read the requirement rows there marked with that D-number.

Decisions already taken by the owner (for example D97: a staff leaving date keeps the login) are
not repeated here.

## Fees and payments

| D | What the lead chose | Where |
|---|---|---|
| D84 | Automatic reminders never include earlier-year dues | docs/03 §3.20 (FR-FEE-031..037) |
| D84 | The tuition fee tax certificate is issued only on request; the parent button shows from 1 January, last year's until 30 September; the parent's name is not printed | docs/03 §3.20a (FR-FEE-046..059) |
| D85 | Add-on fees (transport, hostel, activities): only lowering what a family owes needs a second person; late fees apply to add-ons; amounts are hidden from people who can only read add-ons | docs/03 §3.20b (FR-FEE-081..095) |
| D85 | Fee reports cover at most 366 days; overdue bands 0-30, 31-90 and over 90 days; typed reasons are left out of downloads unless asked for | docs/03 §3.20d (FR-FEE-061..071) |
| D86 | Family counter: siblings only through a shared guardian and the clerk's own reach, 2-8 accounts, cash, cheque or transfer (no UPI); the fee notice warns at a 10 % increase | docs/03 §3.20f (FR-FEE-101..120) |
| D86 | Bank matching: cheques match within -1/+15 days, transfers -10/+3 days, never on amount alone; a cheque is cleared only from a confirmed statement line | docs/03 §3.20e (FR-FEE-127..138) |
| D87 | Online payment links only (no UPI Autopay or e-mandate at that time), 30-day expiry, no Razorpay SMS or e-mail; refunds of payments needing review are done in Razorpay's dashboard | docs/03 §3.21 (FR-PAY-017..030) |
| D89 | Fees before exams: the dues picture and one polite reminder wave, the defaults in §3.20g | docs/03 §3.20g (FR-FEE-143..147) |
| D89 | Fee financing partners: the school records the partner's settlement only, behind a switch that is off; a financing receipt is never refunded to the parent; no EMI schedule shown | docs/03 §3.20h (FR-FEE-160..179) |
| D89 | UPI Autopay for monthly fees: per-school switch, the debit runs at least 24 hours after the pre-debit notice, late fees are never auto-debited | docs/03 §3.21a (FR-FEE-180..190) |
| D91 | Sponsors and scheme payers: no new permission; one receipt per student account; the sponsor statement is a print page, not a stored PDF | docs/03 §3.48 (FR-FEE-200 and the "As built" note) |
| D92-C | Sibling concessions: taken off the family's share before a sponsor's percentage; only current students count; a missing date stops the suggestion; ending a concession affects only instalments not yet due | docs/03 §3.53 |
| D93-A | Fee follow-up log: pauses per account; principal and accountant record entries; notes up to 200 characters; pauses 60 days, promises 120 days; kept 3 years after the year ends | docs/03 §3.56 |
| D95 | The dues list has no paging or cap | docs/03 §3.66 (FR-FEE-279) |
| D99 | The student record shows a "Fees" tab with the student's fee accounts, for fee collectors and finance readers only | docs/03 §3.75 (FR-FEE-281) |

## Parent messages and parent pages

| D | What the lead chose | Where |
|---|---|---|
| D84 | Meta rate rechecks are reported to SchoolOS logs, not to schools | docs/03 §3.22 (FR-MSG-031..032) |
| D85 | Urgent closure messages only 06:00-21:30 IST, sent by the principal only with a fresh sign-in, blocked when notices are off; class teachers see their own sections' not-reached lists | docs/03 §3.22 (FR-MSG-041..052) |
| D86 | Closure parent page valid 7 days after the closure; one "school reopens" message per closure | docs/03 §3.22 (FR-MSG-056..060), §3.23 (FR-PUB-013) |
| D88 | A change of phone number by `JOIN` needs staff approval (no second approver); codes last 14 days; at most 3 requests per number a day | docs/03 §3.22 (FR-MSG-076..081) |
| D88 | Absence replies are kept only from the guardian the alert went to, within 7 days, one thank-you reply, kept 13 months | docs/03 §3.22 (FR-MSG-068..074) |
| D88 | Meta pricing: in-window utility and service replies priced at Rs 0 from 1 Jul 2025 to 30 Sep 2026 (not yet verified) | docs/03 §3.22 (FR-MSG-086..087) |
| D88 | Unreviewed Telugu falls back to English per guardian; reviewers are named by role; language counts below 5 are hidden | docs/03 §3.24 (FR-LANG-007..015) |
| D90 | Read-only parent link for an approved report card | docs/03 §3.23 (FR-PUB-017) |
| D99 | Join slips can be printed for chosen students only | docs/03 §3.75 (FR-MSG-111) |

## Exams, marks, attendance and report cards

| D | What the lead chose | Where |
|---|---|---|
| D84 | Only the principal unlocks an exam, with a fresh sign-in and a reason, no second person | docs/03 §3.15 (FR-MRK-010..015) |
| D84 | Imported or extracted students are enrolled from the later of the year's start and their admission date | docs/03 §3.15 (FR-ATT-010 onwards) |
| D85 | Year-end: one overall percentage, pass mark 35, RTE no-detention for Classes I-VIII (both unverified); the principal confirms a section in one save; held-back students are added to promotion only on click | docs/03 §3.33 (FR-YRE-003..006) |
| D85 | School calendar: Sunday and second Saturday off by default, AP and national holidays suggested (unverified); no new permissions | docs/03 §3.15 (FR-CAL-001..020) |
| D86 | Attendance and marks completeness reminders off by default; early-warning reviews at most 60 days ahead; the owner sees counts only | docs/03 §3.15 (FR-ATT-016 to FR-EW-030) |
| D87 | Offline attendance drafts kept 24 hours (1-72 allowed) | docs/03 §3.15 (FR-ATT-026..035) |
| D88 | Subject teachers get no attendance read; another section answers "not found", another subject "not allowed" | docs/03 §3.15 (FR-MRK-026..040) |
| D89 | Assessment schemes, derived subject results and printed report cards (overall = unweighted mean of subject percentages, among others) | docs/03 §3.15 (FR-MRK-041 to FR-RC-030) |
| D89 | Board internal-assessment pre-check sheets and the CBSE Class X second exam list | docs/03 §3.9 (FR-EXP-031..041) |
| D90 | Report-card remark drafts: phrase bank first, optional checked AI rewrite, draft only | docs/03 §3.15a (FR-RC-031..050) |
| D90 | Holistic progress cards for Classes I-VIII (formats unverified, keyed in from paper, principal approval) | docs/03 §3.15b (FR-HPC-001..040) |
| D90 | Parent-teacher meetings: slots assigned by staff (parents never book), attendance ticks, one PDF pack per section | docs/03 §3.15c (FR-PTM-001..030) |
| D92 | CBSE Classes XI-XII: streams, subject choices and pre-checks from the 2026-27 curriculum (unverified) | docs/03 §3.51 |
| D92 | Board attendance eligibility (CBSE 75 %): leave does not count as attended; watch margin 5 points; Classes IX and XI optional; the principal's recommendation is needed before "sent" | docs/03 §3.52 |
| D93 | Attendance-shortage parent letters, the defaults in §3.57 | docs/03 §3.57 (FR-ATT-061..080) |
| D93 | Internal exams: two sessions a day (09:30-12:30, 14:00-17:00); every student sits every paper of the class; rooms filled one after another; unlock by the exam schedule manager with a reason; no photo on hall tickets | docs/03 §3.60 (FR-EXM-001..050) |
| D95 | Unsaved marks and attendance kept in the browser for 12 hours, cleared on a school switch; holistic progress cards get the leave warning but no device draft | docs/03 §3.67, §3.68 |

## Student records, certificates and government portals

| D | What the lead chose | Where |
|---|---|---|
| D84 | Portal readiness: "admitted after the notice" means a record created after the latest parents' notice; DPA and DPIA recorded as dates | docs/03 §3.30 (FR-RDY-013..018) |
| D85 | UDISE+: follow-ups and to-do items overdue after 14 days; the to-do window starts 90 days before the year; matching by PEN, then name + date of birth + class; the MEO letter format is unverified | docs/03 §3.34, §3.35 |
| D86 | TC requests overdue after 7 days; nothing stored about who asked; dues shown for information only (they never block a TC) | docs/03 §3.19 (FR-CERT-026..044) |
| D86 | Enrolment statistics counted on 30 September; sensitive tables only for school-wide sensitive readers; minority group read from religion text (unverified); scheme lists carry no eligibility column | docs/03 §3.9 (FR-EXP-010..027) |
| D86 | Fix-owner letters: printing records nothing; reply-by 14 days | docs/03 §3.5 (FR-DQ-051..057) |
| D87 | Board candidate data only for BSEAP SSC and CBSE IX-X; code lists unverified; no new permission; no photo or signature stored | docs/03 §3.3 (FR-STU-021..035) |
| D87 | Overdue TC requests: one count a day (no names) to certificate approvers and issuers | docs/03 §3.19 (FR-CERT-045) |
| D89 | APAAR "will block the form" list per section | docs/03 §3.42 (FR-APC-008..020) |
| D96 | A section's class teacher counts only while that membership is active | docs/03 §3.2 (FR-TEN-014) |
| D98 | An import file can be uploaded again after a revert (import files are never refused as duplicates) | docs/03 §3.4 (FR-IMP-005) |
| D99 | The go-live checklist has a staff register step | docs/03 §3.75 (FR-ONB-031) |
| D93-D | Go-live checklist reuses `tenant.structure.manage` (no new permission); keeps no "not needed" marks | docs/03 §3.59 |

## Privacy, safety and compliance

| D | What the lead chose | Where |
|---|---|---|
| D84 | The CBSE disclosure publishes staff as counts only, never names | docs/03 §3.28 (FR-DISC-016) |
| D84 | Legal holds cover one student or one record class; placing and lifting need two holders of `privacy.hold.manage` and a fresh sign-in; review date at most 12 months | docs/03 §3.27 (FR-DPDP-039..059) |
| D84 | No operator readiness view (it would need an ADR-0020 amendment) | docs/03 §3.27 |
| D85 | Compliance certificates: an expired certificate only warns at disclosure publish; reminders at 90/60/30/7/0 days, then every 30 days | docs/03 §3.37 (FR-COMP-011..022) |
| D86 | Inspection packs per authority are unverified; registers only when chosen; no inspector names | docs/03 §3.37 (FR-COMP-034..045) |
| D86 | Safety check kinds and frequencies unverified; policy review every 12 months; acknowledgement per exact document version, signed-in staff only | docs/03 §3.37.1 (FR-COMP-046..075) |
| D88 | Offboarding: active legal holds block deletion; dedicated hosts confirmed with the school | docs/03 §3.12 (FR-PLT-031..033) |
| D89 | DPDP Rule 10 verifiable parental consent (not legal advice) | docs/03 §3.43 (FR-DPDP-067..080) |
| D89 | Student wellbeing guidelines and the restricted referral register (switch off by default) | docs/03 §3.44 (FR-WEL-001..040) |
| D91 | Staff register and staff safety register (verifications, trainings) | docs/03 §3.46 (FR-STF-001..040) |
| D91 | Committees register: composition hints only | docs/03 §3.47 |
| D92 | Follow-ups of waves F7 and F8 (disclosure, PTM, Tally, staff) | docs/03 §3.55 |
| D93 | Follow-ups of wave F9 (Tally, disclosure, staff, fees) | docs/03 §3.58 |
| D101 | WhatsApp join slips are personal data about the parent (record class `message_join_codes`, C2): in the parent's access report, erasable on request, still deleted 30 days after the code expires, and kept while a legal hold applies (old change-of-number slips too) | docs/05 §13, docs/08 §29 |
| D101 | Access reports: staff see their invigilation duties (never the students in the room); a child sees their sibling concession (no brother or sister named); the peer part of a holistic progress card holds levels only, never typed text | docs/08 §29 |
| D101 | Four more fixed retention periods on the Data retention screen (wellbeing referrals, staff verifications, fee follow-ups, admission enquiries), each equal to its module's own period | docs/05 §13, docs/08 §7 |

## Admissions

| D | What the lead chose | Where |
|---|---|---|
| D89 | Admissions enquiry register: staff-entered, encrypted guardian name and phone, one WhatsApp confirmation, switch off by default | docs/03 §3.45 (FR-ENQ-001..040) |

## Ask the school (AI)

| D | What the lead chose | Where |
|---|---|---|
| D84 | AI unit economics: cost per answer as a soft gate; dated model prices; routing off | docs/03 §3.31 (FR-KB-047..048), §4.8 (NFR-CST-008) |
| D85 | Evaluations: judge agreement at least 0.90; extraction accuracy 0.90 and row recall 0.95 (soft); a person labels 30 items blind before the live judge counts | docs/03 §3.32 (FR-KB-053..059) |
| D86 | Ask attendance as counts per section only (none under 5 students); compliance status without names or reference numbers | docs/03 §3.39 (FR-KB-066..070) |
| D86 | Knowledge gaps keep redacted question text 90 days (schools may shorten to 30), shown only to verified-answer managers, viewing audited | docs/03 §3.32 "Knowledge gaps" (FR-KB-082..091) |
| D88 | Embeddings and reranking on Vertex AI are candidates only; nothing is selected | docs/03 §3.40 (FR-KB-098..107) |
| D89 | Draft with AI for parent notices, AI data handling and the staff AI policy | docs/03 §3.41 (FR-KB-108..125) |

## Sign-in and security

| D | What the lead chose | Where |
|---|---|---|
| D94 | Account lockout after 10 failures, 60 seconds doubling to 30 minutes; stay on Cognito Essentials for the pilot (Plus is an owner decision before general availability) | docs/03 §3.1 (FR-IAM-015..018) |
| D95 | Lockout notices in-app to the person and the school's user admins, 60-minute window, no e-mail | docs/03 §3.64 (FR-IAM-025..030) |
| D95 | Fingerprints and similar identifiers are shown in letter form, so they never look like numbers | docs/03 §3.65 (NFR-SEC-013) |
| D99 | Every user admin of the school is told when an invited person accepts | docs/03 §3.75 (FR-IAM-031) |
| D99 | The idle timer signs out only when the session is really gone, not when the connection drops | docs/03 §3.73 (FR-UX-NAV-005) |

## Control plane, billing and operations

| D | What the lead chose | Where |
|---|---|---|
| D91 | School groups: discount 5 % from the 2nd school and 10 % from the 5th; group and invoice changes are one-operator actions | docs/03 §3.49 (FR-PLT-047, FR-PLT-051) |
| D94 | Suspended schools still get invoice reminders, offboarding ones do not; pausing needs `platform.invoices.manage` without a fresh sign-in; only the 100 % e-mail is sent when 80 % and 100 % cross together; no operator digest | docs/03 §3.63, §3.13 (FR-PLT-019) |
| D94 | Usage meters: "active student" = record status active | docs/03 §3.61 (FR-PLT-073) |
| D95 | Parent-notice and disclosure renders are not counted in the storage meter | docs/03 §3.61 (FR-PLT-076) |
| D94 | Drills never page the on-call; drill targets in `drills.yaml`; only platform owners name the CERT-In contact | docs/03 §3.62 (FR-PLT-092..105) |
| D95 | A heartbeat from a newer dedicated host with a field the control plane does not know (or misspelled) is accepted and the field ignored, not refused | docs/03 §3.69 (FR-PLT-106) |
| D98 | The control-plane audit CSV holds every matching event, or refuses above 200,000 rows | docs/03 §3.12 (FR-PLT-029) |
| D99 | Restore drill detail page: paging and "not found" behaviour; other operator reads without a screen stay without one | docs/03 §3.62 (FR-PLT-114 and the "As built" note) |
| D99 | The synthetic seed creates the first platform owner and fleet rows on an empty local database | docs/03 §3.74 |
| D100 | Synthetic seed for the remaining empty screens: the drill incident's second confirmation is left open (a freshly seeded operator can never be the second approver); the synthetic plan keeps no CBSE school, so the disclosure screen is empty on a default seed | docs/03 §3.76 (FR-SEED-013..023 and the "As built" note) |
| D101 | Operator deployment page: read-only with `platform.fleet.read`; the WhatsApp relay shown with counts only; edit, key rotation, decommission and the relay switch stay on their existing screens; no access shows a plain message and makes no call | docs/03 §3.78 (FR-PLT-115..117) |
| D104 | Ignored heartbeat fields per deployment: the latest heartbeat's count only (not a running total, never names), kept in the stored last heartbeat (no column), shown on the deployment page with "upgrade the control plane first"; relay pulls are not counted | docs/03 §3.69 (FR-PLT-130..132) |

## Web app, performance and quality

| D | What the lead chose | Where |
|---|---|---|
| D85 | Weekly management brief: owner and principal only, e-mail opt-in, no counts in the notice or e-mail, student counts below 5 hidden, no AI | docs/03 §3.36 (FR-BRF-002..014) |
| D86 | Demo school: one BSEAP + CBSE school; a reset seeds a new generation; no hosted demo | docs/03 §3.38 (FR-DEMO-001..019) |
| D101 | Demo school: a class -> board map (Nursery to X State Board, XI and XII CBSE) replaces "no class map"; a year of daily attendance with planted shortages; VI-A report cards approved, VII-A waiting; remark drafts from the phrase bank only (never AI in the demo); one PTM, one policy, one sponsor, one sibling request left for approval | docs/03 §3.38 (FR-DEMO-021..034) |
| D87 | Web message budgets: the school console's shared messages stay under 0.10 of the catalogue, shared plus one area under 0.42 | docs/03 §4.3 (NFR-PERF-013..015) |
| D95 | Large-school performance: the index-build rule, the 50,000-row line and a margin of 3 statements | docs/03 §3.66 (NFR-PERF-019..020) |
| D95 | Accessibility sweep in English only | docs/03 §3.70 (NFR-A11Y-002..007) |
| D95 | CI budgets at the measured value plus 3 statements and plus 10 % JavaScript | docs/03 §3.71 (NFR-PERF-030 onwards) |
| D99 | Record headers stay in view from 768 px wide up | docs/03 §3.72 (NFR-A11Y-011) |
| D99 | Navigation follows the API's permission checks (HPC setup, APAAR, marks, report cards; plans also readable with `tenants.provision`) | docs/03 §3.73 (FR-UX-NAV-004) |
| D101 | Local ports are settings (`SOS_API_PORT`, `SOS_WEB_PORT`, `SOS_OIDC_PORT`; defaults 8000, 3000, 8080); `make dev-host` picks the next free port and saves it in `.env`; the sign-in port is never moved silently (owner request 2026-11-22) | docs/03 §3.38 (FR-DEMO-035..038) |
| D101 | Marketing site: every status from one typed source; certificates shown as available although the M3 stories are still "proposed" and the AP TC format is not yet checked (no format named); photo reading removed; AI described as running in Google Cloud's Mumbai region | docs/03 §3.77 (FR-MKT-001..005 and the "As built" note) |
| D101 | The API builds its route table during start-up, so the first request after a start is not slow | docs/03 §3.79 (NFR-PERF-033..034) |

## Wave A2 (D107, 2026-12-02)

| D-number | What was chosen | Where |
|---|---|---|
| D107 | Report card ranks use the printed percentage, so equal printed percentages share a rank; cards already made keep theirs | docs/03 §3.83 |
| D107 | A past day's attendance of a child who left can be corrected up to the leaving date; the month register shows them, marked | docs/03 §3.83, §3.94 |
| D107 | Adding students by import or admission needs `student.create` for the whole school; transfer certificate lists never add students and match only by this school's number or the PEN | docs/03 §3.85, §3.94 |
| D107 | Nobody unlocks, suspends or grants beyond their own reach; SchoolOS support cannot mark notifications read or confirm a policy; school-level records need a school-wide role | docs/03 §3.86 |
| D107 | A restricted file opens for a class teacher only when all its students are in their classes, or when the school shared it with their class by name | docs/03 §3.93 |
| D107 | A legal hold on a child keeps that child's rows when a parent's own data is erased; the 24 hours to download an access report start at its release; counts under 5 are hidden in the weekly brief | docs/03 §3.87 |
| D107 | A message is skipped, with the reason in the log, when what it says is no longer true; a STOP binds the number until that person asks again, and its newest STOP is kept as a blind index | docs/03 §3.88 |
| D107 | Late fees carry the day they are added; payment links are closed when a concession or sponsorship lowers the amount | docs/03 §3.89 |
| D107 | Solved support tickets close after 7 days; support targets count calendar hours; an answer is reused only on the same day | docs/03 §3.84, §3.90 |
| D107 | The admissions board lists the enquiries of the year its counts are for | docs/03 §3.91 |

## Waves P1, R1 and the first-month walk (D108 and D109, 2026-12-02)

| D-number | What was chosen | Where |
|---|---|---|
| D108 | Staging and production refuse to start when a needed setting is missing; a key service that does not answer says "try again", never "not connected"; signing out also ends the sign-in provider's session | docs/03 §3.95 |
| D108 | Dedicated hosts are upgraded by a GitHub role of their own, from a release tag; feature switches of the shared tier are Terraform `app_settings` | docs/03 §3.96 |
| D108 | Shared deploys only check the release steps and stay red until an operator applies them; automatic is one variable away (ADR-0026 B1, proposed) | docs/03 §3.97 |
| D108 | A section cannot be taken out of a parent-teacher meeting once its families were invited; raising a ticket's priority moves its targets forward | docs/03 §3.98 |
| D108 | Operators may make a draft invoice by hand for a period nobody billed | docs/03 §3.99 |
| D108 | Applying a fee plan skips children marked as left; new schools choose among BSEAP, CBSE and CISCE | docs/03 §3.100 |
| D109 | Importing a register adds the parents it names, also when it has names only; a number without an owner goes to the main contact; "Late ..." names are not added as contacts; undo runs in the background above 50 rows | docs/03 §3.106 |
| D109 | "Left school" ends the enrolment on the leaving date; going back to studying never enrols by itself | docs/03 §3.107 |
| D109 | No late fee for days before a plan (or its new version) was applied to the student; fees already posted stay until waived | docs/03 §3.107 |
| D109 | The audit screen shows staff names, looked up when it is read; the CSV keeps ids | docs/03 §3.107 |

## Waves B1 and Y1 (D110 and D111, 2026-12-02)

| D-number | What was chosen | Where |
|---|---|---|
| D110 | A confirmed message to the whole school is queued at once, in the request, or not at all; it then goes out at 300 a minute | docs/03 §3.108 |
| D110 | Background work that nobody finished starts again after 30 minutes, then 2, 8 and 32 hours, then only an error is logged | docs/03 §3.109 |
| D110 | Each database change is saved on its own during an upgrade; indexes on tables above 1 million rows are built without locking them | docs/03 §3.109, docs/05 §14 |
| D111 | On a phone: marks boxes before the table, an Absent button, one tap per family at a meeting, and a question before typed remarks are dropped | docs/03 §3.112 |
| D111 | Undoing a promotion takes back everybody except the students dealt with since; the highest class with a section completes school | docs/03 §3.110 |
| D111 | Whole-school roles keep last year's class lists after the promotion; teachers still reach current students only | docs/03 §3.110 |
| D111 | A refund first returns what was overpaid on that receipt; a forgotten day can be closed for 366 days; the counter opens the oldest year that owes | docs/03 §3.111 |
| D111 | Changing a plan, price or AI bundle makes the waiting draft again; it is refused once the next invoice has a number; voiding the last overdue invoice ends past due | docs/03 §3.113 |

## Waves I1 and U1 (D112 and D113, 2026-12-03)

| Decision | Choice made | Where |
|---|---|---|
| D112 | Passwords of 12 characters or more for everyone; authenticator app, not e-mailed codes, for owner, principal, office admin and operators | ADR-0080 |
| D112 | Sign-in names are `<name>.<school code>`; a one-time password lasts 7 days, a set-up link 72 hours, a reset link 30 minutes | ADR-0080 |
| D112 | A school admin cannot reset a person who also works in another school | ADR-0080 |
| D112 | The shared platform allows 150 sign-in posts in 5 minutes from one address | docs/03 §3.116 |
| D112 | A school the person has left does not stop their present school from resetting them | docs/03 §3.117 |
| D112 | An invitation from another school that nobody answered does not stop a reset either; the reset withdraws it | docs/03 §3.117 |
| D112 | Only SchoolOS platform owners may recover a school's only owner, and two operators are needed | docs/03 §3.118 |
| D112 | The operator console stays on the app's own address; a separate address for it would be a new decision | docs/03 §3.118 |
| D112 | A school on its own server does not receive support requests from SchoolOS yet, so support access works only on the shared platform | docs/03 §3.118 |
| D113 | The students list keeps its filters in the page address, so Back and a copied link show the same list | docs/03 §3.119 to §3.125 |
| D113 | Saved views belong to the browser, so people who share a PC share them; they never hold names or numbers of people | docs/03 §3.119 to §3.125 |
| D112 | When somebody on the school's network keeps typing wrong names, people known there still get in, 5 times per 15 minutes each | docs/03 §3.117 |
| D112 | An office admin can end a person's sign-in wait 5 times a day | docs/03 §3.117 |
| D112 | Another school's unanswered invitation still blocks changing that person's name and e-mail (it no longer blocks a reset) | ADR-0028 |
| D113 | Actions done many times a day get little or no animation | docs/17 |

Before the first real school: an outside security test of the sign-in module (ADR-0080). Who does it, and when?

## Wave N1 (D114, 2026-12-03)

| D | What the lead chose | Where |
|---|---|---|
| D114 | Village or town is ordinary personal data, so it can be searched; the full address stays restricted | docs/03 §3.126 |
| D114 | A two-digit year in an imported date is read as this century, with a warning on the row | docs/03 §3.126 |
| D114 | Nationality starts as "Indian" on the new-student form | docs/03 §3.126 |
| D114 | The CBSE transfer certificate leaves out the two lines on dues and fee concession (D16); a receiving school may ask for them | docs/03 §3.127 |
| D114 | Community (SC, ST, BC) prints only when the school turned on printing religion and caste | docs/03 §3.127 |
| D114 | Bonafide, study and conduct certificates print both parents and the gender, so a blocking problem in those values stops them | docs/03 §3.127 |
| D114 | A school's first certificate number can't change once a certificate of that type was issued in the year | docs/03 §3.127 |
| D114 | Notes beside a purpose say what other offices ask for; they are never printed | docs/03 §3.127 |
| D114 | The fee counter starts with what is overdue, not the whole year | docs/03 §3.128 |
| D114 | A receipt names the father, else the main guardian, and shows what is left to pay | docs/03 §3.128 |
| D114 | The charge for a returned cheque is at most ₹1,000, needs a second person and is never on tuition | docs/03 §3.128 |
| D114 | A family whose reminders are paused gets no due slip in a class run | docs/03 §3.128 |
| D114 | The day close records the notes counted and where the cash went | docs/03 §3.128 |
| D114 | A surname missing on Aadhaar is a warning, not a blocker; board readiness still holds the child back | docs/03 §3.129 |
| D114 | Blocking problems can't be decided many at a time | docs/03 §3.129 |
| D114 | "The format is not yet confirmed" shows on screen and not on paper for letters and slips that leave the school | docs/03 §3.129 |
| D114 | A child without Aadhaar details counts as "the parent must act" | docs/03 §3.129 |
| D114 | Two half days count as one day, and one left over counts as a full day on papers with whole days | docs/03 §3.130 |
| D114 | A closure message also makes the days holidays in the school calendar, unless unticked | docs/03 §3.130 |
| D114 | The office phone number is on every parent page | docs/03 §3.130, ADR-0046 |
| D114 | A school may hold several current papers of one kind (two buildings) | docs/03 §3.131 |
| D114 | Papers only some schools need are offered with "only if" and never count as missing; vehicle papers are left out | docs/03 §3.131 |
| D114 | The DEO affidavit and the yearly report are shown to AP State Board schools only | docs/03 §3.131 |
| D114 | The Governing Body is offered and never counts as missing | docs/03 §3.131 |
| D114 | The owner sees the whole-school attendance count although the role has no attendance permission (no class, no child, hidden below 5) | docs/03 §3.132 |

## Wave Q5 (D115, 2026-12-09)

A deep audit of the whole product by 17 agents (docs/03 §3.133 to §3.149, FR-QA5-001..243). The rows below changed behaviour that someone may have relied on.

| D | What the lead chose | Where |
|---|---|---|
| D115 | The Python tests run in six parts side by side; long nightly jobs run only after a new commit and on Sundays | docs/03 §3.133 FR-QA5-007 |
| D115 | Removing the last time-bound role (such as Auditor) clears its end date even after it has passed, so the person gets access back; recorded in the audit log | docs/03 §3.134 FR-QA5-011 |
| D115 | A dash, NA, Nil or None in an import is an empty cell, never a value (only dashes in names and admission numbers) | docs/03 §3.135 FR-QA5-025 |
| D115 | Dates Excel may have turned round (03/04 read as 4 March) carry a warning; the date is kept as the file has it | docs/03 §3.135 FR-QA5-027 |
| D115 | An admission number that differs only in zeros at the front (0457 and 457) is a row error, never a new student | docs/03 §3.135 FR-QA5-029 |
| D115 | A receipt says "All fees of the year are paid" only when nothing is left; with a sponsor share or a Tally invoice it says nothing more is to be paid at the office | docs/03 §3.136 FR-QA5-042 |
| D115 | A UPI reference already used for a bank transfer is refused as a UTR | docs/03 §3.136 FR-QA5-044 |
| D115 | One cheque that paid several receipts is one cheque on the deposit list and when it bounces | docs/03 §3.136 FR-QA5-046 |
| D115 | What the office chooses on the board lists counts from then on, whatever source held a value before | docs/03 §3.137 FR-QA5-055 |
| D115 | A pupil who left, came back and leaves again can get a second transfer certificate; one live TC per stay (migration 0156) | docs/03 §3.137 FR-QA5-061 |
| D115 | A certificate that does not fit half a sheet or A5 prints on a whole sheet, so nothing is cut off | docs/03 §3.137 FR-QA5-064 |
| D115 | A notice to all families goes once to a mobile number several guardians gave | docs/03 §3.139 FR-QA5-091 |
| D115 | The audit log viewer and its CSV do not name the student or service of a wellbeing referral; the full export keeps the ids | docs/03 §3.140 FR-QA5-108 |
| D115 | Approving a legal-hold override is refused when the number of holds in force changed since the request | docs/03 §3.141 FR-QA5-122 |
| D115 | A legal hold's review reminder is audited like the other reminders | docs/03 §3.143 FR-QA5-160 |
| D115 | "Lock now" asks first when the screen holds unsaved changes or offline drafts; the idle timeout still locks without asking | docs/03 §3.146 FR-QA5-196 |
| D115 | Portal calendar reminders run again for a new closing date when a portal extends its window | docs/03 §3.147 FR-QA5-211 |
| D115 | Thirty web pages' size budgets raised to their measured size + 2% (and ten more by 10% earlier in the wave): the fixes added shared code | docs/03 §3.149 FR-QA5-241 |

## Wave V1 (D116, 2026-12-22)

Making SchoolOS ready to show to schools (docs/03 §3.150 to §3.153, FR-SHW-001..066).

| D | What the lead chose | Where |
|---|---|---|
| D116 | A school's own consent purpose gets its internal key from its name; the office is no longer asked for a "short code" | docs/03 §3.150 FR-SHW-004 |
| D116 | A demo school made in April or May is still in the school year that is ending; the new year starts on 1 June | docs/03 §3.151 FR-SHW-020 |
| D116 | In the demo, today's attendance is marked except in four classes, so the demo is reset on the morning it is shown | docs/03 §3.151 FR-SHW-026 |
| D116 | The billing contact of a school in trial gets an e-mail 14 and 3 days before the end (English; none to suspended or leaving schools) | docs/03 §3.152 FR-SHW-043 |
| D116 | The sponsor report's CSV needs the fee report permission and a fresh confirmation, like the other fee downloads; people who may only view the report do not see the button | docs/03 §3.152 FR-SHW-044 |
| D116 | Without a connection, a save fails at once and is pressed again; it is no longer sent later unseen (attendance still queues on the device, ADR-0078) | docs/03 §3.153 FR-SHW-065 |

## Deep audit (D117, 2026-12-22)

**Your decision, 2026-12-23:** a spreadsheet with full Aadhaar numbers is not refused; only the
cells holding one are skipped and the rest is read (docs/03 §3.159).

Bugs found and fixed in waves (docs/03 §3.154 on). Confirm these choices, taken as the most
conservative ones.

| D | What the lead chose | Where |
|---|---|---|
| D117 | Report cards: a subject the class sat but this child has no mark in stays on the card as an empty line; typed, unsaved marks do not move to another subject without a yes | docs/03 §3.154 FR-DDA-126, 127 |
| D117 | A certificate file SchoolOS already has is used again as the evidence of the next correction, without asking | docs/03 §3.154 FR-DDA-102 |
| D117 | A transfer certificate issued again after a cancelled one replaces the date of leaving (the other choice is a new screen to correct it) | docs/03 §3.154 FR-DDA-106 |
| D117 | Home says what part of the overdue fees is from earlier years and what was cancelled or refunded today; the weekly brief names its figure as this year's | docs/03 §3.154 FR-DDA-113, 114 |
| D117 | No refund while a cancellation of the receipt waits; the counter warns about an Autopay debit but does not block; school overdue totals count what the dues list counts | docs/03 §3.154 FR-DDA-115, 116, 117 |
| D117 | Privacy answer letters: two sentences that printed the school's answer a second time are cut; wording for an erasure closed without erasing | docs/03 §3.154 FR-DDA-137 |
| D117 | An operator cannot run invoices for a month that has not started | docs/03 §3.154 FR-DDA-151 |
| D117 | The overdue banner gives no amount; a suspended school gets its own overdue e-mail; the e-mail no longer says the bank details are on the invoice | docs/03 §3.154 FR-DDA-153, 154, 155 |
| D117 | The AI cost meter is hidden while the cost is not measured (it would read ₹0.00) | docs/03 §3.154 FR-DDA-157 |
| D117 | The admission follow-up reminder and the desk count every follow-up due; after the season closes the desk opens on next year | docs/03 §3.154 FR-DDA-161, 162, 163 |
| D117 | A due task of somebody who has left is told to everyone who gives tasks; it is not reassigned by itself | docs/03 §3.154 FR-DDA-165 |
| D117 | A staff verification still pending does not replace a valid clear one | docs/03 §3.154 FR-DDA-167 |
| D117 | The upload page says Ask the school cannot read scans, photos or Excel files yet | docs/03 §3.154 FR-DDA-175 |
| D117 | While the sign-in details cannot be read, the menu shows only pages that need no permission; new "not saved yet" questions and a "not the whole list" line on printouts | docs/03 §3.154 FR-DDA-185, 190, 193, 194 |
| D117 | A register photo already stored is read again; a certificate filed under Documents may also be uploaded as correction evidence (the school then holds it twice) | docs/03 §3.155 FR-DDA-201, 203 |
| D117 | Fees after a new plan version: applying the plan again does not charge the added line twice; concessions use the fee as it now stands; lowering a fee gives back at most what is still asked; a child who left is asked no more | docs/03 §3.155 FR-DDA-213, 214, 215, 218, 219 |
| D117 | UPI Autopay takes nothing by itself for a child who has left, not even what fell due before they left; the office settles it | docs/03 §3.155 FR-DDA-216 |
| D117 | A certificate issued after the new year is made current, but before it begins, names the class the child has been sitting in | docs/03 §3.155 FR-DDA-237 |
| D117 | A language the child does not take is left off the report card; seats for next year say promotions are not counted yet; past years' month registers stay open to whole-school staff | docs/03 §3.155 FR-DDA-241, 242, 244 |
| D117 | Reminders about a student flag go to the principal when its owner can no longer open it | docs/03 §3.155 FR-DDA-250 |
| D117 | On the three subject-choice grids, what is typed on screen stays when somebody else changed the same field, and is what Save sends | docs/03 §3.155 FR-DDA-268 |
| D117 | A share of students or of money never reads 100% while anything is left; a class's "% collected" leaves out money refunded | docs/03 §3.156 FR-DDA-314, 315 |
| D117 | The privacy reminder says "due today or tomorrow" rather than splitting the two counts | docs/03 §3.156 FR-DDA-325 |
| D117 | A row of an uploaded sheet with a roll number two children share is refused; typing a shared roll number on a student record still gives no warning | docs/03 §3.156 FR-DDA-337 |
| D117 | A suspended or closing school's owner and principal see only Home, Plan and billing, data export and their own account | docs/03 §3.156 FR-DDA-361 |
| D117 | `GET /me` says which permissions are held only for some classes (`scoped_permissions`) | docs/03 §3.156 FR-DDA-366 |
| D117 | On a school's own server the Support page takes no ticket and says to phone or e-mail, rather than building a relay to SchoolOS | docs/03 §3.156 FR-DDA-373 |
| D117 | Operators are told that dedicated schools get no limit or quota notice in the app, rather than sending those notices to dedicated servers | docs/03 §3.156 FR-DDA-380 |
| D117 | Only the principal or owner adds the accountant and the read-only auditor, or resets their sign-in; the office admin no longer can (narrows US-102 and FR-IAM-032) | docs/03 §3.157 FR-DDA-413 |
| D117 | The person deciding a correction is shown the version of the evidence that was attached, not a newer one | docs/03 §3.157 FR-DDA-414 |
| D117 | A dropped connection that returns reloads only what failed; a "Sign out now" that does not get through keeps the page and says so | docs/03 §3.157 FR-DDA-425, 426 |
| D117 | A spreadsheet error such as #N/A in an import is a row error, not a blank cell | docs/03 §3.157 FR-DDA-441 |
| D117 | The morning payment check also looks at unfinished days of the last 31 | docs/03 §3.157 FR-DDA-450 |
| D117 | Ask's answer may wait longer than 30 seconds for the model (that one database transaction only); search falls back to words without a "search is limited" notice | docs/03 §3.157 FR-DDA-463, 465 |
| D117 | For a child who has left, a new fee plan that only moves money between terms or heads keeps the same total owed; a concession made in between stops the older reduction (it is refused, not cut down) | docs/03 §3.158 FR-DDA-501, 502 |
| D117 | Long forms and settings forms ask before what was typed is lost | docs/03 §3.158 FR-DDA-513, 514 |
| D117 | A new staff police check still waiting does not hide an earlier adverse result | docs/03 §3.158 FR-DDA-541 |
| D117 | Changing the school's UPI ID or payee name needs a fresh two-step confirmation (so an accountant without two-step sign-in must turn it on first), and the owner and principal are told; so are they when a Razorpay account is connected | docs/03 §3.158 FR-DDA-551, 553, 555 |
| D117 | "Lock now" and sign out in the school console also end a SchoolOS support session open in that browser | docs/03 §3.158 FR-DDA-556 |

Questions the audit raised and did not answer (nothing built):

| Question | What happens now |
|---|---|
| Refunding a cheque that has not cleared is allowed, and a bounce after a refund cannot be recorded. Refuse, warn, or add a way to record it? | Money already paid back cannot be written down today |
| AI answers over the limit before a suspension, a bundle removal or a closure are never billed. Bill them? | Money the business does not collect |
| Report cards and the register count unmarked days as not present; a school that started mid-year prints a low figure. Warn at printing? | As built (FR-RC-007) |
| UDISE+ "% marks" is total marks over total maximum, not the report card's weighted result. Which should the portal get? | As built |
| The demo school keeps some student names in Telugu script while Telugu is hidden. Keep? | Kept: names in source documents are data |
| Late fees go on being added for a child who has left, until written off. Stop them? | They keep accruing |
| A refund made on the Razorpay dashboard cannot be entered in the ledger. Add a way to record it? | The ledger stays wrong for that receipt |
| A new plan version that changes only due dates reaches existing accounts only after "Propose differences". Move them by itself, or say so on the screen? | Old due dates stay until pressed |
| "Add student" offers this year's sections only, so an April admission for next year outside the admissions desk needs the new year made current first. Offer next year? | As built |
| Invoices to schools are not rounded to the rupee and there is no write-off: a school that pays 5,899 for 5,898.82 is refused. Round invoices, accept a small excess, or leave it? (Ask your accountant.) | Refused; a short payment leaves paise open |
| A financing partner's settlement line whose partner id names one child and admission number another: the partner id wins (FR-FEE-171). Send such lines to review instead? | The partner id wins |
| A WhatsApp send that times out is sent again, so a parent may get the message twice and the school pays twice. Treat it as "outcome unknown" and do not resend, as e-mail does? | It is sent again |
| Late fees are still added for a child who has left, also on instalments that fall due after they left. Should they stop? | Late fees are added as before |
| A hand-recorded loan-company settlement needs one person only (ADR-0063). Should it need a second? | One person |

## Open product questions (no default built)

Wave F14 listed these and the lead built nothing for them, because each needs your decision.
For each, say which way to go; until then SchoolOS stays as described.

| Question | Today | Where |
|---|---|---|
| How should the parent-teacher meeting pack word the attendance summary when the school has no calendar? | Without a school calendar the pack shows days present, absent and leave from the marked days, with no working days and no percentage; the requirement ("only the marked days") does not say whether a percentage of the marked days should be shown | docs/03 §3.15c (FR-PTM-015) |
| Should the owner see the staff register? | The register's read permission (`staff.read`) is held by the principal and the office admin, not the owner, so the owner cannot open it (a system role change, docs/07 matrix) | docs/03 §3.46, `app/authz/roles.yaml` |
| How should a request from a parent or outsider typed into a committee, or from a sponsor who is a private person, be answered? | They have no subject kind in access reports; the privacy contact answers from the register by hand (matching by name is not done, a wrong match would disclose someone else's data) | docs/08 §29 |
| Should operators be able to abandon a school stuck in provisioning? | A failed or stopped provisioning run can only be resumed; there is no operator action to give it up and clear it | docs/16, `POST /platform/tenants/{id}/provisioning:resume` |
| Should a student's Class XI-XII stream appear in their access report? | `students/senior.stream_names_of` exists but nothing calls it: wire it into the access report, or remove it | docs/08 §29 (lead decision D100 list) |
| May the test suite use pytest-xdist to run in parallel? | Not added: it is a new dependency; the full API suite takes about an hour | docs/14 D100 |
| May the newer dev sign-in stub image be downloaded? | `docker-compose.yml` names `mock-oauth2-server:6.1.4`, which is not on the development machine (only 6.0.3); fetching it is a download that needs your yes | `docker-compose.yml` (profile `dev`) |
| Should the grade follow the printed percentage? | The written rule rounds the exact percentage: a card can print 90.5 and carry the grade for 90 | FR-MRK-044, docs/03 §3.83 |
| Should archiving a document take it off the published CBSE disclosure? | The published version stays public until the disclosure is published again | docs/03 §3.89 |
| How is the period billed in which a suspended school came back? | It is not billed by itself | docs/03 §3.90 |
| After a cancelled receipt, does the late fee also cover the days the instalment counted as paid? | Yes | docs/03 §3.89 |
| May a reviewer's edit of a verified answer go live without a second person? | Yes | docs/03 §3.84 |
| Should a role limited to some classes list all staff with e-mail addresses (`GET /users`)? | Yes, with `user.manage` | docs/03 §3.86 |
| Which server runs the virus scanner (ClamAV, about 2 GB of memory)? | Staging and production accept no upload and no generated PDF without one; the dedicated tier has an opt-in service, the shared tier has settings only | docs/pilot/06-pilot-gate-tracker.md (gate 7e) |
| Does our GitHub plan allow required approvals on a private repository? | Without a required reviewer the production job of the shared tier refuses to start | docs/10 §8.2 |
| Should issued certificates, receipts and letters follow the date format the school chose? | They keep DD/MM/YYYY, so a reprint is identical | docs/03 §3.107 |
| May a restricted file shared only with the role "class teacher" open for class teachers again? | No: it must be shared with their class | docs/03 §3.93 |
| Should a phone that was locked for 15 minutes keep a teacher's unsent marks and attendance? | No: the idle time-out and signing out delete them, on every device | ADR-0078 rule 3, docs/03 §3.112 |
| May typed remarks and progress card texts be kept on the device until they are saved? | No: they are lost when Android closes the tab | ADR-0078, docs/03 §3.112 |
| Should a credit from a lowered fee be set off against the next term by itself? | No: the family gets a refund or the accountant adjusts two lines | docs/03 §3.111 |
| Should the terms after a child's leaving date be taken off in one step, and no late fee be added to them? | Each line is lowered by request and approval | docs/03 §3.111 |
| How are roll numbers given after a promotion (by name, by admission number, girls first)? | They are empty and typed one by one | docs/03 §3.110 |
| Does a school that comes back pay the one-time fee again? | It is on the draft; the operator can take the line off (ADR-0038 says once per subscription) | docs/03 §3.113 |
| How is a part-paid invoice written off? | It cannot be voided and stays overdue | docs/03 §3.113 |
| May one UPI or bank reference be on several receipts of one family payment? | No (ADR-0042): the clerk records one bank transfer; matching one bank credit to several family receipts stays by hand | docs/03 §3.128 |
| Should office clerks find a child by a caller's phone number? | No: it needs `student.read_sensitive`, which clerks do not have, though they take the calls | docs/03 §3.132 |
| Should SchoolOS keep a child's photograph (certificates, hall tickets)? | No photo is stored; certificates leave a box to paste one | docs/03 §3.126, §3.127 |
| How should a school with two boards or two mediums in one class be set up? | Two mediums are section names; two boards side by side would mix in promotions | docs/03 §3.131 |
| Is the land certificate an item of the CBSE disclosure? | Not in our format v2; CBSE's 2021 manual lists it. The newer circular has to be read first | docs/03 §3.131 |
| May Google's Gemini models be used pay-per-use in Mumbai? | Assumed (ADR-0033). Google's pages list the 3.5 Flash models there only as reserved capacity: ask Google for a written answer before promising AI to a paying school | docs/research/2026-12-digital-office |

## Older proposals without a D-number

These were written before lead decisions were numbered. They are marked differently in docs/03
and still wait for confirmation:

- *(Proposed from the roadmap scope; PO to confirm.)*: certificates and registers (§3.14),
  circulars, tasks and parent notices (§3.14a), student timeline and early warning (§3.15), the
  Tally connector (§3.16).
- *(Proposed; PO to confirm.)*: certificates and registers (§3.14).
- *(As built; PO to confirm.)*: imports (§3.4) and documents (§3.7).
