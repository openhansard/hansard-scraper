from datetime import datetime
from typing import Optional

from sqlmodel import Session, col, select

from database.recheck_run import RecheckRun
from enums import RefreshRunStatus


class CRUDRecheckRun:
    def __init__(self, session: Session):
        self.session = session

    def create(self, recheck_run: RecheckRun) -> None:
        self.session.add(recheck_run)
        self.session.commit()

    # NOTE: commits, unlike the data updates, so a run's row survives a rollback of its data
    def update(self, recheck_run: RecheckRun) -> None:
        self.session.add(recheck_run)
        self.session.commit()

    # NOTE: populate_existing, because a locked read of a row already in the session would keep its stale status
    def get_by_id_for_update(self, recheck_run_id: int) -> Optional[RecheckRun]:
        statement = (
            select(RecheckRun)
            .where(RecheckRun.id == recheck_run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.session.exec(statement).first()

    def get_by_status_and_started_at_before(
        self, status: RefreshRunStatus, started_before: datetime
    ) -> list[RecheckRun]:
        statement = (
            select(RecheckRun)
            .where(RecheckRun.status == status)
            .where(col(RecheckRun.started_at) < started_before)
        )
        return list(self.session.exec(statement).all())

    def get_by_status_and_started_at_from(
        self, status: RefreshRunStatus, started_from: datetime
    ) -> list[RecheckRun]:
        statement = (
            select(RecheckRun)
            .where(RecheckRun.status == status)
            .where(col(RecheckRun.started_at) >= started_from)
        )
        return list(self.session.exec(statement).all())
