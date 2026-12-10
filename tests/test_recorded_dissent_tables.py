from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from database.minutes import Minutes
from database.minutes_recorded_dissent import MinutesRecordedDissent
from database.recorded_dissent import RecordedDissent
from database.recorded_dissent_member import RecordedDissentMember
from enums import (
    DivisionListStatus,
    DivisionQuestionSource,
    MinutesRecordedDissentPairing,
    MinutesStatus,
    RecordedDissentChoice,
    RecordedDissentSource,
)

_SITTING_DATE = date(2023, 8, 2)
_ORDINAL = 1


def _add_minutes_and_recorded_dissent(
    session: Session,
) -> tuple[Minutes, RecordedDissent]:
    minutes = Minutes(sitting_date=_SITTING_DATE, status=MinutesStatus.LISTED)
    recorded_dissent = RecordedDissent(
        sitting_date=_SITTING_DATE,
        parliament_number=14,
        source=RecordedDissentSource.MINUTES,
        choice=RecordedDissentChoice.DISSENT,
        list_status=DivisionListStatus.NOT_PRINTED,
    )
    session.add(minutes)
    session.add(recorded_dissent)
    session.flush()
    return minutes, recorded_dissent


def _build_minutes_recorded_dissent(
    minutes_id: int, recorded_dissent_id: int
) -> MinutesRecordedDissent:
    return MinutesRecordedDissent(
        ordinal=_ORDINAL,
        choice=RecordedDissentChoice.DISSENT,
        printed_decision="Question put, and agreed to",
        printed_list="Question put, and agreed to with the following Member dissenting:- Mr Leong Mun Wai (Non-Constituency Member)",
        list_status=DivisionListStatus.STORED,
        pairing=MinutesRecordedDissentPairing.NO_MATCHING_DISSENT,
        minutes_id=minutes_id,
        recorded_dissent_id=recorded_dissent_id,
    )


def _build_member(
    recorded_dissent_id: int, list_source: RecordedDissentSource
) -> RecordedDissentMember:
    return RecordedDissentMember(
        ordinal=_ORDINAL,
        printed_name="Mr Leong Mun Wai (Non-Constituency Member)",
        list_source=list_source,
        recorded_dissent_id=recorded_dissent_id,
    )


def test_a_minutes_only_recorded_dissent_defaults_to_an_unread_question(
    scratch_session: Session,
) -> None:
    _, recorded_dissent = _add_minutes_and_recorded_dissent(scratch_session)

    assert recorded_dissent.question_source == DivisionQuestionSource.NOT_READ


def test_minutes_recorded_dissent_refuses_a_second_row_for_one_ordinal(
    scratch_session: Session,
) -> None:
    minutes, recorded_dissent = _add_minutes_and_recorded_dissent(scratch_session)
    assert minutes.id is not None
    assert recorded_dissent.id is not None
    scratch_session.add(
        _build_minutes_recorded_dissent(minutes.id, recorded_dissent.id)
    )
    scratch_session.add(
        _build_minutes_recorded_dissent(minutes.id, recorded_dissent.id)
    )

    with pytest.raises(IntegrityError):
        scratch_session.flush()


def test_member_refuses_a_second_row_for_one_list_source_and_ordinal(
    scratch_session: Session,
) -> None:
    _, recorded_dissent = _add_minutes_and_recorded_dissent(scratch_session)
    assert recorded_dissent.id is not None
    scratch_session.add(
        _build_member(recorded_dissent.id, RecordedDissentSource.MINUTES)
    )
    scratch_session.add(
        _build_member(recorded_dissent.id, RecordedDissentSource.MINUTES)
    )

    with pytest.raises(IntegrityError):
        scratch_session.flush()


def test_member_allows_the_same_ordinal_in_the_two_lists(
    scratch_session: Session,
) -> None:
    _, recorded_dissent = _add_minutes_and_recorded_dissent(scratch_session)
    assert recorded_dissent.id is not None
    scratch_session.add(
        _build_member(recorded_dissent.id, RecordedDissentSource.MINUTES)
    )
    scratch_session.add(
        _build_member(recorded_dissent.id, RecordedDissentSource.HANSARD)
    )

    scratch_session.flush()
