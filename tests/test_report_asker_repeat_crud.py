from datetime import datetime

from sqlmodel import Session

from crud.report_asker_repeat import CRUDReportAskerRepeat, ReportAskerRepeatRow
from database.report import Report
from database.report_asker import ReportAsker
from database.report_asker_repeat import ReportAskerRepeat
from enums import (
    RepeatKind,
    RepeatRule,
    ReportAskerSource,
    ReportType,
    ReportVersion,
)

_SITTING_DATE = datetime(2007, 10, 22)
_SEEDED_ROW_COUNT = 2


def _add_report(session: Session, report_id: str) -> int:
    report = Report(
        volumeNo=83,
        parlNo=11,
        sittingNo=None,
        sittingDate=_SITTING_DATE,
        sno=1,
        original_title=f"Original {report_id}",
        title=f"Title {report_id}",
        reportId=report_id,
        reportType=ReportType.ORAL_ANSWER,
        content="Text.",
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
    )
    session.add(report)
    session.commit()
    session.refresh(report)
    assert report.id is not None
    return report.id


def _add_report_asker(session: Session, report_id: int) -> int:
    report_asker = ReportAsker(
        ordinal=1,
        printed_name="Mr A",
        source=ReportAskerSource.ASKED_LINE,
        report_id=report_id,
    )
    session.add(report_asker)
    session.commit()
    session.refresh(report_asker)
    assert report_asker.id is not None
    return report_asker.id


def _seed_repeats(session: Session) -> tuple[int, int, int, int]:
    dropped_report_id = _add_report(session, "dropped-report")
    first_kept_report_id = _add_report(session, "first-kept-report")
    second_kept_report_id = _add_report(session, "second-kept-report")
    report_asker_id = _add_report_asker(session, dropped_report_id)
    CRUDReportAskerRepeat(session).add_many(
        [
            ReportAskerRepeat(
                rule=RepeatRule.SAME_TEXT,
                kind=RepeatKind.DEFERRED,
                report_asker_id=report_asker_id,
                kept_report_id=first_kept_report_id,
            ),
            ReportAskerRepeat(
                rule=RepeatRule.CITATION,
                kind=RepeatKind.CONTINUED,
                report_asker_id=report_asker_id,
                kept_report_id=second_kept_report_id,
            ),
        ]
    )
    session.commit()
    return (
        report_asker_id,
        dropped_report_id,
        first_kept_report_id,
        second_kept_report_id,
    )


def test_rows_read_back_every_column_in_id_order(scratch_session: Session) -> None:
    report_asker_id, _, first_kept_report_id, second_kept_report_id = _seed_repeats(
        scratch_session
    )

    repeat_rows = CRUDReportAskerRepeat(scratch_session).get_rows()

    assert [
        (
            repeat_row.report_asker_id,
            repeat_row.kept_report_id,
            repeat_row.rule,
            repeat_row.kind,
        )
        for repeat_row in repeat_rows
    ] == [
        (
            report_asker_id,
            first_kept_report_id,
            RepeatRule.SAME_TEXT,
            RepeatKind.DEFERRED,
        ),
        (
            report_asker_id,
            second_kept_report_id,
            RepeatRule.CITATION,
            RepeatKind.CONTINUED,
        ),
    ]
    assert all(
        isinstance(repeat_row, ReportAskerRepeatRow) for repeat_row in repeat_rows
    )


def test_rows_filter_by_report_asker_id_and_by_kept_report_id(
    scratch_session: Session,
) -> None:
    report_asker_id, _, first_kept_report_id, second_kept_report_id = _seed_repeats(
        scratch_session
    )

    rows_by_report_asker_id = CRUDReportAskerRepeat(
        scratch_session
    ).get_rows_by_report_asker_ids([report_asker_id])
    rows_by_kept_report_id = CRUDReportAskerRepeat(
        scratch_session
    ).get_rows_by_kept_report_ids([second_kept_report_id])
    rows_by_other_kept_report_id = CRUDReportAskerRepeat(
        scratch_session
    ).get_rows_by_kept_report_ids([first_kept_report_id])

    assert len(rows_by_report_asker_id) == _SEEDED_ROW_COUNT
    assert [repeat_row.kept_report_id for repeat_row in rows_by_kept_report_id] == [
        second_kept_report_id
    ]
    assert [
        repeat_row.kept_report_id for repeat_row in rows_by_other_kept_report_id
    ] == [first_kept_report_id]


def test_deletes_count_the_rows_they_remove(scratch_session: Session) -> None:
    report_asker_id, _, first_kept_report_id, _ = _seed_repeats(scratch_session)

    deleted_by_kept_report_id = CRUDReportAskerRepeat(
        scratch_session
    ).delete_by_kept_report_ids([first_kept_report_id])
    deleted_by_report_asker_id = CRUDReportAskerRepeat(
        scratch_session
    ).delete_by_report_asker_ids([report_asker_id])
    deleted_all = CRUDReportAskerRepeat(scratch_session).delete_all()

    assert deleted_by_kept_report_id == 1
    assert deleted_by_report_asker_id == 1
    assert deleted_all == 0
    assert CRUDReportAskerRepeat(scratch_session).get_rows() == []
