from datetime import date

from sqlmodel import Session

from crud.minutes import CRUDMinutes
from crud.report import CRUDReport, ReportSittingDateTitleRow
from enums import BillClass
from exceptions import HansardHandKeptEntryError
from schemas.hand_kept_budget_debate import HandKeptBudgetDebate
from services.bill import BillGroup
from services.hand_kept_report import build_report_id_to_row_id

_DEBATE_PAPER_LINE = "financial year {financial_year} (Paper {paper})"
_BILL_LONG_TITLE_LINE = "additional expenditure for the financial year {financial_year}"
_FILE_NAME = "hand_kept_budget_debates.json"


def _get_minutes_text_by_sitting_date(
    session: Session, sitting_dates: set[date]
) -> dict[date, str]:
    sitting_date_to_text: dict[date, str] = {}
    for minutes_row in CRUDMinutes(session).get_by_sitting_dates(list(sitting_dates)):
        if minutes_row.extracted_text is not None:
            sitting_date_to_text[minutes_row.sitting_date] = " ".join(
                minutes_row.extracted_text.split()
            )
    return sitting_date_to_text


def _get_bill_index(
    hand_kept_budget_debate: HandKeptBudgetDebate,
    bill_report_row_id: int,
    bill_groups: list[BillGroup],
) -> int:
    bill_indexes = [
        bill_index
        for bill_index, bill_group in enumerate(bill_groups)
        if bill_report_row_id in bill_group.report_ids
    ]
    if len(bill_indexes) != 1:
        raise HansardHandKeptEntryError(
            f"{_FILE_NAME}: report {hand_kept_budget_debate.bill_report_id} is in no bill"
        )
    bill_group = bill_groups[bill_indexes[0]]
    if bill_group.bill_class != BillClass.SUPPLY or not bill_group.is_passed:
        raise HansardHandKeptEntryError(
            f"{_FILE_NAME}: {bill_group.title!r} is not a passed Supply Bill"
        )
    return bill_indexes[0]


def _validate_can_attach(
    hand_kept_budget_debate: HandKeptBudgetDebate,
    debate_date: date,
    bill_group: BillGroup,
    report_id_to_sitting_date: dict[int, date],
    sitting_date_to_text: dict[date, str],
) -> None:
    debate_line = _DEBATE_PAPER_LINE.format(
        financial_year=hand_kept_budget_debate.financial_year,
        paper=hand_kept_budget_debate.paper,
    )
    if debate_line not in sitting_date_to_text.get(debate_date, ""):
        raise HansardHandKeptEntryError(
            f"{_FILE_NAME}: the minutes of {debate_date} print no {debate_line!r}"
        )
    bill_line = _BILL_LONG_TITLE_LINE.format(
        financial_year=hand_kept_budget_debate.financial_year
    )
    if not any(
        bill_line in sitting_date_to_text.get(report_id_to_sitting_date[report_id], "")
        for report_id in bill_group.report_ids
    ):
        raise HansardHandKeptEntryError(
            f"{_FILE_NAME}: the minutes of {bill_group.title!r} print no {bill_line!r}"
        )


def get_hand_kept_budget_report_id_to_bill_index(
    session: Session,
    bill_groups: list[BillGroup],
    report_id_to_sitting_date: dict[int, date],
    budget_report_rows: list[ReportSittingDateTitleRow],
    hand_kept_budget_debates: list[HandKeptBudgetDebate],
) -> dict[int, int]:
    cited_report_ids = [
        report_id
        for hand_kept_budget_debate in hand_kept_budget_debates
        for report_id in (
            hand_kept_budget_debate.report_id,
            hand_kept_budget_debate.bill_report_id,
        )
    ]
    report_id_to_row_id = build_report_id_to_row_id(
        cited_report_ids, CRUDReport(session).get_by_report_ids(cited_report_ids)
    )
    budget_report_row_id_to_date = {
        report_row.id: report_row.sitting_date.date()
        for report_row in budget_report_rows
    }
    report_row_id_to_bill_index: dict[int, int] = {}
    for hand_kept_budget_debate in hand_kept_budget_debates:
        debate_row_id = report_id_to_row_id[hand_kept_budget_debate.report_id]
        if debate_row_id not in budget_report_row_id_to_date:
            raise HansardHandKeptEntryError(
                f"{_FILE_NAME}: report {hand_kept_budget_debate.report_id} is not a budget report outside every bill"
            )
        if debate_row_id in report_row_id_to_bill_index:
            raise HansardHandKeptEntryError(
                f"{_FILE_NAME}: report {hand_kept_budget_debate.report_id} is listed twice"
            )
        report_row_id_to_bill_index[debate_row_id] = _get_bill_index(
            hand_kept_budget_debate,
            report_id_to_row_id[hand_kept_budget_debate.bill_report_id],
            bill_groups,
        )
    sitting_date_to_text = _get_minutes_text_by_sitting_date(
        session,
        {
            *(
                budget_report_row_id_to_date[debate_row_id]
                for debate_row_id in report_row_id_to_bill_index
            ),
            *(
                report_id_to_sitting_date[report_id]
                for bill_index in report_row_id_to_bill_index.values()
                for report_id in bill_groups[bill_index].report_ids
            ),
        },
    )
    for hand_kept_budget_debate in hand_kept_budget_debates:
        debate_row_id = report_id_to_row_id[hand_kept_budget_debate.report_id]
        _validate_can_attach(
            hand_kept_budget_debate,
            budget_report_row_id_to_date[debate_row_id],
            bill_groups[report_row_id_to_bill_index[debate_row_id]],
            report_id_to_sitting_date,
            sitting_date_to_text,
        )
    return report_row_id_to_bill_index
