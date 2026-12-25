import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

import scripts.apply_fresh_parse as apply_fresh_parse_script
import scripts.apply_speaker_links as apply_speaker_links_script
from database.attendance import Attendance
from database.attendance_office import AttendanceOffice
from database.report import Report
from database.sitting import Sitting
from database.speaker import Speaker
from database.speech import Speech
from enums import ReportType, ReportVersion, SpeechKind
from populate.speaker_links import link_speakers_by_report_ids_and_sitting_ids
from scripts.check_office_holder_links import (
    OfficeHolderOutcome,
    get_office_holder_faults,
    get_office_holder_rows,
)
from services.speaker_link import get_office_only_label_key
from utils.markdown_parser import get_cleaned_report_markdown
from utils.office import fold_office

_PARLIAMENT_NUMBER = 14
_SITTING_DATE = datetime(2025, 4, 2)
_SITTING_DATE_KEY = "2-4-2025"
_FINANCE = "Minister for Finance"
_FINANCE_LABEL = "The Minister for Finance"
_FOREIGN_AND_LABOUR = "Minister for Foreign Affairs and Minister for Labour"
_FOREIGN_AND_LABOUR_LABEL = f"The {_FOREIGN_AND_LABOUR}"
_HOLDER = "Goh Keng Swee"
_OTHER = "Lim Kim San"
_CHIEF_SECRETARY_LINE = (
    "The Honourable Mr W. A. C. Goode, C.M.G., Chief Secretary (ex-officio)."
)
_CHIEF_SECRETARY_NAME = "Goode, W.A.C."


@dataclass(frozen=True)
class _Entry:
    name: str
    office: str
    is_present: bool = True
    is_linked: bool = True
    printed_line: Optional[str] = None


@dataclass(frozen=True)
class _Pair:
    sitting_date: str
    holder_office: str
    holder_name: str
    holder_is_present: bool
    stand_in_name: str
    stand_in_office: str
    stand_in_is_present: bool


_SAME_DAY_PAIRS = (
    _Pair(
        "7-5-1970",
        _FINANCE,
        "Goh Keng Swee",
        False,
        "Lim Kim San",
        "Minister for Defence and Acting Minister for Finance",
        True,
    ),
    _Pair(
        "7-5-1970",
        "Minister for Health",
        "Chua Sian Chin",
        False,
        "Jek Yeun Thong",
        "Minister for Culture and Acting Minister for Health",
        True,
    ),
    _Pair(
        "21-5-1970",
        "Minister for Health",
        "Chua Sian Chin",
        False,
        "Jek Yeun Thong",
        "Minister for Culture and Acting Minister for Health",
        True,
    ),
    _Pair(
        "21-5-1970",
        "Minister for Social Affairs",
        "Othman Bin Wok",
        False,
        "Barker Ewan",
        "Minister for Law and National Development, Acting Minister for Social Affairs, and Leader of the House",
        True,
    ),
    _Pair(
        "25-7-1957",
        "Chief Secretary",
        "Goode Walter",
        True,
        "Stewart Stanley",
        "Chief Secretary (Acting)",
        True,
    ),
    _Pair(
        "2-6-1972",
        "Minister for Communications",
        "Yong Nyuk Lin",
        False,
        "Toh Chin Chye",
        "Minister for Science and Technology, and Acting Minister for Communications",
        True,
    ),
    _Pair(
        "17-3-1975",
        "Minister for Foreign Affairs",
        "Rajaratnam Sinnathamby",
        False,
        "Barker Ewan",
        "Minister for Law and National Development and Leader of the House, and Acting Minister for Foreign Affairs",
        True,
    ),
    _Pair(
        "19-3-1975",
        "Minister for Foreign Affairs",
        "Rajaratnam Sinnathamby",
        False,
        "Barker Ewan",
        "Minister for Law and National Development and Leader of the House, and Acting Minister for Foreign Affairs",
        True,
    ),
    _Pair(
        "20-3-1975",
        "Minister for Foreign Affairs",
        "Rajaratnam Sinnathamby",
        False,
        "Barker Ewan",
        "Minister for Law and National Development and Leader of the House, and Acting Minister for Foreign Affairs",
        True,
    ),
    _Pair(
        "21-3-1975",
        "Minister for Foreign Affairs",
        "Rajaratnam Sinnathamby",
        False,
        "Barker Ewan",
        "Minister for Law and National Development and Leader of the House, and Acting Minister for Foreign Affairs",
        True,
    ),
    _Pair(
        "24-3-1975",
        "Minister for Foreign Affairs",
        "Rajaratnam Sinnathamby",
        False,
        "Barker Ewan",
        "Minister for Law and National Development and Leader of the House, and Acting Minister for Foreign Affairs",
        True,
    ),
    _Pair(
        "25-3-1975",
        "Minister for Foreign Affairs",
        "Rajaratnam Sinnathamby",
        False,
        "Barker Ewan",
        "Minister for Law and National Development and Leader of the House, and Acting Minister for Foreign Affairs",
        False,
    ),
    _Pair(
        "11-11-1975",
        "Minister for Culture",
        "Jek Yeun Thong",
        False,
        "Lee Khoon Choy",
        "Minister of State for Foreign Affairs and Acting Minister for Culture",
        True,
    ),
    _Pair(
        "29-6-1977",
        "Minister for Social Affairs",
        "Othman Bin Wok",
        True,
        "Toh Chin Chye",
        "Minister for Health and Acting Minister for Social Affairs",
        True,
    ),
    _Pair(
        "2-9-1977",
        _FINANCE,
        "Hon Sui Sen",
        False,
        "Lim Kim San",
        "Minister for National Development and Communications and Acting Minister for Finance",
        True,
    ),
    _Pair(
        "15-5-1979",
        "Minister for Health",
        "Toh Chin Chye",
        False,
        "Dhanabalan Suppiah",
        "Senior Minister of State, Ministry of Foreign Affairs and Acting Minister for Health",
        True,
    ),
)


def _build_speaker(name: str) -> Speaker:
    return Speaker(
        name=name,
        party="PAP",
        is_legislative_assembly=False,
        parliament_number=_PARLIAMENT_NUMBER,
    )


def _build_report(html: Optional[str] = None) -> Report:
    return Report(
        volumeNo=_PARLIAMENT_NUMBER,
        parlNo=_PARLIAMENT_NUMBER,
        sittingNo=None,
        sittingDate=_SITTING_DATE,
        sno=1,
        original_title="report",
        title="report",
        reportId="report",
        reportType=ReportType.MOTION,
        content=html,
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS3,
        markdown_content=(
            None
            if html is None
            else get_cleaned_report_markdown(html, ReportVersion.SPRS3)
        ),
    )


def _get_entry_line(entry: _Entry) -> str:
    if entry.printed_line is not None:
        return entry.printed_line
    return f"Mr {entry.name} (Aljunied), {entry.office}."


def _build_attendance_markdown(entries: list[_Entry]) -> str:
    present_lines = [_get_entry_line(entry) for entry in entries if entry.is_present]
    absent_lines = [_get_entry_line(entry) for entry in entries if not entry.is_present]
    return "\n".join(["PRESENT:", *present_lines, "ABSENT:", *absent_lines, ""])


def _seed_sitting(
    scratch_session: Session, entries: list[_Entry]
) -> dict[str, Speaker]:
    name_to_speaker = {entry.name: _build_speaker(entry.name) for entry in entries}
    sitting = Sitting(
        sitting_date=_SITTING_DATE_KEY,
        parlement_no=_PARLIAMENT_NUMBER,
        markdown_content=_build_attendance_markdown(entries),
    )
    scratch_session.add_all([*name_to_speaker.values(), sitting])
    scratch_session.flush()
    assert sitting.id is not None
    attendances = [
        Attendance(
            sitting_id=sitting.id,
            speaker_name=entry.name,
            speaker_id=name_to_speaker[entry.name].id if entry.is_linked else None,
        )
        for entry in entries
    ]
    for attendance, entry in zip(attendances, entries):
        attendance.is_present = entry.is_present
    scratch_session.add_all(attendances)
    scratch_session.flush()
    return name_to_speaker


def _add_speech(
    scratch_session: Session,
    report: Report,
    ordinal: int,
    label: Optional[str],
    *,
    kind: SpeechKind = SpeechKind.SPEECH,
    speaker_id: Optional[int] = None,
    transcript: str = "The figures are annexed.",
) -> None:
    assert report.id is not None
    scratch_session.add(
        Speech(
            ordinal=ordinal,
            speaker=label,
            transcript=transcript,
            kind=kind,
            speaker_id=speaker_id,
            sitting_date=_SITTING_DATE,
            report_type=report.report_type,
            report_id=report.id,
        )
    )


def _get_stored_speaker_ids(scratch_session: Session, report: Report) -> list:
    scratch_session.expire_all()
    return list(
        scratch_session.exec(
            select(Speech.speaker_id)
            .where(Speech.report_id == report.id)
            .order_by(col(Speech.ordinal))
        ).all()
    )


def _link_label(
    scratch_session: Session, label: str, entries: list[_Entry]
) -> tuple[Optional[int], dict[str, Speaker]]:
    name_to_speaker = _seed_sitting(scratch_session, entries)
    report = _build_report()
    scratch_session.add(report)
    scratch_session.flush()
    _add_speech(scratch_session, report, 1, label)
    scratch_session.commit()

    assert report.id is not None
    link_speakers_by_report_ids_and_sitting_ids(scratch_session, [report.id], [])

    return _get_stored_speaker_ids(scratch_session, report)[0], name_to_speaker


_FINANCE_ENTRY = _Entry(_HOLDER, _FINANCE)
_PARLIAMENTARY_SECRETARY_ENTRY = _Entry(
    "Ramaswamy Sundaram", "Parliamentary Secretary to the Minister for Finance"
)


@pytest.mark.parametrize(
    ("label", "entries", "holder_name"),
    [
        pytest.param(
            _FINANCE_LABEL,
            [_FINANCE_ENTRY, _PARLIAMENTARY_SECRETARY_ENTRY],
            _HOLDER,
            id="finance beside a parliamentary secretary",
        ),
        pytest.param(
            "Prime Minister",
            [_Entry("Lee Kuan Yew", "Prime Minister")],
            "Lee Kuan Yew",
            id="bare prime minister",
        ),
        pytest.param(
            "The Chief Secretary",
            [
                _Entry(
                    _CHIEF_SECRETARY_NAME,
                    "Chief Secretary",
                    printed_line=_CHIEF_SECRETARY_LINE,
                )
            ],
            _CHIEF_SECRETARY_NAME,
            id="ex-officio chief secretary",
        ),
        pytest.param(
            _FOREIGN_AND_LABOUR_LABEL,
            [
                _Entry("Rajaratnam Sinnathamby", _FOREIGN_AND_LABOUR),
                _Entry(
                    "Wee Toon Boon",
                    "Acting Minister for Culture and Minister of State for Defence",
                ),
            ],
            "Rajaratnam Sinnathamby",
            id="compound label beside an acting entry for other offices",
        ),
    ],
)
def test_an_office_only_label_links_to_the_one_present_holder(
    scratch_session: Session,
    label: str,
    entries: list[_Entry],
    holder_name: str,
) -> None:
    speaker_id, name_to_speaker = _link_label(scratch_session, label, entries)

    assert speaker_id == name_to_speaker[holder_name].id


@pytest.mark.parametrize(
    ("label", "entries"),
    [
        pytest.param(
            _FINANCE_LABEL,
            [_PARLIAMENTARY_SECRETARY_ENTRY],
            id="only a parliamentary secretary prints the office",
        ),
        pytest.param(
            _FINANCE_LABEL,
            [_FINANCE_ENTRY, _Entry(_OTHER, _FINANCE)],
            id="two members print the office",
        ),
        pytest.param(
            _FINANCE_LABEL,
            [_FINANCE_ENTRY, _Entry(_OTHER, f"Acting {_FINANCE}")],
            id="an acting entry sits beside the holder",
        ),
        pytest.param(
            _FINANCE_LABEL,
            [
                _Entry(_HOLDER, _FINANCE, is_present=False),
                _Entry(_OTHER, "Minister for Defence and Acting Minister for Finance"),
            ],
            id="7 May 1970: holder absent, a compound acting entry",
        ),
        pytest.param(
            "The Chief Secretary",
            [
                _Entry("Goode Walter", "Chief Secretary"),
                _Entry("Stewart Stanley", "Chief Secretary (Acting)"),
            ],
            id="25 Jul 1957: both print present, one acting after the office",
        ),
        pytest.param(
            _FINANCE_LABEL,
            [_Entry(_HOLDER, _FINANCE, is_present=False)],
            id="holder printed absent, no stand-in printed",
        ),
        pytest.param(
            "The Deputy Prime Minister",
            [_Entry("Toh Chin Chye", "Deputy Prime Minister and Leader of the House")],
            id="38907: the printed office is longer than the label",
        ),
        pytest.param(
            _FINANCE_LABEL,
            [],
            id="no attendance entry for the sitting",
        ),
        pytest.param(
            _FINANCE_LABEL,
            [_Entry(_HOLDER, _FINANCE, is_linked=False)],
            id="the printed holder has no linked attendance row",
        ),
        pytest.param(
            _FOREIGN_AND_LABOUR_LABEL,
            [
                _Entry("Rajaratnam Sinnathamby", _FOREIGN_AND_LABOUR),
                _Entry(_OTHER, "Acting Minister for Labour"),
            ],
            id="compound label, an acting entry for one half",
        ),
        pytest.param(
            _FINANCE_LABEL,
            [
                _FINANCE_ENTRY,
                _Entry(
                    _OTHER,
                    "Minister for Defence and Acting Minister for Finance",
                    is_linked=False,
                ),
            ],
            id="a stand-in whose attendance row is unlinked",
        ),
        pytest.param(
            _FINANCE_LABEL,
            [_FINANCE_ENTRY, _Entry(_OTHER, _FINANCE, is_linked=False)],
            id="a second member prints the office on an unlinked row",
        ),
        pytest.param(
            "The Acting Minister for Manpower (Ang Mo Kio)",
            [_Entry("Lau Jasmin", "Acting Minister for Manpower")],
            id="a label with a bracket",
        ),
        pytest.param(
            "The Speaker",
            [_Entry("Seah Kian Peng", "Speaker")],
            id="a chair form",
        ),
    ],
)
def test_an_office_only_label_stays_unlinked_when_the_evidence_is_not_one_present_holder(
    scratch_session: Session, label: str, entries: list[_Entry]
) -> None:
    speaker_id, _ = _link_label(scratch_session, label, entries)

    assert speaker_id is None


@pytest.mark.parametrize(
    "pair",
    _SAME_DAY_PAIRS,
    ids=[
        f"{pair.sitting_date} {pair.holder_name}, {pair.holder_office}"
        for pair in _SAME_DAY_PAIRS
    ],
)
def test_a_real_holder_and_stand_in_pair_never_credits_the_holder(
    scratch_session: Session, pair: _Pair
) -> None:
    speaker_id, _ = _link_label(
        scratch_session,
        f"The {pair.holder_office}",
        [
            _Entry(pair.holder_name, pair.holder_office, pair.holder_is_present),
            _Entry(pair.stand_in_name, pair.stand_in_office, pair.stand_in_is_present),
        ],
    )

    assert speaker_id is None


@pytest.mark.parametrize(
    "pair",
    _SAME_DAY_PAIRS,
    ids=[
        f"{pair.sitting_date} {pair.holder_name}, {pair.holder_office}"
        for pair in _SAME_DAY_PAIRS
    ],
)
def test_the_stand_in_step_alone_refuses_a_holder_printed_present(
    scratch_session: Session, pair: _Pair
) -> None:
    speaker_id, _ = _link_label(
        scratch_session,
        f"The {pair.holder_office}",
        [
            _Entry(pair.holder_name, pair.holder_office),
            _Entry(pair.stand_in_name, pair.stand_in_office, pair.stand_in_is_present),
        ],
    )

    assert speaker_id is None


@pytest.mark.parametrize(
    "pair",
    _SAME_DAY_PAIRS,
    ids=[
        f"{pair.sitting_date} {pair.holder_name}, {pair.holder_office}"
        for pair in _SAME_DAY_PAIRS
    ],
)
def test_the_same_holder_links_once_the_stand_in_is_gone(
    scratch_session: Session, pair: _Pair
) -> None:
    speaker_id, name_to_speaker = _link_label(
        scratch_session,
        f"The {pair.holder_office}",
        [_Entry(pair.holder_name, pair.holder_office)],
    )

    assert speaker_id == name_to_speaker[pair.holder_name].id


def test_a_linked_row_a_row_of_another_kind_and_a_labelled_name_stay_as_they_are(
    scratch_session: Session,
) -> None:
    name_to_speaker = _seed_sitting(scratch_session, [_FINANCE_ENTRY])
    other = _build_speaker(_OTHER)
    scratch_session.add(other)
    scratch_session.flush()
    report = _build_report()
    scratch_session.add(report)
    scratch_session.flush()
    _add_speech(scratch_session, report, 1, _FINANCE_LABEL, speaker_id=other.id)
    _add_speech(scratch_session, report, 2, _FINANCE_LABEL, kind=SpeechKind.PROCEDURAL)
    _add_speech(scratch_session, report, 3, None)
    _add_speech(scratch_session, report, 4, _FINANCE_LABEL)
    scratch_session.commit()

    assert report.id is not None
    link_speakers_by_report_ids_and_sitting_ids(scratch_session, [report.id], [])

    assert _get_stored_speaker_ids(scratch_session, report) == [
        other.id,
        None,
        None,
        name_to_speaker[_HOLDER].id,
    ]


def test_a_sitting_with_no_attendance_office_rows_still_links(
    scratch_session: Session,
) -> None:
    speaker_id, name_to_speaker = _link_label(
        scratch_session, _FINANCE_LABEL, [_FINANCE_ENTRY]
    )

    assert scratch_session.exec(select(AttendanceOffice)).all() == []
    assert speaker_id == name_to_speaker[_HOLDER].id


def test_the_speaker_link_plan_holds_the_office_holder_links(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_speaker_links_script, "engine", scratch_engine)
    name_to_speaker = _seed_sitting(scratch_session, [_FINANCE_ENTRY])
    report = _build_report()
    scratch_session.add(report)
    scratch_session.flush()
    _add_speech(scratch_session, report, 1, _FINANCE_LABEL)
    scratch_session.commit()
    plan_path = tmp_path / "plan.json"

    apply_speaker_links_script.apply_speaker_links(plan_path, is_commit=False)

    stored_speech_id = scratch_session.exec(
        select(Speech.id).where(Speech.report_id == report.id)
    ).one()
    assert json.loads(plan_path.read_text()) == {
        "speech_id_to_speaker_id": {str(stored_speech_id): name_to_speaker[_HOLDER].id},
        "attendance_id_to_speaker_id": {},
    }


def test_a_fresh_parse_keeps_the_office_holder_link(
    scratch_engine: Engine,
    scratch_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(apply_fresh_parse_script, "engine", scratch_engine)
    name_to_speaker = _seed_sitting(scratch_session, [_FINANCE_ENTRY])
    report = _build_report(
        html=f"<p><strong>{_FINANCE_LABEL}</strong>:&nbsp;The figures are annexed.</p>"
    )
    scratch_session.add(report)
    scratch_session.flush()
    _add_speech(scratch_session, report, 1, _FINANCE_LABEL, transcript="Stale text.")
    scratch_session.commit()
    plan_path = tmp_path / "plan.json"
    held_path = tmp_path / "held.json"
    held_path.write_text("[]")
    apply_fresh_parse_script.apply_fresh_parse(
        plan_path, held_path, [], is_commit=False
    )

    apply_fresh_parse_script.apply_fresh_parse(plan_path, held_path, [], is_commit=True)

    assert _get_stored_speaker_ids(scratch_session, report) == [
        name_to_speaker[_HOLDER].id
    ]


@pytest.mark.parametrize(
    ("office_printed", "folded"),
    [
        ("The Minister for Finance", "minister for finance"),
        ("Minister for Finance.", "minister for finance"),
        (
            "Minister-in-charge of  Muslim Affairs",
            "minister in charge of muslim affairs",
        ),
        ("Chief Secretary (Acting)", "chief secretary acting"),
        ("Acting Minister for Health", "acting minister for health"),
        ("Theatre Licensing Officer", "theatre licensing officer"),
    ],
)
def test_the_fold_lowers_case_drops_punctuation_and_a_leading_the(
    office_printed: str, folded: str
) -> None:
    assert fold_office(office_printed) == folded


@pytest.mark.parametrize(
    ("label", "key"),
    [
        ("The Minister for Finance", "minister for finance"),
        ("Prime Minister", "prime minister"),
        ("The Clerk", "clerk"),
        ("The Acting Minister for Manpower (Jasmin Lau)", None),
        ("The Speaker", None),
        ("Mr Speaker", None),
        ("Mr Pritam Singh", None),
        ("Mr Goh Keng Swee (The Minister for Finance)", None),
    ],
)
def test_only_a_label_that_prints_an_office_and_no_name_has_a_key(
    label: str, key: Optional[str]
) -> None:
    assert get_office_only_label_key(label) == key


def _get_back_test_outcomes(
    scratch_session: Session,
    entries: list[_Entry],
    linked_name: str,
    label: str = "The Prime Minister",
) -> list[OfficeHolderOutcome]:
    name_to_speaker = _seed_sitting(scratch_session, entries)
    report = _build_report()
    scratch_session.add(report)
    scratch_session.flush()
    _add_speech(
        scratch_session, report, 1, label, speaker_id=name_to_speaker[linked_name].id
    )
    scratch_session.commit()

    return [
        office_holder_row.outcome
        for office_holder_row in get_office_holder_rows(scratch_session)
    ]


def test_the_back_test_reads_a_stored_link_that_agrees_with_a_present_holder(
    scratch_session: Session,
) -> None:
    outcomes = _get_back_test_outcomes(
        scratch_session, [_Entry("Lee Kuan Yew", "Prime Minister")], "Lee Kuan Yew"
    )

    assert outcomes == [OfficeHolderOutcome.AGREE_PRESENT]


def test_the_back_test_flags_the_1_august_1986_shape_as_agreeing_with_an_absent_holder(
    scratch_session: Session,
) -> None:
    outcomes = _get_back_test_outcomes(
        scratch_session,
        [
            _Entry("Lee Kuan Yew", "Prime Minister", is_present=False),
            _Entry(
                "Goh Chok Tong",
                "First Deputy Prime Minister and Minister for Defence",
            ),
        ],
        "Lee Kuan Yew",
    )

    assert outcomes == [OfficeHolderOutcome.AGREE_ABSENT]
    assert len(get_office_holder_faults(get_office_holder_rows(scratch_session))) == 1


def test_the_back_test_flags_a_link_shifted_to_another_member_as_a_disagreement(
    scratch_session: Session,
) -> None:
    outcomes = _get_back_test_outcomes(
        scratch_session,
        [
            _Entry("Lee Kuan Yew", "Prime Minister"),
            _Entry("Goh Chok Tong", "Minister for Defence"),
        ],
        "Goh Chok Tong",
    )

    assert outcomes == [OfficeHolderOutcome.DISAGREE]
    assert len(get_office_holder_faults(get_office_holder_rows(scratch_session))) == 1


def test_the_back_test_finds_no_holder_beside_a_stand_in_or_without_an_entry(
    scratch_session: Session,
) -> None:
    outcomes = _get_back_test_outcomes(
        scratch_session,
        [
            _Entry(_HOLDER, _FINANCE, is_present=False),
            _Entry(_OTHER, "Minister for Defence and Acting Minister for Finance"),
        ],
        _HOLDER,
        _FINANCE_LABEL,
    )

    assert outcomes == [OfficeHolderOutcome.NO_HOLDER]
    assert get_office_holder_faults(get_office_holder_rows(scratch_session)) == []
