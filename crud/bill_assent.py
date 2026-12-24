from dataclasses import dataclass
from datetime import date

from sqlmodel import Session, col, delete, func, select

from database.bill_assent import BillAssent
from enums import BillAssentDateKind, BillAssentSource


@dataclass(frozen=True)
class BillAssentRow:
    id: int
    printed_title: str
    printed_date: str
    assent_date: date
    assent_date_kind: BillAssentDateKind
    source: BillAssentSource
    bill_id: int
    report_id: int


class CRUDBillAssent:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, bill_assents: list[BillAssent]) -> None:
        self.session.add_all(bill_assents)
        self.session.flush()

    def get_count(self) -> int:
        statement = select(func.count()).select_from(BillAssent)
        return self.session.exec(statement).one()

    def get_rows(self) -> list[BillAssentRow]:
        statement = select(
            BillAssent.id,
            BillAssent.printed_title,
            BillAssent.printed_date,
            BillAssent.assent_date,
            BillAssent.assent_date_kind,
            BillAssent.source,
            BillAssent.bill_id,
            BillAssent.report_id,
        ).order_by(BillAssent.bill_id)
        return [BillAssentRow(*row) for row in self.session.exec(statement).all()]

    def get_rows_by_report_ids(self, report_ids: list[int]) -> list[BillAssentRow]:
        statement = (
            select(
                BillAssent.id,
                BillAssent.printed_title,
                BillAssent.printed_date,
                BillAssent.assent_date,
                BillAssent.assent_date_kind,
                BillAssent.source,
                BillAssent.bill_id,
                BillAssent.report_id,
            )
            .where(col(BillAssent.report_id).in_(report_ids))
            .order_by(BillAssent.bill_id)
        )
        return [BillAssentRow(*row) for row in self.session.exec(statement).all()]

    def delete_by_report_ids(self, report_ids: list[int]) -> int:
        statement = delete(BillAssent).where(col(BillAssent.report_id).in_(report_ids))

        return self.session.exec(statement).rowcount

    def delete_by_ids(self, bill_assent_ids: list[int]) -> int:
        statement = delete(BillAssent).where(col(BillAssent.id).in_(bill_assent_ids))

        return self.session.exec(statement).rowcount

    def delete_by_bill_ids(self, bill_ids: list[int]) -> int:
        statement = delete(BillAssent).where(col(BillAssent.bill_id).in_(bill_ids))

        return self.session.exec(statement).rowcount
