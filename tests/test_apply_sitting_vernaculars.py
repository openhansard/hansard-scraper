import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

import scripts.apply_sitting_vernaculars as apply_sitting_vernaculars_script
from database.attached_file import AttachedFile
from database.attached_file_pointer import AttachedFilePointer
from database.hansard_sitting_date_response import HansardSittingDateResponse
from database.report import Report
from database.sitting import Sitting
from enums import AttachedFilePointerShape, ReportType, ReportVersion
from exceptions import HansardWriteCheckError, HansardWriteTargetError
from schemas.sitting_vernacular_plan import SittingVernacularPlan
from scripts.apply_sitting_vernaculars import apply_sitting_vernaculars
from settings import settings

_SITTING_DATE = "6-11-2025"
_DAY_DOCUMENT_NAME = "06-11-2025.json"
_EMPTY_LIST = "[]"
_FILE_PATH_PREFIX = "d:/apps/reports/solr_files/"
_FIRST_VALUE = "20251106/vernacular-First.pdf"
_SECOND_VALUE = "20251106/vernacular-Second.pdf"
_REPORT_ID = "bill-1#"
_PROTECTED_DATABASE_URL = "postgresql://u:p@localhost:5432/x"
_DRY_RUN_LOG_LINES = [
    f"{_SITTING_DATE}: 0 vernacular entries stored, 2 in {_DAY_DOCUMENT_NAME} (SHA-256 {{sha256}}); 2 files to add; 1 of 1 untied pointers to their addresses would take a file",
    f"{_SITTING_DATE}: lists that differ from the day document read, left as stored: sections",
    "Plan: 2 files to add for 1 sittings",
    "Dry run: nothing written",
]


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


class _VacuumRecorder:
    def __init__(self):
        self.table_names: list[list[str]] = []

    def __call__(self, session: Session, table_names: list[str]) -> None:
        self.table_names.append(table_names)


def _get_vernacular_entry(vernacular_id: int, value: str) -> dict:
    return {
        "vernacularID": vernacular_id,
        "sittingDate": None,
        "vernacularTitle": f"Vernacular Speech {vernacular_id}",
        "filePath": f"{_FILE_PATH_PREFIX}{value}",
        "fileName": value.split("/")[1],
    }


def _write_day_document(files_directory: Path) -> str:
    content = json.dumps(
        {
            "metadata": {"sittingDate": "06-11-2025"},
            "takesSectionVOList": [{"title": "A late section"}],
            "annexureList": [],
            "vernacularList": [
                _get_vernacular_entry(6751, _FIRST_VALUE),
                _get_vernacular_entry(6752, _SECOND_VALUE),
            ],
            "a2bList": [],
        }
    ).encode()
    files_directory.mkdir(exist_ok=True)
    (files_directory / _DAY_DOCUMENT_NAME).write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def _seed(session: Session, raw_vernaculars: str) -> None:
    session.add(
        Sitting(
            sitting_date=_SITTING_DATE,
            parlement_no=15,
            sections=_EMPTY_LIST,
            annexures=_EMPTY_LIST,
            vernaculars=_EMPTY_LIST,
            a2b=_EMPTY_LIST,
        )
    )
    session.add(
        HansardSittingDateResponse(
            sitting_date=_SITTING_DATE,
            sections=_EMPTY_LIST,
            annexures=_EMPTY_LIST,
            vernaculars=raw_vernaculars,
            a2b=_EMPTY_LIST,
        )
    )
    session.add(
        Report(
            volumeNo=96,
            parlNo=15,
            sittingNo=11,
            sittingDate=datetime(2025, 11, 6),
            sno=1,
            original_title="Sample",
            title="Sample",
            reportId=_REPORT_ID,
            reportType=ReportType.BILL,
            content="",
            htmlFileName=None,
            reportVersion=ReportVersion.SPRS3,
        )
    )
    session.flush()
    session.add(
        AttachedFilePointer(
            sprs_report_id=_REPORT_ID,
            ordinal=1,
            printed_text="Vernacular Speech",
            href=f"/search/search/download?value={_FIRST_VALUE}",
            shape=AttachedFilePointerShape.DATED,
            download_value=_FIRST_VALUE,
        )
    )
    session.commit()


def _get_vernaculars(session: Session) -> list[Optional[str]]:
    session.expire_all()
    return [
        session.exec(select(Sitting.vernaculars)).one(),
        session.exec(select(HansardSittingDateResponse.vernaculars)).one(),
    ]


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_sitting_vernaculars_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_sitting_vernaculars_script, "logger", recorder)
    monkeypatch.setattr(
        apply_sitting_vernaculars_script,
        "vacuum_analyze_written_tables",
        _VacuumRecorder(),
    )
    return recorder


def test_dry_run_writes_the_plan_file_only(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session, _EMPTY_LIST)
    sha256 = _write_day_document(tmp_path / "files")
    plan_path = tmp_path / "plan.json"

    apply_sitting_vernaculars(
        [_SITTING_DATE], tmp_path / "files", plan_path, is_commit=False
    )

    assert log_recorder.messages == [
        line.replace("{sha256}", sha256) for line in _DRY_RUN_LOG_LINES
    ]
    plan = SittingVernacularPlan.model_validate_json(plan_path.read_text())
    assert [
        planned_attached_file.sprs_file_id
        for planned_attached_file in plan.sittings[0].new_attached_files
    ] == [6751, 6752]
    assert _get_vernaculars(scratch_session) == [_EMPTY_LIST, _EMPTY_LIST]


def test_commit_stores_the_list_and_its_files_and_ties_the_pointer(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session, _EMPTY_LIST)
    _write_day_document(tmp_path / "files")
    plan_path = tmp_path / "plan.json"
    apply_sitting_vernaculars(
        [_SITTING_DATE], tmp_path / "files", plan_path, is_commit=False
    )
    plan = SittingVernacularPlan.model_validate_json(plan_path.read_text())

    apply_sitting_vernaculars(
        [_SITTING_DATE], tmp_path / "files", plan_path, is_commit=True
    )

    assert _get_vernaculars(scratch_session) == [plan.sittings[0].vernaculars] * 2
    attached_files = scratch_session.exec(
        select(AttachedFile).order_by(col(AttachedFile.sprs_file_id))
    ).all()
    assert [attached_file.download_value for attached_file in attached_files] == [
        _FIRST_VALUE,
        _SECOND_VALUE,
    ]
    pointer = scratch_session.exec(select(AttachedFilePointer)).one()
    assert pointer.attached_file_id == attached_files[0].id
    assert scratch_session.exec(select(Sitting.sections)).one() == _EMPTY_LIST


def test_a_second_run_plans_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session, _EMPTY_LIST)
    _write_day_document(tmp_path / "files")
    plan_path = tmp_path / "plan.json"
    apply_sitting_vernaculars(
        [_SITTING_DATE], tmp_path / "files", plan_path, is_commit=False
    )
    apply_sitting_vernaculars(
        [_SITTING_DATE], tmp_path / "files", plan_path, is_commit=True
    )

    apply_sitting_vernaculars(
        [_SITTING_DATE], tmp_path / "files", plan_path, is_commit=False
    )

    plan = SittingVernacularPlan.model_validate_json(plan_path.read_text())
    assert plan.sittings[0].new_attached_files == []
    assert plan.sittings[0].stored_vernaculars == plan.sittings[0].vernaculars


def test_commit_refuses_a_day_document_that_changed_after_the_dry_run(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session, _EMPTY_LIST)
    _write_day_document(tmp_path / "files")
    plan_path = tmp_path / "plan.json"
    apply_sitting_vernaculars(
        [_SITTING_DATE], tmp_path / "files", plan_path, is_commit=False
    )
    (tmp_path / "files" / _DAY_DOCUMENT_NAME).write_text(
        json.dumps({"metadata": {}, "vernacularList": []})
    )

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        apply_sitting_vernaculars(
            [_SITTING_DATE], tmp_path / "files", plan_path, is_commit=True
        )

    assert _get_vernaculars(scratch_session) == [_EMPTY_LIST, _EMPTY_LIST]


def test_dry_run_refuses_a_raw_list_that_differs_from_the_sitting(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session, json.dumps([_get_vernacular_entry(6751, _FIRST_VALUE)]))
    _write_day_document(tmp_path / "files")

    with pytest.raises(HansardWriteCheckError, match="vernacular lists of"):
        apply_sitting_vernaculars(
            [_SITTING_DATE], tmp_path / "files", tmp_path / "plan.json", False
        )


def test_commit_refuses_a_protected_database(
    log_recorder: _LogRecorder, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "database_url", _PROTECTED_DATABASE_URL)

    with pytest.raises(HansardWriteTargetError):
        apply_sitting_vernaculars(
            [_SITTING_DATE], tmp_path, tmp_path / "plan.json", is_commit=True
        )
