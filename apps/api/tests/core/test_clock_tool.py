"""The tool behind ``make test-clock`` (tests/clock.py; NFR-MNT-010): what it changes in the server
binary, and that it stops when an image has another shape. Running on another day is the proof of
the rest: ``tests/core/test_clock_tool.py`` passes under ``SOS_TEST_CLOCK`` too."""

from __future__ import annotations

import datetime as dt
import importlib.util
import os
import struct
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

_spec = importlib.util.spec_from_file_location(
    "sos_test_clock_tool", Path(__file__).parents[1] / "clock.py"
)
assert _spec is not None
assert _spec.loader is not None
clock: Any = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(clock)
READ = clock.BEFORE + struct.pack("<i", clock.EPOCH_2000) + clock.AFTER


def test_NFR_MNT_010_only_the_two_clock_reads_change() -> None:
    conversion = struct.pack("<i", clock.EPOCH_2000) + b"\xe8"
    moved = clock.moved_server(b"a" + READ + conversion + READ + b"z", 86_400)
    assert moved.count(struct.pack("<i", clock.EPOCH_2000)) == 1  # the conversion
    assert moved.count(struct.pack("<i", clock.EPOCH_2000 - 86_400)) == 2


def test_NFR_MNT_010_another_shape_of_server_or_a_moment_without_offset_is_refused() -> None:
    with pytest.raises(RuntimeError, match="found 1 times"):
        clock.moved_server(READ, 86_400)
    with pytest.raises(ValueError, match="needs an offset"):
        clock.seconds_to("2027-06-01T00:02:00")


@pytest.mark.db
def test_NFR_MNT_010_python_and_the_database_agree_on_the_time(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        seen, day = c.execute(
            text("SELECT clock_timestamp(), (now() AT TIME ZONE 'UTC')::date")
        ).one()
    here = dt.datetime.now(dt.UTC)
    assert abs(seen - here) < dt.timedelta(minutes=1)
    assert abs(day - here.date()) <= dt.timedelta(days=1)
    wanted = os.environ.get("SOS_TEST_CLOCK")
    if wanted:
        assert here >= dt.datetime.fromisoformat(wanted)
