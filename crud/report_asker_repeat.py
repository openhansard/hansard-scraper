from dataclasses import dataclass

from sqlmodel import Session, col, delete, select

from database.report_asker_repeat import ReportAskerRepeat
from enums import RepeatKind, RepeatRule


@dataclass(frozen=True)
class ReportAskerRepeatRow:
    id: int
    report_asker_id: int
    kept_report_id: int
    rule: RepeatRule
    kind: RepeatKind


class CRUDReportAskerRepeat:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, report_asker_repeats: list[ReportAskerRepeat]) -> None:
        self.session.add_all(report_asker_repeats)
        self.session.flush()

    def get_rows(self) -> list[ReportAskerRepeatRow]:
        statement = select(
            ReportAskerRepeat.id,
            ReportAskerRepeat.report_asker_id,
            ReportAskerRepeat.kept_report_id,
            ReportAskerRepeat.rule,
            ReportAskerRepeat.kind,
        ).order_by(ReportAskerRepeat.id)
        return [
            ReportAskerRepeatRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_rows_by_report_asker_ids(
        self, report_asker_ids: list[int]
    ) -> list[ReportAskerRepeatRow]:
        statement = (
            select(
                ReportAskerRepeat.id,
                ReportAskerRepeat.report_asker_id,
                ReportAskerRepeat.kept_report_id,
                ReportAskerRepeat.rule,
                ReportAskerRepeat.kind,
            )
            .where(col(ReportAskerRepeat.report_asker_id).in_(report_asker_ids))
            .order_by(ReportAskerRepeat.id)
        )
        return [
            ReportAskerRepeatRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_rows_by_kept_report_ids(
        self, report_ids: list[int]
    ) -> list[ReportAskerRepeatRow]:
        statement = (
            select(
                ReportAskerRepeat.id,
                ReportAskerRepeat.report_asker_id,
                ReportAskerRepeat.kept_report_id,
                ReportAskerRepeat.rule,
                ReportAskerRepeat.kind,
            )
            .where(col(ReportAskerRepeat.kept_report_id).in_(report_ids))
            .order_by(ReportAskerRepeat.id)
        )
        return [
            ReportAskerRepeatRow(*row) for row in self.session.exec(statement).all()
        ]

    def delete_all(self) -> int:
        statement = delete(ReportAskerRepeat)

        return self.session.exec(statement).rowcount

    def delete_by_report_asker_ids(self, report_asker_ids: list[int]) -> int:
        statement = delete(ReportAskerRepeat).where(
            col(ReportAskerRepeat.report_asker_id).in_(report_asker_ids)
        )

        return self.session.exec(statement).rowcount

    def delete_by_kept_report_ids(self, report_ids: list[int]) -> int:
        statement = delete(ReportAskerRepeat).where(
            col(ReportAskerRepeat.kept_report_id).in_(report_ids)
        )

        return self.session.exec(statement).rowcount
