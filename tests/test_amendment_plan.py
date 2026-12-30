from datetime import datetime

import pytest
from sqlalchemy import Connection, Engine, event
from sqlmodel import Session, SQLModel

from crud.amendment import CRUDAmendment
from crud.amendment_person import CRUDAmendmentPerson
from crud.motion_result import CRUDMotionResult
from enums import (
    AmendmentOutcome,
    AmendmentTarget,
    MotionResultKind,
    PutForwardRole,
    PutForwardRule,
    ReportType,
    SpeechKind,
)
from exceptions import HansardWriteCheckError
from populate.amendments import (
    get_amendment_plan,
    populate_amendments,
    write_amendment_plan,
)
from populate.put_forward import populate_put_forward
from schemas.hand_read_amendment import HandReadAmendment, HandReadAmendmentKey
from schemas.hand_read_motion_result import HandReadMotionResult
from tests.put_forward_seed import MOTION_LINE, seed_report, seed_speaker
from tests.refresh_role_grants import (
    get_grant_violations,
    get_role_grants,
    get_write_role_blocks,
)

_BILL_SPRS_REPORT_ID = "bill-1#"
_MOTION_SPRS_REPORT_ID = "motion-1#"
_RESUMED_SPRS_REPORT_ID = "motion-2#"
_HAND_READ_DATE = datetime(2020, 3, 6)
_FIRST_DATE = datetime(2026, 11, 9)
_RESUMED_DATE = datetime(2026, 11, 10)
_CHANGE_LINE = 'In page 3, line 4: to leave out "may" and insert "must".'
_AGREED_LINE = "Amendment agreed to."
_BILL_LINES = [
    ("Bill considered in Committee.", SpeechKind.PROCEDURAL, None),
    ("Mr Chairman, I beg to move the amendment.", SpeechKind.SPEECH, 1),
    (_CHANGE_LINE, SpeechKind.PROCEDURAL, None),
    (_AGREED_LINE, SpeechKind.PROCEDURAL, None),
]


@pytest.fixture(autouse=True)
def _no_hand_read_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("populate.amendments.get_hand_read_amendments", lambda: ())
    monkeypatch.setattr("populate.amendments.get_hand_read_motion_results", lambda: ())


def _seed_bill(session: Session, sitting_date: datetime) -> int:
    speaker_id = seed_speaker(session, "Louis Ng Kok Kwang")
    return seed_report(
        session,
        _BILL_SPRS_REPORT_ID,
        ReportType.BILL,
        sitting_date,
        "A BILL",
        [
            (transcript, kind, speaker_id if kind == SpeechKind.SPEECH else None)
            for transcript, kind, _ in _BILL_LINES
        ],
    )


def _build_hand_read_amendment(change_number: int) -> HandReadAmendment:
    return HandReadAmendment(
        sprs_report_id=_BILL_SPRS_REPORT_ID,
        ordinal=2,
        change_number=change_number,
        target=AmendmentTarget.BILL,
        printed_text=_CHANGE_LINE,
        outcome=AmendmentOutcome.AGREED,
        outcome_text=_AGREED_LINE,
        outcome_sprs_report_id=_BILL_SPRS_REPORT_ID,
        outcome_ordinal=4,
        printed_name="Mr Louis Ng Kok Kwang (Nee Soon)",
        rule=PutForwardRule.SPEECH_LINK,
    )


def test_a_hand_read_amendment_to_an_amendment_holds_the_id_of_the_first(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_bill(scratch_session, _HAND_READ_DATE)
    first = _build_hand_read_amendment(1)
    second = _build_hand_read_amendment(2).model_copy(
        update={
            "amends": HandReadAmendmentKey(
                sprs_report_id=_BILL_SPRS_REPORT_ID, ordinal=2, change_number=1
            ),
            "also_named": ("Mr Nobody",),
        }
    )
    monkeypatch.setattr(
        "populate.amendments.get_hand_read_amendments", lambda: (second, first)
    )

    write_amendment_plan(scratch_session, get_amendment_plan(scratch_session))
    write_amendment_plan(scratch_session, get_amendment_plan(scratch_session))

    [first_row, second_row] = CRUDAmendment(scratch_session).get_rows()
    assert second_row.amends_id == first_row.id
    assert first_row.speaker_id is not None
    [person_row] = CRUDAmendmentPerson(scratch_session).get_rows()
    assert (person_row.role, person_row.amendment_id, person_row.speaker_id) == (
        PutForwardRole.ALSO_NAMED,
        second_row.id,
        None,
    )


def test_a_hand_read_outcome_missing_from_its_paragraph_stops_the_plan(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_bill(scratch_session, _HAND_READ_DATE)
    monkeypatch.setattr(
        "populate.amendments.get_hand_read_amendments",
        lambda: (
            _build_hand_read_amendment(1).model_copy(
                update={"outcome_text": "Amendment negatived."}
            ),
        ),
    )

    with pytest.raises(HansardWriteCheckError, match="is not in paragraph 4"):
        get_amendment_plan(scratch_session)


def test_a_hand_read_motion_result_is_stored(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_report(
        scratch_session,
        _MOTION_SPRS_REPORT_ID,
        ReportType.MOTION,
        _HAND_READ_DATE,
        "A MOTION",
        [
            (MOTION_LINE, SpeechKind.SPEECH, None),
            ("Question put, and agreed to.", SpeechKind.PROCEDURAL, None),
        ],
    )
    monkeypatch.setattr(
        "populate.amendments.get_hand_read_motion_results",
        lambda: (
            HandReadMotionResult(
                sprs_report_id=_MOTION_SPRS_REPORT_ID,
                ordinal=1,
                result=MotionResultKind.AGREED,
                result_text="Question put, and agreed to.",
                result_sprs_report_id=_MOTION_SPRS_REPORT_ID,
                result_ordinal=2,
            ),
        ),
    )

    write_amendment_plan(scratch_session, get_amendment_plan(scratch_session))

    [motion_result_row] = CRUDMotionResult(scratch_session).get_rows()
    assert motion_result_row.result == MotionResultKind.AGREED


def test_the_refresh_leaves_a_sitting_the_hand_reading_covers(
    scratch_session: Session,
) -> None:
    report_id = _seed_bill(scratch_session, _HAND_READ_DATE)

    assert populate_amendments(scratch_session, [report_id]) == []
    assert CRUDAmendment(scratch_session).get_rows() == []


def test_the_refresh_adds_a_new_bills_amendment_once_within_its_grants(
    scratch_engine: Engine, scratch_session: Session
) -> None:
    report_id = _seed_bill(scratch_session, _FIRST_DATE)
    statements: list[str] = []

    def record_statement(
        connection: Connection, cursor: object, statement: str, *_: object
    ) -> None:
        statements.append(statement)

    event.listen(scratch_engine, "before_cursor_execute", record_statement)
    unread_report_ids = populate_amendments(scratch_session, [report_id])
    scratch_session.commit()
    populate_amendments(scratch_session, [report_id])
    event.remove(scratch_engine, "before_cursor_execute", record_statement)

    assert unread_report_ids == []
    [amendment_row] = CRUDAmendment(scratch_session).get_rows()
    assert (amendment_row.outcome, amendment_row.printed_text) == (
        AmendmentOutcome.AGREED,
        _CHANGE_LINE,
    )
    assert any(
        statement.startswith("INSERT INTO amendment ") for statement in statements
    )
    assert (
        get_grant_violations(
            statements,
            frozenset(table.name for table in SQLModel.metadata.sorted_tables),
            get_role_grants(get_write_role_blocks()[0]),
        )
        == []
    )


def test_the_refresh_pairs_a_motion_with_the_later_report_that_decides_it(
    scratch_session: Session,
) -> None:
    speaker_id = seed_speaker(scratch_session, "Louis Ng Kok Kwang")
    first_id = seed_report(
        scratch_session,
        _MOTION_SPRS_REPORT_ID,
        ReportType.MOTION,
        _FIRST_DATE,
        "Review of the Matter",
        [
            (MOTION_LINE, SpeechKind.SPEECH, speaker_id),
            ("Debate to be resumed tomorrow.", SpeechKind.PROCEDURAL, None),
        ],
    )
    populate_put_forward(scratch_session, [first_id])
    first_unread_report_ids = populate_amendments(scratch_session, [first_id])
    resumed_id = seed_report(
        scratch_session,
        _RESUMED_SPRS_REPORT_ID,
        ReportType.MOTION,
        _RESUMED_DATE,
        "Debate on Review of the Matter",
        [
            ("Debate resumed.", SpeechKind.PROCEDURAL, None),
            ("I support the motion.", SpeechKind.SPEECH, speaker_id),
            ("I thank all Members.", SpeechKind.SPEECH, speaker_id),
            ("They have replied at length.", SpeechKind.SPEECH, speaker_id),
            ("I urge the House to agree.", SpeechKind.SPEECH, speaker_id),
            ("Question put, and agreed to.", SpeechKind.PROCEDURAL, None),
        ],
    )

    populate_put_forward(scratch_session, [resumed_id])
    resumed_unread_report_ids = populate_amendments(scratch_session, [resumed_id])
    populate_amendments(scratch_session, [resumed_id])

    assert first_unread_report_ids == []
    assert resumed_unread_report_ids == []
    [motion_result_row] = CRUDMotionResult(scratch_session).get_rows()
    assert (
        motion_result_row.sprs_report_id,
        motion_result_row.result_sprs_report_id,
        motion_result_row.result,
        motion_result_row.result_ordinal,
    ) == (
        _MOTION_SPRS_REPORT_ID,
        _RESUMED_SPRS_REPORT_ID,
        MotionResultKind.AGREED,
        6,
    )


def test_the_refresh_reports_an_amendment_with_no_decision(
    scratch_session: Session,
) -> None:
    speaker_id = seed_speaker(scratch_session, "Louis Ng Kok Kwang")
    report_id = seed_report(
        scratch_session,
        _BILL_SPRS_REPORT_ID,
        ReportType.BILL,
        _FIRST_DATE,
        "A BILL",
        [
            ("Bill considered in Committee.", SpeechKind.PROCEDURAL, None),
            ("Sir, I beg to move the amendment.", SpeechKind.SPEECH, speaker_id),
            (_CHANGE_LINE, SpeechKind.PROCEDURAL, None),
        ],
    )

    assert populate_amendments(scratch_session, [report_id]) == [report_id]


def _seed_motion(session: Session, sprs_report_id: str, speaker_id: int) -> int:
    report_id = seed_report(
        session,
        sprs_report_id,
        ReportType.MOTION,
        _FIRST_DATE,
        "Review of the Matter",
        [
            (MOTION_LINE, SpeechKind.SPEECH, speaker_id),
            ("Debate to be resumed tomorrow.", SpeechKind.PROCEDURAL, None),
        ],
    )
    populate_put_forward(session, [report_id])
    return report_id


def _seed_resumed_debate(session: Session, title: str) -> int:
    return seed_report(
        session,
        _RESUMED_SPRS_REPORT_ID,
        ReportType.MOTION,
        _RESUMED_DATE,
        title,
        [
            ("Debate resumed.", SpeechKind.PROCEDURAL, None),
            *[("I support the motion.", SpeechKind.SPEECH, None)] * 4,
            ("Question put, and agreed to.", SpeechKind.PROCEDURAL, None),
        ],
    )


def test_a_rebuild_keeps_a_result_the_refresh_stored(scratch_session: Session) -> None:
    speaker_id = seed_speaker(scratch_session, "Louis Ng Kok Kwang")
    _seed_motion(scratch_session, _MOTION_SPRS_REPORT_ID, speaker_id)
    resumed_id = _seed_resumed_debate(scratch_session, "Review of the Matter")
    populate_amendments(scratch_session, [resumed_id])

    write_amendment_plan(scratch_session, get_amendment_plan(scratch_session))
    write_amendment_plan(scratch_session, get_amendment_plan(scratch_session))

    [motion_result_row] = CRUDMotionResult(scratch_session).get_rows()
    assert motion_result_row.result == MotionResultKind.AGREED


def test_a_hand_read_amendment_replaces_the_rules_reading_of_its_report(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_bill(scratch_session, _FIRST_DATE)
    monkeypatch.setattr(
        "populate.amendments.get_hand_read_amendments",
        lambda: (
            _build_hand_read_amendment(1).model_copy(
                update={"printed_text": "In page 3, line 4"}
            ),
        ),
    )

    write_amendment_plan(scratch_session, get_amendment_plan(scratch_session))

    [amendment_row] = CRUDAmendment(scratch_session).get_rows()
    assert amendment_row.printed_text == "In page 3, line 4"


def test_two_motions_decided_in_one_later_report_are_left_to_a_person(
    scratch_session: Session,
) -> None:
    speaker_id = seed_speaker(scratch_session, "Louis Ng Kok Kwang")
    _seed_motion(scratch_session, _MOTION_SPRS_REPORT_ID, speaker_id)
    _seed_motion(scratch_session, "motion-3#", speaker_id)
    resumed_id = _seed_resumed_debate(scratch_session, "Review of the Matter")

    assert populate_amendments(scratch_session, [resumed_id]) == [resumed_id]
    assert CRUDMotionResult(scratch_session).get_rows() == []


def test_a_debate_resumed_under_another_title_is_left_to_a_person(
    scratch_session: Session,
) -> None:
    speaker_id = seed_speaker(scratch_session, "Louis Ng Kok Kwang")
    _seed_motion(scratch_session, _MOTION_SPRS_REPORT_ID, speaker_id)
    resumed_id = _seed_resumed_debate(scratch_session, "Another Title")

    assert populate_amendments(scratch_session, [resumed_id]) == [resumed_id]
    assert CRUDMotionResult(scratch_session).get_rows() == []
