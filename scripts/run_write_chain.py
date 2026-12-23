import argparse
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlmodel import Session

from crud.refresh_run import CRUDRefreshRun
from database.init import engine
from database.refresh_run import RefreshRunStatus
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import (
    empty_report_search_masks,
    refresh_report_search_views,
)
from settings import settings
from utils.write_target import validate_can_write

_WRITE_MODULE_PATTERN = re.compile(r"scripts\.apply_[a-z0-9_]+")
_COMMIT_FLAG = "--commit"
_FOLLOW_ON_SEPARATOR = ";"


def _get_write_command(command: str) -> list[str]:
    tokens = shlex.split(command)
    if not tokens or not _WRITE_MODULE_PATTERN.fullmatch(tokens[0]):
        raise HansardWriteCheckError(
            f"Refusing to run {command!r}: the command must start with a scripts.apply_ module"
        )
    if not Path(*tokens[0].split(".")).with_suffix(".py").is_file():
        raise HansardWriteCheckError(f"Refusing to run {tokens[0]}: no such script")
    if _COMMIT_FLAG in tokens:
        raise HansardWriteCheckError(
            f"Refusing to run {command!r}: the chain adds {_COMMIT_FLAG} itself"
        )
    return tokens


def _run_write_command(tokens: list[str], is_commit: bool) -> None:
    arguments = [sys.executable, "-m", *tokens, *([_COMMIT_FLAG] if is_commit else [])]
    logger.info(f"Running: {shlex.join(arguments[2:])}")
    completed = subprocess.run(arguments, check=False)
    if completed.returncode != 0:
        raise HansardWriteCheckError(
            f"{tokens[0]} exited with {completed.returncode}; the chain stops here"
        )


def _validate_no_refresh_running() -> None:
    with Session(engine) as session:
        running_refreshes = CRUDRefreshRun(session).get_by_status_and_started_at_from(
            RefreshRunStatus.RUNNING, datetime(1970, 1, 1, tzinfo=timezone.utc)
        )
    if running_refreshes:
        raise HansardWriteCheckError(
            f"A refresh run is still RUNNING ({len(running_refreshes)} found); wait for it to finish"
        )


def run_write_chain(command: str, follow_ons: str, is_commit: bool) -> None:
    write_tokens = _get_write_command(command)
    follow_on_tokens = [
        _get_write_command(follow_on)
        for follow_on in follow_ons.split(_FOLLOW_ON_SEPARATOR)
        if follow_on.strip()
    ]
    if not is_commit:
        # NOTE: a follow-on plan reads the rows the write leaves, so it can only be built after the write
        _run_write_command(write_tokens, is_commit=False)
        logger.info(
            f"Dry run: nothing written; {len(follow_on_tokens)} follow-ons wait for the commit"
        )
        return

    validate_can_write(settings.database_url)
    _validate_no_refresh_running()
    with Session(engine) as session:
        empty_report_search_masks(session)
    _run_write_command(write_tokens, is_commit=True)
    for tokens in follow_on_tokens:
        _run_write_command(tokens, is_commit=False)
        _run_write_command(tokens, is_commit=True)
    logger.info(f"Committed: {len(follow_on_tokens) + 1} writes")
    logger.info(
        "Writes committed; refreshing the report search views. If this fails, the writes stand and the views stay as they were until the 04:00 refresh"
    )
    # NOTE: every committed chain refreshes, because a write that touches report text or titles is not told from one that does not; the refresh runs after the last write so one pass covers them all
    with Session(engine) as session:
        refresh_report_search_views(session)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run one apply_ script and the follow-on passes its write needs, stopping at the first failure"
    )
    parser.add_argument(
        "--command",
        required=True,
        help="the write, as 'scripts.apply_x arguments'; without --commit it is a dry run",
    )
    parser.add_argument(
        "--follow-ons",
        default="",
        help=f"follow-on writes in the same form, separated by '{_FOLLOW_ON_SEPARATOR}'; each runs as a dry run and then a commit",
    )
    parser.add_argument(
        _COMMIT_FLAG,
        action="store_true",
        help="check no refresh is running, commit the write, then run the follow-ons",
    )
    arguments = parser.parse_args()
    run_write_chain(arguments.command, arguments.follow_ons, arguments.commit)
