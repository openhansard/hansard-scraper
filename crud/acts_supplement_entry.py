from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlalchemy import update
from sqlmodel import Session, col, func, select

from database.acts_supplement import ActsSupplementEntry


@dataclass(frozen=True)
class ActsSupplementEntryRow:
    id: int
    printed_title: str
    printed_number: str
    link: str
    act_number: str
    publication_date: date
    capture_id: int


@dataclass(frozen=True)
class ActsSupplementEntryCommencementRow:
    id: int
    act_number: str
    printed_title: str
    commencement_date: Optional[date]


class CRUDActsSupplementEntry:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, entries: list[ActsSupplementEntry]) -> None:
        self.session.add_all(entries)
        self.session.flush()

    def get_count(self) -> int:
        statement = select(func.count()).select_from(ActsSupplementEntry)
        return self.session.exec(statement).one()

    def get_rows(self) -> list[ActsSupplementEntryRow]:
        statement = select(
            ActsSupplementEntry.id,
            ActsSupplementEntry.printed_title,
            ActsSupplementEntry.printed_number,
            ActsSupplementEntry.link,
            ActsSupplementEntry.act_number,
            ActsSupplementEntry.publication_date,
            ActsSupplementEntry.capture_id,
        ).order_by(col(ActsSupplementEntry.id))
        return [
            ActsSupplementEntryRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_commencement_rows(self) -> list[ActsSupplementEntryCommencementRow]:
        statement = select(
            ActsSupplementEntry.id,
            ActsSupplementEntry.act_number,
            ActsSupplementEntry.printed_title,
            ActsSupplementEntry.commencement_date,
        ).order_by(col(ActsSupplementEntry.id))
        return [
            ActsSupplementEntryCommencementRow(*row)
            for row in self.session.exec(statement).all()
        ]

    def update_commencements(
        self, commencement_rows: list[ActsSupplementEntryCommencementRow]
    ) -> None:
        if not commencement_rows:
            return

        self.session.execute(
            update(ActsSupplementEntry),
            [
                {
                    "id": commencement_row.id,
                    "commencement_date": commencement_row.commencement_date,
                }
                for commencement_row in commencement_rows
            ],
        )
