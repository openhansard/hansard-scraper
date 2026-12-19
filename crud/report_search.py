from sqlalchemy import text
from sqlmodel import Session

# NOTE: report_search_fact, report_search_word and report_search_wildcard_word read report_search, so it comes first; the fact view sits before the word view, so a report new since the last refresh is never in the word rows without a fact row, which would drop it from results
REPORT_SEARCH_VIEW_NAMES = (
    "report_search",
    "report_search_fact",
    "report_search_word",
    "report_search_wildcard_word",
)
# NOTE: the wildcard list is the slowest to refresh and only wildcard searches read it, so it refreshes and commits after these three; a failure there leaves wildcard searches a day behind and keeps the others current
REPORT_SEARCH_MAIN_VIEW_NAMES = REPORT_SEARCH_VIEW_NAMES[:-1]
REPORT_SEARCH_WILDCARD_VIEW_NAMES = REPORT_SEARCH_VIEW_NAMES[-1:]


class CRUDReportSearch:
    def __init__(self, session: Session):
        self.session = session

    # NOTE: a concurrent refresh keeps each view readable throughout; it needs the unique indexes the migration builds
    def refresh_views(self, view_names: tuple[str, ...]) -> None:
        for view_name in view_names:
            self.session.execute(
                text(f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view_name}")
            )
