from datetime import datetime
from types import SimpleNamespace
from typing import Optional

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

import scripts.apply_report_title_corrections as apply_report_title_corrections_script
from crud.report import CRUDReport
from database.hansard_website_response import HansardWebsiteResponse
from database.report import Report
from enums import ReportType, ReportVersion
from exceptions import HansardWriteCheckError, HansardWriteTargetError
from schemas.report_title_correction import ReportTitleCorrection
from utils.data_files import get_report_title_corrections

_OLD_TITLE = "Committee of Supply - Head L (Ministry of Environment)"
_NEW_TITLE = "Committee of Supply – Head L (Ministry of the Environment)"
_OTHER_TITLE = "Preschools"
_PROTECTED_DATABASE_URL = "postgresql://user:password@localhost:5432/hansard"
_BEFORE = [
    (_OLD_TITLE, "Committee of Supply - Head L", "(Ministry of Environment)"),
    (_OTHER_TITLE, _OTHER_TITLE, None),
]
_AFTER = [
    (_NEW_TITLE, "Committee of Supply – Head L", "(Ministry of the Environment)"),
    (_OTHER_TITLE, _OTHER_TITLE, None),
]


def _build_report(
    report_id: str, original_title: str, title: str, subtitle: Optional[str]
) -> Report:
    return Report(
        volumeNo=94,
        parlNo=13,
        sittingNo=None,
        sittingDate=datetime(2018, 3, 7),
        sno=1,
        original_title=original_title,
        title=title,
        subtitle=subtitle,
        reportId=report_id,
        reportType=ReportType.BUDGET,
        content=None,
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS3,
    )


def _build_raw_report(report_id: str, title: str) -> HansardWebsiteResponse:
    return HansardWebsiteResponse(
        volumeNo="94",
        parlNo="13",
        sittingNo=None,
        sittingDate="7-3-2018",
        sno="1",
        title=title,
        subtitle=None,
        reportId=report_id,
        reportType=ReportType.BUDGET,
        htmlFileName=None,
        content=None,
        reportVersion=ReportVersion.SPRS3,
    )


@pytest.fixture(autouse=True)
def _seeded_reports(
    scratch_engine: Engine, scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(apply_report_title_corrections_script, "engine", scratch_engine)
    _list_corrections(monkeypatch, [("budget-1#", _OLD_TITLE, _NEW_TITLE)])
    scratch_session.add_all(
        [
            _build_report("budget-1#", *_BEFORE[0]),
            _build_report("budget-2#", *_BEFORE[1]),
            _build_raw_report("budget-1#", _OLD_TITLE),
        ]
    )
    scratch_session.commit()


def _list_corrections(
    monkeypatch: pytest.MonkeyPatch, corrections: list[tuple[str, str, str]]
) -> None:
    monkeypatch.setattr(
        apply_report_title_corrections_script,
        "get_report_title_corrections",
        lambda: [
            ReportTitleCorrection(
                report_id=report_id,
                stored_title=stored_title,
                parliament_title=parliament_title,
            )
            for report_id, stored_title, parliament_title in corrections
        ],
    )


def _get_stored_titles(
    scratch_session: Session,
) -> list[tuple[str, str, Optional[str]]]:
    scratch_session.expire_all()
    return [
        (report.original_title, report.title, report.subtitle)
        for report in scratch_session.exec(select(Report).order_by(Report.report_id))
    ]


def _apply(is_commit: bool) -> None:
    apply_report_title_corrections_script.apply_report_title_corrections(is_commit)


def test_dry_run_changes_no_row(scratch_session: Session) -> None:
    _apply(is_commit=False)

    assert _get_stored_titles(scratch_session) == _BEFORE


def test_commit_sets_the_three_columns_and_keeps_the_raw_title(
    scratch_session: Session,
) -> None:
    _apply(is_commit=True)

    assert _get_stored_titles(scratch_session) == _AFTER
    assert [
        raw_report.title
        for raw_report in scratch_session.exec(select(HansardWebsiteResponse))
    ] == [_OLD_TITLE]


def test_no_other_writer_can_change_a_title_during_the_write(
    scratch_engine: Engine, scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    update = CRUDReport.update

    def _update_beside_another_writer(crud_report: CRUDReport, report: Report) -> None:
        with scratch_engine.connect() as connection, pytest.raises(OperationalError):
            connection.execute(
                select(Report.id)
                .where(Report.report_id == report.report_id)
                .with_for_update(nowait=True)
            )
        update(crud_report, report)

    monkeypatch.setattr(CRUDReport, "update", _update_beside_another_writer)
    _apply(is_commit=True)

    assert _get_stored_titles(scratch_session) == _AFTER


def test_second_commit_changes_nothing(scratch_session: Session) -> None:
    _apply(is_commit=True)
    _apply(is_commit=True)

    assert _get_stored_titles(scratch_session) == _AFTER


def test_swapped_titles_undo_the_write(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _apply(is_commit=True)
    _list_corrections(monkeypatch, [("budget-1#", _NEW_TITLE, _OLD_TITLE)])
    _apply(is_commit=True)

    assert _get_stored_titles(scratch_session) == _BEFORE


@pytest.mark.parametrize(
    ("report_id", "stored_title"),
    [("budget-2#", "Pre-schools"), ("budget-3#", _OLD_TITLE)],
    ids=["neither title", "not stored"],
)
def test_one_refused_report_stops_the_whole_write(
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    report_id: str,
    stored_title: str,
) -> None:
    _list_corrections(
        monkeypatch,
        [
            ("budget-1#", _OLD_TITLE, _NEW_TITLE),
            (report_id, stored_title, "Pre-schools and Kindergartens"),
        ],
    )

    with pytest.raises(HansardWriteCheckError, match=report_id):
        _apply(is_commit=True)

    assert _get_stored_titles(scratch_session) == _BEFORE


def test_a_stale_title_beside_the_old_original_title_is_refused(
    scratch_session: Session,
) -> None:
    report = scratch_session.exec(
        select(Report).where(Report.report_id == "budget-1#")
    ).one()
    report.title = "Head L"
    scratch_session.commit()

    with pytest.raises(HansardWriteCheckError, match="budget-1#"):
        _apply(is_commit=True)


def test_commit_refuses_the_protected_local_port(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        apply_report_title_corrections_script,
        "settings",
        SimpleNamespace(database_url=_PROTECTED_DATABASE_URL),
    )

    with pytest.raises(HansardWriteTargetError, match="5432"):
        _apply(is_commit=True)

    assert _get_stored_titles(scratch_session) == _BEFORE


def test_the_tracked_file_lists_each_report_once_with_two_titles() -> None:
    corrections = get_report_title_corrections()

    assert len({correction.report_id for correction in corrections}) == len(corrections)
    assert all(
        correction.stored_title != correction.parliament_title
        for correction in corrections
    )
