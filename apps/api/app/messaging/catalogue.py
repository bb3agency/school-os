"""The WhatsApp message catalogue (``templates.yaml``; ADR-0043 decision 3, ADR-0044 decisions
5-6; FR-MSG-005, FR-MSG-006, FR-LANG-004, FR-LANG-005; PRV-026).

Pure module (no database or web). Loads and validates the packaged catalogue once:

- every template is category ``utility`` (anything else fails at load: marketing templates are
  never created) and has an English and a Telugu body with the same positional variables
  ``{{1}}..{{n}}``, in order, neither first nor last in the body (Meta's rule);
- variables are short typed strings with a maximum length (PRV-026: only what the purpose needs);
- buttons: only the dynamic URL to the parent link page (ADR-0046); no opt-out button and no
  "reply STOP" text (owner decision D32: utility messages only; an inbound STOP is still honoured,
  FR-MSG-010);
- ``reviewed`` per language (FR-LANG-005);
- quick replies (FP-09, FR-MSG-066): only the absence reply codes, each with a label of at most
  25 characters per language (Meta's limit); the payload sent with them is static
  (``config.yaml`` ``absence_replies``);
- ``legacy``: older versions of a template that are still sent (FR-MSG-067: ``absence_alert``
  v2 for schools that did not turn absence replies on). They are created in every school's WABA
  like the current version.

:func:`provider_name` gives the deterministic name a template has in every school's WABA
(``sos_<key>_v<version>_<lang>``) and :func:`build_components` the Meta component list used to
create it. :func:`render_text` fills a free-form reply (texts are sent only inside the service
window the parent opened). Pricing (FR-MSG-029; ADR-0043 amendment 2026-11-09): since 1 Oct 2026
Meta charges utility templates inside an open window as well as outside it, and free-form
replies above its monthly free tier; nothing here is free by construction. The estimated rates
live in ``config.yaml`` ``cost``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import lru_cache
from importlib import resources
from typing import Any, Final, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.languages import contains_telugu, unreviewed_parent_texts
from app.messaging.config import LANGUAGES, REPLY_CODES, Language, OptinCategory, ReplyCode

Purpose = Literal[
    "optin_confirm",
    "school_notice",
    "absence_alert",
    "fee_reminder",
    "fee_receipt",
    "optin_stopped",
    "school_closure",
    "school_reopening",
    "late_arrival",
    "exam_fee_reminder",
    "admission_appointment",
    "report_card",
    "ptm_invitation",
    "ptm_cancelled",
    "attendance_letter",
]
TemplatePurpose = Literal[
    "optin_confirm",
    "school_notice",
    "absence_alert",
    "fee_reminder",
    "fee_receipt",
    "school_closure",
    "school_reopening",
    "late_arrival",
    "exam_fee_reminder",
    "admission_appointment",
    "report_card",
    "ptm_invitation",
    "ptm_cancelled",
    "attendance_letter",
]
Button = Literal["url"]
TextKey = Literal[
    "optin_stopped",
    "auto_reply",
    "auto_reply_no_phone",
    "contact_change_received",
    "absence_reply_thanks",
]

_VAR: Final = re.compile(r"\{\{(\d+)\}\}")
_NAMED: Final = re.compile(r"\{([a-z_]+)\}")
_KEY: Final = re.compile(r"^[a-z][a-z_]{2,30}$")
_NAME: Final = re.compile(r"^[a-z][a-z_]{1,30}$")
SLIP_KEYS: Final = frozenset(
    {
        "title",
        "for_parents_of",
        "categories_intro",
        "category_notices",
        "category_attendance",
        "category_fees",
        "step_scan",
        "step_send",
        "voluntary",
        "valid_until",
        "footer",
    }
)
# FP-06 (FR-MSG-077): the change-of-number slip.
CONTACT_SLIP_KEYS: Final = frozenset(
    {
        "title",
        "for_parents_of",
        "intro",
        "current_number",
        "no_number",
        "step_scan",
        "step_send",
        "after",
        "valid_until",
        "footer",
    }
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Variable(_Model):
    name: str = Field(pattern=_NAME.pattern)
    max_length: int = Field(ge=1, le=200)


class TemplateText(_Model):
    reviewed: bool
    body: str = Field(min_length=10, max_length=1024)
    url_label: str | None = Field(default=None, min_length=1, max_length=25)
    quick_reply_labels: dict[ReplyCode, str] | None = None


class Template(_Model):
    version: int = Field(ge=1, le=99)
    purpose: TemplatePurpose
    category: Literal["utility"]
    optin_category: OptinCategory | None
    variables: tuple[Variable, ...] = Field(min_length=1, max_length=10)
    buttons: tuple[Button, ...] = ()
    quick_replies: tuple[ReplyCode, ...] = ()
    en: TemplateText
    te: TemplateText

    def text(self, language: Language) -> TemplateText:
        return self.en if language == "en" else self.te

    @model_validator(mode="after")
    def _consistent(self) -> Template:
        names = [v.name for v in self.variables]
        if len(set(names)) != len(names):
            raise ValueError("variable names repeat")
        if len(set(self.buttons)) != len(self.buttons):
            raise ValueError("buttons repeat")
        wanted = set(range(1, len(self.variables) + 1))
        for language in LANGUAGES:
            text = self.text(language)
            used = [int(n) for n in _VAR.findall(text.body)]
            if set(used) != wanted or len(used) != len(wanted):
                raise ValueError(f"{language} body must use {{{{1}}}}..{{{{n}}}} once each")
            stripped = text.body.strip()
            if _VAR.match(stripped) or re.search(r"\{\{\d+\}\}[.!?]?$", stripped):
                raise ValueError(f"{language} body may not start or end with a variable")
            if ("url" in self.buttons) != (text.url_label is not None):
                raise ValueError(f"{language} url_label exactly when a url button is listed")
            labels = text.quick_reply_labels
            if bool(self.quick_replies) != (labels is not None):
                raise ValueError(f"{language} quick_reply_labels exactly with quick_replies")
            if labels is not None and (
                set(labels) != set(self.quick_replies)
                or any(not 1 <= len(v) <= 25 for v in labels.values())
            ):
                raise ValueError(f"{language} one label (1-25 characters) per quick reply")
            if re.search(r"\bSTOP\b|ఆపు", text.body):
                raise ValueError(f"{language} body may not ask parents to reply STOP (D32)")
        replies = set(self.quick_replies)
        if len(replies) != len(self.quick_replies) or not replies <= set(REPLY_CODES):
            raise ValueError("quick replies repeat or are not absence reply codes")
        if self.quick_replies and self.buttons:
            raise ValueError("a template has either a url button or quick replies")
        if contains_telugu(self.en.body) or not contains_telugu(self.te.body):
            raise ValueError("the en body is English and the te body Telugu")
        return self


class Text(_Model):
    reviewed: bool
    body: str = Field(min_length=10, max_length=1024)


class TextEntry(_Model):
    en: Text
    te: Text

    def text(self, language: Language) -> Text:
        return self.en if language == "en" else self.te


class SlipText(_Model):
    model_config = ConfigDict(extra="allow", frozen=True)
    reviewed: bool

    def get(self, key: str) -> str:
        value = (self.model_extra or {}).get(key)
        if not isinstance(value, str):
            raise KeyError(key)
        return value


class Catalogue(_Model):
    version: int = Field(ge=1)
    templates: dict[str, Template]
    legacy: dict[str, tuple[Template, ...]] = Field(default_factory=dict)
    texts: dict[TextKey, TextEntry]
    slip: dict[Language, SlipText]
    contact_slip: dict[Language, SlipText]

    @model_validator(mode="after")
    def _complete(self) -> Catalogue:
        purposes = [t.purpose for t in self.templates.values()]
        if sorted(purposes) != sorted(set(purposes)):
            raise ValueError("one template per purpose")
        for key, template in self.templates.items():
            if not _KEY.fullmatch(key) or key != template.purpose:
                raise ValueError(f"template key {key!r} must equal its purpose")
        self._check_legacy()
        for entry in self.texts.values():
            for language in LANGUAGES:
                names = set(_NAMED.findall(entry.text(language).body))
                if not names <= {"school_name", "office_phone"}:
                    raise ValueError("texts may only use {school_name} and {office_phone}")
        for language in LANGUAGES:
            extra = set((self.slip[language].model_extra or {}).keys())
            if extra != SLIP_KEYS:
                raise ValueError(f"slip.{language} must have exactly {sorted(SLIP_KEYS)}")
            extra = set((self.contact_slip[language].model_extra or {}).keys())
            if extra != CONTACT_SLIP_KEYS:
                raise ValueError(
                    f"contact_slip.{language} must have exactly {sorted(CONTACT_SLIP_KEYS)}"
                )
        return self

    def _check_legacy(self) -> None:
        """Legacy versions (FR-MSG-067): older than the current one, same purpose and
        variables, no version twice."""
        for key, older in self.legacy.items():
            current = self.templates.get(key)
            if current is None:
                raise ValueError(f"legacy template {key!r} has no current version")
            versions = [t.version for t in older]
            if len(set(versions)) != len(versions) or any(v >= current.version for v in versions):
                raise ValueError(f"legacy versions of {key!r} repeat or are not older")
            for item in older:
                if item.purpose != current.purpose or item.variables != current.variables:
                    raise ValueError(f"legacy {key!r} must keep the purpose and variables")


@lru_cache(maxsize=1)
def catalogue() -> Catalogue:
    text = resources.files("app.messaging").joinpath("templates.yaml").read_text("utf-8")
    return Catalogue.model_validate(yaml.safe_load(text))


def template(key: str, version: int | None = None) -> Template:
    """The current version of ``key``, or the given ``version`` (current or legacy)."""
    found = catalogue().templates.get(key)
    if found is None:
        raise KeyError(f"unknown template {key!r}")
    if version is None or version == found.version:
        return found
    for older in catalogue().legacy.get(key, ()):
        if older.version == version:
            return older
    raise KeyError(f"unknown template {key!r} version {version}")


def template_versions() -> list[tuple[str, Template]]:
    """Every version that is created and may be sent: current ones and legacy ones."""
    cat = catalogue()
    out = list(cat.templates.items())
    out += [(key, item) for key, older in cat.legacy.items() for item in older]
    return out


def provider_name(key: str, version: int, language: Language) -> str:
    """The template's name in every school's WABA (FR-MSG-006)."""
    return f"sos_{key}_v{version}_{language}"


def meta_language(language: Language) -> str:
    """Meta's language code for a catalogue language."""
    return {"en": "en", "te": "te"}[language]


def _example(var: Variable) -> str:
    return {
        "school_name": "Synthetic Model School",
        "notice_title": "School closed on Monday",
        "child_first_name": "Ravi",
        "date": "14/10/2026",
        "due_date": "20/10/2026",
        "amount": "2,500.00",
        "receipt_number": "RCT/2026-27/000123",
        "attendance_percent": "68.4",
    }.get(var.name, "Example")


def build_components(
    key: str, language: Language, public_base_url: str | None, version: int | None = None
) -> list[Any]:
    """Meta's ``components`` for creating the template (body with examples, buttons). A URL
    button needs ``public_base_url`` (``SOS_PUBLIC_BASE_URL``); ``ValueError`` without it.
    Quick replies (FP-09) become ``QUICK_REPLY`` buttons with the language's labels."""
    item = template(key, version)
    text = item.text(language)
    components: list[Any] = [
        {
            "type": "BODY",
            "text": text.body,
            "example": {"body_text": [[_example(v) for v in item.variables]]},
        }
    ]
    buttons: list[dict[str, Any]] = []
    for button in item.buttons:
        if button == "url":
            if not public_base_url:
                raise ValueError("a URL button needs SOS_PUBLIC_BASE_URL")
            base = public_base_url.rstrip("/")
            buttons.append(
                {
                    "type": "URL",
                    "text": text.url_label,
                    "url": f"{base}/p/{{{{1}}}}",
                    "example": [f"{base}/p/EXAMPLE"],
                }
            )
        else:
            raise ValueError(f"unknown button {button!r}")  # pragma: no cover - Literal
    labels = text.quick_reply_labels or {}
    buttons += [{"type": "QUICK_REPLY", "text": labels[code]} for code in item.quick_replies]
    if buttons:
        components.append({"type": "BUTTONS", "buttons": buttons})
    return components


def has_url_button(key: str, version: int | None = None) -> bool:
    """Whether the template's buttons include the parent link URL (ADR-0046)."""
    return "url" in template(key, version).buttons


def url_origin(public_base_url: str | None) -> str | None:
    """``scheme://host[:port]`` of ``SOS_PUBLIC_BASE_URL`` in lower case (ADR-0072): what a
    URL-button template created now points at (``msg.templates.url_origin``); None when unset."""
    if not public_base_url:
        return None
    parts = urlsplit(public_base_url.strip())
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


def check_variables(key: str, values: Mapping[str, str], version: int | None = None) -> list[str]:
    """The template's variables in order, each checked against its maximum length."""
    item = template(key, version)
    out: list[str] = []
    for var in item.variables:
        value = values.get(var.name)
        if value is None or not value.strip():
            raise ValueError(f"variable {var.name} is missing")
        clean = " ".join(value.split())
        if len(clean) > var.max_length:
            clean = clean[: var.max_length - 1].rstrip() + "…"
        out.append(clean)
    return out


def render_text(key: TextKey, language: Language, **values: str) -> str:
    """A free-form reply in ``language`` (placeholders ``{school_name}``, ``{office_phone}``)."""
    body = catalogue().texts[key].text(language).body
    return _NAMED.sub(lambda m: values.get(m.group(1), ""), body)


def unreviewed(language: Language) -> list[str]:
    """Catalogue entries in ``language`` not yet signed off by a fluent reviewer, or changed
    since the sign-off (FR-LANG-005, FR-LANG-008; review records in app/core/parent_texts.yaml)."""
    cat = catalogue()
    out = [
        f"messaging.template.{k}" for k, t in cat.templates.items() if not t.text(language).reviewed
    ]
    out += [f"messaging.text.{k}" for k, e in cat.texts.items() if not e.text(language).reviewed]
    if not cat.slip[language].reviewed:
        out.append("messaging.slip")
    if not cat.contact_slip[language].reviewed:
        out.append("messaging.contact_slip")
    if language == "te":
        out += [k for k in unreviewed_parent_texts("te") if k.startswith("messaging.")]
    return sorted(set(out))


__all__ = [
    "CONTACT_SLIP_KEYS",
    "SLIP_KEYS",
    "Button",
    "Catalogue",
    "Purpose",
    "Template",
    "TemplatePurpose",
    "TextKey",
    "build_components",
    "catalogue",
    "check_variables",
    "has_url_button",
    "meta_language",
    "provider_name",
    "render_text",
    "template",
    "template_versions",
    "unreviewed",
    "url_origin",
]
