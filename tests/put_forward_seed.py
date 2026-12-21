from datetime import datetime
from typing import Optional

from sqlmodel import Session

from database.report import Report
from database.speaker import Speaker
from database.speech import Speech
from enums import ReportType, ReportVersion, SpeechKind

PARLIAMENT_NUMBER = 14
MOTION_LINE = "Mr Speaker, Sir, I beg to move, That this House urges the Government to review the matter."
MATTER_LINE = "Mr Speaker, I would like to declare my interest."


def seed_speaker(session: Session, name: str) -> int:
    speaker = Speaker(
        name=name,
        party="PAP",
        is_legislative_assembly=False,
        parliament_number=PARLIAMENT_NUMBER,
    )
    session.add(speaker)
    session.commit()
    assert speaker.id is not None
    return speaker.id


def seed_report(
    session: Session,
    sprs_report_id: str,
    report_type: ReportType,
    sitting_date: datetime,
    title: str,
    lines: list[tuple[str, SpeechKind, Optional[int]]],
) -> int:
    report = Report(
        volumeNo=1,
        parlNo=PARLIAMENT_NUMBER,
        sittingNo=None,
        sittingDate=sitting_date,
        sno=1,
        original_title=title,
        title=title,
        reportId=sprs_report_id,
        reportType=report_type.value,
        content=None,
        markdown_content=None,
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS3,
    )
    session.add(report)
    session.flush()
    assert report.id is not None
    session.add_all(
        Speech(
            ordinal=ordinal,
            speaker="Mr Louis Ng Kok Kwang (Nee Soon)",
            speaker_id=speaker_id,
            kind=kind,
            transcript=transcript,
            sitting_date=sitting_date,
            report_type=report.report_type,
            report_id=report.id,
        )
        for ordinal, (transcript, kind, speaker_id) in enumerate(lines, start=1)
    )
    session.commit()
    return report.id
