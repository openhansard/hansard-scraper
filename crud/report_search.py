from sqlalchemy import text
from sqlmodel import Session

# NOTE: report_search_word reads report_search, so the order matters
REPORT_SEARCH_VIEW_NAMES = ("report_search", "report_search_word")


class CRUDReportSearch:
    def __init__(self, session: Session):
        self.session = session

    # NOTE: a concurrent refresh keeps both views readable throughout; it needs the unique indexes the migration builds
    def refresh_views(self) -> None:
        for view_name in REPORT_SEARCH_VIEW_NAMES:
            self.session.execute(
                text(f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view_name}")
            )
