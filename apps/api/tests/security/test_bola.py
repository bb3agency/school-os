"""Object-level authorization and cross-tenant isolation over the API (SEC-015, SEC-001,
invariant 3, docs/12 §4.3-4.4).

- Every route with an ID in its path answers 404 for another school's ID and for a random ID,
  even for the owner (never reveal existence), and changes nothing.
- Scoped roles get 404 for classes/sections outside their scopes.
- Lists never contain another school's objects; bodies cannot reference them.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import re
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy import Engine, text

from app.main import create_app

pytestmark = pytest.mark.db


def _load_world() -> ModuleType:
    name = "sos_test_api_world"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "api" / "world.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


W = _load_world()
world = W.world
api = W.api


def _load_documents_support() -> ModuleType:
    name = "sos_test_documents_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "documents" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


D = _load_documents_support()

# Minimal valid bodies so the request reaches the object lookup.
BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PATCH", "/api/v1/users/{user_id}"): {"status": "active"},
    ("PUT", "/api/v1/users/{user_id}/roles"): {"roles": ["teacher"]},
    ("PUT", "/api/v1/users/{user_id}/scopes"): {"scopes": []},
    ("POST", "/api/v1/users/{user_id}/invitation-email"): None,
    # FR-IAM-017 (ADR-0075): clearing another school's member's sign-in lockout.
    ("POST", "/api/v1/users/{user_id}/sign-in-unlock"): None,
    # FR-ACC-070: changing how another school's member signs in.
    ("POST", "/api/v1/users/{user_id}/password-reset"): {},
    ("POST", "/api/v1/users/{user_id}/mfa-reset"): None,
    ("POST", "/api/v1/users/{user_id}/sign-out"): None,
    # DL-09: answering an invitation that is not the caller's own.
    ("POST", "/api/v1/me/invitations/{membership_id}/accept"): None,
    ("POST", "/api/v1/me/invitations/{membership_id}/decline"): None,
    ("PATCH", "/api/v1/academic-years/{year_id}"): {},
    ("PATCH", "/api/v1/classes/{class_id}"): {},
    ("PATCH", "/api/v1/sections/{section_id}"): {},
    ("POST", "/api/v1/academic-years/{year_id}/archive"): None,
    ("POST", "/api/v1/academic-years/{year_id}/unarchive"): None,
    ("POST", "/api/v1/classes/{class_id}/archive"): None,
    ("POST", "/api/v1/classes/{class_id}/unarchive"): None,
    ("POST", "/api/v1/sections/{section_id}/archive"): None,
    ("POST", "/api/v1/sections/{section_id}/unarchive"): None,
    ("POST", "/api/v1/support/tickets/{ticket_id}/messages"): {"body": "Synthetic follow-up"},
    ("PATCH", "/api/v1/students/{student_id}"): {"status": "active"},
    ("POST", "/api/v1/students/{student_id}/values"): {
        "attribute_key": "mother_tongue",
        "source": "parent_form",
        "value": "Telugu",
    },
    ("POST", "/api/v1/students/{student_id}/details"): {
        "values": [
            {"attribute_key": "village", "source": "parent_form", "value": "Synthapuram"},
        ]
    },
    ("POST", "/api/v1/students/{student_id}/values/{value_id}/verify"): {"status": "verified"},
    ("POST", "/api/v1/students/{student_id}/sensitive-reveal"): {"attribute_key": "health_notes"},
    ("POST", "/api/v1/students/{student_id}/guardians"): {
        "relationship": "guardian",
        "full_name": "Synthetica Guardian",
    },
    ("PATCH", "/api/v1/students/{student_id}/guardians/{guardian_id}"): {"relationship": "father"},
    ("POST", "/api/v1/students/{student_id}/enrollments"): {
        "section_id": "01a0df6d-0000-7000-8000-000000000001"
    },
    ("PATCH", "/api/v1/students/{student_id}/enrollments/{enrollment_id}"): {"roll_no": "5"},
    ("POST", "/api/v1/students/{student_id}/enrollments/{enrollment_id}/end"): {},
    ("DELETE", "/api/v1/students/{student_id}/guardians/{guardian_id}"): None,
    # Promotions (FR-TEN-011): the year in the path decides; the target year is never reached.
    ("POST", "/api/v1/academic-years/{year_id}/promotions:preview"): {
        "to_academic_year_id": "01a0df6d-0000-7000-8000-000000000002"
    },
    ("POST", "/api/v1/academic-years/{year_id}/promotions:commit"): {
        "to_academic_year_id": "01a0df6d-0000-7000-8000-000000000002"
    },
    ("POST", "/api/v1/academic-years/{year_id}/promotions:undo"): None,
    ("POST", "/api/v1/documents/{document_id}/versions"): {"upload_id": str(uuid.uuid4())},
    ("PUT", "/api/v1/documents/{document_id}/acl"): {"acl": []},
    ("DELETE", "/api/v1/documents/{document_id}"): None,
    ("PATCH", "/api/v1/documents/{document_id}"): {"title": "Synthetic title"},
    ("POST", "/api/v1/documents/{document_id}/archive"): None,
    ("POST", "/api/v1/documents/{document_id}/unarchive"): None,
    ("POST", "/api/v1/notifications/{notification_id}/read"): None,
    ("POST", "/api/v1/breakglass/requests/{request_id}/approve"): None,
    ("POST", "/api/v1/breakglass/requests/{request_id}/deny"): None,
    ("POST", "/api/v1/breakglass/grants/{grant_id}/revoke"): None,
    ("PUT", "/api/v1/imports/{import_id}/mapping"): {"columns": []},
    ("POST", "/api/v1/imports/{import_id}/validate"): None,
    ("POST", "/api/v1/imports/{import_id}/commit"): {},
    ("POST", "/api/v1/imports/{import_id}/revert"): None,
    # Staged sheet and document sheets (FR-IMP-008, FR-DOC-010, FR-DOC-011).
    ("PATCH", "/api/v1/imports/{import_id}/sheet/rows/{row_no}"): {
        "cells": [{"column": 1, "value": "Synthetica BOLA"}]
    },
    # FO-04: a person's match decision for a UDISE+ row.
    ("PUT", "/api/v1/imports/{import_id}/rows/{row_no}/match"): {"decision": "skip"},
    ("POST", "/api/v1/documents/{document_id}/sheet/versions"): {
        "base_version_no": 1,
        "edits": [{"row_no": 2, "column": 0, "value": "Synthetica BOLA"}],
    },
    ("POST", "/api/v1/documents/{document_id}/sheet/export"): {"format": "csv"},
    ("POST", "/api/v1/dq/findings/{finding_id}/resolve"): {"note": "Synthetic note"},
    ("POST", "/api/v1/dq/findings/{finding_id}/waive"): {"reason": "Synthetic reason"},
    ("POST", "/api/v1/change-requests/{change_request_id}/approve"): None,
    ("POST", "/api/v1/change-requests/{change_request_id}/reject"): {
        "reason": "Synthetic BOLA rejection"
    },
    ("POST", "/api/v1/change-requests/{change_request_id}/cancel"): None,
    ("POST", "/api/v1/extraction-items/{item_id}/confirm"): {
        "fields": {"full_name": "Synthetica BOLA"}
    },
    ("POST", "/api/v1/extraction-items/{item_id}/reject"): {"reason": "other"},
    ("POST", "/api/v1/knowledge/queries/{query_id}/feedback"): {"feedback": "helpful"},
    ("POST", "/api/v1/knowledge/verified-answers/{answer_id}/review"): {},
    ("POST", "/api/v1/knowledge/verified-answers/{answer_id}/retire"): None,
    # ADR-0034: another school's (or a random) conversation or memory item is 404.
    ("PATCH", "/api/v1/knowledge/conversations/{conversation_id}"): {"pinned": True},
    ("DELETE", "/api/v1/knowledge/conversations/{conversation_id}"): None,
    ("PATCH", "/api/v1/knowledge/memories/{memory_id}"): {"text": "Keep answers short"},
    ("DELETE", "/api/v1/knowledge/memories/{memory_id}"): None,
    ("POST", "/api/v1/knowledge/memories/{memory_id}/confirm"): None,
    # Certificates (US-1101..US-1105): valid bodies so the request reaches the object lookup.
    ("POST", "/api/v1/students/{student_id}/certificates"): {
        "certificate_type": "bonafide",
        "inputs": {"purpose": "bus_pass"},
    },
    # A-11: the approval carries the draft fingerprint it was read with.
    ("POST", "/api/v1/certificates/{certificate_id}/approve"): {"draft_sha256": "0" * 64},
    ("POST", "/api/v1/certificates/{certificate_id}/reject"): {
        "reason": "Synthetic BOLA rejection"
    },
    ("POST", "/api/v1/certificates/{certificate_id}/withdraw"): None,
    ("POST", "/api/v1/certificates/{certificate_id}/cancel"): {
        "reason": "Synthetic BOLA cancellation"
    },
    ("POST", "/api/v1/certificates/{certificate_id}/duplicates"): {
        "reason": "Synthetic BOLA duplicate reason"
    },
    ("POST", "/api/v1/certificates/{certificate_id}/render"): None,
    # R2-1A (ADR-0045): adding or withdrawing another school's verification code is 404.
    ("POST", "/api/v1/certificates/{certificate_id}/verification"): {
        "reason": "Synthetic BOLA verification reason"
    },
    ("POST", "/api/v1/certificates/{certificate_id}/verification/withdraw"): {
        "reason": "Synthetic BOLA verification reason"
    },
    # FO-09: moving another school's TC request is 404.
    ("POST", "/api/v1/tc-requests/{tc_request_id}/status"): {"status": "in_preparation"},
    # M4: circulars (document ids), suggestions, tasks and notices of school B are 404.
    ("POST", "/api/v1/circulars/{document_id}/read"): {},
    ("POST", "/api/v1/circulars/{document_id}/review"): {},
    ("POST", "/api/v1/circular-suggestions/{suggestion_id}/confirm"): {
        "owner_membership_id": "01920000-0000-7000-8000-000000000001"
    },
    ("POST", "/api/v1/circular-suggestions/{suggestion_id}/dismiss"): {},
    ("PATCH", "/api/v1/tasks/{task_id}"): {"title": "Synthetic"},
    ("POST", "/api/v1/tasks/{task_id}/status"): {"status": "done"},
    # R3-1D (FR-RDY-010): link a circular task to a portal calendar event.
    ("POST", "/api/v1/tasks/{task_id}/portal-event"): {"event_key": "bseap_ssc_2027_nominal_roll"},
    ("PATCH", "/api/v1/notices/{notice_id}"): {"title_en": "Synthetic"},
    ("POST", "/api/v1/notices/{notice_id}/approve"): {},
    ("POST", "/api/v1/notices/{notice_id}/render"): {},
    # M5: sections, exams, students, flags and notes of school B are 404.
    ("POST", "/api/v1/sections/{section_id}/attendance"): {
        "entries": [
            {
                "student_id": "01920000-0000-7000-8000-000000000001",
                "on_date": "2026-09-01",
                "status": "present",
            }
        ]
    },
    ("POST", "/api/v1/sections/{section_id}/attendance/sheet"): {
        "document_id": "01920000-0000-7000-8000-000000000001"
    },
    ("POST", "/api/v1/sections/{section_id}/exams/{exam_id}/marks"): {
        "entries": [
            {
                "student_id": "01920000-0000-7000-8000-000000000001",
                "subject": "Maths",
                "max_marks": "50",
                "marks": "1",
            }
        ]
    },
    ("POST", "/api/v1/sections/{section_id}/exams/{exam_id}/marks/sheet"): {
        "document_id": "01920000-0000-7000-8000-000000000001"
    },
    ("POST", "/api/v1/exams/{exam_id}/lock"): None,
    # FT-06 school calendar (FR-CAL-*).
    ("PUT", "/api/v1/academic-years/{year_id}/calendar"): {"weekly_off": [], "saturdays_off": []},
    ("POST", "/api/v1/academic-years/{year_id}/calendar/entries"): {
        "kind": "holiday",
        "name": "Synthetic holiday",
        "starts_on": "2026-12-25",
        "ends_on": "2026-12-25",
    },
    ("DELETE", "/api/v1/academic-years/{year_id}/calendar/entries/{entry_id}"): None,
    ("POST", "/api/v1/exams/{exam_id}/unlock"): {"reason": "Synthetic correction"},
    ("POST", "/api/v1/sections/{section_id}/year-results"): {
        "entries": [{"student_id": "01920000-0000-7000-8000-000000000001", "result": "passed"}]
    },
    ("POST", "/api/v1/students/{student_id}/flags"): {"indicator": "attendance"},
    ("POST", "/api/v1/insights/flags/{flag_id}/actions"): {"kind": "other"},
    ("POST", "/api/v1/insights/flags/{flag_id}/close"): {"reason": "improved"},
    ("POST", "/api/v1/insights/flags/{flag_id}/assign"): {
        "owner_membership_id": "01920000-0000-7000-8000-000000000001"
    },
    ("POST", "/api/v1/insights/flags/{flag_id}/erase"): {"reason": "parent_request"},
    ("POST", "/api/v1/students/{student_id}/behaviour-notes"): {
        "category": "positive",
        "text": "Synthetic BOLA note",
    },
    ("POST", "/api/v1/behaviour-notes/{note_id}/erase"): {"reason": "parent_request"},
    # M6 Tally connector (ADR-0032; flag on for school A during the call): school B's agent and
    # ledger are 404 like a random id.
    ("POST", "/api/v1/tally/devices/{device_id}/revoke"): None,
    ("PUT", "/api/v1/tally/devices/{device_id}/auto-update"): {"auto_update": True},  # ADR-0079
    ("POST", "/api/v1/tally/parties/{party_id}/links"): {
        "student_id": "01920000-0000-7000-8000-000000000001"
    },
    ("DELETE", "/api/v1/tally/parties/{party_id}/links/{student_id}"): None,
    ("POST", "/api/v1/notices/{notice_id}/draft"): {},
    # D89 (FR-KB-108): Draft with AI for another school's notice is 404 before any model call.
    ("POST", "/api/v1/notices/{notice_id}/ai-draft"): {
        "source": "brief",
        "brief": "Sports day is on 14/11/2026.",
    },
    # R2-1C WhatsApp opt-ins (ADR-0043): another school's guardian is 404 like a random id.
    ("POST", "/api/v1/guardians/{guardian_id}/optins"): {
        "category": "notices",
        "status": "opted_in",
        "method": "in_person",
        "decided_on": "2026-10-01",
    },
    # R2-3G WhatsApp sending: another school's notice or message is 404 like a random id.
    ("POST", "/api/v1/notices/{notice_id}/broadcasts/preview"): {
        "section_ids": ["0192f3a4-0000-7000-8000-000000000a01"]
    },
    ("POST", "/api/v1/notices/{notice_id}/broadcasts"): {
        "preview_token": "bp_0192f3a4000070008000000000000a01",
        "section_ids": ["0192f3a4-0000-7000-8000-000000000a01"],
    },
    ("POST", "/api/v1/messages/{message_id}/revoke-link"): None,
    # R2-3J: another school's receipt or notice is 404 like a random id.
    ("POST", "/api/v1/fees/receipts/{receipt_id}/whatsapp"): None,
    # FM-08: another school's (cheque) receipt is 404 like a random id.
    ("POST", "/api/v1/fees/cheques/{receipt_id}/returned"): {
        "returned_on": "2026-11-01",
        "reason": "Returned by the bank",
    },
    ("POST", "/api/v1/notices/{notice_id}/withdraw"): {
        "reason": "The date in this notice was wrong"
    },
    # APAAR consent register (ADR-0039): another school's student is 404 like a random id.
    ("POST", "/api/v1/students/{student_id}/apaar-consent"): {
        "status": "refused",
        "relationship": "father",
        "decided_on": "2026-07-01",
    },
}


def _load_students() -> ModuleType:
    """Shared synthetic students (tests/students/student_world.py)."""
    name = "sos_test_student_world"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "students" / "student_world.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SW = _load_students()

# Routes whose permission the owner does not hold (docs/07 §6.2: student.update_nonidentity is
# principal/office_admin/office_staff): probe them as the principal so the request reaches the
# object lookup instead of stopping at 403.
ACTOR: dict[tuple[str, str], str] = dict.fromkeys(
    (
        ("POST", "/api/v1/dq/findings/{finding_id}/resolve"),
        ("POST", "/api/v1/dq/findings/{finding_id}/waive"),
        ("PATCH", "/api/v1/students/{student_id}"),
        ("POST", "/api/v1/students/{student_id}/values"),
        ("POST", "/api/v1/students/{student_id}/details"),
        ("POST", "/api/v1/students/{student_id}/values/{value_id}/verify"),
        ("POST", "/api/v1/students/{student_id}/guardians"),
        ("PATCH", "/api/v1/students/{student_id}/guardians/{guardian_id}"),
        ("POST", "/api/v1/students/{student_id}/enrollments"),
        ("PATCH", "/api/v1/students/{student_id}/enrollments/{enrollment_id}"),
        ("POST", "/api/v1/students/{student_id}/enrollments/{enrollment_id}/end"),
        ("DELETE", "/api/v1/students/{student_id}/guardians/{guardian_id}"),
        # Imports (import.run / import.commit are not owner permissions, docs/07 §6.2).
        ("GET", "/api/v1/imports/{import_id}"),
        ("GET", "/api/v1/imports/{import_id}/rows"),
        ("PUT", "/api/v1/imports/{import_id}/mapping"),
        ("POST", "/api/v1/imports/{import_id}/validate"),
        ("POST", "/api/v1/imports/{import_id}/commit"),
        ("POST", "/api/v1/imports/{import_id}/revert"),
        ("GET", "/api/v1/imports/{import_id}/sheet"),
        ("PATCH", "/api/v1/imports/{import_id}/sheet/rows/{row_no}"),
        ("PUT", "/api/v1/imports/{import_id}/rows/{row_no}/match"),
        ("GET", "/api/v1/imports/{import_id}/sheet/export"),
        ("GET", "/api/v1/imports/{import_id}/preset-mapping"),
        # Cancelling needs student.identity_change.request (the owner only approves).
        ("POST", "/api/v1/change-requests/{change_request_id}/cancel"),
        # Issuing, previews, duplicates, withdrawals and PDF retries need certificate.issue
        # (the owner approves and reads only, docs/07 §6.2).
        ("POST", "/api/v1/students/{student_id}/certificates"),
        ("GET", "/api/v1/students/{student_id}/certificates/preview"),
        ("POST", "/api/v1/certificates/{certificate_id}/duplicates"),
        ("POST", "/api/v1/certificates/{certificate_id}/withdraw"),
        ("POST", "/api/v1/certificates/{certificate_id}/render"),
        # FO-09: moving a TC request needs certificate.issue too.
        ("POST", "/api/v1/tc-requests/{tc_request_id}/status"),
        # M5: attendance, marks and insights are not owner permissions (08 PRV-004).
        ("GET", "/api/v1/sections/{section_id}/attendance"),
        ("GET", "/api/v1/sections/{section_id}/attendance/month"),
        # FP-09: absence replies need attendance.read too.
        ("GET", "/api/v1/sections/{section_id}/absence-replies"),
        ("GET", "/api/v1/students/{student_id}/absence-replies"),
        ("POST", "/api/v1/sections/{section_id}/attendance"),
        ("POST", "/api/v1/sections/{section_id}/attendance/sheet"),
        ("GET", "/api/v1/sections/{section_id}/exams/{exam_id}/marks"),
        ("POST", "/api/v1/sections/{section_id}/exams/{exam_id}/marks"),
        ("POST", "/api/v1/sections/{section_id}/exams/{exam_id}/marks/sheet"),
        # FT-01 (D84): exam lock and unlock, the marks history.
        ("POST", "/api/v1/exams/{exam_id}/lock"),
        ("POST", "/api/v1/exams/{exam_id}/unlock"),
        ("GET", "/api/v1/sections/{section_id}/exams/{exam_id}/marks/history"),
        # FT-14 (D86): completeness is the principal's and the exam coordinator's.
        ("GET", "/api/v1/completeness/exams/{exam_id}"),
        # FT-08 (D85): year-end results are not owner permissions.
        ("GET", "/api/v1/sections/{section_id}/year-results"),
        ("POST", "/api/v1/sections/{section_id}/year-results"),
        ("GET", "/api/v1/academic-years/{year_id}/year-results/held-back"),
        ("GET", "/api/v1/academic-years/{year_id}/udise-progression"),
        ("GET", "/api/v1/academic-years/{year_id}/udise-progression/csv"),
        ("GET", "/api/v1/insights/flags/{flag_id}"),
        ("POST", "/api/v1/students/{student_id}/flags"),
        ("POST", "/api/v1/insights/flags/{flag_id}/actions"),
        ("POST", "/api/v1/insights/flags/{flag_id}/close"),
        ("GET", "/api/v1/insights/flags/{flag_id}/owners"),
        ("POST", "/api/v1/insights/flags/{flag_id}/assign"),
        ("POST", "/api/v1/insights/flags/{flag_id}/erase"),
        ("GET", "/api/v1/students/{student_id}/behaviour-notes"),
        ("POST", "/api/v1/students/{student_id}/behaviour-notes"),
        ("POST", "/api/v1/behaviour-notes/{note_id}/erase"),
        ("GET", "/api/v1/students/{student_id}/timeline"),
        # ADR-0039: recording APAAR consent is not an owner permission (docs/07 §6.2).
        ("POST", "/api/v1/students/{student_id}/apaar-consent"),
        # ADR-0049: recording consents for optional purposes is not an owner permission.
        ("POST", "/api/v1/students/{student_id}/consents"),
        # R3-1B: recording a withdrawal from a request also needs consent.record.
        ("POST", "/api/v1/privacy/requests/{request_id}/consent-withdrawal"),
        # ADR-0043: recording WhatsApp opt-ins is not an owner permission (docs/07 §6.2).
        ("POST", "/api/v1/guardians/{guardian_id}/optins"),
        ("GET", "/api/v1/sections/{section_id}/join-slips"),
        # FP-06: change-of-number slips and decisions need messaging.optin.record.
        ("GET", "/api/v1/guardians/{guardian_id}/contact-change-slip"),
        ("POST", "/api/v1/messaging/contact-changes/{change_id}:approve"),
        ("POST", "/api/v1/messaging/contact-changes/{change_id}:reject"),
        # R3-1D: readiness.calendar.manage is not an owner permission (docs/07 §6.2).
        ("POST", "/api/v1/tasks/{task_id}/portal-event"),
    ),
    "principal",
)
# Register-photo extraction needs import.run / import.commit (not held by the owner).
ACTOR.update(
    dict.fromkeys(
        (
            ("GET", "/api/v1/extraction-batches/{batch_id}"),
            ("GET", "/api/v1/extraction-items/{item_id}"),
            ("POST", "/api/v1/extraction-items/{item_id}/confirm"),
            ("POST", "/api/v1/extraction-items/{item_id}/reject"),
            # R2-3G: message.send is the principal's and the office admin's (not the owner's).
            ("POST", "/api/v1/notices/{notice_id}/broadcasts/preview"),
            ("POST", "/api/v1/notices/{notice_id}/broadcasts"),
            ("POST", "/api/v1/messages/{message_id}/revoke-link"),
            # FR-KB-030: the owner cannot manage verified answers; the principal can.
            ("POST", "/api/v1/knowledge/verified-answers/{answer_id}/review"),
            ("POST", "/api/v1/knowledge/verified-answers/{answer_id}/retire"),
        ),
        "office_admin",
    )
)


def _load_extraction_support() -> ModuleType:
    """tests/extraction/support.py (register pages, batches and items via the real services)."""
    name = "sos_test_extraction_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "extraction" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# The admin engine for fixtures that insert synthetic register pages (set per test below).
_ADMIN: list[Engine] = []


@pytest.fixture(autouse=True)
def _remember_admin(admin_engine: Engine) -> None:
    _ADMIN[:] = [admin_engine]


def _b_extraction(w: Any) -> tuple[uuid.UUID, uuid.UUID]:
    """A processed school B batch and one of its pending rows (US-402)."""
    if "bola_extraction_batch" not in w.b.ids:
        x = _load_extraction_support()
        page = x.page_png([x.register_row("Synthetica School B Row")])
        batch_id, items = x.processed_batch(_ADMIN[0], w.b, [page])
        w.b.ids["bola_extraction_batch"] = batch_id
        w.b.ids["bola_extraction_item"] = items[0]
    return w.b.ids["bola_extraction_batch"], w.b.ids["bola_extraction_item"]


def _b_ticket(w: Any) -> uuid.UUID:
    """A support ticket of school B (control-plane storage, reached via app.platform.service)."""
    from app.platform import service as platform_service

    return platform_service.open_ticket_from_tenant(
        w.b.tenant_id,
        w.b.people["owner"].user_id,
        platform_service.TicketCreateSchool(
            category="other", subject="School B ticket", body="Synthetic question"
        ),
    ).id


def _b_document(w: Any) -> uuid.UUID:
    """A school B document created through the real upload -> register path."""
    doc_id: uuid.UUID = D.service_document(w.b.tenant_id, w.b.people["owner"])
    return doc_id


def _b_import(w: Any) -> uuid.UUID:
    """A school B import batch (tests/imports/support.py; created through imports.service)."""
    name = "sos_test_imports_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "imports" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    im = sys.modules[name]
    if "bola_import" not in w.b.ids:
        rows = im.class_list(1)[0]
        w.b.ids["bola_import"] = im.start(None, w.b, im.xlsx_bytes(rows), role="owner")
    value: uuid.UUID = w.b.ids["bola_import"]
    return value


def _b_notification(w: Any) -> uuid.UUID:
    """A notification of school B's owner (FR-NOT-001; created via notifications.service)."""
    from sqlalchemy import text

    from app.core.db import tenant_session
    from app.notifications import service as notifications

    key = f"bola:{uuid.uuid4()}"
    with tenant_session(w.b.tenant_id) as s:
        notifications.notify(
            s,
            tenant_id=w.b.tenant_id,
            recipients=[w.b.people["owner"].membership_id],
            template_key="import.committed",
            params={"import_id": str(uuid.uuid4()), "rows": 1},
            dedupe_key=key,
        )
        value: object = s.execute(
            text("SELECT id FROM ops.notifications WHERE dedupe_key = :k"), {"k": key}
        ).scalar_one()
    return uuid.UUID(str(value))


def _bg() -> ModuleType:
    """tests/breakglass/objects.py (pending/active grants through the real services)."""
    name = "sos_test_breakglass_objects"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "breakglass" / "objects.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _dq() -> ModuleType:
    """tests/dq/dq_support.py (runs and findings through the real engine)."""
    name = "sos_test_dq_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "dq" / "dq_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _changes() -> ModuleType:
    """tests/changes/objects.py (change requests through the real services)."""
    name = "sos_test_changes_objects"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "changes" / "objects.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _b_dq_finding(w: Any) -> uuid.UUID:
    """An open finding of school B (DQ-003 on a school B student)."""
    SW.configure_keyring()
    finding: uuid.UUID = _dq().high_finding(w.b)
    return finding


def _b_dq_run(w: Any) -> uuid.UUID:
    SW.configure_keyring()
    dq = _dq()
    run_id: uuid.UUID = dq.call(w.b, dq.dq.run_checks).id
    return run_id


def _b_export(w: Any) -> uuid.UUID:
    """A ready export of school B (a student list of its owner; tests/exports/objects.py)."""
    name = "sos_test_exports_objects"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "exports" / "objects.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    if "bola_export" not in w.b.ids:
        SW.ensure_students(w)
        w.b.ids["bola_export"] = sys.modules[name].ready_export(w.b, "owner")
    value: uuid.UUID = w.b.ids["bola_export"]
    return value


def _b_query(w: Any) -> uuid.UUID:
    """A logged question of school B's owner (tests/knowledge/ask_support.py)."""
    name = "sos_test_ask_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "knowledge" / "ask_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    if "bola_query" not in w.b.ids:
        w.b.ids["bola_query"] = sys.modules[name].query_row(_ADMIN[0], w.b, w.b.people["owner"])
    value: uuid.UUID = w.b.ids["bola_query"]
    return value


def _ask_support() -> ModuleType:
    name = "sos_test_ask_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "knowledge" / "ask_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _b_conversation(w: Any) -> uuid.UUID:
    """A conversation of school B's owner (ADR-0034; tests/knowledge/ask_support.py)."""
    if "bola_conversation" not in w.b.ids:
        w.b.ids["bola_conversation"] = _ask_support().conversation_row(w.b, w.b.people["owner"])
    value: uuid.UUID = w.b.ids["bola_conversation"]
    return value


def _b_memory(w: Any) -> uuid.UUID:
    """A pending memory item of school B's owner (ADR-0034)."""
    if "bola_memory" not in w.b.ids:
        w.b.ids["bola_memory"] = _ask_support().memory_row(
            w.b, w.b.people["owner"], status="pending"
        )
    value: uuid.UUID = w.b.ids["bola_memory"]
    return value


def _b_tenant_export(w: Any) -> uuid.UUID:
    """A ready full export of school B made by its owner (tests/admin/support.py)."""
    name = "sos_test_admin_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "admin" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    if "bola_tenant_export" not in w.b.ids:
        w.b.ids["bola_tenant_export"] = sys.modules[name].ready_export(_ADMIN[0], w.b)
    value: uuid.UUID = w.b.ids["bola_tenant_export"]
    return value


def _b_verified_answer(w: Any) -> uuid.UUID:
    """An active verified answer of school B (synthetic row; FR-KB-030)."""
    if "bola_verified" not in w.b.ids:
        answer_id = uuid.uuid4()
        with _ADMIN[0].begin() as c:
            c.execute(
                text(
                    "INSERT INTO kb.verified_answers (id, tenant_id, question_canonical, language, "
                    "answer_text, citations, verified_by, verified_at) VALUES (:i, :t, "
                    "'Synthetic question?', 'en', 'Synthetic answer.', "
                    "CAST(:c AS jsonb), :m, now())"
                ),
                {
                    "i": answer_id,
                    "t": w.b.tenant_id,
                    "c": '[{"source": "sos://doc/' + str(uuid.uuid4()) + '/v1#p1", '
                    '"cited_text": "synthetic"}]',
                    "m": w.b.people["owner"].membership_id,
                },
            )
        w.b.ids["bola_verified"] = answer_id
    value: uuid.UUID = w.b.ids["bola_verified"]
    return value


def _b_certificate(w: Any) -> uuid.UUID:
    """An issued bonafide certificate of school B (real services; the B owner acting with the
    office admin's permissions, since school B has no office admin)."""
    if "bola_certificate" not in w.b.ids:
        name = "sos_test_certificates_support"
        if name not in sys.modules:
            path = Path(__file__).resolve().parents[1] / "certificates" / "support.py"
            spec = importlib.util.spec_from_file_location(name, path)
            assert spec is not None
            assert spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
        from app.certificates import service as certificates
        from app.certificates.schemas import CertificateRequest

        cert = sys.modules[name]
        cert.install()
        student = cert.student(w.b)
        out = cert.call(
            w.b,
            w.b.people["owner"],
            "office_admin",
            certificates.request_certificate,
            student,
            CertificateRequest(certificate_type="bonafide", inputs={"purpose": "bus_pass"}),
        )
        w.b.ids["bola_certificate"] = out.id
    value: uuid.UUID = w.b.ids["bola_certificate"]
    return value


def _b_tc_request(w: Any) -> uuid.UUID:
    """A TC request of school B (FO-09; logged through the real service by the B owner acting
    with the office admin's permissions)."""
    if "bola_tc_request" not in w.b.ids:
        _b_certificate(w)  # loads tests/certificates/support.py
        from app.certificates import tc_requests
        from app.certificates.schemas import TcRequestIn

        cert = sys.modules["sos_test_certificates_support"]
        out = cert.call(
            w.b,
            w.b.people["owner"],
            "office_admin",
            tc_requests.log_request,
            TcRequestIn(student_id=cert.student(w.b), received_on=cert.today(), channel="paper"),
        )
        w.b.ids["bola_tc_request"] = out.id
    value: uuid.UUID = w.b.ids["bola_tc_request"]
    return value


def _circ() -> ModuleType:
    """tests/circulars/support.py (circulars, tasks and notices through the real services)."""
    name = "sos_test_circulars_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "circulars" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _b_suggestion(w: Any) -> uuid.UUID:
    """A suggested deadline of a circular of school B (M4, FR-CIR-004)."""
    if "bola_suggestion" not in w.b.ids:
        _doc, _reading, suggestion = _circ().fresh_circular(
            _ADMIN[0], w.b, reading="ready", suggestion=True
        )
        w.b.ids["bola_suggestion"] = suggestion
    value: uuid.UUID = w.b.ids["bola_suggestion"]
    return value


def _b_task(w: Any) -> uuid.UUID:
    """A task of school B (FR-TASK-002)."""
    if "bola_task" not in w.b.ids:
        w.b.ids["bola_task"] = _circ().task(w.b)
    value: uuid.UUID = w.b.ids["bola_task"]
    return value


def _b_notice(w: Any) -> uuid.UUID:
    """An approved parent notice of school B with rendered files (FR-NOTICE-006)."""
    if "bola_notice" not in w.b.ids:
        w.b.ids["bola_notice"] = _circ().rendered_notice(_ADMIN[0], w.b)[0]
    value: uuid.UUID = w.b.ids["bola_notice"]
    return value


def _b_broadcast(w: Any) -> uuid.UUID:
    """A confirmed WhatsApp broadcast of school B's notice and one message of it (R2-3G)."""
    if "bola_broadcast" not in w.b.ids:
        notice = _b_notice(w)
        broadcast, message = uuid.uuid4(), uuid.uuid4()
        with _ADMIN[0].begin() as c:
            c.execute(
                text(
                    "INSERT INTO msg.broadcasts (id, tenant_id, notice_id, section_ids, status, "
                    "requested_by, confirmed_by, confirmed_at, expires_at) VALUES (:b, :t, :n, "
                    "ARRAY[:s]::uuid[], 'sending', :u, :u, now(), now())"
                ),
                {
                    "b": broadcast,
                    "t": w.b.tenant_id,
                    "n": notice,
                    "s": w.b.ids["section_9a"],
                    "u": w.b.people["owner"].user_id,
                },
            )
            c.execute(
                text(
                    "INSERT INTO msg.messages (id, tenant_id, purpose, kind, template_key, "
                    "template_version, language, guardian_id, source_type, source_id, "
                    "dedupe_key, broadcast_id) VALUES (:m, :t, 'school_notice', 'template', "
                    "'school_notice', 2, 'en', :g, 'parent_notice', :n, 'notice', :b)"
                ),
                {
                    "m": message,
                    "t": w.b.tenant_id,
                    "g": SW.ensure_students(w)["b_gb"],
                    "n": notice,
                    "b": broadcast,
                },
            )
        w.b.ids["bola_broadcast"] = broadcast
        w.b.ids["bola_message"] = message
    value: uuid.UUID = w.b.ids["bola_broadcast"]
    return value


def _b_message(w: Any) -> uuid.UUID:
    _b_broadcast(w)
    value: uuid.UUID = w.b.ids["bola_message"]
    return value


def _m5() -> ModuleType:
    """tests/insights/support.py (M5 exams, flags and notes through the real services)."""
    name = "sos_test_insights_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "insights" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _tally() -> ModuleType:
    """tests/tally/support.py (Tally connector rows of a school, the connector flag)."""
    name = "sos_test_tally_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "tally" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _b_tally(w: Any, key: str) -> uuid.UUID:
    """An enrolled agent and a synced ledger of school B (M6, FR-TALLY-002, FR-TALLY-006)."""
    if "bola_tally_party" not in w.b.ids:
        ids = _tally().seed_objects(_ADMIN[0], w.b.tenant_id, w.b.people["owner"].user_id)
        w.b.ids["bola_tally_device"] = ids["device"]
        w.b.ids["bola_tally_party"] = ids["party"]
    value: uuid.UUID = w.b.ids[key]
    return value


def _tally_flag(path: str, w: Any) -> contextlib.AbstractContextManager[None]:
    """Tally routes reach the object lookup only with school A's connector flag on."""
    if path.startswith("/api/v1/tally/"):
        flag: contextlib.AbstractContextManager[None] = _tally().flag_on(_ADMIN[0], w.a.tenant_id)
        return flag
    return contextlib.nullcontext()


def _fees() -> ModuleType:
    """tests/fees/security_support.py (fee objects of school B, fees switched on per call)."""
    name = "sos_test_fees_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _b_fee(w: Any, key: str) -> uuid.UUID:
    value: uuid.UUID = _fees().b_objects(_ADMIN[0], w)[key]
    return value


def _upi() -> ModuleType:
    """tests/fees/upi_security_support.py (R2-2E: a bank statement and a line of school B)."""
    name = "sos_test_fees_upi_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "upi_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _autopay() -> ModuleType:
    """tests/fees/autopay_security_support.py (ADR-0064 UPI Autopay routes)."""
    name = "sos_test_fees_autopay_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "autopay_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _b_upi(w: Any, key: str) -> uuid.UUID:
    value: uuid.UUID = _upi().b_objects(_ADMIN[0], w)[key]
    return value


def _followups() -> ModuleType:
    """tests/fees/followups_security_support.py (FM-09 fee follow-up log, ADR-0073)."""
    name = "sos_test_fees_followups_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "followups_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _financing() -> ModuleType:
    """tests/fees/financing_security_support.py (ADR-0063 fee financing settlements)."""
    name = "sos_test_fees_financing_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "financing_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _b_financing(w: Any, key: str) -> uuid.UUID:
    value: uuid.UUID = _financing().b_objects(_ADMIN[0], w)[key]
    return value


def _sponsors() -> ModuleType:
    """tests/fees/sponsors_security_support.py (FM-11 sponsor and scheme payers)."""
    name = "sos_test_fees_sponsors_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "sponsors_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _b_sponsor(w: Any, key: str) -> uuid.UUID:
    value: uuid.UUID = _sponsors().b_objects(_ADMIN[0], w)[key]
    return value


def _udise() -> ModuleType:
    """tests/dq/udise_security_support.py (FO-02 UDISE+ correction requests)."""
    name = "sos_test_dq_udise_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "dq" / "udise_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _tax() -> ModuleType:
    """tests/fees/tax_security_support.py (FM-06: a tuition fee certificate of school B)."""
    name = "sos_test_fees_tax_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "tax_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _addons() -> ModuleType:
    """tests/fees/addon_security_support.py (FM-02 add-on fees)."""
    name = "sos_test_fees_addon_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "addon_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _disclosure() -> ModuleType:
    """tests/disclosure/security_support.py (R3-1C: CBSE on per call, snapshots of a school)."""
    name = "sos_test_disclosure_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "disclosure" / "security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _b_snapshot(w: Any) -> uuid.UUID:
    """A published disclosure snapshot of school B (R3-1C)."""
    if "bola_snapshot" not in w.b.ids:
        w.b.ids["bola_snapshot"] = _disclosure().insert_snapshot(
            _ADMIN[0], w.b.tenant_id, w.b.people["owner"].user_id
        )
    value: uuid.UUID = w.b.ids["bola_snapshot"]
    return value


def _module_on(path: str, w: Any) -> contextlib.AbstractContextManager[None]:
    """Tally routes need school A's connector flag; fee routes school A's fees switched on;
    disclosure routes school A as a CBSE school (R3-1C); admissions routes school A's desk
    switched on (ADR-0061); holistic progress card routes school A's switch on (ADR-0066)."""
    if _hpc().is_hpc_path(path):
        hpc: contextlib.AbstractContextManager[None] = _hpc().switched_on(_ADMIN[0], w.a.tenant_id)
        return hpc
    if _staff().is_staff_path(path):
        staff: contextlib.AbstractContextManager[None] = _staff().switched_on(
            _ADMIN[0], w.a.tenant_id
        )
        return staff
    if _admissions().is_admissions_path(path):
        desk: contextlib.AbstractContextManager[None] = _admissions().switched_on(
            _ADMIN[0], w.a.tenant_id
        )
        return desk
    if _disclosure().is_disclosure_path(path):
        cbse: contextlib.AbstractContextManager[None] = _disclosure().cbse_on(
            _ADMIN[0], w.a.tenant_id
        )
        return cbse
    if _fees().is_fee_path(path):
        on: contextlib.AbstractContextManager[None] = _fees().on(_ADMIN[0], w.a.tenant_id, path)
        return on
    return _tally_flag(path, w)


def _b_invitation(w: Any) -> uuid.UUID:
    """An open invitation in school B (one per session)."""
    if "bola_invitation" not in w.b.ids:
        invitee = W.add_member(_ADMIN[0], w.b.tenant_id, ["teacher"], status="invited")
        w.b.ids["bola_invitation"] = invitee.membership_id
    value: uuid.UUID = w.b.ids["bola_invitation"]
    return value


PARAM_TO_B: dict[str, Callable[[Any], uuid.UUID]] = {
    "user_id": lambda w: w.b.people["target"].user_id,
    # DL-09: an open invitation of school B (to someone else).
    "membership_id": _b_invitation,
    "year_id": lambda w: w.b.ids["year"],
    "class_id": lambda w: w.b.ids["class_ix"],
    "section_id": lambda w: w.b.ids["section_9a"],
    "ticket_id": _b_ticket,
    # Students: every id in these paths is replaced by school B's student id (see _fill).
    "student_id": lambda w: SW.ensure_students(w)["b_sb"],
    "value_id": lambda w: SW.ensure_students(w)["b_sb"],
    "guardian_id": lambda w: SW.ensure_students(w)["b_gb"],
    "enrollment_id": lambda w: SW.ensure_students(w)["b_sb"],
    "document_id": _b_document,
    "notification_id": _b_notification,
    # Break-glass (US-103): a pending request / an active grant of school B.
    "request_id": lambda w: _bg().pending_grant(w.b.tenant_id),
    "grant_id": lambda w: _bg().active_grant(w.b.tenant_id, w.b.people["owner"]),
    "import_id": _b_import,
    # Data quality (FR-DQ-*): a run and a finding of school B.
    "run_id": _b_dq_run,
    "finding_id": _b_dq_finding,
    # Change requests (US-601): a pending request of school B (real services only).
    "change_request_id": lambda w: _changes().pending(w.b),
    # Register-photo extraction (US-402): a batch / a pending row of school B.
    "batch_id": lambda w: _b_extraction(w)[0],
    "item_id": lambda w: _b_extraction(w)[1],
    # Exports (US-501 AC4, US-901): a ready export of school B.
    "export_id": _b_export,
    # Full data export (FR-ADM-001): a ready full export of school B.
    "tenant_export_id": _b_tenant_export,
    # Knowledge (FR-KB-012): a logged question of school B.
    "query_id": _b_query,
    "conversation_id": _b_conversation,
    "memory_id": _b_memory,
    # Knowledge (FR-KB-030): a verified answer of school B.
    "answer_id": _b_verified_answer,
    # Certificates (US-1101): an issued certificate of school B.
    "certificate_id": _b_certificate,
    # FO-09: a TC request of school B.
    "tc_request_id": _b_tc_request,
    # Circulars, tasks and notices (M4): a suggestion, a task and a notice of school B.
    "suggestion_id": _b_suggestion,
    "task_id": _b_task,
    "notice_id": _b_notice,
    # M5: an exam, a flag and a behaviour note of school B.
    "exam_id": lambda w: _m5().b_exam(w),
    # FT-06: a holiday of school B's calendar (FR-CAL-005).
    "entry_id": lambda w: _m5().b_calendar_entry(w),
    "flag_id": lambda w: _m5().b_flag(w),
    "note_id": lambda w: _m5().b_note(w),
    # Tally connector (M6): an agent and a ledger of school B.
    "device_id": lambda w: _b_tally(w, "bola_tally_device"),
    "party_id": lambda w: _b_tally(w, "bola_tally_party"),
    # R2-1B fees (ADR-0042): school B's fee objects are 404 like a random id.
    "head_id": lambda w: _b_fee(w, "head_id"),
    "plan_id": lambda w: _b_fee(w, "plan_id"),
    "account_id": lambda w: _b_fee(w, "account_id"),
    "receipt_id": lambda w: _b_fee(w, "receipt_id"),
    "cancellation_id": lambda w: _b_fee(w, "cancellation_id"),
    "concession_id": lambda w: _b_fee(w, "concession_id"),
    "adjustment_id": lambda w: _b_fee(w, "adjustment_id"),
    "refund_id": lambda w: _b_fee(w, "refund_id"),
    # R2-2E UPI (ADR-0042 decision 9): school B's bank statement and its credit line.
    "statement_id": lambda w: _b_upi(w, "statement_id"),
    "line_id": lambda w: _b_upi(w, "line_id"),
    # ADR-0063 fee financing: school B's partner, financed payment, settlement upload and line.
    "partner_id": lambda w: _b_financing(w, "partner_id"),
    "financed_payment_id": lambda w: _b_financing(w, "financed_payment_id"),
    "settlement_import_id": lambda w: _b_financing(w, "settlement_import_id"),
    "settlement_line_id": lambda w: _b_financing(w, "settlement_line_id"),
    # FM-11: school B's sponsor, sponsorship and sponsor payment.
    "sponsor_id": lambda w: _b_sponsor(w, "sponsor_id"),
    "sponsorship_id": lambda w: _b_sponsor(w, "sponsorship_id"),
    "sponsor_payment_id": lambda w: _b_sponsor(w, "sponsor_payment_id"),
    # FM-06: a tuition fee certificate of school B.
    "tax_certificate_id": lambda w: _tax().b_certificate(_ADMIN[0], w),
    # FM-02: an add-on fee of school B.
    "addon_id": lambda w: _addons().b_addon(_ADMIN[0], w),
    # FC-07 / FO-12: an inspection pack of school B.
    "pack_id": lambda w: _compliance().b_pack(_ADMIN[0], w),
    # ADR-0064 UPI Autopay: a mandate of school B.
    "mandate_id": lambda w: _autopay().b_mandate(_ADMIN[0], w),
    # R2-2D online payments: a payment link and a reconciliation item of school B.
    "intent_id": lambda w: _b_fee(w, "intent_id"),
    "recon_item_id": lambda w: _b_fee(w, "recon_item_id"),
    # R2-3G WhatsApp sending: a broadcast and one of its messages in school B.
    "broadcast_id": _b_broadcast,
    # R3-1C: a disclosure snapshot of school B.
    "snapshot_id": _b_snapshot,
    "message_id": _b_message,
    # R3-1B (ADR-0049, ADR-0050): a consent purpose and a breach record of school B.
    "purpose_id": lambda w: _consents().b_purpose(_ADMIN[0], w),
    "breach_id": lambda w: _consents().b_breach(_ADMIN[0], w),
    # FC-12 (ADR-0059): a legal hold of school B.
    "hold_id": lambda w: _consents().b_hold(_ADMIN[0], w),
    # FO-02: a UDISE+ correction request of school B.
    "correction_id": lambda w: _udise().b_request(_ADMIN[0], w),
    # FA-05 (FR-BRF-002): a stored weekly brief of school B.
    "brief_id": lambda w: _b_brief(_ADMIN[0], w),
    # FC-09/FC-10: a safety check entry and a policy of school B (_safety, below).
    "check_id": lambda w: _safety().b_id(_ADMIN[0], w, "/api/v1/compliance/checks/"),
    "policy_id": lambda w: _safety().b_id(_ADMIN[0], w, "/api/v1/compliance/policies/"),
    # FR-WEL (ADR-0062): school B's wellbeing service, session and referral (_wellbeing, below).
    "service_id": lambda w: _wellbeing().b_id(
        _ADMIN[0], w, "/api/v1/compliance/wellbeing/services/"
    ),
    "session_id": lambda w: _wellbeing().b_id(
        _ADMIN[0], w, "/api/v1/compliance/wellbeing/sessions/"
    ),
    "referral_id": lambda w: _wellbeing().b_id(_ADMIN[0], w, "/api/v1/wellbeing/referrals/"),
    # FC-05 (ADR-0068): school B's committee, member and meeting (_committees, below).
    "committee_id": lambda w: _committees().b_id(_ADMIN[0], w, "/api/v1/compliance/committees/"),
    "member_id": lambda w: _committees().b_id(
        _ADMIN[0], w, "/api/v1/compliance/committee-members/"
    ),
    "meeting_id": lambda w: _committees().b_id(
        _ADMIN[0], w, "/api/v1/compliance/committee-meetings/"
    ),
    # FP-02 follow-up (FR-MSG-060): an urgent closure message of school B.
    "closure_id": lambda w: _b_closure(_ADMIN[0], w),
    # FP-06 (FR-MSG-081): a change-of-number slip of school B.
    "change_id": lambda w: _b_contact_change(_ADMIN[0], w),
}


def _b_contact_change(admin: Engine, w: Any) -> uuid.UUID:
    """An issued change-of-number slip of school B (a code hash only)."""
    if "bola_contact_change" not in w.b.ids:
        change_id = uuid.uuid4()
        with admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO msg.contact_changes (id, tenant_id, guardian_id, code_hash, "
                    "categories, expires_at) VALUES (:i, :t, :g, sha256(convert_to(:k, 'UTF8')), "
                    "ARRAY['notices'], now() + interval '14 days')"
                ),
                {
                    "i": change_id,
                    "t": w.b.tenant_id,
                    "g": SW.ensure_students(w)["b_gb"],
                    "k": change_id.hex,
                },
            )
        w.b.ids["bola_contact_change"] = change_id
    value: uuid.UUID = w.b.ids["bola_contact_change"]
    return value


BODIES.update(
    {
        ("POST", "/api/v1/messaging/contact-changes/{change_id}:approve"): None,
        ("POST", "/api/v1/messaging/contact-changes/{change_id}:reject"): {"reason": "other"},
    }
)


def _b_brief(admin: Engine, w: Any) -> uuid.UUID:
    """A stored weekly brief of school B (counts only)."""
    if "bola_brief" not in w.b.ids:
        brief_id = uuid.uuid4()
        with admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO ops.weekly_briefs (id, tenant_id, week_start, counts) "
                    "VALUES (:i, :t, '2026-10-05', CAST(:c AS jsonb))"
                ),
                {"i": brief_id, "t": w.b.tenant_id, "c": '{"v": 1}'},
            )
        w.b.ids["bola_brief"] = brief_id
    value: uuid.UUID = w.b.ids["bola_brief"]
    return value


def _b_closure(admin: Engine, w: Any) -> uuid.UUID:
    """An urgent closure message of school B (today only; no messages)."""
    if "bola_closure" not in w.b.ids:
        closure_id = uuid.uuid4()
        with admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO msg.closures (id, tenant_id, whole_school, closed_from, "
                    "closed_to, reason_code, sent_by) VALUES (:i, :t, true, current_date, "
                    "current_date, 'weather', :u)"
                ),
                {"i": closure_id, "t": w.b.tenant_id, "u": w.b.people["owner"].user_id},
            )
        w.b.ids["bola_closure"] = closure_id
    value: uuid.UUID = w.b.ids["bola_closure"]
    return value


# message.closure.send is the principal's only (D85).
ACTOR.update(
    dict.fromkeys(
        (
            ("POST", "/api/v1/messaging/closures/{closure_id}/reopening/preview"),
            ("POST", "/api/v1/messaging/closures/{closure_id}/reopening"),
        ),
        "principal",
    )
)
BODIES.update(
    {
        ("POST", "/api/v1/messaging/closures/{closure_id}/reopening/preview"): {
            "reopens_on": (dt.datetime.now(dt.UTC).date() + dt.timedelta(days=1)).isoformat()
        },
        ("POST", "/api/v1/messaging/closures/{closure_id}/reopening"): {
            "reopens_on": (dt.datetime.now(dt.UTC).date() + dt.timedelta(days=1)).isoformat(),
            "preview_token": "ro_" + "0" * 40,
        },
    }
)


def _id_routes() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for rc in iter_route_contexts(create_app().routes):
        # Control-plane routes are operator-only and not tenant scoped (tests/platform).
        if str(rc.path).startswith(("/api/v1/platform/", "/api/v1/fleet/")):
            continue
        # Public routes take no member and no school id (ADR-0047): a key resolves to one school
        # or to the uniform 404 (tests/public/, tests/certificates/test_verification.py).
        if str(rc.path).startswith(("/api/v1/public/", "/api/v1/webhooks/")):
            continue
        params = set(re.findall(r"{(\w+)}", str(rc.path)))
        # A readiness profile key (ADR-0040) and a privacy notice template key (R3-1A) name
        # configuration, not an object of the school; so does a portal calendar event key
        # (ADR-0053): it is looked up only inside the caller's school (cross-school 404 in
        # tests/dq/test_calendar_api.py). A UDISE+ to-do item key (FO-03, ``kind:uuid``) is derived
        # only from the caller's own reach (cross-school 404 in
        # tests/dq/test_udise_followup_api.py::test_FR_UDI_039_todo_authz_scope_and_tenant).
        # A fix-owner letter key (FA-08) names a letter of the catalogue; its students are
        # looked up only inside the caller's reach (cross-school 404 in
        # tests/dq/test_fix_letters.py).
        configuration = {"profile_key", "event_key", "key", "item_key", "letter_key"}
        if isinstance(rc.original_route, APIRoute) and params - configuration:
            out.extend((m, str(rc.path)) for m in sorted(rc.methods or ()))
    return sorted(out)


ID_ROUTES = _id_routes()


BODIES.update(_fees().BOLA_BODIES)
BODIES.update(_upi().BOLA_BODIES)
BODIES.update(_autopay().BOLA_BODIES)
BODIES.update(_financing().BOLA_BODIES)
BODIES.update(_followups().BOLA_BODIES)
BODIES.update(_sponsors().BOLA_BODIES)
BODIES.update(_tax().BOLA_BODIES)
BODIES.update(_addons().BOLA_BODIES)
BODIES.update(_udise().BOLA_BODIES)
# FO-02: dq.readiness.manage and export.portal are the principal's, not the owner's.
ACTOR.update(
    dict.fromkeys(
        (
            ("GET", "/api/v1/dq/udise-corrections/{correction_id}"),
            ("POST", "/api/v1/dq/udise-corrections/{correction_id}/sent"),
            ("POST", "/api/v1/dq/udise-corrections/{correction_id}/close"),
            ("GET", "/api/v1/dq/udise-corrections/{correction_id}/letter"),
        ),
        "principal",
    )
)
BODIES.update(_disclosure().BOLA_BODIES)


def _privacy() -> ModuleType:
    """tests/privacy/security_support.py (R3-1A: a privacy request of school B)."""
    name = "sos_test_privacy_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "privacy" / "security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


BODIES.update(_privacy().BOLA_BODIES)


def _consents() -> ModuleType:
    """tests/privacy/r3b_security_support.py (R3-1B: a consent purpose and a breach of B)."""
    name = "sos_test_r3b_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "privacy" / "r3b_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


BODIES.update(_consents().BOLA_BODIES)
PRIVACY_REQUESTS = "/api/v1/privacy/requests/{request_id}"


def _compliance() -> ModuleType:
    """tests/compliance/support.py (FC-01: a compliance certificate of school B)."""
    name = "sos_test_compliance_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "compliance" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


BODIES.update(_compliance().BOLA_BODIES)


def _safety() -> ModuleType:
    """tests/compliance/safety_support.py (FC-09/FC-10: a check entry and a policy of school B)."""
    name = "sos_test_compliance_safety_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "compliance" / "safety_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


BODIES.update(_safety().BOLA_BODIES)


def _wellbeing() -> ModuleType:
    """tests/compliance/wellbeing_support.py (FR-WEL: a service, session and referral of B)."""
    name = "sos_test_compliance_wellbeing_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "compliance" / "wellbeing_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# FR-WEL (ADR-0062): ``service_id`` / ``session_id`` are school B's wellbeing service and session,
# ``referral_id`` its referral; the referral routes are the principal's (school A's register is
# switched on first, so the 404 comes from the lookup).
BODIES.update(_wellbeing().BOLA_BODIES)
ACTOR.update(dict.fromkeys(_wellbeing().BOLA_PRINCIPAL, "principal"))


def _committees() -> ModuleType:
    """tests/compliance/committees_support.py (FC-05, ADR-0068: a committee, member and meeting
    of school B)."""
    name = "sos_test_compliance_committees_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "compliance" / "committees_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


BODIES.update(_committees().BOLA_BODIES)


def _eligibility() -> ModuleType:
    """tests/academics/eligibility_security_support.py (FT-07: a condonation request of
    school B)."""
    name = "sos_test_eligibility_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "academics" / "eligibility_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# FT-07: school B's condonation request; the eligibility routes are the principal's.
PARAM_TO_B["condonation_id"] = lambda w: _eligibility().b_condonation(_ADMIN[0], w)
BODIES.update(_eligibility().BOLA_BODIES)
ACTOR.update(dict.fromkeys(_eligibility().BOLA_PRINCIPAL, "principal"))


def _letters() -> ModuleType:
    """tests/academics/attendance_letters_security_support.py (FT-07 parent letters)."""
    name = "sos_test_attendance_letters_security_support"
    if name not in sys.modules:
        path = (
            Path(__file__).resolve().parents[1]
            / "academics"
            / "attendance_letters_security_support.py"
        )
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# FT-07: school B's attendance letter and its batch; the letter routes are the principal's.
PARAM_TO_B["letter_id"] = lambda w: _letters().b_letter(_ADMIN[0], w)
PARAM_TO_B["letter_batch_id"] = lambda w: _letters().b_batch(_ADMIN[0], w)
BODIES.update(_letters().BOLA_BODIES)
ACTOR.update(dict.fromkeys(_letters().BOLA_PRINCIPAL, "principal"))


def _gaps() -> ModuleType:
    """tests/knowledge/gaps_security_support.py (FA-06 knowledge gaps)."""
    name = "sos_test_knowledge_gaps_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "knowledge" / "gaps_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# FA-06: ``gap_id`` is a knowledge gap of school B; kb.verified_answer.manage is the
# principal's and the office admin's, not the owner's.
PARAM_TO_B["gap_id"] = lambda w: _gaps().b_gap(w)
BODIES.update(_gaps().BOLA_BODIES)
# FO-10: a board candidate save names school B's section (rows of a random student);
# student.update_nonidentity is the office's and the principal's, not the owner's.
BODIES[("PUT", "/api/v1/sections/{section_id}/board-candidates")] = {
    "scheme": "bseap-ssc",
    "rows": [{"student_id": str(uuid.uuid4()), "exam_medium": "english"}],
}
ACTOR[("PUT", "/api/v1/sections/{section_id}/board-candidates")] = "principal"
# FT-10: the second exam list save names school B's section (a random student, no value);
# the board marks section lines and the best-of-two view need marks.read (principal, not owner).
BODIES[("PUT", "/api/v1/sections/{section_id}/second-exam")] = {
    "rows": [{"student_id": str(uuid.uuid4()), "registered": True}],
}
ACTOR[("PUT", "/api/v1/sections/{section_id}/second-exam")] = "principal"
ACTOR[("GET", "/api/v1/board-marks/{profile_key}/sections/{section_id}")] = "principal"
ACTOR[("GET", "/api/v1/board-marks/{profile_key}/sections/{section_id}/best-of-two")] = "principal"
ACTOR.update(dict.fromkeys(_gaps().BOLA_BODIES, "principal"))


def _subjects() -> ModuleType:
    """tests/academics/subjects_security_support.py (FT-02 subject catalogue and allocations)."""
    name = "sos_test_subjects_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "academics" / "subjects_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# FT-02 (ADR-0060): ``subject_id`` is a catalogue subject of school B; subject.allocate and
# exam.manage (allocations, free-text mapping) are the principal's, not the owner's.


def _admissions() -> ModuleType:
    """tests/admissions/support.py (ADR-0061: an admission enquiry of school B)."""
    name = "sos_test_admissions_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "admissions" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


PARAM_TO_B["enquiry_id"] = lambda w: _admissions().b_enquiry(_ADMIN[0], w)
BODIES.update(_admissions().BOLA_BODIES)
ACTOR.update(dict.fromkeys(_admissions().BOLA_PRINCIPAL, "principal"))
PARAM_TO_B["subject_id"] = lambda w: _subjects().b_subject(w)
BODIES.update(_subjects().BOLA_BODIES)
ACTOR.update(dict.fromkeys(_subjects().BOLA_PRINCIPAL, "principal"))


def _report_cards() -> ModuleType:
    """tests/academics/report_cards_security_support.py (FT-03 schemes, FT-04 report cards)."""
    name = "sos_test_report_cards_security_support"
    if name not in sys.modules:
        path = (
            Path(__file__).resolve().parents[1] / "academics" / "report_cards_security_support.py"
        )
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# FT-03 / FT-04 (D89): school B's report-card batch and card.
PARAM_TO_B["batch_id"] = lambda w: _report_cards().b_batch(w, SW.ensure_students(w)["b_sb"])
PARAM_TO_B["card_id"] = lambda w: _report_cards().b_card(w, SW.ensure_students(w)["b_sb"])
BODIES.update(_report_cards().BOLA_BODIES)
ACTOR.update(_report_cards().BOLA_ACTOR)


def _report_card_links() -> ModuleType:
    """tests/public/report_card_link_security_support.py (FR-PUB-017..030 report card links)."""
    name = "sos_test_report_card_link_security_support"
    if name not in sys.modules:
        path = (
            Path(__file__).resolve().parents[1] / "public" / "report_card_link_security_support.py"
        )
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _ptm() -> ModuleType:
    """tests/ptm/ptm_security_support.py (wave F7 parent-teacher meetings)."""
    name = "sos_test_ptm_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "ptm" / "ptm_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _hpc() -> ModuleType:
    """tests/hpc/support.py (ADR-0066 holistic progress cards)."""
    name = "sos_test_hpc_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "hpc" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# FR-PUB-017..030: report card parent links of school B's batch and card (same ids as FT-04).
BODIES.update(_report_card_links().BOLA_BODIES)
ACTOR.update(_report_card_links().BOLA_ACTOR)
# ADR-0066 (D90): school B's holistic progress card batch and card.
PARAM_TO_B["hpc_batch_id"] = lambda w: _hpc().b_batch(w, SW.ensure_students(w)["b_sb"])
PARAM_TO_B["hpc_card_id"] = lambda w: _hpc().b_card(w, SW.ensure_students(w)["b_sb"])
BODIES.update(_hpc().BOLA_BODIES)
ACTOR.update(_hpc().BOLA_ACTOR)
# Wave F7 (FR-PTM-001): school B's parent-teacher meeting.
PARAM_TO_B["ptm_id"] = lambda w: _ptm().b_meeting(w)
BODIES.update(_ptm().BOLA_BODIES)
ACTOR.update(_ptm().BOLA_ACTOR)


def _exams() -> ModuleType:
    """tests/academics/exam_security_support.py (wave F10 exam schedule and seating)."""
    name = "sos_test_exam_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "academics" / "exam_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# Wave F10 (ADR-0074): school B's exam room and seating plan.
PARAM_TO_B["room_id"] = lambda w: _exams().b_room(_ADMIN[0], w)
PARAM_TO_B["seating_plan_id"] = lambda w: _exams().b_plan(_ADMIN[0], w, _m5().b_exam(w))
BODIES.update(_exams().BOLA_BODIES)
ACTOR.update(_exams().BOLA_ACTOR)


def _staff() -> ModuleType:
    """tests/staff/support.py (ADR-0067 staff register)."""
    name = "sos_test_staff_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "staff" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# ADR-0067: school B's register person, verification and training (school A's register is
# switched on for the request, so the 404 comes from the lookup).
PARAM_TO_B["staff_id"] = lambda w: _staff().b_ids(_ADMIN[0], w)["staff_id"]
PARAM_TO_B["verification_id"] = lambda w: _staff().b_ids(_ADMIN[0], w)["verification_id"]
PARAM_TO_B["training_id"] = lambda w: _staff().b_ids(_ADMIN[0], w)["training_id"]
BODIES.update(_staff().BOLA_BODIES)
ACTOR.update(_staff().BOLA_ACTOR)


def _senior() -> ModuleType:
    """tests/students/senior_security_support.py (ADR-0071 CBSE Classes XI and XII)."""
    name = "sos_test_senior_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "students" / "senior_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# ADR-0071: school B's Class XI-XII stream; the subject grid names school B's section.
PARAM_TO_B["stream_id"] = lambda w: _senior().b_stream(_ADMIN[0], w)
BODIES.update(_senior().BOLA_BODIES)
ACTOR.update(_senior().BOLA_ACTOR)


def _b_id(template: str, w: Any) -> uuid.UUID:
    """School B's object for ``template``: ``request_id`` is a privacy request on the privacy
    routes (R3-1A) and a break-glass request elsewhere."""
    if template.startswith(PRIVACY_REQUESTS):
        value: uuid.UUID = _privacy().b_request(w)
        return value
    if template.startswith(_wellbeing().BOLA_PREFIXES):
        wb: uuid.UUID = _wellbeing().b_id(_ADMIN[0], w, template)
        return wb
    if template.startswith(_committees().BOLA_PREFIXES):
        # FC-05: a committee, committee member or committee meeting of school B.
        cmt: uuid.UUID = _committees().b_id(_ADMIN[0], w, template)
        return cmt
    if template.startswith(_safety().BOLA_PREFIXES):
        # FC-09/FC-10: ``check_id`` is a check entry, ``policy_id`` a policy of school B.
        found: uuid.UUID = _safety().b_id(_ADMIN[0], w, template)
        return found
    if template.startswith(_compliance().BOLA_PREFIX):
        # FC-01: ``certificate_id`` is a compliance certificate on the compliance routes;
        # FC-07: ``pack_id`` an inspection pack.
        cert: uuid.UUID = _compliance().b_object(_ADMIN[0], w, template)
        return cert
    return PARAM_TO_B[_param(template)](w)


# Required query parameters of ID routes, so the request reaches the object lookup.
QUERY: dict[tuple[str, str], dict[str, str]] = {
    ("GET", "/api/v1/students/{student_id}/certificates/preview"): {"certificate_type": "bonafide"},
    ("GET", "/api/v1/sections/{section_id}/attendance/month"): {"month": "2026-09"},
    ("GET", "/api/v1/imports/{import_id}/preset-mapping"): {"preset": "register-excel"},
    ("GET", "/api/v1/sections/{section_id}/join-slips"): {"categories": "notices"},
    ("GET", "/api/v1/guardians/{guardian_id}/contact-change-slip"): {"categories": "notices"},
    # FP-09 (FR-MSG-071, FR-MSG-072): parents' quick replies to absence messages.
    ("GET", "/api/v1/sections/{section_id}/absence-replies"): {"on_date": "2026-11-02"},
    ("GET", "/api/v1/students/{student_id}/absence-replies"): {
        "date_from": "2026-11-02",
        "date_to": "2026-11-02",
    },
    ("GET", "/api/v1/academic-years/{year_id}/calendar/month"): {"month": "2026-11"},
    **_disclosure().BOLA_QUERY,
    **_report_cards().BOLA_QUERY,
    **_hpc().BOLA_QUERY,
}


# Path parameters that are not object ids (a row number inside the object in the path).
PLAIN_PARAMS: dict[str, str] = {
    "row_no": "2",
    "profile_key": "bseap-ssc-2027",
    # R3-1B: the breach draft's template key (not an object id).
    "draft": "family_notice",
    # R3-1A: a letter of a privacy request (closed catalog).
    "letter": "acknowledgement",
    # D73: a page number inside the document in the path.
    "n": "1",
}


def _fill(path: str, value: uuid.UUID) -> str:
    for param in PARAM_TO_B:
        path = path.replace("{" + param + "}", str(value))
    for param, plain in PLAIN_PARAMS.items():
        path = path.replace("{" + param + "}", plain)
    return path


def _param(path: str) -> str:
    return next(p for p in PARAM_TO_B if "{" + p + "}" in path)


def test_SEC_015_every_id_route_is_covered() -> None:
    assert ID_ROUTES
    for method, path in ID_ROUTES:
        assert _param(path)
        if method != "GET":
            assert (method, path) in BODIES or path.endswith("/make-current"), path


@pytest.mark.parametrize("key", ID_ROUTES, ids=lambda k: f"{k[0]} {k[1]}")
def test_SEC_001_other_school_ids_are_404(
    world: Any, api: Any, admin_engine: Engine, key: tuple[str, str]
) -> None:
    method, template = key
    b_id = _b_id(template, world)
    before = W.audit_events(admin_engine, world.b.tenant_id)
    bodies = []
    for target in (b_id, uuid.uuid4()):
        with _module_on(template, world):
            res = api.call(
                world.person(ACTOR.get(key, "principal" if "/fees/" in template else "owner")),
                method,
                _fill(template, target),
                json=BODIES.get(key),
                params=QUERY.get(key),
                headers={"If-Match": 'W/"1"', "Idempotency-Key": uuid.uuid4().hex},
            )
        assert res.status_code == 404, (key, res.text)
        body = res.json()
        bodies.append({k: body.get(k) for k in ("status", "code", "title", "detail")})
    assert bodies[0] == bodies[1], "another school's ID is indistinguishable from a random one"
    assert W.audit_events(admin_engine, world.b.tenant_id) == before, "school B unchanged"


@pytest.mark.parametrize(
    ("role", "path_key"),
    [
        ("class_teacher", "section_9c"),
        ("class_teacher", "section_10a"),
        ("teacher", "section_9a"),
        ("teacher", "section_9c"),
    ],
)
def test_SEC_015_section_outside_scope_is_404(
    world: Any, api: Any, role: str, path_key: str
) -> None:
    res = api.call(world.person(role), "GET", f"/api/v1/sections/{world.a.ids[path_key]}")
    assert res.status_code == 404


@pytest.mark.parametrize(("role", "klass"), [("class_teacher", "class_x"), ("teacher", "class_ix")])
def test_SEC_015_class_outside_scope_is_404(world: Any, api: Any, role: str, klass: str) -> None:
    res = api.call(world.person(role), "GET", f"/api/v1/classes/{world.a.ids[klass]}")
    assert res.status_code == 404


def test_SEC_015_in_scope_objects_are_visible(world: Any, api: Any) -> None:
    ct = world.person("class_teacher")
    assert api.call(ct, "GET", f"/api/v1/sections/{world.a.ids['section_9a']}").status_code == 200
    assert api.call(ct, "GET", f"/api/v1/classes/{world.a.ids['class_ix']}").status_code == 200


@pytest.mark.parametrize("role", ["owner", "principal", "office_admin"])
def test_SEC_001_all_exports_list_never_shows_other_school(world: Any, api: Any, role: str) -> None:
    """ADR-0021: ``export.read_all`` means every export of *this* school; school B's export
    (and its requester) never appear, and its id stays 404 for the download_any holder."""
    b_export = str(_b_export(world))
    res = api.call(
        world.person(role), "GET", "/api/v1/exports", params={"requested_by": "all", "limit": 200}
    )
    assert res.status_code == 200, res.text
    items = res.json()["data"]
    assert b_export not in {e["id"] for e in items}
    b_members = {str(p.membership_id) for p in world.b.people.values()}
    assert not {e["requested_by"]["membership_id"] for e in items} & b_members


def test_SEC_001_full_export_list_never_shows_other_school(world: Any, api: Any) -> None:
    """FR-ADM-001: the owner lists this school's full exports only; school B's ready export is
    neither listed nor downloadable (404 like a random id)."""
    b_export = str(_b_tenant_export(world))
    owner = world.person("owner")
    res = api.call(owner, "GET", "/api/v1/admin/tenant-export", params={"limit": 200})
    assert res.status_code == 200, res.text
    assert b_export not in {e["id"] for e in res.json()["data"]}
    for suffix in ("", "/download-url"):
        other = api.call(owner, "GET", f"/api/v1/admin/tenant-export/{b_export}{suffix}")
        assert other.status_code == 404


@pytest.mark.parametrize(
    "path", ["/api/v1/users", "/api/v1/academic-years", "/api/v1/classes", "/api/v1/sections"]
)
def test_SEC_001_lists_never_show_other_school(world: Any, api: Any, path: str) -> None:
    res = api.call(world.person("owner"), "GET", path, params={"limit": 200})
    assert res.status_code == 200
    b_ids = {str(v) for v in world.b.ids.values()}
    b_ids |= {str(p.user_id) for p in world.b.people.values()}
    assert not {item["id"] for item in res.json()["data"]} & b_ids


def test_SEC_001_certificate_lists_and_registers_never_show_other_school(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    """US-1101, FR-REG-001: school B's certificates never appear in school A's list or
    registers (and B's student cannot be used as a filter)."""
    b_certificate = _b_certificate(world)
    owner = world.person("owner")
    res = api.call(owner, "GET", "/api/v1/certificates", params={"limit": 200})
    assert res.status_code == 200
    assert str(b_certificate) not in {item["id"] for item in res.json()["data"]}
    b_student = api.call(
        owner,
        "GET",
        "/api/v1/certificates",
        params={"student_id": str(SW.ensure_students(world)["b_sb"])},
    )
    assert b_student.status_code == 200
    assert b_student.json()["data"] == []
    with admin_engine.connect() as c:
        b_name: str | None = c.execute(
            text("SELECT content ->> 'student_name' FROM sis.certificates WHERE id = :i"),
            {"i": b_certificate},
        ).scalar_one()
    assert b_name
    for path in ("/api/v1/registers/certificates", "/api/v1/registers/admission-withdrawal"):
        page = api.call(owner, "GET", path)
        assert page.status_code == 200
        assert b_name not in page.text
    b_year = api.call(
        owner,
        "GET",
        "/api/v1/registers/certificates",
        params={"academic_year_id": str(world.b.ids["year"])},
    )
    assert b_year.status_code == 404


def test_SEC_001_bodies_cannot_reference_other_school(world: Any, api: Any) -> None:
    owner = world.person("owner")
    res = api.call(
        owner,
        "POST",
        "/api/v1/sections",
        json={
            "academic_year_id": str(world.a.ids["year"]),
            "class_id": str(world.b.ids["class_ix"]),
            "name": "Z",
        },
    )
    assert res.status_code == 422
    res = api.call(
        owner,
        "POST",
        "/api/v1/sections",
        json={
            "academic_year_id": str(world.a.ids["year"]),
            "class_id": str(world.a.ids["class_ix"]),
            "name": "Y",
            "class_teacher_membership_id": str(world.b.people["target"].membership_id),
        },
    )
    assert res.status_code == 422
    res = api.call(
        owner,
        "PUT",
        f"/api/v1/users/{world.a.people['target'].user_id}/scopes",
        json={"scopes": [{"type": "class", "ref": str(world.b.ids["class_ix"])}]},
    )
    assert res.status_code == 422


def test_SEC_001_other_school_owner_sees_only_own_tenant(world: Any, api: Any) -> None:
    b_owner = world.b.people["owner"]
    me = api.call(b_owner, "GET", "/api/v1/me").json()
    assert me["tenant_id"] == str(world.b.tenant_id)
    tenant = api.call(b_owner, "GET", "/api/v1/tenant").json()
    assert tenant["id"] == str(world.b.tenant_id)
    res = api.call(b_owner, "GET", "/api/v1/me", tenant=world.a.tenant_id)
    assert res.status_code == 403


# --- students (SEC-015, docs/12 §4.3) -------------------------------------------------------

STUDENT_READS = ("", "/values", "/guardians")


@pytest.mark.parametrize(
    ("role", "student"),
    [("class_teacher", "s9c"), ("class_teacher", "s10a"), ("teacher", "s9a"), ("teacher", "s9c")],
)
def test_SEC_015_student_outside_scope_is_404(
    world: Any, api: Any, admin_engine: Engine, role: str, student: str
) -> None:
    """A class teacher of 9A asking for a 9C student gets 404, exactly like a random id."""
    ids = SW.ensure_students(world)
    who = world.person(role)
    before = W.audit_events(admin_engine, world.a.tenant_id, "student.sensitive_revealed")
    for suffix in STUDENT_READS:
        hidden = api.call(who, "GET", f"/api/v1/students/{ids[student]}{suffix}")
        random = api.call(who, "GET", f"/api/v1/students/{uuid.uuid4()}{suffix}")
        assert hidden.status_code == random.status_code == 404, (suffix, hidden.text)
        assert hidden.json()["detail"] == random.json()["detail"]
    if role == "class_teacher":
        res = api.call(
            who,
            "POST",
            f"/api/v1/students/{ids[student]}/sensitive-reveal",
            json={"attribute_key": "health_notes"},
        )
        assert res.status_code == 404
    after = W.audit_events(admin_engine, world.a.tenant_id, "student.sensitive_revealed")
    assert after == before, "nothing revealed"


def test_SEC_015_student_lists_respect_scope(world: Any, api: Any) -> None:
    ids = SW.ensure_students(world)
    res = api.call(world.person("class_teacher"), "GET", "/api/v1/students", params={"limit": 200})
    got = {item["id"] for item in res.json()["data"]}
    assert str(ids["s9a"]) in got
    assert not got & {str(ids["s9c"]), str(ids["s10a"])}


def test_SEC_015_student_search_body_respects_scope(world: Any, api: Any) -> None:
    """POST /students/search (SEC-008) applies the same section scope as the list."""
    ids = SW.ensure_students(world)
    for body in ({"limit": 200}, {"query": "synthetica", "limit": 200}):
        res = api.call(world.person("class_teacher"), "POST", "/api/v1/students/search", json=body)
        assert res.status_code == 200, res.text
        got = {item["id"] for item in res.json()["data"]}
        assert str(ids["s9a"]) in got
        assert not got & {str(ids["s9c"]), str(ids["s10a"])}
    hidden = api.call(
        world.person("class_teacher"),
        "POST",
        "/api/v1/students/search",
        json={"section_id": str(world.a.ids["section_9c"])},
    )
    assert hidden.json()["data"] == []


def test_SEC_001_student_lists_never_show_other_school(world: Any, api: Any) -> None:
    ids = SW.ensure_students(world)
    for query in (None, "synthetica", "9a"):
        params: dict[str, Any] = {"limit": 200}
        if query:
            params["query"] = query
        res = api.call(world.person("owner"), "GET", "/api/v1/students", params=params)
        assert res.status_code == 200
        got = {item["id"] for item in res.json()["data"]}
        assert str(ids["b_sb"]) not in got
        searched = api.call(world.person("owner"), "POST", "/api/v1/students/search", json=params)
        assert searched.status_code == 200
        assert str(ids["b_sb"]) not in {item["id"] for item in searched.json()["data"]}


def test_SEC_001_student_bodies_cannot_reference_other_school(world: Any, api: Any) -> None:
    ids = SW.ensure_students(world)
    admin = world.person("office_admin")
    enrol = api.call(
        admin,
        "POST",
        f"/api/v1/students/{ids['mover']}/enrollments",
        json={"section_id": str(world.b.ids["section_9a"])},
    )
    assert enrol.status_code == 422
    link = api.call(
        admin,
        "POST",
        f"/api/v1/students/{ids['s9c']}/guardians",
        json={"relationship": "father", "guardian_id": str(ids["b_gb"])},
    )
    assert link.status_code == 422
    create = api.call(
        admin,
        "POST",
        "/api/v1/students",
        json={
            "values": [
                {
                    "attribute_key": "full_name",
                    "source": "admission_register",
                    "value": "Synthetica X",
                }
            ],
            "section_id": str(world.b.ids["section_9a"]),
        },
    )
    assert create.status_code == 422


def test_SEC_001_change_request_lists_never_show_other_school(world: Any, api: Any) -> None:
    b_request = _changes().pending(world.b)
    res = api.call(world.person("owner"), "GET", "/api/v1/change-requests", params={"limit": 200})
    assert res.status_code == 200
    assert str(b_request) not in {r["id"] for r in res.json()["data"]}
    by_student = api.call(
        world.person("owner"),
        "GET",
        "/api/v1/change-requests",
        params={"student_id": str(SW.ensure_students(world)["b_sb"])},
    )
    assert by_student.json()["data"] == []


def test_SEC_001_change_request_bodies_cannot_reference_other_school(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    """A school B student or evidence document in a school A request is unknown (404/422)."""
    cr = _changes()
    a_doc = cr.evidence(admin_engine, world.a, world.a.people["owner"])
    b_doc = cr.evidence(admin_engine, world.b, world.b.people["owner"])
    body = {
        "attribute_key": "dob",
        "new_value": "2012-03-15",
        "reason": "Synthetic cross-school probe",
    }
    admin = world.person("office_admin")
    other_student = api.call(
        admin,
        "POST",
        "/api/v1/change-requests",
        json={**body, "student_id": str(cr.student(world.b)), "evidence_document_id": str(a_doc)},
    )
    assert other_student.status_code == 404
    other_doc = api.call(
        admin,
        "POST",
        "/api/v1/change-requests",
        json={**body, "student_id": str(cr.student(world.a)), "evidence_document_id": str(b_doc)},
    )
    assert (other_doc.status_code, other_doc.json()["code"]) == (422, "evidence_required")


# --- register-photo extraction (US-402, SEC-001) --------------------------------------------


def test_SEC_001_extraction_lists_never_show_other_school(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    b_batch, b_item = _b_extraction(world)
    who = world.person("office_admin")
    batches = api.call(who, "GET", "/api/v1/extraction-batches", params={"limit": 200})
    assert batches.status_code == 200
    assert str(b_batch) not in {b["id"] for b in batches.json()["data"]}
    for params in ({"limit": 200}, {"batch_id": str(b_batch), "limit": 200}):
        items = api.call(who, "GET", "/api/v1/extraction-items", params=params)
        assert items.status_code == 200
        assert str(b_item) not in {i["id"] for i in items.json()["data"]}


def test_SEC_001_extraction_bodies_cannot_reference_other_school(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    x = _load_extraction_support()
    who = world.person("office_admin")
    b_doc = x.register_scan(
        admin_engine,
        world.b.tenant_id,
        world.b.people["owner"].user_id,
        x.page_png([x.register_row("Synthetica B Page")]),
    )
    res = api.call(who, "POST", "/api/v1/extraction-batches", json={"document_ids": [str(b_doc)]})
    assert res.status_code == 422
    assert res.json()["errors"][0]["code"] == "not_found"
    item = x.pending_item(admin_engine, world.a)
    b_student = SW.ensure_students(world)["b_sb"]
    link = api.call(
        who,
        "POST",
        f"/api/v1/extraction-items/{item}/confirm",
        json={"student_id": str(b_student), "fields": {"nationality": "Indian"}},
    )
    assert link.status_code == 404
    section = api.call(
        who,
        "POST",
        f"/api/v1/extraction-items/{item}/confirm",
        json={
            "fields": {"full_name": "Synthetica Cross School"},
            "section_id": str(world.b.ids["section_9a"]),
        },
    )
    assert section.status_code == 422
    assert x.row_of(admin_engine, "sis.extraction_items", item)["status"] == "pending_review"


def test_SEC_001_knowledge_never_shows_or_cites_another_school(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    """FR-KB-010: search results and verified answers stay inside the school; a verified answer
    cannot cite another school's document (422 citation_not_found, same as a random id)."""
    kb = sys.modules.get("sos_test_ask_support")
    if kb is None:
        _b_query(world)
        kb = sys.modules["sos_test_ask_support"]
    SW.configure_keyring()
    b_doc = kb.shared_document(admin_engine, world.b)
    owner = world.person("owner")
    found = api.call(
        owner, "POST", "/api/v1/knowledge/search", json={"query": "parent-teacher meeting"}
    )
    assert found.status_code == 200
    assert str(b_doc) not in {r["document_id"] for r in found.json()["data"]}
    codes = []
    for doc in (b_doc, uuid.uuid4()):
        res = api.call(
            world.person("principal"),
            "POST",
            "/api/v1/knowledge/verified-answers",
            json={
                "question": "When is the meeting?",
                "language": "en",
                "answer_text": "On 18/10/2026.",
                "citations": [{"source": f"sos://doc/{doc}/v1#p1", "cited_text": "18/10/2026"}],
            },
        )
        assert res.status_code == 422, res.text
        codes.append(res.json()["errors"][0]["code"])
    assert codes == ["citation_not_found", "citation_not_found"]


# --- M5: class teachers reach only their section's records and insights (FR-EW-011, SEC-015) ---


@pytest.mark.parametrize("section", ["section_9c", "section_10a"])
def test_SEC_015_attendance_and_marks_outside_scope_are_404(
    world: Any, api: Any, section: str
) -> None:
    ct = world.person("class_teacher")
    exam_id = _m5().world_exam(world)
    base = f"/api/v1/sections/{world.a.ids[section]}"
    rnd = f"/api/v1/sections/{uuid.uuid4()}"
    for suffix in ("/attendance", f"/exams/{exam_id}/marks"):
        hidden = api.call(ct, "GET", base + suffix)
        random = api.call(ct, "GET", rnd + suffix)
        assert hidden.status_code == random.status_code == 404, (suffix, hidden.text)
        assert hidden.json()["detail"] == random.json()["detail"]


@pytest.mark.parametrize("student", ["s9c", "s10a"])
def test_SEC_015_insights_of_students_outside_scope_are_404(
    world: Any, api: Any, admin_engine: Engine, student: str
) -> None:
    """A 9A class teacher cannot read, flag or note a 9C/10A student, nor open their flag."""
    ids = SW.ensure_students(world)
    ct = world.person("class_teacher")
    flag = _m5().world_manual_flag(world, student)
    before = W.audit_events(admin_engine, world.a.tenant_id, "insights.viewed")
    for method, path, body in (
        ("GET", f"/api/v1/students/{ids[student]}/timeline", None),
        ("GET", f"/api/v1/students/{ids[student]}/behaviour-notes", None),
        (
            "POST",
            f"/api/v1/students/{ids[student]}/behaviour-notes",
            {"category": "concern", "text": "Synthetic"},
        ),
        ("POST", f"/api/v1/students/{ids[student]}/flags", {"indicator": "behaviour"}),
        ("GET", f"/api/v1/insights/flags/{flag.id}", None),
        ("POST", f"/api/v1/insights/flags/{flag.id}/actions", {"kind": "other"}),
    ):
        res = api.call(ct, method, path, json=body)
        assert res.status_code == 404, (path, res.text)
    listed = api.call(ct, "GET", "/api/v1/insights/flags", params={"view": "all", "limit": 200})
    assert str(flag.id) not in {f["id"] for f in listed.json()["data"]}
    after = W.audit_events(admin_engine, world.a.tenant_id, "insights.viewed")
    # Only the (empty-of-that-flag) list view was recorded; nothing of the hidden student.
    assert len(after) == len(before) + 1


def test_SEC_015_scoped_reads_and_closes_outside_scope_are_404_like_a_random_id(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    """Audit B (invariant 3): the by-id routes a class teacher holds SCOPED that no other
    same-school test probed. A 9A class teacher asking for a 9C student's consents, the 9C
    month register, someone else's data-quality run or closing a 9C flag gets the 404 of a
    random id, and nothing changes; a subject teacher of class X cannot list a 9A student's
    enrolments."""
    ids = SW.ensure_students(world)
    SW.configure_keyring()
    ct = world.person("class_teacher")
    dq = _dq()
    run_id = dq.call(world.a, dq.dq.run_checks).id  # requested by the office admin
    flag = _m5().world_manual_flag(world, "s9c")
    before = W.audit_events(admin_engine, world.a.tenant_id)
    for method, template, hidden, params, body in (
        ("GET", "/api/v1/students/{}/consents", ids["s9c"], None, None),
        (
            "GET",
            "/api/v1/sections/{}/attendance/month",
            world.a.ids["section_9c"],
            {"month": "2026-09"},
            None,
        ),
        ("GET", "/api/v1/dq/runs/{}", run_id, None, None),
        ("POST", "/api/v1/insights/flags/{}/close", flag.id, None, {"reason": "improved"}),
    ):
        answers = [
            api.call(
                ct,
                method,
                template.format(target),
                params=params,
                json=body,
                headers={"If-Match": 'W/"1"'},
            )
            for target in (hidden, uuid.uuid4())
        ]
        assert [a.status_code for a in answers] == [404, 404], (template, answers[0].text)
        assert answers[0].json()["detail"] == answers[1].json()["detail"], template
    assert W.audit_events(admin_engine, world.a.tenant_id) == before, "nothing changed or read"
    # The run's own requester and an in-scope reader still reach their objects.
    assert (
        api.call(world.person("office_admin"), "GET", f"/api/v1/dq/runs/{run_id}").status_code
        == 200
    )
    assert api.call(ct, "GET", f"/api/v1/students/{ids['s9a']}/consents").status_code == 200
    teacher = world.person("teacher")  # subject teacher of class X
    assert (
        api.call(teacher, "GET", f"/api/v1/students/{ids['s10a']}/enrollments").status_code == 200
    )
    hidden = api.call(teacher, "GET", f"/api/v1/students/{ids['s9a']}/enrollments")
    random = api.call(teacher, "GET", f"/api/v1/students/{uuid.uuid4()}/enrollments")
    assert hidden.status_code == random.status_code == 404
    assert hidden.json()["detail"] == random.json()["detail"]


def test_SEC_001_flag_lists_never_show_other_school(world: Any, api: Any) -> None:
    b_flag = _m5().b_flag(world)
    res = api.call(
        world.person("principal"),
        "GET",
        "/api/v1/insights/flags",
        params={"view": "all", "limit": 200},
    )
    assert res.status_code == 200
    assert str(b_flag) not in {f["id"] for f in res.json()["data"]}


def test_SEC_001_tally_lists_never_show_other_school(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    """M6 (ADR-0032): school B's agent, ledger and dues never appear in school A's lists."""
    b_party = str(_b_tally(world, "bola_tally_party"))
    b_device = str(_b_tally(world, "bola_tally_device"))
    owner = world.person("owner")
    with _tally().flag_on(admin_engine, world.a.tenant_id):
        devices = api.call(owner, "GET", "/api/v1/tally/devices")
        parties = api.call(owner, "GET", "/api/v1/tally/parties", params={"limit": 200})
        dues = api.call(owner, "GET", "/api/v1/tally/dues", params={"limit": 200})
        status = api.call(owner, "GET", "/api/v1/tally/status")
    assert devices.status_code == 200
    assert parties.status_code == 200
    assert dues.status_code == 200
    assert b_device not in {d["id"] for d in devices.json()}
    assert b_party not in {p["id"] for p in parties.json()["data"]}
    assert "Synthetic Other School Ledger" not in parties.text + dues.text
    # The status counts exactly the ledgers school A can list (none of school B).
    assert status.json()["parties"] == len(parties.json()["data"])


# --- ADR-0034: one person's conversations and memory are theirs alone (FR-KB-012, SEC-015) ------


def test_SEC_015_another_persons_conversation_and_memory_in_the_same_school_are_404(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    kb = _ask_support()
    owner, other = world.person("principal"), world.person("office_staff")
    cid = kb.conversation_row(world.a, owner)
    item = kb.memory_row(world.a, owner)
    before = W.audit_events(admin_engine, world.a.tenant_id)
    for method, path, body in (
        ("GET", f"/api/v1/knowledge/conversations/{cid}", None),
        ("PATCH", f"/api/v1/knowledge/conversations/{cid}", {"pinned": True}),
        ("DELETE", f"/api/v1/knowledge/conversations/{cid}", None),
        ("PATCH", f"/api/v1/knowledge/memories/{item}", {"text": "Keep answers short"}),
        ("DELETE", f"/api/v1/knowledge/memories/{item}", None),
        ("POST", f"/api/v1/knowledge/memories/{item}/confirm", None),
    ):
        res = api.call(other, method, path, json=body, headers={"If-Match": 'W/"1"'})
        assert res.status_code == 404, (method, path, res.text)
    listed = api.call(other, "GET", "/api/v1/knowledge/conversations").json()["data"]
    assert str(cid) not in {c["id"] for c in listed}
    memories = api.call(other, "GET", "/api/v1/knowledge/memories").json()["data"]
    assert str(item) not in {m["id"] for m in memories}
    assert W.audit_events(admin_engine, world.a.tenant_id) == before, "nothing changed"
    # The owner still sees both.
    assert api.call(owner, "GET", f"/api/v1/knowledge/conversations/{cid}").status_code == 200
    assert str(item) in {
        m["id"] for m in api.call(owner, "GET", "/api/v1/knowledge/memories").json()["data"]
    }


def test_SEC_001_conversation_and_memory_lists_never_show_other_school(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    b_conversation, b_memory = _b_conversation(world), _b_memory(world)
    owner = world.person("owner")
    conversations = api.call(owner, "GET", "/api/v1/knowledge/conversations")
    assert conversations.status_code == 200
    assert str(b_conversation) not in {c["id"] for c in conversations.json()["data"]}
    memories = api.call(owner, "GET", "/api/v1/knowledge/memories")
    assert memories.status_code == 200
    assert str(b_memory) not in {m["id"] for m in memories.json()["data"]}


# --- FT-02 (ADR-0060): a subject teacher reaches only their allocated section and subject -----


def test_SEC_015_subject_teacher_reaches_only_allocated_section_and_subject(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    """The world's teacher is allocated class X ``Maths`` in 10A. Another section's marks are
    404 like a random section (read and write), another subject of 10A is refused per entry
    (422 ``subject_not_allocated``) and never shown, and school B's section is 404."""
    subjects = _subjects()
    subjects.world_subject(world)
    other = subjects.world_other_subject(world)
    ids = SW.ensure_students(world)
    teacher = world.person("teacher")
    exam_id = _m5().world_exam(world)

    def marks(section: uuid.UUID | str) -> str:
        return f"/api/v1/sections/{section}/exams/{exam_id}/marks"

    def entry(student: str, **extra: Any) -> dict[str, Any]:
        return {
            "entries": [
                {"student_id": str(ids[student]), "max_marks": "50", "marks": "10", **extra}
            ]
        }

    for section in (world.a.ids["section_9a"], world.a.ids["section_9c"]):
        hidden = api.call(teacher, "GET", marks(section))
        random = api.call(teacher, "GET", marks(uuid.uuid4()))
        assert hidden.status_code == random.status_code == 404, hidden.text
        assert hidden.json()["detail"] == random.json()["detail"]
        write = api.call(teacher, "POST", marks(section), json=entry("s9a", subject="Maths"))
        assert write.status_code == 404, write.text
        history = api.call(teacher, "GET", marks(section) + "/history")
        assert history.status_code == 404
    before = W.audit_events(admin_engine, world.a.tenant_id, "marks.recorded")
    refused = api.call(
        teacher,
        "POST",
        marks(world.a.ids["section_10a"]),
        json=entry("s10a", subject="Synthetic", subject_id=str(other)),
    )
    assert refused.status_code == 422, refused.text
    assert [e["code"] for e in refused.json()["errors"]] == ["subject_not_allocated"]
    assert W.audit_events(admin_engine, world.a.tenant_id, "marks.recorded") == before
    ok = api.call(
        teacher, "POST", marks(world.a.ids["section_10a"]), json=entry("s10a", subject="maths")
    )
    assert ok.status_code == 200, ok.text
    # Another recorder writes the other subject; the teacher's grid never shows it.
    principal = world.person("principal")
    other_write = api.call(
        principal,
        "POST",
        marks(world.a.ids["section_10a"]),
        json=entry("s10a", subject="Synthetic Science"),
    )
    assert other_write.status_code == 200, other_write.text
    grid = api.call(teacher, "GET", marks(world.a.ids["section_10a"]))
    assert grid.status_code == 200
    body = grid.json()
    assert body["subject_scope"] == "allocated"
    assert [c["subject"] for c in body["columns"]] == ["Maths"]
    shown = {m["subject"] for s in body["students"] for m in s["marks"]}
    assert shown <= {"Maths"}
    assert all(s["percent"] is None for s in body["students"])
    b_section = api.call(teacher, "GET", marks(world.b.ids["section_10a"]))
    assert b_section.status_code == 404
    attendance = api.call(
        teacher, "GET", f"/api/v1/sections/{world.a.ids['section_10a']}/attendance"
    )
    assert attendance.status_code == 403  # lead default D88: no attendance read


def _exam_dues() -> ModuleType:
    """tests/fees/exam_dues_security_support.py (FR-FEE-143..157, D89)."""
    name = "sos_test_fees_exam_dues_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "exam_dues_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def test_SEC_001_other_school_exam_key_is_404_like_an_unknown_one(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    """FR-FEE-158 (D89): the "before exams" routes take the exam as a query key; another
    school's exam answers 404 exactly like a random one (no existence leak)."""
    principal = world.person("principal")
    for method, path, body in _exam_dues().bola_cases(world, admin_engine):
        random_key = f"exam:{uuid.uuid4()}"
        if body is None:
            random_path, random_body = path.split("exam=")[0] + f"exam={random_key}", None
        else:
            random_path, random_body = path, {"exam": random_key}
        with _module_on(path, world):
            res = api.call(principal, method, path, json=body)
            fake = api.call(principal, method, random_path, json=random_body)
        assert res.status_code == 404, f"{method} {path}: {res.status_code} {res.text}"
        assert fake.status_code == 404
        assert res.json()["code"] == fake.json()["code"]


# --- FR-QA5-180: every read that takes a section, class or student id, scoped callers ------------

# The ids a sweep puts in a parameter, per caller: each is outside that caller's scope (the class
# teacher reaches section 9A only, the subject teacher class X only; tests/api/world.py).
_SWEEP_PARAMS = ("section_id", "class_id", "student_id")
_SWEEP_SKIP = ("/api/v1/platform/", "/api/v1/fleet/", "/api/v1/public/", "/api/v1/webhooks/")


def _sweep_ids(world: Any, role: str) -> dict[str, uuid.UUID]:
    ids = SW.ensure_students(world)
    if role == "class_teacher":
        return {
            "section_id": world.a.ids["section_9c"],
            "class_id": world.a.ids["class_x"],
            "student_id": ids["s9c"],
        }
    return {
        "section_id": world.a.ids["section_9a"],
        "class_id": world.a.ids["class_ix"],
        "student_id": ids["s9c"],
    }


def _sweep_value(world: Any, name: str, schema: dict[str, Any]) -> str | None:
    """A valid value for a required parameter the sweep does not aim at, or None (skip)."""
    today = dt.datetime.now(dt.UTC).date()
    options = [schema, *schema.get("anyOf", [])]
    kinds = {(o.get("type"), o.get("format")) for o in options}
    enums = [str(o["enum"][0]) for o in options if "enum" in o]
    by_name = {
        "academic_year_id": str(world.a.ids["year"]),
        "year_id": str(world.a.ids["year"]),
        "month": today.strftime("%Y-%m"),
    }
    by_kind = {
        ("string", "date"): today.isoformat(),
        ("boolean", None): "false",
        ("integer", None): str(schema.get("minimum", 1)),
    }
    if name in by_name:
        return by_name[name]
    if enums:
        return enums[0]
    return next((v for k, v in by_kind.items() if k in kinds), None)


def _sweep_routes() -> list[tuple[str, list[str], list[str]]]:
    """(path, aimed path params, aimed query params) of every school GET taking such an id."""
    doc = W.shared_app().openapi()
    out = []
    for path, ops in doc["paths"].items():
        op = ops.get("get")
        if op is None or path.startswith(_SWEEP_SKIP):
            continue
        params = op.get("parameters", [])
        in_path = [p["name"] for p in params if p["in"] == "path"]
        aimed_path = [p for p in in_path if p in _SWEEP_PARAMS]
        if set(in_path) - set(aimed_path):
            continue  # another object in the path: test_SEC_001_other_school_ids_are_404
        aimed_query = [
            p["name"] for p in params if p["in"] == "query" and p["name"] in _SWEEP_PARAMS
        ]
        if aimed_path or aimed_query:
            out.append((path, aimed_path, aimed_query))
    return out


def _required(params: list[dict[str, Any]], name: str) -> bool:
    return any(p["name"] == name and p.get("required") for p in params)


@pytest.mark.parametrize("role", ["class_teacher", "teacher"])
def test_FR_QA5_180_scoped_reads_never_answer_a_child_outside_scope(
    world: Any, api: Any, role: str
) -> None:
    """Every school GET that takes a section, class or student id, in its path or its query
    string, asked by a scoped teacher with an id outside their scope: refused, or an answer that
    names no child of that section, class or student (SEC-015, invariant 3)."""
    SW.ensure_students(world)
    who = world.person(role)
    aimed = _sweep_ids(world, role)
    hidden = ["Synthetica Lakshmi Devi"] + (
        ["Synthetica Ravi Teja"] if role == "class_teacher" else ["Synthetica Venkata Sai"]
    )
    doc = W.shared_app().openapi()
    leaks, asked = [], 0
    for path, in_path, in_query in _sweep_routes():
        params = doc["paths"][path]["get"].get("parameters", [])
        query: dict[str, str] = {}
        complete = True
        for p in params:
            if p["in"] != "query":
                continue
            if p["name"] in in_query:
                query[p["name"]] = str(aimed[p["name"]])
            elif p.get("required"):
                value = _sweep_value(world, p["name"], p.get("schema", {}))
                if value is None:
                    complete = False
                    break
                query[p["name"]] = value
        if not complete:
            continue
        url = path
        for name in in_path:
            url = url.replace("{" + name + "}", str(aimed[name]))
        choices: list[str | None] = [*in_query] or [None]
        for chosen in choices:
            # One aimed query parameter at a time; the others left out where they may be.
            q = {
                k: v
                for k, v in query.items()
                if k not in in_query or k == chosen or _required(params, k)
            }
            with _module_on(path, world):
                res = api.call(who, "GET", url, params=q)
            asked += 1
            if res.status_code < 300 and any(name in res.text for name in hidden):
                leaks.append(f"{path} {q} -> {res.status_code}")
    assert asked > 50, asked
    assert not leaks, leaks


# Reads and prints that take the id in the body (SEC-008), with the rest of a valid body.
_BODY_READS: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("/api/v1/messages/search", "student_id", {}),
    ("/api/v1/exports/consent-forms", "section_id", {}),
    ("/api/v1/exports/consent-forms", "student_id", {}),
    ("/api/v1/exports/apaar-consent-forms", "section_id", {}),
    ("/api/v1/exports/apaar-consent-forms", "student_id", {}),
    ("/api/v1/exports/readiness-slips", "section_id", {"profile_key": "bseap-ssc-2027"}),
    ("/api/v1/exports/readiness-slips", "student_id", {"profile_key": "bseap-ssc-2027"}),
)


@pytest.mark.parametrize("role", ["class_teacher", "teacher"])
def test_FR_QA5_180_body_ids_outside_scope_are_refused_like_path_ids(
    world: Any, api: Any, role: str
) -> None:
    """A section or student outside the caller's scope named in a body: refused (no print job
    queued), or an answer that names no child of it (SEC-015)."""
    who = world.person(role)
    aimed = _sweep_ids(world, role)
    hidden = ["Synthetica Lakshmi Devi"] + (
        ["Synthetica Ravi Teja"] if role == "class_teacher" else ["Synthetica Venkata Sai"]
    )
    for path, field_name, rest in _BODY_READS:
        body = {**rest, field_name: str(aimed[field_name])}
        res = api.call(who, "POST", path, json=body, headers={"Idempotency-Key": uuid.uuid4().hex})
        assert res.status_code != 202, (path, field_name, res.text)
        if res.status_code < 300:
            assert not any(name in res.text for name in hidden), (path, field_name)
