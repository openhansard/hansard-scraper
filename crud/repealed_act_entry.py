from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlalchemy import update
from sqlmodel import Session, col, func, select

from database.repealed_acts import RepealedActEntry
from enums import RepealedActCommencementSource


@dataclass(frozen=True)
class RepealedActEntryRow:
    id: int
    printed_title: str
    link: str
    sso_code: str
    enactment_year: Optional[int]
    repeal_date: date
    capture_id: int


@dataclass(frozen=True)
class RepealedActEntryCommencementRow:
    id: int
    sso_code: str
    commencement_date: Optional[date]
    commencement_law_number: Optional[str]
    commencement_source: Optional[RepealedActCommencementSource]
    commencement_source_url: Optional[str]


class CRUDRepealedActEntry:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, entries: list[RepealedActEntry]) -> None:
        self.session.add_all(entries)
        self.session.flush()

    def get_count(self) -> int:
        statement = select(func.count()).select_from(RepealedActEntry)
        return self.session.exec(statement).one()

    def get_rows(self) -> list[RepealedActEntryRow]:
        statement = select(
            RepealedActEntry.id,
            RepealedActEntry.printed_title,
            RepealedActEntry.link,
            RepealedActEntry.sso_code,
            RepealedActEntry.enactment_year,
            RepealedActEntry.repeal_date,
            RepealedActEntry.capture_id,
        ).order_by(col(RepealedActEntry.id))
        return [RepealedActEntryRow(*row) for row in self.session.exec(statement).all()]

    def get_commencement_rows(self) -> list[RepealedActEntryCommencementRow]:
        statement = select(
            RepealedActEntry.id,
            RepealedActEntry.sso_code,
            RepealedActEntry.commencement_date,
            RepealedActEntry.commencement_law_number,
            RepealedActEntry.commencement_source,
            RepealedActEntry.commencement_source_url,
        ).order_by(col(RepealedActEntry.id))
        return [
            RepealedActEntryCommencementRow(*row)
            for row in self.session.exec(statement).all()
        ]

    def update_commencements(
        self, commencement_rows: list[RepealedActEntryCommencementRow]
    ) -> None:
        if not commencement_rows:
            return

        self.session.execute(
            update(RepealedActEntry),
            [
                {
                    "id": commencement_row.id,
                    "commencement_date": commencement_row.commencement_date,
                    "commencement_law_number": commencement_row.commencement_law_number,
                    "commencement_source": commencement_row.commencement_source,
                    "commencement_source_url": commencement_row.commencement_source_url,
                }
                for commencement_row in commencement_rows
            ],
        )
