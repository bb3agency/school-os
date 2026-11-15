"""Staff register and staff safety register (ADR-0067; FO-07, FC-04; FR-STF-001..FR-STF-040).

Public API: :mod:`app.staff.service` (routes in :mod:`app.staff.api`, jobs in
:mod:`app.staff.tasks`). The people who work at the school, with or without a SchoolOS login,
the UDISE+ teacher fields, verification status (restricted, C3) and trainings. Behind a
per-school switch that is off by default; not payroll or HR. Counts only leave the module (CBSE
disclosure, inspection packs); wellbeing trainings and policy briefings feed the compliance
checklists.
"""
