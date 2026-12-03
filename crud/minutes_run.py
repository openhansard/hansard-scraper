from sqlmodel import Session

from database.minutes_run import MinutesRun


class CRUDMinutesRun:
    def __init__(self, session: Session):
        self.session = session

    def create(self, minutes_run: MinutesRun) -> None:
        self.session.add(minutes_run)
        self.session.commit()

    # NOTE: commits on its own, so the row is stored whatever the step's open transaction does next
    def update(self, minutes_run: MinutesRun) -> None:
        self.session.add(minutes_run)
        self.session.commit()
