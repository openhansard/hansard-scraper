from dataclasses import dataclass

from database.report import Report
from exceptions import HansardHandKeptEntryError
from schemas.bill_title_correction import BillTitleCorrection
from schemas.hand_kept_act_link import HandKeptActLink
from schemas.hand_kept_bill import HandKeptBill


@dataclass(frozen=True)
class ResolvedBillTitleCorrection:
    report_id: int
    printed_title: str
    corrected_title: str
    reason: str


@dataclass(frozen=True)
class ResolvedHandKeptBill:
    title: str
    report_ids: list[int]
    reason: str


@dataclass(frozen=True)
class ResolvedHandKeptActLink:
    sso_code: str
    ordinal: int
    printed_title: str
    report_ids: list[int]
    reason: str


def get_cited_report_ids(
    bill_title_corrections: list[BillTitleCorrection],
    hand_kept_bills: list[HandKeptBill],
    hand_kept_act_links: list[HandKeptActLink],
) -> list[str]:
    return sorted(
        {correction.report_id for correction in bill_title_corrections}
        | {
            report_id
            for hand_kept_bill in hand_kept_bills
            for report_id in hand_kept_bill.report_ids
        }
        | {
            report_id
            for hand_kept_act_link in hand_kept_act_links
            for report_id in hand_kept_act_link.report_ids
        }
    )


def build_report_id_to_row_id(
    cited_report_ids: list[str], reports: list[Report]
) -> dict[str, int]:
    report_id_to_row_id = {
        report.report_id: report.id for report in reports if report.id is not None
    }
    unstored_report_ids = [
        report_id
        for report_id in cited_report_ids
        if report_id not in report_id_to_row_id
    ]
    if unstored_report_ids:
        raise HansardHandKeptEntryError(
            f"No report row for {len(unstored_report_ids)} hand-kept cited reports: "
            f"{', '.join(unstored_report_ids)}"
        )
    return report_id_to_row_id


def resolve_bill_title_corrections(
    bill_title_corrections: list[BillTitleCorrection],
    report_id_to_row_id: dict[str, int],
) -> list[ResolvedBillTitleCorrection]:
    return [
        ResolvedBillTitleCorrection(
            report_id_to_row_id[correction.report_id],
            correction.printed_title,
            correction.corrected_title,
            correction.reason,
        )
        for correction in bill_title_corrections
    ]


def resolve_hand_kept_bills(
    hand_kept_bills: list[HandKeptBill], report_id_to_row_id: dict[str, int]
) -> list[ResolvedHandKeptBill]:
    return [
        ResolvedHandKeptBill(
            hand_kept_bill.title,
            [report_id_to_row_id[report_id] for report_id in hand_kept_bill.report_ids],
            hand_kept_bill.reason,
        )
        for hand_kept_bill in hand_kept_bills
    ]


def resolve_hand_kept_act_links(
    hand_kept_act_links: list[HandKeptActLink], report_id_to_row_id: dict[str, int]
) -> list[ResolvedHandKeptActLink]:
    return [
        ResolvedHandKeptActLink(
            hand_kept_act_link.sso_code,
            hand_kept_act_link.ordinal,
            hand_kept_act_link.printed_title,
            [
                report_id_to_row_id[report_id]
                for report_id in hand_kept_act_link.report_ids
            ],
            hand_kept_act_link.reason,
        )
        for hand_kept_act_link in hand_kept_act_links
    ]
