from datetime import datetime

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session

import scripts.trace_speaker_links as trace_speaker_links_script
from database.attendance import Attendance
from database.report import Report
from database.sitting import Sitting
from database.speaker import Speaker
from database.speech import Speech
from enums import ReportType, ReportVersion
from scripts.trace_speaker_links import trace_speaker_links

_PARLIAMENT_NUMBER = 6
_MEMBER_SITTING_DATE = datetime(1986, 8, 25)
_OTHER_SITTING_DATE = datetime(1986, 8, 26)
_MEMBER = "Lim Choon Mong"
_FAR_MEMBER = "Tan Soo Khoon"
_MISSPELT_LABEL = "Mr Lim Choon Mang"
_CHAIRMAN_LABEL = "The Chairman"


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(trace_speaker_links_script, "engine", scratch_engine)
    monkeypatch.setattr(trace_speaker_links_script, "logger", recorder)
    return recorder


def _seed_speakers(session: Session) -> dict[str, Speaker]:
    name_to_speaker = {
        name: Speaker(
            name=name,
            party="PAP",
            is_legislative_assembly=False,
            parliament_number=_PARLIAMENT_NUMBER,
        )
        for name in (_MEMBER, _FAR_MEMBER)
    }
    session.add_all(name_to_speaker.values())
    session.flush()
    return name_to_speaker


def _seed_sitting(
    session: Session,
    sitting_date: datetime,
    listed_speaker: Speaker,
    label_to_linked_speaker: dict[str, Speaker],
) -> None:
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
        reportId=f"report-{sitting_date.day}",
        reportType=ReportType.MOTION,
        content=None,
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
    )
    session.add_all([sitting, report])
    session.flush()
    assert sitting.id is not None
    assert report.id is not None
    session.add(
        Attendance(
            sitting_id=sitting.id,
            speaker_name=listed_speaker.name,
            speaker_id=listed_speaker.id,
        )
    )
    session.add_all(
        [
            Speech(
                ordinal=ordinal,
                speaker=label,
                transcript="Text",
                sitting_date=sitting_date,
                report_type=report.report_type,
                report_id=report.id,
                speaker_id=linked_speaker.id,
            )
            for ordinal, (label, linked_speaker) in enumerate(
                label_to_linked_speaker.items(), start=1
            )
        ]
    )
    session.commit()


def test_a_near_miss_link_the_rule_still_gives_agrees(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    member = _seed_speakers(scratch_session)[_MEMBER]
    _seed_sitting(
        scratch_session,
        _MEMBER_SITTING_DATE,
        member,
        {f"Mr {_MEMBER}": member, _MISSPELT_LABEL: member, _CHAIRMAN_LABEL: member},
    )

    with pytest.raises(SystemExit) as system_exit:
        trace_speaker_links()

    assert system_exit.value.code == 0
    assert log_recorder.messages == [
        "Total: 3 keys, 3 rows",
        "Agree: 2 keys, 2 rows",
        "Context-linked, not re-evaluated: 1 keys, 1 rows",
        "Stale: 0 keys, 0 rows",
    ]


def test_a_near_miss_link_to_another_member_is_stale(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    name_to_speaker = _seed_speakers(scratch_session)
    member, far_member = name_to_speaker[_MEMBER], name_to_speaker[_FAR_MEMBER]
    _seed_sitting(
        scratch_session,
        _MEMBER_SITTING_DATE,
        member,
        {_MISSPELT_LABEL: far_member},
    )

    with pytest.raises(SystemExit) as system_exit:
        trace_speaker_links()

    assert system_exit.value.code == 1
    assert log_recorder.messages[-1].endswith(
        f"'{_MISSPELT_LABEL}'  P6  1986-08-25  stored [{far_member.id} '{_FAR_MEMBER}' x1]  resolved {member.id} '{_MEMBER}'"
    )


def test_a_link_the_rule_gives_at_another_sitting_only_is_stale(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    name_to_speaker = _seed_speakers(scratch_session)
    member = name_to_speaker[_MEMBER]
    _seed_sitting(
        scratch_session, _MEMBER_SITTING_DATE, member, {_MISSPELT_LABEL: member}
    )
    _seed_sitting(
        scratch_session,
        _OTHER_SITTING_DATE,
        name_to_speaker[_FAR_MEMBER],
        {_MISSPELT_LABEL: member},
    )

    with pytest.raises(SystemExit) as system_exit:
        trace_speaker_links()

    assert system_exit.value.code == 1
    assert "Agree: 1 keys, 1 rows" in log_recorder.messages
    assert log_recorder.messages[-1].endswith(
        f"'{_MISSPELT_LABEL}'  P6  -  stored [{member.id} '{_MEMBER}' x1]  resolved None None"
    )
