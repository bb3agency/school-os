"""How SchoolOS AI handles the school's data (``GET /knowledge/data-handling``;
FR-KB-118..FR-KB-121; docs/06 §15.2; D89, lead default, PO to confirm).

Facts only, read at request time, so the page can never say more than the deployment does:

- **provider**: the provider of the ``answer`` role in ``models.yaml`` (every product role runs
  on one provider, ADR-0033; the fallback is named only when it is the one configured);
- **region**: ``SOS_LLM_GCP_LOCATION`` for Gemini (asia-south1 by default), and whether it is an
  India location (``core.config.INDIA_GCP_LOCATIONS``);
- **zero data retention**: ``confirmed`` only while ``SOS_LLM_ZDR_CONFIRMED`` (or, for the
  Anthropic fallback, ``SOS_ANTHROPIC_ZDR_CONFIRMED``) is true, else ``not_confirmed`` with the
  "not confirmed" text;
- **offline**: ``SOS_KB_PROVIDER_MODE`` fake (local and CI: no provider is called at all);
- **the school's AI switch**: ``SOS_KB_ENABLED`` and the school's own setting and flag;
- **what is sent and never sent** per feature, and **retention**: ``data_handling.yaml`` with
  ``query_log.retention_days``.

No student data, no money and no tokens: the same answer for everyone who may read it.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Final

from app.core.config import INDIA_GCP_LOCATIONS, KnowledgeProviderMode
from app.knowledge.config.data_handling import load_data_handling_config
from app.knowledge.policy import read_ai_settings
from app.knowledge.schemas import DataHandlingFeatureOut, DataHandlingOut

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.knowledge.composition import Runtime

from app.knowledge.domain import ModelRole

ANSWER_ROLE: Final[ModelRole] = "answer"


def facts(session: Session, tenant_id: uuid.UUID, *, runtime: Runtime) -> DataHandlingOut:
    """The page's facts for the school of ``session`` (see the module docstring)."""
    text = load_data_handling_config()
    settings = runtime.settings
    llm = runtime.llm_config
    provider = llm.roles[ANSWER_ROLE].provider
    if provider == "gemini":
        region = settings.llm_gcp_location
        zdr = settings.llm_zdr_confirmed
    else:  # the Anthropic fallback: its own agreement flag, no Google region
        region = "global"
        zdr = settings.anthropic_zdr_confirmed
    school_on = settings.kb_enabled and read_ai_settings(session, tenant_id, config=llm).ai_enabled
    offline = settings.resolved_kb_provider_mode is KnowledgeProviderMode.FAKE
    days = llm.query_log.retention_days
    return DataHandlingOut(
        provider=text.providers.get(provider, provider),
        provider_key=provider,
        model_region=region,
        model_region_label=text.regions.get(region, region),
        region_in_india=region in INDIA_GCP_LOCATIONS,
        zero_data_retention="confirmed" if zdr else "not_confirmed",
        zero_data_retention_text=text.zdr.confirmed if zdr else text.zdr.not_confirmed,
        offline=offline,
        offline_note=text.offline_note if offline else None,
        school_ai_enabled=school_on,
        features=[
            DataHandlingFeatureOut(
                key=f.key, title=f.title, sends=list(f.sends), never=list(f.never)
            )
            for f in text.features
        ],
        always=list(text.always),
        retention=[
            text.retention.questions.format(days=days),
            text.retention.drafts,
            text.retention.ledger,
        ],
        query_retention_days=days,
        config_version=text.version,
    )


__all__ = ["facts"]
