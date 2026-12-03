# Staff guides (English)

| Field | Value |
|---|---|
| Version | 0.2 · 2026-11-22 (draft for the pilot): short task how-tos for the features of waves F6 to F13 (report cards and progress cards, parent-teacher meetings, staff register, compliance, fees before exams and the Fees tab, join slips, go-live checklist); menu paths and button names checked against the screens (wave F14). 0.1 · 2026-11-08: first draft. |
| Decision | Lead decision D76 ([docs/14](../14-roadmap.md), lead decisions table); pilot gate item 10a ([checklist](../security/pilot-readiness-checklist.md)) |
| Language | English only. Telugu staff material is deferred with the rest of Telugu ([ADR-0036](../adr/ADR-0036-english-first-telugu-hidden.md)): while `SOS_TELUGU_ENABLED` is off, every screen these guides describe is in English. |
| Data | Every example is synthetic (for example "Synthetica Student", admission number SYN-0042, Class VII-B). Never use real student details in training. Train on a school made by `make seed-synthetic`. |

These guides help school staff do their daily and term work in SchoolOS. Each one is written from
the screens as they are built today: the menu names, page titles and button names match what staff
see. The owner (or the person running the pilot) still runs the training session; these guides are
the handout.

## Which guide do I read?

| Your role in SchoolOS | Guide | Cheat sheet |
|---|---|---|
| Office staff (office clerk) and office admin | [Office guide](office.md) | [Office cheat sheet](office.md#cheat-sheet-print-this-page) |
| Office and principal: the admissions desk (enquiries, follow-ups, admit) | [Admissions desk guide](admissions-desk.md) | [Admissions cheat sheet](admissions-desk.md#cheat-sheet-print-this-page) |
| Principal (and the school owner for approvals and privacy) | [Principal guide](principal.md) | [Principal cheat sheet](principal.md#cheat-sheet-print-this-page) |
| Accountant | [Accountant guide](accountant.md) | [Accountant cheat sheet](accountant.md#cheat-sheet-print-this-page) |
| Exam coordinator | [Exam coordinator guide](exam-coordinator.md) | [Exam coordinator cheat sheet](exam-coordinator.md#cheat-sheet-print-this-page) |
| Class teacher (and teacher) | [Class teacher guide](class-teacher.md) | [Class teacher cheat sheet](class-teacher.md#cheat-sheet-print-this-page) |

Your role decides which menu items you see. If a guide mentions a page you do not have, your role
does not include it: ask the principal or office admin, who manage **Users and roles**.

## Short how-tos

Task by task, for features that several roles share. The role guides link to them.

| How-to | For | Menu |
|---|---|---|
| [Assessment schemes, report cards and progress cards (HPC)](report-cards-and-hpc.md) | Exam coordinator, principal, class teacher | **Classroom** > **Report cards**, **Progress cards (HPC)** |
| [Parent-teacher meetings](ptm.md) | Principal, office admin, class teacher | **Classroom** > **Parent-teacher meetings** |
| [Staff register](staff-register.md) | Principal, office admin (owner switches it on) | **Classroom** > **Staff register** |
| [Compliance: certificates, safety checks, policies, committees, wellbeing and referrals](compliance.md) | Owner, principal, office admin; everyone for **Policies to read** | **School admin** |
| [Fees before exams and the student's Fees tab](fees-before-exams.md) | Accountant, principal, office | **Fees** > **Before exams**; a student's **Fees** tab |
| [WhatsApp join slips](join-slips.md) | Office, class teacher | **Circulars and tasks** > **Messages** |
| [Go-live checklist](go-live-checklist.md) | Owner, principal, office admin | **Overview** > **Go-live checklist** |

Some of these are switched off until the school turns them on (progress cards, the staff
register, the wellbeing referral register, the admissions desk). A switched-off feature has no
menu item; the how-to says who turns it on.

Presenting SchoolOS to a school (not a staff guide)? See the [demo school and demo script](demo-school.md)
and [what to say and what they will ask](presenting-schoolos.md).

## Things every staff member should know

### Signing in

1. Open SchoolOS in Chrome or Edge and select **Sign in to the school office**.
2. Type your sign-in name (for example `lakshmi.sunrise`) and your password. Never share an account
   or sign in for someone else. The first time, use the one-time password your school gave you; you
   then choose your own.
3. If you work for more than one school, pick the school on **Choose your school**.
4. If a school has invited you, accept it under **Invitations waiting for you** with **Accept**.

**Two-step verification (MFA).** Owners, principals and office admins must use a second step (an
authenticator app on your phone). The first time, the sign-in page asks you to set it up. If you
see "Your account needs two-step verification (MFA)", set it up and sign in again.

**"Confirm it's you" (step-up).** Some actions are sensitive: approving a correction, waiving a
problem, downloading an export, approving a fee concession, inviting staff and similar. SchoolOS then
shows **Confirm it's you**:

1. Type your password, and the code from your authenticator app if you use one.
2. Select **Confirm**. The page goes on by itself. What you typed is kept.

**Shared office computers.** After a while without use SchoolOS asks **Are you still there?** and
then signs you out. When you leave the desk, use **Lock now** from your account menu. **Sign out
everywhere** signs you out on every computer and phone.

### The menu

The menu on the left is grouped: **Overview**, **Records**, **Checks and submissions**, **Ask**,
**Circulars and tasks**, **Classroom**, **Fees**, **Privacy** and **School admin**. **Home** shows the
work waiting for you.

### Rules for everyone

- SchoolOS never changes an official record by itself. It lists problems; a person decides.
- Never type an Aadhaar number anywhere. SchoolOS keeps only the last four digits and masks any
  full Aadhaar number it finds.
- Every important action is recorded in the school's audit log with your name.
- Identity details (name, date of birth and similar) change only through a **correction request**
  that someone else approves.
- When the school asks you to read a policy, it appears under **Policies to read**: open it and
  select **I have read this version**.
- Fees due never stop a child from sitting an exam or getting a hall ticket, report card or TC.

### If something goes wrong

- Read the message on the screen: it says what to do next.
- Reload the page if it says "This could not be loaded".
- If you are stuck, open **Support** in the menu and create a ticket. Do not put student names or
  photos of records in the ticket; describe the page and the step.
- SchoolOS support can only look at your school after the principal or owner approves a request on
  **Support access**, and the school sees every page they open.

## Related documents

- What the product does: [docs/02-PRD.md](../02-PRD.md)
- Roles and permissions: [docs/07 §6.2](../07-security-architecture.md) and `apps/api/app/authz/roles.yaml`
- Screen design rules: [docs/17-ui-design-system.md](../17-ui-design-system.md)
