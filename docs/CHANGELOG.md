# Changelog

For the people who run SchoolOS: what schools will notice, what you must do, and what you cannot undo. How to release: [docs/10 §8.2](10-infrastructure-and-devops.md). Details of each change: [docs/14](14-roadmap.md).

Each release has the same five parts. Write them when the change is merged, under "Next release"; when the tag is pushed, rename the heading to the tag and its date.

## Next release (first tag, draft of 2026-12-02)

No release has been tagged yet, so this is everything built so far. Database: migrations up to `0142_f16_edge`. Staging has run the code since it was first deployed; production is new.

### What schools get

- **Student records.** The office enters a student once. SchoolOS compares the admission register, Aadhaar as printed, UDISE+ and board registration, lists the differences, and changes an official record only when a second person approves it with a document. Lists come in from spreadsheets (undo within 24 hours) and from photographs of the register, which staff check.
- **Portal and board sheets.** Pre-check sheets for UDISE+, BSEAP, CBSE and CISCE, correction requests, the portal calendar with reminders, APAAR consents.
- **Certificates.** Transfer, bonafide, study and conduct certificates with gap-free numbers, a checking page for outsiders, a request log.
- **Classroom.** Attendance (also without internet for a day), subject marks, report cards, holistic progress cards for Classes I to VIII, exam schedule, rooms, seating and hall tickets, parent-teacher meetings, board attendance eligibility and letters.
- **Fees.** Plans, receipts, concessions, refunds and cancellations that need a second person, cheques, bank matching, sponsors, sibling suggestions, dues and follow-ups, read-only Tally comparison. The money goes to the school; SchoolOS never holds it.
- **Messages to parents on WhatsApp.** Absence, fees, closures, notices, meetings. Only for parents who agreed, and STOP always wins. Off until a school connects its own number.
- **Ask the school.** Answers from the school's own records and documents, with the source shown, or "not found in school records". Off until Google Vertex AI is set up and the live check has passed.
- **Compliance and people.** Certificates of the building and the school, drills, policies, committees, the staff register, the CBSE disclosure page, inspection packs, a weekly brief for the owner and principal.
- **Privacy.** Parent requests, access reports, erasure, consents, holds, the breach register.
- **For us.** The operator console: schools, plans, invoices and reminders, support tickets, incidents and drills, the fleet of dedicated hosts.
- Everything is in English. Telugu is built but hidden.

### What changed on staging since 2026-11-24

You will be asked about these, because screens or numbers behave differently.

- **Parents come with the register.** The spreadsheet import also takes the father, mother and guardian with their mobile numbers, the main contact and addresses. A parent already on record is never changed; only a missing number is filled in. A number signs nobody up for WhatsApp: print join slips afterwards. A father's or mother's name in an import now also adds that parent to the student.
- **Who may do what.** A permission given for some classes never reaches the whole school any more, whatever other role the person has. Nobody can unlock, give or take away more than they hold themselves. Support access reads only: it cannot save anything.
- **Aadhaar numbers** split over lines, table cells, blocks or pages of a document are masked as well. Documents already indexed are read again once by the release step below.
- **WhatsApp.** A waiting message is checked again just before it goes: a parent who stopped, a meeting that was cancelled or a fee that was paid meanwhile gets nothing. A STOP blocks the number for everybody who shares it.
- **Fees.** Late-fee dates, payment links that went stale and a paid late fee were wrong in some cases. Dues no longer come out lower than what the parent's link collects.
- **Attendance and marks.** Past attendance can be corrected after a student left or moved, and the month register keeps listing them up to their last day. Report cards rank on the percentage that is printed.
- **Imports.** The number in a transfer certificate from another school is never matched with a number here.
- **Certificates.** A cancelled certificate cannot be printed again.
- **Support tickets.** A resolved ticket closes by itself, and a P1 ticket alerts the person on call.
- **Operator console.** Two people who prepare the same request no longer block each other, and lists and filters show what they say.
- **Provisioning a school with the real encryption key works.** Before 2026-12-02 the audit log refused the key's name, so no school could have been created in staging or production.

### What you must do

Automatic steps are not listed: the deploy does them or its last check tells you what is left ([docs/10 §8.2](10-infrastructure-and-devops.md)).

1. Every school on staging needs the new role grants, and its documents must be indexed again: run `python -m app.release apply` once the new version runs. The deploy stays red until then.
2. New environment only: run `infra/db/bootstrap.sql`, then the migrations, then create the first platform owner (docs/16 §13).
3. Settings without a default in production: the invoice supplier's name, GSTIN, state and address, the KMS keys, the sign-in clients. The services do not start without them (docs/10 §11).
4. Repository variables for the new production job: `PRODUCTION_ECS_CLUSTER`, `PRODUCTION_ECS_SERVICES`, `PRODUCTION_MIGRATE_TASK_FAMILY`, `PRODUCTION_BASE_URL`. Without them the shared tier is not deployed, with a warning. Put required reviewers on the GitHub environment `production`.
5. Each school already connected to WhatsApp: press "Sync now" on its WhatsApp page. Meta must approve `absence_alert` version 3, `late_arrival`, `school_closure` version 2, `school_reopening` and the fee, report card, meeting and attendance letter messages before they can be sent.
6. Schools whose roles were made before student insights existed still let the owner open single students' flags. Look at `python -m app.identity.sync_system_roles --prune` (it only lists), then add `--apply`. No school in production has this.
7. Saved log searches for sign-in events: the names changed to `identity.<thing>.<action>` on 2026-11-21.

### Stays off until somebody decides

Ask the school, online payments, SchoolOS's own invoice payment links, WhatsApp on dedicated hosts, automatic updates of the Tally agent (needs the owner's release key, ADR-0079), Telugu. The gate before any real student data is [docs/14 §3](14-roadmap.md).

### What cannot be undone

The migrations. The previous version runs on the new database, so going back means the code only. Several migrations refuse or delete rows on the way down, so never downgrade a production database.
