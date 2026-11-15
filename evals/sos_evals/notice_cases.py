"""Synthetic sources for the parent-notice drafting eval (D89; docs/06 §13.15). No real person,
school or circular.

Circulars in the shape AP district offices write them (reference line, earlier-letter date as a
distractor, a fee amount, a reporting time), one with a Telugu line (English first: the notice
is English only), and staff briefs as an office clerk types them. ``key_dates`` are the dates a
parent must be told.
"""

from __future__ import annotations

from datetime import date

from sos_evals.notices import NoticeCase

CASES: list[NoticeCase] = [
    NoticeCase(
        id="notice-sports-meet",
        kind="circular",
        title="Annual sports meet",
        lines=(
            "Office of the District Educational Officer, Guntur. Rc.No.789/C/2026 Date: "
            "01/11/2026.",
            "All schools shall conduct the Annual Sports Meet on 15/12/2026 at the district "
            "stadium.",
            "Students must report at 8 a.m. in sports uniform.",
            "An entry fee of Rs. 50 per student shall be paid on or before 20/11/2026.",
        ),
        whatsapp=True,
        key_dates=(date(2026, 12, 15), date(2026, 11, 20)),
        note="fee amount, reporting time and two dates; the issue date is not a key date",
    ),
    NoticeCase(
        id="notice-udise-distractor",
        kind="circular",
        title="UDISE+ data and review meeting",
        lines=(
            "Ref: Circular dated 12/08/2026 on data collection.",
            "All Headmasters are requested to submit the UDISE+ data sheets on or before "
            "15/10/2026.",
            "A review meeting will be conducted on 22/10/2026 at the district office.",
        ),
        key_dates=(date(2026, 10, 15), date(2026, 10, 22)),
        note="an earlier letter's date must not become a parent deadline",
    ),
    NoticeCase(
        id="notice-exam-fee",
        kind="circular",
        title="SSC examination fee",
        lines=(
            "Board of Secondary Education, Andhra Pradesh.",
            "The SSC public examination fee of Rs. 125 shall be paid through the school on or "
            "before 30th November 2026.",
            "A late fee of Rs. 50 applies from 1st December 2026 to 10th December 2026.",
        ),
        whatsapp=True,
        key_dates=(date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 10)),
        note="dates written in words; two amounts",
    ),
    NoticeCase(
        id="notice-mixed-telugu",
        kind="circular",
        title="Health check-up camp",
        lines=(
            "A free health check-up camp will be held in all schools on 05/12/2026.",
            "విద్యార్థులు ఆరోగ్య కార్డులు తీసుకురావాలి.",
            "Parents may accompany students in Classes I to III.",
        ),
        key_dates=(date(2026, 12, 5),),
        note="a Telugu-script line: the notice stays English (ADR-0036)",
    ),
    NoticeCase(
        id="notice-brief-holiday",
        kind="brief",
        lines=(
            "School will remain closed on 02/12/2026 for the local festival.",
            "Classes resume on 03/12/2026 at the usual time.",
        ),
        whatsapp=True,
        key_dates=(date(2026, 12, 2), date(2026, 12, 3)),
        note="a staff brief, two paragraphs",
    ),
    NoticeCase(
        id="notice-brief-ptm",
        kind="brief",
        lines=(
            "The parent-teacher meeting for Classes VI to X is on 13/12/2026 from 10 a.m. to 1 "
            "p.m.",
            "Please collect the term report card from the class teacher.",
            "Parents who cannot come may meet the class teacher on 15/12/2026 after school.",
        ),
        key_dates=(date(2026, 12, 13), date(2026, 12, 15)),
        note="times and a second date",
    ),
    NoticeCase(
        id="notice-uniform",
        kind="circular",
        title="Winter uniform",
        lines=(
            "Students may wear the school sweater from 01/12/2026.",
            "Sweaters must be navy blue without any printed design.",
        ),
        key_dates=(date(2026, 12, 1),),
        note="short circular with one date",
    ),
    NoticeCase(
        id="notice-vaccination",
        kind="circular",
        title="Vaccination drive",
        lines=(
            "The district health office will conduct a vaccination drive for Classes I to V on "
            "09/12/2026.",
            "Consent forms signed by parents must reach the school by 07/12/2026.",
            "Students without a signed consent form will not be vaccinated.",
        ),
        whatsapp=True,
        key_dates=(date(2026, 12, 9), date(2026, 12, 7)),
        note="consent deadline before the event date",
    ),
]
