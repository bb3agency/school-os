"""Downloads of a section or class whose name is not plain ASCII (FR-DDA-437).

A section may be named with any text ("A\u20131" with the dash a phone types, a Telugu letter, an
accented name, quotes). A file name goes into an HTTP header (Latin-1 only) and into an object
key (``[a-z0-9._-]``, at most 80 characters), so it must be made of safe characters whatever the
school typed. Synthetic data only.
"""

from __future__ import annotations

import datetime as dt
import re
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine

from app.academics import service as academics
from app.academics.schemas import AttendanceEntryIn, AttendanceWrite
from app.core.db import tenant_session
from app.documents.storage import export_key

pytestmark = pytest.mark.db
EX = sys.modules["sos_test_exports_objects"]
SW = EX.SW
BASE = "/api/v1/scheme-packs"
SAFE_DISPOSITION = re.compile(r'^(attachment|inline); filename="[A-Za-z0-9._-]+"$')
# A dash typed on a phone, quotes, and a Telugu letter (a section of a Telugu-medium batch).
ODD_NAMES = ["A\u20131", 'A "EM"', "అ", "É-2"]


@pytest.fixture(scope="module")
def odd_school(world: Any, admin_engine: Engine) -> Any:
    s = EX.build_school(admin_engine, EX.W.FIXED_YEAR)
    marked = EX.student(s, roll_no="1")
    with tenant_session(s.tenant_id, s.people["owner"].user_id) as db:
        academics.record_attendance(
            db,
            SW.admin_ctx(s),
            s.ids["section_9a"],
            AttendanceWrite(
                entries=[
                    AttendanceEntryIn(
                        student_id=marked, on_date=dt.date(2026, 7, 6), status="present"
                    )
                ]
            ),
        )
    return s


def _rename(api: Any, school: Any, name: str, section: str = "section_9a") -> None:
    owner = school.people["owner"]
    path = f"/api/v1/sections/{school.ids[section]}"
    current = api.call(owner, "GET", path)
    assert current.status_code == 200, current.text
    res = api.call(
        owner,
        "PATCH",
        path,
        json={"name": name},
        headers={"If-Match": current.headers["etag"]},
    )
    assert res.status_code == 200, res.text


@pytest.mark.parametrize("name", ODD_NAMES)
def test_FR_DDA_437_scheme_attendance_downloads_with_an_odd_section_name(
    odd_school: Any, api: Any, name: str
) -> None:
    _rename(api, odd_school, name)
    office = odd_school.people["office_admin"]
    params = {
        "scheme_key": "thalliki_vandanam",
        "section_id": str(odd_school.ids["section_9a"]),
        "from_date": "2026-07-01",
        "to_date": "2026-07-31",
    }
    for suffix in ("xlsx", "print"):
        res = api.call(office, "GET", f"{BASE}/attendance/{suffix}", params=params)
        assert res.status_code == 200, res.text
        assert SAFE_DISPOSITION.match(res.headers["content-disposition"]), res.headers[
            "content-disposition"
        ]


@pytest.mark.parametrize("name", ODD_NAMES)
def test_FR_DDA_437_board_marks_sheet_downloads_with_an_odd_section_name(
    odd_school: Any, api: Any, name: str
) -> None:
    _rename(api, odd_school, name, "section_10a")
    res = api.call(
        odd_school.people["principal"],
        "GET",
        "/api/v1/exports/board-marks/bseap-ssc-internal-2027/sheet",
        params={"section_id": str(odd_school.ids["section_10a"]), "format": "xlsx"},
    )
    assert res.status_code == 200, res.text
    assert SAFE_DISPOSITION.match(res.headers["content-disposition"]), res.headers[
        "content-disposition"
    ]


@pytest.mark.parametrize(
    "label",
    ["IX É", "Ⅸ A", "IX అ", "Senior Intermediate Mathematics Physics Chemistry " * 2 + "A"],
)
def test_FR_DDA_437_a_printed_pack_of_any_class_name_has_a_storable_file_name(label: str) -> None:
    from app.core.filenames import slug

    for name in (
        f"hall-tickets-{slug(label).lower()}.pdf",
        f"ptm-pack-{slug(label).lower()}.pdf",
    ):
        export_key(uuid.uuid4(), uuid.uuid4(), name)
