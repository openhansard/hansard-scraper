from sqlmodel import Session

from crud.report_search import (
    REPORT_SEARCH_MAIN_VIEW_NAMES,
    REPORT_SEARCH_WILDCARD_VIEW_NAMES,
    CRUDReportSearch,
)
from crud.report_search_mask import CRUDReportSearchMask
from crud.vacuum import CRUDVacuum
from exceptions import HansardWriteCheckError
from logs import logger
from populate.report_search_masks import populate_report_search_masks

_REPORT_SEARCH_MASK_TABLE_NAME = "report_search_word_mask"


def vacuum_analyze_written_tables(session: Session, table_names: list[str]) -> None:
    table_name_to_vacuum_count = {
        table_name: CRUDVacuum(session).get_vacuum_count(table_name)
        for table_name in table_names
    }
    # NOTE: nothing is pending; the commit ends the read transaction, which VACUUM cannot run inside
    session.commit()
    for table_name in table_names:
        CRUDVacuum(session).vacuum_analyze(table_name)
    for table_name, vacuum_count in table_name_to_vacuum_count.items():
        if CRUDVacuum(session).get_vacuum_count(table_name) == vacuum_count:
            raise HansardWriteCheckError(
                f"VACUUM (ANALYZE) did not run on {table_name}; Postgres skips a table the role cannot MAINTAIN"
            )


# NOTE: the masks are built from the main views, so they are rebuilt after those; a lexeme row the build replaces leaves dead rows, so the table is vacuumed after the commit
def refresh_report_search_masks(session: Session) -> None:
    mask_row_count = populate_report_search_masks(session)
    session.commit()
    vacuum_analyze_written_tables(session, [_REPORT_SEARCH_MASK_TABLE_NAME])
    logger.info(f"Rebuilt the report search masks for {mask_row_count} lexemes")


# NOTE: a write that changes a report's text leaves its masks describing the old text, so a phrase the write adds would be dropped until the masks are rebuilt; emptying them before the write commits keeps every report until the nightly run builds them again
def empty_report_search_masks(session: Session) -> None:
    CRUDReportSearchMask(session).empty_all()
    session.commit()
    logger.info("Emptied the report search masks until the next nightly refresh")


def refresh_report_search_views(session: Session) -> None:
    # NOTE: the report search views are rebuilt only by the nightly run, so a write that deletes or retitles a report, or changes paragraph text, would leave the count one too high and a page short until then; the views refresh in REPORT_SEARCH_VIEW_NAMES order
    session.commit()
    CRUDReportSearch(session).refresh_views(REPORT_SEARCH_MAIN_VIEW_NAMES)
    session.commit()
    CRUDReportSearch(session).refresh_views(REPORT_SEARCH_WILDCARD_VIEW_NAMES)
    session.commit()
    logger.info("Refreshed the report search views")
