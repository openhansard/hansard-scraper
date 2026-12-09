from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from pydantic import TypeAdapter
from sqlmodel import Session

from crud.acts_supplement_entry import CRUDActsSupplementEntry
from crud.bill import BillRow, CRUDBill
from crud.bill_assent import BillAssentRow, CRUDBillAssent
from crud.bill_report import BillReportSittingDateReportTypeRow, CRUDBillReport
from crud.bill_stage_line import CRUDBillStageLine
from crud.report import CRUDReport, ReportMarkdownRow
from crud.sitting import CRUDSitting
from database.bill_assent import BillAssent
from enums import (
    BillAssentRefusalReason,
    BillAssentSource,
    BillReportRole,
    BillStage,
    ReportType,
)
from exceptions import HansardWriteCheckError
from schemas.bill_assent_plan import (
    BillAssentPlan,
    PlannedBillAssent,
    RefusedBillAssent,
)
from schemas.sitting_a2b_item import SittingA2bItem
from services.bill_assent import (
    AssentBill,
    BillAssentRefusal,
    LongTitleBill,
    NoticeAssent,
    PrintedAssent,
    get_a2b_assent_title_key,
    get_bill_assent_matching,
    get_first_reading_long_title_key,
    get_long_title_assent_matching,
    get_long_title_key,
    get_printed_assent_title_key,
    get_undated_assent_refusal,
    parse_a2b_assents,
    parse_printed_assents,
    parse_printed_long_title_assents,
    parse_undated_printed_assents,
)
from utils.sitting_dates import parse_sitting_date

_MAX_DAYS_FROM_NOT_PASSED_BILL_TO_ASSENT = 200
_A2B_ITEMS_ADAPTER = TypeAdapter(list[SittingA2bItem])


@dataclass(frozen=True)
class _A2bNoticeAssents:
    sitting_count: int
    notice_assents: list[NoticeAssent]
    undated_notice_assents: list[tuple[BillAssentRefusalReason, NoticeAssent]]


def _get_bill_id_to_third_reading_dates(
    session: Session, bill_report_rows: list[BillReportSittingDateReportTypeRow]
) -> dict[int, list[date]]:
    third_reading_sprs_report_ids = frozenset(
        CRUDBillStageLine(session).get_sprs_report_ids_by_stage(BillStage.THIRD_READING)
    )
    bill_id_to_third_reading_dates: dict[int, list[date]] = defaultdict(list)
    for bill_report_row in bill_report_rows:
        if bill_report_row.role != BillReportRole.READING:
            continue
        if bill_report_row.sprs_report_id not in third_reading_sprs_report_ids:
            continue
        bill_id_to_third_reading_dates[bill_report_row.bill_id].append(
            bill_report_row.sitting_date.date()
        )
    return bill_id_to_third_reading_dates


def _get_act_number_to_publication_date(session: Session) -> dict[str, date]:
    act_number_to_publication_date: dict[str, date] = {}
    for entry_row in CRUDActsSupplementEntry(session).get_rows():
        act_number_to_publication_date[entry_row.act_number] = min(
            entry_row.publication_date,
            act_number_to_publication_date.get(
                entry_row.act_number, entry_row.publication_date
            ),
        )
    return act_number_to_publication_date


def _get_not_passed_bill_ids(
    refusal: BillAssentRefusal, bill_rows: list[BillRow]
) -> list[int]:
    assent_date = refusal.notice_assent.printed_assent.assent_date
    earliest_last_sitting_date = assent_date - timedelta(
        days=_MAX_DAYS_FROM_NOT_PASSED_BILL_TO_ASSENT
    )
    return [
        bill_row.id
        for bill_row in bill_rows
        if not bill_row.is_passed
        and bill_row.title_key == refusal.notice_assent.title_key
        and bill_row.first_sitting_date.date() <= assent_date
        and bill_row.last_sitting_date.date() >= earliest_last_sitting_date
    ]


def _get_long_title_bills(
    session: Session,
    bill_rows: list[BillRow],
    bill_report_rows: list[BillReportSittingDateReportTypeRow],
    bill_id_to_third_reading_dates: dict[int, list[date]],
    latest_assent_date: date,
) -> list[LongTitleBill]:
    bill_id_to_reading_report_ids: dict[int, list[int]] = defaultdict(list)
    for bill_report_row in bill_report_rows:
        if bill_report_row.role != BillReportRole.READING:
            continue
        if bill_report_row.sitting_date.date() > latest_assent_date:
            continue
        bill_id_to_reading_report_ids[bill_report_row.bill_id].append(
            bill_report_row.report_id
        )
    report_id_to_markdown_content = {
        report_row.id: report_row.markdown_content or ""
        for report_row in CRUDReport(session).get_markdown_rows_by_ids(
            [
                report_id
                for report_ids in bill_id_to_reading_report_ids.values()
                for report_id in report_ids
            ]
        )
    }
    long_title_bills: list[LongTitleBill] = []
    for bill_row in bill_rows:
        long_title_key = get_first_reading_long_title_key(
            [
                report_id_to_markdown_content[report_id]
                for report_id in bill_id_to_reading_report_ids[bill_row.id]
            ]
        )
        if long_title_key is None:
            continue
        long_title_bills.append(
            LongTitleBill(
                bill_id=bill_row.id,
                long_title_key=long_title_key,
                first_sitting_date=bill_row.first_sitting_date.date(),
                third_reading_dates=tuple(
                    sorted(bill_id_to_third_reading_dates[bill_row.id])
                ),
            )
        )
    return long_title_bills


def _build_notice_assent(
    notice_row: ReportMarkdownRow, title_key: str, printed_assent: PrintedAssent
) -> NoticeAssent:
    return NoticeAssent(
        report_id=notice_row.id,
        notice_sitting_date=notice_row.sitting_date.date(),
        title_key=title_key,
        printed_assent=printed_assent,
    )


def _get_a2b_notice_assents(session: Session) -> _A2bNoticeAssents:
    atbp_rows = CRUDReport(
        session
    ).get_markdown_rows_by_report_type_and_markdown_content_null(ReportType.ATBP.value)
    sitting_date_to_atbp_rows: dict[datetime, list[ReportMarkdownRow]] = defaultdict(
        list
    )
    for atbp_row in atbp_rows:
        sitting_date_to_atbp_rows[atbp_row.sitting_date].append(atbp_row)
    sitting_count = 0
    notice_assents: list[NoticeAssent] = []
    undated_notice_assents: list[tuple[BillAssentRefusalReason, NoticeAssent]] = []
    for sitting_row in CRUDSitting(session).get_date_a2b_rows_by_a2b_not_null():
        a2b_items = _A2B_ITEMS_ADAPTER.validate_json(sitting_row.a2b)
        if not a2b_items:
            continue
        sitting_date = parse_sitting_date(sitting_row.sitting_date)
        sitting_atbp_rows = sitting_date_to_atbp_rows[sitting_date]
        if len(sitting_atbp_rows) != 1:
            raise HansardWriteCheckError(
                f"The sitting of {sitting_row.sitting_date} holds an a2b list and {len(sitting_atbp_rows)} atbp reports without text"
            )
        sitting_count += 1
        a2b_assents = parse_a2b_assents(a2b_items, sitting_date.date())
        notice_assents.extend(
            _build_notice_assent(
                sitting_atbp_rows[0],
                get_a2b_assent_title_key(printed_assent.printed_title),
                printed_assent,
            )
            for printed_assent in a2b_assents.printed_assents
        )
        undated_notice_assents.extend(
            (
                undated_printed_assent.reason,
                _build_notice_assent(
                    sitting_atbp_rows[0],
                    get_a2b_assent_title_key(
                        undated_printed_assent.printed_assent.printed_title
                    ),
                    undated_printed_assent.printed_assent,
                ),
            )
            for undated_printed_assent in a2b_assents.undated_printed_assents
        )
    return _A2bNoticeAssents(sitting_count, notice_assents, undated_notice_assents)


def get_bill_assent_plan(session: Session) -> BillAssentPlan:
    notice_rows = CRUDReport(
        session
    ).get_markdown_rows_by_report_type_and_markdown_content_not_null(
        ReportType.ATBP.value
    )
    notice_assents: list[NoticeAssent] = []
    long_title_notice_assents: list[NoticeAssent] = []
    undated_notice_assents: list[tuple[BillAssentRefusalReason, NoticeAssent]] = []
    notice_without_assent_count = 0
    for notice_row in notice_rows:
        markdown_content = notice_row.markdown_content or ""
        printed_assents = parse_printed_assents(markdown_content)
        printed_long_title_assents = parse_printed_long_title_assents(markdown_content)
        undated_printed_assents = parse_undated_printed_assents(
            markdown_content, notice_row.sitting_date.date()
        )
        if (
            not printed_assents
            and not printed_long_title_assents
            and not undated_printed_assents
        ):
            notice_without_assent_count += 1
        notice_assents.extend(
            _build_notice_assent(
                notice_row,
                get_printed_assent_title_key(printed_assent.printed_title),
                printed_assent,
            )
            for printed_assent in printed_assents
        )
        long_title_notice_assents.extend(
            _build_notice_assent(
                notice_row,
                get_long_title_key(printed_assent.printed_title),
                printed_assent,
            )
            for printed_assent in printed_long_title_assents
        )
        undated_notice_assents.extend(
            (
                undated_printed_assent.reason,
                _build_notice_assent(
                    notice_row,
                    get_printed_assent_title_key(
                        undated_printed_assent.printed_assent.printed_title
                    ),
                    undated_printed_assent.printed_assent,
                ),
            )
            for undated_printed_assent in undated_printed_assents
        )
    a2b_notice_assents = _get_a2b_notice_assents(session)
    bill_report_rows = CRUDBillReport(session).get_sitting_date_report_type_rows()
    bill_id_to_third_reading_dates = _get_bill_id_to_third_reading_dates(
        session, bill_report_rows
    )
    act_number_to_publication_date = _get_act_number_to_publication_date(session)
    bill_rows = CRUDBill(session).get_rows()
    assent_bills = [
        AssentBill(
            bill_id=bill_row.id,
            title_key=bill_row.title_key,
            third_reading_dates=tuple(
                sorted(bill_id_to_third_reading_dates[bill_row.id])
            ),
            act_publication_date=(
                None
                if bill_row.act_number is None
                else act_number_to_publication_date.get(bill_row.act_number)
            ),
        )
        for bill_row in bill_rows
    ]
    bill_assent_matching = get_bill_assent_matching(
        notice_assents + a2b_notice_assents.notice_assents, assent_bills
    )
    undated_refusals = [
        get_undated_assent_refusal(refusal_reason, notice_assent, assent_bills)
        for refusal_reason, notice_assent in undated_notice_assents
        + a2b_notice_assents.undated_notice_assents
    ]
    long_title_assent_matching = get_long_title_assent_matching(
        long_title_notice_assents,
        _get_long_title_bills(
            session,
            bill_rows,
            bill_report_rows,
            bill_id_to_third_reading_dates,
            max(
                (
                    notice_assent.printed_assent.assent_date
                    for notice_assent in long_title_notice_assents
                ),
                default=date.min,
            ),
        ),
        {match.bill_id for match in bill_assent_matching.matches},
    )
    return BillAssentPlan(
        notice_count=len(notice_rows),
        notice_without_assent_count=notice_without_assent_count,
        printed_assent_count=len(notice_assents),
        printed_long_title_count=len(long_title_notice_assents),
        a2b_sitting_count=a2b_notice_assents.sitting_count,
        printed_a2b_count=len(a2b_notice_assents.notice_assents)
        + len(a2b_notice_assents.undated_notice_assents),
        duplicate_printing_count=bill_assent_matching.duplicate_printing_count,
        assents=sorted(
            (
                PlannedBillAssent(
                    printed_title=match.notice_assent.printed_assent.printed_title,
                    printed_date=match.notice_assent.printed_assent.printed_date,
                    assent_date=match.notice_assent.printed_assent.assent_date,
                    assent_date_kind=match.notice_assent.printed_assent.assent_date_kind,
                    source=BillAssentSource.ASSENTS_TO_BILLS_PASSED,
                    bill_id=match.bill_id,
                    report_id=match.notice_assent.report_id,
                )
                for match in bill_assent_matching.matches
                + long_title_assent_matching.matches
            ),
            key=lambda planned_assent: planned_assent.bill_id,
        ),
        refusals=[
            RefusedBillAssent(
                reason=refusal.reason,
                printed_title=refusal.notice_assent.printed_assent.printed_title,
                assent_date=refusal.notice_assent.printed_assent.assent_date,
                report_id=refusal.notice_assent.report_id,
                bill_ids=list(refusal.bill_ids),
                not_passed_bill_ids=_get_not_passed_bill_ids(refusal, bill_rows),
            )
            for refusal in bill_assent_matching.refusals
            + long_title_assent_matching.refusals
            + undated_refusals
        ],
    )


def _get_planned_bill_assent_json(bill_assent_row: BillAssentRow) -> str:
    return PlannedBillAssent.model_validate(
        bill_assent_row, from_attributes=True
    ).model_dump_json()


def write_bill_assent_plan(session: Session, plan: BillAssentPlan) -> None:
    planned_assent_jsons = frozenset(
        planned_assent.model_dump_json() for planned_assent in plan.assents
    )
    stored_assent_id_to_json = {
        stored_row.id: _get_planned_bill_assent_json(stored_row)
        for stored_row in CRUDBillAssent(session).get_rows()
    }
    stored_assent_jsons = frozenset(stored_assent_id_to_json.values())
    CRUDBillAssent(session).delete_by_ids(
        [
            stored_assent_id
            for stored_assent_id, stored_assent_json in stored_assent_id_to_json.items()
            if stored_assent_json not in planned_assent_jsons
        ]
    )
    CRUDBillAssent(session).add_many(
        [
            BillAssent(**planned_assent.model_dump())
            for planned_assent in plan.assents
            if planned_assent.model_dump_json() not in stored_assent_jsons
        ]
    )
