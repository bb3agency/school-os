"""Release guard for what passages are masked and cleaned with (FR-REL-003, PRV-013, FR-KB-128).

A passage keeps the text it got when its document was indexed. When the Aadhaar mask or the
cleaning in front of it changes, documents indexed before must be indexed again:
``index_rules`` in ``chunking.yaml`` goes up by one and ``python -m app.release apply`` does it once
per school. This test pins the code of both (comments and docstrings do not count), so a change
cannot land without that decision.
"""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path

from app.core import redaction
from app.knowledge.config.chunking import load_chunking_config
from app.knowledge.ingestion import clean

PINNED = (1, "7194351f427122cd")


def _code(path: str) -> str:
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list):
            # Docstrings, and the string statements that document constants.
            node.body = [  # type: ignore[attr-defined]
                x
                for x in body
                if not (
                    isinstance(x, ast.Expr)
                    and isinstance(x.value, ast.Constant)
                    and isinstance(x.value.value, str)
                )
            ]
    return ast.dump(tree)


def fingerprint() -> str:
    raw = "\n".join(_code(str(m.__file__)) for m in (redaction, clean))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def test_FR_REL_003_a_change_of_the_mask_needs_a_decision_about_indexed_documents() -> None:
    now = (load_chunking_config().index_rules, fingerprint())
    assert now == PINNED, (
        "app/core/redaction.py or app/knowledge/ingestion/clean.py changed. If text that was "
        "indexed before would now be masked or cleaned differently, raise index_rules in "
        f"chunking.yaml by one (the release then indexes every document again); then pin {now}."
    )
