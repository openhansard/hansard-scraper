import json
from datetime import datetime
from pathlib import Path

import pytest
from sqlmodel import Session, select

import populate.report_asker_repeats as report_asker_repeats_module
from database.person import Person
from database.report import Report
from database.report_asker import ReportAsker
from database.report_question_state import ReportQuestionState
from database.speaker import Speaker
from database.speech import Speech
from enums import (
    QuestionState,
    RepeatKind,
    RepeatRule,
    ReportAskerSource,
    ReportType,
    ReportVersion,
    SpeechKind,
)
from populate.report_asker_repeats import get_report_asker_repeat_plan

_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "question_repeats" / "reports.json"
_PARLIAMENT_NUMBER = 14
_NOT_ASKED_ALOUD_TEXT = "NOT_ASKED_ALOUD"

# NOTE: each key is (the report whose credit does not count, the report that keeps the count)
_EXPECTED_MARKS = {
    (35338, 35325): (RepeatRule.SAME_TEXT, RepeatKind.DEFERRED),
    (35382, 35325): (RepeatRule.SAME_TEXT, RepeatKind.DEFERRED),
    (35382, 35346): (RepeatRule.SAME_TEXT, RepeatKind.DEFERRED),
    (35382, 35350): (RepeatRule.SAME_TEXT, RepeatKind.DEFERRED),
    (46417, 46357): (RepeatRule.SAME_TEXT, RepeatKind.WRITTEN_COPY),
    (40301, 40245): (RepeatRule.CITATION, RepeatKind.DEFERRED),
    (41815, 41781): (RepeatRule.CITATION, RepeatKind.DEFERRED),
    (537, 47313): (RepeatRule.SAME_TEXT, RepeatKind.WRITTEN_COPY),
    (27108, 27118): (RepeatRule.SAME_TEXT, RepeatKind.WRITTEN_COPY),
    (41305, 41345): (RepeatRule.CITATION, RepeatKind.FURTHER_INFORMATION),
    (38568, 38569): (RepeatRule.SAME_TEXT, RepeatKind.WRITTEN_COPY),
}
_NOT_REPEAT_REPORTS = (
    15855,
    15856,
    21157,
    21164,
    23237,
    23247,
    9450,
    45629,
    2703,
    2377,
    38299,
    38307,
)
_THREE_KEPT_REPORT = 35382
_THREE_KEPT_REPORT_COUNT = 3


def _load_fixture() -> dict:
    return json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))


def _seed_fixture(session: Session) -> dict[int, int]:
    fixture = _load_fixture()
    speaker_to_person = {
        int(speaker_id): person_id
        for speaker_id, person_id in fixture["speaker_to_person"].items()
    }
    for person_id in sorted(set(speaker_to_person.values())):
        session.add(Person(id=person_id, canonical_name=f"Person {person_id}"))
    session.flush()
    for speaker_id, person_id in speaker_to_person.items():
        session.add(
            Speaker(
                id=speaker_id,
                name=f"Speaker {speaker_id}",
                party="PAP",
                is_legislative_assembly=False,
                parliament_number=_PARLIAMENT_NUMBER,
                person_id=person_id,
            )
        )
    session.flush()
    local_id_to_report_row_id: dict[int, int] = {}
    for report_fixture in fixture["reports"]:
        report = Report(
            volumeNo=_PARLIAMENT_NUMBER,
            parlNo=_PARLIAMENT_NUMBER,
            sittingNo=None,
            sittingDate=datetime.fromisoformat(report_fixture["sitting_date"]),
            sno=1,
            original_title=report_fixture["title"],
            title=report_fixture["title"],
            reportId=report_fixture["sprs_report_id"],
            reportType=ReportType(report_fixture["report_type"]),
            content=None,
            htmlFileName=None,
            reportVersion=ReportVersion.SPRS3,
        )
        session.add(report)
        session.flush()
        assert report.id is not None
        local_id_to_report_row_id[report_fixture["local_id"]] = report.id
        session.add_all(
            Speech(
                ordinal=row["ordinal"],
                speaker=row["speaker"],
                transcript=row["transcript"],
                kind=SpeechKind(row["kind"]) if row["kind"] else None,
                speaker_id=row["speaker_id"],
                sitting_date=report.sitting_date,
                report_type=report.report_type,
                report_id=report.id,
            )
            for row in report_fixture["rows"]
        )
        for credit in report_fixture["credits"]:
            session.add(
                ReportAsker(
                    ordinal=credit["ordinal"],
                    printed_name=credit["printed_name"],
                    source=ReportAskerSource(credit["source"]),
                    report_id=report.id,
                    speaker_id=credit["speaker_id"],
                )
            )
        if any(
            _NOT_ASKED_ALOUD_TEXT in credit["states"]
            for credit in report_fixture["credits"]
        ):
            session.add(
                ReportQuestionState(
                    state=QuestionState.NOT_ASKED_ALOUD,
                    printed_text="",
                    report_id=report.id,
                )
            )
    session.commit()
    return local_id_to_report_row_id


@pytest.fixture(autouse=True)
def _use_no_hand_kept_repeats(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        report_asker_repeats_module, "get_hand_kept_question_repeats", lambda: []
    )


def _get_planned_marks(session: Session) -> dict[tuple[int, int], tuple]:
    local_id_to_report_row_id = _seed_fixture(session)
    report_row_id_to_local_id = {
        report_row_id: local_id
        for local_id, report_row_id in local_id_to_report_row_id.items()
    }
    credit_id_to_report_row_id = {
        credit.id: credit.report_id
        for credit in session.exec(select(ReportAsker)).all()
    }
    return {
        (
            report_row_id_to_local_id[
                credit_id_to_report_row_id[report_asker_repeat.report_asker_id]
            ],
            report_row_id_to_local_id[report_asker_repeat.kept_report_id],
        ): (report_asker_repeat.rule, report_asker_repeat.kind)
        for report_asker_repeat in get_report_asker_repeat_plan(
            session
        ).report_asker_repeats
    }


def test_real_reports_give_the_marks_the_rule_was_checked_against(
    scratch_session: Session,
) -> None:
    assert _get_planned_marks(scratch_session) == _EXPECTED_MARKS


def test_questions_that_are_not_repeats_are_not_joined(
    scratch_session: Session,
) -> None:
    marked_reports = {
        report for pair in _get_planned_marks(scratch_session) for report in pair
    }

    assert not marked_reports & set(_NOT_REPEAT_REPORTS)


def test_the_credit_in_report_35382_gets_a_row_for_each_of_its_three_kept_reports(
    scratch_session: Session,
) -> None:
    planned_marks = _get_planned_marks(scratch_session)

    assert (
        len([pair for pair in planned_marks if pair[0] == _THREE_KEPT_REPORT])
        == _THREE_KEPT_REPORT_COUNT
    )
