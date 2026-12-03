from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session, col, func, select

from database.report_recheck import ReportRecheck


@dataclass(frozen=True)
class ReportCheckedAtRow:
    report_id: str
    checked_at: datetime


class CRUDReportRecheck:
    def __init__(self, session: Session):
        self.session = session

    def create_many(self, report_rechecks: list[ReportRecheck]) -> None:
        self.session.add_all(report_rechecks)
        self.session.commit()

    def get_by_report_id(self, report_id: str) -> list[ReportRecheck]:
        statement = (
            select(ReportRecheck)
            .where(ReportRecheck.report_id == report_id)
            .order_by(col(ReportRecheck.checked_at), col(ReportRecheck.id))
        )
        return list(self.session.exec(statement).all())

    def get_max_checked_at_rows(self) -> list[ReportCheckedAtRow]:
        statement = select(
            ReportRecheck.report_id, func.max(ReportRecheck.checked_at)
        ).group_by(ReportRecheck.report_id)
        return [ReportCheckedAtRow(*row) for row in self.session.exec(statement).all()]
