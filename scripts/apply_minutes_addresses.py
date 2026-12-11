import argparse
from datetime import date
from pathlib import Path

from sqlmodel import Session

from crud.minutes import CRUDMinutes
from database.init import engine
from database.minutes import Minutes
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import vacuum_analyze_written_tables
from schemas.minutes_address_plan import MinutesAddressPlan, PlannedMinutesAddress
from settings import settings
from utils.data_files import get_minutes_file_addresses
from utils.write_target import validate_can_write

_LIST_SEPARATOR = ", "


def _get_plan(session: Session) -> MinutesAddressPlan:
    minutes_file_addresses = get_minutes_file_addresses()
    sitting_date_to_minutes = {
        minutes.sitting_date: minutes
        for minutes in CRUDMinutes(session).get_by_sitting_dates(
            [
                minutes_file_address.sitting_date
                for minutes_file_address in minutes_file_addresses
            ]
        )
    }
    moves: list[PlannedMinutesAddress] = []
    already_moved_count = 0
    not_stored_dates: list[date] = []
    differing_dates: list[date] = []
    for minutes_file_address in minutes_file_addresses:
        sitting_date = minutes_file_address.sitting_date
        minutes = sitting_date_to_minutes.get(sitting_date)
        if minutes is None or minutes.id is None:
            not_stored_dates.append(sitting_date)
            continue
        if minutes.file_url == minutes_file_address.file_url:
            already_moved_count += 1
            continue
        if minutes.file_url != minutes_file_address.replaced_file_url:
            differing_dates.append(sitting_date)
            continue
        # NOTE: a row whose file was never fetched has no size to disagree with
        if (
            minutes.size_bytes is not None
            and minutes.size_bytes != minutes_file_address.size_bytes
        ):
            differing_dates.append(sitting_date)
            continue
        moves.append(
            PlannedMinutesAddress(
                minutes_id=minutes.id,
                sitting_date=sitting_date,
                replaced_file_url=minutes_file_address.replaced_file_url,
                file_url=minutes_file_address.file_url,
            )
        )
    return MinutesAddressPlan(
        moves=moves,
        already_moved_count=already_moved_count,
        not_stored_dates=not_stored_dates,
        differing_dates=differing_dates,
    )


def _log_plan(plan: MinutesAddressPlan) -> None:
    logger.info(
        f"Minutes addresses: {len(plan.moves):,} to move, {plan.already_moved_count:,} already moved, {len(plan.not_stored_dates):,} with no stored row, {len(plan.differing_dates):,} differing"
    )
    if plan.differing_dates:
        logger.info(
            f"Differing, left as stored: {_LIST_SEPARATOR.join(sitting_date.isoformat() for sitting_date in plan.differing_dates)}"
        )


def _validate_can_commit_minutes_addresses(
    session: Session, plan: MinutesAddressPlan
) -> None:
    session.expire_all()
    stored_plan = _get_plan(session)
    if stored_plan.moves:
        raise HansardWriteCheckError(
            f"{len(stored_plan.moves)} minutes rows still hold the replaced address"
        )
    if stored_plan.already_moved_count != plan.already_moved_count + len(plan.moves):
        raise HansardWriteCheckError(
            f"{stored_plan.already_moved_count} minutes rows hold their new address, expected {plan.already_moved_count + len(plan.moves)}"
        )


def apply_minutes_addresses(plan_path: Path, is_commit: bool) -> None:
    if not is_commit:
        with Session(engine) as session:
            plan = _get_plan(session)
        _log_plan(plan)
        plan_path.write_text(plan.model_dump_json(indent=1))
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = MinutesAddressPlan.model_validate_json(plan_path.read_text())
    with Session(engine) as session:
        plan = _get_plan(session)
        if plan != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(plan)
        for move in plan.moves:
            CRUDMinutes(session).set_file_url_by_id_and_file_url(
                move.minutes_id, move.replaced_file_url, move.file_url
            )
        _validate_can_commit_minutes_addresses(session, plan)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(session, [str(Minutes.__tablename__)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Move stored minutes file addresses to the ones data/minutes_file_addresses.json gives, checked against a reviewed plan"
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
        help="check the plan is unchanged, then update the file address of each row it lists",
    )
    arguments = parser.parse_args()
    apply_minutes_addresses(arguments.plan_file, arguments.commit)
