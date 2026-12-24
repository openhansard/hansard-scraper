from dataclasses import dataclass

from sqlalchemy import text, update
from sqlmodel import Session, col, delete, select

from database.bill_key import BillKey
from utils.act_link_update import BillKeyActCountUpdate


@dataclass(frozen=True)
class BillKeyRow:
    id: int
    bill_key: str
    act_count: int
    bill_id: int


class CRUDBillKey:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, bill_keys: list[BillKey]) -> None:
        self.session.add_all(bill_keys)
        self.session.flush()

    def get_rows(self) -> list[BillKeyRow]:
        statement = select(
            BillKey.id, BillKey.bill_key, BillKey.act_count, BillKey.bill_id
        ).order_by(BillKey.bill_id)
        return [BillKeyRow(*row) for row in self.session.exec(statement).all()]

    def get_rows_by_bill_ids(self, bill_ids: list[int]) -> list[BillKeyRow]:
        statement = (
            select(BillKey.id, BillKey.bill_key, BillKey.act_count, BillKey.bill_id)
            .where(col(BillKey.bill_id).in_(bill_ids))
            .order_by(BillKey.bill_id)
        )
        return [BillKeyRow(*row) for row in self.session.exec(statement).all()]

    def get_rows_by_bill_keys(self, bill_keys: list[str]) -> list[BillKeyRow]:
        statement = (
            select(BillKey.id, BillKey.bill_key, BillKey.act_count, BillKey.bill_id)
            .where(col(BillKey.bill_key).in_(bill_keys))
            .order_by(BillKey.bill_id)
        )
        return [BillKeyRow(*row) for row in self.session.exec(statement).all()]

    def set_bill_key(self, bill_id: int, bill_key: str) -> int:
        statement = (
            update(BillKey)
            .where(col(BillKey.bill_id) == bill_id)
            .values(bill_key=bill_key)
        )

        return self.session.execute(statement).rowcount

    def set_act_counts_bulk(
        self, bill_key_act_count_updates: list[BillKeyActCountUpdate]
    ) -> int:
        if not bill_key_act_count_updates:
            return 0

        update_result = self.session.execute(
            text(
                "UPDATE billkey SET act_count = v.act_count "
                "FROM UNNEST(CAST(:ids AS integer[]), CAST(:act_counts AS integer[])) "
                "AS v(id, act_count) "
                "WHERE billkey.id = v.id"
            ),
            {
                "ids": [
                    act_count_update.id
                    for act_count_update in bill_key_act_count_updates
                ],
                "act_counts": [
                    act_count_update.act_count
                    for act_count_update in bill_key_act_count_updates
                ],
            },
        )

        return update_result.rowcount

    def delete_by_bill_ids(self, bill_ids: list[int]) -> int:
        statement = delete(BillKey).where(col(BillKey.bill_id).in_(bill_ids))

        return self.session.exec(statement).rowcount

    def delete_by_bill_keys(self, bill_keys: list[str]) -> int:
        statement = delete(BillKey).where(col(BillKey.bill_key).in_(bill_keys))

        return self.session.exec(statement).rowcount

    def delete_all(self) -> int:
        statement = delete(BillKey)

        return self.session.exec(statement).rowcount
