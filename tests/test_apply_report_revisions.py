import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

import scripts.apply_report_revisions as apply_report_revisions_script
from database.hansard_website_response import HansardWebsiteResponse
from database.recheck_run import RecheckRun
from database.report import Report
from database.report_recheck import ReportRecheck
from database.speech import Speech
from enums import ReportRecheckOutcome, ReportVersion
from exceptions import HansardWriteCheckError
from services.refresh import get_content_hash
from services.speech import get_parsed_speeches
from utils.markdown_parser import get_cleaned_report_markdown

_FIXTURE_PATH = (
    Path(__file__).parent / "fixtures" / "unsigned_addenda_has_no_speaker.json"
)
_SITTING_DATE = datetime(1965, 12, 8)
_SPRS_REPORT_ID = "fixture"
_STORED_WORDS = "12 welfare institutions"
_REVISED_WORDS = "13 welfare institutions"
_SECOND_WORDS = "14 welfare institutions"
_CHECKED_AT = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _seed_report(scratch_session: Session) -> tuple[Report, str]:
    fixture = json.loads(_FIXTURE_PATH.read_text())
    stored_content = fixture["html"]
    report = Report(
        volumeNo=24,
        parlNo=1,
        sittingNo=1,
        sittingDate=_SITTING_DATE,
        sno=1,
        original_title=fixture["original_title"],
        title=fixture["title"],
        reportId=_SPRS_REPORT_ID,
        reportType=fixture["report_type"],
        content=stored_content,
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
        markdown_content=get_cleaned_report_markdown(
            stored_content, ReportVersion.SPRS2
        ),
    )
    scratch_session.add(report)
    scratch_session.add(
        HansardWebsiteResponse(
            volumeNo="24",
            parlNo="1",
            sittingNo="1",
            sittingDate="08-12-1965",
            sno="1",
            title=fixture["title"],
            reportId=_SPRS_REPORT_ID,
            reportType=fixture["report_type"],
            content=stored_content,
            htmlFileName=None,
            reportVersion=ReportVersion.SPRS2,
        )
    )
    scratch_session.flush()
    assert report.id is not None
    report_id = report.id
    parsed_speeches = get_parsed_speeches(
        report, report.markdown_content or "", None, []
    )
    assert parsed_speeches is not None
    scratch_session.add_all(
        Speech(
            ordinal=ordinal,
            speaker=parsed_speech.speaker,
            transcript=parsed_speech.transcript,
            kind=parsed_speech.kind,
            language_note=parsed_speech.language_note,
            sitting_date=_SITTING_DATE,
            report_type=report.report_type,
            report_id=report_id,
        )
        for ordinal, parsed_speech in enumerate(parsed_speeches, start=1)
    )
    scratch_session.commit()
    return report, stored_content.replace(_STORED_WORDS, _REVISED_WORDS)


def _add_check(
    scratch_session: Session,
    outcome: ReportRecheckOutcome,
    fetched_content: str,
    checked_at: datetime,
) -> None:
    recheck_run = RecheckRun()
    scratch_session.add(recheck_run)
    scratch_session.flush()
    assert recheck_run.id is not None
    scratch_session.add(
        ReportRecheck(
            report_id=_SPRS_REPORT_ID,
            fetched_content_hash=get_content_hash(fetched_content),
            fetched_content=fetched_content
            if outcome == ReportRecheckOutcome.CHANGED
            else None,
            checked_at=checked_at,
            outcome=outcome,
            recheck_run_id=recheck_run.id,
        )
    )
    scratch_session.commit()


def _get_stored_rows(scratch_session: Session, report: Report) -> list[tuple]:
    scratch_session.expire_all()
    return [
        (speech.id, speech.ordinal, speech.transcript)
        for speech in scratch_session.exec(
            select(Speech)
            .where(Speech.report_id == report.id)
            .order_by(col(Speech.ordinal))
        ).all()
    ]


def _write_held(tmp_path: Path, report_ids: list[int]) -> Path:
    held_path = tmp_path / "held.json"
    held_path.write_text(
        json.dumps(
            [{"report_id": report_id, "reason": "test"} for report_id in report_ids]
        )
    )
    return held_path


def test_dry_run_plans_the_revised_row_and_changes_nothing(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_report_revisions_script, "engine", scratch_engine)
    report, revised_content = _seed_report(scratch_session)
    _add_check(
        scratch_session, ReportRecheckOutcome.CHANGED, revised_content, _CHECKED_AT
    )
    stored_rows = _get_stored_rows(scratch_session, report)
    plan_path = tmp_path / "plan.json"

    apply_report_revisions_script.apply_report_revisions(
        plan_path, _write_held(tmp_path, []), is_commit=False
    )

    plan = json.loads(plan_path.read_text())
    assert [revision["report_id"] for revision in plan["revisions"]] == [report.id]
    fresh_parse_plan = plan["revisions"][0]["fresh_parse_plan"]
    assert [
        _REVISED_WORDS in update["transcript"] for update in fresh_parse_plan["updates"]
    ] == [True]
    assert fresh_parse_plan["inserts"] == []
    assert fresh_parse_plan["deletes"] == []
    assert _get_stored_rows(scratch_session, report) == stored_rows


def test_commit_writes_the_revised_text_and_keeps_the_row_ids(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_report_revisions_script, "engine", scratch_engine)
    report, revised_content = _seed_report(scratch_session)
    _add_check(
        scratch_session, ReportRecheckOutcome.CHANGED, revised_content, _CHECKED_AT
    )
    stored_rows = _get_stored_rows(scratch_session, report)
    plan_path = tmp_path / "plan.json"
    held_path = _write_held(tmp_path, [])
    apply_report_revisions_script.apply_report_revisions(
        plan_path, held_path, is_commit=False
    )

    apply_report_revisions_script.apply_report_revisions(
        plan_path, held_path, is_commit=True
    )

    scratch_session.expire_all()
    written_report = scratch_session.get(Report, report.id)
    assert written_report is not None
    assert written_report.content == revised_content
    assert _REVISED_WORDS in (written_report.markdown_content or "")
    written_rows = _get_stored_rows(scratch_session, report)
    assert [row[:2] for row in written_rows] == [row[:2] for row in stored_rows]
    assert [
        stored_row[2] == written_row[2]
        for stored_row, written_row in zip(stored_rows, written_rows)
    ].count(False) == 1
    raw_content = scratch_session.exec(select(HansardWebsiteResponse.content)).one()
    assert _STORED_WORDS in (raw_content or "")
    second_plan_path = tmp_path / "second_plan.json"
    apply_report_revisions_script.apply_report_revisions(
        second_plan_path, held_path, is_commit=False
    )
    second_plan = json.loads(second_plan_path.read_text())
    assert second_plan["revisions"] == []
    assert second_plan["applied_sprs_report_ids"] == [_SPRS_REPORT_ID]


def test_dry_run_holds_a_report_whose_rows_differ_from_its_parse(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_report_revisions_script, "engine", scratch_engine)
    report, revised_content = _seed_report(scratch_session)
    _add_check(
        scratch_session, ReportRecheckOutcome.CHANGED, revised_content, _CHECKED_AT
    )
    first_speech = scratch_session.exec(
        select(Speech).where(Speech.report_id == report.id, Speech.ordinal == 1)
    ).one()
    first_speech.transcript = f"{first_speech.transcript} edited"
    scratch_session.commit()
    plan_path = tmp_path / "plan.json"

    apply_report_revisions_script.apply_report_revisions(
        plan_path, _write_held(tmp_path, []), is_commit=False
    )

    plan = json.loads(plan_path.read_text())
    assert plan["revisions"] == []
    assert [held["reason"] for held in plan["held_revisions"]] == [
        "STORED_ROWS_DIFFER_FROM_PARSE"
    ]


def test_dry_run_lists_an_unwritten_report_whose_latest_check_matches_the_first_fetch(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_report_revisions_script, "engine", scratch_engine)
    report, revised_content = _seed_report(scratch_session)
    _add_check(
        scratch_session, ReportRecheckOutcome.CHANGED, revised_content, _CHECKED_AT
    )
    _add_check(
        scratch_session,
        ReportRecheckOutcome.SAME,
        report.content or "",
        _CHECKED_AT + timedelta(days=1),
    )
    plan_path = tmp_path / "plan.json"

    apply_report_revisions_script.apply_report_revisions(
        plan_path, _write_held(tmp_path, []), is_commit=False
    )

    plan = json.loads(plan_path.read_text())
    assert plan["revisions"] == []
    assert plan["held_revisions"] == []
    assert plan["applied_sprs_report_ids"] == [_SPRS_REPORT_ID]


def _revise(tmp_path: Path, held_path: Path, run_name: str) -> dict:
    plan_path = tmp_path / f"{run_name}.json"
    apply_report_revisions_script.apply_report_revisions(
        plan_path, held_path, is_commit=False
    )
    plan = json.loads(plan_path.read_text())
    apply_report_revisions_script.apply_report_revisions(
        plan_path, held_path, is_commit=True
    )
    return plan


def test_commit_writes_a_second_revision_of_a_revised_report(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_report_revisions_script, "engine", scratch_engine)
    report, revised_content = _seed_report(scratch_session)
    held_path = _write_held(tmp_path, [])
    _add_check(
        scratch_session, ReportRecheckOutcome.CHANGED, revised_content, _CHECKED_AT
    )
    _revise(tmp_path, held_path, "first")
    second_content = revised_content.replace(_REVISED_WORDS, _SECOND_WORDS)
    _add_check(
        scratch_session,
        ReportRecheckOutcome.CHANGED,
        second_content,
        _CHECKED_AT + timedelta(days=30),
    )

    second_plan = _revise(tmp_path, held_path, "second")

    assert second_plan["held_revisions"] == []
    assert [
        revision["is_return_to_first_fetch"] for revision in second_plan["revisions"]
    ] == [False]
    scratch_session.expire_all()
    written_report = scratch_session.get(Report, report.id)
    assert written_report is not None
    assert written_report.content == second_content
    assert _SECOND_WORDS in (written_report.markdown_content or "")


def test_commit_returns_a_revised_report_to_the_first_text(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_report_revisions_script, "engine", scratch_engine)
    report, revised_content = _seed_report(scratch_session)
    stored_content = report.content or ""
    stored_rows = _get_stored_rows(scratch_session, report)
    held_path = _write_held(tmp_path, [])
    _add_check(
        scratch_session, ReportRecheckOutcome.CHANGED, revised_content, _CHECKED_AT
    )
    _revise(tmp_path, held_path, "first")
    _add_check(
        scratch_session,
        ReportRecheckOutcome.SAME,
        stored_content,
        _CHECKED_AT + timedelta(days=30),
    )

    return_plan = _revise(tmp_path, held_path, "return")

    assert return_plan["held_revisions"] == []
    assert [
        revision["is_return_to_first_fetch"] for revision in return_plan["revisions"]
    ] == [True]
    scratch_session.expire_all()
    written_report = scratch_session.get(Report, report.id)
    assert written_report is not None
    assert written_report.content == stored_content
    assert _get_stored_rows(scratch_session, report) == stored_rows


def test_dry_run_leaves_a_listed_report(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_report_revisions_script, "engine", scratch_engine)
    report, revised_content = _seed_report(scratch_session)
    _add_check(
        scratch_session, ReportRecheckOutcome.CHANGED, revised_content, _CHECKED_AT
    )
    plan_path = tmp_path / "plan.json"

    apply_report_revisions_script.apply_report_revisions(
        plan_path, _write_held(tmp_path, [report.id or 0]), is_commit=False
    )

    plan = json.loads(plan_path.read_text())
    assert plan["revisions"] == []
    assert [held["reason"] for held in plan["held_revisions"]] == ["LISTED"]


def test_commit_refuses_after_a_newer_version_arrives(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_report_revisions_script, "engine", scratch_engine)
    report, revised_content = _seed_report(scratch_session)
    _add_check(
        scratch_session, ReportRecheckOutcome.CHANGED, revised_content, _CHECKED_AT
    )
    stored_rows = _get_stored_rows(scratch_session, report)
    plan_path = tmp_path / "plan.json"
    held_path = _write_held(tmp_path, [])
    apply_report_revisions_script.apply_report_revisions(
        plan_path, held_path, is_commit=False
    )
    _add_check(
        scratch_session,
        ReportRecheckOutcome.CHANGED,
        revised_content.replace(_REVISED_WORDS, _SECOND_WORDS),
        _CHECKED_AT + timedelta(days=1),
    )

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        apply_report_revisions_script.apply_report_revisions(
            plan_path, held_path, is_commit=True
        )

    assert _get_stored_rows(scratch_session, report) == stored_rows
