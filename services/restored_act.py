from typing import Optional

from crud.act import ActRow
from crud.bill_report import BillReportSittingDateReportTypeRow
from crud.repealed_act_entry import RepealedActEntryRow
from exceptions import HansardHandKeptEntryError
from schemas.restored_act import RestoredAct, RestoredActEntry
from schemas.restored_act_plan import (
    PlannedRestoredAct,
    PlannedRestoredActEntry,
    RestoredActPlan,
)
from services.bill import get_repealed_act_title


def _get_bill_id(
    sso_code: str,
    entry: RestoredActEntry,
    sprs_report_id_to_bill_ids: dict[str, set[int]],
) -> Optional[int]:
    if (entry.bill_link_source is None) != (not entry.bill_report_ids):
        raise HansardHandKeptEntryError(
            f"restored_acts.json: {sso_code} entry {entry.ordinal} must have both a link source and reports, or neither"
        )
    if not entry.bill_report_ids:
        return None
    report_bill_ids = [
        sprs_report_id_to_bill_ids.get(report_id, set())
        for report_id in entry.bill_report_ids
    ]
    bill_ids = set.union(*report_bill_ids)
    if len(bill_ids) != 1 or not all(report_bill_ids):
        raise HansardHandKeptEntryError(
            f"restored_acts.json: {sso_code} entry {entry.ordinal} lists reports that {len(bill_ids)} Bills hold, "
            f"{sum(not ids for ids in report_bill_ids)} of them held by no Bill"
        )
    return bill_ids.pop()


def _get_repealed_act_entry_id(
    restored_act: RestoredAct,
    sso_code_to_repealed_act_entry: dict[str, RepealedActEntryRow],
) -> int:
    repealed_act_entry = sso_code_to_repealed_act_entry.get(restored_act.sso_code)
    if repealed_act_entry is None:
        raise HansardHandKeptEntryError(
            f"restored_acts.json: the repealed Acts listing does not hold {restored_act.sso_code}"
        )
    listed_title = get_repealed_act_title(repealed_act_entry.printed_title)
    if listed_title != restored_act.title:
        raise HansardHandKeptEntryError(
            f"restored_acts.json: {restored_act.sso_code} is {restored_act.title!r}, the listing prints {listed_title!r}"
        )
    return repealed_act_entry.id


def get_restored_act_plan(
    restored_acts: list[RestoredAct],
    act_rows: list[ActRow],
    repealed_act_entry_rows: list[RepealedActEntryRow],
    bill_report_rows: list[BillReportSittingDateReportTypeRow],
) -> RestoredActPlan:
    stored_sso_codes = {act_row.sso_code for act_row in act_rows}
    sso_code_to_repealed_act_entry = {
        repealed_act_entry_row.sso_code: repealed_act_entry_row
        for repealed_act_entry_row in repealed_act_entry_rows
    }
    sprs_report_id_to_bill_ids: dict[str, set[int]] = {}
    for bill_report_row in bill_report_rows:
        sprs_report_id_to_bill_ids.setdefault(
            bill_report_row.sprs_report_id, set()
        ).add(bill_report_row.bill_id)
    return RestoredActPlan(
        acts=[
            PlannedRestoredAct(
                sso_code=restored_act.sso_code,
                title=restored_act.title,
                repealed_act_entry_id=_get_repealed_act_entry_id(
                    restored_act, sso_code_to_repealed_act_entry
                ),
                entries=[
                    PlannedRestoredActEntry(
                        **entry.model_dump(exclude={"bill_report_ids"}),
                        bill_id=_get_bill_id(
                            restored_act.sso_code, entry, sprs_report_id_to_bill_ids
                        ),
                    )
                    for entry in restored_act.entries
                ],
            )
            for restored_act in restored_acts
            if restored_act.sso_code not in stored_sso_codes
        ],
        stored_sso_codes=[
            restored_act.sso_code
            for restored_act in restored_acts
            if restored_act.sso_code in stored_sso_codes
        ],
    )
