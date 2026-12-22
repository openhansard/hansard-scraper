import argparse
from pathlib import Path

from sqlmodel import Session

import database.speech  # noqa: F401 registers Speech so the Report relationship resolves
from database.init import engine
from exceptions import HansardWriteCheckError
from logs import logger
from populate.restored_acts import (
    get_stored_restored_act_plan,
    write_restored_act_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from schemas.restored_act_plan import RestoredActPlan
from settings import settings
from utils.data_files import get_restored_acts
from utils.write_target import validate_can_write


def _log_plan(plan: RestoredActPlan) -> None:
    for planned_act in plan.acts:
        linked_count = sum(entry.bill_id is not None for entry in planned_act.entries)
        logger.info(
            f"{planned_act.sso_code}: {planned_act.title}, {len(planned_act.entries):,} entries, {linked_count:,} linked to a Bill"
        )
    logger.info(
        f"Plan: {len(plan.acts):,} Acts to restore, {len(plan.stored_sso_codes):,} already stored and left alone"
    )


def apply_restored_acts(plan_path: Path, is_commit: bool) -> None:
    if not is_commit:
        with Session(engine) as session:
            plan = get_stored_restored_act_plan(session, get_restored_acts())
        _log_plan(plan)
        plan_path.write_text(plan.model_dump_json(indent=1))
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = RestoredActPlan.model_validate_json(plan_path.read_text())
    with Session(engine) as session:
        plan = get_stored_restored_act_plan(session, get_restored_acts())
        if plan != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(plan)
        write_restored_act_plan(session, plan)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(session, ["act", "acthistoryentry"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Put back the Acts of data/restored_acts.json that the act table no longer holds, with their Legislative History and Bill links, each marked repealed by its row of the stored SSO Repealed Acts listing"
    )
    parser.add_argument(
        "--plan-file",
        type=Path,
        required=True,
        help="the plan file: written by a dry run, read by --commit",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="check the plan is unchanged, then insert the Acts it lists; an Act already stored is left alone",
    )
    arguments = parser.parse_args()
    apply_restored_acts(arguments.plan_file, arguments.commit)
