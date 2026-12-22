"""The guided walk of docs/pilot/07 names only what exists (FR-SHW-029, FR-SHW-030).

The person who presents SchoolOS follows that page word by word in front of a school. A renamed
menu entry, a removed button or a changed price must fail here and not in the room.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from itertools import pairwise
from pathlib import Path
from types import ModuleType
from typing import Any

from app.devtools import demo, demo_modules
from app.devtools import plan as synth
from app.devtools.corpus import build_corpus
from app.identity import synthetic
from app.knowledge.domain import SearchResultBlock
from app.knowledge.gateway.fake import NOT_FOUND_EN

ROOT = Path(__file__).resolve().parents[4]
WALK = ROOT / "docs" / "pilot" / "07-guided-walk.md"
WEB = ROOT / "apps" / "web"
SHELL = WEB / "src" / "components" / "shell"

_ROW = re.compile(
    r"^\| (\d+)-(\d+) \| (\d+) \| `([^`]+)` \| ([^|]+) \| `(/[^`]*)` \|$", re.MULTILINE
)
_HREF = re.compile(r'href: "([^"]+)"')
# Shown by the presenter's own bold headings, not by a screen.
_LEADS = ("Do:", "Say:", "Solves:", "Be honest:", "If it says")


@dataclass(frozen=True)
class Stop:
    start: int
    end: int
    step: int
    person: str
    menu: str
    path: str


@cache
def _text() -> str:
    return WALK.read_text(encoding="utf-8")


def _section(title: str) -> str:
    return _text().split(f"\n## {title}", 1)[1].split("\n## ", 1)[0]


def _stops(title: str) -> list[Stop]:
    return [
        Stop(int(a), int(b), int(n), person, menu.strip(), path)
        for a, b, n, person, menu, path in _ROW.findall(_section(title))
    ]


def _all_stops() -> list[Stop]:
    return _stops("2. ") + _stops("3. ")


@cache
def _messages() -> Any:
    return json.loads((WEB / "messages" / "en.json").read_text(encoding="utf-8"))


def _values(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for value in node.values():
            yield from _values(value)
    elif isinstance(node, str):
        yield node


def _message(key: str) -> str:
    node = _messages()
    for part in key.split("."):
        node = node[part]
    assert isinstance(node, str)
    return node


@cache
def _menu() -> dict[str, tuple[str, frozenset[str]]]:
    """Address -> (name in the menu, permissions of which one is enough), from the real menu."""
    source = (SHELL / "SchoolShell.tsx").read_text(encoding="utf-8")
    out: dict[str, tuple[str, frozenset[str]]] = {}
    parts = _HREF.split(source)  # text, address, what follows it, address, ...
    for href, rest in zip(parts[1::2], parts[2::2], strict=True):
        label = re.search(r'label: t\("([^"]+)"\)', rest)
        if label is None:
            continue  # a landing page of an entry, not an entry
        wanted = re.search(r'permission: (\[[^\]]*\]|"[^"]+")', rest)
        keys = frozenset(re.findall(r'"([^"]+)"', wanted.group(1))) if wanted else frozenset()
        out[href] = (_message(label.group(1)), keys)
    return out


@cache
def _role_of() -> dict[str, str]:
    names = synth.sign_in_names(demo.SIGN_IN_SUFFIX)
    return {name: role for (role, _ordinal), name in names.items()}


def test_FR_SHW_029_the_walks_are_whole_and_keep_their_time() -> None:
    long, short = _stops("2. "), _stops("3. ")
    for stops, minutes in ((long, 20), (short, 7)):
        assert stops[0].start == 0
        assert stops[-1].end == minutes
        assert all(a.end == b.start for a, b in pairwise(stops))
    steps = [int(n) for n in re.findall(r"^### Step (\d+)\.", _text(), re.MULTILINE)]
    assert steps == [s.step for s in long] == list(range(1, len(long) + 1))
    same = {(s.step, s.person, s.menu, s.path) for s in long}
    assert {(s.step, s.person, s.menu, s.path) for s in short} <= same


def test_FR_SHW_029_every_menu_name_and_page_exists() -> None:
    menu = _menu()
    assert len(menu) > 60  # the parser still reads the menu
    pages = WEB / "src" / "app" / "[locale]" / "(school)"
    for stop in _all_stops():
        assert menu[stop.path][0] == stop.menu, stop
        page = pages / stop.path.strip("/")
        assert (page / "page.tsx").is_file() or list(page.glob("(*)/page.tsx")), stop


def test_FR_SHW_029_each_person_exists_and_sees_the_page() -> None:
    roles = json.loads((SHELL / "route-permissions.json").read_text(encoding="utf-8"))["roles"]
    for stop in _all_stops():
        role = _role_of()[stop.person]
        wanted = _menu()[stop.path][1]
        assert not wanted or wanted & set(roles[role]), (stop, role)
    named = set(re.findall(r"`([a-z0-9]+\.demo)`", _text()))
    assert named <= set(_role_of())


def test_FR_SHW_029_every_name_in_bold_is_on_a_screen() -> None:
    shown = set(_values(_messages()))
    walk = _section("2. ") + _section("3. ") + _section("4. ")
    bold = [b for b in re.findall(r"\*\*([^*]+)\*\*", walk) if not b.startswith(_LEADS)]
    assert len(bold) > 25
    assert [b for b in bold if b not in shown] == []


def test_FR_SHW_029_the_starting_state_is_the_seeded_one() -> None:
    teacher = next(s for s in _stops("2. ") if s.path == "/attendance").person
    assert teacher == "teacher6a.demo"
    assert ("VI", "A") in demo_modules.TODAY_LEFT
    assert f"{['No', 'One', 'Two', 'Three', 'Four'][len(demo_modules.TODAY_LEFT)]} classes" in (
        _text()
    )
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    for target in set(re.findall(r"`make ([a-z-]+)`", _text())):
        assert re.search(rf"^{target}:", makefile, re.MULTILINE), target


def test_FR_SHW_030_no_password_and_the_published_prices() -> None:
    assert synthetic.DEFAULT_PASSWORD not in _text()
    catalogue = (WEB / "src" / "features" / "marketing" / "catalogue.ts").read_text(
        encoding="utf-8"
    )
    published = {int(n) for n in re.findall(r"(?:monthlyInr|oneTimeFeeInr): (\d+)", catalogue)}
    amounts = re.findall(r"₹(\d[\d,]*(?:\.\d+)?)", _text())
    assert {int(a.replace(",", "")) for a in amounts if "." not in a} == published
    extra = re.search(r"EXTRA_ANSWER_INR = ([\d.]+)", catalogue)
    assert extra is not None
    assert {float(a) for a in amounts if "." in a} == {float(extra.group(1))}


def test_FR_SHW_030_the_page_is_listed_and_answers_enough_questions() -> None:
    readme = (WALK.parent / "README.md").read_text(encoding="utf-8")
    assert f"({WALK.name})" in readme
    rows = re.findall(r"^\| (\d+) \| [^|]+\? \| |^\| (\d+) \| ", _section("6. "), re.MULTILINE)
    assert len(rows) >= 20
    for word in ("Aadhaar", "Tally", "UDISE+", "WhatsApp", "Telugu", "internet", "Mumbai"):
        assert word in _section("6. "), word


def _gateway_tests() -> ModuleType:
    name = "sos_test_gateway_transport_walk"
    path = ROOT / "apps" / "api" / "tests" / "knowledge" / "test_gateway_transport.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_FR_SHW_029_ask_says_what_the_presenter_promises() -> None:
    """On the laptop's stand-in, over every paper of the demo school."""
    blocks = tuple(
        SearchResultBlock(f"sos://doc/{n}/v1#p1", document.title, "\n".join(document.paragraphs))
        for n, document in enumerate(build_corpus(demo.DEMO_SCHOOL_NAME, demo.FIRST_YEAR))
    )
    ask = _gateway_tests().run_fake_ask
    guide = (ROOT / "docs" / "guides" / "presenting-schoolos.md").read_text(encoding="utf-8")
    for page, question in (
        (_text(), "When does the swimming pool open?"),
        (guide, "What is the bus fare to Guntur?"),
    ):
        assert question in page
        assert [s.text for s in ask(question, blocks)[1].segments] == [NOT_FOUND_EN], question
    exams = "When are the half-yearly exams?"
    assert exams in guide
    assert "December" in ask(exams, blocks)[1].segments[0].text
