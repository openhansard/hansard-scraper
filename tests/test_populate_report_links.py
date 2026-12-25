from datetime import date, datetime

import pytest
from sqlalchemy import Connection, Engine, event
from sqlmodel import Session

from crud.report_link import CRUDReportLink
from database.report import Report
from database.report_link import ReportLink
from database.speech import Speech
from enums import ReportLinkRule, ReportLinkType, ReportType, ReportVersion
from exceptions import HansardHandKeptEntryError, HansardWriteCheckError
from populate.report_links import (
    get_report_link_plan,
    populate_report_links,
    write_report_link_plan,
)
from schemas.hand_kept_report_pair import HandKeptReportPair
from schemas.resumption_heading_misprint import ResumptionHeadingMisprint

_SOURCE_REPORT_ID = "SOURCE#1"
_TARGET_REPORT_ID = "TARGET#1"
_TARGET_TITLE = "Title A"
_CITATION = (
    f'"{_TARGET_TITLE}", Official Report, 3 March 2020, Volume 94, Issue No 12, '
    "Written Answers section"
)
_TRANSCRIPT = f"[Please refer to {_CITATION}]"
_STALE_CITATION = "A citation the record no longer prints"
_FIRST_PLANNED_COUNT = 1
_HAND_OVER_WORDS = (
    "in their Ministerial Statements on the Impact of the Middle East Situation"
)
_HAND_OVER_SOURCE_REPORT_ID = "ANSWER#1"
_HAND_OVER_TARGET_REPORT_ID = "STATEMENT#1"
_HAND_OVER_ORDINAL = 2
_MISPRINTED_HEADING = (
    "Order read for Resumption of Debate on Question [8th March, 19851."
)


@pytest.fixture(autouse=True)
def _no_report_link_title_corrections(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("populate.report_links.get_report_link_title_corrections", list)
    monkeypatch.setattr("populate.report_links.get_resumption_heading_misprints", list)
    monkeypatch.setattr("populate.report_links.get_hand_kept_report_pairs", list)


def _add_report(
    session: Session,
    report_id: str,
    report_type: ReportType,
    sitting_date: datetime,
    title: str,
) -> Report:
    report = Report(
        volume_number=94,
        parliament_number=14,
        sitting_date=sitting_date,
        speech_number=1,
        original_title=title,
        title=title,
        report_id=report_id,
        report_type=report_type,
        content="Text.",
        report_version=ReportVersion.SPRS3,
    )
    session.add(report)
    session.commit()
    session.refresh(report)
    return report


def _seed_citation(session: Session) -> None:
    source = _add_report(
        session,
        _SOURCE_REPORT_ID,
        ReportType.ORAL_ANSWER,
        datetime(2020, 3, 10),
        "Source title",
    )
    _add_report(
        session,
        _TARGET_REPORT_ID,
        ReportType.ORAL_ANSWER,
        datetime(2020, 3, 3),
        _TARGET_TITLE,
    )
    assert source.id is not None
    session.add(
        Speech(
            ordinal=1,
            speaker="Mr A",
            transcript=_TRANSCRIPT,
            sitting_date=source.sitting_date,
            report_type=source.report_type,
            report_id=source.id,
        )
    )
    session.commit()


def _build_stored_link(
    link_type: ReportLinkType,
    printed_citation: str,
    source_report_id: str = _SOURCE_REPORT_ID,
    target_report_id: str = _TARGET_REPORT_ID,
) -> ReportLink:
    return ReportLink(
        link_type=link_type,
        rule=ReportLinkRule.PRINTED_TITLE_ON_PRINTED_DATE,
        printed_citation=printed_citation,
        source_report_id=source_report_id,
        target_report_id=target_report_id,
    )


def _get_stored_keys(session: Session) -> list[tuple[ReportLinkType, str, str, str]]:
    return [
        (
            report_link_row.link_type,
            report_link_row.source_report_id,
            report_link_row.target_report_id,
            report_link_row.printed_citation,
        )
        for report_link_row in CRUDReportLink(session).get_rows()
    ]


def test_a_first_populate_inserts_the_plan_and_a_second_adds_nothing(
    scratch_session: Session,
) -> None:
    _seed_citation(scratch_session)

    first_stale_count = populate_report_links(scratch_session)
    scratch_session.commit()
    stored_after_first = _get_stored_keys(scratch_session)
    second_stale_count = populate_report_links(scratch_session)
    scratch_session.commit()

    assert first_stale_count == 0
    assert second_stale_count == 0
    assert len(stored_after_first) == _FIRST_PLANNED_COUNT
    first_link_type, first_source_report_id, first_target_report_id, _ = (
        stored_after_first[0]
    )
    assert (first_link_type, first_source_report_id, first_target_report_id) == (
        ReportLinkType.REPLY,
        _SOURCE_REPORT_ID,
        _TARGET_REPORT_ID,
    )
    assert _get_stored_keys(scratch_session) == stored_after_first


def test_a_stored_row_the_plan_lacks_stays_and_is_counted(
    scratch_session: Session,
) -> None:
    _seed_citation(scratch_session)
    stale_link = _build_stored_link(ReportLinkType.CORRECTION, _STALE_CITATION)
    CRUDReportLink(scratch_session).add_many([stale_link])
    scratch_session.commit()

    stale_count = populate_report_links(scratch_session)
    scratch_session.commit()

    assert stale_count == 1
    assert {link_type for link_type, _, _, _ in _get_stored_keys(scratch_session)} == {
        ReportLinkType.CORRECTION,
        ReportLinkType.REPLY,
    }


def test_a_stored_row_with_a_different_citation_stays_and_adds_no_second_row(
    scratch_session: Session,
) -> None:
    _seed_citation(scratch_session)
    CRUDReportLink(scratch_session).add_many(
        [_build_stored_link(ReportLinkType.REPLY, _STALE_CITATION)]
    )
    scratch_session.commit()

    stale_count = populate_report_links(scratch_session)
    scratch_session.commit()

    assert stale_count == 1
    assert _get_stored_keys(scratch_session) == [
        (
            ReportLinkType.REPLY,
            _SOURCE_REPORT_ID,
            _TARGET_REPORT_ID,
            _STALE_CITATION,
        )
    ]


def test_populate_inserts_the_planned_rows_and_issues_no_delete(
    scratch_engine: Engine, scratch_session: Session
) -> None:
    _seed_citation(scratch_session)
    statements: list[str] = []

    def record_statement(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        is_many: bool,
    ) -> None:
        statements.append(statement)

    event.listen(scratch_engine, "before_cursor_execute", record_statement)
    try:
        populate_report_links(scratch_session)
        scratch_session.commit()
    finally:
        event.remove(scratch_engine, "before_cursor_execute", record_statement)

    assert any(
        statement.startswith("INSERT INTO report_link") for statement in statements
    )
    assert not [
        statement
        for statement in statements
        if statement.lstrip().upper().startswith("DELETE")
    ]
    assert len(_get_stored_keys(scratch_session)) == _FIRST_PLANNED_COUNT


def test_write_replaces_stored_rows_with_the_plan(scratch_session: Session) -> None:
    _seed_citation(scratch_session)
    CRUDReportLink(scratch_session).add_many(
        [_build_stored_link(ReportLinkType.CORRECTION, _STALE_CITATION)]
    )
    scratch_session.commit()

    write_report_link_plan(scratch_session, get_report_link_plan(scratch_session))
    scratch_session.commit()

    assert _get_stored_keys(scratch_session) == [
        (
            ReportLinkType.REPLY,
            _SOURCE_REPORT_ID,
            _TARGET_REPORT_ID,
            _CITATION,
        )
    ]


def test_write_refuses_a_short_delete_count_and_keeps_the_rows(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_citation(scratch_session)
    CRUDReportLink(scratch_session).add_many(
        [_build_stored_link(ReportLinkType.CORRECTION, _STALE_CITATION)]
    )
    scratch_session.commit()
    real_delete_all = CRUDReportLink.delete_all

    def delete_all_one_short(self: CRUDReportLink) -> int:
        return real_delete_all(self) - 1

    monkeypatch.setattr(CRUDReportLink, "delete_all", delete_all_one_short)
    plan = get_report_link_plan(scratch_session)

    with pytest.raises(HansardWriteCheckError, match="Deleted 0 report links, read 1"):
        write_report_link_plan(scratch_session, plan)

    scratch_session.rollback()
    assert _get_stored_keys(scratch_session) == [
        (
            ReportLinkType.CORRECTION,
            _SOURCE_REPORT_ID,
            _TARGET_REPORT_ID,
            _STALE_CITATION,
        )
    ]


def test_the_plan_reads_a_column_citation_from_stored_speech(
    scratch_session: Session,
) -> None:
    source = _add_report(
        scratch_session,
        _SOURCE_REPORT_ID,
        ReportType.BILL,
        datetime(1961, 3, 10),
        "Source title",
    )
    target = _add_report(
        scratch_session,
        _TARGET_REPORT_ID,
        ReportType.MOTION,
        datetime(1960, 7, 20),
        _TARGET_TITLE,
    )
    target.column_start = 10
    target.column_end = 30
    assert source.id is not None
    scratch_session.add(
        Speech(
            ordinal=1,
            speaker="Mr A",
            transcript="He said so [Hansard, 20th July, 1960, Col. 22].",
            sitting_date=source.sitting_date,
            report_type=source.report_type,
            report_id=source.id,
        )
    )
    scratch_session.commit()

    plan = get_report_link_plan(scratch_session)

    assert [
        (planned_link.target_report_id, planned_link.printed_citation)
        for planned_link in plan.planned_links
    ] == [(_TARGET_REPORT_ID, "Hansard, 20th July, 1960, Col. 22")]


def _seed_resumed_debate(session: Session, transcript: str) -> None:
    source = _add_report(
        session,
        _SOURCE_REPORT_ID,
        ReportType.BUDGET,
        datetime(1985, 3, 18),
        "DEBATE ON ANNUAL BUDGET STATEMENT",
    )
    _add_report(
        session,
        _TARGET_REPORT_ID,
        ReportType.BUDGET,
        datetime(1985, 3, 8),
        "ANNUAL BUDGET STATEMENT",
    )
    assert source.id is not None
    session.add(
        Speech(
            ordinal=1,
            speaker="",
            transcript=transcript,
            sitting_date=source.sitting_date,
            report_type=source.report_type,
            report_id=source.id,
        )
    )
    session.commit()


def _stub_misprint(
    monkeypatch: pytest.MonkeyPatch,
    report_id: str = _SOURCE_REPORT_ID,
    printed_heading: str = _MISPRINTED_HEADING,
) -> None:
    misprint = ResumptionHeadingMisprint(
        report_id=report_id,
        printed_heading=printed_heading,
        corrected_date=date(1985, 3, 8),
        reason="The closing bracket is printed as a 1.",
    )
    monkeypatch.setattr(
        "populate.report_links.get_resumption_heading_misprints", lambda: [misprint]
    )


@pytest.mark.parametrize(
    "printed_heading",
    (
        _MISPRINTED_HEADING,
        "Order read for resuming adjourned debate.",
        "Order read for resumption of on Question [5th December,",
        "Order read for resumption of debate on Question [18th March].",
        "Debate resumed.",
    ),
    ids=(
        "bracket_read_as_a_digit",
        "no_date",
        "missing_word_and_bracket",
        "its_own_sitting_day",
        "no_order_read",
    ),
)
def test_a_misprinted_heading_links_only_through_its_entry_and_stays_as_printed(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch, printed_heading: str
) -> None:
    _seed_resumed_debate(scratch_session, printed_heading)
    links_without_entry = get_report_link_plan(scratch_session).planned_links
    _stub_misprint(monkeypatch, printed_heading=printed_heading)

    links_with_entry = get_report_link_plan(scratch_session).planned_links

    assert links_without_entry == []
    assert [
        (
            planned_link.link_type,
            planned_link.source_report_id,
            planned_link.target_report_id,
            planned_link.printed_citation,
        )
        for planned_link in links_with_entry
    ] == [
        (
            ReportLinkType.CONTINUATION,
            _SOURCE_REPORT_ID,
            _TARGET_REPORT_ID,
            printed_heading,
        )
    ]


@pytest.mark.parametrize(
    ("transcript", "report_id", "message"),
    (
        (_MISPRINTED_HEADING, "MISSING#1", "is not stored"),
        (
            "Resumption of debate on another Question.",
            _SOURCE_REPORT_ID,
            "does not print",
        ),
        (
            "Order read for Resumption of Debate on Question [8th March, 1985].",
            _SOURCE_REPORT_ID,
            "reads without the entry",
        ),
    ),
)
def test_a_misprint_entry_the_record_does_not_need_or_print_raises(
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    transcript: str,
    report_id: str,
    message: str,
) -> None:
    _seed_resumed_debate(scratch_session, transcript)
    _stub_misprint(monkeypatch, report_id)

    with pytest.raises(HansardHandKeptEntryError, match=message):
        get_report_link_plan(scratch_session)


def _seed_hand_over(session: Session) -> None:
    source = _add_report(
        session,
        _HAND_OVER_SOURCE_REPORT_ID,
        ReportType.WRITTEN_ANSWER,
        datetime(2020, 3, 10),
        "A question",
    )
    _add_report(
        session,
        _HAND_OVER_TARGET_REPORT_ID,
        ReportType.MINISTERIAL_STATEMENT,
        datetime(2020, 3, 9),
        "A statement",
    )
    assert source.id is not None
    session.add(
        Speech(
            ordinal=_HAND_OVER_ORDINAL,
            speaker="Mr A",
            transcript=f"The Ministers replied {_HAND_OVER_WORDS} on 9 March.",
            sitting_date=source.sitting_date,
            report_type=source.report_type,
            report_id=source.id,
        )
    )
    session.commit()


def _use_hand_kept_pair(
    monkeypatch: pytest.MonkeyPatch, printed_citation: str = _HAND_OVER_WORDS
) -> None:
    monkeypatch.setattr(
        "populate.report_links.get_hand_kept_report_pairs",
        lambda: [
            HandKeptReportPair(
                source_report_id=_HAND_OVER_SOURCE_REPORT_ID,
                target_report_id=_HAND_OVER_TARGET_REPORT_ID,
                printed_citation=printed_citation,
                reason="A reason.",
            )
        ],
    )


def test_the_plan_holds_a_hand_kept_pair_as_a_reply_under_its_rule(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_hand_over(scratch_session)
    _use_hand_kept_pair(monkeypatch)

    plan = get_report_link_plan(scratch_session)

    (planned_link,) = plan.planned_links
    assert planned_link.link_type == ReportLinkType.REPLY
    assert planned_link.rule == ReportLinkRule.HAND_KEPT_PAIR
    assert planned_link.source_report_id == _HAND_OVER_SOURCE_REPORT_ID
    assert planned_link.target_report_id == _HAND_OVER_TARGET_REPORT_ID
    assert planned_link.printed_citation == _HAND_OVER_WORDS
    assert planned_link.ordinal == _HAND_OVER_ORDINAL


def test_populate_stores_a_hand_kept_pair_once_and_counts_none_stale(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_hand_over(scratch_session)
    _use_hand_kept_pair(monkeypatch)

    first_stale_count = populate_report_links(scratch_session)
    scratch_session.commit()
    second_stale_count = populate_report_links(scratch_session)
    scratch_session.commit()

    assert first_stale_count == 0
    assert second_stale_count == 0
    stored_rows = CRUDReportLink(scratch_session).get_rows()
    assert [(row.link_type, row.rule, row.printed_citation) for row in stored_rows] == [
        (ReportLinkType.REPLY, ReportLinkRule.HAND_KEPT_PAIR, _HAND_OVER_WORDS)
    ]


def test_a_write_keeps_a_hand_kept_pair_a_refresh_added(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_hand_over(scratch_session)
    _use_hand_kept_pair(monkeypatch)
    populate_report_links(scratch_session)
    scratch_session.commit()

    write_report_link_plan(scratch_session, get_report_link_plan(scratch_session))
    scratch_session.commit()

    assert [row.rule for row in CRUDReportLink(scratch_session).get_rows()] == [
        ReportLinkRule.HAND_KEPT_PAIR
    ]


def test_a_hand_kept_pair_whose_words_the_source_does_not_print_stops_the_plan(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_hand_over(scratch_session)
    _use_hand_kept_pair(monkeypatch, "words the answer never prints")

    with pytest.raises(HansardHandKeptEntryError, match="does not print"):
        get_report_link_plan(scratch_session)


@pytest.mark.parametrize(
    ("transcript", "resumed_count"),
    (
        ("Order read for resuming adjourned debate on Question [4th April].", 1),
        ("Order read for resuming adjourned debate on Question [5th April].", 0),
        ("Order read for resuming adjourned debate on Question [6th April].", 0),
        ("Order read for resuming adjourned debate.", 0),
        ("Order read for resumption of debate on motion.", 0),
    ),
    ids=(
        "earlier_day",
        "the_sitting_day_itself",
        "the_day_after_the_sitting",
        "no_date",
        "no_date_in_mid_report",
    ),
)
def test_an_older_heading_links_to_the_day_it_resumes(
    scratch_session: Session, transcript: str, resumed_count: int
) -> None:
    title = "CONSTITUTIONAL TALKS IN LONDON"
    source = _add_report(
        scratch_session,
        _SOURCE_REPORT_ID,
        ReportType.MOTION,
        datetime(1956, 4, 5),
        title,
    )
    for report_id, sitting_date in (
        (_TARGET_REPORT_ID, datetime(1956, 4, 4)),
        ("LAST_YEAR#1", datetime(1955, 4, 5)),
        ("LAST_YEAR#2", datetime(1955, 4, 6)),
    ):
        _add_report(scratch_session, report_id, ReportType.MOTION, sitting_date, title)
    assert source.id is not None
    scratch_session.add(
        Speech(
            ordinal=1,
            speaker="",
            transcript=transcript,
            sitting_date=source.sitting_date,
            report_type=source.report_type,
            report_id=source.id,
        )
    )
    scratch_session.commit()

    planned_links = get_report_link_plan(scratch_session).planned_links

    assert [
        (
            planned_link.link_type,
            planned_link.rule,
            planned_link.source_report_id,
            planned_link.target_report_id,
            planned_link.printed_citation,
        )
        for planned_link in planned_links
    ] == [
        (
            ReportLinkType.CONTINUATION,
            ReportLinkRule.SAME_TITLE_ON_PRINTED_DATE,
            _SOURCE_REPORT_ID,
            _TARGET_REPORT_ID,
            transcript.rstrip("."),
        )
    ] * resumed_count
