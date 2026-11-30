from datetime import date, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from crud.select_committee_report import (
    CRUDSelectCommitteeReport,
    SelectCommitteeReportRow,
)
from crud.select_committee_report_bill import (
    CRUDSelectCommitteeReportBill,
    SelectCommitteeReportBillRow,
)
from database.select_committee_report import SelectCommitteeReport
from database.select_committee_report_bill import SelectCommitteeReportBill
from enums import ReportType, SelectCommitteeLinkRule
from tests.bill_seed import seed_bill_report, seed_stored_bill

_SITTING_DATE = datetime(1996, 7, 22)
_PARLIAMENT_REPORT_ID = 336
_PRINTED_TITLE = (
    "REPORT OF THE SELECT COMMITTEE ON THE WOMEN'S CHARTER (AMENDMENT) BILL"
)
_PRESENTATION_DATE = date(1996, 8, 15)
_PRINTED_PARLIAMENT = "Eighth Parliament"
_PRINTED_SESSION = "2"


def _seed_bill(session: Session) -> int:
    report_id = seed_bill_report(
        session,
        "select-committee-crud",
        ReportType.BILL,
        _SITTING_DATE,
        "Women's Charter (Amendment) Bill",
        [],
    )
    return seed_stored_bill(
        session,
        "Women's Charter (Amendment) Bill",
        [report_id],
        _SITTING_DATE,
        _SITTING_DATE,
        True,
        None,
    )


def _seed_select_committee_report(session: Session) -> int:
    CRUDSelectCommitteeReport(session).add_many(
        [
            SelectCommitteeReport(
                parliament_report_id=_PARLIAMENT_REPORT_ID,
                printed_title=_PRINTED_TITLE,
                presentation_date=_PRESENTATION_DATE,
                printed_parliament=_PRINTED_PARLIAMENT,
                printed_session=_PRINTED_SESSION,
            )
        ]
    )
    session.commit()
    (select_committee_report_row,) = CRUDSelectCommitteeReport(session).get_rows()
    return select_committee_report_row.id


def test_a_report_and_its_link_round_trip_through_the_crud_classes(
    scratch_session: Session,
) -> None:
    bill_id = _seed_bill(scratch_session)
    select_committee_report_id = _seed_select_committee_report(scratch_session)

    CRUDSelectCommitteeReportBill(scratch_session).add_many(
        [
            SelectCommitteeReportBill(
                rule=SelectCommitteeLinkRule.TITLE_DATE,
                select_committee_report_id=select_committee_report_id,
                bill_id=bill_id,
            )
        ]
    )
    scratch_session.commit()

    assert CRUDSelectCommitteeReport(scratch_session).get_rows() == [
        SelectCommitteeReportRow(
            id=select_committee_report_id,
            parliament_report_id=_PARLIAMENT_REPORT_ID,
            printed_title=_PRINTED_TITLE,
            presentation_date=_PRESENTATION_DATE,
            printed_parliament=_PRINTED_PARLIAMENT,
            printed_session=_PRINTED_SESSION,
        )
    ]
    (select_committee_report_bill_row,) = CRUDSelectCommitteeReportBill(
        scratch_session
    ).get_rows()
    assert select_committee_report_bill_row == SelectCommitteeReportBillRow(
        id=select_committee_report_bill_row.id,
        rule=SelectCommitteeLinkRule.TITLE_DATE,
        select_committee_report_id=select_committee_report_id,
        bill_id=bill_id,
    )


def test_the_same_report_and_bill_cannot_link_twice(
    scratch_session: Session,
) -> None:
    bill_id = _seed_bill(scratch_session)
    select_committee_report_id = _seed_select_committee_report(scratch_session)
    crud_select_committee_report_bill = CRUDSelectCommitteeReportBill(scratch_session)
    crud_select_committee_report_bill.add_many(
        [
            SelectCommitteeReportBill(
                rule=SelectCommitteeLinkRule.TITLE_DATE,
                select_committee_report_id=select_committee_report_id,
                bill_id=bill_id,
            )
        ]
    )

    with pytest.raises(
        IntegrityError, match="uq_select_committee_report_bill_report_id_bill_id"
    ):
        crud_select_committee_report_bill.add_many(
            [
                SelectCommitteeReportBill(
                    rule=SelectCommitteeLinkRule.HAND_KEPT,
                    select_committee_report_id=select_committee_report_id,
                    bill_id=bill_id,
                )
            ]
        )
