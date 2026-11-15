"""Dedicated host: Meta events through the signed WhatsApp relay (FP-12; ADR-0070;
FR-MSG-099, FR-MSG-101).

The break-glass / breach-sync pattern: the host's worker pulls this school's sealed Meta
deliveries through ``app.platform.service`` (outbound only, signed with the heartbeat key;
opened with the host's relay private key) and stores each in the school's own encrypted inbox
exactly as the shared tier's webhook route does (:func:`app.messaging.service.ingest_meta_body`:
routed by the WABA's ``meta_waba`` handle, events deduplicated by key, applied by the inbox
sweep). A delivery is acknowledged to the control plane only after it was stored, so a failure
only delays it. This is the only file of ``app.messaging`` that imports the control plane.

The task runs on a dedicated host with ``SOS_WHATSAPP_RELAY_ENABLED`` and messaging on; it
does nothing anywhere else. Counts only in logs (invariant 5).
"""

from __future__ import annotations

from typing import Any, Final

from celery import shared_task

from app.core.config import DeploymentMode, Settings, get_settings
from app.core.logging import get_logger
from app.messaging import service
from app.messaging.runtime import settings as messaging_settings
from app.platform import service as control_plane

log = get_logger(__name__)
TASK: Final = "messaging.relay_pull"
# The pull cadence (seconds); app/platform/billing.yaml whatsapp_relay.pull_interval_seconds
# documents the same value for operators.
PULL_INTERVAL_SECONDS: Final = 30.0


def relay_host(settings: Settings | None = None) -> bool:
    s = settings or messaging_settings()
    return (
        s.deployment_mode is DeploymentMode.DEDICATED
        and s.whatsapp_relay_enabled
        and service.available(s)
    )


def pull() -> dict[str, int]:
    """One run: pull, store and acknowledge until nothing waits (bounded rounds)."""
    if not relay_host():
        return {"rounds": 0}
    totals = control_plane.pull_whatsapp_relay(service.ingest_meta_body)
    if totals.get("received"):
        log.info(
            "messaging.relay.pulled",
            count=totals.get("stored", 0),
            outcome=f"received:{totals.get('received', 0)},failed:{totals.get('failed', 0)}",
        )
    return totals


@shared_task(name=TASK, acks_late=True, ignore_result=True)
def relay_pull() -> dict[str, int]:
    return pull()


def beat_schedule(settings: Settings | None = None) -> dict[str, dict[str, Any]]:
    """Every 30 s on a dedicated relay host; nothing elsewhere."""
    s = settings or get_settings()
    if s.deployment_mode is not DeploymentMode.DEDICATED or not s.whatsapp_relay_enabled:
        return {}
    return {"messaging-relay-pull": {"task": TASK, "schedule": PULL_INTERVAL_SECONDS}}


__all__ = ["TASK", "beat_schedule", "pull", "relay_host", "relay_pull"]
