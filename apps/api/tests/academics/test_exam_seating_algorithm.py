"""The seating algorithm ``interleave-v1`` and the schedule clash check (ADR-0074;
FR-EXM-005, FR-EXM-013..FR-EXM-016). Pure: no database. Synthetic ids only."""

from __future__ import annotations

import datetime as dt
import random
import uuid
from pathlib import Path

import pytest

from app.academics.exam_seating import (
    ALGORITHM,
    NotEnoughSeats,
    Paper,
    RoomGrid,
    Seat,
    Sitter,
    capacity,
    clashes,
    place,
    same_class_neighbours,
    seat_label,
)


def _uuid(n: int) -> uuid.UUID:
    return uuid.UUID(int=n)


def _class(rank: int, count: int, *, base: int) -> list[Sitter]:
    cid = _uuid(10_000 + rank)
    section = _uuid(20_000 + rank)
    return [Sitter(_uuid(base + i), cid, rank, section) for i in range(count)]


def _room(n: int, rows: int, cols: int, per: int) -> RoomGrid:
    return RoomGrid(_uuid(30_000 + n), rows, cols, per)


def test_FR_EXM_013_algorithm_is_named() -> None:
    assert ALGORITHM == "interleave-v1"


def test_FR_EXM_013_capacity_is_respected() -> None:
    rooms = [_room(1, 2, 2, 2)]  # 8 seats
    assert capacity(rooms) == 8
    with pytest.raises(NotEnoughSeats) as err:
        place(_class(1, 9, base=1), rooms)
    assert (err.value.students, err.value.seats) == (9, 8)


def test_FR_EXM_013_every_student_once_and_no_seat_twice() -> None:
    sitters = _class(1, 23, base=1) + _class(2, 17, base=100) + _class(3, 9, base=200)
    rooms = [_room(1, 4, 3, 2), _room(2, 5, 4, 2)]
    out = place(sitters, rooms)
    assert set(out.seats) == {s.student_id for s in sitters}
    assert len(set(out.seats.values())) == len(sitters)
    grids = {r.room_id: r for r in rooms}
    assert all(grids[s.room_id].contains(s) for s in out.seats.values())


def test_FR_EXM_013_rooms_fill_in_order() -> None:
    sitters = _class(1, 5, base=1) + _class(2, 5, base=100)
    rooms = [_room(1, 2, 3, 2), _room(2, 3, 3, 2)]  # 12 + 18 seats
    out = place(sitters, rooms)
    assert {s.room_id for s in out.seats.values()} == {rooms[0].room_id}


def test_FR_EXM_014_deterministic_whatever_the_input_order_inside_a_class() -> None:
    sitters = _class(1, 20, base=1) + _class(2, 14, base=100) + _class(3, 11, base=200)
    rooms = [_room(1, 5, 3, 2), _room(2, 4, 4, 1)]
    first = place(sitters, rooms)
    assert place(list(sitters), list(rooms)) == first
    # Classes arriving in another order make the same plan (classes are ordered by rank).
    shuffled = sitters[20:] + sitters[:20]
    assert place(shuffled, rooms).seats == first.seats


def test_FR_EXM_015_two_equal_classes_never_sit_next_to_their_own_class() -> None:
    sitters = _class(1, 12, base=1) + _class(2, 12, base=100)
    rooms = [_room(1, 4, 3, 2)]  # 24 seats, 6 seat columns
    out = place(sitters, rooms)
    assert out.same_class_neighbours == 0
    class_of = {s.student_id: s.class_id for s in sitters}
    for sid, seat in out.seats.items():
        for n in rooms[0].neighbours(seat):
            other = next((k for k, v in out.seats.items() if v == n), None)
            if other is not None:
                assert class_of[other] != class_of[sid]


def test_FR_EXM_015_three_classes_interleave_even_when_uneven() -> None:
    sitters = _class(1, 15, base=1) + _class(2, 10, base=100) + _class(3, 5, base=200)
    rooms = [_room(1, 5, 3, 2)]  # 30 seats
    assert place(sitters, rooms).same_class_neighbours == 0


def test_FR_EXM_015_one_class_alone_counts_its_neighbours() -> None:
    sitters = _class(1, 4, base=1)
    rooms = [_room(1, 2, 1, 2)]  # 2 x 2 seat grid
    out = place(sitters, rooms)
    assert out.same_class_neighbours == 4


def test_FR_EXM_015_random_inputs_keep_the_invariants() -> None:
    rng = random.Random(20261116)
    for _ in range(60):
        sitters: list[Sitter] = []
        for rank in range(rng.randint(1, 5)):
            sitters += _class(rank, rng.randint(0, 25), base=1000 * (rank + 1))
        rooms = [
            _room(i, rng.randint(1, 6), rng.randint(1, 4), rng.randint(1, 3))
            for i in range(rng.randint(1, 4))
        ]
        if len(sitters) > capacity(rooms):
            with pytest.raises(NotEnoughSeats):
                place(sitters, rooms)
            continue
        out = place(sitters, rooms)
        assert len(out.seats) == len(sitters)
        assert len(set(out.seats.values())) == len(sitters)
        assert place(sitters, rooms) == out
        class_of = {s.student_id: s.class_id for s in sitters}
        assert same_class_neighbours(out.seats, class_of, rooms) == out.same_class_neighbours


def test_FR_EXM_013_duplicate_student_refused() -> None:
    one = _class(1, 1, base=1)
    with pytest.raises(ValueError, match="twice"):
        place(one + one, [_room(1, 2, 2, 1)])


def test_FR_EXM_016_seat_labels_and_neighbours() -> None:
    room = _room(1, 3, 2, 2)
    seat = Seat(room.room_id, 2, 1, 2)
    assert seat_label(seat, 2) == "R2-B1-B"
    assert seat_label(Seat(room.room_id, 1, 3, 1), 1) == "R1-B3"
    # Seat B of bench 1 sits next to seat A of bench 2 (across the gap) and seat A of bench 1.
    assert set(room.neighbours(seat)) == {
        Seat(room.room_id, 2, 1, 1),
        Seat(room.room_id, 2, 2, 1),
        Seat(room.room_id, 1, 1, 2),
        Seat(room.room_id, 3, 1, 2),
    }


def test_FR_EXM_005_clashes_are_the_same_class_twice_in_one_session() -> None:
    c1, c2 = _uuid(1), _uuid(2)
    day = dt.date(2027, 2, 1)
    papers = [
        Paper("a", c1, day, "FN"),
        Paper("b", c1, day, "FN"),
        Paper("c", c1, day, "AN"),
        Paper("d", c2, day, "FN"),
    ]
    assert clashes(papers) == {"a": ["b"], "b": ["a"]}


def test_FR_EXM_027_hall_tickets_never_read_fees() -> None:
    """Owner decision D16: no exam schedule or hall-ticket module imports ``app.fees``."""
    app_dir = Path(__file__).resolve().parents[2] / "app"
    files = sorted((app_dir / "academics").glob("exam_*.py"))
    files += [app_dir / "exports" / "hall_tickets.py", app_dir / "exports" / "hall_tickets_api.py"]
    assert len(files) >= 10
    for path in files:
        imports = [
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip().startswith(("import ", "from "))
        ]
        assert not [i for i in imports if "app.fees" in i or i.startswith("from app import fees")]
