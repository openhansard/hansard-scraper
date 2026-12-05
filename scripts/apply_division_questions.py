import argparse
from collections import Counter
from pathlib import Path

from sqlmodel import Session

import database.speech  # noqa: F401 registers Speech so the Report relationship resolves
from crud.division import CRUDDivision
from database.division import Division
from database.init import engine
from exceptions import HansardWriteCheckError
from logs import logger
from populate.divisions import (
    get_division_question_plan,
    get_division_questions_to_update,
    write_division_question_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from schemas.division_question_plan import DivisionQuestionPlan
from settings import settings
from utils.row_counts import format_row_counts
from utils.sitting_dates import get_decade_label
from utils.write_target import validate_can_write

_LIST_SEPARATOR = ", "
_NONE_TEXT = "none"


def _log_plan(session: Session, plan: DivisionQuestionPlan) -> None:
    logger.info(
        f"Plan: {len(plan.division_questions):,} division questions, {len(plan.unmatched_division_ids):,} stored divisions the current parse does not match: {_LIST_SEPARATOR.join(str(division_id) for division_id in plan.unmatched_division_ids) or _NONE_TEXT}"
    )
    source_to_count = Counter(
        planned_division_question.question_source
        for planned_division_question in plan.division_questions
    )
    logger.info(f"Questions by source: {format_row_counts(source_to_count)}")
    division_id_to_decade = {
        division.id: get_decade_label(division.sitting_date)
        for division in CRUDDivision(session).get_by_ids(
            [
                planned_division_question.division_id
                for planned_division_question in plan.division_questions
            ]
        )
    }
    decade_and_source_to_count = Counter(
        (
            division_id_to_decade[planned_division_question.division_id],
            planned_division_question.question_source,
        )
        for planned_division_question in plan.division_questions
    )
    logger.info(
        f"Questions by decade and source: {_LIST_SEPARATOR.join(f'{decade} {source} {count:,}' for (decade, source), count in sorted(decade_and_source_to_count.items()))}"
    )
    referred_count = sum(
        planned_division_question.question_referred_text is not None
        for planned_division_question in plan.division_questions
    )
    logger.info(f"Questions with a referred motion: {referred_count:,}")
    logger.info(
        f"Against stored: {len(get_division_questions_to_update(session, plan)):,} to update"
    )


def apply_division_questions(
    division_ids: list[int], plan_path: Path, is_commit: bool
) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    with Session(engine) as session:
        plan = get_division_question_plan(session, division_ids)
        if is_commit:
            reviewed_plan = DivisionQuestionPlan.model_validate_json(
                plan_path.read_text()
            )
            if plan != reviewed_plan:
                raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(session, plan)
        if not is_commit:
            plan_path.write_text(plan.model_dump_json(indent=1))
            logger.info("Dry run: nothing written")
            return

        updated_count = write_division_question_plan(session, plan)
        session.commit()
        logger.info(f"Committed: {updated_count:,} divisions updated")
        vacuum_analyze_written_tables(session, [Division.__tablename__])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store the question each stored division decided, read from its report's speech rows, checked against a reviewed plan; updates only the question columns and never adds or deletes a division"
    )
    parser.add_argument(
        "--division-id",
        type=int,
        nargs="+",
        action="extend",
        default=[],
        help="only these divisions; without it every division with a report",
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
        help="check the plan is unchanged, then update the divisions whose stored question differs, check the stored questions against the plan, and commit",
    )
    arguments = parser.parse_args()
    apply_division_questions(
        arguments.division_id, arguments.plan_file, arguments.commit
    )
