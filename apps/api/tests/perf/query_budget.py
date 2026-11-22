"""Count the SQL statements one request sends (NFR-PERF-017, NFR-PERF-018).

A ``before_cursor_execute`` listener on the application engine records each statement while a
:func:`counting` block is open. :class:`Captured` then answers two questions:

- ``total``: how many statements the request sent (compared with the endpoint's budget), and
- ``repeats()``: the statements sent more than :data:`REPEAT_LIMIT` times with different
  parameters, the shape of an N+1 (one query per row of a list). Statements are compared by
  their SQL text with the parameters left out, so ``WHERE id = %(id_1)s`` run once per student
  counts as one statement repeated.

Session-level statements (``set_config`` for the tenant context, savepoints) are counted too: they
are round trips like any other. Synthetic data only; nothing is logged.
"""

from __future__ import annotations

import contextlib
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine, event

REPEAT_LIMIT = 3
_SPACES = re.compile(r"\s+")


@dataclass
class Captured:
    statements: list[tuple[str, Any]] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.statements)

    def repeats(self, limit: int = REPEAT_LIMIT) -> dict[str, int]:
        """Statements (first 160 characters) sent more than ``limit`` times."""
        seen = Counter(_SPACES.sub(" ", sql).strip() for sql, _ in self.statements)
        return {sql[:160]: n for sql, n in seen.items() if n > limit}

    def matching(self, *needles: str) -> list[tuple[str, Any]]:
        """Statements whose text contains every needle (for EXPLAIN)."""
        return [(s, p) for s, p in self.statements if all(n in s for n in needles)]


@contextlib.contextmanager
def counting(engine: Engine) -> Iterator[Captured]:
    captured = Captured()

    def _record(
        _conn: Any, _cursor: Any, statement: str, parameters: Any, _context: Any, _many: bool
    ) -> None:
        captured.statements.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", _record)
    try:
        yield captured
    finally:
        event.remove(engine, "before_cursor_execute", _record)


def assert_within(
    captured: Captured, budget: int, label: str, *, repeat_limit: int = REPEAT_LIMIT
) -> None:
    """Fail when the request went over its budget or repeated a statement like an N+1.
    ``repeat_limit``: a write that records several audit events (one chain step each) sends
    the same audit statements once per event, a fixed count rather than one per row."""
    repeats = captured.repeats(repeat_limit)
    assert not repeats, f"{label}: N+1 pattern, statements repeated per row: {repeats}"
    assert captured.total <= budget, f"{label}: {captured.total} SQL statements, budget {budget}"
