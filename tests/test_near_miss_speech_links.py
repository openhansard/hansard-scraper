import json
from datetime import datetime
from pathlib import Path
from typing import Optional

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

import scripts.apply_speaker_links as apply_speaker_links_script
from crud.speech import SpeechSpeakerRow
from database.attendance import Attendance
from database.report import Report
from database.sitting import Sitting
from database.speaker import Speaker
from database.speech import Speech
from enums import ReportType, ReportVersion
from populate.speaker_links import (
    link_speakers_by_report_ids_and_sitting_ids,
    populate_speaker_links,
)
from services.attendance import build_speaker_lookups
from services.speaker_link import resolve_near_miss_speech_rows
from utils.near_miss_name import SittingAttendees

_PARLIAMENT_NUMBER = 6
_SITTING_DATE = datetime(1986, 8, 25)
_LAST_SITTING_DATE = datetime(2012, 8, 13)
_FIRST_LATER_DATE = datetime(2012, 8, 14)
_MEMBER = "Lim Choon Mong"
_TWIN = "Lim Choon Meng"
_MISSPELT_LABEL = "Mr Lim Choon Mang"


def _build_speaker(name: str) -> Speaker:
    return Speaker(
        name=name,
        party="PAP",
        is_legislative_assembly=False,
        parliament_number=_PARLIAMENT_NUMBER,
    )


def _seed_report(
    scratch_session: Session,
    labels: list[str],
    listed_names: list[str],
    *,
    sitting_date: datetime = _SITTING_DATE,
    unlinked_names: tuple[str, ...] = (),
) -> tuple[Report, dict[str, Optional[int]]]:
    name_to_speaker = {name: _build_speaker(name) for name in (_MEMBER, _TWIN)}
    sitting = Sitting(
        sitting_date=f"{sitting_date.day}-{sitting_date.month}-{sitting_date.year}",
        parlement_no=_PARLIAMENT_NUMBER,
    )
    report = Report(
        volumeNo=_PARLIAMENT_NUMBER,
        parlNo=_PARLIAMENT_NUMBER,
        sittingNo=None,
        sittingDate=sitting_date,
        sno=1,
        original_title="report",
        title="report",
        reportId="report",
        reportType=ReportType.MOTION,
        content=None,
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
    )
    scratch_session.add_all([*name_to_speaker.values(), sitting, report])
    scratch_session.flush()
    name_to_speaker_id = {name: speaker.id for name, speaker in name_to_speaker.items()}
    assert sitting.id is not None
    assert report.id is not None
    scratch_session.add_all(
        [
            Attendance(
                sitting_id=sitting.id,
                speaker_name=name,
                speaker_id=name_to_speaker_id.get(name),
            )
            for name in (*listed_names, *unlinked_names)
        ]
    )
    scratch_session.add_all(
        [
            Speech(
                ordinal=ordinal,
                speaker=label,
                transcript="Text",
                sitting_date=sitting_date,
                report_type=report.report_type,
                report_id=report.id,
            )
            for ordinal, label in enumerate(labels, start=1)
        ]
    )
    scratch_session.commit()
    return report, name_to_speaker_id


def _get_stored_speaker_ids(
    scratch_session: Session, report: Report
) -> list[Optional[int]]:
    scratch_session.expire_all()
    return list(
        scratch_session.exec(
            select(Speech.speaker_id)
            .where(Speech.report_id == report.id)
            .order_by(col(Speech.ordinal))
        ).all()
    )


def _link_report(scratch_session: Session, report: Report) -> list[Optional[int]]:
    assert report.id is not None
    link_speakers_by_report_ids_and_sitting_ids(scratch_session, [report.id], [])
    return _get_stored_speaker_ids(scratch_session, report)


def test_a_misspelt_label_links_to_the_one_member_on_the_sitting_list(
    scratch_session: Session,
) -> None:
    labels = [
        _MISSPELT_LABEL,
        "Mr. Lim Choon Mang:",
        "Mr Lim Choon Mang (Tanjong Pagar)",
        "The Minister for Finance (Mr Lim Choon Mang)",
        "Mr Deputy Speaker (Mr Lim Choon Mang)",
        f"Mr {_TWIN}",
        "Mr Tan Soo Khoon",
        "The Minister for Finance",
        "Mr Speaker",
    ]
    report, name_to_speaker_id = _seed_report(scratch_session, labels, [_MEMBER])
    member_id = name_to_speaker_id[_MEMBER]

    assert _link_report(scratch_session, report) == [
        *[member_id] * 5,
        name_to_speaker_id[_TWIN],
        None,
        None,
        None,
    ]
    assert (
        scratch_session.exec(select(Speech.speaker).order_by(col(Speech.ordinal))).all()
        == labels
    )


@pytest.mark.parametrize("listed_names", [[], [_MEMBER, _TWIN]])
def test_two_members_near_the_label_leave_it_unlinked(
    scratch_session: Session, listed_names: list[str]
) -> None:
    report, _ = _seed_report(scratch_session, [_MISSPELT_LABEL], listed_names)

    assert _link_report(scratch_session, report) == [None]


def test_an_unlinked_list_entry_near_the_label_leaves_it_unlinked(
    scratch_session: Session,
) -> None:
    report, _ = _seed_report(
        scratch_session,
        [_MISSPELT_LABEL],
        [_MEMBER],
        unlinked_names=("Lim Choon Mung",),
    )

    assert _link_report(scratch_session, report) == [None]


def test_a_member_only_another_list_of_the_parliament_holds_leaves_it_unlinked(
    scratch_session: Session,
) -> None:
    report, name_to_speaker_id = _seed_report(
        scratch_session, [_MISSPELT_LABEL], [_MEMBER]
    )
    other_sitting = Sitting(sitting_date="26-8-1986", parlement_no=_PARLIAMENT_NUMBER)
    scratch_session.add(other_sitting)
    scratch_session.flush()
    assert other_sitting.id is not None
    scratch_session.add(
        Attendance(
            sitting_id=other_sitting.id,
            speaker_name=_TWIN,
            speaker_id=name_to_speaker_id[_TWIN],
        )
    )
    scratch_session.commit()

    assert _link_report(scratch_session, report) == [None]


@pytest.mark.parametrize(
    ("sitting_date", "is_linked"),
    [(_LAST_SITTING_DATE, True), (_FIRST_LATER_DATE, False)],
)
def test_the_refresh_links_no_misspelt_label_after_the_older_system(
    scratch_session: Session, sitting_date: datetime, is_linked: bool
) -> None:
    report, name_to_speaker_id = _seed_report(
        scratch_session, [_MISSPELT_LABEL], [_MEMBER], sitting_date=sitting_date
    )

    assert _link_report(scratch_session, report) == [
        name_to_speaker_id[_MEMBER] if is_linked else None
    ]


def test_stage_8_runs_the_pass(scratch_session: Session) -> None:
    report, name_to_speaker_id = _seed_report(
        scratch_session, [_MISSPELT_LABEL], [_MEMBER]
    )

    populate_speaker_links(scratch_session)

    assert _get_stored_speaker_ids(scratch_session, report) == [
        name_to_speaker_id[_MEMBER]
    ]


def test_the_link_plan_holds_the_row(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_speaker_links_script, "engine", scratch_engine)
    report, name_to_speaker_id = _seed_report(
        scratch_session, [_MISSPELT_LABEL], [_MEMBER]
    )
    plan_path = tmp_path / "plan.json"

    apply_speaker_links_script.apply_speaker_links(plan_path, is_commit=False)

    assert list(
        json.loads(plan_path.read_text())["speech_id_to_speaker_id"].values()
    ) == [name_to_speaker_id[_MEMBER]]
    assert _get_stored_speaker_ids(scratch_session, report) == [None]


@pytest.mark.parametrize(
    ("label", "speaker_name", "parliament_number", "sitting_date"),
    [
        ("Mr Wong Kan Song", "Wong Kan Seng", 6, datetime(1985, 3, 5)),
        ("Mr Teh Cheang Won", "Teh Cheang Wan", 6, datetime(1985, 3, 6)),
        (
            "Mr R. Sinnakarupan (Kreta Ayer-Tanglin)",
            "Sinnakaruppan, R",
            9,
            datetime(1997, 7, 24),
        ),
        ("Mr Gerald Ee (Nominated Member)", "Ee, Gerard", 9, datetime(2000, 3, 7)),
        (
            "Mr Kenneth Chen Khoon Lap",
            "Chen Koon Lap, Kenneth",
            9,
            datetime(2001, 3, 16),
        ),
    ],
)
def test_a_misprint_the_record_holds_links(
    label: str, speaker_name: str, parliament_number: int, sitting_date: datetime
) -> None:
    speakers = [
        Speaker(
            id=speaker_id,
            name=name,
            party="PAP",
            is_legislative_assembly=False,
            parliament_number=parliament_number,
        )
        for speaker_id, name in ((1, speaker_name), (2, _MEMBER))
    ]

    assert resolve_near_miss_speech_rows(
        [SpeechSpeakerRow(1, label, parliament_number, sitting_date)],
        {
            sitting_date.date(): SittingAttendees(
                sitting_date.date(), frozenset({1, 2}), (), frozenset({1, 2})
            )
        },
        build_speaker_lookups(speakers, []),
    ) == {1: 1}
