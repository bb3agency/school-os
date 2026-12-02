"""Typed view of ``app/ops/config.yaml`` (outbox retention, D51; redelivery, D110)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any

import yaml

TASK_LIMIT_MINUTES = 15  # ``task_time_limit`` of ``sos_worker.celery_app`` (pinned by a test)


@dataclass(frozen=True, slots=True)
class OpsConfig:
    outbox_delivered_retention_days: int
    redelivery_first_wait_minutes: int
    redelivery_wait_factor: int
    redelivery_max: int
    redelivery_sweep_seconds: int
    redelivery_batch: int


def parse_config(raw: Mapping[str, Any]) -> OpsConfig:
    days = int(raw["outbox"]["delivered_retention_days"])
    if days < 1:
        raise ValueError("outbox.delivered_retention_days must be at least 1")
    again = raw["outbox"]["redelivery"]
    cfg = OpsConfig(
        outbox_delivered_retention_days=days,
        redelivery_first_wait_minutes=int(again["first_wait_minutes"]),
        redelivery_wait_factor=int(again["wait_factor"]),
        redelivery_max=int(again["max_redeliveries"]),
        redelivery_sweep_seconds=int(again["sweep_seconds"]),
        redelivery_batch=int(again["batch"]),
    )
    if cfg.redelivery_first_wait_minutes <= TASK_LIMIT_MINUTES:
        raise ValueError("outbox.redelivery.first_wait_minutes must be longer than a task may run")
    if min(cfg.redelivery_wait_factor, cfg.redelivery_max, cfg.redelivery_batch) < 1:
        raise ValueError("outbox.redelivery values must be at least 1")
    return cfg


@lru_cache(maxsize=1)
def load_config() -> OpsConfig:
    text = resources.files("app.ops").joinpath("config.yaml").read_text("utf-8")
    return parse_config(yaml.safe_load(text))
