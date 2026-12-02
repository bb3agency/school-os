"""FR-LIVE-001: the provisioning wizard takes only the boards the school's settings know.

Found in the first live walk of a new school (wave P1): the wizard's own example code was
``STATE_AP``, the school's settings, readiness profiles and protected exam windows say ``BSEAP``,
so a State Board school saw no board checks at all.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import get_args

import pytest
from pydantic import ValidationError
from tests.platform.conftest import Api, Operator, provision_payload

from app.platform.schemas import ProvisionIn
from app.platform.schemas import SupportedBoard as PlatformBoard
from app.tenancy.schemas import SupportedBoard as TenancyBoard


def test_FR_LIVE_001_platform_and_tenancy_know_the_same_boards() -> None:
    assert get_args(PlatformBoard) == get_args(TenancyBoard)


@pytest.mark.parametrize("code", ["STATE_AP", "SSC", "ICSE", "cbse"])
def test_FR_LIVE_001_an_unknown_board_code_is_refused(code: str) -> None:
    payload = provision_payload(uuid.uuid4(), boards=[code])
    with pytest.raises(ValidationError) as raised:
        ProvisionIn.model_validate(payload)
    assert raised.value.errors()[0]["loc"] == ("boards", 0)


@pytest.mark.db
def test_FR_LIVE_001_the_route_answers_422_and_creates_nothing(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    payload = provision_payload(make_plan(), boards=["STATE_AP"])
    res = api.call("POST", "/tenants", owner, json=payload)
    assert res.status_code == 422, res.text
    again = api.call("POST", "/tenants", owner, json={**payload, "boards": ["BSEAP"]})
    assert again.status_code == 201, again.text
