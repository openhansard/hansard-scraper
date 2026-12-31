from datetime import datetime
from typing import Optional

from sqlmodel import Session, col, func, select

from database.minutes_run import MinutesRun
from enums import RefreshRunStatus


class CRUDMinutesRun:
    def __init__(self, session: Session):
        self.session = session

    def create(self, minutes_run: MinutesRun) -> None:
        self.session.add(minutes_run)
        self.session.commit()

    def get_by_started_at(self, started_at: datetime) -> Optional[MinutesRun]:
        statement = select(MinutesRun).where(col(MinutesRun.started_at) == started_at)
        return self.session.exec(statement).first()

    def get_count_by_status_and_started_at_from(
        self, status: RefreshRunStatus, started_at_from: datetime
    ) -> int:
        statement = (
            select(func.count())
            .select_from(MinutesRun)
            .where(col(MinutesRun.status) == status)
            .where(col(MinutesRun.started_at) >= started_at_from)
        )
        return self.session.exec(statement).one()

    # NOTE: commits on its own, so the row is stored whatever the step's open transaction does next
    def update(self, minutes_run: MinutesRun) -> None:
        self.session.add(minutes_run)
        self.session.commit()
