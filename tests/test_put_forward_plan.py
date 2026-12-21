from datetime import datetime

import pytest
from sqlalchemy import Connection, Engine, event
from sqlmodel import Session, SQLModel

from crud.put_forward import CRUDPutForward
from database.bill_stage_line import BillStageLine
from enums import (
    BillStage,
    PutForwardKind,
    PutForwardRole,
    PutForwardRule,
    ReportType,
    SpeechKind,
)
from exceptions import HansardWriteCheckError
from populate.put_forward import (
    get_put_forward_counts,
    get_put_forward_plan,
    get_report_put_forward_plan,
    populate_put_forward,
    write_put_forward_plan,
    write_report_put_forward_plan,
)
from schemas.hand_kept_put_forward import HandKeptPutForward
from tests.put_forward_seed import (
    MATTER_LINE,
    MOTION_LINE,
    seed_report,
    seed_speaker,
)
from tests.refresh_role_grants import (
    get_grant_violations,
    get_role_grants,
    get_write_role_blocks,
)

_PARLIAMENT_NUMBER = 14
_PLANNED_ROW_COUNT = 2
_MOTION_TITLE = "REVIEW OF THE MATTER"
_FIRST_SPRS_REPORT_ID = "motion-1#"
_LATER_SPRS_REPORT_ID = "motion-2#"
_MATTER_SPRS_REPORT_ID = "matter-adj-1#"


@pytest.fixture
def seeded(scratch_session: Session) -> dict[str, int]:
    speaker_id = seed_speaker(scratch_session, "Louis Ng Kok Kwang")
    first_id = seed_report(
        scratch_session,
        _FIRST_SPRS_REPORT_ID,
        ReportType.MOTION,
        datetime(2020, 3, 6),
        _MOTION_TITLE,
        [(MOTION_LINE, SpeechKind.SPEECH, speaker_id)],
    )
    later_id = seed_report(
        scratch_session,
        _LATER_SPRS_REPORT_ID,
        ReportType.MOTION,
        datetime(2020, 3, 7),
        _MOTION_TITLE,
        [
            ("Debate resumed.", SpeechKind.PROCEDURAL, None),
            (MOTION_LINE, SpeechKind.SPEECH, speaker_id),
        ],
    )
    matter_id = seed_report(
        scratch_session,
        _MATTER_SPRS_REPORT_ID,
        ReportType.ADJOURNMENT_MATTER,
        datetime(2020, 3, 6),
        "A MATTER",
        [
            (
                "Mr Speaker, Sir, I beg to move, That Parliament do now adjourn.",
                SpeechKind.SPEECH,
                None,
            ),
            (MATTER_LINE, SpeechKind.SPEECH, speaker_id),
        ],
    )
    return {
        "speaker": speaker_id,
        "first": first_id,
        "later": later_id,
        "matter": matter_id,
    }


def test_the_corpus_plan_credits_a_motion_once_and_a_matter(
    scratch_session: Session, seeded: dict[str, int]
) -> None:
    plan = get_put_forward_plan(scratch_session)

    assert sorted(
        (put_forward.sprs_report_id, put_forward.kind)
        for put_forward in plan.put_forwards
    ) == [
        (_MATTER_SPRS_REPORT_ID, PutForwardKind.ADJOURNMENT_MATTER),
        (_FIRST_SPRS_REPORT_ID, PutForwardKind.MOTION),
    ]
    assert all(
        put_forward.speaker_id == seeded["speaker"] for put_forward in plan.put_forwards
    )


def test_a_report_typed_motion_in_the_section_of_the_adjournment_motion_is_an_adjournment_matter(
    scratch_session: Session,
) -> None:
    speaker_id = seed_speaker(scratch_session, "Louis Ng Kok Kwang")
    seed_report(
        scratch_session,
        "#001_20200306_S0005_T0001.html-#",
        ReportType.MOTION,
        datetime(2020, 3, 6),
        "ADJOURNMENT MOTION",
        [("I second it.", SpeechKind.SPEECH, speaker_id)],
    )
    seed_report(
        scratch_session,
        "#002_20200306_S0005_T0004.html-#",
        ReportType.MOTION,
        datetime(2020, 3, 6),
        "HEALTH PRIORITIES",
        [(MATTER_LINE, SpeechKind.SPEECH, speaker_id)],
    )
    seed_report(
        scratch_session,
        "#003_20200306_S0006_T0001.html-#",
        ReportType.MOTION,
        datetime(2020, 3, 6),
        "AN ORAL QUESTION",
        [(MATTER_LINE, SpeechKind.SPEECH, speaker_id)],
    )

    plan = get_put_forward_plan(scratch_session)

    assert [
        (put_forward.sprs_report_id, put_forward.kind)
        for put_forward in plan.put_forwards
    ] == [("#002_20200306_S0005_T0004.html-#", PutForwardKind.ADJOURNMENT_MATTER)]


def test_a_report_typed_motion_after_the_adjournment_motion_in_its_sitting_is_an_adjournment_matter_even_with_a_move_verb(
    scratch_session: Session,
) -> None:
    speaker_id = seed_speaker(scratch_session, "Louis Ng Kok Kwang")
    seed_report(
        scratch_session,
        "00075682-WA.00074334-ZZ_1##",
        ReportType.MOTION,
        datetime(2010, 7, 19),
        "A REAL MOTION",
        [(MOTION_LINE, SpeechKind.SPEECH, speaker_id)],
    )
    seed_report(
        scratch_session,
        "00075682-WA.00074335-ZZ_1##",
        ReportType.MOTION,
        datetime(2010, 7, 19),
        "ADJOURNMENT MOTION",
        [("I second it.", SpeechKind.SPEECH, speaker_id)],
    )
    seed_report(
        scratch_session,
        "00075682-WA.00074336-ZZ_1##",
        ReportType.MOTION,
        datetime(2010, 7, 19),
        "LOOKING BEYOND GDP",
        [(MOTION_LINE, SpeechKind.SPEECH, speaker_id)],
    )

    plan = get_put_forward_plan(scratch_session)

    assert [
        (put_forward.sprs_report_id, put_forward.kind)
        for put_forward in plan.put_forwards
    ] == [
        ("00075682-WA.00074334-ZZ_1##", PutForwardKind.MOTION),
        ("00075682-WA.00074336-ZZ_1##", PutForwardKind.ADJOURNMENT_MATTER),
    ]


def test_a_motion_in_a_report_typed_bill_with_no_bill_credit_is_a_motion(
    scratch_session: Session,
) -> None:
    speaker_id = seed_speaker(scratch_session, "Louis Ng Kok Kwang")
    seed_report(
        scratch_session,
        "bill-1#",
        ReportType.BILL,
        datetime(2020, 3, 6),
        "GOVERNMENT SECURITIES",
        [(MOTION_LINE, SpeechKind.SPEECH, speaker_id)],
    )
    seed_report(
        scratch_session,
        "bill-2#",
        ReportType.BILL,
        datetime(2020, 3, 6),
        "A BILL",
        [
            (
                "Sir, I beg to move, That the Report of the Select Committee on the Bill be adopted.",
                SpeechKind.SPEECH,
                speaker_id,
            )
        ],
    )

    plan = get_put_forward_plan(scratch_session)

    assert [
        (put_forward.sprs_report_id, put_forward.kind)
        for put_forward in plan.put_forwards
    ] == [("bill-1#", PutForwardKind.MOTION)]


def test_writing_the_corpus_plan_stores_its_rows_and_replaces_them_on_a_rerun(
    scratch_session: Session, seeded: dict[str, int]
) -> None:
    plan = get_put_forward_plan(scratch_session)
    write_put_forward_plan(scratch_session, plan)
    scratch_session.commit()
    write_put_forward_plan(scratch_session, get_put_forward_plan(scratch_session))
    scratch_session.commit()

    assert len(CRUDPutForward(scratch_session).get_rows()) == _PLANNED_ROW_COUNT


def test_the_report_plan_writes_only_the_given_reports(
    scratch_session: Session, seeded: dict[str, int]
) -> None:
    plan = get_report_put_forward_plan(scratch_session, [seeded["matter"]])
    write_report_put_forward_plan(scratch_session, plan)

    assert [
        (put_forward_row.sprs_report_id, put_forward_row.rule)
        for put_forward_row in CRUDPutForward(scratch_session).get_rows()
    ] == [(_MATTER_SPRS_REPORT_ID, PutForwardRule.SPEECH_LINK)]


def test_the_refresh_adds_rows_once_and_adds_nothing_for_a_resumed_day_of_a_stored_motion(
    scratch_session: Session, seeded: dict[str, int]
) -> None:
    populate_put_forward(scratch_session, [seeded["first"], seeded["matter"]])
    populate_put_forward(scratch_session, [seeded["first"], seeded["matter"]])
    populate_put_forward(scratch_session, [seeded["later"]])

    assert sorted(
        put_forward_row.sprs_report_id
        for put_forward_row in CRUDPutForward(scratch_session).get_rows()
    ) == [_MATTER_SPRS_REPORT_ID, _FIRST_SPRS_REPORT_ID]


def test_a_report_with_no_credit_in_the_refresh_adds_nothing(
    scratch_session: Session, seeded: dict[str, int]
) -> None:
    other_id = seed_report(
        scratch_session,
        "tribute-1#",
        ReportType.TRIBUTE,
        datetime(2020, 3, 6),
        "TRIBUTE",
        [
            (
                "Mr Speaker, Sir, I beg to move, That this House notes.",
                SpeechKind.SPEECH,
                None,
            )
        ],
    )

    populate_put_forward(scratch_session, [other_id])

    assert CRUDPutForward(scratch_session).get_rows() == []


def test_the_counts_group_rows_by_kind_role_and_rule(
    scratch_session: Session, seeded: dict[str, int]
) -> None:
    counts = get_put_forward_counts(get_put_forward_plan(scratch_session).put_forwards)

    assert dict(counts.kind_role_rule_to_count) == {
        (PutForwardKind.MOTION, PutForwardRole.MOVER, PutForwardRule.SPEECH_LINK): 1,
        (
            PutForwardKind.ADJOURNMENT_MATTER,
            PutForwardRole.MOVER,
            PutForwardRule.SPEECH_LINK,
        ): 1,
    }


def test_a_hand_kept_extract_missing_from_the_stored_paragraph_stops_the_plan(
    scratch_session: Session,
    seeded: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    petition_id = seed_report(
        scratch_session,
        "petition-1#",
        ReportType.PETITION,
        datetime(2020, 3, 6),
        "PETITION",
        [
            (
                "I present a petition about something else.",
                SpeechKind.SPEECH,
                seeded["speaker"],
            )
        ],
    )
    hand_kept = HandKeptPutForward(
        sprs_report_id="petition-1#",
        kind=PutForwardKind.PETITION,
        role=PutForwardRole.MOVER,
        ordinal=1,
        extract="the exact words the petition prays for",
        reason="test",
    )
    monkeypatch.setattr(
        "populate.put_forward.get_hand_kept_put_forwards", lambda: [hand_kept]
    )

    with pytest.raises(HansardWriteCheckError):
        get_report_put_forward_plan(scratch_session, [petition_id])


def test_a_hand_kept_petition_is_credited_to_the_speaker_of_its_paragraph(
    scratch_session: Session,
    seeded: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    petition_id = seed_report(
        scratch_session,
        "petition-1#",
        ReportType.PETITION,
        datetime(2020, 3, 6),
        "PETITION",
        [
            (
                "The Petitioners pray that the site be kept as it is.",
                SpeechKind.SPEECH,
                seeded["speaker"],
            )
        ],
    )
    hand_kept = HandKeptPutForward(
        sprs_report_id="petition-1#",
        kind=PutForwardKind.PETITION,
        role=PutForwardRole.MOVER,
        ordinal=1,
        extract="the site be kept as it is",
        reason="test",
    )
    monkeypatch.setattr(
        "populate.put_forward.get_hand_kept_put_forwards", lambda: [hand_kept]
    )

    plan = get_report_put_forward_plan(scratch_session, [petition_id])

    assert [
        (
            put_forward.kind,
            put_forward.rule,
            put_forward.extract,
            put_forward.speaker_id,
        )
        for put_forward in plan.put_forwards
    ] == [
        (
            PutForwardKind.PETITION,
            PutForwardRule.HAND_KEPT,
            "the site be kept as it is",
            seeded["speaker"],
        )
    ]


def test_the_refresh_step_sends_only_statements_the_refresh_grants_cover(
    scratch_engine: Engine, scratch_session: Session, seeded: dict[str, int]
) -> None:
    statements: list[str] = []

    def record_statement(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        is_many: bool,
    ) -> None:
        statements.append(statement)

    event.listen(scratch_engine, "before_cursor_execute", record_statement)
    try:
        populate_put_forward(scratch_session, [seeded["first"], seeded["matter"]])
    finally:
        event.remove(scratch_engine, "before_cursor_execute", record_statement)

    assert any(
        statement.startswith("INSERT INTO put_forward ") for statement in statements
    )
    assert (
        get_grant_violations(
            statements,
            frozenset(table.name for table in SQLModel.metadata.sorted_tables),
            get_role_grants(get_write_role_blocks()[0]),
        )
        == []
    )


def test_a_hand_kept_link_gives_an_unlinked_credit_its_speaker(
    scratch_session: Session,
    seeded: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    printed_line = '"to amend the Penal Code", presented by the Minister for Health (Mr Louis Ngg); read the First time.'
    bill_id = seed_report(
        scratch_session,
        "bill-intro-1#",
        ReportType.BILL_INTRODUCTION,
        datetime(2020, 3, 6),
        "Penal Code (Amendment) Bill",
        [(printed_line, SpeechKind.PROCEDURAL, None)],
    )
    scratch_session.add(
        BillStageLine(
            stage=BillStage.FIRST_READING,
            printed_text=printed_line,
            ordinal=1,
            sprs_report_id="bill-intro-1#",
        )
    )
    scratch_session.commit()
    hand_kept = HandKeptPutForward(
        sprs_report_id="bill-intro-1#",
        kind=PutForwardKind.BILL,
        role=PutForwardRole.MOVER,
        ordinal=1,
        printed_name="the Minister for Health (Mr Louis Ngg)",
        speaker_name="Louis Ng Kok Kwang",
        reason="test",
    )
    monkeypatch.setattr(
        "populate.put_forward.get_hand_kept_put_forwards", lambda: [hand_kept]
    )

    plan = get_report_put_forward_plan(scratch_session, [bill_id])

    assert [
        (put_forward.rule, put_forward.speaker_id, put_forward.printed_name)
        for put_forward in plan.put_forwards
    ] == [
        (
            PutForwardRule.HAND_KEPT,
            seeded["speaker"],
            "the Minister for Health (Mr Louis Ngg)",
        )
    ]
