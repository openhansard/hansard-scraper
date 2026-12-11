import argparse
import sys
from datetime import datetime, timezone

from sqlmodel import Session

from database.init import build_read_only_engine, engine
from enums import RefreshRunStatus
from exceptions import HansardSettingError
from logs import logger
from populate.report_rechecks import (
    RecheckPreview,
    get_recheck_previews,
    populate_report_rechecks,
)
from settings import settings

_HALTED_EXIT_CODE = 2
_MINIMUM_CRAWL_GAP_SECONDS = 5.0


def _validate_can_crawl() -> None:
    if settings.crawl_gap_seconds < _MINIMUM_CRAWL_GAP_SECONDS:
        raise HansardSettingError(
            "The recheck job waits at least 5 seconds between requests to SPRS; set CRAWL_GAP_SECONDS=5"
        )


def _validate_can_store_rechecks() -> None:
    if settings.telegram_bot_token is None:
        raise HansardSettingError(
            "A recheck run alerts once per change and needs TELEGRAM_BOT_TOKEN"
        )
    if settings.telegram_chat_id is None:
        raise HansardSettingError(
            "A recheck run alerts once per change and needs TELEGRAM_CHAT_ID"
        )


def _log_recheck_previews(recheck_previews: list[RecheckPreview]) -> None:
    for recheck_preview in recheck_previews:
        logger.info(
            f"{recheck_preview.report_id} ({recheck_preview.report_version}, {recheck_preview.sitting_date}): {recheck_preview.outcome}"
        )


def recheck(now: datetime, is_dry_run: bool) -> None:
    _validate_can_crawl()
    if is_dry_run:
        with Session(build_read_only_engine(settings.database_url)) as session:
            recheck_previews = get_recheck_previews(session, now)
        _log_recheck_previews(recheck_previews)
        logger.info("Dry run: nothing written")
        return
    _validate_can_store_rechecks()
    with Session(engine) as session:
        status = populate_report_rechecks(session, now)
    if status == RefreshRunStatus.HALTED:
        sys.exit(_HALTED_EXIT_CODE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Check stored reports against SPRS: the last 14 days first, then older reports in rotation, with reports of the last 120 days back once a month"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="fetch 10 newer-system and 10 older-system reports, log each outcome and write nothing",
    )
    arguments = parser.parse_args()
    recheck(datetime.now(timezone.utc), arguments.dry_run)
