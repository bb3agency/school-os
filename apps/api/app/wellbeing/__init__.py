"""Student wellbeing referral register (ADR-0062; FR-WEL-031..FR-WEL-040).

Public API: :mod:`app.wellbeing.service` (routes in :mod:`app.wellbeing.api`, the retention job
in :mod:`app.wellbeing.tasks`). Restricted (C3) and purpose-limited: which student was referred
to which service, when, by whom, the follow-up date and status, and at most a 200-character
follow-up note (encrypted). Behind a per-school switch that is off by default; visible only to
the principal and the designated counsellor holding ``wellbeing.referral.manage``; never in Ask,
prints, messages, parent pages, insights or any export other than the school's full export;
every view audited. The school-level checklist lives in :mod:`app.compliance.wellbeing`.
"""
