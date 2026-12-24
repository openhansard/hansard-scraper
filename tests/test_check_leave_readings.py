from dataclasses import replace
from datetime import date
from typing import Optional

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session

import scripts.check_leave_readings as check_script
from crud.leave_period_printing import LeavePeriodPrintingCheckRow
from database.sitting import Sitting
from database.speaker import Speaker
from enums import (
    LeaveEntryFormat,
    LeaveNameSource,
    LeaveSpeakerLinkSource,
    LeaveYearSource,
)
from exceptions import HansardLeaveReadingCheckError
from populate.leave_periods import PlannedLeavePrinting, populate_leave_periods
from schemas.leave_line_reading import LeaveLineReading
from scripts.check_leave_readings import (
    check_leave_readings,
    get_cut_copy_rows,
    get_glued_entry_rows,
    get_nameless_unread_rows,
    get_stale_unlinked_rows,
    get_unlinked_name_form_rows,
    get_unread_bare_days_rows,
    get_unread_hand_read_rows,
    get_unread_month_phrase_rows,
    get_unread_open_ended_rows,
)
from services.leave_period import LeaveEntrySpeakerLink
from utils.leave_entry import LeaveEntry

_FULL_LINE = "Mr Lee (Tanglin) -- from 27th January to 8th February, 1986."
_PROSE_ROW = LeavePeriodPrintingCheckRow(
    id=1,
    ordinal=1,
    sitting_date=date(1986, 1, 10),
    printed_name="Mr Lee",
    carried_name=None,
    printed_from="27th January",
    printed_to="8th February, 1986",
    printed_line=_FULL_LINE,
    printed_heading_from=None,
    printed_heading_to=None,
    office_printed=None,
    entry_format=LeaveEntryFormat.PROSE_RANGE,
    name_source=LeaveNameSource.PRINTED,
    year_source=LeaveYearSource.PRINTED_IN_ENTRY,
    speaker_link_source=None,
    office_source=None,
    sitting_id=1,
    speaker_id=None,
    speaker_name=None,
    start_date=date(1986, 1, 27),
    end_date=date(1986, 2, 8),
    end_text=None,
)


def test_a_cut_copy_of_a_line_in_its_sitting_is_a_fault() -> None:
    cut_copy_row = replace(
        _PROSE_ROW,
        id=2,
        ordinal=2,
        printed_line="Mr Lee (Tanglin) -- from 27th January to 8th",
        entry_format=LeaveEntryFormat.UNREAD,
    )

    assert get_cut_copy_rows([cut_copy_row, _PROSE_ROW]) == [cut_copy_row]


def test_a_cut_copy_of_a_line_in_another_sitting_is_no_fault() -> None:
    cut_copy_row = replace(
        _PROSE_ROW,
        id=2,
        sitting_id=2,
        printed_line="Mr Lee (Tanglin) -- from 27th January to 8th",
    )

    assert get_cut_copy_rows([cut_copy_row, _PROSE_ROW]) == []


def test_two_printings_of_one_line_are_no_fault() -> None:
    second_row = replace(_PROSE_ROW, id=2, ordinal=2)

    assert get_cut_copy_rows([_PROSE_ROW, second_row]) == []


def test_a_printing_with_no_name_and_no_dates_is_a_fault() -> None:
    nameless_row = replace(
        _PROSE_ROW,
        printed_name=None,
        name_source=LeaveNameSource.NONE,
        entry_format=LeaveEntryFormat.UNREAD,
        year_source=None,
        start_date=None,
        end_date=None,
    )

    assert get_nameless_unread_rows([nameless_row, _PROSE_ROW]) == [nameless_row]


def test_a_dated_printing_with_no_name_is_no_fault() -> None:
    nameless_row = replace(
        _PROSE_ROW, printed_name=None, name_source=LeaveNameSource.NONE
    )

    assert get_nameless_unread_rows([nameless_row]) == []


def test_an_unread_month_phrase_is_a_fault() -> None:
    unread_row = replace(
        _PROSE_ROW,
        printed_line="Ms Chan Choy Siong (Delta) - from 5th September to the end of October, 1959.",
        entry_format=LeaveEntryFormat.UNREAD,
    )

    assert get_unread_month_phrase_rows([unread_row]) == [unread_row]


def test_a_read_month_phrase_is_no_fault() -> None:
    read_row = replace(
        _PROSE_ROW,
        printed_line="Dr Fong Kim Heng (Joo Chiat), Deputy Speaker - during December 1965 and January 1966.",
    )

    assert get_unread_month_phrase_rows([read_row]) == []


def test_an_unread_open_ended_grant_is_a_fault() -> None:
    unread_row = replace(
        _PROSE_ROW,
        printed_line="Mr Chan Sun Wing (Nee Soon) - Absent from all future Assembly sittings until such time as he is able to be present.",
        entry_format=LeaveEntryFormat.UNREAD,
    )

    assert get_unread_open_ended_rows([unread_row, _PROSE_ROW]) == [unread_row]


def test_an_unread_table_row_of_bare_days_is_a_fault() -> None:
    unread_row = replace(
        _PROSE_ROW,
        printed_line="Dr Ow Chin Hock| | 4 13",
        entry_format=LeaveEntryFormat.UNREAD,
    )

    assert get_unread_bare_days_rows([unread_row, _PROSE_ROW]) == [unread_row]


_GLUED_LINE = "Mr J. F. Conceicao (Katong) -: from 10th to 21st Mr Phua Bah Lee (Tampines), Parliamentary Secretary to the Minister of Defence - from 12th October to 15th November, 1972."


def test_an_entry_glued_after_a_day_and_not_read_is_a_fault() -> None:
    conceicao_row = replace(
        _PROSE_ROW,
        printed_name="Mr J. F. Conceicao",
        printed_line=_GLUED_LINE,
        entry_format=LeaveEntryFormat.UNREAD,
    )

    assert get_glued_entry_rows([conceicao_row]) == [conceicao_row]


def test_an_entry_glued_after_a_day_and_read_is_no_fault() -> None:
    conceicao_row = replace(
        _PROSE_ROW,
        printed_name="Mr J. F. Conceicao",
        printed_line=_GLUED_LINE,
        entry_format=LeaveEntryFormat.UNREAD,
    )
    phua_row = replace(
        _PROSE_ROW, id=2, printed_name="Mr Phua Bah Lee", printed_line=_GLUED_LINE
    )

    assert get_glued_entry_rows([conceicao_row, phua_row]) == []


def test_an_unlinked_name_with_honour_letters_is_a_fault() -> None:
    honour_row = replace(_PROSE_ROW, printed_name="Dr Tay Eng Soon, P.B.M")

    assert get_unlinked_name_form_rows([honour_row]) == [honour_row]


def test_a_linked_name_with_honour_letters_is_no_fault() -> None:
    honour_row = replace(
        _PROSE_ROW, printed_name="Dr Tay Eng Soon, P.B.M", speaker_id=7
    )

    assert get_unlinked_name_form_rows([honour_row]) == []


def test_an_unlinked_name_in_no_form_the_linker_reads_is_no_fault() -> None:
    assert get_unlinked_name_form_rows([_PROSE_ROW]) == []


def test_an_unlinked_name_with_a_misprinted_character_is_no_fault() -> None:
    misprinted_row = replace(_PROSE_ROW, printed_name="A/P Low Seow Chay`")

    assert get_unlinked_name_form_rows([misprinted_row]) == []


def test_an_unread_line_with_a_hand_reading_is_a_fault() -> None:
    printed_line = "Mr Lee Kuan Yew (Tanjong Pagar), Prime Minister."
    leave_line_reading = LeaveLineReading(
        sitting_date=_PROSE_ROW.sitting_date,
        printed_line=printed_line,
        readings=[],
        reason="",
    )
    unread_row = replace(
        _PROSE_ROW, printed_line=printed_line, entry_format=LeaveEntryFormat.UNREAD
    )
    read_row = replace(_PROSE_ROW, id=2, printed_line=printed_line)

    assert get_unread_hand_read_rows([unread_row, read_row], [leave_line_reading]) == [
        unread_row
    ]


def _build_planned_printing(
    sitting_id: int, printed_name: str, speaker_id: Optional[int]
) -> PlannedLeavePrinting:
    return PlannedLeavePrinting(
        sitting_id=sitting_id,
        sitting_date=_PROSE_ROW.sitting_date,
        period_key="",
        leave_entry=LeaveEntry(
            ordinal=1,
            printed_name=printed_name,
            carried_name=None,
            printed_from=None,
            printed_to=None,
            printed_line=None,
            printed_heading_from=None,
            printed_heading_to=None,
            office_printed=None,
            leave_dates=None,
            end_text=None,
            entry_format=LeaveEntryFormat.PROSE_RANGE,
            name_source=LeaveNameSource.PRINTED,
            year_source=None,
        ),
        speaker_link=(
            None
            if speaker_id is None
            else LeaveEntrySpeakerLink(speaker_id, LeaveSpeakerLinkSource.NEAR_MISS)
        ),
        is_covering_sitting=None,
        leave_office=None,
    )


def test_an_unlinked_name_the_plan_links_at_its_sitting_is_a_fault() -> None:
    stale_row = replace(_PROSE_ROW, printed_name="Mr Lee Yock Saun")
    carried_row = replace(
        _PROSE_ROW, id=2, printed_name=None, carried_name="Mr Lee Yock Saun"
    )
    linked_row = replace(stale_row, id=3, speaker_id=7)
    unlinked_row = replace(_PROSE_ROW, id=4)
    other_sitting_row = replace(stale_row, id=5, sitting_id=2)

    assert get_stale_unlinked_rows(
        [stale_row, carried_row, linked_row, unlinked_row, other_sitting_row],
        [
            _build_planned_printing(1, "Mr Lee Yock Saun", 7),
            _build_planned_printing(1, "Mr Lee", None),
            _build_planned_printing(2, "Mr Lee Yock Saun", None),
        ],
    ) == [stale_row, carried_row]


@pytest.mark.parametrize(
    ("printed_name", "is_fault"),
    [("Mr Lee Yock Saun", True), ("Mr Chew Heng Ching", False)],
)
def test_the_check_reads_an_unlinked_name_with_the_near_miss_rule(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    printed_name: str,
    is_fault: bool,
) -> None:
    monkeypatch.setattr(
        check_script,
        "build_repeatable_read_engine",
        lambda database_url: scratch_engine,
    )
    scratch_session.add(
        Sitting(
            id=1,
            sitting_date="10-1-1986",
            parlement_no=6,
            markdown_content=f"## Permission to Members to be Absent\n{printed_name} (Tanglin) - from 5th to 7th March, 1986.",
        )
    )
    scratch_session.commit()
    populate_leave_periods(scratch_session, [1])
    scratch_session.add(
        Speaker(
            name="Lee Yock Suan",
            party="PAP",
            is_legislative_assembly=False,
            parliament_number=6,
        )
    )
    scratch_session.commit()

    if not is_fault:
        check_leave_readings()
        return
    with pytest.raises(HansardLeaveReadingCheckError, match="^1 leave period"):
        check_leave_readings()
