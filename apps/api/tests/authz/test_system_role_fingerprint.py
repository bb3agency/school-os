"""Release guard for system-role changes (ADR-0022; FR-IAM-011).

Existing schools receive a roles.yaml change only when an operator runs
``python -m app.identity.sync_system_roles --apply`` after the release's migrations
(docs/10 §8). This test pins a fingerprint of what that command reconciles (role keys, display
names and grants), so a change to the system roles cannot land unnoticed: when it fails, update
``PINNED`` below AND say in the PR description / release notes that the release needs the
post-migration system-role sync (and whether ``--prune`` is intended).
"""

from __future__ import annotations

import hashlib
import json

from app.authz.catalog import system_roles

# R2-1C + R2-1B + R2-2D + R2-2E (fee.reconcile) + R2-3G (message.send) grants
# + R3-1D (readiness.calendar.manage) + R3-1C (disclosure.edit, disclosure.publish)
# + R3-1A (privacy.read, privacy.request.manage, privacy.request.decide)
# + R3-1B (consent.read, consent.record, privacy.breach.read, privacy.breach.manage)
# + FC-12 (privacy.hold.manage: owner, principal; ADR-0059)
# + FT-01 (exam.unlock for the principal; D84)
# + FT-08 (year_result.read: principal, office admin, exam coordinator; year_result.confirm:
#   principal; D85)
# + FP-02 (message.closure.send for the principal; D85)
# + FA-05 (brief.read: owner, principal; D85)
# + FC-01 (compliance.read: owner, principal, office admin, auditor; compliance.manage: owner,
#   principal, office admin; D85)
# + FT-13 (insights.counts_read: owner; D86) + FT-14 (completeness.read: principal, exam
#   coordinator; completeness.remind: principal; D86)
# + FT-02 (marks.subject.*: teacher; subject.allocate: principal, exam coordinator; D88)
# + FT-04 (report_card.read: principal, exam coordinator, class teacher (scoped);
#   report_card.remark: class teacher (scoped); report_card.generate: principal, exam
#   coordinator; report_card.approve: principal; D89)
# + ADR-0061 admissions desk (admissions.read, admissions.manage: principal, office admin,
#   office staff; admissions.admit: principal, office admin; admissions.reports: owner,
#   principal; D89) + ADR-0062 (wellbeing.referral.manage: principal; D89)
# + D89 lead fix: principal keeps every class-teacher and teacher grant (report_card.remark,
#   marks.subject.*)
# + FR-PUB-017 (report_card.share: principal, office admin, class teacher (scoped); ADR-0046
#   amendment of 2026-11-15)
# + ADR-0066 holistic progress cards (hpc.read: principal, exam coordinator, class teacher
#   (scoped); hpc.record: principal, exam coordinator, class teacher (scoped); hpc.setup,
#   hpc.generate: principal, exam coordinator; hpc.approve: principal; D90)
# + F7 PTM pack (ptm.read, ptm.attendance: principal, office admin, class teacher (scoped);
#   ptm.manage: principal, office admin; FR-PTM-001)
# + F8 FC-05 committees register (committees.read: owner, principal, office admin, auditor;
#   committees.manage: owner, principal, office admin; ADR-0068)
# + ADR-0067 staff register (staff.read, staff.manage, staff.safety.read, staff.safety.manage:
#   principal, office admin; FR-STF-002)
# + F9 FT-07 board attendance eligibility (attendance_eligibility.read: principal, office admin,
#   exam coordinator, class teacher scoped; attendance_eligibility.manage: principal, exam
#   coordinator; attendance_eligibility.recommend: principal; FR-ATT-036)
# + F10 exam schedule and seating (exam.schedule.read: principal, office admin, exam coordinator,
#   class teacher and teacher scoped; exam.schedule.manage: principal, office admin, exam
#   coordinator; ADR-0074, FR-EXM-001)
# + F10 FM-09 fee follow-up log (fee.followup.record: principal, accountant; ADR-0073)
# + D97 (owner decision 2026-11-18): report_card.read for office admin, school-wide, so the
#   report card share panel (FR-PUB-028) is reachable.
PINNED = "f1a528bf5434dcf0999dfb30693eca14a506a29873834c3ca915234fad0d7323"


def fingerprint() -> str:
    canonical = {
        key: {
            "name_en": role.name_en,
            "name_te": role.name_te,
            "grants": sorted(role.permission_keys),
        }
        for key, role in sorted(system_roles().items())
    }
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def test_ADR_0022_system_role_changes_are_flagged_for_the_post_migration_sync() -> None:
    assert fingerprint() == PINNED, (
        "roles.yaml system roles changed: update PINNED to "
        f"{fingerprint()} and note in the release that operators must run "
        "`python -m app.identity.sync_system_roles --apply` after migrations (ADR-0022, "
        "docs/10 §8)"
    )
