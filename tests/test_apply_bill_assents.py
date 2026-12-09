import json
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session

import scripts.apply_bill_assents as apply_bill_assents_script
from crud.bill_assent import CRUDBillAssent
from database.bill_stage_line import BillStageLine
from database.report import Report
from database.sitting import Sitting
from enums import (
    BillAssentDateKind,
    BillAssentRefusalReason,
    BillAssentSource,
    BillReportRole,
    BillStage,
    ReportType,
    ReportVersion,
)
from exceptions import HansardWriteCheckError
from schemas.bill_assent_plan import BillAssentPlan
from scripts.apply_bill_assents import apply_bill_assents
from tests.bill_seed import seed_bill, seed_bill_report

# NOTE: trimmed from report 41582
_LONG_TITLE_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** I have received a message from His Excellency the Governor in connection with Bills which have been passed by the Assembly. It is dated 18th October, 1955, and is addressed to me. This is the message: "Sir, I have the honour to inform you that in accordance with the provisions of Section 62 (2) of the Singapore Colony Order in Council, 1955, I have this day assented to the Bills intituled:- (i) An Ordinance to amend the Civil Law Ordinance (Chapter 42). I have the honour to be, Sir, Your obedient servant, R. B. BLACK Governor."
"""
# NOTE: trimmed from report 41632
_LONG_TITLE_FIRST_READING = """\
**CIVIL LAW (AMENDMENT) BILL** "to amend the Civil Law Ordinance (Chapter 42)", presented by the Attorney-General; read the First time; to be read a Second time.
"""

_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**MESSAGE FROM THE YANG DI-PERTUAN NEGARA (Assents to Bills passed)**

Honourable Members are informed that His Excellency the Yang di-pertuan Negara has, on the days stated, assented to the following Bills:-

13th July, 1962

(i) The Pensions (Amendment) Bill.

(ii) The Advocates and Solicitors (Amendment) Bill.
"""

# NOTE: trimmed from report 41019, with a 1962 Bill
_SEVERAL_MESSAGES_NOTICE = """\
Section Name:| ASSENTS TO BILLS PASSED
**Mr Speaker:** I have received three messages from His Excellency dated 10th, 13th and 18th July, 1962, respectively informing me that His Excellency has assented to the following Bills: i) Advocates and Solicitors (Amendment) Bill
"""


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


def _seed_third_reading(session: Session, sprs_report_id: str) -> None:
    session.add(
        BillStageLine(
            stage=BillStage.THIRD_READING,
            printed_text="Bill read a Third time and passed.",
            ordinal=1,
            sprs_report_id=sprs_report_id,
        )
    )
    session.commit()


def _seed_notice(
    session: Session,
    sitting_date: datetime = datetime(1962, 9, 5),
    markdown_content: Optional[str] = _NOTICE,
) -> int:
    report = Report(
        volumeNo=1,
        parlNo=0,
        sittingNo=None,
        sittingDate=sitting_date,
        sno=1,
        original_title="ASSENTS TO BILLS PASSED",
        title="ASSENTS TO BILLS PASSED",
        reportId=f"assents-{sitting_date.date()}",
        reportType=ReportType.ATBP.value,
        content="<p>notice</p>",
        markdown_content=markdown_content,
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
    )
    session.add(report)
    session.commit()
    assert report.id is not None
    return report.id


def _seed_1962_bills(session: Session) -> dict[str, int]:
    pensions_report_id = seed_bill_report(
        session,
        "pensions-second",
        ReportType.BILL,
        datetime(1962, 7, 9),
        "PENSIONS (AMENDMENT) BILL",
        ["Bill read a Second time and committed to a Select Committee."],
    )
    pensions_two_report_id = seed_bill_report(
        session,
        "pensions-two-third",
        ReportType.BILL,
        datetime(1962, 7, 6),
        "PENSIONS (AMENDMENT NO. 2) BILL",
        ["Bill read a Third time and passed."],
    )
    advocates_report_id = seed_bill_report(
        session,
        "advocates-third",
        ReportType.BILL,
        datetime(1962, 7, 6),
        "ADVOCATES AND SOLICITORS (AMENDMENT) BILL",
        ["Bill read a Third time and passed."],
    )
    _seed_third_reading(session, "pensions-two-third")
    _seed_third_reading(session, "advocates-third")
    return {
        "pensions": seed_bill(
            session,
            "PENSIONS (AMENDMENT) BILL",
            {pensions_report_id: BillReportRole.READING},
        ),
        "pensions_two": seed_bill(
            session,
            "PENSIONS (AMENDMENT NO. 2) BILL",
            {pensions_two_report_id: BillReportRole.READING},
        ),
        "advocates": seed_bill(
            session,
            "ADVOCATES AND SOLICITORS (AMENDMENT) BILL",
            {advocates_report_id: BillReportRole.READING},
        ),
    }


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_bill_assents_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_bill_assents_script, "logger", recorder)
    monkeypatch.setattr(
        apply_bill_assents_script, "validate_can_write", lambda database_url: None
    )
    monkeypatch.setattr(
        apply_bill_assents_script,
        "vacuum_analyze_written_tables",
        lambda session, table_names: None,
    )
    return recorder


def test_the_dry_run_plans_the_passed_bill_and_refuses_the_pensions_line(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    bill_ids = _seed_1962_bills(scratch_session)
    notice_report_id = _seed_notice(scratch_session)
    plan_path = tmp_path / "plan.json"

    apply_bill_assents(plan_path, is_commit=False)

    plan = BillAssentPlan.model_validate_json(plan_path.read_text())
    assert [
        (
            planned_assent.bill_id,
            planned_assent.report_id,
            planned_assent.printed_title,
            planned_assent.assent_date,
            planned_assent.assent_date_kind,
            planned_assent.source,
        )
        for planned_assent in plan.assents
    ] == [
        (
            bill_ids["advocates"],
            notice_report_id,
            "The Advocates and Solicitors (Amendment) Bill",
            date(1962, 7, 13),
            BillAssentDateKind.ASSENT_DAY,
            BillAssentSource.ASSENTS_TO_BILLS_PASSED,
        )
    ]
    assert [
        (refusal.reason, refusal.printed_title, refusal.not_passed_bill_ids)
        for refusal in plan.refusals
    ] == [
        (
            BillAssentRefusalReason.NO_BILL_PASSED_BEFORE,
            "The Pensions (Amendment) Bill",
            [bill_ids["pensions"]],
        )
    ]
    assert (
        f"Refused lines whose title key names a bill stored as not passed: 1, bills {[bill_ids['pensions']]}"
        in log_recorder.messages
    )
    assert CRUDBillAssent(scratch_session).get_count() == 0
    assert "Dry run: nothing written" in log_recorder.messages


def test_the_dry_run_refuses_a_line_of_several_message_days_on_its_bill(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    bill_ids = _seed_1962_bills(scratch_session)
    notice_report_id = _seed_notice(
        scratch_session, markdown_content=_SEVERAL_MESSAGES_NOTICE
    )
    plan_path = tmp_path / "plan.json"

    apply_bill_assents(plan_path, is_commit=False)

    plan = BillAssentPlan.model_validate_json(plan_path.read_text())
    assert plan.assents == []
    assert plan.notice_without_assent_count == 0
    assert [
        (
            refusal.reason,
            refusal.printed_title,
            refusal.assent_date,
            refusal.report_id,
            refusal.bill_ids,
        )
        for refusal in plan.refusals
    ] == [
        (
            BillAssentRefusalReason.SEVERAL_MESSAGE_DAYS,
            "Advocates and Solicitors (Amendment) Bill",
            date(1962, 7, 18),
            notice_report_id,
            [bill_ids["advocates"]],
        )
    ]


def test_the_commit_stores_the_plan_once(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    bill_ids = _seed_1962_bills(scratch_session)
    _seed_notice(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_bill_assents(plan_path, is_commit=False)

    apply_bill_assents(plan_path, is_commit=True)
    apply_bill_assents(plan_path, is_commit=True)

    scratch_session.expire_all()
    bill_assent_rows = CRUDBillAssent(scratch_session).get_rows()
    assert [
        (bill_assent_row.bill_id, bill_assent_row.printed_date)
        for bill_assent_row in bill_assent_rows
    ] == [(bill_ids["advocates"], "13th July, 1962")]


def test_the_commit_refuses_a_plan_that_changed(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_1962_bills(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_bill_assents(plan_path, is_commit=False)
    _seed_notice(scratch_session)

    with pytest.raises(HansardWriteCheckError):
        apply_bill_assents(plan_path, is_commit=True)

    assert CRUDBillAssent(scratch_session).get_count() == 0


def test_the_dry_run_plans_a_line_naming_a_bill_by_its_long_title(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    first_reading_report_id = seed_bill_report(
        scratch_session,
        "civil-law-first",
        ReportType.BILL_INTRODUCTION,
        datetime(1955, 9, 21),
        "CIVIL LAW (AMENDMENT) BILL",
        ["Bill read the First time."],
    )
    first_reading_report = scratch_session.get(Report, first_reading_report_id)
    assert first_reading_report is not None
    first_reading_report.markdown_content = _LONG_TITLE_FIRST_READING
    scratch_session.commit()
    third_reading_report_id = seed_bill_report(
        scratch_session,
        "civil-law-third",
        ReportType.BILL,
        datetime(1955, 10, 12),
        "CIVIL LAW (AMENDMENT) BILL",
        ["Bill read a Third time and passed."],
    )
    _seed_third_reading(scratch_session, "civil-law-third")
    bill_id = seed_bill(
        scratch_session,
        "CIVIL LAW (AMENDMENT) BILL",
        {
            first_reading_report_id: BillReportRole.READING,
            third_reading_report_id: BillReportRole.READING,
        },
    )
    notice_report_id = _seed_notice(
        scratch_session, datetime(1955, 11, 7), _LONG_TITLE_NOTICE
    )
    plan_path = tmp_path / "plan.json"

    apply_bill_assents(plan_path, is_commit=False)

    plan = BillAssentPlan.model_validate_json(plan_path.read_text())
    assert [
        (
            planned_assent.bill_id,
            planned_assent.report_id,
            planned_assent.printed_title,
            planned_assent.assent_date,
        )
        for planned_assent in plan.assents
    ] == [
        (
            bill_id,
            notice_report_id,
            "An Ordinance to amend the Civil Law Ordinance (Chapter 42)",
            date(1955, 10, 18),
        )
    ]
    assert plan.printed_long_title_count == 1


# NOTE: trimmed from the a2b list of the sitting of 3 April 2017
_A2B_ITEMS = [
    {
        "date": "13 March 2017",
        "bill": " i. International Enterprise Singapore Board (Amendment) Bill",
        "atbpPreviewText": "null",
    },
    {
        "date": None,
        "bill": " ii. Parks and Trees (Amendment) Bill",
        "atbpPreviewText": "null",
    },
    {
        "date": "20 March 2017",
        "bill": " i. Stamp Duties (Amendment) Bill",
        "atbpPreviewText": "null",
    },
]


def _seed_a2b_sitting(
    session: Session, sitting_date: str, a2b_items: list[dict]
) -> None:
    session.add(
        Sitting(parlement_no=12, sitting_date=sitting_date, a2b=json.dumps(a2b_items))
    )
    session.commit()


def _seed_a2b_bills(session: Session) -> dict[str, int]:
    bill_ids: dict[str, int] = {}
    for key, title, third_reading_date in (
        (
            "enterprise",
            "INTERNATIONAL ENTERPRISE SINGAPORE BOARD (AMENDMENT) BILL",
            datetime(2017, 3, 7),
        ),
        ("parks", "PARKS AND TREES (AMENDMENT) BILL", datetime(2017, 3, 7)),
        ("stamp", "STAMP DUTIES (AMENDMENT) BILL", datetime(2017, 3, 14)),
    ):
        report_id = seed_bill_report(
            session,
            f"{key}-third",
            ReportType.BILL,
            third_reading_date,
            title,
            ["Bill read a Third time and passed."],
        )
        _seed_third_reading(session, f"{key}-third")
        bill_ids[key] = seed_bill(session, title, {report_id: BillReportRole.READING})
    return bill_ids


def test_the_dry_run_plans_the_a2b_lines_of_a_sitting_on_its_textless_notice(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    bill_ids = _seed_a2b_bills(scratch_session)
    notice_report_id = _seed_notice(scratch_session, datetime(2017, 4, 3), None)
    _seed_a2b_sitting(scratch_session, "3-4-2017", _A2B_ITEMS)
    plan_path = tmp_path / "plan.json"

    apply_bill_assents(plan_path, is_commit=False)

    plan = BillAssentPlan.model_validate_json(plan_path.read_text())
    assert [
        (
            planned_assent.bill_id,
            planned_assent.report_id,
            planned_assent.printed_date,
            planned_assent.assent_date,
            planned_assent.assent_date_kind,
        )
        for planned_assent in plan.assents
    ] == [
        (
            bill_ids["enterprise"],
            notice_report_id,
            "13 March 2017",
            date(2017, 3, 13),
            BillAssentDateKind.ASSENT_DAY,
        ),
        (
            bill_ids["parks"],
            notice_report_id,
            "",
            date(2017, 3, 13),
            BillAssentDateKind.ASSENT_DAY,
        ),
        (
            bill_ids["stamp"],
            notice_report_id,
            "20 March 2017",
            date(2017, 3, 20),
            BillAssentDateKind.ASSENT_DAY,
        ),
    ]
    assert plan.refusals == []
    assert (plan.a2b_sitting_count, plan.printed_a2b_count) == (1, 3)
    assert plan.notice_count == 0
    assert "Sittings with an a2b list: 1, 3 lines read" in log_recorder.messages


def test_the_dry_run_refuses_an_a2b_line_with_no_date_to_take(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    bill_ids = _seed_a2b_bills(scratch_session)
    notice_report_id = _seed_notice(scratch_session, datetime(2017, 4, 3), None)
    _seed_a2b_sitting(
        scratch_session,
        "3-4-2017",
        [
            _A2B_ITEMS[0],
            {"date": None, "bill": " i. Parks and Trees (Amendment) Bill"},
        ],
    )
    plan_path = tmp_path / "plan.json"

    apply_bill_assents(plan_path, is_commit=False)

    plan = BillAssentPlan.model_validate_json(plan_path.read_text())
    assert [planned_assent.bill_id for planned_assent in plan.assents] == [
        bill_ids["enterprise"]
    ]
    assert [
        (
            refusal.reason,
            refusal.printed_title,
            refusal.assent_date,
            refusal.report_id,
            refusal.bill_ids,
        )
        for refusal in plan.refusals
    ] == [
        (
            BillAssentRefusalReason.NO_ASSENT_DATE_PRINTED,
            "Parks and Trees (Amendment) Bill",
            date(2017, 4, 3),
            notice_report_id,
            [bill_ids["parks"]],
        )
    ]


def test_the_dry_run_stops_on_an_a2b_list_with_no_textless_notice(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_a2b_sitting(scratch_session, "3-4-2017", _A2B_ITEMS)

    with pytest.raises(HansardWriteCheckError):
        apply_bill_assents(tmp_path / "plan.json", is_commit=False)


def test_a_sitting_with_an_empty_a2b_list_needs_no_notice(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_a2b_sitting(scratch_session, "3-4-2017", [])
    plan_path = tmp_path / "plan.json"

    apply_bill_assents(plan_path, is_commit=False)

    plan = BillAssentPlan.model_validate_json(plan_path.read_text())
    assert (plan.a2b_sitting_count, plan.printed_a2b_count) == (0, 0)


def test_the_dry_run_plans_an_a2b_line_whose_title_ends_in_a_footnote_asterisk(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    report_id = seed_bill_report(
        scratch_session,
        "supply-third",
        ReportType.BILL,
        datetime(2017, 3, 7),
        "SUPPLY BILL",
        ["Bill read a Third time and passed."],
    )
    _seed_third_reading(scratch_session, "supply-third")
    bill_id = seed_bill(
        scratch_session, "SUPPLY BILL", {report_id: BillReportRole.READING}
    )
    notice_report_id = _seed_notice(scratch_session, datetime(2017, 4, 3), None)
    _seed_a2b_sitting(
        scratch_session,
        "3-4-2017",
        [{"date": "13 March 2017", "bill": " i. Supply Bill*"}],
    )
    plan_path = tmp_path / "plan.json"

    apply_bill_assents(plan_path, is_commit=False)

    plan = BillAssentPlan.model_validate_json(plan_path.read_text())
    assert [
        (
            planned_assent.bill_id,
            planned_assent.report_id,
            planned_assent.printed_title,
        )
        for planned_assent in plan.assents
    ] == [(bill_id, notice_report_id, "Supply Bill*")]
    assert plan.refusals == []
