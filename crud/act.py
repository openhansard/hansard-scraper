from dataclasses import dataclass
from typing import Optional

import sqlalchemy
from sqlalchemy import update
from sqlmodel import Session, col, func, select

from database.act import Act
from enums import BillLinkSource
from utils.act_link_update import ActUpdate


@dataclass(frozen=True)
class ActRow:
    id: int
    sso_code: str
    title: str
    bill_link_source: Optional[BillLinkSource]
    bill_id: Optional[int]
    repealed_act_entry_id: Optional[int]


class CRUDAct:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, acts: list[Act]) -> None:
        self.session.add_all(acts)
        self.session.flush()

    def get_count(self) -> int:
        statement = select(func.count()).select_from(Act)
        return self.session.exec(statement).one()

    def get_count_by_bill_id_not_null(self) -> int:
        statement = (
            select(func.count()).select_from(Act).where(col(Act.bill_id).is_not(None))
        )
        return self.session.exec(statement).one()

    def get_count_by_repealed_act_entry_id_not_null(self) -> int:
        statement = (
            select(func.count())
            .select_from(Act)
            .where(col(Act.repealed_act_entry_id).is_not(None))
        )
        return self.session.exec(statement).one()

    def get_rows(self) -> list[ActRow]:
        statement = sqlalchemy.select(
            col(Act.id),
            col(Act.sso_code),
            col(Act.title),
            col(Act.bill_link_source),
            col(Act.bill_id),
            col(Act.repealed_act_entry_id),
        ).order_by(col(Act.id))
        return [ActRow(*row) for row in self.session.execute(statement).all()]

    def update_many(self, act_updates: list[ActUpdate]) -> None:
        if not act_updates:
            return

        self.session.execute(
            update(Act),
            [
                {
                    "id": act_update.id,
                    "title": act_update.title,
                    "bill_link_source": act_update.bill_link_source,
                    "bill_id": act_update.bill_id,
                    "repealed_act_entry_id": act_update.repealed_act_entry_id,
                }
                for act_update in act_updates
            ],
        )
