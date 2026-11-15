"""The printable "change of number" slip (A4; FP-06, FR-MSG-077; CLAUDE.md §10 "print is
first-class").

Pure module, built on the join slip's page (:mod:`app.messaging.slips`: the same style block, so
the same ``STYLE_CSP`` hash, the same ``wa.me`` link and inline SVG QR code). The slip is in the
guardian's parent language, names the child and class, shows only the last four digits of the
number the school has now (or that it has none) and asks the parent to send ``JOIN <code>`` from
the NEW number. Every value goes through :func:`html.escape`; no scripts, forms or requests.
"""

from __future__ import annotations

import datetime as dt
import html
from dataclasses import dataclass

from app.messaging.catalogue import catalogue
from app.messaging.config import Language
from app.messaging.slips import STYLE, STYLE_CSP, join_link, qr_svg


@dataclass(frozen=True, slots=True)
class ContactSlip:
    language: Language
    student_name: str
    class_section: str
    code: str
    old_last4: str | None
    valid_until: dt.date


def _slip(school: str, number: str, slip: ContactSlip) -> str:
    text = catalogue().contact_slip[slip.language]
    e = html.escape
    link = join_link(number, slip.code)
    who = " · ".join(v for v in (slip.student_name, slip.class_section) if v)
    current = (
        f"{e(text.get('current_number'))}: <strong>XXXXXX{e(slip.old_last4)}</strong>"
        if slip.old_last4
        else e(text.get("no_number"))
    )
    return (
        f'<section class="slip" lang="{slip.language}">'
        f'<div><p class="school">{e(school)}</p><h1>{e(text.get("title"))}</h1>'
        f"<p>{e(text.get('for_parents_of'))}: <strong>{e(who)}</strong></p>"
        f"<p>{e(text.get('intro'))}</p><p>{current}</p>"
        f'<p>{e(text.get("step_send"))}</p><p><span class="send">JOIN {e(slip.code)}</span></p>'
        f'<p class="small">{e(text.get("after"))}</p></div>'
        f'<div class="qr">{qr_svg(link)}<p class="small">{e(text.get("step_scan"))}</p>'
        f'<p class="link">{e(link)}</p>'
        f'<p class="small">{e(text.get("valid_until"))}: '
        f"{slip.valid_until.strftime('%d/%m/%Y')}</p></div>"
        f"<footer>{e(text.get('footer'))}</footer></section>"
    )


def render(*, school_name: str, whatsapp_number: str, slip: ContactSlip) -> str:
    """The print page (A4, one slip)."""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="robots" content="noindex">'
        f"<title>{html.escape(school_name)}: change of WhatsApp number</title>"
        f"<style>{STYLE}</style></head><body><main>"
        f"{_slip(school_name, whatsapp_number, slip)}</main></body></html>"
    )


__all__ = ["STYLE_CSP", "ContactSlip", "render"]
