"""The seating algorithm and the schedule checks of internal exams (ADR-0074; FR-EXM-011..
FR-EXM-020). Pure: no database, no I/O, no clock.

**Seats.** A room is a grid of benches, ``bench_rows`` from the front and ``bench_columns`` from
the left; each bench seats ``seats_per_bench`` students. A seat is ``(room, bench row, bench
column, seat on the bench)``. For neighbours the room is read as a grid of *seat columns*: seat
``s`` of bench column ``c`` is seat column ``(c - 1) * seats_per_bench + s``. Two seats are
neighbours when they are next to each other in one row (the seat columns differ by one, on one
bench or across the gap to the next bench) or one behind the other (same seat column, rows
differ by one). Diagonals are not neighbours.

**Order.** Rooms in the order the plan lists them; in a room row 1 (the front) to the last row;
in a row seat column 1 (left) to the last. Students of one class are taken in the order given
(the service sorts them by section name, roll number, name, then id).

**Interleave (``interleave-v1``).** For each seat in that order, while students remain:

1. the candidates are the classes with students left;
2. drop the classes of the seat's left and front neighbours (both already filled, because seats
   are filled in order);
3. take the candidate with the most students left; on a tie the class that comes first (class
   order, then id);
4. when step 2 leaves no candidate, take the class with the most students left anyway: that
   seat has a neighbour of its own class and is counted in ``same_class_neighbours``.

Rooms are filled one after the other, so a plan uses as few rooms (and invigilators) as the
students need. Two classes of equal size give a chequerboard; one class alone fills its seats in
order (every neighbour is counted). The same input always gives the same plan.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

ALGORITHM: Final = "interleave-v1"


@dataclass(frozen=True, slots=True, order=True)
class Seat:
    room_id: uuid.UUID
    bench_row: int
    bench_column: int
    bench_seat: int


@dataclass(frozen=True, slots=True)
class RoomGrid:
    room_id: uuid.UUID
    bench_rows: int
    bench_columns: int
    seats_per_bench: int

    @property
    def capacity(self) -> int:
        return self.bench_rows * self.bench_columns * self.seats_per_bench

    def seat_column(self, seat: Seat) -> int:
        return (seat.bench_column - 1) * self.seats_per_bench + seat.bench_seat

    def seat_at(self, row: int, seat_column: int) -> Seat | None:
        """The seat in ``row`` at ``seat_column`` (1-based), or None outside the grid."""
        width = self.bench_columns * self.seats_per_bench
        if not (1 <= row <= self.bench_rows and 1 <= seat_column <= width):
            return None
        column, seat = divmod(seat_column - 1, self.seats_per_bench)
        return Seat(self.room_id, row, column + 1, seat + 1)

    def contains(self, seat: Seat) -> bool:
        return (
            seat.room_id == self.room_id
            and 1 <= seat.bench_row <= self.bench_rows
            and 1 <= seat.bench_column <= self.bench_columns
            and 1 <= seat.bench_seat <= self.seats_per_bench
        )

    def seats(self) -> Iterator[Seat]:
        """Every seat in fill order: front row first, left to right."""
        for row in range(1, self.bench_rows + 1):
            for column in range(1, self.bench_columns + 1):
                for seat in range(1, self.seats_per_bench + 1):
                    yield Seat(self.room_id, row, column, seat)

    def neighbours(self, seat: Seat) -> list[Seat]:
        """The seats next to ``seat`` (left, right, in front, behind) inside the grid."""
        x = self.seat_column(seat)
        around = (
            (seat.bench_row, x - 1),
            (seat.bench_row, x + 1),
            (seat.bench_row - 1, x),
            (seat.bench_row + 1, x),
        )
        return [s for s in (self.seat_at(r, c) for r, c in around) if s is not None]


@dataclass(frozen=True, slots=True)
class Sitter:
    """A student sitting the session; ``class_rank`` orders the classes (lower first)."""

    student_id: uuid.UUID
    class_id: uuid.UUID
    class_rank: int
    section_id: uuid.UUID


class NotEnoughSeats(ValueError):
    def __init__(self, students: int, seats: int) -> None:
        super().__init__(f"{students} students, {seats} seats")
        self.students = students
        self.seats = seats


@dataclass(frozen=True, slots=True)
class Placement:
    seats: dict[uuid.UUID, Seat]  # student id -> seat
    same_class_neighbours: int


def capacity(rooms: Sequence[RoomGrid]) -> int:
    return sum(r.capacity for r in rooms)


def _class_queues(sitters: Sequence[Sitter]) -> list[tuple[int, uuid.UUID, list[Sitter]]]:
    grouped: dict[uuid.UUID, list[Sitter]] = {}
    ranks: dict[uuid.UUID, int] = {}
    for s in sitters:
        grouped.setdefault(s.class_id, []).append(s)
        ranks[s.class_id] = min(ranks.get(s.class_id, s.class_rank), s.class_rank)
    return sorted(
        ((ranks[c], c, list(reversed(q))) for c, q in grouped.items()),
        key=lambda t: (t[0], str(t[1])),
    )


def place(sitters: Sequence[Sitter], rooms: Sequence[RoomGrid]) -> Placement:
    """Seat every sitter (``interleave-v1``, module docstring). Raises :class:`NotEnoughSeats`
    when the rooms hold fewer seats than there are sitters, and ``ValueError`` when a student
    is listed twice."""
    ids = [s.student_id for s in sitters]
    if len(set(ids)) != len(ids):
        raise ValueError("a student is listed twice")
    if len(sitters) > capacity(rooms):
        raise NotEnoughSeats(len(sitters), capacity(rooms))
    queues = _class_queues(sitters)  # each queue is reversed: pop() gives the next student
    out: dict[uuid.UUID, Seat] = {}
    left = len(sitters)
    for room in rooms:
        taken: dict[Seat, uuid.UUID] = {}  # seat -> class id, this room
        for seat in room.seats():
            if left == 0:
                break
            x = room.seat_column(seat)
            avoid = {
                taken[n]
                for n in (room.seat_at(seat.bench_row, x - 1), room.seat_at(seat.bench_row - 1, x))
                if n is not None and n in taken
            }
            open_ = [q for q in queues if q[2]]
            fresh = [q for q in open_ if q[1] not in avoid]
            pool = fresh or open_
            best = min(pool, key=lambda q: (-len(q[2]), q[0], str(q[1])))
            sitter = best[2].pop()
            out[sitter.student_id] = seat
            taken[seat] = sitter.class_id
            left -= 1
        if left == 0:
            break
    by_student = {s.student_id: s.class_id for s in sitters}
    return Placement(out, same_class_neighbours(out, by_student, rooms))


def same_class_neighbours(
    seats: Mapping[uuid.UUID, Seat],
    class_of: Mapping[uuid.UUID, uuid.UUID],
    rooms: Sequence[RoomGrid],
) -> int:
    """How many pairs of neighbouring seats hold two students of the same class."""
    grids = {r.room_id: r for r in rooms}
    occupant = {seat: class_of[sid] for sid, seat in seats.items() if sid in class_of}
    pairs = 0
    for seat, klass in occupant.items():
        grid = grids.get(seat.room_id)
        if grid is None:
            continue
        # Count each pair once: only the right and behind neighbours.
        x = grid.seat_column(seat)
        for n in (grid.seat_at(seat.bench_row, x + 1), grid.seat_at(seat.bench_row + 1, x)):
            if n is not None and occupant.get(n) == klass:
                pairs += 1
    return pairs


def seat_label(seat: Seat, seats_per_bench: int) -> str:
    """``R2-B3`` for row 2, bench 3 with one seat a bench; ``R2-B3-A`` with two or three
    (seats on a bench are A, B, C from the left)."""
    base = f"R{seat.bench_row}-B{seat.bench_column}"
    return base if seats_per_bench == 1 else f"{base}-{'ABC'[seat.bench_seat - 1]}"


# --- schedule checks (FR-EXM-005, FR-EXM-006) -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class Paper:
    """A schedule entry as the checks see it."""

    key: str
    class_id: uuid.UUID
    sits_on: dt.date
    session: str


def clashes(papers: Iterable[Paper]) -> dict[str, list[str]]:
    """Entry key -> the keys of other entries of the same class in the same session (FR-EXM-005:
    a warning; a class sitting two papers in one session is the school's call)."""
    by_slot: dict[tuple[uuid.UUID, dt.date, str], list[str]] = {}
    for p in papers:
        by_slot.setdefault((p.class_id, p.sits_on, p.session), []).append(p.key)
    out: dict[str, list[str]] = {}
    for keys in by_slot.values():
        if len(keys) > 1:
            for k in keys:
                out[k] = sorted(x for x in keys if x != k)
    return out


__all__ = [
    "ALGORITHM",
    "NotEnoughSeats",
    "Paper",
    "Placement",
    "RoomGrid",
    "Seat",
    "Sitter",
    "capacity",
    "clashes",
    "place",
    "same_class_neighbours",
    "seat_label",
]
