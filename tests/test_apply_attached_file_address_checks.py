import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

import scripts.apply_attached_file_address_checks as apply_address_checks_script
from database.attached_file import AttachedFile
from database.attached_file_address_check import AttachedFileAddressCheck
from database.attached_file_pointer import AttachedFilePointer
from database.report import Report
from database.sitting import Sitting
from enums import (
    AttachedFileAddressFinding,
    AttachedFileKind,
    AttachedFilePointerShape,
    ReportType,
    ReportVersion,
)
from exceptions import HansardWriteCheckError
from schemas.attached_file_address_check_plan import AttachedFileAddressCheckPlan
from scripts.apply_attached_file_address_checks import (
    apply_attached_file_address_checks,
)

_SPRS_DOWNLOAD_ADDRESS = "https://sprs.parl.gov.sg/search/search/download?value="
_ANSWERED_VALUE = "20210202/annex-Annex 1.pdf"
_EMPTY_BODY_VALUE = "PDFs/1985/19850306/19850306-HA-0450345.htm"
_FORBIDDEN_VALUE = "20250303/vernacular-(Malay) Reply - Part 1.pdf"
_UNSTORED_VALUE = "20250303/vernacular-(Malay) Reply - Part 2.pdf"
_SPRS_REPORT_ID = "pointer-report#"
_FILE_PATH_PREFIX = "d:/apps/reports/solr_files/"
_RESULTS_FILE_NAME = "results.jsonl"
_PLAN_FILE_NAME = "plan.json"
_STORED_CHECK_COUNT = 3
_PLACEHOLDER_VALUE = "20170801/vernacular-null"
_SAMPLE_CHECKED_AT = datetime(
    2026, 11, 9, 16, 15, 15, tzinfo=timezone(timedelta(hours=8))
)
_SAMPLE_FILE_NAME = "addresses.json"
_SAMPLE_CHECK_COUNT = 2


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


def _get_result_line(
    value: str,
    group: str,
    asked_at: str,
    finding: str,
    status_code: int,
    content_type: str,
    is_body_empty: bool,
) -> str:
    return json.dumps(
        {
            "value": value,
            "group": group,
            "tables": ["attached_file_pointer"],
            "asked_at": asked_at,
            "finding": finding,
            "answer": {
                "url": f"{_SPRS_DOWNLOAD_ADDRESS}{value}",
                "status_code": status_code,
                "content_type": content_type,
                "content_disposition": None,
                "is_body_empty": is_body_empty,
            },
            "known_bad_url": f"{_SPRS_DOWNLOAD_ADDRESS}known-bad-0000.pdf",
        }
    )


def _write_results(directory: Path, extra_lines: tuple[str, ...] = ()) -> Path:
    results_path = directory / _RESULTS_FILE_NAME
    results_path.write_text(
        "\n".join(
            (
                _get_result_line(
                    _ANSWERED_VALUE,
                    "DATED_ANNEX",
                    "2026-11-13T06:25:44+08:00",
                    "ANSWERED",
                    200,
                    "application/pdf",
                    is_body_empty=False,
                ),
                _get_result_line(
                    _EMPTY_BODY_VALUE,
                    "PDFS_HTM",
                    "2026-11-29T18:02:10+08:00",
                    "FAILED",
                    200,
                    "text/html",
                    is_body_empty=True,
                ),
                _get_result_line(
                    _FORBIDDEN_VALUE,
                    "DATED_VERNACULAR",
                    "2026-11-29T19:50:19+08:00",
                    "FAILED",
                    403,
                    "text/html",
                    is_body_empty=False,
                ),
                *extra_lines,
            )
        )
        + "\n"
    )
    return results_path


def _get_sample_result(
    value: str, group: str, finding: str, status_code: int, is_body_empty: bool
) -> dict:
    return {
        "value": value,
        "group": group,
        "finding": finding,
        "answer": {
            "url": f"{_SPRS_DOWNLOAD_ADDRESS}{value}",
            "status_code": status_code,
            "content_type": "application/pdf",
            "content_disposition": None,
            "is_body_empty": is_body_empty,
        },
        "known_bad_answer": {
            "url": f"{_SPRS_DOWNLOAD_ADDRESS}known-bad-0000.pdf",
            "status_code": 404,
            "content_type": "application/octet-stream",
            "content_disposition": None,
            "is_body_empty": True,
        },
    }


def _write_sample(directory: Path) -> Path:
    sample_path = directory / _SAMPLE_FILE_NAME
    sample_path.write_text(
        json.dumps(
            [
                _get_sample_result(
                    _ANSWERED_VALUE, "DATED_ANNEX", "ANSWERED", 200, is_body_empty=False
                ),
                _get_sample_result(
                    _EMPTY_BODY_VALUE, "PDFS_HTM", "FAILED", 200, is_body_empty=True
                ),
                _get_sample_result(
                    _PLACEHOLDER_VALUE,
                    "PLACEHOLDER",
                    "FAILED",
                    403,
                    is_body_empty=False,
                ),
            ],
            indent=2,
        )
    )
    return sample_path


def _seed(session: Session) -> None:
    sitting = Sitting(parlement_no=14, sitting_date="2-2-2021")
    report = Report(
        volumeNo=95,
        parlNo=14,
        sittingNo=None,
        sittingDate=datetime(2025, 3, 3),
        sno=1,
        original_title="Sample",
        title="Sample",
        reportId=_SPRS_REPORT_ID,
        reportType=ReportType.MOTION,
        content="Sample",
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS3,
    )
    session.add_all([sitting, report])
    session.flush()
    assert sitting.id is not None
    session.add_all(
        [
            AttachedFile(
                kind=AttachedFileKind.ANNEX,
                sprs_file_id=4101,
                printed_title="Annex 1",
                printed_file_path=f"{_FILE_PATH_PREFIX}{_ANSWERED_VALUE}",
                file_name="annex-Annex 1.pdf",
                download_value=_ANSWERED_VALUE,
                sitting_id=sitting.id,
            ),
            AttachedFilePointer(
                ordinal=1,
                printed_text="Annex",
                href=f"/search/search/download?value={_EMPTY_BODY_VALUE}",
                shape=AttachedFilePointerShape.PDFS,
                download_value=_EMPTY_BODY_VALUE,
                sprs_report_id=_SPRS_REPORT_ID,
            ),
            AttachedFilePointer(
                ordinal=2,
                printed_text="Vernacular Speech",
                href=f"/search/search/download?value={_FORBIDDEN_VALUE}",
                shape=AttachedFilePointerShape.DATED,
                download_value=_FORBIDDEN_VALUE,
                sprs_report_id=_SPRS_REPORT_ID,
            ),
        ]
    )
    session.commit()


def _get_stored_checks(session: Session) -> list[tuple]:
    session.expire_all()
    return [
        (
            address_check.download_value,
            address_check.status_code,
            address_check.is_body_empty,
            address_check.finding,
        )
        for address_check in session.exec(
            select(AttachedFileAddressCheck).order_by(
                col(AttachedFileAddressCheck.download_value)
            )
        ).all()
    ]


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_address_checks_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_address_checks_script, "logger", recorder)
    return recorder


def test_dry_run_plans_every_line_and_writes_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session)
    plan_path = tmp_path / _PLAN_FILE_NAME

    apply_attached_file_address_checks(
        _write_results(tmp_path), None, plan_path, is_commit=False
    )

    plan = AttachedFileAddressCheckPlan.model_validate_json(plan_path.read_text())
    assert [
        (
            planned_address_check.download_value,
            planned_address_check.status_code,
            planned_address_check.is_body_empty,
            planned_address_check.finding,
        )
        for planned_address_check in plan.address_checks
    ] == [
        (_ANSWERED_VALUE, 200, False, AttachedFileAddressFinding.ANSWERED),
        (_EMPTY_BODY_VALUE, 200, True, AttachedFileAddressFinding.FAILED),
        (_FORBIDDEN_VALUE, 403, False, AttachedFileAddressFinding.FAILED),
    ]
    assert plan.left_out_values == []
    assert "Checks by finding: ANSWERED 1, FAILED 2" in log_recorder.messages
    assert (
        "Checks by group and finding: DATED_ANNEX ANSWERED 1, DATED_VERNACULAR FAILED 1, PDFS_HTM FAILED 1"
        in log_recorder.messages
    )
    assert (
        f"FAILED: {_EMPTY_BODY_VALUE} (PDFS_HTM, status 200, empty body)"
        in log_recorder.messages
    )
    assert (
        f"FAILED: {_FORBIDDEN_VALUE} (DATED_VERNACULAR, status 403, body)"
        in log_recorder.messages
    )
    assert "Against stored: 3 to add" in log_recorder.messages
    assert log_recorder.messages[-1] == "Dry run: nothing written"
    assert _get_stored_checks(scratch_session) == []


def test_plan_leaves_out_an_address_no_stored_row_holds(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session)
    plan_path = tmp_path / _PLAN_FILE_NAME
    unstored_line = _get_result_line(
        _UNSTORED_VALUE,
        "DATED_VERNACULAR",
        "2026-11-29T19:50:21+08:00",
        "ANSWERED",
        200,
        "application/pdf",
        is_body_empty=False,
    )

    apply_attached_file_address_checks(
        _write_results(tmp_path, (unstored_line,)), None, plan_path, is_commit=False
    )

    plan = AttachedFileAddressCheckPlan.model_validate_json(plan_path.read_text())
    assert len(plan.address_checks) == _STORED_CHECK_COUNT
    assert plan.left_out_values == [_UNSTORED_VALUE]
    assert (
        f"Left out, held by no stored file or pointer: 1: {_UNSTORED_VALUE}"
        in log_recorder.messages
    )


def test_plan_refuses_a_check_time_without_a_time_zone(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session)
    plan_path = tmp_path / _PLAN_FILE_NAME
    naive_line = _get_result_line(
        _UNSTORED_VALUE,
        "DATED_VERNACULAR",
        "2026-11-29T19:50:21",
        "ANSWERED",
        200,
        "application/pdf",
        is_body_empty=False,
    )

    with pytest.raises(ValidationError, match="timezone"):
        apply_attached_file_address_checks(
            _write_results(tmp_path, (naive_line,)), None, plan_path, is_commit=False
        )

    assert not plan_path.exists()


def test_commit_writes_the_plan_and_a_second_commit_adds_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session)
    results_path = _write_results(tmp_path)
    plan_path = tmp_path / _PLAN_FILE_NAME
    apply_attached_file_address_checks(results_path, None, plan_path, is_commit=False)

    apply_attached_file_address_checks(results_path, None, plan_path, is_commit=True)

    assert "Committed: 3 address checks added" in log_recorder.messages
    assert "Addresses whose latest check failed: 2" in log_recorder.messages
    stored_checks = _get_stored_checks(scratch_session)
    assert len(stored_checks) == _STORED_CHECK_COUNT
    log_recorder.messages.clear()

    apply_attached_file_address_checks(results_path, None, plan_path, is_commit=True)

    assert "Against stored: 0 to add" in log_recorder.messages
    assert "Committed: 0 address checks added" in log_recorder.messages
    assert _get_stored_checks(scratch_session) == stored_checks


def test_commit_refuses_a_plan_that_differs_from_the_reviewed_plan(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session)
    plan_path = tmp_path / _PLAN_FILE_NAME
    apply_attached_file_address_checks(
        _write_results(tmp_path), None, plan_path, is_commit=False
    )
    unstored_line = _get_result_line(
        _UNSTORED_VALUE,
        "DATED_VERNACULAR",
        "2026-11-29T19:50:21+08:00",
        "ANSWERED",
        200,
        "application/pdf",
        is_body_empty=False,
    )
    scratch_session.add(
        AttachedFilePointer(
            ordinal=3,
            printed_text="Part 2",
            href=f"/search/search/download?value={_UNSTORED_VALUE}",
            shape=AttachedFilePointerShape.DATED,
            download_value=_UNSTORED_VALUE,
            sprs_report_id=_SPRS_REPORT_ID,
        )
    )
    scratch_session.commit()

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        apply_attached_file_address_checks(
            _write_results(tmp_path, (unstored_line,)), None, plan_path, is_commit=True
        )

    assert _get_stored_checks(scratch_session) == []


def test_commit_reads_an_array_with_one_check_time_and_a_rerun_adds_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session)
    sample_path = _write_sample(tmp_path)
    plan_path = tmp_path / _PLAN_FILE_NAME
    apply_attached_file_address_checks(
        sample_path, _SAMPLE_CHECKED_AT, plan_path, is_commit=False
    )

    apply_attached_file_address_checks(
        sample_path, _SAMPLE_CHECKED_AT, plan_path, is_commit=True
    )

    assert (
        f"Left out, held by no stored file or pointer: 1: {_PLACEHOLDER_VALUE}"
        in log_recorder.messages
    )
    assert "Committed: 2 address checks added" in log_recorder.messages
    scratch_session.expire_all()
    stored_checks = scratch_session.exec(
        select(AttachedFileAddressCheck).order_by(
            col(AttachedFileAddressCheck.download_value)
        )
    ).all()
    assert [
        (
            stored_check.download_value,
            stored_check.checked_at,
            stored_check.finding,
        )
        for stored_check in stored_checks
    ] == [
        (_ANSWERED_VALUE, _SAMPLE_CHECKED_AT, AttachedFileAddressFinding.ANSWERED),
        (_EMPTY_BODY_VALUE, _SAMPLE_CHECKED_AT, AttachedFileAddressFinding.FAILED),
    ]
    log_recorder.messages.clear()

    apply_attached_file_address_checks(
        sample_path, _SAMPLE_CHECKED_AT, plan_path, is_commit=True
    )

    assert "Committed: 0 address checks added" in log_recorder.messages
    assert len(_get_stored_checks(scratch_session)) == _SAMPLE_CHECK_COUNT
