from sqlmodel import Session

from crud.act import CRUDAct
from crud.act_history_entry import CRUDActHistoryEntry
from crud.bill_report import CRUDBillReport
from crud.repealed_act_entry import CRUDRepealedActEntry
from database.act import Act, ActHistoryEntry
from exceptions import HansardWriteCheckError
from schemas.restored_act import RestoredAct
from schemas.restored_act_plan import PlannedRestoredActEntry, RestoredActPlan
from services.restored_act import get_restored_act_plan


def get_stored_restored_act_plan(
    session: Session, restored_acts: list[RestoredAct]
) -> RestoredActPlan:
    return get_restored_act_plan(
        restored_acts,
        CRUDAct(session).get_rows(),
        CRUDRepealedActEntry(session).get_rows(),
        CRUDBillReport(session).get_sitting_date_report_type_rows(),
    )


def _validate_can_commit_restored_acts(
    session: Session, plan: RestoredActPlan, sso_code_to_act_id: dict[str, int]
) -> None:
    act_id_to_stored_entries: dict[int, list[PlannedRestoredActEntry]] = {}
    for entry_row in CRUDActHistoryEntry(session).get_rows():
        act_id_to_stored_entries.setdefault(entry_row.act_id, []).append(
            PlannedRestoredActEntry.model_validate(entry_row, from_attributes=True)
        )
    for planned_act in plan.acts:
        stored_entries = act_id_to_stored_entries.get(
            sso_code_to_act_id[planned_act.sso_code], []
        )
        if stored_entries != planned_act.entries:
            raise HansardWriteCheckError(
                f"{planned_act.sso_code}: {len(stored_entries)} stored entries differ from the {len(planned_act.entries)} planned"
            )


def write_restored_act_plan(session: Session, plan: RestoredActPlan) -> None:
    CRUDAct(session).add_many(
        [
            Act(
                sso_code=planned_act.sso_code,
                title=planned_act.title,
                repealed_act_entry_id=planned_act.repealed_act_entry_id,
            )
            for planned_act in plan.acts
        ]
    )
    sso_code_to_act_id = {
        act_row.sso_code: act_row.id for act_row in CRUDAct(session).get_rows()
    }
    CRUDActHistoryEntry(session).add_many(
        [
            ActHistoryEntry(
                **planned_entry.model_dump(),
                act_id=sso_code_to_act_id[planned_act.sso_code],
            )
            for planned_act in plan.acts
            for planned_entry in planned_act.entries
        ]
    )
    _validate_can_commit_restored_acts(session, plan, sso_code_to_act_id)
