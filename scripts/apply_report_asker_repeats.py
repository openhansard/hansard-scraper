import argparse

from sqlmodel import Session

from database.init import engine
from database.report_asker_repeat import ReportAskerRepeat
from logs import logger
from populate.report_asker_repeats import (
    ReportAskerRepeatPlan,
    get_report_asker_repeat_plan,
    write_report_asker_repeat_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from settings import settings
from utils.row_counts import format_row_counts
from utils.write_target import validate_can_write


def _log_plan(plan: ReportAskerRepeatPlan) -> None:
    logger.info(
        f"Plan: {len(plan.report_asker_repeats):,} report asker repeats for {plan.credit_count:,} credits of {plan.person_count:,} people;"
        f" by rule: {format_row_counts(plan.rule_to_row_count)};"
        f" by kind: {format_row_counts(plan.kind_to_row_count)}"
    )


def apply_report_asker_repeats(is_commit: bool) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    with Session(engine) as session:
        plan = get_report_asker_repeat_plan(session)
        _log_plan(plan)
        if not is_commit:
            logger.info("Dry run: nothing written")
            return

        write_report_asker_repeat_plan(session, plan)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(session, [ReportAskerRepeat.__tablename__])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Mark each parliamentary question credit that repeats a question another report holds, so the member's count includes it once"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="delete and rewrite every report_asker_repeat row, and check the stored count against the plan; without it the script only reports the plan",
    )
    arguments = parser.parse_args()
    apply_report_asker_repeats(arguments.commit)
