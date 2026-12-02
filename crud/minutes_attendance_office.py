from dataclasses import dataclass
from typing import Optional

from sqlmodel import Session, col, delete, select

from database.minutes_attendance_office import MinutesAttendanceOffice


@dataclass(frozen=True)
class MinutesAttendanceOfficeRow:
    minutes_id: int
    speaker_id: Optional[int]
    office_printed: str


class CRUDMinutesAttendanceOffice:
    def __init__(self, session: Session):
        self.session = session

    def add_many(
        self, minutes_attendance_offices: list[MinutesAttendanceOffice]
    ) -> None:
        self.session.add_all(minutes_attendance_offices)
        self.session.flush()

    def get_rows_by_minutes_ids(
        self, minutes_ids: list[int]
    ) -> list[MinutesAttendanceOfficeRow]:
        statement = select(
            MinutesAttendanceOffice.minutes_id,
            MinutesAttendanceOffice.speaker_id,
            MinutesAttendanceOffice.office_printed,
        ).where(col(MinutesAttendanceOffice.minutes_id).in_(minutes_ids))
        return [
            MinutesAttendanceOfficeRow(*row)
            for row in self.session.exec(statement).all()
        ]

    def get_distinct_office_printed(self) -> list[str]:
        statement = (
            select(MinutesAttendanceOffice.office_printed)
            .distinct()
            .order_by(MinutesAttendanceOffice.office_printed)
        )
        return list(self.session.exec(statement).all())

    def get_distinct_office_printed_by_minutes_ids(
        self, minutes_ids: list[int]
    ) -> list[str]:
        statement = (
            select(MinutesAttendanceOffice.office_printed)
            .distinct()
            .where(col(MinutesAttendanceOffice.minutes_id).in_(minutes_ids))
            .order_by(MinutesAttendanceOffice.office_printed)
        )
        return list(self.session.exec(statement).all())

    def delete_by_minutes_ids(self, minutes_ids: list[int]) -> int:
        statement = delete(MinutesAttendanceOffice).where(
            col(MinutesAttendanceOffice.minutes_id).in_(minutes_ids)
        )

        return self.session.exec(statement).rowcount
