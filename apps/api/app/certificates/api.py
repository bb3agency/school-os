"""Certificate and register routes (docs/09 Certificates and registers; US-1101..US-1108,
FR-CERT-*, FR-REG-*).

Every route declares its guard: ``require()`` for issuing (``certificate.issue``), deciding and
cancelling (``certificate.approve``, step-up MFA within 5 minutes) and the register print views
(``register.read``, step-up, school-wide only); :func:`require_any` for the reads that the
reader, the maker and the checker share. The service applies the student scope to every object
(404 outside scope or school) and enforces maker != checker and the certificate's state.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require, require_any
from app.authz.http import Cursor, IdempotencyDep, IfMatch, Limit, Page, etag
from app.certificates import service, tc_requests
from app.certificates.paper import PAGE_CSP, Letterhead, Paper, PaperOptions
from app.certificates.schemas import (
    ApproveIn,
    CertificateFormatOut,
    CertificateOut,
    CertificatePreview,
    CertificateRequest,
    CertificateType,
    CertificateTypeOut,
    DownloadUrlOut,
    DuplicateRequest,
    PublicCertificateOut,
    ReasonIn,
    SerialNumberOut,
    SerialStartIn,
    Status,
    TcRequestIn,
    TcRequestList,
    TcRequestOut,
    TcRequestStatus,
    TcRequestStatusIn,
    VerificationOut,
    VerificationReasonIn,
)
from app.certificates.templates import RegisterPaper
from app.core import ratelimit
from app.public.guards import PublicCaller, PublicNotFound, require_public_handle

router = APIRouter(prefix="/api/v1", tags=["certificates"])

Reader = Annotated[UserContext, Depends(require_any(service.READ, service.ISSUE, service.APPROVE))]
Downloader = Annotated[UserContext, Depends(require(service.READ))]
Issuer = Annotated[UserContext, Depends(require(service.ISSUE))]
Approver = Annotated[UserContext, Depends(require(service.APPROVE, step_up=True))]
SettingsManager = Annotated[
    UserContext, Depends(require("tenant.settings.manage", scope="school", step_up=True))
]
RegisterReader = Annotated[
    UserContext, Depends(require(service.REGISTER, scope="school", step_up=True))
]

_HTML_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": PAGE_CSP,
    "X-Content-Type-Options": "nosniff",
}


def _html(page: str, filename: str) -> HTMLResponse:
    return HTMLResponse(
        page, headers={**_HTML_HEADERS, "Content-Disposition": f'inline; filename="{filename}"'}
    )


def _headers(item: CertificateOut) -> dict[str, str]:
    return {"Location": f"/api/v1/certificates/{item.id}", "ETag": etag(item.version)}


def _with_etag(response: Response, item: CertificateOut) -> CertificateOut:
    response.headers["ETag"] = etag(item.version)
    return item


_PAGE_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/html": {}}, "description": "Print-ready A4 page"}
}
_REGISTER_RESPONSES: dict[int | str, dict[str, Any]] = {
    **_PAGE_RESPONSES,
    204: {"description": "With check=true: the register can be printed now (nothing audited)"},
}
RegisterCheck = Annotated[
    bool,
    Query(
        description="true: only check that the register can be printed now (step-up, year, "
        "type, size) and answer 204 without the page; the print view itself is audited once."
    ),
]

RegisterSize = Annotated[
    RegisterPaper,
    Query(
        alias="paper",
        description="The paper the register is bound in: ``a4``, ``legal`` or ``a3``, landscape.",
    ),
]


def _register(
    check: bool, page: Callable[[], str], verify: Callable[[], None], filename: str
) -> Response:
    if check:
        verify()
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return _html(page(), filename)


@router.get("/certificates/types", response_model=list[CertificateTypeOut])
def list_certificate_types(ctx: Reader, db: TenantDB) -> list[CertificateTypeOut]:
    """Certificate types with the values each one asks for; the transfer certificate in the
    school's chosen format (read, issue or approve permission; FR-CERT-015)."""
    return service.types_catalog(db)


@router.get("/certificates/formats", response_model=list[CertificateFormatOut])
def list_certificate_formats(ctx: Reader) -> list[CertificateFormatOut]:
    """The transfer certificate formats a school may choose (``PATCH /tenant`` with
    ``settings.certificate_format.transfer``): lines in print order, inputs, sources and whether
    a school confirmed the layout (``verified``; owner decision D3). Read, issue or approve
    permission (FR-CERT-015)."""
    return service.formats_catalog()


@router.get("/students/{student_id}/certificates/preview", response_model=CertificatePreview)
def preview_certificate(
    ctx: Issuer,
    db: TenantDB,
    student_id: uuid.UUID,
    certificate_type: Annotated[CertificateType, Query()],
) -> CertificatePreview:
    """What the certificate would print now, where each value comes from, and anything that
    stops it being issued (open blocker findings, empty required fields; permission
    ``certificate.issue``). Nothing is saved."""
    return service.preview(db, ctx, student_id, certificate_type)


@router.post("/students/{student_id}/certificates", response_model=CertificateOut, status_code=201)
def request_certificate(
    ctx: Issuer,
    db: TenantDB,
    student_id: uuid.UUID,
    body: CertificateRequest,
    idem: IdempotencyDep,
) -> Response:
    """Issue a bonafide, study or conduct certificate, or prepare a transfer certificate for the
    principal's approval (permission ``certificate.issue``). Accepts ``Idempotency-Key``.
    Errors: ``certificate_blocked``, ``transfer_certificate_exists``,
    ``no_current_academic_year`` (409); input errors (422)."""
    return idem.run(
        db,
        body,
        lambda: service.request_certificate(db, ctx, student_id, body),
        headers=_headers,
    )


@router.get("/certificates", response_model=Page[CertificateOut])
def list_certificates(
    *,
    ctx: Reader,
    db: TenantDB,
    student_id: uuid.UUID | None = None,
    certificate_type: CertificateType | None = None,
    status: Annotated[Status | None, Query()] = None,
    academic_year_id: uuid.UUID | None = None,
    serial_no: Annotated[
        str | None,
        Query(
            max_length=40,
            pattern=r"^(?:[0-9]{1,9}|[A-Za-z][A-Za-z0-9/-]*)$",
            description="The serial number as printed (TC/2026-27/0038), or only its last part "
            "(38): then that number of every type and year, newest first (FR-FIT-121).",
        ),
    ] = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[CertificateOut]:
    """Certificates and requests of students you can see, newest first (read, issue or approve
    permission)."""
    return service.list_certificates(
        db,
        ctx,
        student_id=student_id,
        certificate_type=certificate_type,
        status=status,
        academic_year_id=academic_year_id,
        serial_no=serial_no,
        limit=limit,
        cursor=cursor,
    )


@router.get("/certificates/print", response_class=HTMLResponse, responses=_PAGE_RESPONSES)
def print_certificates(
    ctx: Reader,
    db: TenantDB,
    options: PrintOptions,
    ids: Annotated[
        list[uuid.UUID], Query(alias="id", min_length=1, max_length=100, description="In order.")
    ],
) -> HTMLResponse:
    """Several certificates on one print page, in the order given (``id`` repeated, at most 60;
    FR-FIT-029; read, issue or approve permission). Errors: 404 when one is outside your reach;
    ``certificate_old_layout`` (409) when one was issued in an earlier layout. Each is audited."""
    return _html(service.print_pages(db, ctx, ids, options), "certificates.html")


@router.get("/certificates/serial-numbers", response_model=list[SerialNumberOut])
def list_serial_numbers(ctx: Reader, db: TenantDB) -> list[SerialNumberOut]:
    """The next number of each certificate type in the current academic year (read, issue or
    approve permission; FR-FIT-028)."""
    return service.serial_numbers(db)


@router.put("/certificates/serial-numbers", response_model=list[SerialNumberOut])
def set_serial_start(
    ctx: SettingsManager, db: TenantDB, body: SerialStartIn
) -> list[SerialNumberOut]:
    """Carry on from the school's certificate book: the first number SchoolOS gives this academic
    year (permission ``tenant.settings.manage``, MFA within 5 minutes). Only before the first one
    of the type is issued, never lower than a start already set. Errors: ``serial_start_taken``,
    ``no_current_academic_year`` (409); ``too_small`` (422)."""
    return service.set_serial_start(db, body)


@router.get("/certificates/{certificate_id}", response_model=CertificateOut)
def get_certificate(
    ctx: Reader, db: TenantDB, certificate_id: uuid.UUID, response: Response
) -> CertificateOut:
    """One certificate with its printed values once issued; returns ``ETag`` for the decision
    calls (read, issue or approve permission)."""
    return _with_etag(response, service.get_certificate(db, ctx, certificate_id))


@router.post("/certificates/{certificate_id}/approve", response_model=CertificateOut)
def approve_certificate(
    *,
    ctx: Approver,
    db: TenantDB,
    certificate_id: uuid.UUID,
    expected: IfMatch,
    response: Response,
    body: ApproveIn,
) -> CertificateOut:
    """Approve and issue a transfer certificate (or a TC duplicate): serial number, register
    entry and, for a TC, the student leaves the rolls (permission ``certificate.approve``, MFA
    within 5 minutes, not the person who prepared it, ``If-Match``). The body carries the
    ``draft_sha256`` read from ``GET /certificates/{id}``. Errors:
    ``self_approval_forbidden`` (403), ``step_up_required`` (428), ``certificate_not_pending``
    / ``certificate_blocked`` / ``change_request_pending`` / ``requester_inactive`` /
    ``certificate_draft_changed`` (409: what it prints changed since it was read)."""
    out = service.approve(db, ctx, certificate_id, body, expected_version=expected)
    return _with_etag(response, out)


@router.post("/certificates/{certificate_id}/reject", response_model=CertificateOut)
def reject_certificate(
    *,
    ctx: Approver,
    db: TenantDB,
    certificate_id: uuid.UUID,
    expected: IfMatch,
    body: ReasonIn,
    response: Response,
) -> CertificateOut:
    """Reject a request with a reason the requester will see (permission
    ``certificate.approve``, MFA within 5 minutes, ``If-Match``)."""
    out = service.reject(db, ctx, certificate_id, body, expected_version=expected)
    return _with_etag(response, out)


@router.post("/certificates/{certificate_id}/withdraw", response_model=CertificateOut)
def withdraw_certificate(
    *,
    ctx: Issuer,
    db: TenantDB,
    certificate_id: uuid.UUID,
    expected: IfMatch,
    response: Response,
) -> CertificateOut:
    """Withdraw your own request while it waits for approval (permission
    ``certificate.issue``, ``If-Match``). Error ``not_requester`` (403)."""
    out = service.withdraw(db, ctx, certificate_id, expected_version=expected)
    return _with_etag(response, out)


@router.post("/certificates/{certificate_id}/cancel", response_model=CertificateOut)
def cancel_certificate(
    *,
    ctx: Approver,
    db: TenantDB,
    certificate_id: uuid.UUID,
    expected: IfMatch,
    body: ReasonIn,
    response: Response,
) -> CertificateOut:
    """Cancel an issued certificate with a reason: it keeps its number and the registers show
    it as cancelled; a TC does not re-admit the student (permission ``certificate.approve``,
    MFA within 5 minutes, ``If-Match``). Error ``certificate_not_issued`` (409)."""
    out = service.cancel(db, ctx, certificate_id, body, expected_version=expected)
    return _with_etag(response, out)


@router.post(
    "/certificates/{certificate_id}/duplicates", response_model=CertificateOut, status_code=201
)
def request_duplicate(
    ctx: Issuer,
    db: TenantDB,
    certificate_id: uuid.UUID,
    body: DuplicateRequest,
    idem: IdempotencyDep,
) -> Response:
    """Issue a duplicate of an issued certificate, marked DUPLICATE with the original serial
    number (a TC duplicate waits for approval; permission ``certificate.issue``). Accepts
    ``Idempotency-Key``. Errors: ``certificate_not_issued``, ``duplicate_pending`` (409)."""
    return idem.run(
        db,
        body,
        lambda: service.request_duplicate(db, ctx, certificate_id, body),
        headers=_headers,
    )


@router.post("/certificates/{certificate_id}/render", response_model=CertificateOut)
def retry_certificate_pdf(
    ctx: Issuer, db: TenantDB, certificate_id: uuid.UUID, response: Response
) -> CertificateOut:
    """Make the PDF again after it failed (permission ``certificate.issue``). 409
    ``certificate_not_issued`` for a cancelled certificate or a copy of one."""
    return _with_etag(response, service.retry_render(db, ctx, certificate_id))


def _paper_options(
    *,
    db: TenantDB,
    paper: Annotated[
        Paper | None,
        Query(
            description="Paper of a bonafide, study or conduct certificate: a whole A4 sheet, half "
            "a sheet (two on one A4, to cut) or A5; default: the school's setting. A transfer "
            "certificate is always a whole A4 sheet."
        ),
    ] = None,
    letterhead: Annotated[
        Letterhead | None,
        Query(
            description="``plain``: print the school's name; ``preprinted``: the paper already "
            "carries it, leave the top empty. Default: the school's setting."
        ),
    ] = None,
    office_copy: Annotated[
        bool, Query(description="Also print a copy to keep, with a line for who collected it.")
    ] = False,
    photo: Annotated[bool, Query(description="Leave a box to paste a photograph in.")] = False,
    countersign: Annotated[
        bool, Query(description="Leave a space for the education officer's counter-signature.")
    ] = False,
) -> PaperOptions:
    return service.paper_options(
        db,
        size=paper,
        letterhead=letterhead,
        office_copy=office_copy,
        photo=photo,
        countersign=countersign,
    )


PrintOptions = Annotated[PaperOptions, Depends(_paper_options)]


@router.get(
    "/certificates/{certificate_id}/print",
    response_class=HTMLResponse,
    responses=_PAGE_RESPONSES,
)
def print_certificate(
    ctx: Reader, db: TenantDB, certificate_id: uuid.UUID, options: PrintOptions
) -> HTMLResponse:
    """The certificate as a print-ready page in English (and Telugu only while Telugu is shown,
    ADR-0036; a DRAFT while it waits for approval; read, issue or approve permission) on the
    school's paper or the one chosen for this print (FR-FIT-021). A certificate issued in an
    earlier layout is printed as it was issued. The view is audited."""
    page = service.print_page(db, ctx, certificate_id, options)
    return _html(page, f"certificate-{str(certificate_id)[:8]}.html")


@router.get("/certificates/{certificate_id}/download-url", response_model=DownloadUrlOut)
def certificate_download_url(
    ctx: Downloader, db: TenantDB, certificate_id: uuid.UUID
) -> DownloadUrlOut:
    """A link to download the certificate PDF, valid for at most 5 minutes (permission
    ``certificate.read``). Error ``pdf_not_ready`` / ``document_not_ready`` (409) while it is
    being made or checked; ``certificate_cancelled`` (409) once it, or the original it copies,
    was cancelled (print it from the print view, marked CANCELLED). Audited."""
    return service.download_url(db, ctx, certificate_id)


@router.get(
    "/registers/transfer-certificates",
    response_class=HTMLResponse,
    responses=_REGISTER_RESPONSES,
)
def transfer_certificate_register(
    ctx: RegisterReader,
    db: TenantDB,
    academic_year_id: uuid.UUID | None = None,
    check: RegisterCheck = False,
    size: RegisterSize = "a4",
) -> Response:
    """The TC register (counterfoil) of an academic year (default: the current one) as an A4
    landscape print page (permission ``register.read``, school-wide, MFA within 5 minutes).
    Audited (``register.viewed``); with ``check=true`` 204 only, not audited."""
    kw: dict[str, Any] = {"kind": "transfer", "academic_year_id": academic_year_id}
    return _register(
        check,
        lambda: service.register_page(db, ctx, size=size, **kw),
        lambda: service.check_register(db, ctx, **kw),
        "tc-register.html",
    )


@router.get("/registers/certificates", response_class=HTMLResponse, responses=_REGISTER_RESPONSES)
def certificate_register(
    *,
    ctx: RegisterReader,
    db: TenantDB,
    academic_year_id: uuid.UUID | None = None,
    certificate_type: CertificateType | None = None,
    check: RegisterCheck = False,
    size: RegisterSize = "a4",
) -> Response:
    """The certificate issue register (bonafide, study and conduct certificates, or one of them)
    of an academic year as an A4 landscape print page (permission ``register.read``,
    school-wide, MFA within 5 minutes). Audited (``register.viewed``); with ``check=true`` 204
    only, not audited."""
    kw: dict[str, Any] = {
        "kind": "certificates",
        "academic_year_id": academic_year_id,
        "certificate_type": certificate_type,
    }
    return _register(
        check,
        lambda: service.register_page(db, ctx, size=size, **kw),
        lambda: service.check_register(db, ctx, **kw),
        "certificate-register.html",
    )


@router.get(
    "/registers/admission-withdrawal",
    response_class=HTMLResponse,
    responses=_REGISTER_RESPONSES,
)
def admission_withdrawal_register(
    ctx: RegisterReader,
    db: TenantDB,
    academic_year_id: uuid.UUID | None = None,
    check: RegisterCheck = False,
    size: RegisterSize = "a4",
) -> Response:
    """The admission and withdrawal register of the students enrolled in an academic year, in
    admission-number order, as an A4 landscape print page (permission ``register.read``,
    school-wide, MFA within 5 minutes). Audited (``register.viewed``); with ``check=true`` 204
    only, not audited."""
    return _register(
        check,
        lambda: service.admission_register_page(
            db, ctx, academic_year_id=academic_year_id, size=size
        ),
        lambda: service.check_register(
            db, ctx, kind="admission", academic_year_id=academic_year_id
        ),
        "admission-withdrawal-register.html",
    )


# --- verification codes (R2; ADR-0045; FR-CERT-019..024) -------------------------------------


def _verification_etag(response: Response, item: VerificationOut) -> VerificationOut:
    response.headers["ETag"] = etag(item.version)
    return item


@router.get("/certificates/{certificate_id}/verification", response_model=VerificationOut)
def get_certificate_verification(
    ctx: Reader, db: TenantDB, certificate_id: uuid.UUID, response: Response
) -> VerificationOut:
    """The certificate's verification code (as printed, in four groups), the QR link, how
    often it was checked online and when last (US-2004 AC1; read, issue or approve permission).
    ``ETag`` is the version a withdrawal sends in ``If-Match``."""
    return _verification_etag(response, service.get_verification(db, ctx, certificate_id))


@router.post(
    "/certificates/{certificate_id}/verification",
    response_model=VerificationOut,
    status_code=201,
)
def add_certificate_verification(
    ctx: Approver,
    db: TenantDB,
    certificate_id: uuid.UUID,
    body: VerificationReasonIn,
    idem: IdempotencyDep,
) -> Response:
    """Add a verification code to a certificate issued before R2 (FR-CERT-023a; permission
    ``certificate.approve``, MFA within 5 minutes; reason 10..500). The original paper has no
    code: the next duplicate carries one. Accepts ``Idempotency-Key``. Errors:
    ``certificate_not_issued``, ``verification_exists`` (409)."""
    return idem.run(
        db,
        body,
        lambda: service.add_verification(db, ctx, certificate_id, body),
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.post("/certificates/{certificate_id}/verification/withdraw", response_model=VerificationOut)
def withdraw_certificate_verification(
    *,
    ctx: Approver,
    db: TenantDB,
    certificate_id: uuid.UUID,
    expected: IfMatch,
    body: VerificationReasonIn,
    response: Response,
) -> VerificationOut:
    """Withdraw the certificate's verification code (FR-CERT-023b; permission
    ``certificate.approve``, MFA within 5 minutes, ``If-Match`` from ``GET .../verification``;
    reason 10..500): the public page answers "not found" for it from then on. Error
    ``verification_not_active`` (409)."""
    out = service.withdraw_verification(db, ctx, certificate_id, body, expected_version=expected)
    return _verification_etag(response, out)


# --- TC request log (FO-09; FR-CERT-026..FR-CERT-045) -----------------------------------------


def _tc_request_headers(item: TcRequestOut) -> dict[str, str]:
    return {"Location": f"/api/v1/tc-requests/{item.id}", "ETag": etag(item.version)}


@router.get("/tc-requests", response_model=TcRequestList)
def list_tc_requests(
    *,
    ctx: Reader,
    db: TenantDB,
    status: Annotated[TcRequestStatus | None, Query()] = None,
    overdue: bool = False,
    student_id: uuid.UUID | None = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> TcRequestList:
    """The TC request log of students you can see, newest received first, with the number of
    overdue requests (``overdue=true`` lists only those; read, issue or approve permission;
    FR-CERT-035..FR-CERT-037)."""
    return tc_requests.list_requests(
        db, ctx, status=status, overdue=overdue, student_id=student_id, limit=limit, cursor=cursor
    )


@router.post("/tc-requests", response_model=TcRequestOut, status_code=201)
def log_tc_request(ctx: Issuer, db: TenantDB, body: TcRequestIn, idem: IdempotencyDep) -> Response:
    """Log a transfer certificate request that reached the office on paper, by phone or in
    person (permission ``certificate.issue``; FR-CERT-026, FR-CERT-027). Accepts
    ``Idempotency-Key``. Errors: ``tc_request_open_exists`` (409); ``date_in_future`` (422)."""
    return idem.run(
        db,
        body,
        lambda: tc_requests.log_request(db, ctx, body),
        headers=_tc_request_headers,
    )


@router.get("/tc-requests/{tc_request_id}", response_model=TcRequestOut)
def get_tc_request(
    ctx: Reader, db: TenantDB, tc_request_id: uuid.UUID, response: Response
) -> TcRequestOut:
    """One TC request with its steps; the fee note for holders of ``finance.read`` (information
    only, never a blocker: D16); returns ``ETag`` (read, issue or approve permission)."""
    out = tc_requests.get_request(db, ctx, tc_request_id)
    response.headers["ETag"] = etag(out.version)
    return out


@router.post("/tc-requests/{tc_request_id}/status", response_model=TcRequestOut)
def change_tc_request_status(
    *,
    ctx: Issuer,
    db: TenantDB,
    tc_request_id: uuid.UUID,
    expected: IfMatch,
    body: TcRequestStatusIn,
    response: Response,
) -> TcRequestOut:
    """Start preparing the TC, record that the ready TC was handed over, or cancel the request
    with a reason (permission ``certificate.issue``, ``If-Match``; FR-CERT-030, FR-CERT-034).
    Errors: ``tc_request_wrong_status``, ``tc_request_certificate_pending``,
    ``tc_request_certificate_not_issued`` (409)."""
    out = tc_requests.change_status(db, ctx, tc_request_id, body, expected_version=expected)
    response.headers["ETag"] = etag(out.version)
    return out


# --- public verification (R2; pinned in app/public/public_routes.yaml) -----------------------

public_router = APIRouter(prefix="/api/v1", tags=["public"])

VERIFY_BUDGET = "cert_verify_ip"


def _verify_budget(request: Request) -> None:
    """Every lookup from one address counts before anything is resolved (ADR-0045 decision 7:
    20 per 10 minutes; failures also spend ``public_lookup_fail`` in the guard). Charged first,
    so a used-up budget answers 429 for valid and invalid codes alike (no oracle)."""
    ratelimit.charge(request, VERIFY_BUDGET, ratelimit.ip_hash(ratelimit.client_ip_of(request)))


ByCode = Annotated[
    PublicCaller, Depends(require_public_handle("cert_verify", key="path", param="code"))
]

_PUBLIC_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"description": "Unknown, mistyped or withdrawn code (always the same body)."},
    429: {"description": "Too many lookups from this address."},
}


@public_router.get(
    "/public/certificates/{code}",
    response_model=PublicCertificateOut,
    responses=_PUBLIC_RESPONSES,
    dependencies=[Depends(_verify_budget)],
)
async def verify_certificate(
    request: Request,
    code: Annotated[str, Path(max_length=64)],
    caller: ByCode,
    response: Response,
) -> PublicCertificateOut:
    """Check a certificate by its verification code (FR-CERT-021, FR-CERT-022; ADR-0045),
    called by the web app's verification page with its service token and no user token. The
    caller sends the normalised code (16 characters, upper case, no dashes). A valid code
    answers the school's printed name and place, the type, serial, date of issue and exactly the
    printed content (a cancelled certificate: no content); anything else is the uniform 404.
    Each check is counted and audited. There is no lookup by serial, name or date of birth."""
    del code  # read by the guard
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    ip_hash = ratelimit.ip_hash(ratelimit.client_ip_of(request))
    out = await run_in_threadpool(
        service.verify_publicly, caller.tenant_id, caller.handle_id, ip_hash=ip_hash
    )
    if out is None:
        raise PublicNotFound()
    return out
