import json
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

import scripts.apply_fresh_parse as apply_fresh_parse_script
from database.attached_file_pointer import AttachedFilePointer
from database.report import Report
from database.speaker import Speaker
from database.speech import Speech
from enums import (
    AttachedFilePointerShape,
    ParagraphTieRule,
    ReportVersion,
    SpeechKind,
)
from exceptions import HansardWriteCheckError
from services.speech import build_report_speeches
from utils.markdown_parser import get_cleaned_report_markdown

_FIXTURE_PATH = (
    Path(__file__).parent / "fixtures" / "unsigned_addenda_has_no_speaker.json"
)
_SITTING_DATE = datetime(1965, 12, 8)
_STORED_SPEAKER = "The President"
_POINTER_WORDS = "Shariah Court"
_POINTER_VALUE = "PDFs/Shariah Court Rules.pdf"
_POINTER_HREF = f"/search/search/download?value={_POINTER_VALUE}"
_STORED_SPEECH_ORDINAL = 1
_HEADING_FIXTURE_PATH = (
    _FIXTURE_PATH.parent / "italic_heading_after_the_order_of_the_day_keeps_a_row.json"
)
_CLASS_HEADING_FIXTURE_PATH = (
    _FIXTURE_PATH.parent
    / "heading_class_of_a_2012_budget_page_makes_a_heading_row.json"
)
_CREDITED_MEMBER = "Mr David Ong (Jurong)"


def _add_report(
    scratch_session: Session, fixture: dict, report_id: str = "fixture"
) -> Report:
    report = Report(
        volumeNo=24,
        parlNo=1,
        sittingNo=1,
        sittingDate=_SITTING_DATE,
        sno=1,
        original_title=fixture["original_title"],
        title=fixture["title"],
        reportId=report_id,
        reportType=fixture["report_type"],
        content=fixture["html"],
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
        markdown_content=get_cleaned_report_markdown(
            fixture["html"], ReportVersion.SPRS2
        ),
    )
    scratch_session.add(report)
    scratch_session.flush()
    return report


def _seed_report(scratch_session: Session) -> tuple[Report, dict]:
    fixture = json.loads(_FIXTURE_PATH.read_text())
    report = _add_report(scratch_session, fixture)
    merged_transcript = " ".join(
        transcript for _speaker, transcript, _kind in fixture["expected_rows"]
    )
    scratch_session.add(
        Speech(
            ordinal=1,
            speaker=_STORED_SPEAKER,
            transcript=merged_transcript,
            kind=SpeechKind.SPEECH,
            sitting_date=_SITTING_DATE,
            report_type=report.report_type,
            report_id=report.id,
        )
    )
    scratch_session.commit()
    return report, fixture


def _get_stored_rows(scratch_session: Session, report: Report) -> list[list]:
    scratch_session.expire_all()
    speeches = scratch_session.exec(
        select(Speech).where(Speech.report_id == report.id).order_by(Speech.ordinal)
    ).all()
    return [
        [speech.ordinal, speech.speaker, speech.transcript, speech.kind]
        for speech in speeches
    ]


def _write_held(tmp_path: Path, report_ids: list[int]) -> Path:
    held_path = tmp_path / "held.json"
    held_path.write_text(
        json.dumps(
            [{"report_id": report_id, "reason": "test"} for report_id in report_ids]
        )
    )
    return held_path


def test_dry_run_writes_the_plan_and_changes_no_row(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    report, fixture = _seed_report(scratch_session)
    stored_rows = _get_stored_rows(scratch_session, report)
    plan_path = tmp_path / "plan.json"

    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, _write_held(tmp_path, []), [], is_commit=False
    )

    plan = json.loads(plan_path.read_text())
    assert [report_plan["report_id"] for report_plan in plan["report_plans"]] == [
        report.id
    ]
    assert len(plan["report_plans"][0]["updates"]) == 1
    assert len(plan["report_plans"][0]["inserts"]) == len(fixture["expected_rows"]) - 1
    assert _get_stored_rows(scratch_session, report) == stored_rows


def test_commit_writes_the_parse_and_a_second_dry_run_plans_nothing(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    report, fixture = _seed_report(scratch_session)
    plan_path = tmp_path / "plan.json"
    held_path = _write_held(tmp_path, [])
    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [], is_commit=False
    )

    apply_fresh_parse_script.apply_fresh_parse(plan_path, held_path, [], is_commit=True)

    expected_rows = [
        [ordinal, speaker, transcript, SpeechKind(kind)]
        for ordinal, (speaker, transcript, kind) in enumerate(
            fixture["expected_rows"], start=1
        )
    ]
    assert _get_stored_rows(scratch_session, report) == expected_rows
    assert set(
        scratch_session.exec(
            select(Speech.report_type).where(Speech.report_id == report.id)
        ).all()
    ) == {report.report_type}
    second_plan_path = tmp_path / "second_plan.json"
    apply_fresh_parse_script.apply_fresh_parse(
        second_plan_path, held_path, [], is_commit=False
    )
    assert json.loads(second_plan_path.read_text())["report_plans"] == []


def test_commit_re_ties_a_pointer_to_the_renumbered_row(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    fixture = json.loads(_FIXTURE_PATH.read_text())
    assert fixture["html"].count(_POINTER_WORDS) == 1
    fixture["html"] = fixture["html"].replace(
        _POINTER_WORDS, f'<a href="{_POINTER_HREF}">{_POINTER_WORDS}</a>'
    )
    report = _add_report(scratch_session, fixture)
    scratch_session.add(
        Speech(
            ordinal=_STORED_SPEECH_ORDINAL,
            speaker=_STORED_SPEAKER,
            transcript=" ".join(
                transcript for _speaker, transcript, _kind in fixture["expected_rows"]
            ),
            kind=SpeechKind.SPEECH,
            sitting_date=_SITTING_DATE,
            report_type=report.report_type,
            report_id=report.id,
        )
    )
    scratch_session.add(
        AttachedFilePointer(
            ordinal=1,
            printed_text=_POINTER_WORDS,
            href=_POINTER_HREF,
            shape=AttachedFilePointerShape.PDFS,
            download_value=_POINTER_VALUE,
            speech_ordinal=_STORED_SPEECH_ORDINAL,
            paragraph_tie_rule=ParagraphTieRule.ONLY_OCCURRENCE,
            sprs_report_id=report.report_id,
        )
    )
    scratch_session.commit()
    plan_path = tmp_path / "plan.json"
    held_path = _write_held(tmp_path, [])
    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [], is_commit=False
    )

    apply_fresh_parse_script.apply_fresh_parse(plan_path, held_path, [], is_commit=True)

    expected_rows = [
        [ordinal, speaker, transcript, SpeechKind(kind)]
        for ordinal, (speaker, transcript, kind) in enumerate(
            fixture["expected_rows"], start=1
        )
    ]
    assert _get_stored_rows(scratch_session, report) == expected_rows
    expected_speech_ordinal = next(
        ordinal
        for ordinal, _speaker, transcript, _kind in expected_rows
        if _POINTER_WORDS in transcript
    )
    assert expected_speech_ordinal != _STORED_SPEECH_ORDINAL
    scratch_session.expire_all()
    pointer = scratch_session.exec(select(AttachedFilePointer)).one()
    assert pointer.speech_ordinal == expected_speech_ordinal
    assert pointer.paragraph_tie_rule == ParagraphTieRule.ONLY_OCCURRENCE
    assert pointer.download_value == _POINTER_VALUE


def test_commit_refuses_after_a_stored_row_changes(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    report, _ = _seed_report(scratch_session)
    plan_path = tmp_path / "plan.json"
    held_path = _write_held(tmp_path, [])
    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [], is_commit=False
    )
    scratch_session.exec(
        select(Speech).where(Speech.report_id == report.id)
    ).one().speaker = "Mr Speaker"
    scratch_session.commit()
    stored_rows = _get_stored_rows(scratch_session, report)

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        apply_fresh_parse_script.apply_fresh_parse(
            plan_path, held_path, [], is_commit=True
        )

    assert _get_stored_rows(scratch_session, report) == stored_rows


def test_dry_run_leaves_a_held_report(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    report, _ = _seed_report(scratch_session)
    plan_path = tmp_path / "plan.json"

    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, _write_held(tmp_path, [report.id]), [], is_commit=False
    )

    plan = json.loads(plan_path.read_text())
    assert plan["report_plans"] == []
    assert plan["held_report_ids"] == [report.id]


def test_commit_keeps_the_stored_kind_of_a_paired_row_whose_speaker_and_text_are_unchanged(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    fixture = json.loads(_FIXTURE_PATH.read_text())
    report = _add_report(scratch_session, fixture)
    stored_kinds = [None] + [SpeechKind.UNCLASSIFIED] * (
        len(fixture["expected_rows"]) - 1
    )
    scratch_session.add(
        Speech(
            ordinal=1,
            speaker=_STORED_SPEAKER,
            transcript="A row the parse does not build",
            kind=SpeechKind.SPEECH,
            sitting_date=_SITTING_DATE,
            report_type=report.report_type,
            report_id=report.id,
        )
    )
    for ordinal, ((speaker, transcript, _kind), stored_kind) in enumerate(
        zip(fixture["expected_rows"], stored_kinds, strict=True), start=2
    ):
        scratch_session.add(
            Speech(
                ordinal=ordinal,
                speaker=speaker,
                transcript=transcript,
                kind=stored_kind,
                sitting_date=_SITTING_DATE,
                report_type=report.report_type,
                report_id=report.id,
            )
        )
    scratch_session.commit()
    plan_path = tmp_path / "plan.json"
    held_path = _write_held(tmp_path, [])
    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [], is_commit=False
    )

    apply_fresh_parse_script.apply_fresh_parse(plan_path, held_path, [], is_commit=True)

    expected_rows = [
        [ordinal, speaker, transcript, stored_kind]
        for ordinal, ((speaker, transcript, _kind), stored_kind) in enumerate(
            zip(fixture["expected_rows"], stored_kinds, strict=True), start=1
        )
    ]
    assert _get_stored_rows(scratch_session, report) == expected_rows
    second_plan_path = tmp_path / "second_plan.json"
    apply_fresh_parse_script.apply_fresh_parse(
        second_plan_path, held_path, [], is_commit=False
    )
    second_plan = json.loads(second_plan_path.read_text())
    assert second_plan["report_plans"] == []
    assert second_plan["kind_only_report_ids"] == [report.id]


def test_commit_writes_the_language_note_of_a_row_whose_speaker_and_text_are_unchanged(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    fixture = json.loads(
        (
            _FIXTURE_PATH.parent
            / "language_note_after_a_bold_label_is_kept_beside_the_label.json"
        ).read_text()
    )
    report = _add_report(scratch_session, fixture)
    for ordinal, (speaker, transcript, kind) in enumerate(
        fixture["expected_rows"], start=1
    ):
        scratch_session.add(
            Speech(
                ordinal=ordinal,
                speaker=speaker,
                transcript=transcript,
                kind=SpeechKind(kind),
                sitting_date=_SITTING_DATE,
                report_type=report.report_type,
                report_id=report.id,
            )
        )
    scratch_session.commit()
    stored_rows = _get_stored_rows(scratch_session, report)
    plan_path = tmp_path / "plan.json"
    held_path = _write_held(tmp_path, [])
    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [], is_commit=False
    )

    updates = json.loads(plan_path.read_text())["report_plans"][0]["updates"]
    assert [
        (update["language_note"], update["is_language_note_changed"])
        for update in updates
    ] == [("In Mandarin", True), ("In Mandarin", True)]

    apply_fresh_parse_script.apply_fresh_parse(plan_path, held_path, [], is_commit=True)

    assert _get_stored_rows(scratch_session, report) == stored_rows
    assert (
        scratch_session.exec(
            select(Speech.language_note)
            .where(Speech.report_id == report.id)
            .order_by(Speech.ordinal)
        ).all()
        == fixture["expected_language_notes"]
    )
    second_plan_path = tmp_path / "second_plan.json"
    apply_fresh_parse_script.apply_fresh_parse(
        second_plan_path, held_path, [], is_commit=False
    )
    assert json.loads(second_plan_path.read_text())["report_plans"] == []


def test_commit_gives_the_heading_kind_to_an_unchanged_row(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    fixture = json.loads(_HEADING_FIXTURE_PATH.read_text())
    report = _add_report(scratch_session, fixture)
    assert report.id is not None
    for ordinal, (speaker, transcript, kind) in enumerate(
        fixture["expected_rows"], start=1
    ):
        scratch_session.add(
            Speech(
                ordinal=ordinal,
                speaker=speaker,
                transcript=transcript,
                kind=SpeechKind.UNCLASSIFIED
                if SpeechKind(kind) == SpeechKind.HEADING
                else SpeechKind(kind),
                sitting_date=_SITTING_DATE,
                report_type=report.report_type,
                report_id=report.id,
            )
        )
    scratch_session.commit()
    plan_path = tmp_path / "plan.json"
    held_path = _write_held(tmp_path, [])
    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [], is_commit=False
    )

    apply_fresh_parse_script.apply_fresh_parse(plan_path, held_path, [], is_commit=True)

    expected_rows = [
        [ordinal, speaker, transcript, SpeechKind(kind)]
        for ordinal, (speaker, transcript, kind) in enumerate(
            fixture["expected_rows"], start=1
        )
    ]
    assert SpeechKind.HEADING in [row[-1] for row in expected_rows]
    assert _get_stored_rows(scratch_session, report) == expected_rows
    second_plan_path = tmp_path / "second_plan.json"
    apply_fresh_parse_script.apply_fresh_parse(
        second_plan_path, held_path, [], is_commit=False
    )
    second_plan = json.loads(second_plan_path.read_text())
    assert second_plan["report_plans"] == []
    assert second_plan["kind_only_report_ids"] == []


def test_report_ids_limit_the_plan_and_the_write(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    named_report, fixture = _seed_report(scratch_session)
    other_report = _add_report(scratch_session, fixture, "other-fixture")
    assert named_report.id is not None and other_report.id is not None
    scratch_session.add(
        Speech(
            ordinal=1,
            speaker=_STORED_SPEAKER,
            transcript="A row the parse does not build",
            kind=SpeechKind.SPEECH,
            sitting_date=_SITTING_DATE,
            report_type=other_report.report_type,
            report_id=other_report.id,
        )
    )
    scratch_session.commit()
    other_stored_rows = _get_stored_rows(scratch_session, other_report)
    plan_path = tmp_path / "plan.json"
    held_path = _write_held(tmp_path, [])
    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [named_report.id], is_commit=False
    )

    plan = json.loads(plan_path.read_text())
    assert [report_plan["report_id"] for report_plan in plan["report_plans"]] == [
        named_report.id
    ]

    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [named_report.id], is_commit=True
    )

    assert len(_get_stored_rows(scratch_session, named_report)) == len(
        fixture["expected_rows"]
    )
    assert _get_stored_rows(scratch_session, other_report) == other_stored_rows


def test_commit_takes_the_speaker_off_a_line_the_page_marks_as_a_heading(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    fixture = json.loads(_CLASS_HEADING_FIXTURE_PATH.read_text())
    report = _add_report(scratch_session, fixture)
    assert report.id is not None
    assert [
        [speech.speaker, speech.transcript, speech.kind]
        for speech in build_report_speeches(report, {}, {}).speeches
    ] == fixture["expected_rows"]
    member = Speaker(
        name="David Ong",
        party="PAP",
        parliament_number=report.parliament_number,
        is_legislative_assembly=False,
    )
    scratch_session.add(member)
    scratch_session.flush()
    for ordinal, (speaker, transcript, kind) in enumerate(
        fixture["expected_rows"], start=1
    ):
        is_heading = SpeechKind(kind) == SpeechKind.HEADING
        scratch_session.add(
            Speech(
                ordinal=ordinal,
                speaker=_CREDITED_MEMBER if is_heading else speaker,
                speaker_id=member.id if is_heading else None,
                transcript=transcript,
                kind=SpeechKind.SPEECH if is_heading else SpeechKind(kind),
                sitting_date=_SITTING_DATE,
                report_type=report.report_type,
                report_id=report.id,
            )
        )
    scratch_session.commit()
    plan_path = tmp_path / "plan.json"
    held_path = _write_held(tmp_path, [])
    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [report.id], is_commit=False
    )

    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [report.id], is_commit=True
    )

    assert _get_stored_rows(scratch_session, report) == [
        [ordinal, speaker, transcript, SpeechKind(kind)]
        for ordinal, (speaker, transcript, kind) in enumerate(
            fixture["expected_rows"], start=1
        )
    ]
    assert set(
        scratch_session.exec(
            select(Speech.speaker_id).where(Speech.kind == SpeechKind.HEADING)
        ).all()
    ) == {None}
