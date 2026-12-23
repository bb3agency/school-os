# Deep audit, December 2026 (D117): the ledger

Five waves of bug hunting with several agents in parallel. Each wave reads this file first, does not
report a false alarm again, does not report a fixed bug again, and hunts where this file says nobody
has looked yet.

| Field | Value |
|---|---|
| Base | `main` at 3d03970c (wave V1, D116); migration head 0158_v1_trial_reminders |
| Branch | `claude/deep-audit-2026-12` |
| Requirements | docs/03 §3.154 (wave 1) to §3.158 (wave 5), ids FR-DDA-101.., 201.., 301.., 401.., 501.. |
| Data | Synthetic only (`make seed-synthetic`, `make seed-demo`) |

## The owner's instructions during the run (2026-12-22)

- Commit every wave; **do not push** until the owner says so. (One push at the start was refused
  with 403, before this instruction.)
- Use several agents in parallel in every wave.
- Five waves are enough. (The owner first asked for five more after them, then withdrew that on
  the same day.)

## Where this code has been audited before

Do not report these again; read the part for your area before you start.

- `docs/security/audit-2026-10-*.md` and `audit-2026-11-08-*.md`, `audit-2026-11-09-*.md`
  (about 35 reports; each has a "Verified clean" and an "Outside my area" list).
- docs/14 rows D96 to D116: waves Q1 to Q5, A1, A2, P1, R1, B1, Y1, N1, V1.
- docs/03 §3.133 to §3.149 (wave Q5, D115: 17 agents, FR-QA5-001..254) and §3.150 to §3.153
  (wave V1, D116).

## Not bugs, whatever they look like

- A behaviour an ADR, a D row, an owner decision or a requirement calls intended.
- The "Open product questions" in `docs/decisions-to-confirm.md` (the owner's, build nothing).
- FR-QA5-011: access that comes back when an expired time-limited role is removed. Leave it.
- Telugu hidden behind `SOS_TELUGU_ENABLED` (ADR-0036); no parent portal or parent writes
  (ADR-0046); own accounts and sign-in (ADR-0080); docs/14 D2, D10, D16 and A-10.
- No new modules, menu items or redesign (D114).

## The machine this audit runs on

A cloud container: 4 CPUs, 15 GB, Docker 29, uv 0.12.19, Node 22, Chromium 1243. Do not set
`SOS_PDF_BROWSER`: the PDF tests find Chromium without it, and setting it makes 26 to 38 settings
tests fail (the setting is refused in staging and production, which those tests simulate). GitHub
Actions does not start on this repository (billing), so every check is run here.

## Waves

## Wave 1: breadth (8 areas)

Fixed: 46 rows, FR-DDA-101..194 in docs/03 §3.154 (101..106 students and records, 113..117 fees,
125..128 exams and year end, 137..138 privacy and setup, 149..157 billing, 161..167 admissions,
tasks and staff, 173..175 Ask and documents, 185..194 web shell and printing; 193 is the gap of
104, found twice). No migration. One contract change (`GET /brief/today` fees gains
`earlier_years_overdue`, `taken_back`).

| Class | Ids |
|---|---|
| Money or an official record wrong or impossible to correct | 106, 115, 149, 150, 151 |
| Text or figure that says something untrue or unexplained | 113, 114, 117, 137, 152..157, 162, 173, 175, 190 |
| Out of date or changed behind the person's back | 105, 125, 126 |
| Typed work lost or carried to the wrong place | 103, 104, 127, 185 (menu), 192..194 |
| Retry after a lost answer | 187..189 |
| Reminder or task that reaches nobody or the wrong count | 116, 161, 164..167 |
| Speed | 101, 128 |
| Other | 102, 138, 163, 174, 186, 191 |

### Seen and not fixed (with where)

- Money: a bounced cheque with a live refund cannot be recorded (`fees/approvals.py`
  `request_cancellation`); AI overage is never billed after a suspension, a bundle removal or a
  closure; `usage.collect_daily` never back-fills a missed night; `roll_periods` is one transaction;
  the family counter has no Autopay warning (`FamilyCounter.tsx`); `followups.promise_status` with a
  refunded payment is untested.
- People leaving: tasks stay in their name (now told to `task.manage`, FR-DDA-165); committee hints
  count removed staff (`compliance/committees.py` `_seats`); `update_section` accepts a removed
  class teacher from a stale page.
- Screens: admissions board has no year picker (`BoardScreen.tsx`); task group counts are of the
  loaded page (`TasksScreen.tsx:458`); Ask "Retry" after a failed edit drops `regenerateOf`
  (`ChatScreen.tsx`); long forms without a leave warning (change request, certificate issue,
  admissions enquiry and register, breach, consent, committee); creates without an Idempotency-Key
  (support ticket among them); operator menu offers everything when operator `/me` fails.
- Data: no per-document "Ask cannot read this" status; eligibility uses the current section's
  calendar and is N+1 per section (about 1 s); unlinked free-text marks are left off cards with no
  warning; `platform/audit_view.to_csv` has no BOM; `GET /users` is N+1 (0.3 s for 120 staff).

### False alarms (do not report again)

- `GET /fees/status` refusing `fee.addon.read`, `payments.configure` or `tally.configure`: no role
  holds only those.
- Excel dropping a leading zero of an Aadhaar last-4 becomes a row error; a duplicate certificate
  keeps the old name (FR-CERT-007); a cancelled TC leaves the child "left" (FR-CERT-008).
- Grade rounding and year-end "% marks" differ from the card by design (FR-MRK-044, FR-YRE-003).
- Scopes keyed to last year's sections; an earlier consent form version still counting
  (FR-DPDP-024); idle sign-out dropping unsent attendance (FR-ATT-032).
- PTM date moved after invitations re-invites correctly; reminder bookkeeping resets on corrected
  certificates, verifications and policies; a student's access report lists wellbeing referrals
  (FR-WEL-037).
- 375 px walk of the teacher and office menus: no sideways scroll; public pages 404 on the dev stack
  only because no public base URL is set.

### Checked and found sound

Certificate approval and TC inputs; correction submit; import date reading; fee register and DCB
arithmetic, day close lock, duplicate UTR, family payment locking; marks save and locks; report card
remarks lock; invoice numbering, payments, reversal, dunning; outbox, job retries and per-school
isolation of beat jobs; export purge and legal hold; Ask answer-cache conditions; people, roles,
years, privacy requests, audit date ranges in IST; double submit on the counter and student forms.

### Methods that worked

Timing with stored findings present; following a link from a half-typed form; "what can never be
changed again after cancel and redo"; comparing paired guards (cancel refuses a refund, did refund
refuse a cancel?); comparing two screens' source for one figure; walking one school through time;
asking of each reminder "who gets it when the owner has left"; asking of each AI tool "what does the
model see when the list is cut"; print-media emulation. Running a whole folder of tests (shared
data) found FR-DDA-117. Re-reading sign-in, session and messaging code found nothing again.

### Where nobody has looked yet (after wave 1)

Insights engine; promotion, completion and new-section flows; admissions with next year set up (the
demo school has none); Tally edge agent; sponsors and financing screens; UPI, bank matching,
webhooks, online reconciliation; breach, legal hold, break-glass, readiness, tenant export;
operators, provisioning, support, incidents, fleet, flags, `app.release`, offboarding; operator
console in a browser; accounts and principal pages at 375 px; keyboard-only 1366×768 walk; server
PDFs; task and circular lists above one page.

### Wave 2 targets

The second day and the seams: undo, cancel, reprint, re-issue, revert and another approver; next
academic year; people and children leaving, across modules; every wave 1 fix read again by someone
who did not write it.

## Wave 2: the second day and the seams (6 agents)

Fixed: 39 rows, FR-DDA-201..269 in docs/03 §3.155 (201..205 records, 213..220 fees, 225..229
control plane, 237..244 year turn, 250..253 leaving, 261..269 screens and Ask). No migration, no
contract change. Two agents found the Autopay-after-leaving bug separately (216 and 249); one fix
is kept, the stricter one, and 249 is not a row. Wave 1 fixes found incomplete and completed: 106
(204), 116 (217), 126 (241, a regression), 138 (202), 156 (227, 228), 167 (253), the unsaved-changes
guard (261). The others read again held.

| Class | Ids |
|---|---|
| Money taken, charged or given back wrongly | 213, 214, 215, 216, 218, 219 |
| An official paper or register wrong or empty | 204, 237, 241, 244, 243 |
| Typed work lost | 240, 261, 262, 265, 267, 268, 269 |
| A dead end: a step that cannot be repeated or undone | 201, 203, 205, 225, 229, 238, 239 |
| One failure stops everybody | 226 |
| Somebody who left still reached, counted or relied on | 250, 251, 252 |
| Text or figure that says something untrue | 217, 220, 227, 228, 242, 253, 263, 264, 266 |
| Other | 202 |

### Seen and not fixed

- Money: a refund made on the Razorpay dashboard cannot be entered (`fees/online.py`
  `apply_refund`); late fees accrue on leavers; a waiting negative plan change approved after a
  concession can still leave a credit (`approve_adjustment`, not reproduced); no move to another
  class's or category's plan; `followup_repository.paid_between` counts a refunded receipt.
- Year turn: hall tickets, seating lists and PTM sheets of a finished year are empty after the
  promotion; undo does not look at attendance or fee accounts made in the new year; the day view of
  attendance is current-year only (FR-ATT-089).
- Operators: an offboarding school pulls no incident notice (`breach_tasks.TENANT_STATUSES`); a
  provisioning that failed for good cannot be abandoned; reactivating mid-period leaves no draft;
  a group-billed school can show "Amount due ₹0.00" beside an overdue banner.
- Screens: settings forms with a save bar have no leave warning (`useFormDirty`); support and Ask
  memory boxes are wiped by `reset()` when a second message is typed while sending; several lists
  keep no filter in the address.
- Records: a pending duplicate of a cancelled certificate stays in the approval queue; a correction
  past `expires_at` blocks a new one for up to a day.

### Seen in the test run

Twenty tests of `tests/security/test_authz_matrix.py` (export downloads) fail in shard 2 both on
`main` and on this branch, and pass when run alone: building an export runs the data checks, and
with the large school the shard has built up by then, the worker's transaction sits idle past the
30 s limit while Python works (`IdleInTransactionSessionTimeout`, `dq/engine.py` `execute`), under
coverage on a loaded 4-CPU machine. Whether a real large school can meet this is wave 3's to
measure.

### False alarms (do not report again)

Money cancelled or refunded after a day close (dated the day of the decision); late online money on
a closed day (next open day); a cancelled receipt's reprint; consent and APAAR lists of leavers;
admit into next year's section; TC in the holidays after promotion; UDISE+ progression after
promotion; `audit_view.to_csv` without a BOM (all ASCII); "Remove AI bundle" redrafting (the
dialog says so).

### Methods that worked

Walking one school through time (new version, apply again; raise then concede; concede then lower;
child leaves, then the plan changes); asking what each "current year" reader shows between the
promotion and the first day; for every automatic action on money or messages, asking whether it
looks at the child's status; "what if the person types while the request is in flight"; following
the words of an error ("upload it again") back to the API; re-running wave 1's rules on data made
before them. Reading long service files top to bottom found nothing.

### Where nobody has looked yet (after wave 2)

Tally connector and edge agent; financing and sponsor receipts after cancellation; DCB and period
reports with plan-change adjustments; dedicated-tier provisioning and host scripts; operator
screens in a browser; privacy access-report re-release and export expiry; consent and APAAR
withdrawal then re-grant; fees of last year across the year turn; circulars and notices naming last
year's sections; attendance shortage letters and exports of a past year; a real browser check of
the Back and in-page link guard.

### Wave 3 targets

One agent per class of bug across the whole code: two people at once, double press and jobs that
die half way; money and rounding; days, months and years (IST, financial year, 29 February); the
wrong child, section, school or scope; list, count, filter, export and print disagreeing; a button
a role sees and is refused, or the reverse; text that says something untrue.

## Wave 3: one hunter per class of bug (7 agents)

Fixed: 35 rows, in docs/03 §3.156 (301 two at once, 313..318 money and rounding, 325..331 dates,
337 wrong child, 349..354 lists and totals, 361..366 offered then refused, 373..380 untrue text).
34 are product bugs; 329 is tests that would have started failing by the calendar. No migration.
Contract: two additions only (`MeOut.scoped_permissions`, `AccountSummary.more_matches`).

| Class | Ids |
|---|---|
| One person's long job stops everybody else saving | 301 |
| A row, payment or search result that can reach the wrong child | 337, 352 |
| A list or total cut short without saying so | 349, 350, 351, 353, 354 |
| A figure wrong or misleading | 313, 314, 315, 316, 317, 318 |
| A day or year wrong | 325, 326, 327, 328, 330, 331 (329: tests) |
| Offered, then refused | 361, 362, 363, 364, 365, 366 |
| Text that says something untrue | 373, 374, 375, 376, 377, 378, 379, 380 |

The serious ones: 301 (an import of 2,000 rows locked the school's audit chain for over a minute;
every receipt and attendance save failed meanwhile), 337, 349, 352, 373 (tickets on a school's
own server were read by nobody), 374 (a failed load read as "there are no classes", inviting
"Whole school").

### Seen and not fixed

- Jobs: the daily insights run can hold the audit chain when it raises hundreds of flags
  (`insights/service.py` `evaluate`; `audit.deferred` would apply); a data check overlapping a
  write can store findings from older values (`dq/engine.py` `execute`, not reproduced); a very
  large register batch can pass the task time limit and waits for redelivery.
- Money: platform ARR is the rounded month x 12 (intended, docs/16).
- Lists: `compliance/checks.py` `register_page` takes the newest 1,000 entries before filtering by
  date; break-glass "open" and "waiting" alerts are counted from the filtered rows; several lists
  stop at 200 without a notice (sponsor payments and sponsorships, pending approvals, financed
  payments, UDISE corrections, contact changes).
- Roles: readiness and APAAR board section lists and `messaging/data.ts`
  `reachesSectionsOnly` do not handle a person with two roles (not verified).
- Text: many messages say "Settings > ..." though no menu has that name; many "{count} things"
  strings still have no singular.
- Dates: `platform/deletion_certificate.py` retention dates are UTC days; a few operator and
  greeting times use UTC or the PC clock.
- Wrong child: the legal-hold dialog keeps its picked student after closing; a board-marks message
  can stay after switching section.

### The export test failures, measured

On about 2,500 students without coverage, the longest pause inside an export or data check
transaction was 2.4 s (limit 30 s), and a whole export took up to 29 s. The 20 matrix failures
need coverage and load together (or the test world's look-alike records, not checked). No product
change.

### False alarms (do not report again)

Fee decisions pressed twice (row locks and `pending` checks); two data checks at once; grade from
a rounded percentage (FR-MRK-044); chart shares not adding to 100; UTC month partitions;
certificates' "today" (already IST); table "select all" (page only, cleared on paging); dues
"remind all" and payment links (send the shown rows); audit CSV (carries the filters); "not
requester ... expires by itself"; "messages are queued"; the offboarding and support timers named
in text (the jobs exist).

### Methods that worked

During one long job, doing another person's save with a short statement timeout; listing every
loop that writes audit events; dividing-then-multiplying in TypeScript and ratios known to
misbehave; moving the clock; comparing two readers of the same data; every `limit`/`cursor` route
against its web caller; `.length` used as a count over paged data; every place that turns a roll
number into a student; a syntax-tree list of every link and write call with the conditions around
it; every English string listed and searched for promises; consumers of one loading hook that
ignore `failed`. Found nothing: searching for `date.today()`, read-then-update scans, query keys.

### Where nobody has looked yet (after wave 3)

Autopay when the worker dies between the provider call and the save; billing jobs overlapping a
manual run; two workers sending messages; knowledge ingest killed half way; money cells in Excel;
long amounts on 80 mm receipts; printed registers and hall tickets row by row against their
screens; parent pages; operator console buttons per operator role; support sessions; links into
switched-off modules; PDFs and e-mail texts line by line; the edge agent; Playwright.

### Wave 4 targets

Adversaries, each against our own local copy only: a curious teacher and another school's ids; a
dishonest clerk with money and records; a stolen or half-signed-in session; hostile uploads and
text; webhooks replayed, forged and out of order; the database, Valkey, file store or AI slow or
down; a school with 2,000 students, an empty school, very long names and withdrawn students;
migrations up and down on filled data.

## Wave 4: adversaries and hard conditions (7 agents)

Fixed: 22 rows, in docs/03 §3.157 (401 access, 413..414 the second person, 425..426 sessions,
437..441 files and text, 449..450 outside callers, 461..465 services down, 473..477 edges of
scale). Migration `0159_w4e_handle_reuse` (FR-DDA-449; its downgrade is refused once a revoked
key is in use again). The downgrade of `0093` was corrected (FR-DDA-474) using the documented
row-security exception of the migration lint rule, which asks for a code owner's review.
Contract: `BroadcastOut.estimated_cost_inr` may be null, `ChangeRequestOut.evidence_version` added.

| Class | Ids |
|---|---|
| One person could be both sides of an approval | 413, 414 |
| Somebody sees more than their part of the school | 401, 475 |
| Money or messages lost or stuck when something fails | 450, 461, 462 |
| Stuck for good | 449, 440, 464, 474 |
| A wrong answer or value instead of an error | 441, 465 |
| One long job or slow service fails the others | 463, 473 |
| Shared office PC | 425, 426 |
| Files and text | 437, 438, 439 |
| Wording | 476, 477 |

The serious ones: 413 (the office admin could make up, or take over, the accountant who approves
its concessions and refunds), 449 (a disconnected WhatsApp account could never be connected
again), 450 (an online payment whose notice was lost could stay unseen for good), 464 and 465
(Ask said a document did not exist, or could never index a long one).

Findings that are not fixed and concern security or privacy are not written here (the repository
is public); the owner has them from the lead.

### Seen and not fixed

- Money: a held Razorpay event is dropped if the school disconnects first (`fees/online.py`
  `process_events`); a financing settlement recorded by hand needs one person (by design,
  ADR-0063).
- Outside callers: a removed dedicated host keeps its WhatsApp relay account id
  (`platform/whatsapp_relay.py` `activate`); a process killed in the middle of a webhook can make
  the retries count as duplicates (read only).
- Slow services: the web gives up after 30 s while a model call may take 60 s, so report-card
  remark drafts can show "server not responding" (`server/bff/upstream.ts`,
  `knowledge/remark_drafts.py`); a database restart answers 500, not 503.
- Records: an approved identity value names its evidence document, not the version
  (`sis.attribute_values.evidence_document_id`).
- Migrations: the populated migration test seeds no students, fees or attendance, so 220 of 299
  tables are empty when downgrades run.
- Large school: the user list and the change-request memo read people one by one (within limits).

### False alarms (do not report again)

A class teacher's scoped numbers from `GET /messaging/automatic` (documented); C3 circulars are
never indexed; a stale tab after a school switch (writes are refused); interval polls sliding the
idle timeout; formula injection, template injection and Aadhaar masking bypasses in exports and
printed pages (all closed earlier); the 3 MB Meta webhook body; readiness and APAAR section lists
(labels only); receipt and certificate clipping with long names.

### Checked and found sound

Object ids from another school and other sections on the teacher roles' routes; fee approval,
day close, refund and cancellation rules; certificate values and approval; BFF open redirects,
CSRF, token rotation and ending of sessions; upload limits and parsers; Razorpay and Meta
signature checks and event order; parent links and certificate verification; every staff GET
route on an empty school and on 2,500 students (no server error); step-by-step downgrade to the
base and back with three schools of 300 students; the whole security suite (w4-b).

### Methods that worked

Asking who can create or control the second person; asking of every number whether it was counted
for this caller or stored for a wider one; "what releases this?" for every unique key and every
"yesterday only" job; a fault put at the provider object with a 1 s idle limit; listing every
data change in migrations against forced row security; calling real routes with odd labels.

### Where nobody has looked yet (after wave 4)

Attendance correction, marks and year-result confirmation as self-approval paths; APAAR consent
and break-glass approval; platform billing under file-store failure; KMS slow or refusing; real
Excel, LibreOffice and provider behaviour; back/forward cache after sign-out in a real browser.

### Wave 5 targets

Fresh reviewers try to break every fix of waves 1 to 4 without being told why it was made; a
sample of tests is checked to fail without its fix; one more hunt in the three areas with most
bugs (fees and money, screens and typed work, records and certificates); then every full suite.

## Wave 5: convergence (7 agents)

Five agents took the product fixes of waves 1 to 4 by area (money; screens; records; access and
control; learning, AI and schema) from the code alone and tried to break them. Two more took the
leftovers: money redirection settings and the support session, and the export test failures.

**Review verdicts.** No area was left unreviewed. Money: 36 commits, 33 hold (some only read),
1 broken for one case, 2 incomplete. Screens: 69 commits, 59 hold, 2 incomplete, 6 test-only,
2 one-line. Records: 22, 20 hold, 2 incomplete. Access and control: 18, all hold. Learning, AI and
schema: 28, 25 hold, 3 incomplete. Over 90 fixes were taken out again and their tests seen to fail.

**Fixed:** 23 rows in docs/03 §3.158 (501..503, 511..517, 521..523, 541..543, 551..556, 561), one
of them (515) browser coverage only. Also outside the rows: the new privacy request form asks
before it is left (513); public pages no longer load the API client, which FR-DDA-425 had brought
in (found by the web budgets); three tests that passed or failed by chance were repaired (the
change-expiry clock, a generated dotted title in the name matcher property, a letter looked for in
a memory address).

The serious ones: 501 (an earlier fix, FR-DDA-219, let a rearranged fee plan write off what a child
who had left still owed), 551..553 (the school's UPI ID could be changed with no fresh two-step
check, no usable record and nobody told), 541 (a new pending police check hid an adverse one), 521
(consent withdrawal letters printed "[not set]" for what and when).

**The export test failures are explained and closed** (561; this corrects the wave 2 and wave 3
notes above). The authz matrix made about 500 students in one school, all born on one day, so
DQ-008 compared every one with every other inside an open transaction. A school with several
hundred records on one date of birth would have met the same. The checks now keep the transaction
alive while they compute, and the matrix students have birthdays spread over a year. No timeout,
assertion or coverage setting changed.

Findings that are not fixed and concern privacy are not written here (the repository is public);
the owner has them from the lead.

### Seen and not fixed

- Money: late fees are still posted for a child who has left (`fees/late_fees.py`
  `post_for_school`; owner's choice). An increase proposed before a child left can still be
  approved after. A recorded loan-company settlement needs one person (ADR-0063).
- Screens: a support ticket reply typed while the earlier one is being sent is cleared
  (`features/school/SupportScreens.tsx`).
- Sessions: a support session in the same browser takes over when the staff session ends without
  this browser asking (server idle expiry with no tab open; `server/bff/http.ts`
  `readSchoolSession`).
- Access: the lock-out notice tells every `user.manage` holder to unlock, though an office admin
  cannot unlock an accountant (the account screen says so).
- Records: uploading a file equal to an older version of an evidence document reuses that document,
  and the request pins its latest version.
- Learning: report cards of mixed-stream classes XI and XII show an empty line for a subject the
  child does not take unless it is marked optional; the board attendance list of a finished year
  is empty after promotion (both read, not tested).
- Platform: the nightly period roll reports success when one subscription fails (it logs an
  error); issuing a draft invoice and the roll lock two rows in opposite order (read only).

### Checked and found sound

The security, audit, authz, identity and public test folders (10,963 tests) on the merged code;
plan changes and concessions on revised amounts; migrations 0159 and down to 0092 with filled
tables; the eval gates with the in-process adapter; Razorpay connection step-up and history.

### Methods that worked

Reading each fix without its message; taking the fix out and watching the test; asking what a
second person can do between a proposal and its approval; a real browser for Back and in-page
links; counting which test helpers made the shared world.

### Where nobody has looked

A child who leaves and comes back after a new plan version; the family counter with an Autopay
mandate on an earlier year; Tally export after plan changes and sponsor receipts; real Excel,
LibreOffice, payment and messaging providers; real S3 replication; back/forward cache after
sign-out in a real browser.

## After wave 5 (2026-12-23)

- **Owner decision:** a spreadsheet is not refused because of a full Aadhaar number in it; only the
  cells holding one are skipped (docs/03 §3.159, FR-DDA-562..565).
- **Query budget:** the fix FR-DDA-317 had put the day report one statement over its budget
  (NFR-PERF-017). The line's name is now looked up only when a receipt paid a late fee or cheque
  charge; the budget is unchanged.
- **Type check:** `make typecheck` also covers the tests, and six test files of the audit failed it.
- **A test that failed by chance:** about 1 fee-test student in 360 got an admission number of
  letters only, which the search reads as a name. The helper now always puts a digit in it.
