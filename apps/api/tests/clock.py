"""Run the API tests on another day: ``SOS_TEST_CLOCK=2027-06-01T00:02:00+05:30`` (NFR-MNT-010).

A test that names a date of this school year passes until that year has ended, and then fails for
everybody on the same morning. ``make test-clock`` finds it months before. Python and PostgreSQL
both move (a moved Python alone disagrees with ``now()`` in the database), without new packages:

- Python: ``time.time`` and the functions built on it, and ``datetime.now`` inside the real type,
  so that pydantic, SQLAlchemy and ``isinstance`` see the type they know;
- PostgreSQL: the test container runs a copy of its own server binary in which the two functions
  that read the clock subtract another constant (seconds from 1970 to 2000, less the shift). They
  are found by their machine code; if a new image has another shape, the run stops here.

Only for the throwaway test container, loaded by ``tests/conftest.py`` when the variable is set.
"""

from __future__ import annotations

import ctypes
import datetime as dt
import gc
import io
import struct
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any

SERVER = "/usr/lib/postgresql/16/bin/postgres"
EPOCH_2000 = 946_684_800
# sub rax, EPOCH_2000; imul rax, rax, 1000000 (GetCurrentTimestamp and clock_timestamp, amd64).
BEFORE, AFTER = bytes.fromhex("482d"), bytes.fromhex("4869c040420f00")


def seconds_to(start: str) -> int:
    moment = dt.datetime.fromisoformat(start)
    if moment.tzinfo is None:
        raise ValueError("SOS_TEST_CLOCK needs an offset, e.g. 2027-06-01T00:02:00+05:30")
    return int(moment.timestamp() - time.time())


def move_python(shift: int) -> None:
    real_time, real_ns = time.time, time.time_ns
    real_local, real_gm, real_strftime = time.localtime, time.gmtime, time.strftime
    moved: dict[str, Any] = {
        "time": lambda: real_time() + shift,
        "time_ns": lambda: real_ns() + shift * 1_000_000_000,
        "localtime": lambda s=None: real_local(time.time() if s is None else s),
        "gmtime": lambda s=None: real_gm(time.time() if s is None else s),
        "strftime": lambda f, t=None: real_strftime(f, time.localtime() if t is None else t),
    }
    for name, function in moved.items():
        setattr(time, name, function)

    def now(cls: type[dt.datetime], tz: dt.tzinfo | None = None) -> dt.datetime:
        return cls.fromtimestamp(time.time(), tz)

    # ``datetime`` is an immutable type; its dictionary is still the one the interpreter reads.
    (members,) = [d for d in gc.get_referents(dt.datetime.__dict__) if isinstance(d, dict)]
    members["now"] = classmethod(now)
    ctypes.pythonapi.PyType_Modified(ctypes.py_object(dt.datetime))


def moved_server(binary: bytes, shift: int) -> bytes:
    constant = struct.pack("<i", EPOCH_2000)
    found = binary.count(BEFORE + constant + AFTER)
    if found != 2:
        raise RuntimeError(
            f"the clock of this PostgreSQL image was found {found} times, expected 2: "
            "look at BEFORE and AFTER in tests/clock.py"
        )
    return binary.replace(
        BEFORE + constant + AFTER, BEFORE + struct.pack("<i", EPOCH_2000 - shift) + AFTER
    )


def move_container(container: Any, shift: int) -> None:
    """Before it starts: mount the moved copy of the image's own server over it."""
    client = container.get_docker_client().client
    source = client.containers.create(container.image)
    try:
        chunks, _ = source.get_archive(SERVER)
        with tarfile.open(fileobj=io.BytesIO(b"".join(chunks))) as archive:
            member = archive.extractfile("postgres")
            assert member is not None
            binary = member.read()
    finally:
        source.remove()
    path = Path(tempfile.mkdtemp(prefix="sos-test-clock-")) / "postgres"
    path.write_bytes(moved_server(binary, shift))
    path.chmod(0o755)
    container.with_volume_mapping(str(path), SERVER, "ro")
