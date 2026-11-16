# ADR-0074: Internal exam schedule, seating plans, hall tickets and invigilation

- **Status:** Accepted (lead, 2026-11-16; wave F10; PO to confirm the lead defaults below)
- **Context IDs:** FR-EXM-001..FR-EXM-050, US-5001..US-5007, docs/03 §3.60, docs/05 §6.4c, migration `0137_exam_seating`
- **Related:** docs/01 §7.3 (out of scope: timetable), owner decision D16 (fees never block a hall ticket), ADR-0060 (subject catalogue), FT-06 school calendar, FT-01 exam lock

## Context

Schools run their own exams (unit tests, half-yearly, annual) several times a year. For each the office makes a date sheet, decides who sits where in which room, prints hall tickets and puts teachers on invigilation duty. SchoolOS already holds the exams (`sis.exams`), the classes' subject catalogue, the enrolments with roll numbers and the school calendar, so it can do this without retyping anything.

Three questions needed a decision:

1. Where the line sits against the class timetable, which docs/01 §7.3 keeps out of scope.
2. How seats are assigned, so that the result is fair, explainable and the same every time.
3. Whether a hall ticket may depend on fees. Owner decision D16 says fee dues are information only and never block a hall ticket.

## Decision

1. **Scope: the exam's date sheet only.** One paper per class and catalogue subject of an exam: a date, a session (`FN` forenoon or `AN` afternoon, default windows in `app/academics/exam_schedule.yaml`) and an IST time window. No weekly periods, no teacher-per-period plan, no class timetable. The feature lives inside `app.academics` (`exam_*.py`), next to the exams it extends, with no new module boundary.
2. **Warnings, not refusals, for the schedule.** The same class twice in one session (`clash`) and a date the school calendar does not keep as a working day for the class (`holiday`, `not_working_day`) or outside the year (`outside_year`) are shown on the paper and counted. The school decides.
3. **Seating algorithm `interleave-v1`** (pure, in `app/academics/exam_seating.py`):
   - A room is a grid of benches (rows from the front x benches per row) with 1-3 seats per bench. For neighbours it is read as a grid of seat columns: seat `s` of bench `c` is column `(c - 1) * seats + s`. Neighbours are left, right, in front and behind, across the gap between benches too; diagonals do not count.
   - The sitters of a session are every student actively enrolled in a class with a paper in that session, ordered by class order, section, roll number, name, id.
   - Seats are filled room by room in the order given, front row first, left to right. Each seat takes, among the classes with students left, the one with the most students left that differs from the seat's left and front neighbours (ties: class order, then id). When none differs, it takes the largest class anyway and the pair is counted in `same_class_neighbours`, which the plan shows.
   - The result is deterministic, never exceeds capacity (refused with `not_enough_seats` and the counts) and never seats two students in one place (a unique constraint, deferrable so a manual swap happens in one transaction). Two classes of equal size give a chequerboard.
   - Rooms fill one after another, so a session uses as few rooms and invigilators as it needs.
4. **Manual changes and the lock.** Staff move or swap seats while a plan is a draft. A plan locks when printed (the web locks it before opening the door lists; door lists print only for locked plans; hall tickets show seats only from locked plans and "To be announced" otherwise). A change after that needs an unlock with a reason of at least 10 characters. The reason stays on the plan with who and when; the audit event carries its length (not the text, as for exam unlocks).
5. **Hall tickets never check fees (D16).** Hall tickets carry the school, exam, student name, class and section, roll and admission numbers, the class's papers and the room and seat. They never carry a photo (SchoolOS keeps no student photo), an Aadhaar digit or anything about fees. The feature never imports `app.fees`; no setting can make it do so. They print per section as HTML (A4, own CSP) or as one PDF through the existing module-document pipeline (`ops.exports` kind `hall_tickets`, Chromium workers).
6. **Invigilation.** Staff memberships holding `exam.schedule.read` are put on duty per room of a session's plan, one room per person per session. The duty chart and per-room door lists (seat map and list by seat) print from the plans. Duties may change on a locked plan, because they are not seats.
7. **Permissions.** `exam.schedule.read` (principal, office admin, exam coordinator school-wide; class teacher and teacher scoped: their classes' papers and their sections' hall tickets, plus their own duties) and `exam.schedule.manage` (principal, office admin, exam coordinator; school-wide). Seating plans, door lists and the duty chart list many sections and are school-wide reads.

## Consequences

- Six new `sis` tables (RLS, composite FKs, offboarding purge, full export, record class `exam_seating`, C2, `refused_official_record`) and two permissions. Existing schools need `python -m app.identity.sync_system_roles --apply` after migrating.
- A student's seats appear in the DPDP access report.
- The algorithm is simple to explain to a principal and to test. It does not optimise across rooms or keep siblings apart, and it does not leave an empty seat between students. Those are later choices (a new algorithm name, so old plans keep theirs).
- Every enrolled student of a class is taken to sit each of its papers. Students who chose a different optional subject are not split out yet.

## Lead defaults (PO to confirm)

- Two sessions a day with the default windows above.
- Every enrolled student of a class sits all its papers.
- Rooms fill in order (fewest rooms), not spread evenly.
- Unlocking takes `exam.schedule.manage`, not the principal alone, with a 10-character reason.
- Invigilators are members whose roles grant `exam.schedule.read`.
- No photo on hall tickets until SchoolOS keeps student photos (that would need its own privacy decision).

## Alternatives considered

- **A full timetable module.** Rejected: out of scope (docs/01 §7.3) and much larger.
- **Random shuffling with a seed.** Rejected: harder to explain and to reproduce on a reprint; the deterministic greedy rule is enough for a school hall.
- **Blocking hall tickets of families with dues, or a "dues pending" mark.** Rejected by D16.
