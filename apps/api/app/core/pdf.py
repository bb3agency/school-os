"""PDF rendering: HTML/CSS templates printed by headless Chromium via Playwright in the worker
(CLAUDE.md §3; docs/04 §6 queue ``pdf``; docs/07 §10; ADR-0025).

A neutral building block in ``core`` so every module that prints a document uses the same
hardened renderer: school exports (``app.exports``) and control-plane invoices
(``app.platform.invoice_pdf``), and parent notices as PDF and PNG (``app.circulars``).
It knows nothing about what it prints: callers pass finished,
escaped HTML and get bytes back.

:class:`PdfRenderer` is the interface; :class:`ChromiumRenderer` the real implementation and
tests may install a fake with :func:`set_renderer`. Hardening:

- JavaScript is disabled, service workers blocked, downloads refused; DNS prefetch and
  background networking are off (:data:`CHROMIUM_ARGS`, and every page gets
  ``x-dns-prefetch-control: off`` first in its head).
- Every request the page makes is intercepted: the bundled Noto Sans Telugu font (checked
  against its SHA-256) is served from memory at :data:`FONT_URL`; everything else is aborted,
  so a template (or a value in it) can never reach the network or a local file.
- English first (ADR-0036): while Telugu is hidden (``SOS_TELUGU_ENABLED`` off, read through
  :mod:`app.core.languages`) the font is neither declared (:func:`font_face_css` is empty,
  :func:`font_stack` leaves it out) nor served, so no PDF or PNG loads or embeds it.
- Parent-facing forms (owner decision D9, ADR-0039): a school may print parent forms in Telugu
  while the staff UI stays English. Such a page is a :class:`PrintDocument` with
  ``telugu_font=True``: its template declares the font with ``font_face_css(telugu=True)`` and
  :func:`render_document` asks the renderer to serve the font to that one page. Nothing else
  changes (the bundled, checksum-verified file only; every other request is still refused).
- The Chromium sandbox is on in staging and prod (``chromium_sandbox`` in ``app/core/pdf.yaml``);
  local and CI containers run as root, where Chromium cannot sandbox itself.
- Templates escape every value (the callers: :mod:`app.exports.report`,
  :mod:`app.platform.invoice_pdf`).

Browsers come from ``PLAYWRIGHT_BROWSERS_PATH`` (baked into the worker image); the renderer
never downloads one.
"""

from __future__ import annotations

import hashlib
import io
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Final, Protocol

import yaml
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Route, sync_playwright
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Environment, get_settings
from app.core.languages import telugu_enabled
from app.core.logging import get_logger

log = get_logger(__name__)

FONT_PATH: Final = Path(__file__).with_name("fonts") / "NotoSansTelugu-VF.ttf"
FONT_SHA256: Final = "e618af7bf999df192ed4f388eba2e563f2b5015034e9cbb317b5bd793bd7334d"
FONT_URL: Final = "https://assets.sos.invalid/fonts/noto-sans-telugu.ttf"
FONT_FAMILY: Final = "SOS Noto Sans Telugu"
FOOTER_TEMPLATE: Final = (
    '<div style="width:100%;font-size:8px;color:#444;text-align:center;'
    'font-family:sans-serif;">SchoolOS &middot; <span class="pageNumber"></span> / '
    '<span class="totalPages"></span></div>'
)
# A page that leaves no margin of its own (a certificate on the school's paper) asks for no running
# footer with this tag; text in a page is escaped, so it can never carry the tag.
NO_FOOTER_TAG: Final = '<meta name="sos-footer" content="none">'


class PdfConfig(BaseModel):
    """``app/core/pdf.yaml`` (versioned configuration shipped inside the package)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int = Field(ge=1)
    timeout_ms: int = Field(ge=1000, le=300_000)
    chromium_sandbox: bool
    max_combined_parts: int = Field(ge=1, le=50)


@lru_cache(maxsize=1)
def load_config() -> PdfConfig:
    raw = yaml.safe_load(resources.files("app.core").joinpath("pdf.yaml").read_text("utf-8"))
    return PdfConfig.model_validate(raw)


class RenderError(RuntimeError):
    """The PDF could not be produced (never carries document contents)."""


class PdfRenderer(Protocol):
    def render(self, html: str) -> bytes: ...


class ImageRenderer(Protocol):
    def render_png(self, html: str, *, width_px: int) -> bytes:
        """A PNG of the whole page laid out ``width_px`` CSS pixels wide (screen media)."""
        ...


@lru_cache(maxsize=1)
def font_bytes() -> bytes:
    """The bundled font, verified against the SHA-256 recorded in fonts/SOURCE.txt."""
    data = FONT_PATH.read_bytes()
    if hashlib.sha256(data).hexdigest() != FONT_SHA256:
        raise RenderError("bundled font does not match its recorded checksum")
    return data


def _telugu(telugu: bool | None) -> bool:
    return telugu_enabled() if telugu is None else telugu


def font_face_css(*, telugu: bool | None = None) -> str:
    """The ``@font-face`` rule of the bundled Telugu font for a print template, or ``""`` while
    Telugu is hidden (ADR-0036): the font is then never requested, loaded or embedded.
    ``telugu=True``: a parent-facing page the school prints in Telugu (D9)."""
    if not _telugu(telugu):
        return ""
    return (
        f'@font-face {{ font-family: "{FONT_FAMILY}"; src: url("{FONT_URL}") format("truetype");\n'
        "  font-weight: 100 900; font-stretch: 62.5% 100%; }\n"
    )


def font_stack(fallback: str = "sans-serif", *, telugu: bool | None = None) -> str:
    """A CSS ``font-family`` value: the bundled Telugu font first while Telugu is shown (or for
    a parent-facing Telugu page, ``telugu=True``), otherwise only ``fallback`` (ADR-0036)."""
    return f'"{FONT_FAMILY}", {fallback}' if _telugu(telugu) else fallback


# Chromium resolves <link rel="dns-prefetch"> hosts (and runs background networking) outside the
# route handler that aborts every request (api-auth audit 2026-10-04 hardening note).
CHROMIUM_ARGS: Final = (
    "--dns-prefetch-disable",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-domain-reliability",
    "--disable-sync",
    "--no-pings",
    "--disable-features=NetworkPrediction,Prefetch,PreloadMediaEngagementData",
)
NO_DNS_PREFETCH_META: Final = '<meta http-equiv="x-dns-prefetch-control" content="off">'


def _no_dns_prefetch(html: str) -> str:
    """Put ``x-dns-prefetch-control: off`` first in the page's head (or first in the page)."""
    lower = html.lower()
    head = lower.find("<head")
    if head >= 0:
        end = lower.find(">", head)
        if end >= 0:
            return html[: end + 1] + NO_DNS_PREFETCH_META + html[end + 1 :]
    return NO_DNS_PREFETCH_META + html


def _serve(route: Route, *, font: bool) -> None:
    if route.request.url == FONT_URL and font:
        route.fulfill(status=200, body=font_bytes(), content_type="font/ttf")
    else:
        route.abort("blockedbyclient")


def _route(route: Route) -> None:
    # The font is served only while Telugu is shown (ADR-0036); otherwise it is refused like
    # any other request, so it cannot be embedded even if a page asks for it.
    _serve(route, font=telugu_enabled())


def _route_telugu_page(route: Route) -> None:
    # A parent-facing page the school prints in Telugu (D9): the font, and nothing else.
    _serve(route, font=True)


class ChromiumRenderer:
    """Print HTML to an A4 PDF with headless Chromium (one browser per document)."""

    def __init__(self, *, sandbox: bool, timeout_ms: int, browser: Path | None = None) -> None:
        self.sandbox = sandbox
        self.timeout_ms = timeout_ms
        self.browser = browser
        """Another browser than Playwright's own build (local and CI, ``SOS_PDF_BROWSER``)."""

    def render(self, html: str, *, telugu_font: bool = False) -> bytes:
        """``telugu_font``: serve the bundled Telugu font to this page even while Telugu is
        hidden in the staff UI (a parent-facing Telugu form, D9; see :func:`render_document`)."""
        return self._run(html, self._pdf, handler=_route_telugu_page if telugu_font else _route)

    def render_png(self, html: str, *, width_px: int) -> bytes:
        """Screenshot of the whole page (M4 parent notices as images; same hardening)."""

        def shoot(page: Page) -> bytes:
            page.set_viewport_size({"width": width_px, "height": 400})
            page.set_content(_no_dns_prefetch(html), wait_until="load")
            page.emulate_media(media="screen")
            return page.screenshot(full_page=True, type="png")

        return self._run(html, shoot, load=False)

    @staticmethod
    def _pdf(page: Page) -> bytes:
        page.emulate_media(media="print")
        return page.pdf(
            format="A4",
            print_background=True,
            prefer_css_page_size=True,
            display_header_footer=NO_FOOTER_TAG not in page.content(),
            header_template="<span></span>",
            footer_template=FOOTER_TEMPLATE,
        )

    def _run(
        self,
        html: str,
        work: Callable[[Page], bytes],
        *,
        load: bool = True,
        handler: Callable[[Route], None] = _route,
    ) -> bytes:
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    chromium_sandbox=self.sandbox,
                    timeout=self.timeout_ms,
                    args=list(CHROMIUM_ARGS),
                    executable_path=self.browser,
                )
                try:
                    context = browser.new_context(
                        java_script_enabled=False,
                        accept_downloads=False,
                        service_workers="block",
                    )
                    context.route("**/*", handler)
                    page = context.new_page()
                    page.set_default_timeout(self.timeout_ms)
                    if load:
                        page.set_content(_no_dns_prefetch(html), wait_until="load")
                    return work(page)
                finally:
                    browser.close()
        except PlaywrightError as exc:
            log.error("pdf.render_failed", error_type=type(exc).__name__)
            raise RenderError("pdf_render_failed") from exc


@dataclass(frozen=True, slots=True)
class PrintDocument:
    """A finished, escaped page to print, and whether it is a parent-facing Telugu page that
    needs the bundled Telugu font whatever ``SOS_TELUGU_ENABLED`` says (D9, ADR-0039)."""

    html: str
    telugu_font: bool = False


def render_document(document: PrintDocument, renderer: PdfRenderer | None = None) -> bytes:
    """Print ``document`` to PDF with ``renderer`` (default: :func:`get_renderer`). Only the
    Chromium renderer is asked to serve the font to a Telugu parent page; other renderers (test
    fakes) get the page as it is."""
    chosen = renderer or get_renderer()
    if document.telugu_font and isinstance(chosen, ChromiumRenderer):
        return chosen.render(document.html, telugu_font=True)
    return chosen.render(document.html)


def merge_pdfs(blobs: Sequence[bytes]) -> bytes:
    """Join PDFs SchoolOS printed itself, in order, into one file (FR-COMP-071; pypdfium2, the
    PDFium build of ADR-0027). Only Chromium output reaches this, never an uploaded file."""
    if len(blobs) == 1:
        return blobs[0]
    # The rule keeps PDFium away from uploads outside the ingestion limits; none reaches this.
    # nosemgrep: sos-pdfium-outside-ingestion
    import pypdfium2 as pdfium  # noqa: PLC0415 - loaded only by the workers that join PDFs

    out = pdfium.PdfDocument.new()
    try:
        for blob in blobs:
            part = pdfium.PdfDocument(blob)
            try:
                out.import_pages(part)
            finally:
                part.close()
        buffer = io.BytesIO()
        out.save(buffer)
    except pdfium.PdfiumError as exc:
        raise RenderError("pdf_merge_failed") from exc
    finally:
        out.close()
    return buffer.getvalue()


def render_documents(
    documents: Sequence[PrintDocument], renderer: PdfRenderer | None = None
) -> bytes:
    """Print each page separately (its own styles) and join them into one PDF, in order. At
    most ``max_combined_parts`` pages (the render budget of one print job)."""
    if not documents:
        raise ValueError("nothing to print")
    if len(documents) > load_config().max_combined_parts:
        raise RenderError("too_many_parts")
    chosen = renderer or get_renderer()
    return merge_pdfs([render_document(d, chosen) for d in documents])


def default_renderer() -> PdfRenderer:
    cfg = load_config()
    settings = get_settings()
    sandbox = cfg.chromium_sandbox and settings.env in (Environment.STAGING, Environment.PROD)
    return ChromiumRenderer(
        sandbox=sandbox, timeout_ms=cfg.timeout_ms, browser=settings.pdf_browser
    )


_lock = threading.Lock()
_renderer: PdfRenderer | None = None


def get_renderer() -> PdfRenderer:
    global _renderer  # noqa: PLW0603
    with _lock:
        if _renderer is None:
            _renderer = default_renderer()
        return _renderer


def set_renderer(renderer: PdfRenderer | None) -> None:
    """Override the renderer (tests); ``None`` rebuilds the default from config."""
    global _renderer  # noqa: PLW0603
    with _lock:
        _renderer = renderer


_image_renderer: ImageRenderer | None = None


def get_image_renderer() -> ImageRenderer:
    """The PNG renderer (the same hardened headless Chromium as PDFs)."""
    global _image_renderer  # noqa: PLW0603
    with _lock:
        if _image_renderer is None:
            cfg = load_config()
            env = get_settings().env
            sandbox = cfg.chromium_sandbox and env in (Environment.STAGING, Environment.PROD)
            _image_renderer = ChromiumRenderer(sandbox=sandbox, timeout_ms=cfg.timeout_ms)
        return _image_renderer


def set_image_renderer(renderer: ImageRenderer | None) -> None:
    """Override the PNG renderer (tests); ``None`` rebuilds the default from config."""
    global _image_renderer  # noqa: PLW0603
    with _lock:
        _image_renderer = renderer


__all__ = [
    "FONT_FAMILY",
    "FONT_URL",
    "ChromiumRenderer",
    "ImageRenderer",
    "PdfConfig",
    "PdfRenderer",
    "PrintDocument",
    "RenderError",
    "default_renderer",
    "font_bytes",
    "font_face_css",
    "font_stack",
    "get_image_renderer",
    "get_renderer",
    "load_config",
    "merge_pdfs",
    "render_document",
    "render_documents",
    "set_image_renderer",
    "set_renderer",
]
