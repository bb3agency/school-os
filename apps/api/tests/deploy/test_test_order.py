"""The shuffled-order run says which order it ran (docs/12 §9 "Order"; FR-QA5-136).

``make test-order`` runs pytest with ``-q``, and ``-q`` hides pytest's report header, where
pytest-random-order prints its seed: the nightly job failed for weeks and nobody could run the
same order again. The target now chooses the seed itself (or takes ``ORDER_SEED``), prints it
first and passes it on.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]


def _recipe() -> str:
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    match = re.search(r"^test-order:[^\n]*\n((?:\t[^\n]*\n)*)", text, re.MULTILINE)
    assert match, "make target test-order not found"
    return match.group(1)


def test_FR_QA5_136_test_order_always_passes_and_prints_its_seed() -> None:
    recipe = _recipe()
    assert "--random-order-seed=$$seed" in recipe
    assert re.search(r"echo [^\n]*--random-order-seed=\$\$seed", recipe)
    assert "ORDER_SEED=$$seed" in recipe  # how to run the same order again


@pytest.mark.skipif(
    shutil.which("make") is None or shutil.which("bash") is None, reason="needs make and bash"
)
@pytest.mark.parametrize("given", ["", "4242"])
def test_FR_QA5_136_the_printed_seed_is_the_one_pytest_gets(given: str) -> None:
    # Fixed arguments; UV=echo prints the pytest command instead of running it.
    out = subprocess.run(
        [str(shutil.which("make")), "-s", "test-order", "UV=echo", f"ORDER_SEED={given}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
    announced = re.search(r"--random-order-seed=(\d+) \(reproduce", out)
    passed = re.search(r"^run pytest .*--random-order-seed=(\d+)$", out, re.MULTILINE)
    assert announced, out
    assert passed, out
    assert announced.group(1) == passed.group(1)
    if given:
        assert passed.group(1) == given
