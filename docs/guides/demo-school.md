# Demo school and demo script (sales kit)

| Field | Value |
|---|---|
| Version | 0.5 · 2026-12-04 (FA-12; feature waves F3, F4 and F14; own sign-in, wave I1; walked again, wave Q5) |
| Requirements | FR-DEMO-001..034, FR-DEMO-044..050 ([docs/03 §3.38](../03-TRD.md)); decisions D86, D87, D101 ([decisions-to-confirm](../decisions-to-confirm.md)) |
| Audience | The SchoolOS owner (selling and testing the requirements with schools), association partners who present SchoolOS |
| Data | **Synthetic only** (CLAUDE.md invariant 11). The demo school "Sunrise Synthetic Demo School" and every person in it are made up by the generator. Never show, type or import a real school's data in a demo. |

This kit is for the February to May 2027 buying window (budgets in February and March, decisions
in April and May; [docs/18 §1.9](../18-product-plan-2026-27.md)), when the AP SSC correction window is
also likely to open. It has four parts: how to make the demo school on your laptop, a 10-minute
core walkthrough that follows the product's wedge (check the records before the portals, fix them
with evidence, answer from the school's own records), a 30-minute full tour by role, and a
"requirements walk" for testing what is built with the school in front of you.

## 1. Make the demo school (laptop only)

The demo runs on a developer laptop with the local stack (`make dev-host` or `make dev`). There
is no demo server: a demo on a hosted machine needs an ADR for a new `SOS_ENV` value and the
owner's decision on hosting money (D2), so it is not built (FR-DEMO-015).

| Command | What it does |
|---|---|
| `make seed-demo` | Creates the demo school, or completes it if it exists. Safe to re-run. |
| `make demo-reset` | Deletes the demo school (the same purge as an offboarded school) and creates a fresh copy with the next code (`demo-g2-a`, `demo-g3-a`, ...). Run it on the morning of every demo, so you start from the same state and today's attendance is in. It takes a few minutes: it records a school year of attendance. |
| `make seed-demo DEMO_ARGS="--no-documents"` | Faster: no register-page images, circulars or the demo policy PDF (the Ask, extraction and policy parts of the script then have nothing to show). |

**Ask the school on a laptop.** `make dev-host` runs the API and the worker with
`SOS_KB_ENABLED=true` unless `.env` sets it, and says so in one line when it starts: "Ask the
school is on, with the offline stand-in AI". The stand-in runs on the laptop, needs no internet
and calls no real AI model: its written answer repeats the sentence that has most of the question's words
from the passages it found (at most three), each citing its source, or says it was not found. The four
questions the page suggests are answered from the school's records. To turn Ask off, put `SOS_KB_ENABLED=false` in `.env`.
With `make dev` (everything in containers) put `SOS_KB_ENABLED=true` in `.env` yourself. The demo
seed turns Ask on for the demo school (its AI answers setting and the school's `kb.ask.enabled`
switch; FR-DEMO-044) and queues its documents for indexing. The worker indexes them, so keep
`make dev-host` running for a minute or two after `make demo-reset` before you show Ask.

Both commands refuse to run unless `SOS_ENV` is `local` or `ci`, exactly like
`make seed-synthetic`. They print who can sign in.

### Who signs in

`make dev-host` prints the addresses, the names and the password when everything runs:

- **The password is the same for everybody: `green-mango-tree`.** To use your own, put
  `SOS_DEMO_PASSWORD=...` in `.env` (12 characters or more, and not the word "school") and start
  again. It works only on a laptop: a real deployment refuses to start with it.
- **Staff** sign in at `http://localhost:3000/sign-in` with a name that is the same for every demo
  school, however often you reset it:

| Role | Sign-in name | Why |
|---|---|---|
| Owner | `owner.demo` | Brief, settings, go-live checklist, privacy readiness |
| Principal | `principal.demo` | Approvals (report cards, fee concessions, sponsorships), compliance, eligibility |
| Office admin | `office.demo` | Records, findings, readiness, admissions, PTM, staff register, safety checks |
| Accountant | `accounts.demo` | Fees, dues, sponsors, siblings, promises to pay |
| Exam coordinator | `exams.demo` | Marks, exam schedule and seating, report-card generation, assessment schemes |
| Class teacher of VI-A | `teacher6a.demo` | Attendance, marks, report cards and remarks of one section, policies to read |

Every section has its class teacher: `teacher7a.demo`, `teacher8a.demo`, `teacher10a.demo`,
`teacher12d.demo`, `teachernura.demo` (Nursery A). Also there: `clerk1.demo` to `clerk3.demo`
(office staff), `subject1.demo` to `subject6.demo` (subject teachers) and `auditor.demo`. The
synthetic schools of `make dev-host` use the same names with their own code: `owner.synth-a`,
`teacher6a.synth-b`.

- **SchoolOS operators** (the platform admin panel) sign in at
  `http://localhost:3000/platform/sign-in` with an e-mail address: `operator.owner@example.invalid`,
  `operator.support@example.invalid`, `operator.billing@example.invalid`,
  `operator.engineer@example.invalid`, `operator.viewer@example.invalid`.

These are ordinary accounts on the ordinary sign-in pages. The one difference from a real school: a
right password counts as two-step sign-in, so nobody needs a phone (`SOS_AUTH_LOCAL_MFA=assumed`).
"Confirm it's you" asks for the same password.

Whatever you tried with these people during a demo (a new password, a phone for two-step sign-in, too
many wrong passwords), the names and the password printed here work again after the next start of
`make dev-host`, or after `make seed-demo`. A demo school from an older version of SchoolOS needs no
reset: the next start gives its people these names.

**Show how signing in works in a school.**

| To show | Do this |
|---|---|
| A new colleague | As the office admin open **Users and roles → Add a person**, type a name, choose what they do and select **Add this person**. You get a slip with their sign-in name (it ends in `.demo` here) and a one-time password. Sign in with it in another browser window: they choose their own password and are in. |
| Somebody forgot their password and has no e-mail | Open the person under **Users and roles**, and in the card **Signing in** select **New password**: a new slip, and they are signed out everywhere at once. |
| SchoolOS support looks at a problem | As `operator.support@example.invalid` open **Break-glass requests → Request access** and choose the demo school. As the principal open **Support access → Decide → Approve**. The operator's list now has **Open the school**: read only, with a banner, until the principal ends it. |
| A forgotten password | On the sign-in page select **Forgot your password?** and type `principal.demo`. Nothing is sent from a laptop: every e-mail is a text file in the folder `.data/e-mails` of the project, the newest at the bottom. It is there within about ten seconds. Open it and follow the link. Use a password of your own; the printed one comes back with the next start. |
| Two-step sign-in | Put `SOS_AUTH_LOCAL_MFA=required` in `.env` and restart `make dev-host`. The owner, the principal, the office admin and every operator then set up an authenticator app on their first sign-in, as in a real school. Remove the line to go back. |

### Keep the containers you have

`make dev-host` may download a newer database image and make the container again. On a slow line, or
when you do not want that, use `make dev-host ARGS=--keep-containers`, or put
`SOS_DEV_KEEP_CONTAINERS=1` in `.env` once; `make seed-demo` and `make demo-reset` then do the same.
It uses the containers that already run, downloads nothing, and says which `docker start` command to
run when one is stopped.

### If port 8000 is busy

Another project on the laptop may already use 8000 (an API) or 3000 (a web app). Do not stop it:
SchoolOS moves out of its way by itself.

1. Run `make dev-host` and leave it running. If a port is busy it picks the next free one, saves
   it in `.env` and says so, for example `api :8000 is taken (in use by another program); using
   8001 and saving SOS_API_PORT=8001 in .env`. Every address follows: the sign-in page, the links
   in e-mails, the links between the web app and the API. Nobody's account changes.
2. Sign in at the address it prints at the end.

The chosen ports are kept in `.env`, so the next run uses the same ones. To choose them yourself,
set `SOS_API_PORT` or `SOS_WEB_PORT` in `.env`; `SOS_AUTO_PORTS=0` makes `make dev-host` stop and
name the setting instead of picking. `make dev` (everything in containers) cannot pick ports. The
settings are read only on the laptop; they change nothing in a school's deployment (docs/10 §11
"Local ports").

### If something goes wrong

Every message ends with what to do next. The common ones:

| You see | Do this |
|---|---|
| "Docker Desktop is not running: start it ..." | Start Docker Desktop, wait until it says it is running, then run the same command again. |
| "Docker is not installed or not on PATH" | Install Docker Desktop (a developer job), then run the same command again. |
| "SchoolOS is already running from this folder, in another window" | It is: use the address it names, or press Ctrl-C in that window and start again. |
| "The web app of an earlier start still runs on port ..." | Run the command it names, then start again. |
| "The web app's packages are out of date" | A developer runs `npm ci` in the project folder once, then start again. |
| "This database was last used with a newer version of SchoolOS" | The project folder holds an older version than the one used before. Update the folder; nothing is lost. |
| "... is taken: set SOS_... in .env to a free port" | Another program holds that port. Set the named line in `.env` to the example value it gives, then run the same command again. |
| "not running: Postgres ... Run `docker start ...`" | You keep your containers (see above) and one is stopped. Run the command it names, then the same command again. |
| "The sign-in name or password is not right" for a name of this page | Check the password `make dev-host` printed. Still refused: stop it and start it again (that repairs every made-up account), or run `make demo-reset`. |
| "Too many attempts" | Ten wrong passwords in a row pause that name for a while, as in a real school. Wait the minutes it says, or sign in as someone else. |
| "The database could not be brought up to date" | Check that Docker Desktop is running and run the same command again; if it fails twice, send the lines above it to the developer. |
| "The demo school was not finished: run make demo-reset ..." | Run `make demo-reset`. A half-made demo school, even one stuck in "provisioning" from an earlier failed run, is cleaned up by the reset through the normal offboarding purge (FR-DEMO-039). |
| Ask shows only matching passages and no written answer, or finds nothing | Check that `make dev-host` printed "Ask the school is on" (if not, `.env` sets `SOS_KB_ENABLED`: remove that line or set it to true, then restart). The documents are indexed by the worker: keep `make dev-host` running a minute after `make demo-reset`, then ask again. Documents made while Ask was off are queued again by `make seed-demo` (FR-DEMO-044). |
| "WARNING: PDFs (certificates, report cards, invoices) cannot be printed on this machine" | The browser that prints PDFs is missing for the project's Python (the worker logs `pdf.render_failed`, for example `platform.invoice_pdf.render_failed`). A developer runs `uv run python -m playwright install chromium` once (a download); everything else works without it (FR-DEMO-042). |

### What the demo school contains

| Area | What is there | Where to show it |
|---|---|---|
| School | "Sunrise Synthetic Demo School", boards AP State Board (BSEAP) and CBSE; Nursery to X follow the State Board and XI-XII CBSE (class -> board map); the school year of the day you make it and the year before | Settings → School, Settings → Structure |
| Staff and logins | One person for every role, a class teacher for each of the 54 sections, all with a sign-in name ending in `.demo` and an `.example.invalid` e-mail | Users and roles |
| Staff register | Nine staff, four with a login and five without (driver, bus attendant, ayah, security guard, a cook who left); police and psychometric verifications in every state; three trainings with attendance | Staff register, Staff safety, Trainings |
| Students | 400 students with guardians, enrolments, the admission register, Aadhaar-as-printed, UDISE+ and board values; a known share of mismatches planted (spellings, initials, date of birth, missing fields) | Students, Findings |
| Findings and readiness | One full data-quality run; the AP SSC 2027 and APAAR readiness columns; verification slips given to four parents; two UDISE+ correction requests "sent" 20 days ago (overdue) | Findings → Readiness → Follow-ups, UDISE+ to-do |
| Admissions | Ten enquiries for 2026-27 at every open stage and one closed as lost, with follow-ups overdue, due today and upcoming; no phone numbers | Admissions (list and board) |
| Daily attendance | Every working day of the year up to today, for every section except four that have not marked today (VI-A, VII-B, IX-C, XII-D); a few children absent often (some below 75 %, some close to it) and absent for the last three days; mark VI-A live | Attendance, Flags, Board attendance |
| Board attendance (CBSE XII) | The 75 % list for Class XII (cannot reach by the cut-off, below now, close to the line); two "below the threshold" letters already handed to families | Board attendance, Letters to parents |
| Exams and marks | "Unit test 1 (demo)" (complete, tagged FA1 and locked) and "Quarterly exam (demo)" for VI to X; a "Half-yearly exam (synthetic)" in December (once it is over its marks are in, except two sections and one paper of VI-A; until then the quarterly exam is the unfinished one) with a date sheet for VI-X, three rooms and a draft seating plan for its first session | Marks, Entry progress, Exam schedule |
| Subjects | The board's default subjects for VI-X; the unit-test marks of VI-VIII are linked to them, IX and X still have free-text subject names to link live | Settings → Structure → Subjects |
| Report cards | VI-X follow the AP State Board CCE scheme; VI-A's Term 1 cards are approved (PDFs render in the worker); VII-A's wait for the principal's approval; VIII-A has none yet | Report cards (choose the section) |
| Remark drafts | Phrase-bank drafts (never AI in the demo) saved for every child of VI-A and half of VII-A; VIII-A is left to draft live | Report cards → Remarks |
| Progress cards (HPC) | Formats chosen for I-VIII; the first section's Term 1 teacher domain keyed in and its batch waiting for approval | Progress cards (HPC) |
| Year-end results | Proposed from the marks; nothing is confirmed | Year-end (principal) |
| Early-warning flags | Raised by the rules from low and falling marks and from the attendance | Flags (principal, class teacher) |
| PTM | "Term 1 parent-teacher meeting (demo)" for the Class X sections on the first working Saturday at least a week ahead, 09:30-12:30, a 10-minute slot for every child | Parent-teacher meetings |
| Certificates and TC | Two bonafide and one study certificate issued; four TC requests from Class X (two overdue, one in preparation) | Certificates, TC requests |
| Compliance certificates | Building safety (valid), fire NOC (expires in 3 weeks), water safety (expired), trust registration (no expiry); every number says DEMO | Compliance |
| Safety checks | A fire drill 150 days ago (overdue), a disaster drill and an electrical check in time, a fire equipment check that needs action | Compliance → Checks |
| Policies | "Use of AI tools by staff (demo)", sent to the office, accountant and teachers to acknowledge (0 read) | Compliance → Policies; Policies to read (class teacher) |
| Committees | A School Safety Committee with a recent meeting, minutes and an action point; a PTA whose meeting is overdue | Compliance → Committees |
| Fees | Class X plan (two terms), payments through the year with their days closed, receipts, one cancelled, one part refunded; six Class X students owe 2025-26 Class IX fees; transport bands and a robotics club fee | Fees, Dues, Add-ons |
| Family, siblings and sponsors | Two Class X children share a guardian; the sibling rule (10 % of tuition from the second child) and the second child's concession waiting for approval; "Synthetic Alumni Trust (demo)" sponsoring half of one child's fees (approved) | Collect → Family, Siblings, Sponsors, Fee approvals |
| Corrections and tasks | Two dates of birth under correction: one approved, one waiting for the principal. A task each for the office (late), the accountant, the exam coordinator and VI-A's teacher | Correction requests, Tasks |
| Fee follow-ups | A promise due in five days, a broken promise and a hardship pause | Promises to pay, the account's follow-up log |
| School calendar | Sundays and second Saturdays off, Dasara and Sankranti holidays, Independence Day, Christmas Day, Republic Day, one extra working day (demo dates, not an official calendar) | Settings → Structure → Calendar |
| CBSE disclosure | A draft with a few fictional values; nothing published | Settings → Disclosure |
| Weekly brief | Last week's management brief | Brief (owner, principal) |
| Go-live checklist | Counted live: most steps done, the open blockers and a few steps to do | Go-live checklist |
| Ask the school | On for the demo school: AI answers on (Settings) and the school's `kb.ask.enabled` switch on; the circulars, register pages and the AI policy indexed by the worker. On a laptop the answers come from the offline stand-in (see "Ask the school on a laptop") | Ask (principal) |
| Switched off | WhatsApp is never connected; the wellbeing referral register stays off; Telugu stays off | Settings |

## 2. The 10-minute core walkthrough

Start with `make demo-reset`, open the browser at 1366×768 or larger, and sign in as the office
admin. Say once, at the start: "Everything you see is made-up sample data."

| Minute | Show | Say (in your own words) |
|---|---|---|
| 0-1 | **Home** as the office admin | The office enters a student once; SchoolOS checks it against the other sources before any portal deadline. About 15 blocking problems, the work waiting. |
| 1-2 | **Imports** | Schools start from the spreadsheet they already have; an import can be undone for 24 hours. (Show the screen; do not upload a real file.) |
| 2-4 | **Checks and submissions → Board readiness** (AP SSC 2027) | Which Class X students are ready for the board portal and which are not, and why. Open one student: the register says one spelling, Aadhaar-as-printed another. |
| 4-5 | **Follow-ups** and **UDISE+ to-do** | Who must fix it: the parent (Aadhaar update) or the MEO (UDISE+). Slips already given; the two UDISE+ requests are overdue after 14 days. Print a parent slip. |
| 5-6 | **A change with evidence** | Correct a field only through a change request with an evidence document; another person approves it. SchoolOS never auto-corrects an official record. (Do it live with a synthetic student.) |
| 6-7 | **Ask the school** (sign in as principal) | Ask about a circular, for example "When are the half-yearly exams?": the answer cites the passages it used, each with a source chip that opens the document, or says it was not found in school records. Ask about something that is not in the documents to show "not found". Say that on a laptop the wording comes from an offline stand-in, not the real AI model, which the school's own deployment uses. |
| 7-8 | **Fees → Dues** (sign in as accountant) | This year's dues, earlier-year dues first at the counter, transport bands, maker-checker for cancellations, refunds and concessions. The school is always the merchant; SchoolOS never holds money. |
| 8-9 | **School admin → Compliance certificates** and **CBSE disclosure** | The fire NOC expires in three weeks and the reminder goes to its owner; the expired water certificate warns before the CBSE disclosure is published; the fire drill is overdue. |
| 9-10 | **Weekly brief** (sign in as owner) and **Go-live checklist** | What management reads every Monday: counts only, no student names. What is left before the school runs on SchoolOS. Close with the pricing page and "a demonstration on your own sample sheet". |

## 3. The 30-minute full tour by role

Use it when the school wants to see its own people's day. Each block is about five minutes; skip
the ones that do not apply to that school.

| Role and minutes | Screens, in order | What to do live |
|---|---|---|
| Office admin (0-7) | Home → Students → Check before submitting → Board readiness → Follow-ups → UDISE+ to-do → Admissions (list, board) → Certificates → TC requests | Move an enquiry to "visit booked"; issue a bonafide certificate; mark a TC request "in preparation". |
| Office admin, records of people (7-10) | Staff register → Staff safety → Trainings → Compliance → Checks → Committees → Parent-teacher meetings | Log a fire drill done today (the overdue warning clears); open the PTM and show the slots and the section pack. |
| Class teacher of VI-A (10-14) | Attendance (choose VI-A, today) → Marks → Report cards (VI-A) → Flags → Policies to read | Mark today's attendance; open the approved report cards; read and confirm the AI policy. Then sign in as VIII-A's teacher (`teacher8a.demo`) and draft remarks from the phrase bank. |
| Exam coordinator (14-18) | Marks → Entry progress → Settings → Subjects (link IX/X free-text subjects) → Report cards → Assessment schemes → Exam schedule → Half-yearly exam → Rooms → seating plan | Generate VIII-A's report cards (lock "Unit test 1" is already done); print hall tickets and door lists from the seating plan. |
| Principal (18-24) | Report cards (VII-A) → Fee approvals → Board attendance → Letters to parents → Progress cards (HPC) → Year-end → Flags → Compliance → Policies → Ask | Approve VII-A's report cards; approve the sibling concession (fresh sign-in); confirm a few year-end results; approve the HPC batch; ask about a circular and open a source chip. |
| Accountant (24-28) | Fees → Dues → Collect (the family of two) → Add-ons → Sponsors → Siblings → Promises to pay → Receipts → Reports | Take a part payment at the counter; record a call with a promise to pay. |
| Owner (28-30) | Brief → Go-live checklist → Settings → Users → Privacy readiness → Billing | Show that the owner sees counts, never student lists in the brief. |

## 4. Requirements walk (test what is built with the school)

Walk the school through each module it cares about and ask the question in the third column.
Write down the answer against the D-number; the owner confirms decisions with the product owner
(docs/decisions-to-confirm.md). Nothing here is a promise of a change.

| Module | Where in the demo | Ask the school to confirm | docs/03 · decision |
|---|---|---|---|
| Student record and sources | Students → a student → sources | Which sources you keep today (register, Aadhaar copy, UDISE+, board registration); who may change identity fields | §3.3 · D87 |
| Import and onboarding | Imports; Go-live checklist | The spreadsheet you have; is 24 hours to undo an import enough | §3.4, §3.59 · D84, D93-D, D99 |
| Data-quality checks | Check before submitting, its button What SchoolOS checks | Which mismatches block you at the portals; initials and spelling rules | §3.5 · D86 |
| Board readiness and follow-ups | Board readiness → Follow-ups | Who fixes what (parent, MEO, school); 14 days before "overdue" | §3.30, §3.34 · D84, D85 |
| UDISE+ corrections and to-do | UDISE+ to-do, corrections | Your MEO's letter format; what you repeat in the UDISE+ Student Module | §3.34, §3.35 · D85 |
| Change requests with evidence | Change requests | Who approves identity changes; what evidence you accept | §3.6 |
| Ask the school | Ask (principal) | Which questions you ask most; whether AI answers on your own records are acceptable | §3.8, §3.25, §3.39 · D86 |
| Daily attendance | Attendance (class teacher) | Who marks attendance and when; leave vs absent | §3.15 · D84, D86, D87, D95 |
| Board attendance and shortage letters | Board attendance, Letters to parents | Your counting window and cut-off; the letter wording; who signs | §3.52, §3.57 · D92, D93 |
| Marks, exams and completeness | Marks, Entry progress | Your exam names and subjects; when marks are locked | §3.15 · D88 |
| Assessment schemes and report cards | Report cards, Assessment schemes | Your CCE/CBSE weights, grade bands and report-card layout; principal approval | §3.15 · D89 |
| Remark drafts | Report cards → Remarks | Phrase bank wording; whether teachers may use AI drafts at all | §3.15a · D90 |
| Holistic progress cards | Progress cards (HPC) | Which HPC format your board asks for; who keys in from paper | §3.15b · D90 |
| Exam schedule, seating, hall tickets | Exam schedule → exam → seating plan | Sessions per day, room layouts, who invigilates | §3.60 · D93 |
| Year-end results | Year-end | Promotion rules; who confirms | §3.33 |
| Early-warning flags | Flags | Which signals are useful; who follows up (child safety and education only) | §3.15 · D86 |
| PTM | Parent-teacher meetings | Slot length; whether parents book (they do not, today) | §3.15c · D90 |
| Admissions desk | Admissions | Your enquiry stages; seats per class; one WhatsApp confirmation | §3.45 · D89 |
| Certificates and TC requests | Certificates, TC requests | Your TC format; 7 days before a request is overdue | §3.14, §3.19 · D86 |
| Staff register and safety register | Staff register, Staff safety, Trainings | Which verifications you keep; trainings you must log | §3.46 · D91 |
| Compliance certificates | Compliance | Which certificates you hold and their renewal owners | §3.37 · D85 |
| Safety checks and policies | Compliance → Checks, Policies | Drill frequencies; policies staff must read | §3.37.1 · D86 |
| Committees | Compliance → Committees | Which committees you run and how often they meet | §3.47 · D91 |
| CBSE disclosure | Settings → Disclosure | The Appendix IX items you publish today | §3.28 · D84 |
| Fees, receipts and dues | Fees, Collect, Dues, Receipts | Fee heads and instalments; cancellation and refund approvals | §3.20 · D85 |
| Add-on fees | Fees → Add-ons | Transport bands, hostel, activities | §3.20b |
| Family counter | Collect → Family | How siblings pay at the counter | §3.20f · D86 |
| Sibling concessions | Fees → Siblings, Fee approvals | Your sibling rule; who approves | §3.53 · D92-C |
| Sponsors and scheme payers | Fees → Sponsors | Trusts, CSR or alumni who pay; their statements | §3.48 · D91 |
| Fee follow-ups | Promises to pay | Calls, promises and pauses you note today; how long to keep them | §3.56 · D93-A |
| Weekly brief | Brief | What management wants every Monday | §3.36 · D85 |
| WhatsApp messages (switched off) | Settings → WhatsApp, join slips | Whether you would connect your own number (the school is the sender) | §3.22 |
| DPDP pack | Privacy readiness, Settings → Privacy | Your privacy contact; notices at admission | §3.27 |

## 5. Rules for presenters

- Never type, upload or photograph real student data, not even "just to show". If a prospect
  offers a real sheet, decline and offer a pilot with a signed data processing agreement.
- Do not promise prices, dates or features beyond the public pricing and features pages. Plans
  and prices are in the web catalogue (`apps/web/src/features/marketing/catalogue.ts`) and on
  `/pricing`; quote only what those pages say.
- Do not connect a real WhatsApp number or a personal AI account to the demo.
- Run `make demo-reset` after the demo, so the next one starts clean.

## 6. For developers: the live walk

`apps/web/e2e/demo-live.spec.ts` signs in to the real local stack as each role above, opens
every screen this kit names and saves one screenshot per screen to `.data/demo-screens`
(git-ignored), for the pitch deck. It is skipped unless `DEMO_LIVE=1`:

```bash
cd apps/web
DEMO_LIVE=1 E2E_BASE_URL=http://localhost:3000 \
  npx playwright test e2e/demo-live.spec.ts --project=chromium --workers=1 --reporter=line
```

It fails on a server error, a failed BFF call or an error message on a page (FR-DEMO-034).

The same file also makes real changes through the screens, as the role that makes them in a
school (wave Q4): the office admin adds a student, raises a correction with an uploaded evidence
file (the real presigned upload to the local file store), prepares a TC and records an admissions
enquiry; the principal approves the correction and the TC (with "Confirm it's you" and the
password), confirms a year-end result and approves VII-A's report cards; the
class teacher of VI-A marks today's attendance and enters marks; the exam coordinator locks the
quarterly exam; the accountant takes a payment and asks to cancel that receipt; the owner reads
the brief. After each step it checks what the worker should have done (the requester's
notification, the certificate's PDF). Every name it types carries a stamp, so it can run again,
but run `make demo-reset` first for a clean walk (a second walk skips the exam lock). Set
`DEMO_PDFS=0` when the worker cannot print PDFs (the warning in "If something goes wrong"): only
the PDF checks are skipped.
`apps/web/e2e/sign-in-live.spec.ts` walks everything about signing in on the same stack, the rows of
"Show how signing in works" included (FR-DEMO-051); its first lines say how to run it, and how to run
the part that needs `SOS_AUTH_LOCAL_MFA=required`.
With moved ports, point `E2E_BASE_URL` at `SOS_WEB_PORT`. With a password of your own, set
`DEMO_PASSWORD`.

## 7. Handouts and pages not built

The research report (docs/research/2026-11-features/ai-platform.md, FA-12) also proposes a demo
deployment (`SOS_ENV=demo`, needs an ADR and the owner's hosting decision), a "Board readiness"
landing page, a DPDP page, a price calculator on `/pricing` and association "compliance clinic"
handouts. None of these are built; they are follow-ups for the lead and the owner.
