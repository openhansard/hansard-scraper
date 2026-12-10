from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlmodel import Session, col, delete, select

from database.report import Report
from database.report_asker import ReportAsker
from database.speaker import Speaker
from enums import ReportAskerSource


@dataclass(frozen=True)
class ReportAskerRow:
    report_id: int
    source: ReportAskerSource
    speaker_id: Optional[int]
    reader_printed_name: Optional[str]
    ordinal: int
    printed_name: str
    reader_speaker_id: Optional[int]


@dataclass(frozen=True)
class ReportAskerCreditRow:
    id: int
    report_id: int
    source: ReportAskerSource
    printed_name: str
    person_id: int


class CRUDReportAsker:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, report_askers: list[ReportAsker]) -> None:
        self.session.add_all(report_askers)
        self.session.flush()

    def get_rows_by_report_ids(self, report_ids: list[int]) -> list[ReportAskerRow]:
        statement = (
            select(
                ReportAsker.report_id,
                ReportAsker.source,
                ReportAsker.speaker_id,
                ReportAsker.reader_printed_name,
                ReportAsker.ordinal,
                ReportAsker.printed_name,
                ReportAsker.reader_speaker_id,
            )
            .where(col(ReportAsker.report_id).in_(report_ids))
            .order_by(ReportAsker.report_id, ReportAsker.ordinal)
        )
        return [ReportAskerRow(*row) for row in self.session.exec(statement).all()]

    def get_credit_rows(self) -> list[ReportAskerCreditRow]:
        statement = (
            select(
                ReportAsker.id,
                ReportAsker.report_id,
                ReportAsker.source,
                ReportAsker.printed_name,
                Speaker.person_id,
            )
            .join(Speaker, col(Speaker.id) == col(ReportAsker.speaker_id))
            .where(col(Speaker.person_id).is_not(None))
            .order_by(ReportAsker.id)
        )
        return [
            ReportAskerCreditRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_credit_rows_by_report_ids(
        self, report_ids: list[int]
    ) -> list[ReportAskerCreditRow]:
        statement = (
            select(
                ReportAsker.id,
                ReportAsker.report_id,
                ReportAsker.source,
                ReportAsker.printed_name,
                Speaker.person_id,
            )
            .join(Speaker, col(Speaker.id) == col(ReportAsker.speaker_id))
            .where(col(Speaker.person_id).is_not(None))
            .where(col(ReportAsker.report_id).in_(report_ids))
            .order_by(ReportAsker.id)
        )
        return [
            ReportAskerCreditRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_credit_rows_by_person_ids_and_sitting_date_between(
        self,
        person_ids: list[int],
        first_sitting_date: datetime,
        last_sitting_date: datetime,
    ) -> list[ReportAskerCreditRow]:
        statement = (
            select(
                ReportAsker.id,
                ReportAsker.report_id,
                ReportAsker.source,
                ReportAsker.printed_name,
                Speaker.person_id,
            )
            .join(Speaker, col(Speaker.id) == col(ReportAsker.speaker_id))
            .join(Report, col(Report.id) == col(ReportAsker.report_id))
            .where(col(Speaker.person_id).in_(person_ids))
            .where(
                col(Report.sitting_date).between(first_sitting_date, last_sitting_date)
            )
            .order_by(ReportAsker.id)
        )
        return [
            ReportAskerCreditRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_credit_rows_by_person_ids_and_sitting_dates(
        self, person_ids: list[int], sitting_dates: list[datetime]
    ) -> list[ReportAskerCreditRow]:
        statement = (
            select(
                ReportAsker.id,
                ReportAsker.report_id,
                ReportAsker.source,
                ReportAsker.printed_name,
                Speaker.person_id,
            )
            .join(Speaker, col(Speaker.id) == col(ReportAsker.speaker_id))
            .join(Report, col(Report.id) == col(ReportAsker.report_id))
            .where(col(Speaker.person_id).in_(person_ids))
            .where(col(Report.sitting_date).in_(sitting_dates))
            .order_by(ReportAsker.id)
        )
        return [
            ReportAskerCreditRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_ids_by_report_ids(self, report_ids: list[int]) -> list[int]:
        statement = (
            select(ReportAsker.id)
            .where(col(ReportAsker.report_id).in_(report_ids))
            .order_by(ReportAsker.id)
        )
        return list(self.session.exec(statement).all())

    def delete_by_report_ids(self, report_ids: list[int]) -> int:
        statement = delete(ReportAsker).where(
            col(ReportAsker.report_id).in_(report_ids)
        )

        return self.session.exec(statement).rowcount
