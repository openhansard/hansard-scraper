from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlmodel import Session, col, func, select

from database.report_recheck import ReportRecheck
from enums import ReportRecheckOutcome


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

    def get_latest_by_report_id(self, report_id: str) -> Optional[ReportRecheck]:
        statement = (
            select(ReportRecheck)
            .where(ReportRecheck.report_id == report_id)
            .order_by(
                col(ReportRecheck.checked_at).desc(), col(ReportRecheck.id).desc()
            )
            .limit(1)
        )
        return self.session.exec(statement).first()

    def get_max_checked_at_rows(self) -> list[ReportCheckedAtRow]:
        statement = select(
            ReportRecheck.report_id, func.max(ReportRecheck.checked_at)
        ).group_by(ReportRecheck.report_id)
        return [ReportCheckedAtRow(*row) for row in self.session.exec(statement).all()]

    def get_report_ids_by_outcome(self, outcome: ReportRecheckOutcome) -> list[str]:
        statement = (
            select(ReportRecheck.report_id)
            .where(ReportRecheck.outcome == outcome)
            .distinct()
            .order_by(col(ReportRecheck.report_id))
        )
        return list(self.session.exec(statement).all())

    def get_by_id(self, report_recheck_id: int) -> Optional[ReportRecheck]:
        return self.session.get(ReportRecheck, report_recheck_id)

    def get_fetched_content_hashes_by_report_id_and_outcome(
        self, report_id: str, outcome: ReportRecheckOutcome
    ) -> list[str]:
        statement = (
            select(ReportRecheck.fetched_content_hash)
            .where(
                ReportRecheck.report_id == report_id,
                ReportRecheck.outcome == outcome,
                col(ReportRecheck.fetched_content_hash).is_not(None),
            )
            .distinct()
        )
        return [
            fetched_content_hash
            for fetched_content_hash in self.session.exec(statement).all()
            if fetched_content_hash is not None
        ]
