from sqlmodel import Session

from crud.report_search import (
    REPORT_SEARCH_MAIN_VIEW_NAMES,
    REPORT_SEARCH_WILDCARD_VIEW_NAMES,
    CRUDReportSearch,
)
from crud.vacuum import CRUDVacuum
from exceptions import HansardWriteCheckError
from logs import logger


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


def refresh_report_search_views(session: Session) -> None:
    # NOTE: the report search views are rebuilt only by the nightly run, so a write that deletes or retitles a report, or changes paragraph text, would leave the count one too high and a page short until then; the views refresh in REPORT_SEARCH_VIEW_NAMES order
    session.commit()
    CRUDReportSearch(session).refresh_views(REPORT_SEARCH_MAIN_VIEW_NAMES)
    session.commit()
    CRUDReportSearch(session).refresh_views(REPORT_SEARCH_WILDCARD_VIEW_NAMES)
    session.commit()
    logger.info("Refreshed the report search views")
