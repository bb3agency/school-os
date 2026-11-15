# ADR-0060: Subject teachers reach marks through subject allocations (section x subject)

| Field | Value |
|---|---|
| Status | Accepted (lead, 2026-11-15; owner may revisit; docs/14 D88, PO to confirm) |
| Date | 2026-11-15 |
| Deciders | Lead engineer |
| Amends / supersedes | Adds a reach to the authorization model of docs/07 §6.1-6.2 (scopes were the school, classes and sections of a membership); invariant 3 (object-level access) gets a new dimension. No change to [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) (no new definer function or policy) |

## Context

In Indian schools a subject teacher enters the marks of their own subject in several sections. SchoolOS let only the class teacher (scoped to their sections, every subject) and the exam coordinator or principal (school-wide) record marks, and the `teacher` role could neither read nor record marks (`authz/roles.yaml`; FT-02, `docs/research/2026-11-features/teaching-academics.md`). Subjects were free text per mark, so "Maths" and "Mathematics" became two subjects.

A scope in SchoolOS belongs to the **membership**, not to a role: `core.membership_scopes` lists the school, classes or sections, and every permission a role grants as "S" reaches all of them. Giving a subject teacher `marks.record` as "S" with a section scope would let them write every subject of that section, and the scope would also widen their other scoped permissions (`student.read_basic`, `document.read`, `kb.ask`). The reach we need is **(section, subject) pairs**, which the membership scope cannot express.

We looked at two ways to add it:

- **A. A new grant mode in `roles.yaml`** (e.g. `allocated`), carried in the permission snapshot and the `UserContext`, so `marks.record` itself would mean "the allocated pairs" for a teacher. Seven places rebuild a `UserContext` from a snapshot for jobs (exports, imports, circulars, admin, TC overdue, the seeder, tests); any of them not taught the new field would fall back to the membership scopes and **widen** the reach (fail open), and the docs/07 golden table, the snapshot cache format and the custom-role editor would all change.
- **B. Dedicated permissions whose reach is the allocation table.** `marks.subject.record` and `marks.subject.read` are ordinary catalogue permissions; the marks routes accept them as an alternative (`require_any`), and the academics service decides the reach per section and per subject from `sis.subject_allocations`. Every other module that checks `marks.read` (insights, completeness, Ask) does not know the new keys and therefore gives a subject teacher nothing (fail closed).

## Decision

1. **Option B.** New permissions `marks.subject.record` and `marks.subject.read` (sensitivity `sensitive`), granted to the `teacher` system role (shown as "S" in docs/07 §6.2, where "S" means the allocation list for these two keys). Their reach is **never** the membership's class or section scopes and never the whole school, even when the membership carries the school scope.
2. **Allocations.** `sis.subject_allocations` (migration `0106_subject_catalogue`): membership x section x catalogue subject. It is **not a timetable** (no periods, rooms or days) and must not grow into one. New permission `subject.allocate` (normal) for the `principal` and `exam_coordinator` roles manages it per section; a new pair needs an active member whose roles grant `marks.subject.record`.
3. **Reach rule (academics service, `subject_catalogue.marks_reach`).** For a marks route on a section: if `marks.read` / `marks.record` reaches the section through the existing scope rules, the caller sees and writes every subject (class teacher, exam coordinator, principal: unchanged). Otherwise, if the caller holds `marks.subject.read` / `marks.subject.record` and has at least one allocation in the section, they reach only the allocated subjects. Otherwise **404** (the section is not revealed). Inside a reached section, a write naming a subject that is not allocated is refused per entry with **422** `subject_not_allocated` (the codebase convention for entries inside a reachable object, like `not_in_section`); the grid and the history leave such subjects out; another school's ids are 404.
4. **Roster.** A subject teacher's grid lists the students actively enrolled in the allocated section (name, admission and roll number), without a membership scope: the allocation is the need to know. They get no overall percentage (it would reveal other subjects' marks).
5. **What a subject teacher does not get.** No attendance read or record (lead default D88; the FT-02 owner question stays open), no insights, no access to students outside the marks grid. Sheet imports stay with members who may upload import files (the teacher role cannot upload); every sheet is mapped to the catalogue.
6. **Catalogue.** `sis.subjects` per class and academic year, seeded only on request from versioned board defaults (`app/academics/subjects.yaml`, `verified: false`), edited with `tenant.structure.manage`. Marks carry `subject_id`; free-text papers typed earlier are linked only through an audited one-off mapping with a preview and a confirmation (`exam.manage`), never automatically.

## Consequences

- Good: real schools can let subject teachers enter their own marks; class teacher and exam coordinator behaviour is unchanged; the widening risk of a new grant mode is avoided and other modules fail closed.
- Good: the allocation also gives FT-03, FT-04, FT-10 and FT-14 per-subject owners.
- Cost: a second pair of marks permissions; screens and the matrix must treat `marks.subject.*` as alternatives of `marks.read` / `marks.record`. A custom role that includes `marks.subject.*` gets the same allocation-only reach.
- Risk: a member who holds both a class-teacher scope and the teacher role reaches every subject of their scoped sections (the larger reach wins); this is intended.
- Release: `python -m app.identity.sync_system_roles --apply` brings existing schools' system roles in line (new grants to `teacher`, `principal`, `exam_coordinator`).

## Owner questions

- Should subject teachers see the section's attendance (read-only)? Default: no.
- Should a subject teacher be able to import a marks sheet (needs `document.upload` for import files)? Default: no; the class teacher or exam coordinator imports.
