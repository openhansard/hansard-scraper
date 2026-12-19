from sqlalchemy import text
from sqlmodel import Session

# NOTE: report_search_fact and report_search_word read report_search, so it comes first; the fact view sits before the word view, so a report new since the last refresh is never in the word rows without a fact row, which would drop it from results
REPORT_SEARCH_VIEW_NAMES = (
    "report_search",
    "report_search_fact",
    "report_search_word",
)


class CRUDReportSearch:
    def __init__(self, session: Session):
        self.session = session

    # NOTE: a concurrent refresh keeps every view readable throughout; it needs the unique indexes the migration builds
    def refresh_views(self) -> None:
        for view_name in REPORT_SEARCH_VIEW_NAMES:
            self.session.execute(
                text(f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view_name}")
            )
