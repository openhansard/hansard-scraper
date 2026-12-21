from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Optional

from sqlmodel import Session

from crud.act import CRUDAct
from crud.act_history_entry import ActHistoryEntryRow, CRUDActHistoryEntry
from crud.acts_supplement_entry import ActsSupplementEntryRow, CRUDActsSupplementEntry
from crud.bill import BillRow, CRUDBill
from crud.bill_assent import CRUDBillAssent
from crud.bill_key import CRUDBillKey
from crud.bill_report import CRUDBillReport
from crud.bills_supplement_entry import CRUDBillsSupplementEntry
from crud.repealed_act_entry import CRUDRepealedActEntry
from crud.report import CRUDReport
from crud.select_committee_report_bill import CRUDSelectCommitteeReportBill
from crud.speech import CRUDSpeech
from database.bill import BillReport
from enums import (
    ActHistoryEntryKind,
    BillReportRole,
    EgazetteSupplementKind,
)
from exceptions import HansardHandKeptEntryError, HansardWriteCheckError
from populate.act_links import (
    BillGroupingContext,
    get_bill_grouping_context,
    get_budget_report_bill_indexes,
)
from populate.hand_kept_reports import get_report_id_to_row_id
from schemas.bill_fix_plan import BillFixPlan, PlannedBillFix, PlannedBillRetirement
from schemas.bill_title_correction import BillTitleCorrection
from schemas.hand_kept_bill import HandKeptBill
from schemas.hand_kept_budget_debate import HandKeptBudgetDebate
from schemas.hand_kept_passed_bill import HandKeptPassedBill
from services.bill import (
    NOT_THIRD_READING_PATTERNS,
    THIRD_READING_PATTERN,
    THIRD_READING_PHRASE,
    BillGroup,
    PrintedBillNumber,
    build_acts_supplement_act_number_candidate,
    build_egazette_supplement_bill_number,
    build_listing_supplement_bill_number,
    build_repealed_acts_listing_candidate,
    fix_bill_groups,
    get_single_supply_bill_index,
)
from services.hand_kept_report import (
    build_report_id_to_row_id,
    resolve_bill_title_corrections,
    resolve_hand_kept_bills,
)
from utils.act_link_update import BillUpdate
from utils.title_key import get_bill_title_key

_COMPARED_BILL_FIELDS = (
    "title",
    "title_key",
    "first_sitting_date",
    "last_sitting_date",
    "is_passed",
    "bill_number",
    "bill_number_source",
    "bill_class",
    "act_number",
    "act_number_source",
    "repealed_act_url",
    "repealed_act_url_source",
    "bill_text_url",
)


@dataclass(frozen=True)
class _StoredBillMerge:
    survivor_bill_id: int
    retired_bill_ids: list[int]


@dataclass(frozen=True)
class _HandKeptPassedBillInputs:
    report_id_to_row_id: dict[str, int]
    stored_bill_id_to_bill_index: dict[int, int]
    act_id_to_sso_code: dict[int, str]
    act_history_entry_rows: list[ActHistoryEntryRow]
    acts_supplement_entry_rows: list[ActsSupplementEntryRow]


def _get_changed_field_names(
    stored_bill_row: BillRow, planned_values: BillGroup | PlannedBillFix
) -> list[str]:
    return [
        field_name
        for field_name in _COMPARED_BILL_FIELDS
        if getattr(stored_bill_row, field_name) != getattr(planned_values, field_name)
    ]


def _is_linkable_entry(entry_row: ActHistoryEntryRow) -> bool:
    return entry_row.kind in (ActHistoryEntryKind.ACT, ActHistoryEntryKind.ORDINANCE)


def _get_budget_third_reading_bill_indexes(
    session: Session, context: BillGroupingContext
) -> frozenset[int]:
    report_id_to_bill_indexes = get_budget_report_bill_indexes(context)
    third_reading_report_ids = CRUDSpeech(
        session
    ).get_report_ids_by_report_ids_and_transcript_ilike_and_transcript_regex_and_transcript_not_regexes(
        list(report_id_to_bill_indexes),
        THIRD_READING_PHRASE,
        THIRD_READING_PATTERN,
        NOT_THIRD_READING_PATTERNS,
    )
    bill_indexes = [
        get_single_supply_bill_index(report_id_to_bill_indexes[report_id])
        for report_id in third_reading_report_ids
    ]
    return frozenset(
        bill_index for bill_index in bill_indexes if bill_index is not None
    )


def _validate_can_pass_by_printed_line(
    session: Session,
    hand_kept_passed_bill: HandKeptPassedBill,
    report_id_to_row_id: dict[str, int],
) -> None:
    if (
        hand_kept_passed_bill.third_reading_report_id is None
        or hand_kept_passed_bill.printed_line is None
    ):
        return
    speech_rows = CRUDSpeech(session).get_rows_by_report_ids(
        [report_id_to_row_id[hand_kept_passed_bill.third_reading_report_id]]
    )
    if not any(
        hand_kept_passed_bill.printed_line in speech_row.transcript
        for speech_row in speech_rows
    ):
        raise HansardHandKeptEntryError(
            f"hand_kept_passed_bills.json: report {hand_kept_passed_bill.third_reading_report_id} "
            f"does not print {hand_kept_passed_bill.printed_line!r}"
        )


def _validate_can_pass_by_history_entry(
    hand_kept_passed_bill: HandKeptPassedBill,
    bill_index: int,
    inputs: _HandKeptPassedBillInputs,
) -> None:
    if hand_kept_passed_bill.sso_code is None:
        return
    entry_rows = [
        entry_row
        for entry_row in inputs.act_history_entry_rows
        if inputs.act_id_to_sso_code[entry_row.act_id] == hand_kept_passed_bill.sso_code
        and entry_row.ordinal == hand_kept_passed_bill.ordinal
        and entry_row.third_reading_date is not None
        and entry_row.bill_id is not None
        and inputs.stored_bill_id_to_bill_index.get(entry_row.bill_id) == bill_index
    ]
    if not entry_rows:
        raise HansardHandKeptEntryError(
            f"hand_kept_passed_bills.json: {hand_kept_passed_bill.sso_code} entry "
            f"{hand_kept_passed_bill.ordinal} prints no third reading of "
            f"{hand_kept_passed_bill.title!r}"
        )


def _validate_can_pass_by_act_number(
    hand_kept_passed_bill: HandKeptPassedBill,
    bill_group: BillGroup,
    inputs: _HandKeptPassedBillInputs,
) -> None:
    if hand_kept_passed_bill.act_number is None:
        return
    if not any(
        entry_row.act_number == hand_kept_passed_bill.act_number
        and get_bill_title_key(entry_row.printed_title) == bill_group.title_key
        for entry_row in inputs.acts_supplement_entry_rows
    ):
        raise HansardHandKeptEntryError(
            f"hand_kept_passed_bills.json: the Acts Supplement prints no Act "
            f"{hand_kept_passed_bill.act_number} of {hand_kept_passed_bill.title!r}"
        )


def _get_hand_kept_passed_bill_index(
    session: Session,
    context: BillGroupingContext,
    hand_kept_passed_bill: HandKeptPassedBill,
    inputs: _HandKeptPassedBillInputs,
) -> int:
    report_row_id = inputs.report_id_to_row_id[hand_kept_passed_bill.report_id]
    bill_indexes = [
        bill_index
        for bill_index, bill_group in enumerate(context.bill_grouping.bill_groups)
        if report_row_id in bill_group.report_ids
    ]
    if len(bill_indexes) != 1:
        raise HansardHandKeptEntryError(
            f"hand_kept_passed_bills.json: report {hand_kept_passed_bill.report_id} "
            "is in no bill"
        )
    bill_group = context.bill_grouping.bill_groups[bill_indexes[0]]
    if bill_group.title != hand_kept_passed_bill.title:
        raise HansardHandKeptEntryError(
            f"hand_kept_passed_bills.json: report {hand_kept_passed_bill.report_id} "
            f"is in the bill {bill_group.title!r}, not {hand_kept_passed_bill.title!r}"
        )
    if bill_group.is_passed:
        raise HansardHandKeptEntryError(
            f"hand_kept_passed_bills.json: a rule already passes {bill_group.title!r}; "
            "remove its entry"
        )
    _validate_can_pass_by_printed_line(
        session, hand_kept_passed_bill, inputs.report_id_to_row_id
    )
    _validate_can_pass_by_history_entry(hand_kept_passed_bill, bill_indexes[0], inputs)
    _validate_can_pass_by_act_number(hand_kept_passed_bill, bill_group, inputs)
    return bill_indexes[0]


def get_hand_kept_passed_bill_indexes(
    session: Session,
    context: BillGroupingContext,
    hand_kept_passed_bills: list[HandKeptPassedBill],
    stored_bill_id_to_bill_index: dict[int, int],
) -> frozenset[int]:
    cited_report_ids = sorted(
        {
            hand_kept_passed_bill.report_id
            for hand_kept_passed_bill in hand_kept_passed_bills
        }
        | {
            hand_kept_passed_bill.third_reading_report_id
            for hand_kept_passed_bill in hand_kept_passed_bills
            if hand_kept_passed_bill.third_reading_report_id is not None
        }
    )
    inputs = _HandKeptPassedBillInputs(
        build_report_id_to_row_id(
            cited_report_ids, CRUDReport(session).get_by_report_ids(cited_report_ids)
        ),
        stored_bill_id_to_bill_index,
        {act_row.id: act_row.sso_code for act_row in CRUDAct(session).get_rows()},
        CRUDActHistoryEntry(session).get_rows(),
        CRUDActsSupplementEntry(session).get_rows(),
    )
    return frozenset(
        _get_hand_kept_passed_bill_index(
            session, context, hand_kept_passed_bill, inputs
        )
        for hand_kept_passed_bill in hand_kept_passed_bills
    )


def get_fixed_bill_grouping_context(
    session: Session,
    context: BillGroupingContext,
    hand_kept_passed_bills: list[HandKeptPassedBill],
    stored_bill_id_to_bill_index: dict[int, int],
) -> BillGroupingContext:
    egazette_bill_numbers = [
        build_egazette_supplement_bill_number(
            egazette_supplement_row.printed_title,
            egazette_supplement_row.bill_number,
            egazette_supplement_row.url,
        )
        for egazette_supplement_row in context.egazette_supplement_rows
        if egazette_supplement_row.supplement_kind == EgazetteSupplementKind.BILLS
    ]
    fixed_bill_groups = fix_bill_groups(
        context.bill_grouping.bill_groups,
        _get_budget_third_reading_bill_indexes(session, context)
        | get_hand_kept_passed_bill_indexes(
            session, context, hand_kept_passed_bills, stored_bill_id_to_bill_index
        ),
        [
            PrintedBillNumber(
                stored_bill_id_to_bill_index[entry_row.bill_id],
                entry_row.printed_bill_number,
            )
            for entry_row in CRUDActHistoryEntry(session).get_rows()
            if _is_linkable_entry(entry_row)
            and entry_row.printed_bill_number is not None
            and entry_row.bill_id in stored_bill_id_to_bill_index
        ],
        [
            build_listing_supplement_bill_number(
                entry_row.printed_title, entry_row.bill_number, entry_row.link
            )
            for entry_row in CRUDBillsSupplementEntry(session).get_rows()
        ],
        egazette_bill_numbers,
        [
            build_acts_supplement_act_number_candidate(
                entry_row.printed_title,
                entry_row.act_number,
                entry_row.publication_date,
            )
            for entry_row in CRUDActsSupplementEntry(session).get_rows()
        ],
        [
            build_repealed_acts_listing_candidate(
                entry_row.printed_title,
                entry_row.sso_code,
                entry_row.enactment_year,
                entry_row.repeal_date,
                entry_row.link,
            )
            for entry_row in CRUDRepealedActEntry(session).get_rows()
            if entry_row.enactment_year is not None
        ],
    )
    return replace(
        context,
        bill_grouping=replace(context.bill_grouping, bill_groups=fixed_bill_groups),
    )


def _get_stored_bill_id_to_report_ids(session: Session) -> dict[int, list[int]]:
    stored_bill_id_to_report_ids: defaultdict[int, list[int]] = defaultdict(list)
    for bill_report_row in CRUDBillReport(session).get_rows():
        if bill_report_row.role != BillReportRole.READING:
            continue
        stored_bill_id_to_report_ids[bill_report_row.bill_id].append(
            bill_report_row.report_id
        )
    return stored_bill_id_to_report_ids


def _get_joined_stored_bill_id(
    report_ids: list[int],
    stored_bill_id_to_report_ids: dict[int, list[int]],
    report_id_to_stored_bill_id: dict[int, int],
) -> Optional[int]:
    stored_bill_ids = {
        report_id_to_stored_bill_id[report_id]
        for report_id in report_ids
        if report_id in report_id_to_stored_bill_id
    }
    if len(stored_bill_ids) != 1:
        return None
    stored_bill_id = next(iter(stored_bill_ids))
    if not set(stored_bill_id_to_report_ids[stored_bill_id]) <= set(report_ids):
        return None
    return stored_bill_id


def _get_stored_bill_merge(
    report_ids: list[int],
    stored_bill_id_to_report_ids: dict[int, list[int]],
    report_id_to_stored_bill_id: dict[int, int],
    pointed_bill_ids: frozenset[int],
) -> Optional[_StoredBillMerge]:
    first_report_bill_id = report_id_to_stored_bill_id.get(report_ids[0])
    if first_report_bill_id is None:
        return None
    stored_bill_ids = {
        report_id_to_stored_bill_id[report_id]
        for report_id in report_ids
        if report_id in report_id_to_stored_bill_id
    }
    if any(
        not set(stored_bill_id_to_report_ids[stored_bill_id]) <= set(report_ids)
        for stored_bill_id in stored_bill_ids
    ):
        return None
    # NOTE: the one stored bill other rows point at survives, so those rows keep their bill; with two or more pointed at, the others' retirement is refused
    pointed_stored_bill_ids = stored_bill_ids & pointed_bill_ids
    survivor_bill_id = (
        next(iter(pointed_stored_bill_ids))
        if len(pointed_stored_bill_ids) == 1
        else first_report_bill_id
    )
    return _StoredBillMerge(
        survivor_bill_id, sorted(stored_bill_ids - {survivor_bill_id})
    )


def _get_left_out_retirements(
    context: BillGroupingContext,
    stored_bill_id_to_report_ids: dict[int, list[int]],
    placed_or_retired_bill_ids: set[int],
) -> list[PlannedBillRetirement]:
    left_out_report_ids = {
        report_id
        for left_out_bill in context.bill_grouping.left_out_bills
        for report_id in left_out_bill.report_ids
    }
    return [
        PlannedBillRetirement(
            bill_id=stored_bill_id, into_bill_id=None, report_ids=report_ids
        )
        for stored_bill_id, report_ids in stored_bill_id_to_report_ids.items()
        if stored_bill_id not in placed_or_retired_bill_ids
        and set(report_ids) <= left_out_report_ids
    ]


def _get_table_to_pointed_bill_ids(
    session: Session, context: BillGroupingContext
) -> dict[str, frozenset[int]]:
    return {
        "act": frozenset(
            act_row.bill_id
            for act_row in CRUDAct(session).get_rows()
            if act_row.bill_id is not None
        ),
        "acthistoryentry": frozenset(
            entry_row.bill_id
            for entry_row in CRUDActHistoryEntry(session).get_rows()
            if entry_row.bill_id is not None
        ),
        "bill_assent": frozenset(
            bill_assent_row.bill_id
            for bill_assent_row in CRUDBillAssent(session).get_rows()
        ),
        "egazettesupplement": frozenset(
            egazette_supplement_row.bill_id
            for egazette_supplement_row in context.egazette_supplement_rows
            if egazette_supplement_row.bill_id is not None
        ),
        "select_committee_report_bill": frozenset(
            select_committee_report_bill_row.bill_id
            for select_committee_report_bill_row in CRUDSelectCommitteeReportBill(
                session
            ).get_rows()
        ),
        "billreport": frozenset(
            bill_report_row.bill_id
            for bill_report_row in CRUDBillReport(session).get_rows()
            if bill_report_row.role != BillReportRole.READING
        ),
        "bill": frozenset(
            passed_bill_id_row.passed_bill_id
            for passed_bill_id_row in CRUDBill(session).get_passed_bill_id_rows()
            if passed_bill_id_row.passed_bill_id is not None
        ),
    }


def _get_repeated_select_committee_bill_ids(
    session: Session, planned_retirements: list[PlannedBillRetirement]
) -> frozenset[int]:
    bill_id_to_select_committee_report_ids: dict[int, set[int]] = defaultdict(set)
    for select_committee_report_bill_row in CRUDSelectCommitteeReportBill(
        session
    ).get_rows():
        bill_id_to_select_committee_report_ids[
            select_committee_report_bill_row.bill_id
        ].add(select_committee_report_bill_row.select_committee_report_id)
    return frozenset(
        planned_retirement.bill_id
        for planned_retirement in planned_retirements
        if planned_retirement.into_bill_id is not None
        and bill_id_to_select_committee_report_ids[planned_retirement.bill_id]
        <= bill_id_to_select_committee_report_ids[planned_retirement.into_bill_id]
    )


def _validate_can_retire_bills(
    session: Session,
    table_to_pointed_bill_ids: dict[str, frozenset[int]],
    planned_retirements: list[PlannedBillRetirement],
) -> None:
    # NOTE: a link the surviving bill also holds is not lost with the retired one, so it doesn't stop the retirement
    table_to_blocking_bill_ids = {
        **table_to_pointed_bill_ids,
        "select_committee_report_bill": table_to_pointed_bill_ids[
            "select_committee_report_bill"
        ]
        - _get_repeated_select_committee_bill_ids(session, planned_retirements),
    }
    for planned_retirement in planned_retirements:
        pointing_tables = [
            table
            for table, blocking_bill_ids in table_to_blocking_bill_ids.items()
            if planned_retirement.bill_id in blocking_bill_ids
        ]
        if pointing_tables:
            raise HansardWriteCheckError(
                f"Bill {planned_retirement.bill_id} cannot be retired, rows of {', '.join(pointing_tables)} point at it"
            )


def _build_planned_bill_fix(
    stored_bill_row: BillRow,
    stored_report_ids: list[int],
    bill_group: BillGroup,
) -> PlannedBillFix:
    return PlannedBillFix(
        bill_id=stored_bill_row.id,
        title=bill_group.title,
        title_key=bill_group.title_key,
        report_ids=bill_group.report_ids,
        added_report_ids=[
            report_id
            for report_id in bill_group.report_ids
            if report_id not in stored_report_ids
        ],
        changed_fields=_get_changed_field_names(stored_bill_row, bill_group),
        first_sitting_date=bill_group.first_sitting_date,
        last_sitting_date=bill_group.last_sitting_date,
        is_passed=bill_group.is_passed,
        bill_number=bill_group.bill_number,
        bill_number_source=bill_group.bill_number_source,
        bill_class=bill_group.bill_class,
        act_number=bill_group.act_number,
        act_number_source=bill_group.act_number_source,
        repealed_act_url=bill_group.repealed_act_url,
        repealed_act_url_source=bill_group.repealed_act_url_source,
        bill_text_url=bill_group.bill_text_url,
    )


def get_bill_fix_plan(
    session: Session,
    bill_title_corrections: list[BillTitleCorrection],
    hand_kept_bills: list[HandKeptBill],
    hand_kept_budget_debates: list[HandKeptBudgetDebate],
    hand_kept_passed_bills: list[HandKeptPassedBill],
) -> BillFixPlan:
    report_id_to_row_id = get_report_id_to_row_id(
        session, bill_title_corrections, hand_kept_bills, []
    )
    context = get_bill_grouping_context(
        session,
        resolve_bill_title_corrections(bill_title_corrections, report_id_to_row_id),
        resolve_hand_kept_bills(hand_kept_bills, report_id_to_row_id),
        hand_kept_budget_debates,
    )
    stored_bill_id_to_report_ids = _get_stored_bill_id_to_report_ids(session)
    report_id_to_stored_bill_id = {
        report_id: stored_bill_id
        for stored_bill_id, report_ids in stored_bill_id_to_report_ids.items()
        for report_id in report_ids
    }
    table_to_pointed_bill_ids = _get_table_to_pointed_bill_ids(session, context)
    pointed_bill_ids = frozenset().union(*table_to_pointed_bill_ids.values())
    stored_bill_id_to_bill_index: dict[int, int] = {}
    regrouped_report_ids: list[list[int]] = []
    planned_retirements: list[PlannedBillRetirement] = []
    for bill_index, bill_group in enumerate(context.bill_grouping.bill_groups):
        stored_bill_id = _get_joined_stored_bill_id(
            bill_group.report_ids,
            stored_bill_id_to_report_ids,
            report_id_to_stored_bill_id,
        )
        if stored_bill_id is not None:
            stored_bill_id_to_bill_index[stored_bill_id] = bill_index
            continue
        stored_bill_merge = _get_stored_bill_merge(
            bill_group.report_ids,
            stored_bill_id_to_report_ids,
            report_id_to_stored_bill_id,
            pointed_bill_ids,
        )
        if stored_bill_merge is None:
            regrouped_report_ids.append(bill_group.report_ids)
            continue
        stored_bill_id_to_bill_index[stored_bill_merge.survivor_bill_id] = bill_index
        planned_retirements.extend(
            PlannedBillRetirement(
                bill_id=retired_bill_id,
                into_bill_id=stored_bill_merge.survivor_bill_id,
                report_ids=stored_bill_id_to_report_ids[retired_bill_id],
            )
            for retired_bill_id in stored_bill_merge.retired_bill_ids
        )
    planned_retirements.extend(
        _get_left_out_retirements(
            context,
            stored_bill_id_to_report_ids,
            set(stored_bill_id_to_bill_index)
            | {
                planned_retirement.bill_id for planned_retirement in planned_retirements
            },
        )
    )
    _validate_can_retire_bills(session, table_to_pointed_bill_ids, planned_retirements)
    fixed_context = get_fixed_bill_grouping_context(
        session, context, hand_kept_passed_bills, stored_bill_id_to_bill_index
    )
    bill_groups = fixed_context.bill_grouping.bill_groups
    planned_bill_fixes = [
        _build_planned_bill_fix(
            stored_bill_row,
            stored_bill_id_to_report_ids[stored_bill_row.id],
            bill_groups[stored_bill_id_to_bill_index[stored_bill_row.id]],
        )
        for stored_bill_row in CRUDBill(session).get_rows()
        if stored_bill_row.id in stored_bill_id_to_bill_index
    ]
    return BillFixPlan(
        bill_fixes=[
            planned_bill_fix
            for planned_bill_fix in planned_bill_fixes
            if planned_bill_fix.changed_fields or planned_bill_fix.added_report_ids
        ],
        retired_bills=planned_retirements,
        regrouped_report_ids=regrouped_report_ids,
        unmatched_stored_bill_ids=sorted(
            set(stored_bill_id_to_report_ids)
            - set(stored_bill_id_to_bill_index)
            - {planned_retirement.bill_id for planned_retirement in planned_retirements}
        ),
    )


def _validate_can_write_bill_fix_plan(plan: BillFixPlan) -> None:
    if plan.regrouped_report_ids:
        raise HansardWriteCheckError(
            f"{len(plan.regrouped_report_ids)} planned bills regroup stored reports; "
            "run apply_act_links instead"
        )
    if plan.unmatched_stored_bill_ids:
        raise HansardWriteCheckError(
            f"{len(plan.unmatched_stored_bill_ids)} stored bills match no planned bill; "
            "run apply_act_links instead"
        )


def _validate_can_commit_bill_fix_plan(session: Session, plan: BillFixPlan) -> None:
    bill_id_to_stored_bill_row = {
        stored_bill_row.id: stored_bill_row
        for stored_bill_row in CRUDBill(session).get_rows()
    }
    stored_bill_id_to_report_ids = _get_stored_bill_id_to_report_ids(session)
    for planned_retirement in plan.retired_bills:
        if planned_retirement.bill_id in bill_id_to_stored_bill_row:
            raise HansardWriteCheckError(
                f"Bill {planned_retirement.bill_id}: still stored after its retirement"
            )
    for planned_bill_fix in plan.bill_fixes:
        changed_field_names = _get_changed_field_names(
            bill_id_to_stored_bill_row[planned_bill_fix.bill_id], planned_bill_fix
        )
        if changed_field_names:
            raise HansardWriteCheckError(
                f"Bill {planned_bill_fix.bill_id}: stored {changed_field_names} differ from the plan"
            )
        stored_report_ids = stored_bill_id_to_report_ids[planned_bill_fix.bill_id]
        # NOTE: a joined bill's rows were rewritten in plan order, which apply_act_links matches on
        is_report_set_written = (
            stored_report_ids == planned_bill_fix.report_ids
            if planned_bill_fix.added_report_ids
            else set(stored_report_ids) == set(planned_bill_fix.report_ids)
        )
        if not is_report_set_written:
            raise HansardWriteCheckError(
                f"Bill {planned_bill_fix.bill_id}: stored reports {stored_report_ids}, "
                f"the plan has {planned_bill_fix.report_ids}"
            )


def write_bill_fix_plan(session: Session, plan: BillFixPlan) -> None:
    _validate_can_write_bill_fix_plan(plan)
    retired_bill_ids = [
        planned_retirement.bill_id for planned_retirement in plan.retired_bills
    ]
    CRUDBillKey(session).delete_by_bill_ids(retired_bill_ids)
    CRUDBillReport(session).delete_by_bill_ids(retired_bill_ids)
    CRUDSelectCommitteeReportBill(session).delete_by_bill_ids(retired_bill_ids)
    joined_bill_ids = {
        planned_bill_fix.bill_id
        for planned_bill_fix in plan.bill_fixes
        if planned_bill_fix.added_report_ids
    }
    CRUDBillReport(session).delete_by_ids(
        [
            bill_report_row.id
            for bill_report_row in CRUDBillReport(session).get_rows()
            if bill_report_row.bill_id in joined_bill_ids
            and bill_report_row.role == BillReportRole.READING
        ]
    )
    CRUDBillReport(session).add_many(
        [
            BillReport(
                bill_id=planned_bill_fix.bill_id,
                report_id=report_id,
                role=BillReportRole.READING,
            )
            for planned_bill_fix in plan.bill_fixes
            if planned_bill_fix.bill_id in joined_bill_ids
            for report_id in planned_bill_fix.report_ids
        ]
    )
    CRUDBill(session).update_many(
        [
            BillUpdate(
                id=planned_bill_fix.bill_id,
                title=planned_bill_fix.title,
                title_key=planned_bill_fix.title_key,
                first_sitting_date=planned_bill_fix.first_sitting_date,
                last_sitting_date=planned_bill_fix.last_sitting_date,
                is_passed=planned_bill_fix.is_passed,
                bill_number=planned_bill_fix.bill_number,
                bill_number_source=planned_bill_fix.bill_number_source,
                bill_class=planned_bill_fix.bill_class,
                act_number=planned_bill_fix.act_number,
                act_number_source=planned_bill_fix.act_number_source,
                repealed_act_url=planned_bill_fix.repealed_act_url,
                repealed_act_url_source=planned_bill_fix.repealed_act_url_source,
                bill_text_url=planned_bill_fix.bill_text_url,
            )
            for planned_bill_fix in plan.bill_fixes
        ]
    )
    CRUDBill(session).delete_by_ids(retired_bill_ids)
    _validate_can_commit_bill_fix_plan(session, plan)
