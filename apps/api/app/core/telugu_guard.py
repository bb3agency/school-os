"""FP-10 go-live guard for Telugu as a parent language (FR-LANG-010; owner decision D23).

Kept apart from :mod:`app.core.telugu_review` so that module stays pure (no web or database
imports): config-only modules such as the messaging catalogue read review states through
``app.core.languages``, while the services that set a school's or a guardian's language call
:func:`ensure_telugu_reviewed` here and get a problem+json 409.
"""

from __future__ import annotations

from app.core import telugu_review
from app.core.errors import Conflict
from app.core.languages import telugu_enabled


def ensure_telugu_reviewed(what: str) -> None:
    """Refuse to make Telugu a parent language while any parent-facing Telugu text is unreviewed
    (or changed since its review) and Telugu is switched on: 409 ``telugu_texts_unreviewed``.
    A no-op while ``SOS_TELUGU_ENABLED`` is off (behaviour unchanged, ADR-0036). ``what`` names
    the setting in the message ("the school's parent language", "this guardian's language")."""
    if not telugu_enabled():
        return
    missing = telugu_review.unreviewed_keys()
    if missing:
        raise Conflict(
            f"Telugu cannot be {what} yet: {len(missing)} parent-facing Telugu texts are not "
            "reviewed by a fluent reviewer. Keep English for now, or ask SchoolOS support for "
            "the review checklist.",
            code="telugu_texts_unreviewed",
        )


__all__ = ["ensure_telugu_reviewed"]
