import pytest
from sqlmodel import Session

from crud.report_search import (
    REPORT_SEARCH_MAIN_VIEW_NAMES,
    REPORT_SEARCH_WILDCARD_VIEW_NAMES,
    CRUDReportSearch,
)
from crud.vacuum import CRUDVacuum
from database.report import Report
from database.speech import Speech
from exceptions import HansardWriteCheckError
from populate import written_tables
from populate.written_tables import (
    refresh_report_search_views,
    vacuum_analyze_written_tables,
)


def _skip_vacuum_analyze(*args: object) -> None:
    pass


def test_vacuum_runs_on_every_written_table(scratch_session: Session) -> None:
    table_names = [Speech.__tablename__, Report.__tablename__]
    vacuum_counts_before = [
        CRUDVacuum(scratch_session).get_vacuum_count(table_name)
        for table_name in table_names
    ]
    scratch_session.commit()

    vacuum_analyze_written_tables(scratch_session, table_names)

    assert [
        CRUDVacuum(scratch_session).get_vacuum_count(table_name)
        for table_name in table_names
    ] == [vacuum_count + 1 for vacuum_count in vacuum_counts_before]


def test_skipped_vacuum_fails_loudly(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(CRUDVacuum, "vacuum_analyze", _skip_vacuum_analyze)

    with pytest.raises(
        HansardWriteCheckError, match=r"VACUUM \(ANALYZE\) did not run on speech"
    ):
        vacuum_analyze_written_tables(scratch_session, [Speech.__tablename__])


def test_report_search_views_refresh_and_commit_before_the_wildcard_list_and_the_masks(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    commit = scratch_session.commit

    def record_refresh(
        crud_report_search: CRUDReportSearch, view_names: tuple[str, ...]
    ) -> None:
        events.append(f"refresh {', '.join(view_names)}")

    def record_commit() -> None:
        events.append("commit")
        commit()

    def record_mask_refresh(session: Session) -> None:
        events.append("refresh masks")

    monkeypatch.setattr(CRUDReportSearch, "refresh_views", record_refresh)
    monkeypatch.setattr(scratch_session, "commit", record_commit)
    monkeypatch.setattr(
        written_tables, "refresh_report_search_masks", record_mask_refresh
    )

    refresh_report_search_views(scratch_session)

    assert events == [
        "commit",
        f"refresh {', '.join(REPORT_SEARCH_MAIN_VIEW_NAMES)}",
        "commit",
        f"refresh {', '.join(REPORT_SEARCH_WILDCARD_VIEW_NAMES)}",
        "commit",
        "refresh masks",
    ]
