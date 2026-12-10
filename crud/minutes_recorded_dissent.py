from dataclasses import dataclass
from typing import Optional

from sqlmodel import Session, col, delete, select

from database.minutes_recorded_dissent import MinutesRecordedDissent
from enums import (
    DivisionListStatus,
    MinutesRecordedDissentPairing,
    RecordedDissentChoice,
)


@dataclass(frozen=True)
class MinutesRecordedDissentRow:
    minutes_id: int
    ordinal: int
    choice: RecordedDissentChoice
    printed_count: Optional[int]
    list_status: DivisionListStatus
    pairing: MinutesRecordedDissentPairing
    recorded_dissent_id: int


class CRUDMinutesRecordedDissent:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, minutes_recorded_dissents: list[MinutesRecordedDissent]) -> None:
        self.session.add_all(minutes_recorded_dissents)
        self.session.flush()

    def get_rows_by_minutes_ids(
        self, minutes_ids: list[int]
    ) -> list[MinutesRecordedDissentRow]:
        statement = (
            select(
                MinutesRecordedDissent.minutes_id,
                MinutesRecordedDissent.ordinal,
                MinutesRecordedDissent.choice,
                MinutesRecordedDissent.printed_count,
                MinutesRecordedDissent.list_status,
                MinutesRecordedDissent.pairing,
                MinutesRecordedDissent.recorded_dissent_id,
            )
            .where(col(MinutesRecordedDissent.minutes_id).in_(minutes_ids))
            .order_by(MinutesRecordedDissent.minutes_id, MinutesRecordedDissent.ordinal)
        )
        return [
            MinutesRecordedDissentRow(*row)
            for row in self.session.exec(statement).all()
        ]

    def get_rows_by_recorded_dissent_ids(
        self, recorded_dissent_ids: list[int]
    ) -> list[MinutesRecordedDissentRow]:
        statement = (
            select(
                MinutesRecordedDissent.minutes_id,
                MinutesRecordedDissent.ordinal,
                MinutesRecordedDissent.choice,
                MinutesRecordedDissent.printed_count,
                MinutesRecordedDissent.list_status,
                MinutesRecordedDissent.pairing,
                MinutesRecordedDissent.recorded_dissent_id,
            )
            .where(
                col(MinutesRecordedDissent.recorded_dissent_id).in_(
                    recorded_dissent_ids
                )
            )
            .order_by(MinutesRecordedDissent.minutes_id, MinutesRecordedDissent.ordinal)
        )
        return [
            MinutesRecordedDissentRow(*row)
            for row in self.session.exec(statement).all()
        ]

    def delete_by_minutes_ids(self, minutes_ids: list[int]) -> int:
        statement = delete(MinutesRecordedDissent).where(
            col(MinutesRecordedDissent.minutes_id).in_(minutes_ids)
        )

        return self.session.exec(statement).rowcount
