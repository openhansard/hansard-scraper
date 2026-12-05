from sqlalchemy import text, update
from sqlmodel import Session, col, delete, func, select

from database.leave_period import LeavePeriod


class CRUDLeavePeriod:
    def __init__(self, session: Session):
        self.session = session

    def lock_table_in_share_row_exclusive_mode(self) -> None:
        statement = text("LOCK TABLE leave_period IN SHARE ROW EXCLUSIVE MODE")

        self.session.execute(statement)

    def add_many(self, leave_periods: list[LeavePeriod]) -> None:
        self.session.add_all(leave_periods)
        self.session.flush()

    def update_many(self, leave_periods: list[LeavePeriod]) -> None:
        if not leave_periods:
            return

        self.session.execute(
            update(LeavePeriod),
            [leave_period.model_dump() for leave_period in leave_periods],
        )
        self.session.flush()

    def get_all(self) -> list[LeavePeriod]:
        statement = select(LeavePeriod)
        return list(self.session.exec(statement).all())

    def get_by_period_keys(self, period_keys: list[str]) -> list[LeavePeriod]:
        statement = select(LeavePeriod).where(
            col(LeavePeriod.period_key).in_(period_keys)
        )
        return list(self.session.exec(statement).all())

    def get_count(self) -> int:
        statement = select(func.count()).select_from(LeavePeriod)
        return self.session.exec(statement).one()

    def delete_by_period_keys(self, period_keys: list[str]) -> int:
        statement = delete(LeavePeriod).where(
            col(LeavePeriod.period_key).in_(period_keys)
        )

        return self.session.exec(statement).rowcount
