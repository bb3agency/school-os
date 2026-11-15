"""Report-card remark drafts over the gateway (ADR-0065; FR-RC-041..FR-RC-047; docs/06 §10.7).

Exposed to other modules only through :mod:`app.knowledge.service`. :func:`rewrite_remarks` sends
the children's :class:`~app.knowledge.remarks.drafts.RemarkInput` blocks (role ``remark_draft``,
feature ``report_cards``, prompt ``report_card_remark``), at most ``students_per_call`` per call,
and validates every remark against its own child's facts
(:func:`app.knowledge.remarks.drafts.validate`). English only (ADR-0036).

Call it with NO database transaction open (the provider may take seconds). A gateway refusal
(AI switched off, budget used up, rate limit, outage, invalid output) stops the remaining calls
and is reported as ``error_code``: the caller keeps the phrase-bank drafts (FR-RC-046). Logs carry
codes and counts only, never text.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Final

from app.core.logging import get_logger
from app.knowledge import composition
from app.knowledge.config.remarks import RemarksConfig, load_remarks_config
from app.knowledge.domain import Metering
from app.knowledge.gateway.errors import GatewayError, GatewayMisuse
from app.knowledge.prompts.registry import load_prompt
from app.knowledge.remarks import drafts as rules

log = get_logger(__name__)

ROLE: Final = "remark_draft"


@dataclass(frozen=True, slots=True)
class RemarkRewrite:
    checked: dict[str, rules.Checked] = field(default_factory=dict)
    """Per label: the kept remark (with the placeholder) or the reason it was refused. Labels
    of calls not made (after an error) are absent."""
    error_code: str | None = None
    """The gateway's code when a call failed (``ai_disabled``, ``ai_budget_exhausted`` ...)."""
    calls: int = 0
    model: str = ""
    prompt: str = ""
    """``<id>.v<version>`` of the prompt used."""


def config() -> RemarksConfig:
    return load_remarks_config()


def rewrite_remarks(
    tenant_id: uuid.UUID,
    items: Sequence[rules.RemarkInput],
    *,
    subject_names: Iterable[str],
    grade_labels: Iterable[str],
    max_chars: int,
) -> RemarkRewrite:
    """Rewrite the phrase-bank remarks of ``items`` (see the module docstring). Raises only
    :class:`GatewayMisuse` (a programming error)."""
    runtime = composition.runtime()
    cfg = config()
    prompt = load_prompt(cfg.prompt.id, cfg.prompt.version)
    system = prompt.render(placeholder=cfg.placeholder, max_chars=str(max_chars))
    subjects = tuple(subject_names)
    grades = tuple(grade_labels)
    checked: dict[str, rules.Checked] = {}
    calls = 0
    error: str | None = None
    for text, carried in rules.build_requests(items, cfg):
        try:
            raw = runtime.gateway.generate_json(
                Metering(tenant_id=tenant_id, feature="report_cards"),
                ROLE,
                system,
                text,
                rules.SCHEMA,
            )
        except GatewayMisuse:
            raise
        except GatewayError as exc:
            log.warning("knowledge.remarks.draft_failed", tenant_id=tenant_id, error_code=exc.code)
            error = exc.code
            break
        calls += 1
        checked.update(
            rules.validate(
                raw,
                carried,
                cfg,
                subject_names=subjects,
                grade_labels=grades,
                max_chars=max_chars,
            )
        )
    kept = sum(1 for c in checked.values() if c.text is not None)
    log.info(
        "knowledge.remarks.drafted",
        tenant_id=tenant_id,
        count=kept,
        outcome="error" if error else "ok",
    )
    return RemarkRewrite(
        checked=checked,
        error_code=error,
        calls=calls,
        model=runtime.llm_config.roles[ROLE].model,
        prompt=f"{cfg.prompt.id}.v{cfg.prompt.version}",
    )


__all__ = ["ROLE", "RemarkRewrite", "config", "rewrite_remarks"]
