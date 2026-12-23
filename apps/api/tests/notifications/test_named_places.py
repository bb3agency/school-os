"""No text SchoolOS shows or sends names a menu that does not exist (FR-DDA-476): the school's
menu group is "School admin", there is no "Settings" menu."""

from __future__ import annotations

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
# "Account & Settings" is Razorpay's own menu.
SETTINGS_MENU = re.compile(r"(?<!Account & )\bSettings ?(>|→)")


def test_FR_DDA_476_no_api_text_sends_a_person_to_a_settings_menu() -> None:
    lost = [
        f"{path.relative_to(APP)}:{number}"
        for path in sorted(APP.rglob("*"))
        if path.suffix in {".py", ".yaml"}
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if SETTINGS_MENU.search(line)
    ]
    assert lost == []
