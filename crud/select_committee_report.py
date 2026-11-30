from dataclasses import dataclass
from datetime import date

from sqlmodel import Session, select

from database.select_committee_report import SelectCommitteeReport


@dataclass(frozen=True)
class SelectCommitteeReportRow:
    id: int
    parliament_report_id: int
    printed_title: str
    presentation_date: date
    printed_parliament: str
    printed_session: str


class CRUDSelectCommitteeReport:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, select_committee_reports: list[SelectCommitteeReport]) -> None:
        self.session.add_all(select_committee_reports)
        self.session.flush()

    def get_rows(self) -> list[SelectCommitteeReportRow]:
        statement = select(
            SelectCommitteeReport.id,
            SelectCommitteeReport.parliament_report_id,
            SelectCommitteeReport.printed_title,
            SelectCommitteeReport.presentation_date,
            SelectCommitteeReport.printed_parliament,
            SelectCommitteeReport.printed_session,
        ).order_by(SelectCommitteeReport.parliament_report_id)
        return [
            SelectCommitteeReportRow(*row) for row in self.session.exec(statement).all()
        ]
