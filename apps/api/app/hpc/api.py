"""Holistic progress card routes (docs/09 "Holistic progress cards"; FT-05; ADR-0066;
FR-HPC-001..FR-HPC-040).

Every route declares its guard. Section-scoped permissions (class teachers: their sections) are
checked per section by the service, which answers 404 for any other section, batch or card.
While the school's switch ``hpc_enabled`` is off every route answers 404 ``module_hidden``. Print
views are self-contained A4 HTML pages with their own Content-Security-Policy (the BFF keeps it:
``apps/web/src/proxy.ts`` OWN_CSP_PATHS); print and PDF routes have ``render`` rate-limit
budgets. Only ids, codes and dates travel in URLs.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require, require_any
from app.authz.http import IdempotencyDep, OptionalIfMatch, etag
from app.hpc import service
from app.hpc.schemas import (
    HpcBatchDetailOut,
    HpcBatchesOut,
    HpcCardOut,
    HpcClassFormatOut,
    HpcClassFormatsOut,
    HpcClassFormatWrite,
    HpcDownloadOut,
    HpcEntriesWrite,
    HpcEntriesWriteOut,
    HpcFormatsOut,
    HpcGenerateIn,
    HpcGridOut,
    HpcProgressOut,
)
from app.hpc.templates import STYLE_CSP

router = APIRouter(prefix="/api/v1", tags=["holistic progress cards"])

AnyHpc = Annotated[UserContext, Depends(require_any(service.READ, *service.ALL_PERMISSIONS[1:]))]
Setup = Annotated[UserContext, Depends(require(service.SETUP, scope="school"))]
EntryReader = Annotated[UserContext, Depends(require_any(service.RECORD, service.READ))]
EntryWriter = Annotated[UserContext, Depends(require(service.RECORD))]
ProgressReader = Annotated[
    UserContext,
    Depends(require_any(service.READ, service.RECORD, service.GENERATE, service.APPROVE)),
]
BatchReader = Annotated[
    UserContext, Depends(require_any(service.READ, service.GENERATE, service.APPROVE))
]
Generator = Annotated[UserContext, Depends(require(service.GENERATE, scope="school"))]
Approver = Annotated[UserContext, Depends(require(service.APPROVE, scope="school"))]
Downloader = Annotated[UserContext, Depends(require(service.READ))]

TermQuery = Annotated[str, Query(pattern=r"^T[1-4]$", description="T1..T4")]
PartQuery = Annotated[
    str, Query(pattern=r"^(teacher|self|peer|parent|about_me)$", description="The card's part")
]
DomainQuery = Annotated[
    str, Query(pattern=r"^[a-z][a-z0-9_]{0,39}$", description="A domain key of the part")
]

_HTML_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": STYLE_CSP,
    "X-Content-Type-Options": "nosniff",
}
_PAGE_RESPONSES: dict[int | str, dict[str, object]] = {
    200: {"content": {"text/html": {}}, "description": "A4 print page"}
}


def _html(page: str, filename: str) -> HTMLResponse:
    return HTMLResponse(
        page, headers={**_HTML_HEADERS, "Content-Disposition": f'inline; filename="{filename}"'}
    )


# --- formats and setup ---------------------------------------------------------------------------


@router.get("/hpc/formats", response_model=HpcFormatsOut)
def hpc_formats(ctx: AnyHpc, db: TenantDB) -> HpcFormatsOut:
    """Every holistic progress card format SchoolOS ships (any HPC permission; FR-HPC-001):
    stage, terms, parts (teacher, self, peer, parent, about me) with their descriptor scales,
    domains and items, ``sources`` and ``verified`` (false: not yet checked against the official
    PARAKH card)."""
    return service.formats_catalog(db)


@router.get("/academic-years/{year_id}/hpc-formats", response_model=HpcClassFormatsOut)
def hpc_class_formats(ctx: AnyHpc, db: TenantDB, year_id: uuid.UUID) -> HpcClassFormatsOut:
    """The format each class follows in a year, with a suggestion by class code (FR-HPC-003).
    404 for another school's year."""
    return service.class_formats(db, ctx, year_id)


@router.put(
    "/academic-years/{year_id}/classes/{class_id}/hpc-format", response_model=HpcClassFormatOut
)
def set_hpc_class_format(
    *,
    ctx: Setup,
    db: TenantDB,
    year_id: uuid.UUID,
    class_id: uuid.UUID,
    body: HpcClassFormatWrite,
    version: OptionalIfMatch,
    response: Response,
) -> HpcClassFormatOut:
    """Choose the class's format (``hpc.setup``; FR-HPC-003, FR-HPC-004): its current version.
    422 ``unknown_format``; 409 ``hpc_entries_exist`` when entries of another format exist;
    ``If-Match`` (0 before the first choice) is honoured when sent. Audited ``hpc.format_set``."""
    out = service.set_class_format(db, ctx, year_id, class_id, body, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


# --- entry grid ----------------------------------------------------------------------------------


@router.get("/sections/{section_id}/hpc/entries", response_model=HpcGridOut)
def hpc_entries(
    *,
    ctx: EntryReader,
    db: TenantDB,
    section_id: uuid.UUID,
    term: TermQuery,
    part: PartQuery,
    domain: DomainQuery,
) -> HpcGridOut:
    """One section x one domain of a part for a term: students as rows, the domain's items as
    columns, each cell with its version (``hpc.record`` or ``hpc.read`` in scope;
    FR-HPC-007). 409 ``no_hpc_format``; 422 ``unknown_term``, ``unknown_part``,
    ``unknown_domain``."""
    return service.entries(db, ctx, section_id, term, part_key=part, domain_key=domain)


@router.put("/sections/{section_id}/hpc/entries", response_model=HpcEntriesWriteOut)
def save_hpc_entries(
    ctx: EntryWriter,
    db: TenantDB,
    section_id: uuid.UUID,
    body: HpcEntriesWrite,
    idem: IdempotencyDep,
) -> Response:
    """Save cells, all or nothing (``hpc.record`` in scope; FR-HPC-008..FR-HPC-014): a level on
    the part's scale or a short text (422 ``level_out_of_scale``, ``text_too_long``,
    ``aadhaar_full_number_rejected``, ``not_in_section``, ``unknown_item``); an empty cell
    clears it. 412 ``hpc_entries_changed``; 409 ``hpc_cards_approved``. Audited with counts
    only. Accepts ``Idempotency-Key`` (ADR-0078, FR-HPC-041..FR-HPC-044): a retry after a lost
    answer with the same key and body replays the first answer (``Idempotent-Replayed:
    true``) and saves and audits nothing again; the same key with another body answers 422
    ``idempotency_key_reused``; a failed save is not kept, so its retry meets the same checks.
    The kept answer holds counts and versions only, never the cells' text."""
    return idem.run(
        db,
        body,
        lambda: service.save_entries(db, ctx, section_id, body),
        status_code=200,
    )


@router.get("/sections/{section_id}/hpc/progress", response_model=HpcProgressOut)
def hpc_progress(
    ctx: ProgressReader, db: TenantDB, section_id: uuid.UUID, term: TermQuery
) -> HpcProgressOut:
    """How much of the term is keyed in per part and domain (counts only) and the term's batch
    (FR-HPC-015)."""
    return service.progress(db, ctx, section_id, term)


# --- batches -------------------------------------------------------------------------------------


@router.post("/sections/{section_id}/hpc-cards", response_model=HpcBatchDetailOut)
def generate_hpc_cards(
    ctx: Generator,
    db: TenantDB,
    section_id: uuid.UUID,
    body: HpcGenerateIn,
    idem: IdempotencyDep,
) -> Response:
    """Generate (or regenerate) the section's cards for a term (``hpc.generate``;
    FR-HPC-017..FR-HPC-021): every card is frozen from the entries and attendance; the batch
    waits for the principal. 409 ``no_hpc_format``; 422 ``unknown_term``, ``no_students``.
    Accepts ``Idempotency-Key``. Audited ``hpc.generated``."""
    return idem.run(
        db,
        body,
        lambda: service.generate(db, ctx, section_id, body),
        status_code=200,
        headers=lambda out: {"ETag": etag(out.version)},
    )


@router.get("/hpc-batches", response_model=HpcBatchesOut)
def hpc_batches(
    ctx: AnyHpc,
    db: TenantDB,
    academic_year_id: Annotated[
        uuid.UUID | None, Query(description="Default: the current academic year")
    ] = None,
) -> HpcBatchesOut:
    """Progress card batches in the sections the caller reaches (FR-HPC-028)."""
    return service.list_batches(db, ctx, academic_year_id)


@router.get("/hpc-batches/{hpc_batch_id}", response_model=HpcBatchDetailOut)
def hpc_batch(
    ctx: BatchReader, db: TenantDB, hpc_batch_id: uuid.UUID, response: Response
) -> HpcBatchDetailOut:
    """One batch with each card's PDF status (FR-HPC-028). 404 outside the caller's reach."""
    out = service.get_batch(db, ctx, hpc_batch_id)
    response.headers["ETag"] = etag(out.version)
    return out


@router.post("/hpc-batches/{hpc_batch_id}/approve", response_model=HpcBatchDetailOut)
def approve_hpc_cards(
    ctx: Approver,
    db: TenantDB,
    hpc_batch_id: uuid.UUID,
    version: OptionalIfMatch,
    response: Response,
) -> HpcBatchDetailOut:
    """Approve and release the batch (``hpc.approve``: the principal; FR-HPC-022): one PDF per
    card is made and kept as a document; the term's entries are frozen. 409
    ``already_approved``; 412 when ``If-Match`` is stale. Audited."""
    out = service.approve(db, ctx, hpc_batch_id, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


@router.get(
    "/hpc-batches/{hpc_batch_id}/print", response_class=HTMLResponse, responses=_PAGE_RESPONSES
)
def print_hpc_batch(ctx: BatchReader, db: TenantDB, hpc_batch_id: uuid.UUID) -> HTMLResponse:
    """Every card of the batch as A4 pages, marked DRAFT until approved (FR-HPC-024). Audited."""
    page = service.batch_print_page(db, ctx, hpc_batch_id)
    return _html(page, f"progress-cards-{str(hpc_batch_id)[:8]}.html")


@router.get(
    "/hpc-cards/{hpc_card_id}/print", response_class=HTMLResponse, responses=_PAGE_RESPONSES
)
def print_hpc_card(ctx: BatchReader, db: TenantDB, hpc_card_id: uuid.UUID) -> HTMLResponse:
    """One card as an A4 page (FR-HPC-024). Audited."""
    page = service.card_print_page(db, ctx, hpc_card_id)
    return _html(page, f"progress-card-{str(hpc_card_id)[:8]}.html")


@router.get("/hpc-cards/{hpc_card_id}/download-url", response_model=HpcDownloadOut)
def hpc_card_download_url(ctx: Downloader, db: TenantDB, hpc_card_id: uuid.UUID) -> HpcDownloadOut:
    """A link to the card's PDF, valid for at most 5 minutes (``hpc.read`` in scope;
    FR-HPC-027). 409 ``pdf_not_ready`` / ``document_not_ready``. Audited."""
    return service.download_url(db, ctx, hpc_card_id)


@router.post("/hpc-cards/{hpc_card_id}/render", response_model=HpcCardOut)
def retry_hpc_card_pdf(ctx: Generator, db: TenantDB, hpc_card_id: uuid.UUID) -> HpcCardOut:
    """Make the card's PDF again after it failed (``hpc.generate``; FR-HPC-026). 409
    ``not_approved``."""
    return service.retry_render(db, ctx, hpc_card_id)


__all__ = ["router"]
