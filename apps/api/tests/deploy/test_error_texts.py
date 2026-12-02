"""Every error a person can meet is said in plain words (FR-UX-ERR-001..003; docs/09 §3).

``scripts/check_error_texts.py`` reads the codes the API can answer with from its source and
compares them with the web's texts. A new code without a text fails here: before this, many
were shown as "Some details need attention" or "Something went wrong".
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture(scope="module")
def checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "sos_check_error_texts", ROOT / "scripts" / "check_error_texts.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_FR_UX_ERR_001_every_code_a_person_can_meet_has_its_text(checker: ModuleType) -> None:
    codes = checker.collect(ROOT)
    # The reader still reads the source: whole families of codes, not a handful.
    assert len(codes.problem) > 350
    assert len(codes.fields) > 350
    assert (
        "POST /api/v1/report-card-batches/{batch_id}/approve" in codes.problem["exams_not_locked"]
    )
    assert "POST /api/v1/fees/bank-statements" in codes.fields["formula_cell"]
    missing = checker.missing(ROOT, codes)
    assert not missing, (
        "error codes without a text (python scripts/check_error_texts.py says how):\n"
        + "\n".join(missing)
    )


def test_FR_UX_ERR_001_an_alias_names_a_code_that_exists_and_a_text_that_exists(
    checker: ModuleType,
) -> None:
    messages = checker._messages(ROOT)
    codes = checker.collect(ROOT)
    known = {
        e.partition(":")[2] for v in checker.RUN_TIME.values() if isinstance(v, list) for e in v
    }
    for name, table, found in (
        ("CODE_ALIASES", "errors.api", codes.problem),
        ("FIELD_ALIASES", "errors.field", codes.fields),
    ):
        pairs = checker.aliases(ROOT, name)
        assert len(pairs) > 40, name
        assert [c for c in pairs if c not in found and c not in known] == [], name
        assert [t for t in pairs.values() if not checker._told(messages, table, t)] == [], name


def test_FR_UX_ERR_001_the_allowlists_are_short_and_give_a_reason(checker: ModuleType) -> None:
    reasons = {**checker.PROGRAM_ONLY, **checker.PROGRAM_ONLY_FIELDS}
    assert len(reasons) <= 30
    assert all(len(reason) > 15 for reason in reasons.values())


def test_FR_UX_ERR_001_the_reader_follows_a_code_to_its_route(
    checker: ModuleType, tmp_path: Path
) -> None:
    app = tmp_path / "apps" / "api" / "app"
    (app / "core").mkdir(parents=True)
    (app / "shop").mkdir()
    for folder in (app, app / "core", app / "shop"):
        (folder / "__init__.py").write_text("", encoding="utf-8")
    (app / "core" / "errors.py").write_text(
        "class DomainError(Exception):\n"
        "    code: str = 'internal_error'\n"
        "class Conflict(DomainError):\n"
        "    status, code = 409, 'conflict'\n"
        "class ValidationFailed(DomainError):\n"
        "    status, code = 422, 'validation_error'\n",
        encoding="utf-8",
    )
    (app / "shop" / "service.py").write_text(
        "from app.core.errors import Conflict, ValidationFailed\n"
        "_BUSY = {'a': ('shop_busy', 'Busy')}\n"
        "class SoldOut(Conflict):\n"
        "    code = 'sold_out'\n"
        "def _bad(field, code):\n"
        "    return ValidationFailed([{'field': field, 'code': code,\n"
        "                              'message_key': f'errors.{code}'}])\n"
        "def buy(n, key):\n"
        "    if n < 0:\n"
        "        raise _bad('n', 'too_few' if n < -5 else 'below_zero')\n"
        "    if key:\n"
        "        code, text = _BUSY[key]\n"
        "        raise Conflict(text, code=code)\n"
        "    raise SoldOut()\n"
        "def unused(code):\n"
        "    raise Conflict('x', code=code.upper())\n",
        encoding="utf-8",
    )
    (app / "shop" / "api.py").write_text(
        "from fastapi import APIRouter\n"
        "from app.shop import service\n"
        "router = APIRouter(prefix='/api/v1/shop')\n"
        "@router.post('/buy')\n"
        "def buy(n, key):\n"
        "    return service.buy(n, key)\n"
        "@router.get('/open')\n"
        "def is_open():\n"
        "    return True\n",
        encoding="utf-8",
    )
    codes = checker.collect(tmp_path)
    buy = {"POST /api/v1/shop/buy"}
    assert dict(codes.problem) == {
        "sold_out": buy,
        "shop_busy": buy,
        "validation_error": buy,
        "conflict": buy,  # the class's own code, when the one given is read from a table
    }
    assert dict(codes.fields) == {"too_few": buy, "below_zero": buy}
    assert codes.dynamic == {"app.shop.service:unused (code.upper())"}


def test_FR_UX_ERR_001_the_checker_names_the_feature_that_would_be_silent(
    checker: ModuleType, tmp_path: Path
) -> None:
    web = tmp_path / "apps" / "web"
    (web / "messages").mkdir(parents=True)
    (web / "src" / "lib").mkdir(parents=True)
    (web / "src" / "features" / "shop").mkdir(parents=True)
    (web / "src" / "features" / "till").mkdir()
    (web / "messages" / "en.json").write_text(
        '{"errors": {"api": {"gone": {"title": "Gone", "body": "Reload."}}, "field": {}},'
        ' "shop": {"errors": {"sold_out": {"title": "Sold out", "body": "Come back."}}}}',
        encoding="utf-8",
    )
    (web / "src" / "lib" / "api-errors.ts").write_text(
        'const CODE_ALIASES: X = {\n  left: "gone",\n};\n', encoding="utf-8"
    )
    call = 'api.POST("/api/v1/shop/buy");\n'
    (web / "src" / "features" / "shop" / "a.tsx").write_text(
        call + '<ApiErrorAlert error={e} namespace="shop" />', encoding="utf-8"
    )
    (web / "src" / "features" / "till" / "b.tsx").write_text(
        call + "<ApiErrorAlert error={e} />", encoding="utf-8"
    )
    route = {"POST /api/v1/shop/buy"}
    codes = checker.Codes({"sold_out": route, "left": route, "odd": set()}, {"few": route}, set())
    lines = [x for x in checker.missing(tmp_path, codes) if x.startswith(("problem", "field"))]
    said = [x for x in lines if "no route" not in x or "odd" in x]
    assert said == [
        "problem: odd: no text in any feature (no route)",
        "problem: sold_out: no text in till (POST /api/v1/shop/buy)",
        "field: few: no text in shop, till (POST /api/v1/shop/buy)",
    ]
