"""API contract guards, checked on every route of the live app (audit 2026-10-06, API4/API3/API6).

The route-by-route audit (docs/security/audit-2026-10-06-api-routes.md) found its issues by hand;
these checks keep the classes of issue from coming back. Each walks ``app.routes`` (not the docs),
so a new route is covered the day it is added. An exception needs an entry in the allowlist next
to the check, with the reason.

1. Every request body model (and every model nested in one) forbids unknown fields (API3, mass
   assignment).
2. Every string in a request body is bounded: a ``max_length``, or an anchored pattern whose
   quantifiers are all bounded. Every list, set and dict in a body has a ``max_length`` (API4).
3. Every list route caps ``limit`` at 200 (docs/09 §2), in the query or in the search body.
4. Every path parameter is a UUID, or a bounded, pattern-checked key (API1, input validation).
5. No response model carries a field named like a secret, a credential or a storage location
   (API3), except the one-time secrets listed with their reason.
6. Every POST that creates a resource or starts a job accepts ``Idempotency-Key`` (docs/09 §2,
   API6).
7. Every PUT/PATCH on a versioned resource (its response has ``version``) honours ``If-Match``
   (docs/09 §2, API6). Where the route keeps it optional for the web's sake it is still honoured
   when sent; the route's own test proves that.
"""

from __future__ import annotations

import re
import types
import typing
import uuid
from collections.abc import Iterator
from enum import Enum
from typing import Any, Literal, Union, get_args, get_origin

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from pydantic import BaseModel
from pydantic.fields import FieldInfo
from tests.security.test_route_enumeration import api_routes

from app.main import create_app

MAX_LIMIT = 200


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return create_app()


# --- helpers ---------------------------------------------------------------------------------


def _models(annotation: Any, seen: set[type[BaseModel]]) -> Iterator[type[BaseModel]]:
    """Every BaseModel reachable from ``annotation`` (unions, containers, nested fields)."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if annotation in seen:
            return
        seen.add(annotation)
        yield annotation
        for field in annotation.model_fields.values():
            yield from _models(field.annotation, seen)
        return
    for arg in get_args(annotation):
        yield from _models(arg, seen)


def body_models(route: APIRoute) -> list[type[BaseModel]]:
    if route.body_field is None:
        return []
    return list(_models(route.body_field.field_info.annotation, set()))


def response_models(route: APIRoute) -> list[type[BaseModel]]:
    return list(_models(route.response_model, set()))


def _all_dependants(dep: Dependant) -> Iterator[Dependant]:
    yield dep
    for sub in dep.dependencies:
        yield from _all_dependants(sub)


def _dependency_names(route: APIRoute) -> set[str]:
    return {
        getattr(d.call, "__name__", type(d.call).__name__)
        for d in _all_dependants(route.dependant)
        if d.call is not None
    }


def _header_names(route: APIRoute) -> set[str]:
    return {
        (p.alias or p.name).lower()
        for d in _all_dependants(route.dependant)
        for p in d.header_params
    }


# Constraint discovery: StringConstraints, annotated_types.MaxLen, FieldInfo and pydantic's
# general metadata all expose ``max_length`` / ``pattern`` attributes.
def _max_length(metadata: list[Any]) -> int | None:
    for m in metadata:
        if isinstance(m, FieldInfo):
            found = _max_length(list(m.metadata))
            if found is not None:
                return found
        value = getattr(m, "max_length", None)
        if isinstance(value, int):
            return value
    return None


def _pattern(metadata: list[Any]) -> str | None:
    for m in metadata:
        if isinstance(m, FieldInfo):
            found = _pattern(list(m.metadata))
            if found is not None:
                return found
        value = getattr(m, "pattern", None)
        if isinstance(value, str):
            return value
    return None


_CLASS = re.compile(r"\[(?:\\.|[^\]\\])*\]")
_ESCAPE = re.compile(r"\\.")


def bounded_pattern(pattern: str) -> bool:
    """An anchored regex whose quantifiers are all bounded matches only short strings."""
    if not (pattern.startswith("^") and pattern.endswith("$")):
        return False
    core = _CLASS.sub("x", _ESCAPE.sub("x", pattern))
    return not re.search(r"[*+]|\{\d*,\}", core)


def _unbounded(annotation: Any, metadata: list[Any], where: str) -> Iterator[str]:
    """Yield a description of each unbounded string or container inside ``annotation``."""
    origin = get_origin(annotation)
    if origin is typing.Annotated:
        inner, *extra = get_args(annotation)
        yield from _unbounded(inner, [*metadata, *extra], where)
        return
    if origin in (Union, types.UnionType):
        for arg in get_args(annotation):
            if arg is not type(None):
                yield from _unbounded(arg, metadata, where)
        return
    if annotation is str:
        if _max_length(metadata) is None and not (
            (p := _pattern(metadata)) is not None and bounded_pattern(p)
        ):
            yield f"{where}: string without max_length"
        return
    if origin in (list, set, frozenset, tuple, dict):
        if _max_length(metadata) is None and origin is not tuple:
            yield f"{where}: {origin.__name__} without max_length"
        for i, arg in enumerate(get_args(annotation)):
            if arg is not Ellipsis:
                yield from _unbounded(
                    arg, [], f"{where}[{'key' if origin is dict and i == 0 else 'item'}]"
                )
        return
    # BaseModel (walked separately), Literal, Enum, numbers, dates, UUIDs, bools: bounded.
    if origin is Literal or (isinstance(annotation, type) and issubclass(annotation, Enum)):
        return


# --- 1. extra="forbid" -------------------------------------------------------------------------


def test_API3_every_request_body_model_forbids_unknown_fields(app: FastAPI) -> None:
    problems = sorted(
        {
            f"{m.__module__}.{m.__qualname__}"
            for _, _, route in api_routes(app)
            for m in body_models(route)
            if m.model_config.get("extra") != "forbid"
        }
    )
    assert problems == []


# --- 2. bounded strings and containers ------------------------------------------------------------


def test_API4_every_string_and_array_in_a_request_body_is_bounded(app: FastAPI) -> None:
    problems: set[str] = set()
    for _, _, route in api_routes(app):
        for model in body_models(route):
            for name, field in model.model_fields.items():
                where = f"{model.__module__}.{model.__qualname__}.{name}"
                problems.update(_unbounded(field.annotation, list(field.metadata), where))
    assert sorted(problems) == []


def test_API4_every_string_and_list_in_a_query_is_bounded(app: FastAPI) -> None:
    """The same rule for query parameters: a cursor, a filter or a repeated (list) parameter has
    a ``max_length``, a bounded pattern or a closed Literal/Enum type (audit 2026-11 H)."""
    problems: set[str] = set()
    for method, path, route in api_routes(app):
        for d in _all_dependants(route.dependant):
            for p in d.query_params:
                info = p.field_info
                where = f"{method} {path} ?{p.alias or p.name}"
                problems.update(_unbounded(info.annotation, list(info.metadata), where))
    assert sorted(problems) == []


def test_bounded_pattern_helper() -> None:
    assert bounded_pattern(r"^[a-z][a-z0-9_]{1,63}$")
    assert bounded_pattern(r"^\+?[0-9]{10,13}$")
    assert not bounded_pattern(r"^[^\x00-\x1f]*$")
    assert not bounded_pattern(r"^[a-z]+$")
    assert not bounded_pattern(r"^[a-z]{2,}$")
    assert not bounded_pattern(r"[a-z]{2}")


# --- 3. list routes cap limit ------------------------------------------------------------------


def _is_page(route: APIRoute) -> bool:
    model = route.response_model
    return (
        isinstance(model, type)
        and issubclass(model, BaseModel)
        and ("next_cursor" in model.model_fields)
    )


def _limit_cap(route: APIRoute) -> int | None:
    """The upper bound of ``limit`` in the query or the body (None when there is none)."""
    for d in _all_dependants(route.dependant):
        for p in d.query_params:
            if p.name == "limit":
                caps = [getattr(m, "le", None) for m in p.field_info.metadata]
                return next((c for c in caps if c is not None), None)
    for model in body_models(route):
        field = model.model_fields.get("limit")
        if field is not None:
            caps = [getattr(m, "le", None) for m in field.metadata]
            return next((c for c in caps if c is not None), None)
    return None


# Page responses without a ``limit``, with the reason the list is bounded anyway.
UNPAGED_LISTS = {
    ("POST", "/api/v1/classes/defaults"): "the fixed default class catalog",
    ("GET", "/api/v1/tenant/billing/invoices"): "the last 24 invoices",
    ("GET", "/api/v1/knowledge/memories"): "a person's own items, capped (409 memory_full)",
    ("GET", "/api/v1/platform/plans"): "the plan catalogue (operators only)",
    ("GET", "/api/v1/platform/ai-bundles"): "the AI bundle catalogue (operators only)",
    ("GET", "/api/v1/platform/flags"): "the feature flag catalogue (operators only)",
    ("GET", "/api/v1/platform/tenants/{tenant_id}/owners"): "one school's owners (operators only)",
    # Reported (audit 2026-10-06 R-14): one row per school, not paged; the operator UI reads the
    # whole list. Paging it changes the operator UI.
    ("GET", "/api/v1/platform/deployments"): "one row per school (operators only; R-14)",
    # Reported (R-14): the service returns the newest 200 and says there is no next page.
    ("GET", "/api/v1/platform/announcements"): "newest 200 (operators only; R-14)",
    ("GET", "/api/v1/platform/break-glass-requests"): "newest 200 (operators only; R-14)",
}


def test_API4_every_list_route_caps_limit(app: FastAPI) -> None:
    problems: list[str] = []
    for method, path, route in api_routes(app):
        has_limit = any(
            p.name == "limit" for d in _all_dependants(route.dependant) for p in d.query_params
        ) or any("limit" in m.model_fields for m in body_models(route))
        if not (_is_page(route) or has_limit):
            continue
        cap = _limit_cap(route)
        if cap is None and not has_limit and (method, path) in UNPAGED_LISTS:
            continue
        if cap is None or cap > MAX_LIMIT:
            problems.append(f"{method} {path}: limit cap {cap}")
    assert problems == []
    routes = {(m, p) for m, p, _ in api_routes(app)}
    assert set(UNPAGED_LISTS) <= routes, "remove entries for routes that no longer exist"


# --- 4. path parameters ------------------------------------------------------------------------

# Path parameters that are not UUIDs, with the reason.
NON_UUID_PATH_PARAMS = {
    # FT-10: a board marks or second-exam profile key (bounded, pattern-checked configuration).
    ("PUT", "/api/v1/board-marks/{profile_key}/sources", "profile_key"),
    ("GET", "/api/v1/board-marks/{profile_key}/sections/{section_id}", "profile_key"),
    ("GET", "/api/v1/board-marks/{profile_key}/sections/{section_id}/best-of-two", "profile_key"),
    ("GET", "/api/v1/exports/board-marks/{profile_key}/sheet", "profile_key"),
    ("GET", "/api/v1/exports/second-exam/{profile_key}/sheet", "profile_key"),
    # Feature-flag keys are a bounded, pattern-checked catalog key (FlagKey).
    ("PUT", "/api/v1/platform/flags/{key}", "key"),
    ("PUT", "/api/v1/platform/flags/{key}/tenants/{tenant_id}", "key"),
    ("DELETE", "/api/v1/platform/flags/{key}/tenants/{tenant_id}", "key"),
    # A spreadsheet row number inside an import the caller already reaches (bounded int).
    ("PATCH", "/api/v1/imports/{import_id}/sheet/rows/{row_no}", "row_no"),
    ("PUT", "/api/v1/imports/{import_id}/rows/{row_no}/match", "row_no"),
    # A readiness profile key: a bounded, pattern-checked configuration key (ADR-0040).
    ("GET", "/api/v1/dq/readiness/{profile_key}", "profile_key"),
    ("GET", "/api/v1/dq/readiness/{profile_key}/students", "profile_key"),
    ("GET", "/api/v1/dq/readiness/{profile_key}/students/{student_id}", "profile_key"),
    ("POST", "/api/v1/dq/readiness/{profile_key}/runs", "profile_key"),
    ("GET", "/api/v1/dq/readiness/{profile_key}/slips", "profile_key"),
    # R3-1D: a portal calendar event key (ADR-0053), bounded and pattern-checked; it names a
    # calendar file event or the school's own event, found only inside the caller's school.
    ("PUT", "/api/v1/dq/calendar/{event_key}", "event_key"),
    ("DELETE", "/api/v1/dq/calendar/{event_key}", "event_key"),
    # FO-01/FO-03: follow-ups per readiness profile and the UDISE+ to-do item key (a kind and
    # the uuid of the record it comes from), bounded and pattern-checked; derived only from the
    # caller's own reach.
    ("GET", "/api/v1/dq/readiness/{profile_key}/follow-ups", "profile_key"),
    ("POST", "/api/v1/dq/readiness/{profile_key}/follow-ups", "profile_key"),
    ("GET", "/api/v1/dq/readiness/{profile_key}/follow-ups/{student_id}", "profile_key"),
    ("PUT", "/api/v1/dq/udise-todo/{item_key}", "item_key"),
    ("DELETE", "/api/v1/dq/udise-todo/{item_key}", "item_key"),
    # R2-1A: a certificate verification code (ADR-0045), bounded; the guard shape-checks it.
    ("GET", "/api/v1/public/certificates/{code}", "code"),
    # R2-2D: the Razorpay webhook route value (ADR-0047 decision 3), bounded; the guard resolves.
    ("POST", "/api/v1/webhooks/razorpay/{route}", "route"),
    # FP-12: the relay route key (ADR-0070), bounded and pattern-checked; the guard resolves it.
    ("GET", "/api/v1/webhooks/meta-relay/{route}", "route"),
    ("POST", "/api/v1/webhooks/meta-relay/{route}", "route"),
    # R3-1B: a breach draft's template key (family_notice or board_outline), bounded.
    ("GET", "/api/v1/privacy/breaches/{breach_id}/drafts/{draft}", "draft"),
    # R3-1C: the disclosure link key (ADR-0051), bounded; the guard shape-checks and resolves it;
    # a published document's number (bounded int).
    ("GET", "/api/v1/public/disclosure/{key}", "key"),
    ("GET", "/api/v1/public/disclosure/{key}/documents/{n}", "key"),
    ("GET", "/api/v1/public/disclosure/{key}/documents/{n}", "n"),
    # D73: a cited page number inside a document the caller reaches (bounded int).
    ("GET", "/api/v1/documents/{document_id}/pages/{n}", "n"),
    # R3-1A: notice template keys and letter keys are closed Literal enums (ADR-0048).
    ("GET", "/api/v1/privacy/templates/{key}/preview", "key"),
    ("POST", "/api/v1/privacy/templates/{key}/pdf", "key"),
    ("GET", "/api/v1/privacy/requests/{request_id}/letters/{letter}", "letter"),
    # FA-08: fix-owner letters per readiness profile (bounded, pattern-checked); the letter key
    # is a closed Literal enum.
    ("GET", "/api/v1/dq/readiness/{profile_key}/fix-letters", "profile_key"),
    ("GET", "/api/v1/dq/readiness/{profile_key}/parent-letters", "profile_key"),
    ("GET", "/api/v1/dq/readiness/{profile_key}/class-list", "profile_key"),
    ("GET", "/api/v1/dq/readiness/{profile_key}/board-letter", "profile_key"),
    ("POST", "/api/v1/dq/readiness/{profile_key}/fix-letters/{letter_key}/sent", "profile_key"),
    ("POST", "/api/v1/dq/readiness/{profile_key}/fix-letters/{letter_key}/sent", "letter_key"),
}


def test_API1_every_path_parameter_is_a_uuid_or_a_bounded_key(app: FastAPI) -> None:
    problems: list[str] = []
    for method, path, route in api_routes(app):
        for p in route.dependant.path_params:
            ann = p.field_info.annotation
            if (method, path, p.name) in NON_UUID_PATH_PARAMS:
                meta = list(p.field_info.metadata)
                for arg in get_args(ann):
                    meta.append(arg)
                bounded = _max_length(meta) is not None or any(
                    getattr(m, "le", None) is not None for m in meta
                )
                if not bounded:
                    problems.append(f"{method} {path}: {p.name} is not bounded")
                continue
            if ann is not uuid.UUID:
                problems.append(f"{method} {path}: {p.name} is {ann}")
    assert problems == []


# --- 5. no secrets or storage keys in responses ------------------------------------------------

_SECRET_NAME = re.compile(
    r"(^|_)(key|token|secret|password|passwd|hmac|credential|credentials)$"
    r"|idp_subject|^sub$|storage|bucket|s3_|object_key|presign|private"
)

# Response fields whose names look like secrets, with the reason they may be returned.
RESPONSE_FIELD_ALLOWLIST = {
    # ADR-0066 (FR-HPC-001..FR-HPC-030): holistic progress card format, part, domain, item and
    # term codes.
    "app.hpc.schemas.HpcBatchDetailOut.format_key": "HPC format code",
    "app.hpc.schemas.HpcBatchOut.format_key": "HPC format code",
    "app.hpc.schemas.HpcCellOut.item_key": "HPC item code",
    "app.hpc.schemas.HpcClassFormatOut.format_key": "HPC format code",
    "app.hpc.schemas.HpcClassFormatOut.suggested_format_key": "HPC format code",
    "app.hpc.schemas.HpcDomainOut.key": "HPC domain code",
    "app.hpc.schemas.HpcFormatOut.key": "HPC format code",
    "app.hpc.schemas.HpcGridOut.format_key": "HPC format code",
    "app.hpc.schemas.HpcItemOut.key": "HPC item code",
    "app.hpc.schemas.HpcPartOut.key": "HPC part code (teacher, self, peer, parent, about_me)",
    "app.hpc.schemas.HpcProgressOut.format_key": "HPC format code",
    "app.hpc.schemas.HpcSavedCellOut.item_key": "HPC item code",
    "app.hpc.schemas.HpcTermOut.key": "term code (T1..T4)",
    # ADR-0061 (FR-ENQ-032): a stage or lost-reason code in the admission counts.
    "app.admissions.schemas.CountOut.key": "stage or lost-reason code",
    # FC-05 (ADR-0068): a committee role code of the catalogue.
    "app.compliance.committees_schemas.CommitteeRoleOut.key": "committee role code",
    # FC-07 (FR-COMP-024..045): inspection pack catalogue and item codes.
    "app.compliance.packs_schemas.InspectionPackOut.pack_key": "inspection pack code",
    "app.compliance.packs_schemas.InspectionPackDetailOut.pack_key": "inspection pack code",
    "app.compliance.packs_schemas.InspectionPackItemOut.key": "inspection pack item code",
    "app.compliance.packs_schemas.InspectionPackReadinessOut.key": "inspection pack code",
    # R3-1A privacy (ADR-0048): template, record-class and letter catalog keys.
    "app.privacy.schemas.PrivacyErasurePlanRowOut.class_key": "record class code",
    "app.privacy.schemas.PrivacyErasureResultRowOut.class_key": "record class code",
    "app.privacy.schemas.PrivacyRecordClassOut.key": "record class code",
    "app.privacy.schemas.PrivacyTemplateOut.key": "notice template code",
    "app.privacy.schemas.PrivacyNoticeOut.template_key": "notice template code",
    # FC-03 (FR-DPDP-053): readiness checklist item code.
    "app.privacy.readiness_schemas.ReadinessChecklistItemOut.key": "readiness item code",
    # Catalog and code keys, not credentials.
    "app.admin.schemas.RetentionCategoryOut.key": "retention category code",
    # ADR-0063: the fee financing partner catalogue code (financing.yaml).
    "app.fees.financing_schemas.CatalogueEntryOut.key": "financing partner catalogue code",
    "app.fees.financing_schemas.PartnerOut.partner_key": "financing partner catalogue code",
    "app.students.schemas.AttributeOut.key": "attribute catalog key",
    # FT-10: board marks profile, component and portal calendar event codes.
    "app.dq.board_marks_schemas.BoardMarksProfileOut.key": "board marks profile code",
    "app.dq.board_marks_schemas.MarksComponentOut.key": "marks component code",
    "app.dq.board_marks_schemas.ComponentMarkOut.key": "marks component code",
    "app.dq.board_marks_schemas.BoardMarkSourceOut.component_key": "marks component code",
    "app.dq.board_marks_schemas.BoardMarksWindowOut.event_key": "portal calendar event code",
    "app.dq.board_marks_schemas.BoardMarksSectionOut.profile_key": "board marks profile code",
    "app.dq.board_marks_schemas.BestOfTwoOut.profile_key": "second-exam profile code",
    "app.students.second_exam_schemas.SecondExamSchemeOut.key": "second-exam rules code",
    # FO-10: board candidate scheme and subject group codes (board_catalogue.yaml).
    "app.students.board_candidate_schemas.BoardSchemeOut.key": "board scheme code",
    "app.students.board_candidate_schemas.BoardSubjectGroupOut.key": "subject group code",
    # ADR-0071 (CBSE Classes XI and XII): catalogue and configuration codes, no secrets.
    "app.students.board_candidate_schemas.BoardExclusiveOut.key": "combination set code",
    "app.students.senior_schemas.SeniorExclusiveOut.key": "combination set code",
    "app.students.senior_schemas.SeniorGroupOut.key": "CBSE subject group letter",
    "app.students.senior_schemas.SeniorTemplateOut.key": "starter stream code",
    "app.students.senior_schemas.StreamOut.template_key": "starter stream code",
    "app.students.senior_schemas.SeniorCatalogueOut.scheme_key": "board scheme code",
    "app.students.senior_schemas.PrecheckOut.profile_key": "DQ pre-check profile code",
    "app.students.senior_schemas.PrecheckOut.scheme_key": "board scheme code",
    "app.certificates.schemas.CertificateTypeOut.key": "certificate type code",
    "app.certificates.schemas.InputOut.key": "certificate input code",
    "app.certificates.schemas.PrintedField.key": "printed field code",
    "app.certificates.schemas.ContentLine.key": "printed field code",
    "app.certificates.schemas.Blocker.attribute_key": "attribute catalog key",
    "app.certificates.schemas.PreviewWarning.attribute_key": "attribute catalog key",
    # FT-08 (D85): the TC input a "From SchoolOS" value is for.
    "app.certificates.schemas.TcInputSuggestion.key": "certificate input code",
    # R2-1A (ADR-0045): TC format codes and printed line codes.
    "app.certificates.schemas.CertificateFormatOut.key": "TC format code",
    "app.certificates.schemas.FormatLineOut.key": "printed line code",
    "app.certificates.schemas.CertificateTypeOut.format_key": "TC format code",
    "app.certificates.schemas.CertificatePreview.format_key": "TC format code",
    "app.certificates.schemas.CertificateOut.format_key": "TC format code",
    "app.dq.schemas.FindingOut.attribute_key": "attribute catalog key",
    # FO-06 / FO-11: enrolment statistics table and column codes, scheme codes.
    "app.exports.pack_schemas.EnrolmentStatsColumnOut.key": "count column code",
    "app.exports.pack_schemas.EnrolmentStatsTableOut.key": "count table code",
    "app.exports.pack_schemas.EnrolmentStatsGapOut.attribute_key": "attribute catalog key",
    "app.exports.pack_schemas.SchemeOut.key": "scheme code (schemes.yaml)",
    # FT-03 / FT-04 (D89): assessment scheme, term, component, exam type and period codes.
    "app.academics.report_card_schemas.AssessmentSchemeOut.key": "assessment scheme code",
    "app.academics.report_card_schemas.AssessmentTermOut.key": "term code (T1..T4)",
    "app.academics.report_card_schemas.AssessmentComponentOut.key": "scheme component code",
    "app.academics.report_card_schemas.AssessmentExamTypeOut.key": "scheme exam type code",
    "app.academics.report_card_schemas.ComponentScoreOut.key": "scheme component code",
    "app.academics.report_card_schemas.PeriodOut.key": "period code (T1..T4, annual)",
    "app.academics.report_card_schemas.ClassSchemeOut.scheme_key": "assessment scheme code",
    "app.academics.report_card_schemas.SectionResultsOut.scheme_key": "assessment scheme code",
    "app.academics.report_card_schemas.ReportCardReadinessOut.scheme_key": "assessment scheme code",
    "app.academics.report_card_schemas.ReportCardBatchOut.scheme_key": "assessment scheme code",
    "app.academics.report_card_schemas.ReportCardBatchDetailOut.scheme_key": (
        "assessment scheme code"
    ),
    "app.academics.schemas.ExamOut.scheme_key": "assessment scheme code",
    "app.exports.pack_schemas.SchemeCertificatesOut.scheme_key": "scheme code (schemes.yaml)",
    # R3-1C (ADR-0051): disclosure format, section and item codes.
    "app.disclosure.schemas.DisclosureFormatOut.key": "disclosure format code",
    "app.disclosure.schemas.FormatSectionOut.key": "disclosure section code",
    "app.disclosure.schemas.FormatItemOut.key": "disclosure item code",
    "app.disclosure.schemas.FormatChoiceOut.key": "count table row or column code (FC-02)",
    "app.disclosure.schemas.PublicSectionOut.key": "disclosure section code",
    "app.disclosure.schemas.PublicItemOut.key": "disclosure item code",
    "app.disclosure.schemas.DisclosureDraftOut.format_key": "disclosure format code",
    "app.disclosure.schemas.SnapshotOut.format_key": "disclosure format code",
    "app.disclosure.schemas.SnapshotDetailOut.format_key": "disclosure format code",
    "app.dq.schemas.FindingValue.attribute_key": "attribute catalog key",
    "app.dq.schemas.FindingOut.profile_key": "DQ profile code",
    "app.dq.schemas.ProfileOut.key": "DQ profile code",
    # R3-1B (ADR-0049, ADR-0050): purpose codes and duty codes.
    "app.privacy.consents_schemas.PurposeOut.key": "consent purpose code",
    "app.privacy.consents_schemas.PurposeOut.suggested_key": "suggested purpose code",
    "app.privacy.consents_schemas.PurposeStateOut.key": "consent purpose code",
    "app.privacy.consents_schemas.PurposeSummaryOut.key": "consent purpose code",
    "app.privacy.consents_schemas.PurposeSuggestionOut.key": "suggested purpose code",
    "app.privacy.breach_schemas.DutyOut.key": "breach duty code",
    "app.privacy.breach_schemas.NextDutyOut.key": "breach duty code",
    "app.dq.schemas.SummaryOut.profile_key": "DQ profile code",
    "app.dq.schemas.RunOut.profile_key": "DQ profile code",
    "app.dq.schemas.ReadinessProfileOut.key": "DQ profile code",
    "app.dq.schemas.ReadinessFieldOut.attribute_key": "attribute catalog key",
    # R3-1D (ADR-0053): portal calendar event keys and readiness profile codes, not secrets.
    "app.dq.schemas.PortalWindowOut.event_key": "portal calendar event code",
    "app.dq.schemas.CalendarEventOut.event_key": "portal calendar event code",
    "app.dq.schemas.CalendarReadinessOut.profile_key": "DQ profile code",
    "app.dq.followup_schemas.FollowupListOut.profile_key": "DQ profile code",
    "app.dq.followup_schemas.FollowupHistoryOut.profile_key": "DQ profile code",
    "app.dq.followup_schemas.MovementItemOut.item_key": "UDISE+ to-do item code (kind:uuid)",
    # FO-02: readiness profile, attribute catalog and recipient role codes, not secrets.
    "app.dq.udise_schemas.UdiseCandidatesOut.profile_key": "DQ profile code",
    "app.dq.udise_schemas.UdiseRequestOut.profile_key": "DQ profile code",
    "app.dq.udise_schemas.UdiseRequestDetailOut.profile_key": "DQ profile code",
    # FA-08: fix-owner letter template and recipient role keys, and the profile code.
    "app.dq.fix_letter_schemas.FixLettersOut.profile_key": "DQ profile code",
    "app.dq.fix_letter_schemas.FixLetterOut.key": "letter template key",
    "app.dq.fix_letter_schemas.FixLetterRecipientOut.key": "recipient role key",
    "app.dq.udise_schemas.UdiseLineOut.attribute_key": "attribute catalog key",
    "app.dq.udise_schemas.UdiseRecipientOut.key": "recipient role code",
    "app.dq.udise_schemas.UdiseGroupOut.key": "field group code",
    "app.circulars.schemas.TaskOut.portal_event_key": "portal calendar event code",
    # FA-05 weekly brief: readiness profile and portal calendar event codes, not secrets.
    "app.brief.schemas.ReadinessLineOut.profile_key": "DQ profile code",
    "app.brief.schemas.DeadlineOut.event_key": "portal calendar event code",
    # FA-11 school side: the go-live step code from steps.yaml, not a secret.
    "app.golive.schemas.GoLiveStepOut.key": "go-live step code",
    "app.exports.schemas.ExportProfileOut.key": "export profile code",
    "app.exports.schemas.ExportOut.profile_key": "export profile code",
    "app.imports.schemas.Issue.message_key": "i18n message key",
    "app.imports.schemas.PresetOut.key": "import template library code (ADR-0041)",
    "app.insights.schemas.RuleSettingOut.key": "rule code",
    "app.notifications.schemas.NotificationOut.template_key": "i18n template key",
    # R2-1C (ADR-0043): catalogue template codes of WhatsApp messages, not secrets.
    "app.messaging.schemas.MessagingTemplateOut.template_key": "message catalogue code",
    "app.messaging.schemas.MessagingMessageOut.template_key": "message catalogue code",
    # R2-3G: the preview's id (bp_<uuid>) that pins the counts the sender confirms; it grants
    # nothing (the confirmation re-checks the caller and recomputes the audience).
    "app.messaging.sends.schemas.BroadcastPreviewOut.preview_token": "broadcast preview id",
    # R2-3J (FR-MSG-025): a digest of who would get a fee reminder; it grants nothing either.
    "app.messaging.sends.schemas.FeeReminderPreviewOut.preview_token": "fee reminder preview "
    "digest",
    # FP-02 (FR-MSG-048): a digest of who would get the closure message; it grants nothing.
    "app.messaging.sends.schemas.ClosurePreviewOut.preview_token": "closure preview digest",
    # FP-02 follow-up (FR-MSG-060): the same for "the school reopens".
    "app.messaging.sends.schemas.ClosureReopeningPreviewOut.preview_token": "reopening preview "
    "digest",
    # FR-FEE-143/155 (D89): exam choice codes (exam:<uuid>, calendar:<event key>) and the wave
    # preview's digest of who would get a message; neither grants anything.
    "app.fees.exam_dues_schemas.ExamChoiceOut.key": "exam choice code",
    # FR-FEE-227: the catalogue key of a versioned sibling rule example (siblings.yaml).
    "app.fees.sibling_schemas.SiblingRuleExample.key": "sibling rule example catalogue key",
    "app.messaging.sends.exam_wave_schemas.ExamWavePreviewOut.exam_key": "exam choice code",
    "app.messaging.sends.exam_wave_schemas.ExamWavePreviewOut.preview_token": "reminder wave "
    "preview digest",
    # FR-PUB-018, FR-PUB-024: a report card's marks column code (FA1, SA1) on the parent page,
    # and the digest of who would get "the report card is ready"; neither grants anything.
    "app.public.schemas.ParentReportCardColumnOut.key": "marks column code",
    "app.messaging.sends.report_card_schemas.ReportCardMessagesPreviewOut.preview_token": (
        "report card message preview digest"
    ),
    # Wave F7 (FR-PTM-022): the PTM invitation preview's digest of who would get a message.
    "app.messaging.sends.ptm_invites_schemas.PtmInvitePreviewOut.preview_token": "PTM "
    "invitation preview digest",
    # Wave F9 (FR-PTM-036): the PTM cancellation preview's digest of who would be told.
    "app.messaging.sends.ptm_cancellations_schemas.PtmCancellationPreviewOut.preview_token": (
        "PTM cancellation preview digest"
    ),
    # FT-07 (FR-ATT-075): the attendance letter message preview's digest of who gets a message.
    "app.messaging.sends.attendance_letters_schemas.AttendanceLetterMessagesPreviewOut"
    ".preview_token": "attendance letter message preview digest",
    "app.identity.schemas.PermissionOut.key": "permission key",
    "app.identity.schemas.RoleOut.key": "role key",
    "app.platform.schemas.FlagOut.key": "feature flag key",
    "app.platform.schemas.InvoiceReminderStepOut.key": "reminder step key (billing.yaml)",
    "app.changes.schemas.ChangeRequestOut.attribute_key": "attribute catalog key",
    "app.students.schemas.ValueOut.attribute_key": "attribute catalog key",
    "app.students.schemas.RevealOut.attribute_key": "attribute catalog key",
    "app.students.schemas.ValueRecorded.attribute_key": "attribute catalog key",
    "app.platform.schemas.UsageDailyOut.storage_bytes": "a usage count, not a location",
    # D89 (FR-KB-118, FR-KB-122): catalogue keys of versioned configuration.
    "app.compliance.safety_schemas.PolicyTemplateOut.key": "policy template catalogue key",
    "app.knowledge.schemas.DataHandlingFeatureOut.key": "AI feature catalogue key",
    "app.knowledge.schemas.DataHandlingOut.provider_key": "models.yaml provider id (gemini)",
    "app.platform.schemas.JobOut.idempotency_key": "server-made job key (e.g. the invoice month)",
    # One-time secrets, shown once to the party that must hold them (by design).
    # I1 (ADR-0080): the web server's own session tokens (it never gives them to the browser) and
    # the authenticator's secret, shown once to the person who scans it.
    "app.identity.auth_schemas.TokensOut.access_token": "the session's access token, to the BFF",
    "app.identity.auth_schemas.TokensOut.refresh_token": "the session's refresh token, to the BFF",
    "app.identity.auth_schemas.SupportTokensOut.access_token": "a support session's, to the BFF",
    "app.identity.auth_schemas.SupportTokensOut.refresh_token": "a support session's, to the BFF",
    # I1-5 (FR-ACC-092): read out to the owner by the second operator, once.
    "app.platform.schemas.OwnerCredentialOut.one_time_password": "works once, shown once",
    "app.platform.schemas.RecoveryDoneOut.credential": "the one above, with its name and end",
    "app.platform.schemas.SchoolOwnerOut.has_password": "yes or no",
    "app.identity.auth_schemas.MfaSetupOut.secret": "authenticator secret, shown once at set-up",
    # FR-ACC-063: how somebody signs in the first time, answered once to who hands it over.
    "app.identity.schemas.CredentialOut.one_time_password": "one-time password, shown once to "
    "the office that prints the slip",
    "app.identity.schemas.PersonOut.credential": "the new person's CredentialOut, once",
    "app.identity.schemas.BatchRowOut.credential": "the new person's CredentialOut, once",
    "app.platform.schemas.ProvisionOut.owner_credential": "the new owner's CredentialOut, once",
    "app.identity.schemas.SignInStatusOut.password": "own, one_time or none: never the password",
    "app.tally.schemas.EnrolOut.secret": "device secret, returned once to the enrolling agent "
    "(ADR-0032)",
    "app.tally.schemas.KeyRotationOut.secret": "new device secret, returned once to the device",
    "app.platform.schemas.HeartbeatKeyOut.heartbeat_key": "heartbeat key, shown once to the "
    "operator who rotates it (docs/16 §12)",
    "app.platform.schemas.ProvisionOut.heartbeat_key": "heartbeat key of a new dedicated host, "
    "shown once at provisioning (docs/16 §12)",
    # R2-2D (ADR-0042 decision 6, FR-PAY-003/014): the school's own Razorpay webhook secret,
    # shown once to the owner who pastes it in the school's dashboard.
    "app.fees.online_schemas.WebhookSetupOut.secret": "webhook secret, shown once to the owner "
    "when connecting or rotating",
}


def test_API3_no_response_model_exposes_a_secret_or_storage_field(app: FastAPI) -> None:
    seen: set[str] = set()
    problems: set[str] = set()
    for _, _, route in api_routes(app):
        for model in response_models(route):
            for name in model.model_fields:
                qual = f"{model.__module__}.{model.__qualname__}.{name}"
                seen.add(qual)
                if _SECRET_NAME.search(name) and qual not in RESPONSE_FIELD_ALLOWLIST:
                    problems.add(qual)
    assert sorted(problems) == []
    stale = set(RESPONSE_FIELD_ALLOWLIST) - seen
    assert sorted(stale) == [], "remove allowlist entries for fields that no longer exist"


# --- 6. Idempotency-Key on creating POSTs ---------------------------------------------------------

# POST routes whose last path segment is one of these act on an existing resource (a state
# transition guarded by the state machine, so a repeat answers 409) or compute without storing.
ACTION_SEGMENTS = {
    "search", "archive", "unarchive", "make-current", "approve", "reject", "deny", "cancel",
    "withdraw", "revoke", "resolve", "waive", "verify", "end", "read", "read-all", "review",
    "dismiss", "close", "assign", "erase", "confirm", "retire", "publish", "issue", "void",
    "reverse", "activate", "suspend", "reactivate", "deactivate", "decommission", "status",
    "feedback", "defaults", "accept", "decline", "accept-invitations", "active-tenant",
    "login-event", "sensitive-reveal", "export", "revert", "validate", "commit",
    "emergency-confirm", "extend-trial", "change-plan", "render", "draft", "invitation-email",
    "support-session", "ask", "key-rotation", "heartbeat",
    # FR-IAM-017 (ADR-0075): clears a sign-in lockout; nothing is created.
    "sign-in-unlock",
    # FR-PLT-081 (F11-B): pause or resume an invoice's reminders; a repeat answers 409.
    "pause", "resume",
}  # fmt: skip

# Creating POSTs that do not take Idempotency-Key, with the reason.
_SIGN_IN = "a sign-in step: its answer carries tokens, tickets or one-time codes, which no replay "
_SIGN_IN += "store may hold; tickets, links and codes work once (SEC-056)"
IDEMPOTENCY_EXEMPT = {
    # I1 accounts and sign-in (ADR-0080).
    **{
        ("POST", f"/api/v1/auth/{path}"): _SIGN_IN
        for path in (
            "sign-in",
            "mfa",
            "mfa/setup",
            "password/first",
            "password/forgot",
            "links/inspect",
            "links/redeem",
            "refresh",
            "support/redeem",
            "step-up",
        )
    },
    # I1-5: operators, somebody who is locked out, and opening a school (ADR-0080).
    ("POST", "/api/v1/platform/break-glass-requests/{request_id}/handover"): "a signed hand-over "
    "for 60 seconds and one use, never stored; a repeat signs another one (FR-ACC-086)",
    ("POST", "/api/v1/platform/operators/{operator_id}/send-link"): "a repeat sends a new link and "
    "ends the one before (FR-ACC-083)",
    ("POST", "/api/v1/platform/operators/{operator_id}/two-step-reset"): "one open request per "
    "person: a repeat is 409 recovery_open (unique index)",
    ("POST", "/api/v1/platform/tenants/{tenant_id}/owner-recoveries"): "one open request per "
    "person: a repeat is 409 recovery_open (unique index)",
    # I1-4 (FR-ACC-060..072): the answers carry a password once, which no replay store may hold.
    ("POST", "/api/v1/users/batch"): "a repeat adds nobody twice (409 name_in_use per person); "
    "its answer carries one-time passwords",
    ("POST", "/api/v1/users/sign-in-name-suggestion"): "a read (POST keeps names out of URLs)",
    ("POST", "/api/v1/users/{user_id}/password-reset"): "a repeat gives another one-time password "
    "and the one before stops",
    ("POST", "/api/v1/users/{user_id}/mfa-reset"): "a repeat finds it already off",
    ("POST", "/api/v1/users/{user_id}/sign-out"): "a repeat finds no session",
    ("POST", "/api/v1/platform/tenants/{tenant_id}/owner-password"): "a repeat gives another "
    "one-time password and the one before stops",
    ("POST", "/api/v1/me/password"): "a repeat needs the password that is no longer right",
    ("POST", "/api/v1/me/mfa/setup"): "a repeat replaces the unconfirmed authenticator",
    ("POST", "/api/v1/me/email/verify"): "a repeat replaces the link and its e-mail (3 in 15 "
    "minutes)",
    ("POST", "/api/v1/me/mfa/recovery-codes"): "shown once and never stored for replay; a repeat "
    "replaces them",
    ("POST", "/api/v1/me/sign-out-everywhere"): "a repeat finds the session already ended (401)",
    # FT-14 (FR-ATT-023, FR-MRK-023): one reminder per section and day (or exam), deduplicated.
    ("POST", "/api/v1/completeness/reminders"): "notices are deduplicated per section and day "
    "or exam; a repeat notifies no one again",
    # F1 (D49): a dedicated school told of a reopen by phone.
    ("POST", "/api/v1/platform/incidents/{incident_id}/reopen:told"): "a state transition: a "
    "repeat answers 409 reopen_not_pending",
    # F11-E: a hand-kept drill step is recorded once per incident and step (UNIQUE).
    ("POST", "/api/v1/platform/incidents/{incident_id}/drill-steps"): "once per step: a repeat "
    "answers 409 drill_step_recorded",
    ("POST", "/api/v1/disclosure/link/rotate"): "a state change (step-up, audited): a repeat "
    "only issues another link and revokes the previous one",
    # FR-PUB-025: the link key is shown once and never stored, so a replayed answer cannot hold
    # it; a repeat only makes another 30-day link for the same guardian (audited, rate-limited).
    ("POST", "/api/v1/report-cards/{card_id}/parent-links"): "a one-time link key is never "
    "stored for replay; a repeat issues another guardian-bound link",
    ("POST", "/api/v1/fleet/heartbeat"): "machine route; nonce and timestamp make it replay-safe",
    # FC-10 (FR-COMP-064, FR-COMP-067): both are repeat-safe by design.
    ("POST", "/api/v1/compliance/policies/{policy_id}:request-acknowledgement"): "notices are "
    "deduplicated per member, version and day; a repeat notifies no one again",
    ("POST", "/api/v1/compliance/my-policies/{policy_id}:acknowledge"): "insert-only, unique per "
    "member, policy and version; a repeat changes nothing",
    # FM-03 (FR-TALLY-022): the vouchers a file carries are recorded once (UNIQUE key); a
    # repeat carries none of them as new and is audited again like any download.
    ("POST", "/api/v1/tally/vouchers/export"): "a download; already exported vouchers are "
    "recorded once, a repeat adds nothing new",
    # FP-13 (FR-DPDP-061): a preview; a repeat only makes another unsent parent notice (the
    # screen passes parent_notice_id to reuse the first); the send itself takes the key.
    ("POST", "/api/v1/privacy/notices/whatsapp/preview"): "a preview; sends nothing",
    # R3-1A privacy (ADR-0048).
    ("POST", "/api/v1/privacy/templates/{key}/pdf"): "makes a short-lived file of a public "
    "template; a repeat makes another copy and changes no record",
    ("POST", "/api/v1/privacy/requests/{request_id}/report"): "rebuilds the request's access "
    "report; a repeat replaces the unreleased file (a released one must be released again)",
    ("POST", "/api/v1/privacy/requests/{request_id}/links"): "insert-only, unique per request, "
    "kind and target; a repeat changes nothing",
    ("POST", "/api/v1/privacy/requests/{request_id}/erasure"): "a decision on a locked request: "
    "a repeat answers 409 erasure_already_decided",
    ("POST", "/api/v1/privacy/requests/{request_id}/report/release"): "a state transition: a "
    "repeat answers 409 report_already_released",
    ("POST", "/api/v1/public/links/exchange"): "a read: checks a parent link token, stores "
    "nothing (ADR-0046; no member, so no per-person replay store)",
    # R2-3H parent pages (ADR-0046 decision 9, ADR-0044 decision 4).
    ("POST", "/api/v1/public/links/current/pay"): "idempotent per link and instalments: an open "
    "payment link for the same choice is returned again (reused), never a second one",
    ("POST", "/api/v1/public/links/current/optin"): "sets one value (the guardian's message "
    "language); repeating it changes nothing",
    # R3-1B: one parent-notice draft per call is the point (the person approving keeps one);
    # adding a school to an incident is an upsert keyed by the school.
    ("POST", "/api/v1/privacy/requests/{request_id}/consent-withdrawal"): "a state change of "
    "the consent register: a repeat answers 409 consent_not_given",
    ("POST", "/api/v1/privacy/breaches/{breach_id}/notice-draft"): "each call makes a new "
    "draft on purpose (the AI draft may be redone); nothing is sent",
    # D59: counting the affected people stores nothing; a repeat gives the same counts.
    ("POST", "/api/v1/privacy/breaches/{breach_id}/affected:count"): "a read: nothing is "
    "stored, a repeat answers the same counts",
    ("POST", "/api/v1/platform/incidents/{incident_id}/schools"): "an upsert keyed by the "
    "school; repeating it changes nothing",
    # R3-2F (D48): the first step of a two-operator reopen on an existing incident.
    ("POST", "/api/v1/platform/incidents/{incident_id}/reopen"): "a state transition: a repeat "
    "answers 409 reopen_requested",
    # FA-09 (ADR-0069): attaching a school to a group is keyed by the school.
    ("POST", "/api/v1/platform/groups/{group_id}/schools"): "keyed by the school (one group "
    "per school): a repeat answers 409 already_in_group",
    ("POST", "/api/v1/edge/tally/enrol"): "machine route; the one-time code is consumed",
    ("POST", "/api/v1/edge/tally/syncs"): "machine route; sync ids are unique per device",
    ("POST", "/api/v1/sections/{section_id}/attendance"): "an upsert keyed by student and day",
    ("POST", "/api/v1/sections/{section_id}/attendance/sheet"): "a preview; stores nothing",
    ("POST", "/api/v1/sections/{section_id}/exams/{exam_id}/marks/sheet"): "a preview",
    # FT-01 (D84): a repeat answers 409 exam_already_locked / exam_not_locked.
    ("POST", "/api/v1/exams/{exam_id}/lock"): "a state transition (409 when locked)",
    ("POST", "/api/v1/exams/{exam_id}/unlock"): "a state transition (409 when not locked)",
    # FT-08 (D85): confirming results is an upsert keyed by student and year.
    ("POST", "/api/v1/sections/{section_id}/year-results"): "an upsert keyed by student and year",
    ("POST", "/api/v1/academic-years/{year_id}/promotions:preview"): "a preview",
    ("POST", "/api/v1/academic-years/{year_id}/promotions:undo"): "a state transition",
    ("POST", "/api/v1/platform/invoice-runs"): "idempotent per month (one run per month)",
    ("POST", "/api/v1/platform/audit/verify"): "re-runs a read-only verification",
    ("POST", "/api/v1/audit/verify"): "queues a read-only verification; a queued one is not "
    "queued twice (R-19)",
    # R2-1C WhatsApp (ADR-0043).
    ("POST", "/api/v1/webhooks/meta"): "machine route; signed, replayed bodies and event keys "
    "are deduplicated",
    ("POST", "/api/v1/messaging/account/resume"): "a state transition (409 when not paused)",
    ("POST", "/api/v1/notices/{notice_id}/ai-draft"): "draft-only (D89, invariant 9): returns a "
    "draft for the editor and stores nothing; a replay store would keep notice text",
    ("POST", "/api/v1/sections/{section_id}/report-card-remarks/drafts"): "draft-only "
    "(ADR-0065, invariant 9): returns suggestions for the remarks grid and stores nothing; a "
    "replay store would keep remark text about children",
    ("POST", "/api/v1/notices/{notice_id}/broadcasts/preview"): "computes counts (R2-3G); the "
    "stored preview sends nothing and expires in 30 minutes",
    ("POST", "/api/v1/messages/{message_id}/revoke-link"): "a state transition (revoked false on "
    "repeat)",
    ("POST", "/api/v1/fees/reminders/preview"): "computes counts (R2-3J); stores and sends nothing",
    ("POST", "/api/v1/fees/before-exams/reminders/preview"): "computes counts (FR-FEE-155, "
    "D89); stores and sends nothing",
    ("POST", "/api/v1/report-card-batches/{batch_id}/parent-messages/preview"): "computes "
    "counts (FR-PUB-024); stores and sends nothing",
    ("POST", "/api/v1/ptm-events/{ptm_id}/invitations/preview"): "computes counts (FR-PTM-022); "
    "stores and sends nothing",
    ("POST", "/api/v1/ptm-events/{ptm_id}/cancellation-message/preview"): "computes counts "
    "(FR-PTM-036); stores and sends nothing",
    (
        "POST",
        "/api/v1/attendance-letter-batches/{letter_batch_id}/whatsapp/preview",
    ): "computes counts (FR-ATT-075); stores and sends nothing",
    ("POST", "/api/v1/messaging/closures/preview"): "computes counts (FP-02); stores and sends "
    "nothing",
    ("POST", "/api/v1/messaging/closures/{closure_id}/reopening/preview"): "computes counts "
    "(FP-02 follow-up); stores and sends nothing",
    ("POST", "/api/v1/messaging/templates/sync"): "re-reads Meta; creating is idempotent per "
    "template name",
    ("POST", "/api/v1/messaging/join-slips"): "a print view; each print makes new single-use "
    "codes by design",
    ("POST", "/api/v1/messages/search"): "a read (POST keeps ids out of URLs)",
    ("POST", "/api/v1/platform/tenants/{tenant_id}/offboarding"): "a state transition (409 on "
    "repeat)",
    ("POST", "/api/v1/platform/tenants/{tenant_id}/owner-invite:resend"): "re-sends the same "
    "invitation; no resource is created",
    ("POST", "/api/v1/platform/tenants/{tenant_id}/provisioning:resume"): "resumes the same "
    "provisioning",
    ("POST", "/api/v1/platform/tenants/{tenant_id}/offboarding:approve"): "a state transition",
    ("POST", "/api/v1/platform/tenants/{tenant_id}/offboarding:withdraw"): "a state transition",
    ("POST", "/api/v1/platform/subscriptions/{sub_id}/keep"): "a state transition: a repeat finds "
    "no pending cancellation (409)",
    ("POST", "/api/v1/platform/tenants/{tenant_id}/offboarding:confirm-export"): "a state "
    "transition",
    ("POST", "/api/v1/platform/tenants/{tenant_id}/offboarding:confirm-teardown"): "a state "
    "transition",
    # FR-PLT-033 (D88): a repeat answers 409 already_requested / override_already_approved.
    ("POST", "/api/v1/platform/tenants/{tenant_id}/offboarding:hold-override"): "a state "
    "transition (409 on repeat)",
    # Reported (audit 2026-10-06 R-15): the answer carries the new key once, so a replay store
    # would have to keep it; a repeated rotation drops the key the host still uses.
    ("POST", "/api/v1/platform/deployments/{deployment_id}/heartbeat-key:rotate"): "returns a "
    "one-time secret; see R-15",
    ("POST", "/api/v1/tally/enrolment-codes"): "returns a one-time code that the replay store "
    "must not keep; an unused code expires in 30 minutes",
    ("POST", "/api/v1/tally/parties/{party_id}/links"): "idempotent by design (the same link)",
    ("POST", "/api/v1/users/{user_id}/invitation-email"): "re-sends the same invitation behind "
    "a per-member cool-down; nothing is created",
    ("POST", "/api/v1/circulars/{document_id}/read"): "a state transition (409 "
    "reading_in_progress on repeat)",
    # FR-STU-018 (ADR-0039): a lookup like POST /students/search, numbers kept out of the URL.
    ("POST", "/api/v1/students/national-id-check"): "read-only lookup (the PEN or APAAR ID "
    "travels in the body, SEC-008); nothing is created",
    ("POST", "/api/v1/students/entry-check"): "read-only look-alike and family check (names and "
    "numbers travel in the body, SEC-008); nothing is created",
    # R2-1B fees (ADR-0042).
    ("POST", "/api/v1/fees/plans/{plan_id}/apply"): "idempotent by design: accounts and charges "
    "are unique per student and line, a repeat posts nothing",
    ("POST", "/api/v1/fees/plans/{plan_id}/adjustments"): "idempotent by design: one proposal per "
    "account, instalment, head and plan version",
    ("POST", "/api/v1/fees/day-closes"): "a state transition (409 day_closed on repeat)",
    # R2-2E UPI and bank statements (ADR-0042 decision 9).
    ("POST", "/api/v1/fees/bank-statements"): "the first call reads and deletes the uploaded "
    "file (a repeat answers 404) and the same file is refused (409 statement_already_imported); "
    "a replay store would keep statement lines",
    ("POST", "/api/v1/fees/upi/utr-check"): "a read (the UTR travels in the body, out of URLs)",
    ("POST", "/api/v1/fees/bank-statements/rematch"): "idempotent by design: proposals only, a "
    "repeat proposes nothing new",
    # ADR-0063 fee financing settlements (FR-FEE-161..172).
    ("POST", "/api/v1/fees/financing/partners"): "idempotent by design: one partner per catalogue "
    "key and per name (409 partner_exists on repeat)",
    ("POST", "/api/v1/fees/accounts/{account_id}/financed-payments"): "idempotent by design: an "
    "account line is on one awaiting financed payment (409 already_financed on repeat)",
    ("POST", "/api/v1/fees/financed-payments/{financed_payment_id}/settlement"): "idempotent by "
    "design: the partner's reference is stored once per partner (409 settlement_recorded) and a "
    "financed payment settles once (409 financed_payment_decided)",
    ("POST", "/api/v1/fees/financed-payments/{financed_payment_id}/clawback"): "a state "
    "transition: one live cancellation per receipt in the database (409 on repeat)",
    ("POST", "/api/v1/fees/financing/settlements"): "the first call reads and deletes the "
    "uploaded file (a repeat answers 404) and each partner reference is stored once (a repeated "
    "report posts nothing: duplicate_count)",
    ("POST", "/api/v1/fees/financing/settlement-lines/{settlement_line_id}/match"): "a state "
    "transition (409 line_decided on repeat)",
    ("POST", "/api/v1/fees/financing/settlement-lines/{settlement_line_id}/ignore"): "a state "
    "transition (409 line_decided on repeat)",
    # R2-2D online payments (ADR-0042).
    ("POST", "/api/v1/webhooks/razorpay/{route}"): "machine route; signed, and event ids are "
    "unique per school (FR-PAY-007)",
    # FP-12 (ADR-0070): the WhatsApp relay for dedicated schools.
    ("POST", "/api/v1/webhooks/meta-relay/{route}"): "machine route; signed by Meta, replayed "
    "bodies dropped by the guard and envelopes unique per route and body (FR-MSG-092)",
    ("POST", "/api/v1/fleet/whatsapp-relay/pull"): "machine route; nonce and timestamp make it "
    "replay-safe, and acknowledging an envelope twice deletes nothing more (FR-MSG-097)",
    # FA-13: the Razorpay webhook of SchoolOS's own account (SchoolOS invoices).
    ("POST", "/api/v1/webhooks/schoolos-billing"): "machine route; signed, event ids replay-"
    "checked and each payment recorded once by (provider, provider_payment_id) (FR-PAY-021)",
    ("POST", "/api/v1/platform/payment-links/{link_id}/check"): "re-fetches a link; a payment "
    "is applied once by (provider, provider_payment_id), so a repeat changes nothing (FR-PAY-024)",
    ("POST", "/api/v1/payments/connection/manual"): "the answer carries the webhook secret once; "
    "a replay store would keep it (as R-15); a repeat is 409 payments_already_connected",
    ("POST", "/api/v1/payments/connection/rotate-webhook-secret"): "returns a one-time secret "
    "(as R-15)",
    ("POST", "/api/v1/payments/connection/oauth/start"): "makes a single-use state; nothing is "
    "created until the callback",
    ("POST", "/api/v1/payments/connection/oauth/callback"): "the state is single use: a repeat is "
    "403 oauth_state_invalid",
    ("POST", "/api/v1/payments/connection/test"): "a read call to the provider",
    ("POST", "/api/v1/fees/payment-intents/{intent_id}/cancel"): "a state transition (409 "
    "intent_closed on repeat)",
    ("POST", "/api/v1/fees/reconciliation/online/items/{recon_item_id}/explain"): "a state "
    "transition (409 item_closed on repeat)",
    # FM-06 tuition fee certificates (FR-FEE-052).
    ("POST", "/api/v1/fees/tax-certificates"): "idempotent by design: one issued certificate per "
    "student and year, a repeat with the same receipts answers it unchanged (no new serial)",
    ("POST", "/api/v1/fees/tax-certificates/bulk"): "idempotent by design: as one certificate, a "
    "repeat issues nothing new",
    # FM-02 add-on fees (FR-FEE-089, FR-FEE-090).
    ("POST", "/api/v1/fees/addons/{addon_id}/unassign"): "idempotent by design: a repeat finds "
    "no active assignment (not_assigned) and one credit stands per assignment and instalment",
    # FM-08 cheques deposited (FR-FEE-132) and returned (FR-FEE-134).
    ("POST", "/api/v1/fees/cheques/deposited"): "idempotent by design: one deposited event per "
    "receipt, a repeat counts as already_deposited",
    ("POST", "/api/v1/fees/cheques/{receipt_id}/returned"): "a state transition (409 "
    "cheque_already_returned on repeat; one returned event per receipt in the database)",
    # ADR-0064 UPI Autopay (FR-FEE-182, FR-FEE-183, FR-FEE-191).
    ("POST", "/api/v1/fees/accounts/{account_id}/autopay/invite"): "shows a parent link once: "
    "an idempotent replay would have to store it; a repeat only issues another 7-day link "
    "(audited), like rotating the disclosure link",
    ("POST", "/api/v1/public/links/current/autopay"): "idempotent per account: the open mandate "
    "page is reused (reused=true) and at most one mandate is live per account (unique index)",
    ("POST", "/api/v1/public/links/current/autopay/stop"): "a state transition: a repeat finds "
    "no live mandate (404)",
}


def _accepts_idempotency_key(route: APIRoute) -> bool:
    return bool({"get_idempotency", "get_required_idempotency"} & _dependency_names(route)) or (
        "idempotency-key" in _header_names(route)
    )


def creating_posts(app: FastAPI) -> list[tuple[str, str, APIRoute]]:
    out = []
    for method, path, route in api_routes(app):
        if method != "POST":
            continue
        last = path.rstrip("/").rsplit("/", 1)[-1]
        verb = last.rsplit(":", 1)[-1] if ":" in last else last
        if verb in ACTION_SEGMENTS and route.status_code not in (201, 202):
            continue
        out.append((method, path, route))
    return out


def test_API6_every_creating_post_accepts_an_idempotency_key(app: FastAPI) -> None:
    # A POST that requires If-Match is a guarded state change: a repeat answers 412 or 409.
    problems = [
        f"{m} {p}"
        for m, p, route in creating_posts(app)
        if not _accepts_idempotency_key(route)
        and "if_match_version" not in _dependency_names(route)
        and (m, p) not in IDEMPOTENCY_EXEMPT
    ]
    assert problems == []
    routes = {(m, p) for m, p, _ in api_routes(app)}
    assert set(IDEMPOTENCY_EXEMPT) <= routes, "remove exemptions for routes that no longer exist"


# --- 7. If-Match on versioned updates ----------------------------------------------------------

# PUT/PATCH routes on a versioned resource that do not take If-Match, with the reason.
IF_MATCH_EXEMPT: dict[tuple[str, str], str] = {}


def _honours_if_match(route: APIRoute) -> bool:
    names = _dependency_names(route)
    return bool(names & {"if_match_version", "optional_if_match_version"}) or (
        "if-match" in _header_names(route)
    )


def _versioned(route: APIRoute) -> bool:
    model = route.response_model
    return (
        isinstance(model, type)
        and issubclass(model, BaseModel)
        and bool({"version", "row_version"} & set(model.model_fields))
    )


def test_API6_every_update_of_a_versioned_resource_honours_if_match(app: FastAPI) -> None:
    problems = [
        f"{m} {p}"
        for m, p, route in api_routes(app)
        if m in ("PUT", "PATCH")
        and _versioned(route)
        and not _honours_if_match(route)
        and (m, p) not in IF_MATCH_EXEMPT
    ]
    assert problems == []
