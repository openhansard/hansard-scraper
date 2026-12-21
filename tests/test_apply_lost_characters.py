from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

import scripts.apply_lost_characters as apply_lost_characters_script
from database.report import Report
from database.sitting import Sitting
from database.speech import Speech
from enums import ReportType, ReportVersion
from exceptions import HansardWriteCheckError
from schemas.lost_character_plan import LostCharacterPlan
from scripts.apply_lost_characters import apply_lost_characters
from services.speech import build_report_speeches
from utils.markdown_parser import (
    get_cleaned_report_markdown,
    get_cleaned_sitting_markdown,
)

_SITTING_DATE = datetime(2005, 3, 8)
_PRINTED_PHRASES = "“heads.�? Our entrep�t trade rose from �5 million by 4�%"
_STORED_PHRASES = "“heads.” Our entrepôt trade rose from £5 million by 4�%"
_REPORT_HTML = (
    f"<p><strong>Mr A:</strong> He said {_PRINTED_PHRASES}.</p>"
    "<p><strong>Mr B:</strong> He paid £7 for a “café”.</p>"
)
_SITTING_HTML = f"<p>He said {_PRINTED_PHRASES}.</p><p>Noted.</p>"


def _seed_rows(session: Session) -> None:
    report = Report(
        volumeNo=1,
        parlNo=10,
        sittingNo=None,
        sittingDate=_SITTING_DATE,
        sno=1,
        original_title="Sample Question",
        title="Sample Question",
        reportId="report-a",
        reportType=ReportType.ORAL_ANSWER,
        content=_REPORT_HTML,
        markdown_content=get_cleaned_report_markdown(_REPORT_HTML, ReportVersion.SPRS2),
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
    )
    session.add(report)
    session.flush()
    assert report.id is not None
    session.add_all(
        Speech(
            ordinal=ordinal,
            speaker=parsed_speech.speaker,
            transcript=_to_stored_text(parsed_speech.transcript),
            kind=parsed_speech.kind,
            sitting_date=_SITTING_DATE,
            report_type=report.report_type,
            report_id=report.id,
        )
        for ordinal, parsed_speech in enumerate(
            build_report_speeches(report, {}, {}).speeches, start=1
        )
    )
    report.markdown_content = _to_stored_text(
        get_cleaned_report_markdown(_REPORT_HTML, ReportVersion.SPRS2)
    )
    session.add(
        Sitting(
            sitting_date="8-3-2005",
            parlement_no=10,
            html_full_content=_SITTING_HTML,
            markdown_content=_get_stored_sitting_markdown(),
        )
    )
    session.commit()


def _to_stored_text(text: str) -> str:
    return text.replace(_PRINTED_PHRASES, _STORED_PHRASES)


# NOTE: some stored sittings break lines where a fresh parse does not, and the write keeps those breaks.
def _get_stored_sitting_markdown() -> str:
    return _to_stored_text(get_cleaned_sitting_markdown(_SITTING_HTML)).replace(
        "\nNoted.", "\n\nNoted."
    )


def _get_stored_texts(session: Session) -> list[str]:
    session.expire_all()
    texts = [
        *session.exec(select(Speech.transcript).order_by(col(Speech.id))).all(),
        *session.exec(select(Report.markdown_content)).all(),
        *session.exec(select(Sitting.markdown_content)).all(),
    ]
    return [text for text in texts if text is not None]


@pytest.fixture
def plan_path(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Path:
    monkeypatch.setattr(apply_lost_characters_script, "engine", scratch_engine)
    monkeypatch.setattr(
        apply_lost_characters_script, "get_unlabelled_speech_ranges", list
    )
    return tmp_path / "plan.json"


def test_dry_run_writes_the_plan_file_and_no_row(
    scratch_session: Session, plan_path: Path
) -> None:
    _seed_rows(scratch_session)
    texts_before = _get_stored_texts(scratch_session)

    apply_lost_characters(plan_path, is_commit=False)

    plan = LostCharacterPlan.model_validate_json(plan_path.read_text())
    assert (
        len(plan.speech_transcripts),
        len(plan.report_markdowns),
        len(plan.sitting_markdowns),
    ) == (1, 1, 1)
    assert _get_stored_texts(scratch_session) == texts_before


def test_commit_puts_back_each_lost_character_and_no_other(
    scratch_session: Session, plan_path: Path
) -> None:
    _seed_rows(scratch_session)
    texts_before = _get_stored_texts(scratch_session)
    apply_lost_characters(plan_path, is_commit=False)

    apply_lost_characters(plan_path, is_commit=True)

    assert _get_stored_texts(scratch_session) == [
        text.replace(_STORED_PHRASES, _PRINTED_PHRASES) for text in texts_before
    ]


def test_commit_refuses_when_the_rows_changed_since_the_review(
    scratch_session: Session, plan_path: Path
) -> None:
    _seed_rows(scratch_session)
    plan_path.write_text(
        LostCharacterPlan(
            speech_transcripts=(), report_markdowns=(), sitting_markdowns=()
        ).model_dump_json()
    )
    texts_before = _get_stored_texts(scratch_session)

    with pytest.raises(
        HansardWriteCheckError, match="The plan differs from the reviewed plan"
    ):
        apply_lost_characters(plan_path, is_commit=True)

    assert _get_stored_texts(scratch_session) == texts_before


def test_plan_refuses_a_row_whose_speaker_the_parse_would_change(
    scratch_session: Session, plan_path: Path
) -> None:
    _seed_rows(scratch_session)
    speech = scratch_session.exec(select(Speech).order_by(col(Speech.id))).first()
    assert speech is not None
    speech.speaker = "Mr C"
    scratch_session.commit()

    with pytest.raises(HansardWriteCheckError, match="changes its speaker"):
        apply_lost_characters(plan_path, is_commit=False)

    assert not plan_path.exists()


def test_plan_refuses_a_row_with_another_change_in_its_words(
    scratch_session: Session, plan_path: Path
) -> None:
    _seed_rows(scratch_session)
    speech = scratch_session.exec(select(Speech).order_by(col(Speech.id))).first()
    assert speech is not None
    speech.transcript = speech.transcript.replace("He said", "They said")
    scratch_session.commit()

    with pytest.raises(
        HansardWriteCheckError, match="differs from the parse in more than"
    ):
        apply_lost_characters(plan_path, is_commit=False)

    assert not plan_path.exists()


def test_plan_finds_a_replaced_character_in_a_speech_when_the_markdown_is_already_right(
    scratch_session: Session, plan_path: Path
) -> None:
    _seed_rows(scratch_session)
    report = scratch_session.exec(select(Report)).one()
    report.markdown_content = get_cleaned_report_markdown(
        _REPORT_HTML, ReportVersion.SPRS2
    )
    scratch_session.commit()

    apply_lost_characters(plan_path, is_commit=False)

    plan = LostCharacterPlan.model_validate_json(plan_path.read_text())
    assert (len(plan.speech_transcripts), len(plan.report_markdowns)) == (1, 0)
